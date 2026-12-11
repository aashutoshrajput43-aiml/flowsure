from __future__ import annotations

import asyncio
import hmac
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from .auth import (
    create_session,
    delete_session,
    get_current_user,
    get_optional_user,
    get_user_from_token,
    require_internal_user,
    require_roles,
    verify_password,
)
from .db import db_session, init_db
from .engine.cases import (
    _row_to_business_profile,
    evaluate_case_brief,
    get_case_with_versions,
    get_workspace_business_profile,
    recalculate_active_cases,
    save_case_and_version,
    save_workspace_business_profile,
)
from .engine.file_analyzer import (
    analyze_uploaded_file,
    commit_file_analysis_to_workspace,
    get_latest_uploaded_file_analysis,
    save_uploaded_file_snapshot,
)
from .engine.forecast import (
    forecast_demand,
    run_single_supplier_stress_test,
    supplier_resilience_analytics,
)
from .engine.importer import (
    TEMPLATE_GUIDE,
    commit_import,
    generate_blank_template,
    validate_and_preview_import,
)
from .engine.optimizer import revalidate_modified_option
from .engine.reports import generate_report_csv, generate_report_pdf
from .engine.sheets_sync import (
    EVENT_BUS,
    build_google_oauth_url,
    exchange_google_oauth_code,
    run_sheets_sync_for_org,
    start_sheets_scheduler,
    verify_oauth_state,
)
from .engine.simulator import (
    capture_org_snapshot,
    run_deterministic_fixture,
    simulate_scenario,
)
from .engine.universal_ml import (
    clear_custom_datasets,
    record_custom_decision_action,
    run_universal_disruption,
    save_custom_dataset,
    update_custom_dataset_mapping,
)
from .models import (
    BusinessProfileUpsertRequest,
    DecisionActionRequest,
    DecisionModifyRequest,
    DecisionSubmitRequest,
    DemoSwitchRequest,
    DeterministicFixtureRequest,
    LoginRequest,
    ManualStockEntryRequest,
    RegisterRequest,
    ScenarioEvent,
    ScenarioInput,
    UserOut,
)
from .seed import create_empty_workspace, ensure_seeded, reset_demo_org
from .services.config import get_env
from .services.gemini_ai import is_gemini_configured, polish_grounded_text, transcribe_audio_gemini
from .services.integrations import (
    fetch_supplier_news,
    fetch_supplier_weather,
    geocode_address,
    get_integrations_overview,
    send_alert_channel,
    test_integration_connection,
)

app = FastAPI(title="Relay Supply Planning API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_SEEDED_ONCE = False


def _ensure_initialized() -> None:
    global _SEEDED_ONCE
    if _SEEDED_ONCE:
        return
    init_db()
    ensure_seeded()
    _SEEDED_ONCE = True


@app.on_event("startup")
def _startup() -> None:
    _ensure_initialized()
    if not (os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")):
        start_sheets_scheduler()


@app.middleware("http")
async def _cold_start_seed_middleware(request: Request, call_next):
    _ensure_initialized()
    return await call_next(request)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _audit(
    conn,
    *,
    org_id: str,
    actor_id: str,
    actor_role: str,
    action: str,
    entity_type: str,
    entity_id: str,
    scenario_version: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (id, org_id, actor_id, actor_role, action, entity_type, entity_id, scenario_version, details_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"AUD-{uuid.uuid4().hex[:12]}",
            org_id,
            actor_id,
            actor_role,
            action,
            entity_type,
            entity_id,
            scenario_version,
            json.dumps(details or {}),
            _now(),
        ),
    )


def _row_to_scenario(row) -> ScenarioInput:
    keys = row.keys()
    pinned_snap = row["pinned_snapshot_json"] if "pinned_snapshot_json" in keys else None
    pinned_ver = row["pinned_dataset_version"] if "pinned_dataset_version" in keys else None
    return ScenarioInput(
        id=row["id"],
        name=row["name"],
        description=row["description"],
        preset_type=row["preset_type"],
        horizon_start=row["horizon_start"],
        horizon_days=int(row["horizon_days"]),
        events=[ScenarioEvent(**e) for e in json.loads(row["events_json"])],
        demand_multiplier=float(row["demand_multiplier"]),
        parent_scenario_id=row["parent_scenario_id"],
        version=int(row["version"]),
        pinned_dataset_version=pinned_ver,
        is_pinned=bool(pinned_snap),
        is_active=bool(row["is_active"]),
        is_baseline=bool(row["is_baseline"]),
    )


# ---------------------------------------------------------------------------
# Health & Auth
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "relay-api", "version": "1.0.0"}


@app.post("/api/auth/register")
def register(req: RegisterRequest) -> dict[str, Any]:
    """Create a brand-new empty organization workspace (zero sample data)."""
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE lower(email) = lower(?)", (req.email.strip(),)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        org_id = f"org-{uuid.uuid4().hex[:10]}"
        uid = create_empty_workspace(
            conn,
            org_id=org_id,
            org_name=req.org_name.strip() or "My Manufacturing Workspace",
            owner_email=req.email,
            owner_name=req.name,
            password=req.password,
            role="admin",
        )
    token = create_session(uid, org_id, "admin", None)
    user = UserOut(
        id=uid,
        org_id=org_id,
        email=req.email.strip().lower(),
        name=req.name.strip(),
        role="admin",
        supplier_id=None,
        is_demo_org=False,
    )
    return {"token": token, "user": user.model_dump()}


@app.post("/api/auth/login")
def login(req: LoginRequest) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT u.*, o.is_demo FROM users u
            JOIN organizations o ON o.id = u.org_id
            WHERE lower(u.email) = lower(?)
            """,
            (req.email.strip(),),
        ).fetchone()
        if not row or not verify_password(req.password, row["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
        token = create_session(row["id"], row["org_id"], row["role"], row["supplier_id"])
        user = UserOut(
            id=row["id"],
            org_id=row["org_id"],
            email=row["email"],
            name=row["name"],
            role=row["role"],
            supplier_id=row["supplier_id"],
            is_demo_org=bool(row["is_demo"]),
        )
        return {"token": token, "user": user.model_dump()}


@app.post("/api/auth/demo-session")
def demo_session(req: DemoSwitchRequest) -> dict[str, Any]:
    """
    Isolated presentation demo login/role switch.
    Strictly scoped to org-demo (is_demo = 1); NEVER issues sessions for org-live.
    """
    with db_session() as conn:
        if req.role == "supplier":
            sup = req.supplier_id or "SUP-SHEN-MC"
            row = conn.execute(
                "SELECT u.*, o.is_demo FROM users u JOIN organizations o ON o.id = u.org_id WHERE u.org_id = 'org-demo' AND u.role = 'supplier' AND u.supplier_id = ?",
                (sup,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT u.*, o.is_demo FROM users u JOIN organizations o ON o.id = u.org_id WHERE u.org_id = 'org-demo' AND u.role = ?",
                (req.role,),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Demo persona not found.")
        token = create_session(row["id"], row["org_id"], row["role"], row["supplier_id"])
        user = UserOut(
            id=row["id"],
            org_id=row["org_id"],
            email=row["email"],
            name=row["name"],
            role=row["role"],
            supplier_id=row["supplier_id"],
            is_demo_org=True,
        )
        return {"token": token, "user": user.model_dump()}


@app.post("/api/auth/logout")
def logout(
    user: UserOut = Depends(get_current_user),
    authorization: Optional[str] = Header(default=None),
) -> dict[str, str]:
    if authorization and authorization.startswith("Bearer "):
        delete_session(authorization.removeprefix("Bearer ").strip())
    return {"status": "signed_out"}


@app.get("/api/auth/me")
def me(user: UserOut = Depends(get_current_user)) -> UserOut:
    return user


@app.post("/api/demo/reset")
def reset_demo(user: UserOut = Depends(get_current_user)) -> dict[str, Any]:
    """Resets ONLY the isolated org-demo sandbox. Never touches org-live."""
    if not user.is_demo_org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo reset is restricted to the isolated presentation demo workspace.",
        )
    reset_demo_org()
    return {"status": "reset_complete", "org_id": "org-demo", "live_org_untouched": True}


# ---------------------------------------------------------------------------
# Deterministic Acceptance Fixture
# ---------------------------------------------------------------------------
@app.post("/api/simulation/deterministic-fixture")
def deterministic_fixture(
    req: DeterministicFixtureRequest,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    return run_deterministic_fixture(req)


# ---------------------------------------------------------------------------
# Scenarios & Simulation
# ---------------------------------------------------------------------------
@app.get("/api/scenarios")
def list_scenarios(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM scenarios WHERE org_id = ? ORDER BY is_baseline DESC, updated_at DESC",
            (user.org_id,),
        ).fetchall()
        return [_row_to_scenario(r).model_dump() for r in rows]


@app.post("/api/scenarios")
def save_scenario(
    sc: ScenarioInput,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        sc_id = sc.id or f"{user.org_id}-SCN-{uuid.uuid4().hex[:8].upper()}"
        existing = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (sc_id, user.org_id)
        ).fetchone()
        now = _now()
        snap = capture_org_snapshot(conn, user.org_id)
        snap_json = json.dumps(snap)
        snap_ver = snap["dataset_version"]
        if existing:
            new_ver = int(existing["version"]) + 1
            conn.execute(
                """
                UPDATE scenarios
                SET name = ?, description = ?, preset_type = ?, horizon_start = ?, horizon_days = ?,
                    events_json = ?, demand_multiplier = ?, version = ?, pinned_snapshot_json = ?,
                    pinned_dataset_version = ?, updated_at = ?
                WHERE id = ? AND org_id = ?
                """,
                (
                    sc.name,
                    sc.description,
                    sc.preset_type,
                    sc.horizon_start,
                    sc.horizon_days,
                    json.dumps([e.model_dump() for e in sc.events]),
                    sc.demand_multiplier,
                    new_ver,
                    snap_json,
                    snap_ver,
                    now,
                    sc_id,
                    user.org_id,
                ),
            )
            # Invalidate stale approvals when scenario material parameters change
            conn.execute(
                """
                UPDATE decisions SET status = 'stale'
                WHERE org_id = ? AND scenario_id = ? AND scenario_version < ? AND status IN ('proposed', 'pending_manager')
                """,
                (user.org_id, sc_id, new_ver),
            )
            _audit(
                conn,
                org_id=user.org_id,
                actor_id=user.id,
                actor_role=user.role,
                action="SCENARIO_UPDATED",
                entity_type="scenario",
                entity_id=sc_id,
                scenario_version=new_ver,
                details={"name": sc.name, "events_count": len(sc.events), "demand_multiplier": sc.demand_multiplier, "pinned_dataset_version": snap_ver},
            )
        else:
            new_ver = 1
            if sc.is_active:
                conn.execute("UPDATE scenarios SET is_active = 0 WHERE org_id = ?", (user.org_id,))
            conn.execute(
                """
                INSERT INTO scenarios (
                    id, org_id, name, description, preset_type, horizon_start, horizon_days,
                    events_json, demand_multiplier, parent_scenario_id, version, pinned_snapshot_json,
                    pinned_dataset_version, is_active, is_baseline, created_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    sc_id,
                    user.org_id,
                    sc.name,
                    sc.description,
                    sc.preset_type,
                    sc.horizon_start,
                    sc.horizon_days,
                    json.dumps([e.model_dump() for e in sc.events]),
                    sc.demand_multiplier,
                    sc.parent_scenario_id,
                    new_ver,
                    snap_json,
                    snap_ver,
                    1 if sc.is_active else 0,
                    user.id,
                    now,
                ),
            )
            _audit(
                conn,
                org_id=user.org_id,
                actor_id=user.id,
                actor_role=user.role,
                action="SCENARIO_CREATED",
                entity_type="scenario",
                entity_id=sc_id,
                scenario_version=new_ver,
                details={"name": sc.name},
            )
        row = conn.execute("SELECT * FROM scenarios WHERE id = ?", (sc_id,)).fetchone()
        return _row_to_scenario(row).model_dump()


