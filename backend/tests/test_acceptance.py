from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx
import pytest

TEST_DB = Path(__file__).resolve().parent / "test_relay.db"
os.environ["RELAY_DB_PATH"] = str(TEST_DB)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: E402
from app.db import init_db  # noqa: E402
from app.seed import DEFAULT_DEMO_PASS, ensure_seeded  # noqa: E402


class SyncASGIClient:
    """Fast, deadlock-free sync wrapper over httpx.AsyncClient + ASGITransport."""

    def __init__(self, asgi_app):
        self.app = asgi_app

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        async def _do():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
            ) as ac:
                return await ac.request(method, url, **kwargs)

        return asyncio.run(_do())

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs) -> httpx.Response:
        return self.request("PUT", url, **kwargs)


@pytest.fixture(scope="module")
def client():
    if TEST_DB.exists():
        TEST_DB.unlink()
    init_db()
    ensure_seeded()
    yield SyncASGIClient(app)
    if TEST_DB.exists():
        TEST_DB.unlink()


def _auth(client: SyncASGIClient, role: str = "planner", supplier_id: str | None = None) -> dict[str, str]:
    res = client.post("/api/auth/demo-session", json={"role": role, "supplier_id": supplier_id})
    assert res.status_code == 200
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_deterministic_fixture_exact_dates(client: SyncASGIClient):
    headers = _auth(client, "planner")
    r1 = client.post(
        "/api/simulation/deterministic-fixture",
        headers=headers,
        json={
            "initial_stock": 100,
            "daily_demand": 20,
            "start_date": "2026-10-01",
            "horizon_days": 12,
            "transfer_qty": 0,
            "transfer_arrival_date": "2026-10-06",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["last_units_consumed_date"] == "2026-10-05"
    assert d1["first_unfulfilled_demand_date"] == "2026-10-06"

    r2 = client.post(
        "/api/simulation/deterministic-fixture",
        headers=headers,
        json={
            "initial_stock": 100,
            "daily_demand": 20,
            "start_date": "2026-10-01",
            "horizon_days": 12,
            "transfer_qty": 40,
            "transfer_arrival_date": "2026-10-06",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["last_units_consumed_date"] == "2026-10-07"
    assert d2["first_unfulfilled_demand_date"] == "2026-10-08"


def test_monday_briefing_shared_component_and_partial_vs_shutdown(client: SyncASGIClient):
    headers = _auth(client, "planner")
    res = client.post("/api/simulate", headers=headers)
    assert res.status_code == 200
    sim = res.json()

    assert "14 Oct" in sim["briefing_headline"]
    assert sim["briefing_evidence"]["component_sku"] == "COMP-CTRL-MC2"
    assert sim["briefing_evidence"]["first_shortage_date"] == "2026-10-14"

    runways = {(r["warehouse_code"], r["sku"]): r for r in sim["product_runways"]}
    ind = runways[("WH-PUNE", "PUMP-IND-400")]
    agr = runways[("WH-PUNE", "PUMP-AGR-220")]
    valve = runways[("WH-PUNE", "PUMP-VALVE-90")]

    assert ind["risk_level"] == "Critical"
    assert agr["risk_level"] == "Critical"
    assert valve["risk_level"] == "Low"
    assert valve["no_stockout_label"].startswith("None projected through")

    sc = dict(sim["scenario"])
    sc["events"][0]["capacity_pct"] = 50.0
    res_half = client.post("/api/simulate", headers=headers, json=sc)
    assert res_half.status_code == 200
    sim_half = res_half.json()
    assert sim_half["kpis"]["open_shortages_count"] == 0

    sc_12 = dict(sim["scenario"])
    sc_12["events"][0]["duration_days"] = 12
    res_12 = client.post("/api/simulate", headers=headers, json=sc_12)
    assert res_12.status_code == 200
    sim_12 = res_12.json()
    assert sim_12["component_shortages"][0]["shortfall_qty"] > sim["component_shortages"][0]["shortfall_qty"]


def test_rbac_manager_threshold_modify_undo_and_idempotency(client: SyncASGIClient):
    planner_h = _auth(client, "planner")
    manager_h = _auth(client, "manager")

    sim = client.post("/api/simulate", headers=planner_h).json()
    sc_id = sim["scenario"]["id"]
    sc_ver = sim["scenario"]["version"]
    shortage = sim["component_shortages"][0]

    sub = client.post(
        "/api/decisions",
        headers=planner_h,
        json={
            "scenario_id": sc_id,
            "scenario_version": sc_ver,
            "shortage_key": shortage["shortage_key"],
            "option_code": "BALANCED",
            "option_label": "Activate Coimbatore Backup (air)",
            "action_type": "activate_backup",
            "supplier_code": "SUP-COIM-BK",
            "target_warehouse": "WH-PUNE",
            "sku": "COMP-CTRL-MC2",
            "qty": 120,
            "transport_mode": "air",
            "reason": "12-day strike coverage",
            "idempotency_key": "idem-test-1",
        },
    )
    assert sub.status_code == 200
    dec = sub.json()
    assert dec["required_role"] == "manager"
    assert dec["status"] == "pending_manager"

    sub_retry = client.post(
        "/api/decisions",
        headers=planner_h,
        json={
            "scenario_id": sc_id,
            "scenario_version": sc_ver,
            "shortage_key": shortage["shortage_key"],
            "option_code": "BALANCED",
            "option_label": "Activate Coimbatore Backup (air)",
            "action_type": "activate_backup",
            "supplier_code": "SUP-COIM-BK",
            "target_warehouse": "WH-PUNE",
            "sku": "COMP-CTRL-MC2",
            "qty": 120,
            "transport_mode": "air",
            "reason": "12-day strike coverage",
            "idempotency_key": "idem-test-1",
        },
    )
    assert sub_retry.json()["id"] == dec["id"]

    forb = client.post(f"/api/decisions/{dec['id']}/approve", headers=planner_h, json={"reason": "Trying"})
    assert forb.status_code == 403

    app_res = client.post(f"/api/decisions/{dec['id']}/approve", headers=manager_h, json={"reason": "Approved by ops head"})
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "approved"

    mod_res = client.post(
        f"/api/decisions/{dec['id']}/modify",
        headers=planner_h,
        json={"qty": 100, "transport_mode": "road", "reason": "Adjusted to 100u road"},
    )
    assert mod_res.status_code == 200
    assert mod_res.json()["status"] in ("proposed", "pending_manager")
    assert mod_res.json()["qty"] == 100

    client.post(f"/api/decisions/{dec['id']}/approve", headers=manager_h, json={"reason": "Re-approved"})
    undo_res = client.post(f"/api/decisions/{dec['id']}/undo", headers=manager_h, json={"reason": "Reverting sim test"})
    assert undo_res.status_code == 200
    assert undo_res.json()["parent_decision_id"] == dec["id"]


def test_supplier_scoping_and_malformed_import_protection(client: SyncASGIClient):
    sup_h = _auth(client, "supplier", "SUP-SHEN-MC")
    planner_h = _auth(client, "planner")

    assert client.post("/api/simulate", headers=sup_h).status_code == 403
    assert (
        client.put(
            "/api/supplier-portal/status?supplier_code=SUP-COIM-BK",
            headers=sup_h,
            json={"status": "active", "capacity_headroom": 0.5, "lead_time_days": 5},
        ).status_code
        == 403
    )

    before_inv = client.get("/api/workspace/master-data", headers=planner_h).json()["inventory"]
    bad_csv = b"warehouse_code,sku,on_hand_qty,safety_stock_qty\nWH-PUNE,UNKNOWN-SKU,-15,10\n"
    imp_res = client.post(
        "/api/import/commit",
        headers=planner_h,
        data={"entity_kind": "inventory", "duplicate_policy": "error", "column_mapping_json": "{}"},
        files={"file": ("bad.csv", bad_csv, "text/csv")},
    )
    assert imp_res.status_code == 422
    after_inv = client.get("/api/workspace/master-data", headers=planner_h).json()["inventory"]
    assert before_inv == after_inv

    # Cyclic BOM rejection (COMP-CTRL-MC2 -> PUMP-IND-400 creates cycle)
    cyc_csv = b"parent_sku,child_sku,qty_per_parent\nCOMP-CTRL-MC2,PUMP-IND-400,1\n"
    cyc_res = client.post(
        "/api/import/commit",
        headers=planner_h,
        data={"entity_kind": "bom", "duplicate_policy": "error", "column_mapping_json": "{}"},
        files={"file": ("cycle.csv", cyc_csv, "text/csv")},
    )
    assert cyc_res.status_code == 422
    assert "Cyclic bill of materials" in str(cyc_res.json())


def test_ask_relay_branch_and_supplier_resilience(client: SyncASGIClient):
    planner_h = _auth(client, "planner")
    before_scns = client.get("/api/scenarios", headers=planner_h).json()
    active_before = next(s for s in before_scns if s["is_active"])

    ask = client.post(
        "/api/ask-relay",
        headers=planner_h,
        json={"query": "What if Supplier B also fails?", "scenario_id": active_before["id"]},
    )
    assert ask.status_code == 200
    body = ask.json()
    assert body["action_taken"] == "created_scenario_branch"
    assert body["proposed_branch_id"]

    # Active scenario was NOT silently mutated
    after_scns = client.get("/api/scenarios", headers=planner_h).json()
    active_after = next(s for s in after_scns if s["is_active"])
    assert active_after["id"] == active_before["id"]
    assert active_after["version"] == active_before["version"]

    resil = client.get("/api/suppliers/resilience", headers=planner_h)
    assert resil.status_code == 200
    assert len(resil.json()["suppliers"]) >= 6


def test_forecast_compare_and_exports(client: SyncASGIClient):
    headers = _auth(client, "planner")
    fc = client.get("/api/forecast?sku=PUMP-IND-400", headers=headers)
    assert fc.status_code == 200
    fc_data = fc.json()
    assert fc_data["status"] == "ok"
    assert len(fc_data["forecast_series"]) == 30
    assert len(fc_data["anomalies"]) >= 1

    scns = client.get("/api/scenarios", headers=headers).json()
    base_id = next(s["id"] for s in scns if s["is_baseline"])
    mon_id = next(s["id"] for s in scns if s["is_active"])
    cmp = client.get(f"/api/scenarios/compare?left_id={base_id}&right_id={mon_id}", headers=headers)
    assert cmp.status_code == 200
    assert cmp.json()["deltas"]["revenue_at_risk_diff"] > 0

    csv_r = client.get("/api/reports/export?format=csv", headers=headers)
    assert csv_r.status_code == 200
    assert b"Product Runway (Simulated)" in csv_r.content

    pdf_r = client.get("/api/reports/export?format=pdf", headers=headers)
    assert pdf_r.status_code == 200
    assert pdf_r.content.startswith(b"%PDF-1.")


def test_demo_reset_isolated_from_live_org(client: SyncASGIClient):
    live_login = client.post(
        "/api/auth/login",
        json={"email": "planner@apexpumps.in", "password": DEFAULT_DEMO_PASS},
    )
    assert live_login.status_code == 200
    live_h = {"Authorization": f"Bearer {live_login.json()['token']}"}

    assert client.post("/api/demo/reset", headers=live_h).status_code == 403

    demo_h = _auth(client, "planner")
    assert client.post("/api/demo/reset", headers=demo_h).status_code == 200


def test_empty_workspace_manual_coverage_no_double_import_and_cross_org(client: SyncASGIClient):
    # 1. Register a brand-new real workspace -> must start EMPTY (no sample data)
    reg = client.post(
        "/api/auth/register",
        json={
            "org_name": "Kaveri Precision Castings",
            "name": "Ananya Rao",
            "email": "ananya@kaveri.test",
            "password": "password123",
        },
    )
    assert reg.status_code == 200
    h_org = {"Authorization": f"Bearer {reg.json()['token']}"}

    sim_empty = client.post("/api/simulate", headers=h_org).json()
    assert sim_empty["workspace_stage"] == "empty"
    assert sim_empty["is_demo_org"] is False
    assert sim_empty["product_runways"] == []
    assert sim_empty["briefing_headline"] == "Start with your stock."

    # 2. Enter 100 units at start of 1 Oct, demand 20/day, no receipts, no prices -> 5d coverage, 6 Oct unmet
    cov1 = client.post(
        "/api/workspace/manual-stock",
        headers=h_org,
        json={
            "sku": "MOTOR-100",
            "warehouse_code": "WH-MAIN",
            "on_hand_qty": 100,
            "daily_demand": 20,
            "start_date": "2026-10-01",
        },
    )
    assert cov1.status_code == 200
    d1 = cov1.json()
    assert d1["workspace_stage"] == "coverage_only"
    assert d1["needs_prices"] is True
    assert d1["needs_order_dates"] is True
    assert d1["kpis"]["revenue_at_risk"] == 0.0
    rw1 = d1["product_runways"][0]
    assert rw1["days_of_stock"] == 5.0
    assert rw1["first_unfulfilled_demand_date"] == "2026-10-06"

    # 3. Update stock to 40 -> 2d coverage, 3 Oct unmet, persists on reload
    cov2 = client.post(
        "/api/workspace/manual-stock",
        headers=h_org,
        json={
            "sku": "MOTOR-100",
            "warehouse_code": "WH-MAIN",
            "on_hand_qty": 40,
            "daily_demand": 20,
            "start_date": "2026-10-01",
        },
    )
    assert cov2.status_code == 200
    reloaded = client.post("/api/simulate", headers=h_org).json()
    rw2 = reloaded["product_runways"][0]
    assert rw2["days_of_stock"] == 2.0
    assert rw2["first_unfulfilled_demand_date"] == "2026-10-03"

    # 4. Save pinned scenario, then import same inventory snapshot twice -> no double counting!
    sc_saved = client.post(
        "/api/scenarios",
        headers=h_org,
        json={
            "name": "Pinned 40u Snapshot",
            "horizon_start": "2026-10-01",
            "horizon_days": 30,
            "events": [],
            "is_active": False,
        },
    ).json()
    assert sc_saved["is_pinned"] is True

    snap_csv = b"warehouse_code,sku,on_hand_qty,safety_stock_qty\nWH-MAIN,MOTOR-100,80,20\n"
    for _ in range(2):
        imp = client.post(
            "/api/import/commit",
            headers=h_org,
            data={"entity_kind": "inventory", "duplicate_policy": "error", "column_mapping_json": "{}"},
            files={"file": ("snap.csv", snap_csv, "text/csv")},
        )
        assert imp.status_code == 200
    after_double = client.post("/api/simulate", headers=h_org).json()
    assert after_double["product_runways"][0]["current_stock"] == 80.0

    # Pinned scenario preserves original 40u output until explicit rerun-latest
    pinned_res = client.post(f"/api/simulate?scenario_id={sc_saved['id']}", headers=h_org).json()
    assert pinned_res["product_runways"][0]["current_stock"] == 40.0
    rerun_res = client.post(f"/api/scenarios/{sc_saved['id']}/rerun-latest", headers=h_org).json()
    assert rerun_res["product_runways"][0]["current_stock"] == 80.0

    # 5. Revoke Sheets connection -> stale indicator appears, records survive, no sample fallback
    rev = client.post("/api/connectors/sheets/revoke", headers=h_org)
    assert rev.status_code == 200
    assert rev.json()["status"] == "stale"
    post_rev_sim = client.post("/api/simulate", headers=h_org).json()
    assert any(ds["provider"] == "google_sheets" and ds["status"] == "stale" for ds in post_rev_sim["data_sources"])
    assert post_rev_sim["product_runways"][0]["current_stock"] == 80.0

    # 6. Blank template has headers only (zero fake rows)
    tpl = client.get("/api/templates/inventory?format=csv", headers=h_org)
    assert tpl.status_code == 200
    lines = [ln for ln in tpl.text.splitlines() if ln.strip()]
    assert len(lines) == 1

    # 7. Cross-organization read/export denial
    other_demo_h = _auth(client, "planner")
    demo_scns = client.get("/api/scenarios", headers=other_demo_h).json()
    demo_scn_id = demo_scns[0]["id"]
    assert client.post(f"/api/simulate?scenario_id={demo_scn_id}", headers=h_org).status_code == 404
    assert client.get(f"/api/reports/export?format=csv&scenario_id={demo_scn_id}", headers=h_org).status_code == 404


def test_problem_first_sheets_sync_recalc_retry_and_revoke(client: SyncASGIClient):
    from app.db import db_session
    from app.engine.sheets_sync import run_sheets_sync_for_org

    # 1. Anonymous user types problem BEFORE sign-in -> never exposes private records
    anon = client.post(
        "/api/cases/analyze",
        json={"problem_text": "We need 80 controllers by Thursday's assembly cutoff. How many do we need to transfer?"},
    )
    assert anon.status_code == 200
    assert anon.json()["authenticated"] is False
    assert anon.json()["latest_brief"]["brief"]["verdict_status"] == "conditional"

    # 2. Register isolated test account and submit the same problem BEFORE connecting data
    reg = client.post(
        "/api/auth/register",
        json={
            "org_name": "Deccan Drives Test Org",
            "name": "Priya Menon",
            "email": "priya@deccandrives.test",
            "password": "password123",
        },
    )
    assert reg.status_code == 200
    h = {"Authorization": f"Bearer {reg.json()['token']}"}

    c1 = client.post(
        "/api/cases/analyze",
        headers=h,
        json={"problem_text": "We need 80 controllers by Thursday's assembly cutoff. How many do we need to transfer?"},
    )
    assert c1.status_code == 200
    case_id = c1.json()["id"]
    b1 = c1.json()["latest_brief"]["brief"]
    assert b1["missing_fact"]["field"] == "plant_usable_stock"

    # 3. Connect private sheet from that case with 50 usable at WH-PUNE, 40 spare at WH-BLR (no transit time yet)
    cfg = client.post(
        "/api/connectors/sheets/configure",
        headers=h,
        json={
            "spreadsheet_id": "sheet-test-001",
            "sheet_name": "Controllers",
            "column_mapping": {"sku": "SKU", "warehouse_code": "WH", "on_hand_qty": "OnHand", "reserved_qty": "Reserved"},
            "schedule_minutes": 5,
        },
    )
    assert cfg.status_code == 200

    # Mark WH-PUNE as assembly plant so it is chosen as plant warehouse
    org_id = reg.json()["user"]["org_id"]
    sheet_state = {
        "rows": [
            ["SKU", "WH", "OnHand", "Reserved", "safety_stock_qty"],
            ["COMP-CTRL-MC2", "WH-PUNE", "50", "0", "0"],
            ["COMP-CTRL-MC2", "WH-BLR", "40", "0", "0"],
        ]
    }
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly) VALUES (?, ?, 'WH-PUNE', 'Pune Plant', 'Pune', 'India', 18.52, 73.85, 1)",
            (f"{org_id}-WH-PUNE", org_id),
        )
        sync1 = run_sheets_sync_for_org(conn, org_id, fetch_rows_fn=lambda _id, _tab: sheet_state["rows"])
    assert sync1["status"] == "current"
    assert sync1["changed_rows"] == 2

    # Transit time is unknown -> gap is 30, asks for transit time, does NOT promise on-time delivery
    case_after_sync1 = client.get(f"/api/cases/{case_id}", headers=h).json()
    b2 = case_after_sync1["latest_brief"]["brief"]
    assert b2["verdict_status"] == "conditional"
    assert "30" in b2["bottleneck"]
    assert b2["missing_fact"]["field"] == "transit_days"

    # 4. Confirm timely arrival (1 day transit, lot size 1) -> recommends transferring 30
    c_transit = client.post(
        "/api/cases/analyze",
        headers=h,
        json={
            "case_id": case_id,
            "problem_text": "We need 80 controllers by Thursday's assembly cutoff. How many do we need to transfer?",
            "assumptions": {"transit_days": 1, "lot_size": 1, "arrives_before_cutoff": True},
        },
    ).json()
    assert c_transit["latest_brief"]["brief"]["verdict_status"] == "feasible"
    assert c_transit["latest_brief"]["brief"]["recommended_action"]["qty"] == 30.0
    prev_ver_count = len(c_transit["versions"])

    # 5. Change plant stock in sheet from 50 -> 65 and run scheduled sync -> auto-updates active case to 15 & preserves earlier brief!
    sheet_state["rows"][1][2] = "65"
    with db_session() as conn:
        sync2 = run_sheets_sync_for_org(conn, org_id, fetch_rows_fn=lambda _id, _tab: sheet_state["rows"])
    assert sync2["changed_rows"] == 1
    assert case_id in sync2["updated_cases"]

    case_after_sync2 = client.get(f"/api/cases/{case_id}", headers=h).json()
    assert case_after_sync2["latest_brief"]["brief"]["recommended_action"]["qty"] == 15.0
    assert case_after_sync2["latest_brief"]["source_sync_at"] == sync2["last_sync_at"]
    assert len(case_after_sync2["versions"]) == prev_ver_count + 1
    # Earlier brief recommending 30 is preserved immutably!
    assert any(v["brief"].get("recommended_action", {}).get("qty") == 30.0 for v in case_after_sync2["versions"])

    # 6. Retry sync with identical sheet -> no duplicate records or changes
    with db_session() as conn:
        sync_retry = run_sheets_sync_for_org(conn, org_id, fetch_rows_fn=lambda _id, _tab: sheet_state["rows"])
    assert sync_retry["changed_rows"] == 0

    # 7. Revoke access -> retains last good version (15u / 65 stock) marked stale
    rev = client.post("/api/connectors/sheets/revoke", headers=h)
    assert rev.status_code == 200
    assert rev.json()["status"] == "stale"
    case_after_rev = client.get(f"/api/cases/{case_id}", headers=h).json()
    assert case_after_rev["latest_brief"]["brief"]["recommended_action"]["qty"] == 15.0
    assert len(case_after_rev["latest_brief"]["brief"]["stale_warnings"]) >= 1


def test_order_query_webhook_and_integrations_status(client: SyncASGIClient):
    # Register isolated org with order ORD-1042 & test "Can we ship order 1042 on Friday?"
    reg = client.post(
        "/api/auth/register",
        json={
            "org_name": "Order 1042 Mfg",
            "name": "Kabir Shah",
            "email": "kabir@ord1042.test",
            "password": "password123",
        },
    )
    assert reg.status_code == 200
    org_id = reg.json()["user"]["org_id"]
    h = {"Authorization": f"Bearer {reg.json()['token']}"}

    # Add SKU & Order ORD-1042 (qty=25) via manual stock + order CSV import
    client.post(
        "/api/workspace/manual-stock",
        headers=h,
        json={"sku": "SKU-1042", "warehouse_code": "WH-MAIN", "on_hand_qty": 40, "daily_demand": 5, "start_date": "2026-10-01"},
    )
    ord_csv = b"order_ref,customer_name,warehouse_code,sku,qty,due_date,priority\nORD-1042,Apex Client,WH-MAIN,SKU-1042,25,2026-10-16,high\n"
    imp = client.post(
        "/api/import/commit",
        headers=h,
        data={"entity_kind": "orders", "duplicate_policy": "error", "column_mapping_json": "{}"},
        files={"file": ("orders.csv", ord_csv, "text/csv")},
    )
    assert imp.status_code == 200

    # Ask: "Can we ship order 1042 on Friday?" -> must NOT parse 1042 as qty; must match ORD-1042 (25u vs 40u usable)
    res_ord = client.post(
        "/api/cases/analyze",
        headers=h,
        json={"problem_text": "Can we ship order 1042 on Friday?"},
    )
    assert res_ord.status_code == 200
    brief = res_ord.json()["latest_brief"]["brief"]
    assert brief["parsed"]["requested_qty"] == 25.0
    assert brief["verdict_status"] == "feasible"
    assert res_ord.json()["latest_brief"]["source_sync_at"] is not None

    # Test Apps Script webhook (verified with SHEETS_WEBHOOK_SECRET)
    os.environ["SHEETS_WEBHOOK_SECRET"] = "test-hook-secret-123"
    bad_hook = client.post("/api/webhooks/sheets", json={"org_id": org_id}, headers={"X-Relay-Webhook-Secret": "wrong"})
    assert bad_hook.status_code == 401
    good_hook = client.post(
        "/api/webhooks/sheets",
        headers={"X-Relay-Webhook-Secret": "test-hook-secret-123"},
        json={
            "org_id": org_id,
            "spreadsheet_id": "sheet-hook",
            "rows": [["sku", "warehouse_code", "on_hand_qty", "reserved_qty", "safety_stock_qty"], ["SKU-1042", "WH-MAIN", "18", "0", "5"]],
        },
    )
    assert good_hook.status_code == 200
    assert good_hook.json()["changed_rows"] == 1

    # Check What Changed feed
    wc = client.get("/api/workspace/what-changed", headers=h).json()
    assert any(item["action"] == "SHEETS_SYNC_CHANGED" for item in wc)

    # Check Integrations catalog & test endpoint
    ints = client.get("/api/integrations", headers=h).json()
    assert any(i["key"] == "gemini" and i["status"] == "not_configured" for i in ints)
    t_gem = client.post("/api/integrations/gemini/test", headers=h).json()
    assert t_gem["status"] == "not_configured"

    # Daily briefing & public config
    assert client.get("/api/briefing/daily", headers=h).status_code == 200
    assert client.get("/api/config/public").status_code == 200


def test_universal_business_solver_multilingual_playbooks_and_parity(client: SyncASGIClient):
    from app.db import db_session
    from app.engine.sheets_sync import run_sheets_sync_for_org

    # 1. Pump manufacturer demo data: Hinglish factory fire + chips synonym -> affected products, orders, MILP action, NO requested_qty question
    demo_h = _auth(client, "admin")
    r1 = client.post(
        "/api/cases/analyze",
        headers=demo_h,
        json={"problem_text": "mere supplier ki factory me aag lag gayi, chips nahi aa rahe"},
    )
    assert r1.status_code == 200
    b1 = r1.json()["latest_brief"]["brief"]
    assert b1["badge_label"] == "AT RISK"
    assert b1["matched_sku"] == "COMP-CTRL-MC2"
    assert b1["matched_supplier"] == "SUP-SHEN-MC"
    assert b1["missing_fact"] is None
    assert "PUMP-IND-400" in b1["affected_products"]
    assert "PUMP-AGR-220" in b1["affected_products"]
    assert len(b1["affected_orders"]) >= 1
    assert b1["recommended_action"]["qty"] > 0

    # 2. New empty workspace: Hinglish kirana shop -> detects kirana, provisional brief, asks stock + daily sales;
    #    after entering "15 bags, 6 per day" calculates 2.5 days and gives Fastest/Cheapest/Balanced vs Do nothing
    reg = client.post(
        "/api/auth/register",
        json={
            "org_name": "Sharma Kirana Indore",
            "name": "Ramesh Sharma",
            "email": "ramesh@sharmakirana.test",
            "password": "password123",
        },
    )
    assert reg.status_code == 200
    org_id = reg.json()["user"]["org_id"]
    hk = {"Authorization": f"Bearer {reg.json()['token']}"}

    r2a = client.post(
        "/api/cases/analyze",
        headers=hk,
        json={"problem_text": "meri kirana dukaan me atta 2 din me khatam ho jayega, supplier ne delivery band kar di"},
    )
    assert r2a.status_code == 200
    case_id_2 = r2a.json()["id"]
    b2a = r2a.json()["latest_brief"]["brief"]
    assert b2a["language"] == "hinglish"
    assert b2a["business_profile"]["businessType"] == "retail shop"
    assert "Kirana" in b2a["understood_profile_line"]
    assert b2a["provisional"] is True
    assert "Based on your description" in b2a["provisional_label"]
    assert b2a["missing_fact"]["field"] == "inline_stock_and_usage"

    # Saved to workspace business profile -> reused on subsequent generic query
    bps = client.get("/api/workspace/business-profiles", headers=hk).json()
    assert bps["active"]["businessType"] == "retail shop"

    r2b = client.post(
        "/api/cases/analyze",
        headers=hk,
        json={
            "case_id": case_id_2,
            "problem_text": "meri kirana dukaan me atta 2 din me khatam ho jayega, supplier ne delivery band kar di",
            "assumptions": {"inline_numbers_text": "15 bags, 6 per day"},
        },
    )
    assert r2b.status_code == 200
    b2b = r2b.json()["latest_brief"]["brief"]
    assert b2b["days_of_stock"] == 2.5
    assert b2b["badge_label"] == "AT RISK"
    assert b2b["missing_fact"] is None
    alt_labels = " ".join(a["label"] for a in b2b["alternatives"])
    assert "FASTEST" in alt_labels and "CHEAPEST" in alt_labels and "BALANCED" in alt_labels and "DO NOTHING" in alt_labels

    # 3. Restaurant playbook: paneer missing today -> dishes affected, alternates, pause guidance
    r3 = client.post(
        "/api/cases/analyze",
        headers=hk,
        json={"problem_text": "Restaurant me paneer supplier nahi aaya aaj"},
    )
    assert r3.status_code == 200
    b3 = r3.json()["latest_brief"]["brief"]
    assert b3["business_profile"]["businessType"] == "restaurant/food"
    assert any("Paneer" in d for d in b3.get("affected_dishes", []))
    assert any("pause" in a["label"].lower() for a in b3["alternatives"])

    # 4. Pharmacy playbook: Dolo 650 out of stock -> same composition (Paracetamol 650 mg) + pharmacist note
    r4 = client.post(
        "/api/cases/analyze",
        headers=hk,
        json={"problem_text": "medical store me Dolo 650 ka stock khatam"},
    )
    assert r4.status_code == 200
    b4 = r4.json()["latest_brief"]["brief"]
    assert b4["business_profile"]["businessType"] == "pharmacy"
    assert "Paracetamol 650" in (b4.get("pharmacist_note") or "")
    assert "pharmacist" in (b4.get("pharmacist_note") or "").lower()

    # 5. Typo tolerance: "Shenzen Microtk band ho gaya" -> still matches Shenzhen supplier SUP-SHEN-MC
    r5 = client.post(
        "/api/cases/analyze",
        headers=demo_h,
        json={"problem_text": "Shenzen Microtk band ho gaya"},
    )
    assert r5.status_code == 200
    b5 = r5.json()["latest_brief"]["brief"]
    assert b5["matched_supplier"] == "SUP-SHEN-MC"
    assert b5["badge_label"] == "AT RISK"

    # 6. Google Sheet stock change -> saved case updates its verdict automatically
    client.post(
        "/api/connectors/sheets/configure",
        headers=hk,
        json={
            "spreadsheet_id": "sheet-kirana-01",
            "sheet_name": "Stock",
            "column_mapping": {"sku": "sku", "warehouse_code": "warehouse_code", "on_hand_qty": "on_hand_qty", "reserved_qty": "reserved_qty"},
            "schedule_minutes": 5,
        },
    )
    c6 = client.post(
        "/api/cases/analyze",
        headers=hk,
        json={"problem_text": "We need 50 bags of ATTA-10KG by Friday cutoff. How many to transfer?"},
    ).json()
    cid6 = c6["id"]
    sheet_rows = [
        ["sku", "warehouse_code", "on_hand_qty", "reserved_qty", "safety_stock_qty"],
        ["ATTA-10KG", "WH-MAIN", "20", "0", "10"],
        ["ATTA-10KG", "WH-BACKUP", "40", "0", "0"],
    ]
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly) VALUES (?, ?, 'WH-MAIN', 'Main Shop', 'Indore', 'India', 22.71, 75.85, 1)",
            (f"{org_id}-WH-MAIN", org_id),
        )
        run_sheets_sync_for_org(conn, org_id, fetch_rows_fn=lambda _id, _tab: sheet_rows)
    after_low = client.get(f"/api/cases/{cid6}", headers=hk).json()
    assert after_low["latest_brief"]["brief"]["recommended_action"]["qty"] == 30.0

    # Increase stock in Google Sheet from 20 -> 60 -> verdict flips to OK (0 transfer needed) automatically!
    sheet_rows[1][2] = "60"
    with db_session() as conn:
        sync_up = run_sheets_sync_for_org(conn, org_id, fetch_rows_fn=lambda _id, _tab: sheet_rows)
    assert cid6 in sync_up["updated_cases"]
    after_ok = client.get(f"/api/cases/{cid6}", headers=hk).json()
    assert after_ok["latest_brief"]["brief"]["badge_label"] == "OK"
    assert after_ok["latest_brief"]["brief"]["recommended_action"]["qty"] == 0.0

    # 7. Same problem in main analyzer and Ask Relay -> exact same numbers
    ask_res = client.post(
        "/api/ask-relay",
        headers=demo_h,
        json={"query": "mere supplier ki factory me aag lag gayi, chips nahi aa rahe"},
    )
    assert ask_res.status_code == 200
    ask_b = ask_res.json()["brief"]
    assert ask_b["matched_sku"] == b1["matched_sku"]
    assert ask_b["recommended_action"]["qty"] == b1["recommended_action"]["qty"]
    assert ask_b["affected_orders"] == b1["affected_orders"]
    assert ask_b["badge_label"] == b1["badge_label"]


