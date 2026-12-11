from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional

import openpyxl

EntityKind = Literal["inventory", "products", "suppliers", "bom", "demand", "orders"]

REQUIRED_COLUMNS: dict[EntityKind, list[str]] = {
    "inventory": ["warehouse_code", "sku", "on_hand_qty", "safety_stock_qty"],
    "products": ["sku", "name", "item_type", "unit", "unit_cost", "selling_price"],
    "suppliers": ["code", "name", "city", "country", "status", "lead_time_days"],
    "bom": ["parent_sku", "child_sku", "qty_per_parent"],
    "demand": ["warehouse_code", "sku", "daily_demand", "start_date"],
    "orders": ["order_ref", "customer_name", "warehouse_code", "sku", "qty", "due_date", "priority"],
}

OPTIONAL_COLUMNS: dict[EntityKind, list[str]] = {
    "inventory": ["observation_time"],
    "products": ["safety_stock_days", "weight_kg"],
    "suppliers": ["otd_score", "quality_score", "cost_score"],
    "bom": [],
    "demand": [],
    "orders": ["unit_price", "penalty_per_day_late"],
}

TEMPLATE_GUIDE: dict[EntityKind, dict[str, Any]] = {
    "inventory": {
        "title": "Stock Snapshot (Balances)",
        "unlocks": "Days of coverage and first unmet-demand date (pair with Daily Demand).",
        "notes": "Balances replace the snapshot for each (warehouse_code, sku); re-importing never doubles stock.",
    },
    "demand": {
        "title": "Expected Daily Demand",
        "unlocks": "Coverage runway & unmet-demand dates without needing customer orders yet.",
        "notes": "Requires SKU, warehouse_code, daily_demand (>0), and start_date (YYYY-MM-DD).",
    },
    "products": {
        "title": "Product & Component Master",
        "unlocks": "Revenue at risk, margin impact, and unit weights (requires unit_cost & selling_price).",
        "notes": "item_type must be finished_product, subassembly, or component.",
    },
    "orders": {
        "title": "Customer Orders",
        "unlocks": "Order-Risk Dispatch Board (Order / Promised / Projected / Days late).",
        "notes": "priority must be critical, high, or standard; due_date in YYYY-MM-DD.",
    },
    "bom": {
        "title": "Bill of Materials (BOM)",
        "unlocks": "Multi-tier component cascade and shared-part shortage detection.",
        "notes": "Cycles (A -> B -> A) are rejected automatically.",
    },
    "suppliers": {
        "title": "Suppliers & Lead Times",
        "unlocks": "Alternate sourcing, disruption simulation, and resilience scorecards.",
        "notes": "status must be active, qualified_inactive, or suspended.",
    },
}


def generate_blank_template(entity_kind: EntityKind, fmt: Literal["csv", "xlsx"] = "csv") -> bytes:
    """Return a blank template (headers only, zero fake rows)."""
    cols = REQUIRED_COLUMNS[entity_kind] + OPTIONAL_COLUMNS[entity_kind]
    if fmt == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = entity_kind
        ws.append(cols)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    return buf.getvalue().encode("utf-8")


def parse_tabular_bytes(filename: str, raw: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return [], []
        headers = [str(c).strip() if c is not None else "" for c in all_rows[0]]
        records = []
        for idx, row_vals in enumerate(all_rows[1:], start=2):
            if all(v is None or str(v).strip() == "" for v in row_vals):
                continue
            rec = {"__row": idx}
            for h, v in zip(headers, row_vals):
                if h:
                    rec[h] = "" if v is None else str(v).strip()
            records.append(rec)
        return [h for h in headers if h], records

    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or []) if h]
    records = []
    for idx, row in enumerate(reader, start=2):
        rec = {"__row": idx}
        for k, v in row.items():
            if k:
                rec[k.strip()] = (v or "").strip()
        records.append(rec)
    return headers, records


