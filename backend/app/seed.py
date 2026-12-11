from __future__ import annotations

import json
import math
import os
import random
import uuid
from datetime import date, datetime, timedelta, timezone

from .auth import hash_password
from .db import db_session


DEFAULT_DEMO_PASS = os.environ.get("RELAY_DEFAULT_PASSWORD", "relay-demo-2026")


def _clear_org_data(conn, org_id: str) -> None:
    for table in [
        "custom_dataset_decisions",
        "custom_dataset_uploads",
        "uploaded_file_snapshots",
        "sync_conflicts",
        "oauth_tokens",
        "case_versions",
        "cases",
        "business_profiles",
        "import_batches",
        "data_sources",
        "demand_baselines",
        "jobs",
        "audit_logs",
        "comments",
        "integration_configs",
        "alerts",
        "preference_weights",
        "approval_rules",
        "decisions",
        "scenarios",
        "historical_demand",
        "customer_orders",
        "inbound_deliveries",
        "transport_routes",
        "inventory",
        "supplier_items",
        "bom_edges",
        "items",
        "suppliers",
        "warehouses",
        "sessions",
        "users",
    ]:
        conn.execute(f"DELETE FROM {table} WHERE org_id = ?", (org_id,))


def create_empty_workspace(
    conn,
    *,
    org_id: str,
    org_name: str,
    owner_email: str,
    owner_name: str,
    password: str,
    role: str = "admin",
) -> str:
    """Create a genuinely empty real workspace with zero sample products, inventory, or orders."""
    now = datetime.now(timezone.utc).isoformat()
    today_s = date.today().isoformat()
    conn.execute(
        """
        INSERT INTO organizations (id, name, is_demo, currency, dataset_version, created_at)
        VALUES (?, ?, 0, 'INR', 'v0', ?)
        """,
        (org_id, org_name, now),
    )
    user_id = f"usr-{uuid.uuid4().hex[:10]}"
    conn.execute(
        """
        INSERT INTO users (id, org_id, email, name, role, supplier_id, password_hash, created_at)
        VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
        """,
        (user_id, org_id, owner_email.strip().lower(), owner_name.strip(), role, hash_password(password), now),
    )
    # Empty active baseline scenario (horizon starts today)
    conn.execute(
        """
        INSERT INTO scenarios (
            id, org_id, name, description, preset_type, horizon_start, horizon_days,
            events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
        ) VALUES (?, ?, 'Current Operations', 'Live workspace baseline.', 'baseline', ?, 30, '[]', 1.0, NULL, 1, 1, 1, ?, ?)
        """,
        (f"{org_id}-SCN-BASE", org_id, today_s, user_id, now),
    )
    conn.execute(
        """
        INSERT INTO approval_rules (id, org_id, name, enabled, max_incremental_cost, allowed_risk_levels_json, require_qualified_only, updated_by, updated_at)
        VALUES (?, ?, 'Low-cost pre-qualified transfer auto-approval', 0, 25000.0, '["Low", "Medium"]', 1, ?, ?)
        """,
        (f"{org_id}-RULE-LOWCOST", org_id, user_id, now),
    )
    conn.execute(
        """
        INSERT INTO preference_weights (org_id, w_cost, w_service, w_co2, approvals_count, rejections_count, history_influence_json, updated_at)
        VALUES (?, 0.45, 0.40, 0.15, 0, 0, '[]', ?)
        """,
        (org_id, now),
    )
    # Honest unconfigured connector statuses
    for prov, label in [
        ("google_sheets", "Google Sheets (Read-Only OAuth)"),
        ("erp_tally_sap", "ERP Adapter (TallyPrime / SAP S/4HANA)"),
        ("weather_open_meteo", "Open-Meteo Regional Weather"),
        ("slack_alerts", "Slack Dispatch Alerts"),
        ("email_smtp", "Email Alerts (SMTP)"),
        ("whatsapp_alerts", "WhatsApp Business Alerts"),
    ]:
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, ?, ?, 'credentials_missing', NULL, NULL, '{}', '{}')
            """,
            (f"{org_id}-SRC-{prov}", org_id, prov, label),
        )
    return user_id


def _seed_empty_live_org(conn) -> None:
    """Real live workspace starts EMPTY — zero sample inventory, products, or orders."""
    org_id = "org-live"
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR REPLACE INTO organizations (id, name, is_demo, currency, dataset_version, created_at)
        VALUES (?, 'My Manufacturing Workspace', 0, 'INR', 'v0', ?)
        """,
        (org_id, now),
    )
    _clear_org_data(conn, org_id)
    pw_hash = hash_password(DEFAULT_DEMO_PASS)
    for uid, email, name, role in [
        ("usr-planner-live", "planner@apexpumps.in", "Rohan Deshmukh", "planner"),
        ("usr-manager-live", "manager@apexpumps.in", "Meera Kulkarni", "manager"),
        ("usr-admin-live", "admin@apexpumps.in", "Vikram Nair", "admin"),
    ]:
        conn.execute(
            """
            INSERT INTO users (id, org_id, email, name, role, supplier_id, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (uid, org_id, email, name, role, pw_hash, now),
        )
    conn.execute(
        """
        INSERT INTO scenarios (
            id, org_id, name, description, preset_type, horizon_start, horizon_days,
            events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
        ) VALUES (?, ?, 'Current Operations', 'Empty real workspace baseline.', 'baseline', '2026-10-01', 30, '[]', 1.0, NULL, 1, 1, 1, 'usr-admin-live', ?)
        """,
        (f"{org_id}-SCN-BASE", org_id, now),
    )
    conn.execute(
        """
        INSERT INTO approval_rules (id, org_id, name, enabled, max_incremental_cost, allowed_risk_levels_json, require_qualified_only, updated_by, updated_at)
        VALUES (?, ?, 'Low-cost pre-qualified transfer auto-approval', 0, 25000.0, '["Low", "Medium"]', 1, 'usr-admin-live', ?)
        """,
        (f"{org_id}-RULE-LOWCOST", org_id, now),
    )
    conn.execute(
        """
        INSERT INTO preference_weights (org_id, w_cost, w_service, w_co2, approvals_count, rejections_count, history_influence_json, updated_at)
        VALUES (?, 0.45, 0.40, 0.15, 0, 0, '[]', ?)
        """,
        (org_id, now),
    )
    for prov, label in [
        ("google_sheets", "Google Sheets (Read-Only OAuth)"),
        ("erp_tally_sap", "ERP Adapter (TallyPrime / SAP S/4HANA)"),
        ("weather_open_meteo", "Open-Meteo Regional Weather"),
        ("slack_alerts", "Slack Dispatch Alerts"),
        ("email_smtp", "Email Alerts (SMTP)"),
        ("whatsapp_alerts", "WhatsApp Business Alerts"),
    ]:
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, ?, ?, 'credentials_missing', NULL, NULL, '{}', '{}')
            """,
            (f"{org_id}-SRC-{prov}", org_id, prov, label),
        )