@app.post("/api/scenarios/{scenario_id}/duplicate")
def duplicate_scenario(
    scenario_id: str,
    name: Optional[str] = None,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        src = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (scenario_id, user.org_id)
        ).fetchone()
        if not src:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        new_id = f"{user.org_id}-SCN-{uuid.uuid4().hex[:8].upper()}"
        new_name = name or f"{src['name']} (Copy)"
        now = _now()
        conn.execute(
            """
            INSERT INTO scenarios (
                id, org_id, name, description, preset_type, horizon_start, horizon_days,
                events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?, ?)
            """,
            (
                new_id,
                user.org_id,
                new_name,
                src["description"],
                src["preset_type"],
                src["horizon_start"],
                src["horizon_days"],
                src["events_json"],
                src["demand_multiplier"],
                scenario_id,
                user.id,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM scenarios WHERE id = ?", (new_id,)).fetchone()
        return _row_to_scenario(row).model_dump()


@app.post("/api/scenarios/{scenario_id}/activate")
def activate_scenario(
    scenario_id: str,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (scenario_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        conn.execute("UPDATE scenarios SET is_active = 0 WHERE org_id = ?", (user.org_id,))
        conn.execute("UPDATE scenarios SET is_active = 1 WHERE id = ? AND org_id = ?", (scenario_id, user.org_id))
        updated = conn.execute("SELECT * FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
        return _row_to_scenario(updated).model_dump()


@app.post("/api/scenarios/{scenario_id}/rerun-latest")
def rerun_scenario_on_latest(
    scenario_id: str,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    """Explicitly re-pin a saved scenario onto the latest live operational snapshot."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (scenario_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        snap = capture_org_snapshot(conn, user.org_id)
        new_ver = int(row["version"]) + 1
        now = _now()
        conn.execute(
            """
            UPDATE scenarios
            SET pinned_snapshot_json = ?, pinned_dataset_version = ?, version = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (json.dumps(snap), snap["dataset_version"], new_ver, now, scenario_id, user.org_id),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="SCENARIO_RERUN_ON_LATEST",
            entity_type="scenario",
            entity_id=scenario_id,
            scenario_version=new_ver,
            details={"pinned_dataset_version": snap["dataset_version"]},
        )
        updated = _row_to_scenario(conn.execute("SELECT * FROM scenarios WHERE id = ?", (scenario_id,)).fetchone())
        return simulate_scenario(conn, user.org_id, updated).model_dump()


@app.post("/api/simulate")
def run_simulation(
    sc: Optional[ScenarioInput] = None,
    scenario_id: Optional[str] = Query(default=None),
    include_options: bool = Query(default=True),
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        if sc is None:
            if scenario_id:
                row = conn.execute(
                    "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (scenario_id, user.org_id)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)
                ).fetchone()
                if not row:
                    row = conn.execute(
                        "SELECT * FROM scenarios WHERE org_id = ? LIMIT 1", (user.org_id,)
                    ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="No active scenario found.")
            sc = _row_to_scenario(row)
        result = simulate_scenario(conn, user.org_id, sc, include_options=include_options)
        return result.model_dump()


@app.get("/api/scenarios/compare")
def compare_scenarios(
    left_id: str,
    right_id: str,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        r_left = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (left_id, user.org_id)
        ).fetchone()
        r_right = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (right_id, user.org_id)
        ).fetchone()
        if not r_left or not r_right:
            raise HTTPException(status_code=404, detail="One or both scenarios not found.")
        s_left = _row_to_scenario(r_left)
        s_right = _row_to_scenario(r_right)
        # Enforce identical horizon snapshot for fair comparison
        s_right.horizon_start = s_left.horizon_start
        s_right.horizon_days = s_left.horizon_days
        sim_left = simulate_scenario(conn, user.org_id, s_left, include_options=False)
        sim_right = simulate_scenario(conn, user.org_id, s_right, include_options=False)
        return {
            "left": sim_left.model_dump(),
            "right": sim_right.model_dump(),
            "deltas": {
                "revenue_at_risk_diff": round(sim_right.kpis.revenue_at_risk - sim_left.kpis.revenue_at_risk, 2),
                "incremental_cost_diff": round(sim_right.kpis.incremental_cost - sim_left.kpis.incremental_cost, 2),
                "co2_diff": round(sim_right.kpis.total_co2_kg_action - sim_left.kpis.total_co2_kg_action, 2),
                "exposed_orders_diff": sim_right.kpis.exposed_orders_count - sim_left.kpis.exposed_orders_count,
            },
        }


# ---------------------------------------------------------------------------
# Decisions, Approvals, Modify/Revalidate, Compensating Undo, Preferences
# ---------------------------------------------------------------------------
def _update_preference_weights(conn, org_id: str, option_code: str, approved: bool) -> None:
    row = conn.execute("SELECT * FROM preference_weights WHERE org_id = ?", (org_id,)).fetchone()
    if not row:
        return
    wc, ws, we = float(row["w_cost"]), float(row["w_service"]), float(row["w_co2"])
    app_c = int(row["approvals_count"]) + (1 if approved else 0)
    rej_c = int(row["rejections_count"]) + (0 if approved else 1)
    step = 0.04 if approved else -0.03
    if option_code == "FASTEST":
        ws += step
    elif option_code == "CHEAPEST":
        wc += step
    elif option_code == "BALANCED":
        we += step * 0.5
        ws += step * 0.5
    # Clamp & renormalize so preference learning never breaks bounds [0.10, 0.70]
    wc = max(0.10, min(0.70, wc))
    ws = max(0.10, min(0.70, ws))
    we = max(0.05, min(0.50, we))
    tot = wc + ws + we
    wc, ws, we = round(wc / tot, 3), round(ws / tot, 3), round(we / tot, 3)

    hist = json.loads(row["history_influence_json"] or "[]")
    hist.append(
        {
            "timestamp": _now(),
            "option_code": option_code,
            "outcome": "approved" if approved else "rejected",
            "resulting_weights": {"cost": wc, "service": ws, "co2": we},
        }
    )
    conn.execute(
        """
        UPDATE preference_weights
        SET w_cost = ?, w_service = ?, w_co2 = ?, approvals_count = ?, rejections_count = ?,
            history_influence_json = ?, updated_at = ?
        WHERE org_id = ?
        """,
        (wc, ws, we, app_c, rej_c, json.dumps(hist[-20:]), _now(), org_id),
    )


@app.get("/api/decisions")
def list_decisions(
    scenario_id: Optional[str] = None,
    user: UserOut = Depends(require_internal_user),
) -> list[dict[str, Any]]:
    with db_session() as conn:
        if scenario_id:
            rows = conn.execute(
                "SELECT * FROM decisions WHERE org_id = ? AND scenario_id = ? ORDER BY created_at DESC",
                (user.org_id, scenario_id),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM decisions WHERE org_id = ? ORDER BY created_at DESC",
                (user.org_id,),
            ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/decisions")
def submit_decision(
    req: DecisionSubmitRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        if req.idempotency_key:
            dup = conn.execute(
                "SELECT * FROM decisions WHERE org_id = ? AND idempotency_key = ?",
                (user.org_id, req.idempotency_key),
            ).fetchone()
            if dup:
                return dict(dup)

        sc_row = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (req.scenario_id, user.org_id)
        ).fetchone()
        if not sc_row:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        sc = _row_to_scenario(sc_row)

        if req.action_type == "do_nothing":
            pricing = {
                "computed_cost": 0.0,
                "computed_margin_effect": 0.0,
                "computed_co2_kg": 0.0,
                "computed_delivery_date": None,
                "required_role": "planner",
            }
        else:
            try:
                pricing = revalidate_modified_option(
                    conn=conn,
                    org_id=user.org_id,
                    horizon_start=sc.horizon_start,
                    sku=req.sku,
                    target_warehouse=req.target_warehouse,
                    action_type=req.action_type,
                    supplier_code=req.supplier_code,
                    source_warehouse=req.source_warehouse,
                    qty=req.qty,
                    transport_mode=req.transport_mode,
                    events=sc.events,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        req_role = pricing["required_role"]

        # Check auto-approval rule (disabled by default)
        rule = conn.execute(
            "SELECT * FROM approval_rules WHERE org_id = ? AND enabled = 1 LIMIT 1",
            (user.org_id,),
        ).fetchone()
        auto_approved = False
        if rule and pricing["computed_cost"] <= float(rule["max_incremental_cost"]) and req_role == "planner":
            auto_approved = True

        # If submitted by manager/admin, or planner within planner threshold / auto-rule -> can approve directly or enter pending_manager
        if req_role == "manager" and user.role == "planner":
            dec_status = "pending_manager"
            approved_by = None
        elif auto_approved or user.role in ("manager", "admin") or req_role == "planner":
            dec_status = "approved"
            approved_by = "auto_rule" if auto_approved else user.id
        else:
            dec_status = "pending_manager"
            approved_by = None

        dec_id = f"DEC-{uuid.uuid4().hex[:8].upper()}"
        now = _now()
        conn.execute(
            """
            INSERT INTO decisions (
                id, org_id, scenario_id, scenario_version, shortage_key, option_code, option_label,
                action_type, supplier_code, source_warehouse, target_warehouse, sku, qty, transport_mode,
                computed_cost, computed_margin_effect, computed_co2_kg, computed_delivery_date, computed_late_units,
                required_role, status, reason, evidence_json, created_by, approved_by, parent_decision_id,
                idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                dec_id,
                user.org_id,
                req.scenario_id,
                sc.version,
                req.shortage_key,
                req.option_code,
                req.option_label,
                req.action_type,
                req.supplier_code,
                req.source_warehouse,
                req.target_warehouse,
                req.sku,
                req.qty,
                req.transport_mode,
                pricing["computed_cost"],
                pricing["computed_margin_effect"],
                pricing["computed_co2_kg"],
                pricing["computed_delivery_date"],
                req_role,
                dec_status,
                req.reason,
                json.dumps({"auto_approved": auto_approved, "validated_at": now}),
                user.id,
                approved_by,
                req.idempotency_key,
                now,
            ),
        )
        if dec_status == "approved":
            _update_preference_weights(conn, user.org_id, req.option_code, approved=True)

        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action=f"DECISION_{dec_status.upper()}",
            entity_type="decision",
            entity_id=dec_id,
            scenario_version=sc.version,
            details={"qty": req.qty, "cost": pricing["computed_cost"], "required_role": req_role, "reason": req.reason},
        )
        row = conn.execute("SELECT * FROM decisions WHERE id = ?", (dec_id,)).fetchone()
        return dict(row)


@app.post("/api/decisions/{decision_id}/approve")
def approve_decision(
    decision_id: str,
    req: DecisionActionRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM decisions WHERE id = ? AND org_id = ?", (decision_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found.")
        if row["status"] == "approved":
            return dict(row)  # Idempotent retry
        if row["status"] in ("rejected", "undone", "stale"):
            raise HTTPException(status_code=409, detail=f"Cannot approve decision in '{row['status']}' state.")
        if row["required_role"] == "manager" and user.role == "planner":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Incremental cost exceeds ₹1,00,000 threshold; Manager or Admin approval is required.",
            )

        # Check scenario version staleness
        sc = conn.execute("SELECT version FROM scenarios WHERE id = ?", (row["scenario_id"],)).fetchone()
        if sc and int(sc["version"]) != int(row["scenario_version"]):
            conn.execute("UPDATE decisions SET status = 'stale' WHERE id = ?", (decision_id,))
            raise HTTPException(
                status_code=409,
                detail="Scenario changed since proposal; stale approval invalidated. Revalidate option first.",
            )

        conn.execute(
            "UPDATE decisions SET status = 'approved', approved_by = ?, reason = COALESCE(NULLIF(?, ''), reason) WHERE id = ?",
            (user.id, req.reason, decision_id),
        )
        _update_preference_weights(conn, user.org_id, row["option_code"], approved=True)
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="DECISION_APPROVED",
            entity_type="decision",
            entity_id=decision_id,
            scenario_version=int(row["scenario_version"]),
            details={"reason": req.reason, "cost": row["computed_cost"]},
        )
        return dict(conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone())


@app.post("/api/decisions/{decision_id}/reject")
def reject_decision(
    decision_id: str,
    req: DecisionActionRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM decisions WHERE id = ? AND org_id = ?", (decision_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found.")
        if row["status"] == "rejected":
            return dict(row)
        conn.execute(
            "UPDATE decisions SET status = 'rejected', reason = ? WHERE id = ?",
            (req.reason or "Rejected by reviewer", decision_id),
        )
        _update_preference_weights(conn, user.org_id, row["option_code"], approved=False)
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="DECISION_REJECTED",
            entity_type="decision",
            entity_id=decision_id,
            scenario_version=int(row["scenario_version"]),
            details={"reason": req.reason},
        )
        return dict(conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone())


@app.post("/api/decisions/{decision_id}/modify")
def modify_decision(
    decision_id: str,
    req: DecisionModifyRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM decisions WHERE id = ? AND org_id = ?", (decision_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found.")
        sc_row = conn.execute("SELECT * FROM scenarios WHERE id = ?", (row["scenario_id"],)).fetchone()
        sc = _row_to_scenario(sc_row)

        try:
            pricing = revalidate_modified_option(
                conn=conn,
                org_id=user.org_id,
                horizon_start=sc.horizon_start,
                sku=row["sku"],
                target_warehouse=row["target_warehouse"],
                action_type=row["action_type"],
                supplier_code=req.supplier_code if req.supplier_code is not None else row["supplier_code"],
                source_warehouse=req.source_warehouse if req.source_warehouse is not None else row["source_warehouse"],
                qty=req.qty,
                transport_mode=req.transport_mode,
                events=sc.events,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # Material change invalidates prior approval!
        new_status = "pending_manager" if (pricing["required_role"] == "manager" and user.role == "planner") else "proposed"
        conn.execute(
            """
            UPDATE decisions
            SET supplier_code = ?, source_warehouse = ?, qty = ?, transport_mode = ?,
                computed_cost = ?, computed_margin_effect = ?, computed_co2_kg = ?,
                computed_delivery_date = ?, required_role = ?, status = ?, approved_by = NULL,
                scenario_version = ?, reason = COALESCE(NULLIF(?, ''), reason)
            WHERE id = ?
            """,
            (
                req.supplier_code if req.supplier_code is not None else row["supplier_code"],
                req.source_warehouse if req.source_warehouse is not None else row["source_warehouse"],
                req.qty,
                req.transport_mode,
                pricing["computed_cost"],
                pricing["computed_margin_effect"],
                pricing["computed_co2_kg"],
                pricing["computed_delivery_date"],
                pricing["required_role"],
                new_status,
                sc.version,
                req.reason,
                decision_id,
            ),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="DECISION_MODIFIED_REVALIDATED",
            entity_type="decision",
            entity_id=decision_id,
            scenario_version=sc.version,
            details={"new_qty": req.qty, "new_cost": pricing["computed_cost"], "new_status": new_status},
        )
        return dict(conn.execute("SELECT * FROM decisions WHERE id = ?", (decision_id,)).fetchone())


@app.post("/api/decisions/{decision_id}/undo")
def undo_decision(
    decision_id: str,
    req: DecisionActionRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    """
    Compensating undo: preserves original history immutably and appends a compensating
    reversal decision entry (distinct from external ERP PO cancellation).
    """
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM decisions WHERE id = ? AND org_id = ?", (decision_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Decision not found.")
        if row["status"] != "approved":
            raise HTTPException(status_code=400, detail="Only approved simulation decisions can be undone via compensating entry.")

        conn.execute("UPDATE decisions SET status = 'undone' WHERE id = ?", (decision_id,))
        comp_id = f"DEC-UNDO-{uuid.uuid4().hex[:6].upper()}"
        now = _now()
        conn.execute(
            """
            INSERT INTO decisions (
                id, org_id, scenario_id, scenario_version, shortage_key, option_code, option_label,
                action_type, supplier_code, source_warehouse, target_warehouse, sku, qty, transport_mode,
                computed_cost, computed_margin_effect, computed_co2_kg, computed_delivery_date, computed_late_units,
                required_role, status, reason, evidence_json, created_by, approved_by, parent_decision_id,
                idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, 'COMPENSATING_UNDO', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 'undone', ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                comp_id,
                user.org_id,
                row["scenario_id"],
                row["scenario_version"],
                row["shortage_key"],
                f"Compensating Undo of {row['id']} (Simulation Action Reversed)",
                row["action_type"],
                row["supplier_code"],
                row["source_warehouse"],
                row["target_warehouse"],
                row["sku"],
                -float(row["qty"]),
                row["transport_mode"],
                -float(row["computed_cost"]),
                -float(row["computed_margin_effect"]),
                -float(row["computed_co2_kg"]),
                row["computed_delivery_date"],
                row["required_role"],
                req.reason or "Simulation action reversed (no external ERP PO sent in demo)",
                json.dumps({"reverses_decision_id": decision_id, "external_erp_reversal_required": False}),
                user.id,
                user.id,
                decision_id,
                now,
            ),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="DECISION_COMPENSATING_UNDO",
            entity_type="decision",
            entity_id=comp_id,
            scenario_version=int(row["scenario_version"]),
            details={"reversed_id": decision_id, "reason": req.reason},
        )
        return dict(conn.execute("SELECT * FROM decisions WHERE id = ?", (comp_id,)).fetchone())


@app.post("/api/decisions/revalidate-option")
def revalidate_preview(
    req: DecisionSubmitRequest,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        sc_row = conn.execute(
            "SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (req.scenario_id, user.org_id)
        ).fetchone()
        if not sc_row:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        sc = _row_to_scenario(sc_row)
        try:
            return revalidate_modified_option(
                conn=conn,
                org_id=user.org_id,
                horizon_start=sc.horizon_start,
                sku=req.sku,
                target_warehouse=req.target_warehouse,
                action_type=req.action_type,
                supplier_code=req.supplier_code,
                source_warehouse=req.source_warehouse,
                qty=req.qty,
                transport_mode=req.transport_mode,
                events=sc.events,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/governance/preferences")
def get_preferences(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        pw = dict(conn.execute("SELECT * FROM preference_weights WHERE org_id = ?", (user.org_id,)).fetchone())
        pw["history_influence"] = json.loads(pw.pop("history_influence_json", "[]"))
        rules = [
            dict(r)
            for r in conn.execute("SELECT * FROM approval_rules WHERE org_id = ?", (user.org_id,)).fetchall()
        ]
        return {"preferences": pw, "approval_rules": rules}


@app.post("/api/governance/preferences/reset")
def reset_preferences(user: UserOut = Depends(require_roles("planner", "manager", "admin"))) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            """
            UPDATE preference_weights
            SET w_cost = 0.45, w_service = 0.40, w_co2 = 0.15, approvals_count = 0, rejections_count = 0,
                history_influence_json = '[]', updated_at = ?
            WHERE org_id = ?
            """,
            (_now(), user.org_id),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="PREFERENCES_RESET",
            entity_type="preference_weights",
            entity_id=user.org_id,
        )
        return {"status": "reset", "w_cost": 0.45, "w_service": 0.40, "w_co2": 0.15}


@app.post("/api/governance/rules/{rule_id}/toggle")
def toggle_rule(
    rule_id: str,
    enabled: bool,
    user: UserOut = Depends(require_roles("manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM approval_rules WHERE id = ? AND org_id = ?", (rule_id, user.org_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Rule not found.")
        conn.execute(
            "UPDATE approval_rules SET enabled = ?, updated_by = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, user.id, _now(), rule_id),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="AUTO_RULE_TOGGLED",
            entity_type="approval_rule",
            entity_id=rule_id,
            details={"enabled": enabled},
        )
        return dict(conn.execute("SELECT * FROM approval_rules WHERE id = ?", (rule_id,)).fetchone())


@app.get("/api/audit-logs")
def get_audit_logs(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs WHERE org_id = ? ORDER BY created_at DESC LIMIT 100",
            (user.org_id,),
        ).fetchall()
        return [dict(r) for r in rows]


@app.get("/api/comments")
def list_comments(entity_type: str, entity_id: str, user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM comments WHERE org_id = ? AND entity_type = ? AND entity_id = ? ORDER BY created_at ASC",
            (user.org_id, entity_type, entity_id),
        ).fetchall()
        return [dict(r) for r in rows]


class CommentIn(BaseModel):
    entity_type: str
    entity_id: str
    body: str


@app.post("/api/comments")
def add_comment(req: CommentIn, user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        cid = f"CMT-{uuid.uuid4().hex[:8].upper()}"
        now = _now()
        conn.execute(
            """
            INSERT INTO comments (id, org_id, entity_type, entity_id, author_id, author_name, author_role, body, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, user.org_id, req.entity_type, req.entity_id, user.id, user.name, user.role, req.body, now),
        )
        return dict(conn.execute("SELECT * FROM comments WHERE id = ?", (cid,)).fetchone())


# ---------------------------------------------------------------------------
# Master Data Workspace & CSV/XLSX Import
# ---------------------------------------------------------------------------
@app.get("/api/workspace/version")
def workspace_version(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    """Lightweight version check so open browser sessions stay synchronized after updates."""
    with db_session() as conn:
        org = conn.execute("SELECT dataset_version FROM organizations WHERE id = ?", (user.org_id,)).fetchone()
        sc = conn.execute(
            "SELECT id, version, updated_at FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1",
            (user.org_id,),
        ).fetchone()
        return {
            "org_id": user.org_id,
            "dataset_version": org["dataset_version"] if org else "v0",
            "active_scenario_id": sc["id"] if sc else None,
            "active_scenario_version": int(sc["version"]) if sc else 0,
            "updated_at": sc["updated_at"] if sc else None,
        }


@app.post("/api/workspace/manual-stock")
def manual_stock_entry(
    req: ManualStockEntryRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    """
    Manual entry / snapshot update requiring only SKU, warehouse, on-hand units,
    start-of-day date, and expected daily demand. Persists across reloads and bumps dataset_version.
    """
    sku = req.sku.strip().upper()
    wh = req.warehouse_code.strip().upper()
    if not sku or not wh:
        raise HTTPException(status_code=400, detail="SKU and warehouse code are required.")

    now = _now()
    with db_session() as conn:
        # Bump dataset_version
        org = conn.execute("SELECT dataset_version FROM organizations WHERE id = ?", (user.org_id,)).fetchone()
        cur_v = org["dataset_version"] if org else "v0"
        new_v = f"v{int(cur_v[1:]) + 1}" if cur_v.startswith("v") and cur_v[1:].isdigit() else f"{cur_v}+1"
        conn.execute("UPDATE organizations SET dataset_version = ? WHERE id = ?", (new_v, user.org_id))

        # Ensure warehouse exists
        conn.execute(
            """
            INSERT OR IGNORE INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly)
            VALUES (?, ?, ?, ?, ?, 'India', 18.52, 73.86, 1)
            """,
            (f"{user.org_id}-{wh}", user.org_id, wh, f"{wh} Facility", wh),
        )
        # Ensure product exists (price defaults to 0 -> triggers honest "Needs prices" badge until supplied)
        existing_item = conn.execute(
            "SELECT * FROM items WHERE org_id = ? AND sku = ?", (user.org_id, sku)
        ).fetchone()
        if not existing_item:
            conn.execute(
                """
                INSERT INTO items (id, org_id, sku, name, item_type, unit, unit_cost, selling_price, safety_stock_days, weight_kg)
                VALUES (?, ?, ?, ?, 'finished_product', 'units', ?, ?, 5, 1.0)
                """,
                (
                    f"{user.org_id}-{sku}",
                    user.org_id,
                    sku,
                    req.product_name or sku,
                    req.unit_cost if req.unit_cost is not None else 0.0,
                    req.selling_price if req.selling_price is not None else 0.0,
                ),
            )
        elif req.unit_cost is not None or req.selling_price is not None or req.product_name:
            conn.execute(
                """
                UPDATE items SET
                    name = COALESCE(?, name),
                    unit_cost = COALESCE(?, unit_cost),
                    selling_price = COALESCE(?, selling_price)
                WHERE org_id = ? AND sku = ?
                """,
                (req.product_name, req.unit_cost, req.selling_price, user.org_id, sku),
            )

        ss_qty = req.safety_stock_qty if req.safety_stock_qty is not None else round(req.daily_demand * 3.0, 2)
        conn.execute(
            """
            INSERT INTO inventory (
                id, org_id, warehouse_code, sku, on_hand_qty, safety_stock_qty,
                source, observation_time, sync_time, actor_id, dataset_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                on_hand_qty = excluded.on_hand_qty,
                safety_stock_qty = excluded.safety_stock_qty,
                source = 'manual',
                observation_time = excluded.observation_time,
                sync_time = excluded.sync_time,
                actor_id = excluded.actor_id,
                dataset_version = excluded.dataset_version,
                updated_at = excluded.updated_at
            """,
            (f"{user.org_id}-INV-{wh}-{sku}", user.org_id, wh, sku, req.on_hand_qty, ss_qty, now, now, user.id, new_v, now),
        )
        conn.execute(
            """
            INSERT INTO demand_baselines (
                id, org_id, warehouse_code, sku, daily_demand, start_date,
                source, observation_time, sync_time, actor_id, dataset_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                daily_demand = excluded.daily_demand,
                start_date = excluded.start_date,
                source = 'manual',
                observation_time = excluded.observation_time,
                sync_time = excluded.sync_time,
                actor_id = excluded.actor_id,
                dataset_version = excluded.dataset_version,
                updated_at = excluded.updated_at
            """,
            (f"{user.org_id}-DB-{wh}-{sku}", user.org_id, wh, sku, req.daily_demand, req.start_date, now, now, user.id, new_v, now),
        )
        # Align active unpinned baseline scenario horizon_start with start_date so coverage starts cleanly
        conn.execute(
            """
            UPDATE scenarios
            SET horizon_start = ?, updated_at = ?
            WHERE org_id = ? AND is_active = 1 AND pinned_snapshot_json IS NULL
            """,
            (req.start_date, now, user.org_id),
        )
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, 'manual_entry', 'Manual Stock Ledger', 'active', ?, NULL, '{}', '{}')
            ON CONFLICT(org_id, provider) DO UPDATE SET status = 'active', last_sync_at = excluded.last_sync_at
            """,
            (f"{user.org_id}-SRC-manual", user.org_id, now),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="MANUAL_STOCK_SAVED",
            entity_type="inventory",
            entity_id=f"{wh}:{sku}",
            details={"on_hand_qty": req.on_hand_qty, "daily_demand": req.daily_demand, "start_date": req.start_date, "dataset_version": new_v},
        )
        updated_cases = recalculate_active_cases(conn, user.org_id, trigger_reason="manual_stock_edit")
        EVENT_BUS.publish(user.org_id, "workspace_updated", {"source": "manual", "dataset_version": new_v, "updated_cases": updated_cases})
        sc_row = conn.execute("SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)).fetchone()
        sc = _row_to_scenario(sc_row)
        return simulate_scenario(conn, user.org_id, sc).model_dump()


@app.get("/api/templates-guide")
def get_templates_guide(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    return TEMPLATE_GUIDE


@app.get("/api/templates/{entity_kind}")
def download_blank_template(
    entity_kind: Literal["inventory", "products", "suppliers", "bom", "demand", "orders"],
    format: Literal["csv", "xlsx"] = "csv",
    user: UserOut = Depends(require_internal_user),
) -> Response:
    data = generate_blank_template(entity_kind, fmt=format)
    media = "text/csv" if format == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="relay-blank-{entity_kind}.{format}"'},
    )


@app.get("/api/workspace/master-data")
def master_data(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        return {
            "warehouses": [dict(r) for r in conn.execute("SELECT * FROM warehouses WHERE org_id = ?", (user.org_id,)).fetchall()],
            "items": [dict(r) for r in conn.execute("SELECT * FROM items WHERE org_id = ? ORDER BY item_type, sku", (user.org_id,)).fetchall()],
            "suppliers": [dict(r) for r in conn.execute("SELECT * FROM suppliers WHERE org_id = ? ORDER BY code", (user.org_id,)).fetchall()],
            "inventory": [dict(r) for r in conn.execute("SELECT * FROM inventory WHERE org_id = ? ORDER BY warehouse_code, sku", (user.org_id,)).fetchall()],
            "bom_edges": [dict(r) for r in conn.execute("SELECT * FROM bom_edges WHERE org_id = ?", (user.org_id,)).fetchall()],
            "inbound_deliveries": [dict(r) for r in conn.execute("SELECT * FROM inbound_deliveries WHERE org_id = ? ORDER BY expected_date", (user.org_id,)).fetchall()],
            "customer_orders": [dict(r) for r in conn.execute("SELECT * FROM customer_orders WHERE org_id = ? ORDER BY due_date", (user.org_id,)).fetchall()],
        }


class ItemUpdate(BaseModel):
    name: str
    unit_cost: float
    selling_price: float
    safety_stock_days: int


@app.put("/api/workspace/items/{sku}")
def update_item(sku: str, req: ItemUpdate, user: UserOut = Depends(require_roles("planner", "manager", "admin"))) -> dict[str, Any]:
    if req.unit_cost < 0 or req.selling_price < 0 or req.safety_stock_days < 0:
        raise HTTPException(status_code=400, detail="Costs, prices, and safety stock days must be non-negative.")
    with db_session() as conn:
        conn.execute(
            "UPDATE items SET name = ?, unit_cost = ?, selling_price = ?, safety_stock_days = ? WHERE org_id = ? AND sku = ?",
            (req.name, req.unit_cost, req.selling_price, req.safety_stock_days, user.org_id, sku),
        )
        row = conn.execute("SELECT * FROM items WHERE org_id = ? AND sku = ?", (user.org_id, sku)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="SKU not found.")
        return dict(row)


class SupplierUpdate(BaseModel):
    status: Literal["active", "qualified_inactive", "suspended"]
    lead_time_days: int
    otd_score: float


@app.put("/api/workspace/suppliers/{code}")
def update_supplier(code: str, req: SupplierUpdate, user: UserOut = Depends(require_roles("planner", "manager", "admin"))) -> dict[str, Any]:
    if req.lead_time_days < 0 or not (0.0 <= req.otd_score <= 1.0):
        raise HTTPException(status_code=400, detail="Invalid lead time or OTD score.")
    with db_session() as conn:
        conn.execute(
            "UPDATE suppliers SET status = ?, lead_time_days = ?, otd_score = ? WHERE org_id = ? AND code = ?",
            (req.status, req.lead_time_days, req.otd_score, user.org_id, code),
        )
        row = conn.execute("SELECT * FROM suppliers WHERE org_id = ? AND code = ?", (user.org_id, code)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Supplier not found.")
        return dict(row)


@app.post("/api/import/preview")
async def import_preview(
    entity_kind: Literal["inventory", "products", "suppliers", "bom", "demand", "orders"] = Form(...),
    duplicate_policy: Literal["error", "keep_last"] = Form("error"),
    column_mapping_json: str = Form("{}"),
    file: UploadFile = File(...),
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    raw = await file.read()
    mapping = json.loads(column_mapping_json or "{}")
    with db_session() as conn:
        return validate_and_preview_import(
            conn=conn,
            org_id=user.org_id,
            entity_kind=entity_kind,
            filename=file.filename or "upload.csv",
            raw=raw,
            column_mapping=mapping,
            duplicate_policy=duplicate_policy,
        )


@app.post("/api/import/commit")
async def import_commit(
    entity_kind: Literal["inventory", "products", "suppliers", "bom", "demand", "orders"] = Form(...),
    duplicate_policy: Literal["error", "keep_last"] = Form("error"),
    column_mapping_json: str = Form("{}"),
    file: UploadFile = File(...),
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    raw = await file.read()
    mapping = json.loads(column_mapping_json or "{}")
    with db_session() as conn:
        res = commit_import(
            conn=conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            entity_kind=entity_kind,
            filename=file.filename or "upload.csv",
            raw=raw,
            column_mapping=mapping,
            duplicate_policy=duplicate_policy,
        )
        if not res["committed"]:
            raise HTTPException(status_code=422, detail=res)
        updated_cases = recalculate_active_cases(conn, user.org_id, trigger_reason=f"import_{entity_kind}")
        EVENT_BUS.publish(
            user.org_id,
            "workspace_updated",
            {"source": entity_kind, "dataset_version": res.get("dataset_version"), "updated_cases": updated_cases},
        )
        return res


@app.post("/api/files/smart-analyze")
async def smart_analyze_uploaded_file(
    file: UploadFile = File(...),
    preferred_language: str = Form("hinglish"),
    commit_to_workspace: bool = Form(False),
    user: Optional[UserOut] = Depends(get_optional_user),
) -> dict[str, Any]:
    """
    Auto-understand ANY CSV/TSV/XLSX upload, detect columns & business context,
    shortlist priority problems with simple EN/Hinglish/Hindi explanations, and optionally sync to workspace.
    """
    if user and user.role == "supplier":
        raise HTTPException(status_code=403, detail="Supplier accounts cannot upload workspace planning files.")
    raw = await file.read()

    def _process() -> dict[str, Any]:
        try:
            analysis = analyze_uploaded_file(
                filename=file.filename or "upload.csv",
                raw_bytes=raw,
                preferred_lang=preferred_language,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        if user:
            with db_session() as conn:
                snap_id = save_uploaded_file_snapshot(
                    conn,
                    org_id=user.org_id,
                    actor_id=user.id,
                    analysis=analysis,
                )
                analysis["snapshot_id"] = snap_id
                if commit_to_workspace:
                    commit_res = commit_file_analysis_to_workspace(
                        conn,
                        org_id=user.org_id,
                        actor_id=user.id,
                        analysis=analysis,
                    )
                    analysis["workspace_sync"] = commit_res
                    EVENT_BUS.publish(
                        user.org_id,
                        "workspace_updated",
                        {"source": "file_smart_import", "dataset_version": commit_res.get("dataset_version")},
                    )
        return analysis

    return await run_in_threadpool(_process)


@app.get("/api/files/latest-analysis")
def get_latest_file_analysis_route(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        data = get_latest_uploaded_file_analysis(conn, user.org_id)
        return {"analysis": data}


@app.post("/api/files/{snapshot_id}/commit")
def commit_saved_file_snapshot(
    snapshot_id: str,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT analysis_json FROM uploaded_file_snapshots WHERE id = ? AND org_id = ?",
            (snapshot_id, user.org_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Uploaded file snapshot not found.")
        analysis = json.loads(row["analysis_json"])
        res = commit_file_analysis_to_workspace(conn, org_id=user.org_id, actor_id=user.id, analysis=analysis)
        updated_cases = recalculate_active_cases(conn, user.org_id, trigger_reason="file_smart_commit")
        EVENT_BUS.publish(
            user.org_id,
            "workspace_updated",
            {"source": "file_smart_import", "dataset_version": res.get("dataset_version"), "updated_cases": updated_cases},
        )
        return res


# ---------------------------------------------------------------------------
# Universal Any-Dataset Upload, Column Mapping, GradientBoosting & Disruption API
# ---------------------------------------------------------------------------
class DatasetMappingRequest(BaseModel):
    kind: Literal["sales", "inventory", "suppliers"]
    mapping: dict[str, str]


class UniversalDecisionRequest(BaseModel):
    recommendation_key: str
    product: str
    location: str
    action_label: str
    qty: float = 0.0
    status: Literal["approved", "rejected"]


@app.post("/api/datasets/upload")
async def upload_universal_dataset(
    kind: Literal["sales", "inventory", "suppliers"] = Form(...),
    file: UploadFile = File(...),
    mapping_json: Optional[str] = Form(None),
    replace_all: bool = Form(False),
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    raw = await file.read()
    mapping_override = None
    if mapping_json:
        try:
            mapping_override = json.loads(mapping_json)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Invalid mapping_json: {exc}") from exc

    def _process() -> dict[str, Any]:
        try:
            with db_session() as conn:
                dataset_info = save_custom_dataset(
                    conn,
                    org_id=user.org_id,
                    kind=kind,
                    filename=file.filename or f"{kind}.csv",
                    raw_bytes=raw,
                    mapping_override=mapping_override,
                    replace_all=replace_all,
                )
                analysis = run_universal_disruption(conn, user.org_id)
                EVENT_BUS.publish(
                    user.org_id,
                    "workspace_updated",
                    {"source": "universal_dataset_upload", "kind": kind, "filename": file.filename},
                )
                return {"dataset": dataset_info, "analysis": analysis}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await run_in_threadpool(_process)


@app.post("/api/datasets/mapping")
def update_universal_dataset_mapping(
    req: DatasetMappingRequest,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    try:
        with db_session() as conn:
            dataset_info = update_custom_dataset_mapping(
                conn,
                org_id=user.org_id,
                kind=req.kind,
                mapping=req.mapping,
            )
            analysis = run_universal_disruption(conn, user.org_id)
            return {"dataset": dataset_info, "analysis": analysis}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/datasets/analysis")
def get_universal_dataset_analysis(
    disrupted_supplier: Optional[str] = Query(None),
    disruption_days: int = Query(7, ge=1, le=90),
    user: Optional[UserOut] = Depends(get_optional_user),
) -> dict[str, Any]:
    if user and user.role == "supplier":
        raise HTTPException(status_code=403, detail="Supplier portal users cannot run internal disruption analytics.")
    org_id = user.org_id if user else "org-demo"
    with db_session() as conn:
        return run_universal_disruption(
            conn,
            org_id,
            disrupted_supplier=disrupted_supplier,
            disruption_days=disruption_days,
        )


@app.post("/api/datasets/reset")
def reset_universal_datasets(
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        clear_custom_datasets(conn, user.org_id)
        analysis = run_universal_disruption(conn, user.org_id)
        EVENT_BUS.publish(user.org_id, "workspace_updated", {"source": "universal_dataset_reset"})
        return {"status": "reset_to_default", "analysis": analysis}


@app.post("/api/datasets/decisions")
def decide_universal_recommendation(
    req: UniversalDecisionRequest,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        decision = record_custom_decision_action(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            recommendation_key=req.recommendation_key,
            product=req.product,
            location=req.location,
            action_label=req.action_label,
            qty=req.qty,
            status=req.status,
        )
        analysis = run_universal_disruption(conn, user.org_id)
        return {"decision": decision, "analysis": analysis}


# ---------------------------------------------------------------------------
# Forecasting, Resilience & Background Jobs (Stress Tests)
# ---------------------------------------------------------------------------
@app.get("/api/forecast")
def get_forecast(
    sku: str = "PUMP-IND-400",
    warehouse_code: str = "WH-PUNE",
    horizon_days: int = 30,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return forecast_demand(conn, user.org_id, sku=sku, warehouse_code=warehouse_code, horizon_days=horizon_days)


@app.get("/api/suppliers/resilience")
def get_supplier_resilience(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        return supplier_resilience_analytics(conn, user.org_id)


@app.post("/api/jobs/stress-test")
def start_stress_test(
    duration_days: int = 7,
    user: UserOut = Depends(require_internal_user),
) -> dict[str, Any]:
    job_id = f"JOB-{uuid.uuid4().hex[:8].upper()}"
    now = _now()
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO jobs (id, org_id, job_type, status, progress, result_json, error, created_by, created_at)
            VALUES (?, ?, 'supplier_stress_test', 'running', 10, NULL, NULL, ?, ?)
            """,
            (job_id, user.org_id, user.id, now),
        )

    def _worker() -> None:
        try:
            with db_session() as c2:
                res = run_single_supplier_stress_test(c2, user.org_id, duration_days=duration_days)
                c2.execute(
                    "UPDATE jobs SET status = 'completed', progress = 100, result_json = ?, completed_at = ? WHERE id = ?",
                    (json.dumps(res), _now(), job_id),
                )
        except Exception as exc:
            with db_session() as c2:
                c2.execute(
                    "UPDATE jobs SET status = 'failed', error = ?, completed_at = ? WHERE id = ?",
                    (str(exc), _now(), job_id),
                )

    threading.Thread(target=_worker, daemon=True).start()
    return {"job_id": job_id, "status": "running"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ? AND org_id = ?", (job_id, user.org_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job not found.")
        out = dict(row)
        out["result"] = json.loads(out.pop("result_json") or "null")
        return out


# ---------------------------------------------------------------------------
# Ask Relay (Grounded read-only assistant + Scenario Branching)
# ---------------------------------------------------------------------------
class AskRelayRequest(BaseModel):
    query: str
    scenario_id: Optional[str] = None
    assumptions: Optional[dict[str, Any]] = None
    context_problem_text: Optional[str] = None


@app.post("/api/ask-relay")
def ask_relay(req: AskRelayRequest, user: Optional[UserOut] = Depends(get_optional_user)) -> dict[str, Any]:
    if user and user.role == "supplier":
        raise HTTPException(status_code=403, detail="Supplier accounts use the Supplier Portal.")
    q_clean = req.query.strip()
    q_lower = q_clean.lower()
    llm_configured = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY"))

    with db_session() as conn:
        sc_row = (
            conn.execute("SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (req.scenario_id, user.org_id)).fetchone()
            if (user and req.scenario_id)
            else (conn.execute("SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)).fetchone() if user else None)
        )

        # Handle "What if Supplier B / Coimbatore / another supplier also fails?" by creating a PROPOSED scenario branch
        if user and sc_row and "what if" in q_lower and ("fail" in q_lower or "also" in q_lower or "disrupt" in q_lower or "strike" in q_lower):
            sc = _row_to_scenario(sc_row)
            sim = simulate_scenario(conn, user.org_id, sc)
            target_sup = "SUP-COIM-BK" if ("coimbatore" in q_lower or "supplier b" in q_lower or "backup" in q_lower) else "SUP-BENG-IMP"
            target_name = "Coimbatore Motor Controls Ltd." if target_sup == "SUP-COIM-BK" else "Belagavi Foundry & Impellers"
            branch_events = [
                *sc.events,
                ScenarioEvent(
                    id=f"EVT-BRANCH-{uuid.uuid4().hex[:5].upper()}",
                    preset_type="compound_failure",
                    title=f"Proposed Branch: {target_name} fails",
                    start_date="2026-10-11",
                    duration_days=7,
                    affected_type="supplier",
                    affected_code=target_sup,
                    capacity_pct=0.0,
                    notes=f"Created from Ask Relay query: {req.query}",
                ),
            ]
            branch_id = f"{user.org_id}-SCN-BR-{uuid.uuid4().hex[:6].upper()}"
            now = _now()
            conn.execute(
                """
                INSERT INTO scenarios (
                    id, org_id, name, description, preset_type, horizon_start, horizon_days,
                    events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
                ) VALUES (?, ?, ?, ?, 'branch', ?, ?, ?, ?, ?, 1, 0, 0, ?, ?)
                """,
                (
                    branch_id,
                    user.org_id,
                    f"Branch: {sc.name} + {target_sup} outage",
                    f"Proposed non-destructive branch from query: '{req.query}'",
                    sc.horizon_start,
                    sc.horizon_days,
                    json.dumps([e.model_dump() for e in branch_events]),
                    sc.demand_multiplier,
                    sc.id,
                    user.id,
                    now,
                ),
            )
            branch_sc = _row_to_scenario(conn.execute("SELECT * FROM scenarios WHERE id = ?", (branch_id,)).fetchone())
            branch_sim = simulate_scenario(conn, user.org_id, branch_sc, include_options=False)
            return {
                "mode": "llm_grounded" if llm_configured else "deterministic_evidence_summary",
                "llm_configured": llm_configured,
                "action_taken": "created_scenario_branch",
                "proposed_branch_id": branch_id,
                "proposed_branch_name": branch_sc.name,
                "answer": (
                    f"Created proposed scenario branch '{branch_sc.name}' without mutating your active scenario '{sc.name}'. "
                    f"Under compound failure of {target_name} ({target_sup}), exposed revenue is ₹{branch_sim.kpis.revenue_at_risk:,.0f} "
                    f"across {branch_sim.kpis.exposed_orders_count} orders (vs ₹{sim.kpis.revenue_at_risk:,.0f} in current scenario)."
                ),
                "evidence_links": [
                    {"type": "scenario_branch", "id": branch_id, "label": "Open branch in Scenario Lab"},
                    {"type": "supplier", "id": target_sup, "label": target_name},
                ],
            }

        # Check if user typed follow-up numbers (e.g. "15 bags, 6 per day") against an active context problem
        effective_text = q_clean
        effective_assump = dict(req.assumptions or {})
        if req.context_problem_text and req.context_problem_text.strip():
            import re as _re
            is_followup_nums = bool(
                _re.match(r"^\s*\d+(?:\.\d+)?(?:\s*[a-zA-Z]+)?(?:\s*,\s*|\s+and\s+|\s+aur\s+|\s+)\d+", q_lower)
                or any(k in q_lower for k in ("per day", "/day", "daily", "roz"))
                and len(q_clean.split()) <= 8
            )
            if is_followup_nums:
                effective_text = req.context_problem_text.strip()
                effective_assump["inline_numbers_text"] = q_clean

        # Call the EXACT SAME engine entry point as Main Analyzer so numbers can NEVER disagree
        brief = evaluate_case_brief(
            conn=conn,
            user=user,
            problem_text=effective_text,
            assumptions=effective_assump,
        )
        rec_act = brief.get("recommended_action") or {}
        act_str = rec_act.get("action") or ""
        answer_parts = [brief.get("verdict_text", "")]
        if brief.get("bottleneck"):
            answer_parts.append(brief["bottleneck"])
        if act_str:
            qty_p = f" ({rec_act['qty']:g} {rec_act.get('unit', 'units')})" if rec_act.get("qty") is not None else ""
            answer_parts.append(f"Recommended: {act_str}{qty_p}.")
        links = []
        if brief.get("matched_sku"):
            links.append({"type": "shortage", "id": str(brief["matched_sku"]), "label": f"Inspect {brief['matched_sku']}"})
        for ev in (brief.get("evidence") or [])[:2]:
            links.append({"type": "evidence", "id": ev.get("label", ""), "label": f"{ev.get('label', '')}: {ev.get('value', '')}"})

        return {
            "mode": "llm_grounded" if llm_configured else "deterministic_evidence_summary",
            "llm_configured": llm_configured,
            "action_taken": "read_only_analysis",
            "answer": " ".join(p for p in answer_parts if p),
            "brief": brief,
            "evidence_links": links,
        }


@app.get("/api/workspace/business-profiles")
def list_business_profiles(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM business_profiles WHERE org_id = ? ORDER BY is_default DESC, updated_at DESC",
            (user.org_id,),
        ).fetchall()
        profiles = [_row_to_business_profile(r) for r in rows]
        return {"profiles": profiles, "active": profiles[0] if profiles else None}


@app.put("/api/workspace/business-profile")
@app.post("/api/workspace/business-profiles")
def upsert_business_profile(
    req: BusinessProfileUpsertRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        existing = get_workspace_business_profile(conn, user.org_id, req.id) or {}
        merged = {**existing, **{k: v for k, v in req.model_dump().items() if v is not None}}
        if not req.summary_line:
            merged.pop("summary_line", None)
        saved = save_workspace_business_profile(
            conn,
            user.org_id,
            merged,
            is_default=True if req.is_default is None else bool(req.is_default),
            is_user_edited=True,
        )
        return saved


# ---------------------------------------------------------------------------
# Supplier Portal (Strictly scoped to supplier_id!)
# ---------------------------------------------------------------------------
@app.get("/api/supplier-portal/me")
def supplier_portal_me(user: UserOut = Depends(require_roles("supplier"))) -> dict[str, Any]:
    if not user.supplier_id:
        raise HTTPException(status_code=403, detail="No supplier scope bound to this account.")
    with db_session() as conn:
        sup = conn.execute(
            "SELECT * FROM suppliers WHERE org_id = ? AND code = ?", (user.org_id, user.supplier_id)
        ).fetchone()
        deliveries = [
            dict(r)
            for r in conn.execute(
                "SELECT delivery_ref, warehouse_code, sku, qty, expected_date, status FROM inbound_deliveries WHERE org_id = ? AND supplier_code = ?",
                (user.org_id, user.supplier_id),
            ).fetchall()
        ]
        items = [
            dict(r)
            for r in conn.execute(
                "SELECT sku, qualification_status, lead_time_days, weekly_capacity, lot_size FROM supplier_items WHERE org_id = ? AND supplier_code = ?",
                (user.org_id, user.supplier_id),
            ).fetchall()
        ]
        return {
            "supplier": dict(sup) if sup else None,
            "deliveries": deliveries,
            "supplied_items": items,
        }


class SupplierCapacityUpdate(BaseModel):
    status: Literal["active", "qualified_inactive", "suspended"]
    capacity_headroom: float
    lead_time_days: int


@app.put("/api/supplier-portal/status")
def supplier_portal_update(
    req: SupplierCapacityUpdate,
    supplier_code: Optional[str] = None,
    user: UserOut = Depends(require_roles("supplier")),
) -> dict[str, Any]:
    if supplier_code and supplier_code != user.supplier_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Suppliers cannot view or modify another supplier's records.",
        )
    with db_session() as conn:
        conn.execute(
            "UPDATE suppliers SET status = ?, capacity_headroom = ?, lead_time_days = ? WHERE org_id = ? AND code = ?",
            (req.status, max(0.0, min(1.0, req.capacity_headroom)), req.lead_time_days, user.org_id, user.supplier_id),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="SUPPLIER_PORTAL_STATUS_UPDATE",
            entity_type="supplier",
            entity_id=user.supplier_id or "",
            details=req.model_dump(),
        )
        row = conn.execute(
            "SELECT * FROM suppliers WHERE org_id = ? AND code = ?", (user.org_id, user.supplier_id)
        ).fetchone()
        return dict(row)


# ---------------------------------------------------------------------------
# Problem-First Cases, Immutable Brief Versions, Google Sheets OAuth & SSE
# ---------------------------------------------------------------------------
class CaseAnalyzeRequest(BaseModel):
    problem_text: str
    assumptions: dict[str, Any] = {}
    case_id: Optional[str] = None


@app.post("/api/cases/analyze")
def analyze_problem_case(
    req: CaseAnalyzeRequest,
    user: Optional[UserOut] = Depends(get_optional_user),
) -> dict[str, Any]:
    if not req.problem_text.strip():
        raise HTTPException(status_code=400, detail="Please describe the supply problem to analyze.")
    with db_session() as conn:
        brief = evaluate_case_brief(
            conn=conn,
            user=user,
            problem_text=req.problem_text.strip(),
            assumptions=req.assumptions,
        )
        if user is None:
            return {"id": None, "authenticated": False, "latest_brief": {"version": 1, "brief": brief}, "versions": [{"version": 1, "brief": brief}]}
        case_obj = save_case_and_version(
            conn=conn,
            user=user,
            problem_text=req.problem_text.strip(),
            assumptions=req.assumptions,
            brief=brief,
            case_id=req.case_id,
            trigger_reason="user_analysis" if not req.case_id else "assumption_update",
        )
        return case_obj


@app.get("/api/cases")
def list_cases(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id FROM cases WHERE org_id = ? ORDER BY updated_at DESC", (user.org_id,)
        ).fetchall()
        return [get_case_with_versions(conn, user.org_id, r["id"]) for r in rows]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return get_case_with_versions(conn, user.org_id, case_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Case not found.") from exc


class CaseApprovalRequest(BaseModel):
    reason: str = ""


@app.post("/api/cases/{case_id}/request-approval")
def request_case_approval(
    case_id: str,
    req: CaseApprovalRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        try:
            case_obj = get_case_with_versions(conn, user.org_id, case_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Case not found.") from exc
        latest = case_obj["latest_brief"]
        if not latest:
            raise HTTPException(status_code=400, detail="Case has no brief version yet.")
        brief = latest["brief"]
        rec_act = brief.get("recommended_action") or {}
        qty = float(rec_act.get("qty") or 0.0)
        est_cost = float(rec_act.get("estimated_cost") or 0.0)
        req_role = "manager" if est_cost > 100_000.0 else "planner"
        dec_status = "pending_manager" if (req_role == "manager" and user.role == "planner") else "approved"
        dec_id = f"DEC-CASE-{uuid.uuid4().hex[:6].upper()}"
        now = _now()
        sc_row = conn.execute(
            "SELECT id, version FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1",
            (user.org_id,),
        ).fetchone()
        sc_id = sc_row["id"] if sc_row else f"{user.org_id}-SCN-BASE"
        sc_ver = int(sc_row["version"]) if sc_row else 1

        conn.execute(
            """
            INSERT INTO decisions (
                id, org_id, scenario_id, scenario_version, shortage_key, option_code, option_label,
                action_type, supplier_code, source_warehouse, target_warehouse, sku, qty, transport_mode,
                computed_cost, computed_margin_effect, computed_co2_kg, computed_delivery_date, computed_late_units,
                required_role, status, reason, evidence_json, created_by, approved_by, parent_decision_id,
                idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, 'CASE_ACTION', ?, 'transfer', NULL, ?, ?, ?, ?, 'road', ?, 0, ?, NULL, 0, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
            """,
            (
                dec_id,
                user.org_id,
                sc_id,
                sc_ver,
                f"CASE:{case_id}:v{latest['version']}",
                rec_act.get("action") or case_obj["title"],
                rec_act.get("source_warehouse"),
                rec_act.get("target_warehouse") or "PLANT",
                rec_act.get("sku") or "UNSPECIFIED",
                qty,
                est_cost,
                float(rec_act.get("estimated_co2_kg") or 0.0),
                req_role,
                dec_status,
                req.reason or f"Requested from {case_id} v{latest['version']} (simulation/approval only; no live order sent)",
                json.dumps({"case_id": case_id, "case_version": latest["version"], "simulation_only": True}),
                user.id,
                user.id if dec_status == "approved" else None,
                now,
            ),
        )
        conn.execute(
            "UPDATE cases SET status = ?, updated_at = ? WHERE id = ? AND org_id = ?",
            ("approved" if dec_status == "approved" else "approval_requested", now, case_id, user.org_id),
        )
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="CASE_APPROVAL_RECORDED",
            entity_type="case",
            entity_id=case_id,
            scenario_version=latest["version"],
            details={"decision_id": dec_id, "status": dec_status, "qty": qty},
        )
        return {"decision_id": dec_id, "status": dec_status, "case_version": latest["version"], "simulation_only": True}


class SheetsConfigureRequest(BaseModel):
    spreadsheet_id: str
    sheet_name: str
    column_mapping: dict[str, str] = {}
    field_ownership: dict[str, str] = {}
    schedule_minutes: int = 5


@app.get("/api/connectors/sheets/oauth-url")
def get_sheets_oauth_url(
    request: Request,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    redirect_uri = os.environ.get(
        "GOOGLE_OAUTH_REDIRECT_URI",
        str(request.base_url).rstrip("/") + "/api/connectors/sheets/oauth-callback",
    )
    return build_google_oauth_url(user.org_id, redirect_uri)


@app.get("/api/connectors/sheets/oauth-callback")
def sheets_oauth_callback(
    code: str,
    state: str,
    request: Request,
) -> dict[str, Any]:
    try:
        org_id = verify_oauth_state(state)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    redirect_uri = os.environ.get(
        "GOOGLE_OAUTH_REDIRECT_URI",
        str(request.base_url).rstrip("/") + "/api/connectors/sheets/oauth-callback",
    )
    with db_session() as conn:
        try:
            tok = exchange_google_oauth_code(conn, org_id, code, redirect_uri)
            sync_res = run_sheets_sync_for_org(conn, org_id, actor_id="oauth-callback")
            return {"oauth": tok, "initial_sync": sync_res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/connectors/sheets/configure")
def configure_sheets(
    req: SheetsConfigureRequest,
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        tok = conn.execute(
            "SELECT * FROM oauth_tokens WHERE org_id = ? AND provider = 'google_sheets' AND status = 'active'",
            (user.org_id,),
        ).fetchone()
        oauth_configured = bool(tok) or bool(
            os.environ.get("GOOGLE_OAUTH_CLIENT_ID") and os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")
        )
        # Never claim connected until an authorized read succeeds!
        status_val = "awaiting_first_sync" if tok else "credentials_missing"
        cfg = {
            "spreadsheet_id": req.spreadsheet_id.strip(),
            "sheet_name": req.sheet_name.strip(),
            "column_mapping": req.column_mapping,
            "schedule_minutes": max(1, req.schedule_minutes),
            "oauth_scopes": ["https://www.googleapis.com/auth/spreadsheets.readonly"],
        }
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, 'google_sheets', 'Google Sheets (Read-Only OAuth)', ?, NULL, NULL, ?, ?)
            ON CONFLICT(org_id, provider) DO UPDATE SET
                status = excluded.status,
                config_json = excluded.config_json,
                field_ownership_json = excluded.field_ownership_json,
                last_error = NULL
            """,
            (f"{user.org_id}-SRC-google_sheets", user.org_id, status_val, json.dumps(cfg), json.dumps(req.field_ownership)),
        )
        return {
            "provider": "google_sheets",
            "status": status_val,
            "oauth_configured": oauth_configured,
            "config": cfg,
            "message": (
                "Sheet selection saved; run Sync Now to verify authorized read."
                if tok
                else "Saved sheet selection and mapping; authorize private read-only Google OAuth (or set GOOGLE_OAUTH_CLIENT_ID/SECRET) before syncing."
            ),
        }


@app.post("/api/connectors/sheets/sync")
def sync_sheets(
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        try:
            return run_sheets_sync_for_org(conn, user.org_id, actor_id=user.id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/connectors/sheets/revoke")
def revoke_sheets(
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    """Revoke OAuth token & mark source stale while preserving all last-good records."""
    with db_session() as conn:
        conn.execute(
            "UPDATE oauth_tokens SET status = 'revoked', updated_at = ? WHERE org_id = ? AND provider = 'google_sheets'",
            (_now(), user.org_id),
        )
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, 'google_sheets', 'Google Sheets (Read-Only OAuth)', 'stale', NULL, 'OAuth access revoked; preserving last valid records.', '{}', '{}')
            ON CONFLICT(org_id, provider) DO UPDATE SET
                status = 'stale',
                last_error = 'OAuth access revoked; preserving last valid records.'
            """,
            (f"{user.org_id}-SRC-google_sheets", user.org_id),
        )
        recalculate_active_cases(conn, user.org_id, trigger_reason="sheets_access_revoked")
        EVENT_BUS.publish(user.org_id, "source_status", {"provider": "google_sheets", "status": "stale"})
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="SHEETS_CONNECTION_REVOKED_STALE",
            entity_type="data_source",
            entity_id="google_sheets",
        )
        return {
            "provider": "google_sheets",
            "status": "stale",
            "records_preserved": True,
            "sample_fallback": False,
        }


@app.get("/api/connectors/sheets/conflicts")
def list_sheets_conflicts(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM sync_conflicts WHERE org_id = ? ORDER BY created_at DESC", (user.org_id,)
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/connectors/sheets/conflicts/{conflict_id}/resolve")
def resolve_sheets_conflict(
    conflict_id: str,
    resolution: Literal["kept_manual", "accepted_sheet"],
    user: UserOut = Depends(require_roles("planner", "manager", "admin")),
) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM sync_conflicts WHERE id = ? AND org_id = ?", (conflict_id, user.org_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Conflict not found.")
        if resolution == "accepted_sheet":
            wh, sku = row["entity_key"].split(":", 1)
            conn.execute(
                "UPDATE inventory SET on_hand_qty = ?, source = 'google_sheets', updated_at = ? WHERE org_id = ? AND warehouse_code = ? AND sku = ?",
                (float(row["sheet_value"]), _now(), user.org_id, wh, sku),
            )
            recalculate_active_cases(conn, user.org_id, trigger_reason="conflict_resolved_sheet")
        conn.execute("UPDATE sync_conflicts SET status = ? WHERE id = ?", (resolution, conflict_id))
        return {"id": conflict_id, "status": resolution}


@app.get("/api/events/stream")
async def sse_events(token: str = Query(...)):
    user = get_user_from_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid stream token.")
    q = EVENT_BUS.subscribe(user.org_id)

    async def _gen():
        try:
            yield f"data: {json.dumps({'type': 'connected', 'org_id': user.org_id})}\n\n"
            while True:
                if q:
                    evt = q.pop(0)
                    yield f"data: {json.dumps(evt)}\n\n"
                else:
                    await asyncio.sleep(0.5)
        finally:
            EVENT_BUS.unsubscribe(user.org_id, q)

    return StreamingResponse(_gen(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Alerts & External Integrations (Explicitly labeled fixture/dry-run when unconfigured)
# ---------------------------------------------------------------------------
@app.get("/api/alerts")
def list_alerts(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM alerts WHERE org_id = ? ORDER BY created_at DESC", (user.org_id,)
        ).fetchall()
        return [dict(r) for r in rows]


@app.post("/api/alerts/{alert_id}/read")
def mark_alert_read(alert_id: str, user: UserOut = Depends(require_internal_user)) -> dict[str, str]:
    with db_session() as conn:
        conn.execute("UPDATE alerts SET is_read = 1 WHERE id = ? AND org_id = ?", (alert_id, user.org_id))
        return {"status": "read"}


@app.get("/api/integrations")
def list_integrations(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        return get_integrations_overview(conn, user.org_id)


@app.post("/api/integrations/{key}/test")
def test_integration_key(key: str, user: UserOut = Depends(require_roles("planner", "manager", "admin"))) -> dict[str, Any]:
    with db_session() as conn:
        res = test_integration_connection(key, conn, user.org_id)
        _audit(
            conn,
            org_id=user.org_id,
            actor_id=user.id,
            actor_role=user.role,
            action="INTEGRATION_TESTED",
            entity_type="integration",
            entity_id=key,
            details=res,
        )
        return res


@app.get("/api/integrations/weather-news")
def get_live_weather_and_news(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    """Fetch cached Open-Meteo weather & GDELT/NewsAPI events near the workspace's real suppliers."""
    from concurrent.futures import ThreadPoolExecutor

    with db_session() as conn:
        sups = [
            dict(r)
            for r in conn.execute("SELECT code, name, city, country, lat, lng FROM suppliers WHERE org_id = ?", (user.org_id,)).fetchall()
        ]

    def _one(s: dict[str, Any]) -> dict[str, Any]:
        w = fetch_supplier_weather(float(s["lat"]), float(s["lng"]), s["city"])
        n = fetch_supplier_news(f"{s['city']} supply chain OR port OR strike")
        return {"supplier_code": s["code"], "supplier_name": s["name"], "city": s["city"], "weather": w, "news": n}

    if not sups:
        return {"signals": []}
    with ThreadPoolExecutor(max_workers=min(8, len(sups[:4]))) as pool:
        signals = list(pool.map(_one, sups[:4]))
    return {"signals": signals}


@app.get("/api/integrations/geocode")
def geocode_supplier(address: str, user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    return geocode_address(address)


class SendAlertRequest(BaseModel):
    channel: Literal["email", "slack", "whatsapp"]
    recipient: str = ""
    subject: str
    body: str


@app.post("/api/alerts/send")
def dispatch_alert(req: SendAlertRequest, user: UserOut = Depends(require_roles("planner", "manager", "admin"))) -> dict[str, Any]:
    return send_alert_channel(req.channel, req.recipient, req.subject, req.body, is_demo_org=user.is_demo_org)


class SheetsWebhookPayload(BaseModel):
    org_id: str
    spreadsheet_id: Optional[str] = None
    sheet_name: Optional[str] = None
    rows: Optional[list[list[Any]]] = None


@app.post("/api/webhooks/sheets")
def sheets_apps_script_webhook(
    payload: SheetsWebhookPayload,
    x_relay_webhook_secret: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    """Instant-update webhook triggered by Google Apps Script onEdit, verified by SHEETS_WEBHOOK_SECRET."""
    expected = get_env("SHEETS_WEBHOOK_SECRET")
    if not expected:
        raise HTTPException(status_code=503, detail="SHEETS_WEBHOOK_SECRET is not configured on server.")
    if not x_relay_webhook_secret or not hmac.compare_digest(x_relay_webhook_secret, expected):
        raise HTTPException(status_code=401, detail="Invalid webhook secret.")

    with db_session() as conn:
        org = conn.execute("SELECT id FROM organizations WHERE id = ?", (payload.org_id,)).fetchone()
        if not org:
            raise HTTPException(status_code=404, detail="Target organization not found.")
        fetch_fn = (lambda _id, _tab: payload.rows) if payload.rows is not None else None
        return run_sheets_sync_for_org(
            conn,
            payload.org_id,
            actor_id="apps-script-webhook",
            fetch_rows_fn=fetch_fn,
            spreadsheet_id_override=payload.spreadsheet_id,
        )


@app.get("/api/workspace/what-changed")
def get_what_changed(user: UserOut = Depends(require_internal_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, action, details_json, created_at FROM audit_logs
            WHERE org_id = ? AND action IN ('SHEETS_SYNC_CHANGED', 'MANUAL_STOCK_SAVED', 'DATA_IMPORT_COMMITTED')
            ORDER BY created_at DESC LIMIT 20
            """,
            (user.org_id,),
        ).fetchall()
        out = []
        for r in rows:
            out.append({"id": r["id"], "action": r["action"], "details": json.loads(r["details_json"] or "{}"), "created_at": r["created_at"]})
        return out


@app.get("/api/briefing/daily")
def daily_briefing(user: UserOut = Depends(require_internal_user)) -> dict[str, Any]:
    with db_session() as conn:
        sc_row = conn.execute("SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)).fetchone()
        if not sc_row:
            return {"headline": "No active workspace scenario.", "summary": "Enter stock or describe a supply problem to start.", "mode": "deterministic_evidence_summary"}
        sc = _row_to_scenario(sc_row)
        sim = simulate_scenario(conn, user.org_id, sc, include_options=False)
        pending_decs = conn.execute(
            "SELECT COUNT(*) AS c FROM decisions WHERE org_id = ? AND status IN ('proposed', 'pending_manager')",
            (user.org_id,),
        ).fetchone()["c"]
        fallback = f"{sim.briefing_headline} {sim.briefing_subtext} Pending decisions: {pending_decs}."
        summary, mode = polish_grounded_text(
            "Write a concise 2-sentence daily supply planning briefing from these exact computed figures.",
            {
                "headline": sim.briefing_headline,
                "revenue_at_risk": sim.kpis.revenue_at_risk,
                "exposed_orders": sim.kpis.exposed_orders_count,
                "open_shortages": sim.kpis.open_shortages_count,
                "pending_decisions": pending_decs,
            },
            fallback,
        )
        return {"headline": sim.briefing_headline, "summary": summary, "mode": mode, "pending_decisions": pending_decs, "dataset_version": sim.dataset_version}


@app.post("/api/cases/transcribe-audio")
async def transcribe_audio_route(
    file: UploadFile = File(...),
    user: Optional[UserOut] = Depends(get_optional_user),
) -> dict[str, Any]:
    raw = await file.read()
    return transcribe_audio_gemini(raw, mime_type=file.content_type or "audio/webm")


@app.get("/api/config/public")
def public_config() -> dict[str, Any]:
    """Non-secret runtime capabilities for UI states (never exposes private keys)."""
    mb = get_env("MAPBOX_TOKEN")
    return {
        "gemini_configured": is_gemini_configured(),
        "mapbox_public_token": mb if mb.startswith("pk.") else None,
        "sheets_configured": bool(get_env("GOOGLE_SERVICE_ACCOUNT_JSON") and get_env("GOOGLE_SHEET_ID")),
    }


# ---------------------------------------------------------------------------
# Reports (Genuine downloadable CSV & PDF)
# ---------------------------------------------------------------------------
@app.get("/api/reports/export")
def export_report(
    format: Literal["csv", "pdf"] = "csv",
    scenario_id: Optional[str] = None,
    warehouse: Optional[str] = None,
    user: UserOut = Depends(require_internal_user),
) -> Response:
    with db_session() as conn:
        org = conn.execute("SELECT name FROM organizations WHERE id = ?", (user.org_id,)).fetchone()
        sc_row = (
            conn.execute("SELECT * FROM scenarios WHERE id = ? AND org_id = ?", (scenario_id, user.org_id)).fetchone()
            if scenario_id
            else conn.execute("SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)).fetchone()
        )
        if not sc_row:
            raise HTTPException(status_code=404, detail="Scenario not found.")
        sc = _row_to_scenario(sc_row)
        sim = simulate_scenario(conn, user.org_id, sc, include_options=False)
        decisions = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM decisions WHERE org_id = ? AND scenario_id = ? ORDER BY created_at DESC",
                (user.org_id, sc.id),
            ).fetchall()
        ]

        if format == "csv":
            data = generate_report_csv(sim, decisions, warehouse_filter=warehouse)
            return Response(
                content=data,
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="relay-report-{sc.id}.csv"'},
            )
        pdf_bytes = generate_report_pdf(
            sim,
            decisions,
            org_name=org["name"] if org else "Apex Pumps",
            generated_by=f"{user.name} ({user.role})",
            warehouse_filter=warehouse,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="relay-report-{sc.id}.pdf"'},
        )