def test_smart_file_upload_auto_understand_and_shortlist(client: SyncASGIClient):
    demo_h = _auth(client, "manager")
    csv_bytes = (
        b"SKU,Product_Name,Warehouse,Current_Stock,Safety_Stock,Daily_Demand,Open_Order_ID,Order_Qty,Order_Due_Days,Order_Priority,Primary_Supplier,Primary_Supplier_Status,Disruption_Days,Primary_Lead_Time_Days,Primary_Unit_Cost,Alternate_Supplier,Alternate_Supplier_Status,Alternate_Lead_Time_Days,Alternate_Unit_Cost,Alternate_Max_Capacity,Reallocation_Source_WH,Reallocation_Available_Qty,Reallocation_Transit_Days,Reallocation_Cost_Per_Unit\n"
        b"SKU-101,Microcontroller X1,WH-North,120,50,30,ORD-1001,150,5,High,Apex_Supply,DOWN,7,3,12.00,NovaTech_Alt,ACTIVE,4,15.50,500,WH-South,140,2,1.50\n"
        b"SKU-101,Microcontroller X1,WH-South,400,60,20,ORD-1002,100,5,Medium,Apex_Supply,DOWN,7,3,12.00,NovaTech_Alt,ACTIVE,4,15.50,500,None,0,0,0.00\n"
        b"SKU-102,Power PCB v2,WH-East,60,40,25,ORD-1003,125,5,Critical,Apex_Supply,DOWN,7,4,25.00,VoltBoard_Alt,ACTIVE,3,31.00,300,None,0,0,0.00\n"
        b"SKU-103,Thermal Sensor S4,WH-North,600,100,20,ORD-1004,140,7,Low,Apex_Supply,DOWN,7,3,8.00,Sensory_Alt,ACTIVE,5,10.50,1000,None,0,0,0.00\n"
        b"SKU-104,Lithium Cell Pack,WH-West,90,50,30,ORD-1005,120,4,Critical,Apex_Supply,DOWN,7,5,45.00,CellPower_Alt,ACTIVE,6,54.00,200,WH-East,50,3,3.00\n"
        b"SKU-104,Lithium Cell Pack,WH-East,280,50,15,ORD-1006,60,4,Medium,Apex_Supply,DOWN,7,5,45.00,CellPower_Alt,ACTIVE,6,54.00,200,None,0,0,0.00\n"
        b"SKU-105,Aluminum Chassis,WH-North,200,50,25,ORD-1007,100,4,Medium,MetalWorks_Inc,ACTIVE,0,4,18.00,AlloyFast_Alt,ACTIVE,2,22.00,400,None,0,0,0.00\n"
        b"SKU-106,Optical Lens L9,WH-West,40,30,15,ORD-1008,75,5,High,Apex_Supply,DOWN,7,4,30.00,OpticPrime_Alt,DOWN,5,36.00,0,None,0,0,0.00\n"
    )
    res = client.post(
        "/api/files/smart-analyze",
        headers=demo_h,
        data={"preferred_language": "hinglish"},
        files={"file": ("supply_data.csv", csv_bytes, "text/csv")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["row_count"] == 8
    assert body["sku_count"] == 6
    assert len(body["shortlisted"]) == 4
    assert len(body["safe_rows"]) == 4
    assert body["shortlisted"][0]["sku"] == "SKU-106"
    assert body["shortlisted"][0]["best_action_type"] == "NO_BACKUP"
    sku104 = next(r for r in body["shortlisted"] if r["sku"] == "SKU-104")
    assert sku104["best_action_type"] == "SPLIT_TRANSFER_AND_BACKUP"
    assert "en" in body["summaries"] and "hinglish" in body["summaries"] and "hi" in body["summaries"]

    # Follow-up question about SKU-104 via Ask Relay uses uploaded file automatically
    ask_file = client.post("/api/ask-relay", headers=demo_h, json={"query": "SKU-104 ke liye kya karein?"})
    assert ask_file.status_code == 200
    assert ask_file.json()["brief"]["matched_sku"] == "SKU-104"


def test_universal_dataset_default_and_short_history_fallback(client: SyncASGIClient):
    demo_h = _auth(client, "manager")
    client.post("/api/datasets/reset", headers=demo_h)

    res = client.get("/api/datasets/analysis", headers=demo_h)
    assert res.status_code == 200
    body = res.json()
    assert body["datasets"]["sales"]["source"] == "default"
    assert body["datasets"]["inventory"]["source"] == "default"
    assert body["datasets"]["suppliers"]["source"] == "default"
    assert body["model"]["model_type"] == "GradientBoosting"
    assert body["model"]["fallback_used"] is False
    assert body["model"]["history_days"] >= 14
    assert body["model"]["mae"] >= 0
    assert len(body["model"]["actual_vs_predicted"]) > 0
    assert len(body["risk_table"]) > 0
    assert len(body["available_suppliers"]) > 0

    # Short < 14 day sales upload triggers moving-average fallback + warning
    short_rows = ["date,product,quantity,location"]
    for d in range(1, 9):
        short_rows.append(f"2026-10-{d:02d},TEST-SKU,25,WH-A")
    short_csv = "\n".join(short_rows).encode("utf-8")
    up_short = client.post(
        "/api/datasets/upload",
        headers=demo_h,
        data={"kind": "sales"},
        files={"file": ("short_sales.csv", short_csv, "text/csv")},
    )
    assert up_short.status_code == 200
    short_analysis = up_short.json()["analysis"]
    assert short_analysis["datasets"]["sales"]["source"] == "uploaded"
    assert short_analysis["model"]["fallback_used"] is True
    assert short_analysis["model"]["model_type"] == "MovingAverageFallback"
    assert "14 days" in (short_analysis["model"]["warning"] or "")

    client.post("/api/datasets/reset", headers=demo_h)


def test_universal_dataset_custom_different_columns_and_disruption_flow(client: SyncASGIClient):
    demo_h = _auth(client, "manager")
    client.post("/api/datasets/reset", headers=demo_h)

    # Second, differently-named dataset (sales starts with obscure column 'col_a' to exercise manual mapping)
    sales_lines = ["col_a,item,units_sold,store"]
    for i in range(28):
        day = f"2026-09-{(i % 28) + 1:02d}"
        sales_lines.append(f"{day},MILK-1L,{40 + (i % 5) * 4},STORE-NORTH")
        sales_lines.append(f"{day},MILK-1L,{10 + (i % 3)},STORE-SOUTH")
    sales_csv = "\n".join(sales_lines).encode("utf-8")

    # 1. Upload with ambiguous column -> missing_required contains "date"
    up1 = client.post(
        "/api/datasets/upload",
        headers=demo_h,
        data={"kind": "sales"},
        files={"file": ("retail_demand.csv", sales_csv, "text/csv")},
    )
    assert up1.status_code == 200
    assert "date" in up1.json()["dataset"]["missing_required"]

    # 2. Apply manual column mapping dropdown fix
    mapped = client.post(
        "/api/datasets/mapping",
        headers=demo_h,
        json={
            "kind": "sales",
            "mapping": {"date": "col_a", "product": "item", "quantity": "units_sold", "location": "store"},
        },
    )
    assert mapped.status_code == 200
    assert mapped.json()["dataset"]["missing_required"] == []

    # 3. Upload differently-named Inventory & Suppliers CSVs (auto-detected columns)
    inv_csv = (
        b"item,store,quantity_available\n"
        b"MILK-1L,STORE-NORTH,80\n"
        b"MILK-1L,STORE-SOUTH,350\n"
    )
    sup_csv = (
        b"vendor,delivery_days,price,rating,status\n"
        b"Metro Wholesale,5,42,0.88,active\n"
        b"FastDairy Co,2,45,0.95,active\n"
        b"BudgetFarm Ltd,6,35,0.80,active\n"
    )
    assert (
        client.post(
            "/api/datasets/upload",
            headers=demo_h,
            data={"kind": "inventory"},
            files={"file": ("store_stock.csv", inv_csv, "text/csv")},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/datasets/upload",
            headers=demo_h,
            data={"kind": "suppliers"},
            files={"file": ("vendor_list.csv", sup_csv, "text/csv")},
        ).status_code
        == 200
    )

    # 4. Run disruption against "Metro Wholesale" for 10 days
    dis = client.get(
        "/api/datasets/analysis?disrupted_supplier=Metro+Wholesale&disruption_days=10",
        headers=demo_h,
    )
    assert dis.status_code == 200
    data = dis.json()
    assert data["model"]["model_type"] == "GradientBoosting"
    assert data["model"]["fallback_used"] is False
    assert data["model"]["history_days"] >= 14
    assert data["model"]["train_rows"] > 0 and data["model"]["test_rows"] > 0
    assert len(data["model"]["actual_vs_predicted"]) == 6

    north_risk = next(r for r in data["risk_table"] if r["location"] == "STORE-NORTH")
    assert north_risk["shortfall_units"] > 0
    assert north_risk["risk_level"] in ("critical", "high")
    assert len(data["reallocation_suggestions"]) >= 1
    assert data["reallocation_suggestions"][0]["from_location"] == "STORE-SOUTH"
    assert data["reallocation_suggestions"][0]["to_location"] == "STORE-NORTH"

    # Verify alternate supplier ranking formula excludes disrupted supplier and ranks FastDairy vs BudgetFarm
    alt_names = [s["supplier"] for s in data["ranked_alternate_suppliers"]]
    assert "Metro Wholesale" not in alt_names
    assert set(alt_names) == {"FastDairy Co", "BudgetFarm Ltd"}
    for s in data["ranked_alternate_suppliers"]:
        expected_score = round(0.4 * s["reliability"] + 0.3 * s["norm_inv_lead_time"] + 0.3 * s["norm_inv_cost"], 4)
        assert s["score"] == expected_score

    # 5. Approve & reject recommendations
    assert len(data["recommendations"]) >= 1
    rec0 = data["recommendations"][0]
    dec_ok = client.post(
        "/api/datasets/decisions",
        headers=demo_h,
        json={
            "recommendation_key": rec0["key"],
            "product": rec0["product"],
            "location": rec0["location"],
            "action_label": rec0["action_label"],
            "qty": rec0["qty"],
            "status": "approved",
        },
    )
    assert dec_ok.status_code == 200
    updated_rec0 = next(r for r in dec_ok.json()["analysis"]["recommendations"] if r["key"] == rec0["key"])
    assert updated_rec0["decision_status"] == "approved"

    dec_rej = client.post(
        "/api/datasets/decisions",
        headers=demo_h,
        json={
            "recommendation_key": rec0["key"],
            "product": rec0["product"],
            "location": rec0["location"],
            "action_label": rec0["action_label"],
            "qty": rec0["qty"],
            "status": "rejected",
        },
    )
    assert dec_rej.status_code == 200
    updated_rec0_rej = next(r for r in dec_rej.json()["analysis"]["recommendations"] if r["key"] == rec0["key"])
    assert updated_rec0_rej["decision_status"] == "rejected"

    client.post("/api/datasets/reset", headers=demo_h)


def test_trained_fmcg_combined_data_csv_end_to_end(client: SyncASGIClient):
    from pathlib import Path

    demo_h = _auth(client, "manager")
    client.post("/api/datasets/reset", headers=demo_h)
    ref_csv = (Path(__file__).resolve().parent.parent / "app" / "data" / "trained_supply_reference.csv").read_bytes()

    # 1. Smart analyze on combined daily 3,240-row CSV collapses into 36 unique SKU-warehouses
    smart = client.post(
        "/api/files/smart-analyze",
        headers=demo_h,
        data={"preferred_language": "hinglish"},
        files={"file": ("data.csv", ref_csv, "text/csv")},
    )
    assert smart.status_code == 200
    sb = smart.json()
    assert sb["row_count"] == 36
    assert len(sb["shortlisted"]) >= 4
    short_skus = [r["sku"] for r in sb["shortlisted"]]
    assert "P07" in short_skus or "P06" in short_skus

    # 2. Universal dataset upload auto-extracts stock, suppliers (weeks->days), pipe quotes, and trains GradientBoosting
    up = client.post(
        "/api/datasets/upload",
        headers=demo_h,
        data={"kind": "sales"},
        files={"file": ("data.csv", ref_csv, "text/csv")},
    )
    assert up.status_code == 200
    body = up.json()["analysis"]
    assert body["model"]["model_type"] == "GradientBoosting"
    assert body["model"]["fallback_used"] is False
    assert body["model"]["history_days"] == 90
    assert body["model"]["mae"] < 2.5
    assert "Sev pouch::Rau" in (body["model"].get("spike_factors") or {}) or len(body["risk_table"]) == 36

    # 3. Disrupt Narmada Provisions -> Roasted chana at Rau gets transfer & alternate quote recommendations
    dis = client.get(
        "/api/datasets/analysis?disrupted_supplier=Narmada+Provisions&disruption_days=7",
        headers=demo_h,
    )
    assert dis.status_code == 200
    dis_body = dis.json()
    chana = next(r for r in dis_body["risk_table"] if r["product"] == "Roasted chana" and r["location"] == "Rau")
    assert chana["shortfall_units"] > 0
    assert any("Pithampur" in rec["action_label"] or "Malwa Pantry" in rec["action_label"] for rec in dis_body["recommendations"])

    client.post("/api/datasets/reset", headers=demo_h)