def _seed_demo_org(conn) -> None:
    """Isolated presentation demo workspace with Sample Data."""
    org_id = "org-demo"
    is_demo = 1
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR REPLACE INTO organizations (id, name, is_demo, currency, dataset_version, created_at)
        VALUES (?, 'Apex Pumps — Sample Data Presentation', 1, 'INR', 'v2026.10.1', ?)
        """,
        (org_id, now),
    )
    _clear_org_data(conn, org_id)

    pw_hash = hash_password(DEFAULT_DEMO_PASS)
    users = [
        ("usr-planner-demo", "planner+demo@apexpumps.in", "Rohan Deshmukh", "planner", None),
        ("usr-manager-demo", "manager+demo@apexpumps.in", "Meera Kulkarni", "manager", None),
        ("usr-admin-demo", "admin+demo@apexpumps.in", "Vikram Nair", "admin", None),
        ("usr-sup-shen-demo", "shenzhen+demo@supplier.relay", "Shenzhen Precision Drives Portal", "supplier", "SUP-SHEN-MC"),
        ("usr-sup-coim-demo", "coimbatore+demo@supplier.relay", "Coimbatore Motor Controls Portal", "supplier", "SUP-COIM-BK"),
    ]
    for uid, email, name, role, sup_id in users:
        conn.execute(
            """
            INSERT INTO users (id, org_id, email, name, role, supplier_id, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, org_id, email, name, role, sup_id, pw_hash, now),
        )

    warehouses = [
        ("WH-PUNE", "Pune Assembly Line & Plant", "Pune", "India", 18.5204, 73.8567, 1),
        ("WH-BLR", "Bengaluru Buffer & Southern DC", "Bengaluru", "India", 12.9716, 77.5946, 0),
    ]
    for code, name, city, country, lat, lng, is_asm in warehouses:
        conn.execute(
            """
            INSERT INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-{code}", org_id, code, name, city, country, lat, lng, is_asm),
        )

    suppliers = [
        ("SUP-SHEN-MC", "Shenzhen Precision Drives Co.", "Shenzhen", "China", 22.5431, 114.0579, "active", 0.84, 0.94, 0.91, 0.62, 10),
        ("SUP-COIM-BK", "Coimbatore Motor Controls Ltd.", "Coimbatore", "India", 11.0168, 76.9558, "qualified_inactive", 0.93, 0.92, 0.68, 0.55, 4),
        ("SUP-BENG-IMP", "Belagavi Foundry & Impellers", "Belagavi", "India", 15.8497, 74.4977, "active", 0.95, 0.96, 0.85, 0.78, 3),
        ("SUP-VAD-SEAL", "Vadodara Elastomers & Seals", "Vadodara", "India", 22.3072, 73.1812, "active", 0.92, 0.95, 0.82, 0.74, 3),
        ("SUP-PUNE-CAP", "Chakan Passive Electronics", "Chakan", "India", 18.7606, 73.8636, "active", 0.97, 0.94, 0.88, 0.85, 2),
        ("SUP-CHEN-AL", "Chennai Valve Forgings", "Chennai", "India", 13.0827, 80.2707, "qualified_inactive", 0.90, 0.91, 0.72, 0.65, 4),
    ]
    for row in suppliers:
        conn.execute(
            """
            INSERT INTO suppliers (
                id, org_id, code, name, city, country, lat, lng, status,
                otd_score, quality_score, cost_score, capacity_headroom, lead_time_days
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-{row[0]}", org_id, *row),
        )

    items = [
        ("PUMP-IND-400", "Industrial Centrifugal Pump 400V", "finished_product", "units", 18500.0, 28500.0, 5, 42.0),
        ("PUMP-AGR-220", "Submersible Agricultural Pump 220V", "finished_product", "units", 11200.0, 17400.0, 5, 24.0),
        ("PUMP-VALVE-90", "Manual Bypass Valve Assembly 90mm", "finished_product", "units", 4800.0, 7900.0, 4, 9.5),
        ("SUB-DRIVE-400", "400V Variable Drive Module", "subassembly", "units", 5400.0, 0.0, 3, 4.2),
        ("COMP-CTRL-MC2", "Motor Controller MC-2 (IP65)", "component", "units", 4200.0, 0.0, 5, 1.8),
        ("COMP-CAP-HV", "High-Voltage Film Capacitor", "component", "units", 420.0, 0.0, 6, 0.25),
        ("COMP-IMP-SS", "SS316 Precision Impeller", "component", "units", 3100.0, 0.0, 5, 5.4),
        ("COMP-CAS-CI", "Cast-Iron Submersible Casing", "component", "units", 2400.0, 0.0, 5, 8.0),
        ("COMP-SEAL-VIT", "Viton Mechanical Shaft Seal", "component", "units", 950.0, 0.0, 5, 0.35),
        ("COMP-BODY-BR", "Forged Brass Valve Body", "component", "units", 1900.0, 0.0, 4, 3.2),
        ("COMP-GSK-EPDM", "EPDM Flange Gasket", "component", "units", 180.0, 0.0, 5, 0.1),
    ]
    for sku, name, itype, unit, cost, price, ss_days, wt in items:
        conn.execute(
            """
            INSERT INTO items (id, org_id, sku, name, item_type, unit, unit_cost, selling_price, safety_stock_days, weight_kg)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-{sku}", org_id, sku, name, itype, unit, cost, price, ss_days, wt),
        )

    bom_edges = [
        ("PUMP-IND-400", "SUB-DRIVE-400", 1.0, 0, None),
        ("SUB-DRIVE-400", "COMP-CTRL-MC2", 1.0, 0, None),
        ("SUB-DRIVE-400", "COMP-CAP-HV", 2.0, 0, None),
        ("PUMP-IND-400", "COMP-IMP-SS", 1.0, 0, None),
        ("PUMP-IND-400", "COMP-SEAL-VIT", 1.0, 0, None),
        ("PUMP-AGR-220", "COMP-CTRL-MC2", 1.0, 0, None),
        ("PUMP-AGR-220", "COMP-CAS-CI", 1.0, 0, None),
        ("PUMP-AGR-220", "COMP-SEAL-VIT", 1.0, 0, None),
        ("PUMP-VALVE-90", "COMP-BODY-BR", 1.0, 0, None),
        ("PUMP-VALVE-90", "COMP-GSK-EPDM", 2.0, 0, None),
    ]
    for idx, (parent, child, qty, is_sub, sub_for) in enumerate(bom_edges):
        conn.execute(
            """
            INSERT INTO bom_edges (id, org_id, parent_sku, child_sku, qty_per_parent, is_substitute, substitute_for_sku)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-BOM-{idx}", org_id, parent, child, qty, is_sub, sub_for),
        )

    supplier_items = [
        ("SUP-SHEN-MC", "COMP-CTRL-MC2", "active", 4200.0, 10, 4, 1.45, 20, 20, 260, 0.0, 4.8, 2.4, 14.2),
        ("SUP-COIM-BK", "COMP-CTRL-MC2", "qualified_inactive", 5150.0, 4, 2, 1.28, 10, 10, 120, 18000.0, 3.0, 1.4, 6.8),
        ("SUP-BENG-IMP", "COMP-IMP-SS", "active", 3100.0, 3, 1, 1.25, 15, 5, 220, 0.0, 2.5, 1.2, 5.2),
        ("SUP-BENG-IMP", "COMP-CAS-CI", "active", 2400.0, 3, 1, 1.25, 15, 5, 220, 0.0, 3.2, 1.6, 6.4),
        ("SUP-VAD-SEAL", "COMP-SEAL-VIT", "active", 950.0, 3, 1, 1.20, 25, 25, 400, 0.0, 1.4, 0.9, 3.4),
        ("SUP-VAD-SEAL", "COMP-GSK-EPDM", "active", 180.0, 2, 1, 1.20, 50, 25, 600, 0.0, 0.8, 0.5, 2.1),
        ("SUP-PUNE-CAP", "COMP-CAP-HV", "active", 420.0, 2, 1, 1.15, 50, 25, 800, 0.0, 0.6, 0.3, 1.8),
        ("SUP-PUNE-CAP", "COMP-BODY-BR", "active", 1900.0, 2, 1, 1.18, 20, 10, 350, 0.0, 1.6, 0.8, 3.9),
        ("SUP-CHEN-AL", "COMP-BODY-BR", "qualified_inactive", 2250.0, 4, 2, 1.22, 20, 10, 200, 12000.0, 2.0, 1.1, 4.8),
    ]
    for idx, row in enumerate(supplier_items):
        conn.execute(
            """
            INSERT INTO supplier_items (
                id, org_id, supplier_code, sku, qualification_status, unit_cost,
                lead_time_days, expedite_lead_time_days, expedite_cost_multiplier,
                moq, lot_size, weekly_capacity, activation_cost,
                co2_kg_per_unit_sea, co2_kg_per_unit_road, co2_kg_per_unit_air
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-SI-{idx}", org_id, *row),
        )

    inv = [
        ("WH-PUNE", "PUMP-IND-400", 0.0, 50.0),
        ("WH-PUNE", "PUMP-AGR-220", 0.0, 40.0),
        ("WH-PUNE", "PUMP-VALVE-90", 96.0, 48.0),
        ("WH-PUNE", "SUB-DRIVE-400", 0.0, 20.0),
        ("WH-PUNE", "COMP-CTRL-MC2", 144.0, 90.0),
        ("WH-PUNE", "COMP-CAP-HV", 640.0, 120.0),
        ("WH-PUNE", "COMP-IMP-SS", 320.0, 50.0),
        ("WH-PUNE", "COMP-CAS-CI", 290.0, 40.0),
        ("WH-PUNE", "COMP-SEAL-VIT", 560.0, 90.0),
        ("WH-PUNE", "COMP-BODY-BR", 420.0, 60.0),
        ("WH-PUNE", "COMP-GSK-EPDM", 880.0, 120.0),
        ("WH-BLR", "PUMP-IND-400", 35.0, 15.0),
        ("WH-BLR", "PUMP-AGR-220", 35.0, 12.0),
        ("WH-BLR", "PUMP-VALVE-90", 45.0, 15.0),
        ("WH-BLR", "COMP-CTRL-MC2", 100.0, 20.0),
        ("WH-BLR", "COMP-SEAL-VIT", 140.0, 30.0),
    ]
    for wh, sku, on_hand, ss in inv:
        conn.execute(
            """
            INSERT INTO inventory (
                id, org_id, warehouse_code, sku, on_hand_qty, safety_stock_qty,
                source, observation_time, sync_time, actor_id, dataset_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'sample_seed', ?, ?, 'usr-admin-demo', 'v2026.10.1', ?)
            """,
            (f"{org_id}-INV-{wh}-{sku}", org_id, wh, sku, on_hand, ss, now, now, now),
        )

    # Demand baselines persisted in DB (no hardcoded lookup in engine)
    demands = [
        ("WH-PUNE", "PUMP-IND-400", 10.0, "2026-10-01"),
        ("WH-PUNE", "PUMP-AGR-220", 8.0, "2026-10-01"),
        ("WH-PUNE", "PUMP-VALVE-90", 12.0, "2026-10-01"),
        ("WH-BLR", "PUMP-AGR-220", 1.0, "2026-10-01"),
    ]
    for wh, sku, daily_d, sd in demands:
        conn.execute(
            """
            INSERT INTO demand_baselines (
                id, org_id, warehouse_code, sku, daily_demand, start_date,
                source, observation_time, sync_time, actor_id, dataset_version, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'sample_seed', ?, ?, 'usr-admin-demo', 'v2026.10.1', ?)
            """,
            (f"{org_id}-DB-{wh}-{sku}", org_id, wh, sku, daily_d, sd, now, now, now),
        )

    routes = [
        ("WH-BLR", "WH-PUNE", "road", 1, 240.0, 1.35, 120),
        ("WH-BLR", "WH-PUNE", "air", 0, 780.0, 5.40, 80),
        ("SUP-SHEN-MC", "WH-PUNE", "sea", 10, 310.0, 4.80, 300),
        ("SUP-SHEN-MC", "WH-PUNE", "air", 4, 1450.0, 14.20, 150),
        ("SUP-COIM-BK", "WH-PUNE", "road", 4, 280.0, 1.40, 80),
        ("SUP-COIM-BK", "WH-PUNE", "air", 2, 860.0, 6.80, 60),
    ]
    for idx, (frm, to, mode, lt, cost, co2, cap) in enumerate(routes):
        conn.execute(
            """
            INSERT INTO transport_routes (id, org_id, from_code, to_code, mode, lead_time_days, cost_per_unit, co2_kg_per_unit, daily_capacity)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-RT-{idx}", org_id, frm, to, mode, lt, cost, co2, cap),
        )

    inbound = [
        ("INB-104", "SUP-SHEN-MC", "WH-PUNE", "COMP-CTRL-MC2", 90.0, "2026-10-06", "in_transit"),
        ("INB-109", "SUP-SHEN-MC", "WH-PUNE", "COMP-CTRL-MC2", 240.0, "2026-10-12", "scheduled"),
        ("INB-118", "SUP-SHEN-MC", "WH-PUNE", "COMP-CTRL-MC2", 240.0, "2026-10-25", "scheduled"),
        ("INB-201", "SUP-BENG-IMP", "WH-PUNE", "COMP-IMP-SS", 150.0, "2026-10-11", "scheduled"),
        ("INB-202", "SUP-BENG-IMP", "WH-PUNE", "COMP-CAS-CI", 120.0, "2026-10-11", "scheduled"),
        ("INB-301", "SUP-VAD-SEAL", "WH-PUNE", "COMP-SEAL-VIT", 250.0, "2026-10-13", "scheduled"),
        ("INB-401", "SUP-PUNE-CAP", "WH-PUNE", "COMP-BODY-BR", 240.0, "2026-10-10", "scheduled"),
    ]
    for ref, sup, wh, sku, qty, exp, st in inbound:
        conn.execute(
            """
            INSERT INTO inbound_deliveries (id, org_id, delivery_ref, supplier_code, warehouse_code, sku, qty, expected_date, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (f"{org_id}-{ref}", org_id, ref, sup, wh, sku, qty, exp, st),
        )

    orders = [
        ("ORD-8790", "Western Industrial Boilers", "WH-PUNE", "PUMP-IND-400", 60.0, "2026-10-06", "standard", 28500.0, 1200.0),
        ("ORD-8801", "Maharashtra Lift Corp", "WH-PUNE", "PUMP-IND-400", 60.0, "2026-10-12", "high", 28500.0, 1500.0),
        ("ORD-8804", "Vidarbha Agri Co-op", "WH-PUNE", "PUMP-AGR-220", 96.0, "2026-10-12", "standard", 17400.0, 700.0),
        ("ORD-8812", "Kirloskar Agro Irrigation", "WH-PUNE", "PUMP-IND-400", 20.0, "2026-10-14", "critical", 28500.0, 2200.0),
        ("ORD-8819", "Deccan Water Works", "WH-PUNE", "PUMP-IND-400", 20.0, "2026-10-16", "high", 28500.0, 1400.0),
        ("ORD-8824", "Sahyadri Co-op Farms", "WH-PUNE", "PUMP-AGR-220", 24.0, "2026-10-15", "high", 17400.0, 950.0),
        ("ORD-8831", "Narmada Municipal Supply", "WH-PUNE", "PUMP-IND-400", 30.0, "2026-10-20", "critical", 28500.0, 2400.0),
        ("ORD-8839", "Kaveri Lift Irrigation", "WH-PUNE", "PUMP-AGR-220", 24.0, "2026-10-21", "standard", 17400.0, 600.0),
        ("ORD-8845", "Konkan Process Piping", "WH-PUNE", "PUMP-VALVE-90", 36.0, "2026-10-16", "standard", 7900.0, 350.0),
        ("ORD-8852", "Mysore Agri Distributors", "WH-BLR", "PUMP-AGR-220", 16.0, "2026-10-18", "high", 17400.0, 800.0),
    ]
    for ref, cust, wh, sku, qty, due, prio, price, pen in orders:
        conn.execute(
            """
            INSERT INTO customer_orders (id, org_id, order_ref, customer_name, warehouse_code, sku, qty, due_date, priority, unit_price, penalty_per_day_late, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
            """,
            (f"{org_id}-{ref}", org_id, ref, cust, wh, sku, qty, due, prio, price, pen),
        )

    rng = random.Random(42)
    start_hist = date(2026, 4, 4)
    for day_idx in range(180):
        d = start_hist + timedelta(days=day_idx)
        dow = d.weekday()
        weekly_factor = 1.12 if dow in (0, 1, 2) else (0.95 if dow in (3, 4) else 0.82)
        seasonal_wave = 1.0 + 0.14 * math.sin(2.0 * math.pi * day_idx / 90.0)
        is_festival = 1 if (date(2026, 8, 25) <= d <= date(2026, 8, 30) or date(2026, 9, 20) <= d <= date(2026, 9, 24)) else 0
        fest_boost = 1.38 if is_festival else 1.0
        for sku, base_mu in [("PUMP-IND-400", 10.0), ("PUMP-AGR-220", 8.0), ("PUMP-VALVE-90", 12.0)]:
            noise = rng.gauss(0.0, 0.85)
            val = max(1.0, round(base_mu * weekly_factor * seasonal_wave * fest_boost + noise))
            if day_idx == 112 and sku == "PUMP-IND-400":
                val = 23.0
            elif day_idx == 145 and sku == "PUMP-AGR-220":
                val = 1.0
            conn.execute(
                """
                INSERT INTO historical_demand (id, org_id, warehouse_code, sku, demand_date, qty, is_festival)
                VALUES (?, ?, 'WH-PUNE', ?, ?, ?, ?)
                """,
                (f"{org_id}-HD-{sku}-{day_idx}", org_id, sku, d.isoformat(), float(val), is_festival),
            )

    monday_events = [
        {
            "id": "EVT-SHEN-STRIKE-1",
            "preset_type": "labour_strike",
            "title": "Shenzhen Port & Drives Labour Strike",
            "start_date": "2026-10-10",
            "duration_days": 5,
            "affected_type": "supplier",
            "affected_code": "SUP-SHEN-MC",
            "capacity_pct": 0.0,
            "cost_multiplier": 1.0,
            "demand_multiplier": 1.0,
            "notes": "Dockworker & assembly stoppage affecting Shenzhen Precision Drives outbound lot INB-109.",
        }
    ]
    conn.execute(
        """
        INSERT INTO scenarios (
            id, org_id, name, description, preset_type, horizon_start, horizon_days,
            events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
        ) VALUES (?, ?, 'Baseline Operations (Oct 2026)', 'Uninterrupted inbound schedule.', 'baseline', '2026-10-01', 30, '[]', 1.0, NULL, 1, 0, 1, 'usr-planner-demo', ?)
        """,
        (f"{org_id}-SCN-BASE", org_id, now),
    )
    conn.execute(
        """
        INSERT INTO scenarios (
            id, org_id, name, description, preset_type, horizon_start, horizon_days,
            events_json, demand_multiplier, parent_scenario_id, version, is_active, is_baseline, created_by, updated_at
        ) VALUES (?, ?, 'Monday Briefing — Shenzhen 5-Day Strike', 'Sample disruption on SUP-SHEN-MC delaying INB-109.', 'labour_strike', '2026-10-01', 30, ?, 1.0, ?, 1, 1, 0, 'usr-planner-demo', ?)
        """,
        (f"{org_id}-SCN-MON", org_id, json.dumps(monday_events), f"{org_id}-SCN-BASE", now),
    )
    conn.execute(
        """
        INSERT INTO approval_rules (id, org_id, name, enabled, max_incremental_cost, allowed_risk_levels_json, require_qualified_only, updated_by, updated_at)
        VALUES (?, ?, 'Low-cost pre-qualified transfer auto-approval', 0, 25000.0, '["Low", "Medium"]', 1, 'usr-admin-demo', ?)
        """,
        (f"{org_id}-RULE-LOWCOST", org_id, now),
    )
    conn.execute(
        """
        INSERT INTO preference_weights (org_id, w_cost, w_service, w_co2, approvals_count, rejections_count, history_influence_json, updated_at)
        VALUES (?, 0.45, 0.40, 0.15, 0, 0, '[]', ?)
        """,
        (org_id, now),
    )
    alerts = [
        (f"{org_id}-ALT-1", "critical", "Port Labor Feed (Shenzhen Yantian)", "Shenzhen dock & industrial park strike confirmed (5-day notice)", "Sample signal: carrier advisory confirms 5-day halt at Yantian feeder terminal.", 22.56, 114.27, 19.4, "verified_disruption", "SUP-SHEN-MC"),
        (f"{org_id}-ALT-2", "medium", "Open-Meteo Regional Weather Signal", "Tropical squall advisory 48 km SE of Coimbatore", "Nearby storm signal only — no plant shutdown verified.", 10.72, 77.26, 48.2, "unverified_signal", "SUP-COIM-BK"),
    ]
    for aid, sev, src, title, msg, lat, lng, dist, verif, sup in alerts:
        conn.execute(
            """
            INSERT INTO alerts (id, org_id, severity, source, title, message, lat, lng, distance_km, verification_status, linked_supplier_code, is_read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (aid, org_id, sev, src, title, msg, lat, lng, dist, verif, sup, now),
        )
    for prov, mode, cfg, st in [
        ("weather_open_meteo", "live_or_fixture", {"endpoint": "https://api.open-meteo.com/v1/forecast", "radius_km": 75}, "ready_public_api"),
        ("google_sheets_sync", "fixture_demo", {"credentials_configured": False}, "credentials_missing"),
        ("erp_tally_sap", "fixture_demo", {"dry_run_only": True, "credentials_configured": False}, "credentials_missing"),
        ("slack_alerts", "fixture_demo", {"credentials_configured": False}, "credentials_missing"),
        ("email_smtp", "fixture_demo", {"credentials_configured": False}, "credentials_missing"),
        ("whatsapp_alerts", "fixture_demo", {"credentials_configured": False}, "credentials_missing"),
    ]:
        conn.execute(
            """
            INSERT INTO integration_configs (id, org_id, provider, mode, config_json, last_sync_at, last_status, last_error, retry_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 0)
            """,
            (f"{org_id}-INT-{prov}", org_id, prov, mode, json.dumps(cfg), now, st),
        )
        conn.execute(
            """
            INSERT INTO data_sources (id, org_id, provider, label, status, last_sync_at, last_error, config_json, field_ownership_json)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, '{}')
            """,
            (f"{org_id}-SRC-{prov}", org_id, prov, prov, st, now, json.dumps(cfg)),
        )
    conn.execute(
        """
        INSERT INTO business_profiles (
            id, org_id, name, business_type, sector, scale, city_region,
            typical_items_json, item_traits_json, summary_line, is_default, is_user_edited, created_at, updated_at
        ) VALUES (?, ?, ?, 'manufacturer', 'industrial & agricultural pumps', 'medium', 'Pune', ?, ?, ?, 1, 0, ?, ?)
        """,
        (
            f"{org_id}-BIZ-APEX",
            org_id,
            "Apex Pumps India Pvt. Ltd.",
            json.dumps(["pumps", "motor controllers", "impellers", "seals", "capacitors"]),
            json.dumps({"perishable": False, "seasonal": True, "regulated": False, "made_from_components": True}),
            "Pump manufacturer in Pune · industrial & agricultural pumps · medium scale",
            now,
            now,
        ),
    )


def ensure_seeded() -> None:
    with db_session() as conn:
        live = conn.execute("SELECT id FROM organizations WHERE id = 'org-live'").fetchone()
        if not live:
            _seed_empty_live_org(conn)
        demo = conn.execute("SELECT id FROM organizations WHERE id = 'org-demo'").fetchone()
        if not demo:
            _seed_demo_org(conn)
        else:
            has_demo_bp = conn.execute(
                "SELECT id FROM business_profiles WHERE org_id = 'org-demo' LIMIT 1"
            ).fetchone()
            if not has_demo_bp:
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """
                    INSERT INTO business_profiles (
                        id, org_id, name, business_type, sector, scale, city_region,
                        typical_items_json, item_traits_json, summary_line, is_default, is_user_edited, created_at, updated_at
                    ) VALUES ('org-demo-BIZ-APEX', 'org-demo', 'Apex Pumps India Pvt. Ltd.', 'manufacturer', 'industrial & agricultural pumps', 'medium', 'Pune', ?, ?, ?, 1, 0, ?, ?)
                    """,
                    (
                        json.dumps(["pumps", "motor controllers", "impellers", "seals", "capacitors"]),
                        json.dumps({"perishable": False, "seasonal": True, "regulated": False, "made_from_components": True}),
                        "Pump manufacturer in Pune · industrial & agricultural pumps · medium scale",
                        now,
                        now,
                    ),
                )


def reset_demo_org() -> None:
    """Resets ONLY org-demo (Sample Data). Never touches org-live or any real user workspace."""
    with db_session() as conn:
        _seed_demo_org(conn)