def _has_bom_cycle(edges: list[tuple[str, str]]) -> Optional[list[str]]:
    adj: dict[str, list[str]] = defaultdict(list)
    nodes: set[str] = set()
    for p, c in edges:
        adj[p].append(c)
        nodes.add(p)
        nodes.add(c)

    state: dict[str, int] = {}
    path: list[str] = []

    def dfs(u: str) -> Optional[list[str]]:
        state[u] = 1
        path.append(u)
        for v in adj.get(u, []):
            if state.get(v, 0) == 1:
                cycle_start = path.index(v)
                return path[cycle_start:] + [v]
            if state.get(v, 0) == 0:
                res = dfs(v)
                if res:
                    return res
        path.pop()
        state[u] = 2
        return None

    for n in sorted(nodes):
        if state.get(n, 0) == 0:
            res = dfs(n)
            if res:
                return res
    return None


def _bump_dataset_version(conn, org_id: str) -> str:
    org = conn.execute("SELECT dataset_version FROM organizations WHERE id = ?", (org_id,)).fetchone()
    cur = org["dataset_version"] if org else "v0"
    if cur.startswith("v") and cur[1:].isdigit():
        nxt = f"v{int(cur[1:]) + 1}"
    else:
        nxt = f"{cur}+1"
    conn.execute("UPDATE organizations SET dataset_version = ? WHERE id = ?", (nxt, org_id))
    return nxt


def validate_and_preview_import(
    *,
    conn,
    org_id: str,
    entity_kind: EntityKind,
    filename: str,
    raw: bytes,
    column_mapping: Optional[dict[str, str]] = None,
    duplicate_policy: Literal["error", "keep_last"] = "error",
) -> dict[str, Any]:
    headers, raw_rows = parse_tabular_bytes(filename, raw)
    req_cols = REQUIRED_COLUMNS[entity_kind]

    mapping = dict(column_mapping or {})
    for col in req_cols:
        if col not in mapping:
            match = next((h for h in headers if h.lower() == col.lower()), None)
            if match:
                mapping[col] = match

    errors: list[dict[str, Any]] = []
    warnings: list[str] = []

    missing_cols = [c for c in req_cols if not mapping.get(c) or mapping[c] not in headers]
    if missing_cols:
        errors.append(
            {
                "row": 1,
                "column": ", ".join(missing_cols),
                "message": f"Missing required mapped columns: {', '.join(missing_cols)}",
            }
        )
        return {
            "valid": False,
            "entity_kind": entity_kind,
            "headers": headers,
            "suggested_mapping": mapping,
            "total_rows": len(raw_rows),
            "preview_rows": raw_rows[:10],
            "errors": errors,
            "warnings": warnings,
        }

    known_skus = {r["sku"] for r in conn.execute("SELECT sku FROM items WHERE org_id = ?", (org_id,)).fetchall()}
    known_whs = {r["code"] for r in conn.execute("SELECT code FROM warehouses WHERE org_id = ?", (org_id,)).fetchall()}

    normalized_rows: list[dict[str, Any]] = []
    seen_keys: dict[tuple[str, ...], int] = {}

    for rec in raw_rows:
        row_num = rec["__row"]
        mapped: dict[str, Any] = {"__row": row_num}
        for target_col in req_cols:
            src_col = mapping[target_col]
            mapped[target_col] = rec.get(src_col, "")

        for date_col in ("effective_date", "as_of_date", "start_date", "due_date"):
            if date_col in mapped and mapped[date_col]:
                try:
                    date.fromisoformat(str(mapped[date_col])[:10])
                    mapped[date_col] = str(mapped[date_col])[:10]
                except ValueError:
                    errors.append(
                        {"row": row_num, "column": date_col, "message": f"Invalid ISO date '{mapped[date_col]}'"}
                    )

        if entity_kind == "inventory":
            wh = mapped["warehouse_code"]
            sku = mapped["sku"]
            if wh not in known_whs:
                errors.append({"row": row_num, "column": "warehouse_code", "message": f"Unknown warehouse '{wh}'"})
            if sku not in known_skus:
                errors.append({"row": row_num, "column": "sku", "message": f"Unknown SKU '{sku}'"})
            try:
                oh = float(mapped["on_hand_qty"])
                if oh < 0:
                    errors.append({"row": row_num, "column": "on_hand_qty", "message": f"Negative inventory ({oh}) rejected"})
                mapped["on_hand_qty"] = oh
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "on_hand_qty", "message": f"Invalid number '{mapped['on_hand_qty']}'"})
            try:
                ss = float(mapped["safety_stock_qty"])
                if ss < 0:
                    errors.append({"row": row_num, "column": "safety_stock_qty", "message": f"Negative safety stock ({ss}) rejected"})
                mapped["safety_stock_qty"] = ss
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "safety_stock_qty", "message": f"Invalid number '{mapped['safety_stock_qty']}'"})
            mapped["observation_time"] = rec.get("observation_time") or None
            key = (wh, sku)

        elif entity_kind == "products":
            sku = mapped["sku"]
            if not sku:
                errors.append({"row": row_num, "column": "sku", "message": "Empty SKU"})
            if mapped["item_type"] not in ("finished_product", "subassembly", "component"):
                errors.append({"row": row_num, "column": "item_type", "message": f"Invalid item_type '{mapped['item_type']}'"})
            for num_col in ("unit_cost", "selling_price"):
                try:
                    val = float(mapped[num_col])
                    if val < 0:
                        errors.append({"row": row_num, "column": num_col, "message": f"Negative {num_col} rejected"})
                    mapped[num_col] = val
                except (ValueError, TypeError):
                    errors.append({"row": row_num, "column": num_col, "message": f"Invalid number '{mapped[num_col]}'"})
            key = (sku,)

        elif entity_kind == "suppliers":
            code = mapped["code"]
            if not code:
                errors.append({"row": row_num, "column": "code", "message": "Empty supplier code"})
            if mapped["status"] not in ("active", "qualified_inactive", "suspended"):
                errors.append({"row": row_num, "column": "status", "message": f"Invalid status '{mapped['status']}'"})
            try:
                lt = int(float(mapped["lead_time_days"]))
                if lt < 0:
                    errors.append({"row": row_num, "column": "lead_time_days", "message": "Negative lead_time_days rejected"})
                mapped["lead_time_days"] = lt
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "lead_time_days", "message": f"Invalid integer '{mapped['lead_time_days']}'"})
            key = (code,)

        elif entity_kind == "bom":
            p = mapped["parent_sku"]
            c = mapped["child_sku"]
            if p not in known_skus:
                errors.append({"row": row_num, "column": "parent_sku", "message": f"Unknown parent_sku '{p}'"})
            if c not in known_skus:
                errors.append({"row": row_num, "column": "child_sku", "message": f"Unknown child_sku '{c}'"})
            if p == c:
                errors.append({"row": row_num, "column": "child_sku", "message": f"Self-referential BOM cycle on '{p}'"})
            try:
                q = float(mapped["qty_per_parent"])
                if q <= 0:
                    errors.append({"row": row_num, "column": "qty_per_parent", "message": "qty_per_parent must be > 0"})
                mapped["qty_per_parent"] = q
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "qty_per_parent", "message": f"Invalid number '{mapped['qty_per_parent']}'"})
            key = (p, c)

        elif entity_kind == "demand":
            wh = mapped["warehouse_code"]
            sku = mapped["sku"]
            if wh not in known_whs:
                errors.append({"row": row_num, "column": "warehouse_code", "message": f"Unknown warehouse '{wh}'"})
            if sku not in known_skus:
                errors.append({"row": row_num, "column": "sku", "message": f"Unknown SKU '{sku}'"})
            try:
                dd = float(mapped["daily_demand"])
                if dd < 0:
                    errors.append({"row": row_num, "column": "daily_demand", "message": "Negative daily_demand rejected"})
                mapped["daily_demand"] = dd
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "daily_demand", "message": f"Invalid number '{mapped['daily_demand']}'"})
            key = (wh, sku)

        elif entity_kind == "orders":
            ref = mapped["order_ref"]
            wh = mapped["warehouse_code"]
            sku = mapped["sku"]
            if not ref:
                errors.append({"row": row_num, "column": "order_ref", "message": "Empty order_ref"})
            if wh not in known_whs:
                errors.append({"row": row_num, "column": "warehouse_code", "message": f"Unknown warehouse '{wh}'"})
            if sku not in known_skus:
                errors.append({"row": row_num, "column": "sku", "message": f"Unknown SKU '{sku}'"})
            if mapped["priority"] not in ("critical", "high", "standard"):
                errors.append({"row": row_num, "column": "priority", "message": f"Invalid priority '{mapped['priority']}'"})
            try:
                q = float(mapped["qty"])
                if q <= 0:
                    errors.append({"row": row_num, "column": "qty", "message": "qty must be > 0"})
                mapped["qty"] = q
            except (ValueError, TypeError):
                errors.append({"row": row_num, "column": "qty", "message": f"Invalid number '{mapped['qty']}'"})
            mapped["unit_price"] = float(rec["unit_price"]) if rec.get("unit_price") else 0.0
            mapped["penalty_per_day_late"] = float(rec["penalty_per_day_late"]) if rec.get("penalty_per_day_late") else 0.0
            key = (ref,)

        if key in seen_keys:
            if duplicate_policy == "error":
                errors.append(
                    {
                        "row": row_num,
                        "column": req_cols[0],
                        "message": f"Duplicate key {key} (first seen at row {seen_keys[key]})",
                    }
                )
            else:
                warnings.append(f"Row {row_num} overwrote earlier duplicate {key} (keep_last policy).")
                key_len = len(key)
                key_cols = req_cols[:key_len]
                normalized_rows = [r for r in normalized_rows if tuple(r.get(k) for k in key_cols) != key]
        seen_keys[key] = row_num
        normalized_rows.append(mapped)

    if entity_kind == "bom" and not errors:
        existing_edges = [
            (r["parent_sku"], r["child_sku"])
            for r in conn.execute("SELECT parent_sku, child_sku FROM bom_edges WHERE org_id = ?", (org_id,)).fetchall()
        ]
        merged_edges = existing_edges + [(r["parent_sku"], r["child_sku"]) for r in normalized_rows]
        cycle = _has_bom_cycle(merged_edges)
        if cycle:
            errors.append(
                {
                    "row": normalized_rows[0]["__row"] if normalized_rows else 2,
                    "column": "parent_sku/child_sku",
                    "message": f"Cyclic bill of materials detected: {' -> '.join(cycle)}",
                }
            )

    file_hash = hashlib.sha256(raw).hexdigest()
    already_imported = conn.execute(
        "SELECT id, created_at FROM import_batches WHERE org_id = ? AND entity_kind = ? AND file_hash = ? ORDER BY created_at DESC LIMIT 1",
        (org_id, entity_kind, file_hash),
    ).fetchone()
    if already_imported:
        warnings.append(
            f"Exact same file was previously imported at {already_imported['created_at']}; snapshot replacement ensures no double counting."
        )

    return {
        "valid": len(errors) == 0 and len(normalized_rows) > 0,
        "entity_kind": entity_kind,
        "headers": headers,
        "suggested_mapping": mapping,
        "total_rows": len(raw_rows),
        "valid_rows_count": len(normalized_rows) if len(errors) == 0 else 0,
        "preview_rows": normalized_rows[:10],
        "errors": errors,
        "warnings": warnings,
        "file_hash": file_hash,
        "normalized_rows": normalized_rows if len(errors) == 0 else [],
    }


def commit_import(
    *,
    conn,
    org_id: str,
    actor_id: str,
    actor_role: str,
    entity_kind: EntityKind,
    filename: str,
    raw: bytes,
    column_mapping: Optional[dict[str, str]] = None,
    duplicate_policy: Literal["error", "keep_last"] = "error",
) -> dict[str, Any]:
    preview = validate_and_preview_import(
        conn=conn,
        org_id=org_id,
        entity_kind=entity_kind,
        filename=filename,
        raw=raw,
        column_mapping=column_mapping,
        duplicate_policy=duplicate_policy,
    )
    if not preview["valid"]:
        return {"committed": False, **preview}

    now = datetime.now(timezone.utc).isoformat()
    source_tag = "xlsx_import" if filename.lower().endswith((".xlsx", ".xlsm")) else "csv_import"
    new_version = _bump_dataset_version(conn, org_id)
    rows = preview["normalized_rows"]

    if entity_kind == "inventory":
        for r in rows:
            obs = r.get("observation_time") or now
            # Snapshot replacement (NEVER +=)
            conn.execute(
                """
                INSERT INTO inventory (
                    id, org_id, warehouse_code, sku, on_hand_qty, safety_stock_qty,
                    source, observation_time, sync_time, actor_id, dataset_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                    on_hand_qty = excluded.on_hand_qty,
                    safety_stock_qty = excluded.safety_stock_qty,
                    source = excluded.source,
                    observation_time = excluded.observation_time,
                    sync_time = excluded.sync_time,
                    actor_id = excluded.actor_id,
                    dataset_version = excluded.dataset_version,
                    updated_at = excluded.updated_at
                """,
                (
                    f"{org_id}-INV-{r['warehouse_code']}-{r['sku']}",
                    org_id,
                    r["warehouse_code"],
                    r["sku"],
                    r["on_hand_qty"],
                    r["safety_stock_qty"],
                    source_tag,
                    obs,
                    now,
                    actor_id,
                    new_version,
                    now,
                ),
            )
    elif entity_kind == "products":
        for r in rows:
            conn.execute(
                """
                INSERT INTO items (id, org_id, sku, name, item_type, unit, unit_cost, selling_price, safety_stock_days, weight_kg)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 5, 1.0)
                ON CONFLICT(org_id, sku) DO UPDATE SET
                    name = excluded.name,
                    item_type = excluded.item_type,
                    unit = excluded.unit,
                    unit_cost = excluded.unit_cost,
                    selling_price = excluded.selling_price
                """,
                (f"{org_id}-{r['sku']}", org_id, r["sku"], r["name"], r["item_type"], r["unit"], r["unit_cost"], r["selling_price"]),
            )
    elif entity_kind == "suppliers":
        from .geo import resolve_location_coords

        for r in rows:
            geo = resolve_location_coords(
                name=str(r.get("name") or ""),
                code=str(r.get("code") or ""),
                city=str(r.get("city") or ""),
                country=str(r.get("country") or ""),
                try_live_geocode=True,
            )
            conn.execute(
                """
                UPDATE suppliers
                SET name = ?, city = ?, country = ?, lat = ?, lng = ?, status = ?, lead_time_days = ?
                WHERE org_id = ? AND code = ?
                """,
                (r["name"], r["city"], r["country"], geo["lat"], geo["lng"], r["status"], r["lead_time_days"], org_id, r["code"]),
            )
            if conn.execute("SELECT changes()").fetchone()[0] == 0:
                conn.execute(
                    """
                    INSERT INTO suppliers (
                        id, org_id, code, name, city, country, lat, lng, status,
                        otd_score, quality_score, cost_score, capacity_headroom, lead_time_days
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0.90, 0.90, 0.80, 0.70, ?)
                    """,
                    (
                        f"{org_id}-{r['code']}",
                        org_id,
                        r["code"],
                        r["name"],
                        r["city"],
                        r["country"],
                        geo["lat"],
                        geo["lng"],
                        r["status"],
                        r["lead_time_days"],
                    ),
                )
    elif entity_kind == "bom":
        for idx, r in enumerate(rows):
            conn.execute(
                "DELETE FROM bom_edges WHERE org_id = ? AND parent_sku = ? AND child_sku = ?",
                (org_id, r["parent_sku"], r["child_sku"]),
            )
            conn.execute(
                """
                INSERT INTO bom_edges (id, org_id, parent_sku, child_sku, qty_per_parent, is_substitute, substitute_for_sku)
                VALUES (?, ?, ?, ?, ?, 0, NULL)
                """,
                (f"{org_id}-BOM-IMP-{r['parent_sku']}-{r['child_sku']}-{idx}", org_id, r["parent_sku"], r["child_sku"], r["qty_per_parent"]),
            )
    elif entity_kind == "demand":
        for r in rows:
            conn.execute(
                """
                INSERT INTO demand_baselines (
                    id, org_id, warehouse_code, sku, daily_demand, start_date,
                    source, observation_time, sync_time, actor_id, dataset_version, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                    daily_demand = excluded.daily_demand,
                    start_date = excluded.start_date,
                    source = excluded.source,
                    observation_time = excluded.observation_time,
                    sync_time = excluded.sync_time,
                    actor_id = excluded.actor_id,
                    dataset_version = excluded.dataset_version,
                    updated_at = excluded.updated_at
                """,
                (
                    f"{org_id}-DB-{r['warehouse_code']}-{r['sku']}",
                    org_id,
                    r["warehouse_code"],
                    r["sku"],
                    r["daily_demand"],
                    r["start_date"],
                    source_tag,
                    now,
                    now,
                    actor_id,
                    new_version,
                    now,
                ),
            )
    elif entity_kind == "orders":
        for r in rows:
            item_row = conn.execute(
                "SELECT selling_price FROM items WHERE org_id = ? AND sku = ?", (org_id, r["sku"])
            ).fetchone()
            price = r["unit_price"] or (float(item_row["selling_price"]) if item_row else 0.0)
            conn.execute(
                "DELETE FROM customer_orders WHERE org_id = ? AND order_ref = ?",
                (org_id, r["order_ref"]),
            )
            conn.execute(
                """
                INSERT INTO customer_orders (
                    id, org_id, order_ref, customer_name, warehouse_code, sku, qty,
                    due_date, priority, unit_price, penalty_per_day_late, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')
                """,
                (
                    f"{org_id}-{r['order_ref']}",
                    org_id,
                    r["order_ref"],
                    r["customer_name"],
                    r["warehouse_code"],
                    r["sku"],
                    r["qty"],
                    r["due_date"],
                    r["priority"],
                    price,
                    r["penalty_per_day_late"],
                ),
            )

    conn.execute(
        """
        INSERT INTO import_batches (id, org_id, entity_kind, filename, file_hash, rows_committed, actor_id, dataset_version, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"IMP-{uuid.uuid4().hex[:10]}",
            org_id,
            entity_kind,
            filename,
            preview["file_hash"],
            len(rows),
            actor_id,
            new_version,
            now,
        ),
    )

    conn.execute(
        """
        INSERT INTO audit_logs (id, org_id, actor_id, actor_role, action, entity_type, entity_id, scenario_version, details_json, created_at)
        VALUES (?, ?, ?, ?, 'DATA_IMPORT_COMMITTED', ?, ?, NULL, ?, ?)
        """,
        (
            f"{org_id}-AUD-IMP-{uuid.uuid4().hex[:8]}",
            org_id,
            actor_id,
            actor_role,
            entity_kind,
            filename,
            json.dumps({"rows_committed": len(rows), "filename": filename, "dataset_version": new_version, "file_hash": preview["file_hash"]}),
            now,
        ),
    )

    return {"committed": True, "rows_committed": len(rows), "dataset_version": new_version, **preview}
