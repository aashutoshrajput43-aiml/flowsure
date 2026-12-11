from __future__ import annotations

import csv
import io
import json
import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from .importer import parse_tabular_bytes
from .nlp_multilingual import detect_language, format_business_summary_line, infer_business_profile

# Canonical semantic field -> header keyword patterns (ordered from most specific to general)
COLUMN_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("date", ("date", "day", "order_date", "timestamp", "demand_date")),
    ("sku", ("sku", "product_id", "item_code", "part_no", "part_number", "material_code", "product_code")),
    ("name", ("product_name", "item_name", "material_name", "description", "product", "item", "medicine", "dish", "name")),
    ("warehouse", ("warehouse_name", "warehouse_code", "warehouse_id", "warehouse", "wh_code", "wh", "godown", "location", "branch", "plant", "store")),
    ("current_stock", ("current_stock_units", "current_stock", "on_hand_qty", "on_hand", "stock_qty", "available_stock", "balance", "stock", "qty_left", "maujooda_stock")),
    ("safety_stock", ("safety_stock_qty", "safety_stock", "min_stock", "buffer_qty", "reorder_level", "safety")),
    ("daily_demand", ("demand_units", "daily_demand", "daily_usage", "daily_sales", "avg_daily_demand", "usage_per_day", "consumption", "demand", "roz_bikri")),
    ("order_id", ("open_order_id", "order_ids", "order_id", "order_ref", "order_no", "po_number", "po_no")),
    ("order_qty", ("order_qty", "total_ordered_units", "ordered_qty", "required_qty", "requested_qty", "open_order_qty")),
    ("order_due_days", ("order_due_days", "due_days", "days_to_due", "due_in_days")),
    ("order_due_date", ("order_eta_dates", "due_date", "order_due_date", "delivery_date", "cutoff_date", "promised_date")),
    ("order_priority", ("order_priority", "priority", "urgency")),
    ("order_status", ("order_statuses", "order_status")),
    ("primary_supplier", ("primary_supplier", "supplier_name", "supplier_code", "primary_supplier_id", "supplier", "vendor")),
    ("primary_supplier_status", ("primary_supplier_status", "supplier_status", "vendor_status", "status")),
    ("disruption_days", ("disruption_days", "outage_days", "delay_days", "downtime_days")),
    ("primary_lead_time", ("primary_lead_time_days", "primary_lead_time", "lead_time_days", "lead_time", "supplier_lead_weeks")),
    ("primary_unit_cost", ("primary_unit_cost", "unit_cost", "cost_per_unit", "cost", "rate", "price")),
    ("alternate_supplier", ("alternate_supplier", "backup_supplier", "alt_supplier", "secondary_supplier")),
    ("alternate_status", ("alternate_supplier_status", "alt_supplier_status", "alternate_status", "backup_status")),
    ("alternate_lead_time", ("alternate_lead_time_days", "alt_lead_time_days", "alternate_lead_time", "backup_lead_time")),
    ("alternate_unit_cost", ("alternate_unit_cost", "alt_unit_cost", "backup_cost")),
    ("alternate_capacity", ("alternate_max_capacity", "alternate_capacity", "alt_capacity", "max_capacity")),
    ("realloc_wh", ("reallocation_source_wh", "source_wh", "source_warehouse", "transfer_from", "spare_wh")),
    ("realloc_qty", ("reallocation_available_qty", "reallocation_qty", "transfer_qty", "spare_qty")),
    ("realloc_transit", ("reallocation_transit_days", "transfer_days", "transit_days")),
    ("realloc_cost", ("reallocation_cost_per_unit", "transfer_cost", "freight_cost_per_unit")),
    ("quote_routes", ("quote_routes",)),
    ("quote_sources", ("quote_sources",)),
    ("quote_capacities", ("quote_capacities",)),
    ("quote_transit_days", ("quote_transit_days",)),
    ("quote_rupees_per_unit", ("quote_rupees_per_unit", "quote_cost_per_unit")),
    ("selling_price", ("selling_price", "mrp", "sale_price")),
    ("expiry_date", ("expiry_date", "expiry", "exp_date", "shelf_life")),
    ("unit", ("pack", "unit", "uom")),
]


def _norm_col(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None:
        return default
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "na", "n/a", "-", "nan"):
        return default
    s = re.sub(r"[₹$,\s]", "", s)
    try:
        return float(s)
    except Exception:
        return default


def _to_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    s = str(val).strip()
    if s.lower() in ("none", "null", "nan"):
        return ""
    return s


def parse_any_tabular(filename: str, raw: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    """Parse CSV, TSV, or XLSX/XLSM cleanly with delimiter sniffing fallback."""
    lower = filename.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        return parse_tabular_bytes(filename, raw)

    text = raw.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return [], []
    # Detect delimiter (comma, tab, semicolon)
    first_line = text.splitlines()[0]
    delim = "\t" if first_line.count("\t") > first_line.count(",") else (";" if first_line.count(";") > first_line.count(",") else ",")
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    headers = [h.strip() for h in (reader.fieldnames or []) if h]
    rows: list[dict[str, Any]] = []
    for idx, r in enumerate(reader, start=2):
        cleaned = {k.strip(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
        if any(v not in (None, "") for v in cleaned.values()):
            cleaned["__row"] = idx
            rows.append(cleaned)
    return headers, rows


def auto_map_columns(headers: list[str]) -> dict[str, str]:
    """Automatically map uploaded file headers -> semantic supply-chain field names."""
    mapped: dict[str, str] = {}
    used_headers: set[str] = set()
    norm_headers = [(h, _norm_col(h)) for h in headers]

    # Exact match pass first
    for field, patterns in COLUMN_PATTERNS:
        for orig, nh in norm_headers:
            if orig in used_headers:
                continue
            if nh in patterns:
                mapped[field] = orig
                used_headers.add(orig)
                break

    # Substring match pass second for remaining fields
    for field, patterns in COLUMN_PATTERNS:
        if field in mapped:
            continue
        for orig, nh in norm_headers:
            if orig in used_headers:
                continue
            if any(p in nh for p in patterns):
                mapped[field] = orig
                used_headers.add(orig)
                break

    return mapped


def _is_down_status(status_val: str) -> bool:
    s = status_val.strip().lower()
    return any(w in s for w in ("down", "stop", "closed", "suspended", "inactive", "halt", "fire", "strike", "band", "off"))


def _is_active_status(status_val: str) -> bool:
    s = status_val.strip().lower()
    if not s:
        return True
    return any(w in s for w in ("active", "ok", "ready", "open", "available", "live")) and not _is_down_status(s)


def _priority_rank(p: str) -> int:
    s = p.strip().lower()
    if "crit" in s or "urgent" in s:
        return 4
    if "high" in s:
        return 3
    if "med" in s:
        return 2
    return 1


def _row_explanations(row: dict[str, Any]) -> dict[str, str]:
    """Generate very simple English, Hinglish, and Hindi explanations for a single row."""
    sku = row["sku"]
    name = row["product_name"]
    wh = row["warehouse"]
    stock = row["current_stock"]
    dos = row["days_of_stock"]
    order_id = row["order_id"]
    order_qty = row["order_qty"]
    due_days = row["order_due_days"]
    shortfall = row["net_shortfall"]
    pri_sup = row["primary_supplier"]
    pri_down = row["primary_down"]
    dis_days = row["disruption_days"]
    best_type = row["best_action_type"]
    best_desc = row["best_action_summary"]
    best_cost = row["best_action_cost"]

    dos_txt = f"{dos:g} days" if dos is not None else "unknown days"
    dos_hi = f"{dos:g} दिन" if dos is not None else "अज्ञात दिन"

    if not row["shortlisted"]:
        en = f"Safe: {name} ({sku}) at {wh} has {stock:g} units ({dos_txt}), enough for demand" + (f" and order {order_id}." if order_id else ".")
        hinglish = f"Safe hai: {wh} par {name} ({sku}) ke {stock:g} units hain ({dos_txt}), demand" + (f" aur order {order_id}" if order_id else "") + " ke liye kaafi hai."
        hi = f"सुरक्षित: {wh} पर {name} ({sku}) का स्टॉक {stock:g} यूनिट है ({dos_hi}), जो मांग के लिए पर्याप्त है।"
        return {"en": en, "hinglish": hinglish, "hi": hi}

    cause_en = f"{pri_sup} is DOWN ({dis_days:g}d)" if pri_down else "stock is below safety/order need"
    cause_hg = f"{pri_sup} BAND hai ({dis_days:g} din)" if pri_down else "stock kam pad raha hai"
    cause_hi = f"{pri_sup} बंद है ({dis_days:g} दिन)" if pri_down else "स्टॉक कम है"

    due_en = f"in {due_days:g}d" if due_days is not None else "with ETA unconfirmed"
    due_hg = f"{due_days:g} din me" if due_days is not None else "(ETA confirm nahi)"
    due_hi_s = f"{due_days:g} दिन में" if due_days is not None else "(ETA पक्का नहीं)"

    ord_en = f"Order/PO {order_id} ({order_qty:g}u) {due_en} ({shortfall:g} short)" if order_id and order_qty else f"{shortfall:g} units short"
    ord_hg = f"Order/PO {order_id} ({order_qty:g}u) {due_hg} ({shortfall:g} kam)" if order_id and order_qty else f"{shortfall:g} units kam hain"
    ord_hi = f"ऑर्डर/PO {order_id} ({order_qty:g}u) {due_hi_s} ({shortfall:g} कम)" if order_id and order_qty else f"{shortfall:g} यूनिट कम हैं"

    if best_type == "NO_BACKUP":
        en = f"URGENT (No Backup): {name} at {wh} has only {stock:g} ({dos_txt}). {ord_en}, {cause_en}, and alternate supplier is also DOWN. Call customer or find new local supplier immediately."
        hinglish = f"TURANT DHYAN DEIN (Koi Backup Nahi): {wh} par {name} sirf {stock:g} bacha hai ({dos_txt}). {ord_hg}, {cause_hg}, aur backup supplier bhi BAND hai. Turant naya vendor dhoondhein ya customer ko batayein."
        hi = f"अति आवश्यक (कोई बैकअप नहीं): {wh} पर {name} केवल {stock:g} बचा है ({dos_hi})। {ord_hi}, {cause_hi}, और बैकअप सप्लायर भी बंद है। तुरंत नया सप्लायर खोजें।"
    else:
        cost_txt = f" (cost {best_cost:,.2f})" if best_cost is not None else ""
        en = f"{row['severity']}: {name} at {wh} has {stock:g} ({dos_txt}). {ord_en} because {cause_en}. Best fix: {best_desc['en']}{cost_txt}."
        hinglish = f"{row['severity']}: {wh} par {name} sirf {stock:g} hai ({dos_txt}). {ord_hg} kyunki {cause_hg}. Sabse aasan hal: {best_desc['hinglish']}{cost_txt}."
        hi = f"{row['severity']}: {wh} पर {name} केवल {stock:g} है ({dos_hi})। {ord_hi} क्योंकि {cause_hi}। सबसे अच्छा उपाय: {best_desc['hi']}{cost_txt}।"

    return {"en": en, "hinglish": hinglish, "hi": hi}


def analyze_uploaded_file(
    filename: str,
    raw_bytes: bytes,
    preferred_lang: str = "hinglish",
) -> dict[str, Any]:
    """
    Automatically understand ANY uploaded CSV/XLSX file, detect its details & business type,
    calculate stockout/order/supplier risk for every row, and shortlist priority items
    with very simple English, Hindi, and Hinglish explanations.
    """
    headers, raw_rows = parse_any_tabular(filename, raw_bytes)
    if not headers or not raw_rows:
        raise ValueError("Uploaded file is empty or has no data rows.")

    col_map = auto_map_columns(headers)
    sample_names = " ".join(_to_str(r.get(col_map.get("name", ""))) for r in raw_rows[:12])
    sample_text = f"{filename} {' '.join(headers)} {sample_names}"
    bprof, _ = infer_business_profile(sample_text)
    if bprof.get("businessType") == "unknown":
        bprof["businessType"] = "manufacturer" if any(k in sample_text.lower() for k in ("pcb", "microcontroller", "sensor", "chassis", "lens", "cell")) else "retail shop"
        bprof["summary_line"] = format_business_summary_line(bprof)

    # Detect what kinds of details exist in the file
    detected_details: list[str] = []
    if col_map.get("current_stock"):
        detected_details.append("Stock balances")
    if col_map.get("daily_demand"):
        detected_details.append("Daily demand")
    if col_map.get("order_id") or col_map.get("order_qty"):
        detected_details.append("Open customer orders")
    if col_map.get("primary_supplier"):
        detected_details.append("Primary suppliers & status")
    if col_map.get("alternate_supplier"):
        detected_details.append("Alternate backup suppliers")
    if col_map.get("realloc_wh"):
        detected_details.append("Warehouse transfer options")

    # Detect time-series combined CSV (multiple dates for the same SKU+Warehouse) -> aggregate cleanly
    if col_map.get("date") and raw_rows:
        grouped_series: dict[tuple[str, str], list[dict[str, Any]]] = {}
        ref_dates: list[str] = []
        for idx_r, r in enumerate(raw_rows, start=1):
            sku_k = _to_str(r.get(col_map.get("sku", ""))) or _to_str(r.get(col_map.get("name", ""))) or f"ITEM-{idx_r}"
            wh_k = _to_str(r.get(col_map.get("warehouse", ""))) or "MAIN"
            grouped_series.setdefault((sku_k, wh_k), []).append(r)
            dt_v = _to_str(r.get(col_map["date"]))
            if dt_v:
                ref_dates.append(dt_v[:10])
        if len(raw_rows) > len(grouped_series) * 2 and len(grouped_series) > 0:
            latest_ref_date = None
            if ref_dates:
                try:
                    latest_ref_date = date.fromisoformat(max(ref_dates))
                except Exception:
                    latest_ref_date = None
            collapsed_rows: list[dict[str, Any]] = []
            demand_col = col_map.get("daily_demand", "")
            for (_, _), grp in grouped_series.items():
                last_r = dict(grp[-1])
                dem_vals = [v for g in grp if (v := _to_float(g.get(demand_col))) is not None and v >= 0] if demand_col else []
                if dem_vals:
                    recent_tail = dem_vals[-min(14, len(dem_vals)):]
                    avg_d = sum(recent_tail) / len(recent_tail)
                    pk_d = max(dem_vals)
                    # Spike detection learned from reference FMCG model: uplift daily demand if periodic surge exists
                    sorted_d = sorted(dem_vals)
                    med_d = sorted_d[len(sorted_d) // 2]
                    if med_d > 0 and pk_d / med_d >= 1.8:
                        last_r[demand_col] = str(round(max(avg_d * 1.35, (avg_d + pk_d) * 0.45), 1))
                    else:
                        last_r[demand_col] = str(round(avg_d, 1))
                if latest_ref_date and col_map.get("order_due_date") and last_r.get(col_map["order_due_date"]):
                    try:
                        eta_d = date.fromisoformat(str(last_r[col_map["order_due_date"]])[:10])
                        last_r["__computed_due_days"] = str(max(0, (eta_d - latest_ref_date).days))
                    except Exception:
                        pass
                collapsed_rows.append(last_r)
            raw_rows = collapsed_rows
            detected_details.append(f"Aggregated {len(grouped_series)} unique SKU-warehouses from time series")

    is_inbound_po_mode = bool(col_map.get("date")) and bool(col_map.get("order_status") or col_map.get("quote_routes"))
    evaluated_rows: list[dict[str, Any]] = []
    down_suppliers: set[str] = set()
    warehouses: set[str] = set()
    skus: set[str] = set()
    total_mitigation_cost = 0.0

    for idx, r in enumerate(raw_rows, start=1):
        sku = _to_str(r.get(col_map.get("sku", ""))) or f"ITEM-{idx}"
        name = _to_str(r.get(col_map.get("name", ""))) or sku
        wh = _to_str(r.get(col_map.get("warehouse", ""))) or "MAIN"
        unit = _to_str(r.get(col_map.get("unit", ""))) or "units"
        stock = max(0.0, _to_float(r.get(col_map.get("current_stock", "")), 0.0) or 0.0)
        safety = max(0.0, _to_float(r.get(col_map.get("safety_stock", "")), 0.0) or 0.0)
        demand = max(0.0, _to_float(r.get(col_map.get("daily_demand", "")), 0.0) or 0.0)

        order_id = _to_str(r.get(col_map.get("order_id", "")))
        order_qty = _to_float(r.get(col_map.get("order_qty", "")))
        due_days = _to_float(r.get("__computed_due_days")) if r.get("__computed_due_days") else _to_float(r.get(col_map.get("order_due_days", "")))
        due_date_s = _to_str(r.get(col_map.get("order_due_date", "")))
        if due_days is None and due_date_s:
            try:
                due_days = float(max(0, (date.fromisoformat(due_date_s[:10]) - date.today()).days))
            except Exception:
                due_days = None
        priority = _to_str(r.get(col_map.get("order_priority", ""))) or "Standard"

        pri_sup = _to_str(r.get(col_map.get("primary_supplier", ""))) or "Primary Supplier"
        pri_status = _to_str(r.get(col_map.get("primary_supplier_status", ""))) or "ACTIVE"
        dis_days = _to_float(r.get(col_map.get("disruption_days", "")), 0.0) or 0.0
        lt_col_name = col_map.get("primary_lead_time", "")
        pri_lead = _to_float(r.get(lt_col_name), 3.0) or 3.0
        if "week" in lt_col_name.lower():
            pri_lead = pri_lead * 7.0
        pri_cost = _to_float(r.get(col_map.get("primary_unit_cost", "")), 0.0) or 0.0
        pri_down = _is_down_status(pri_status) or dis_days > 0
        if pri_down and pri_sup:
            down_suppliers.add(pri_sup)

        alt_sup = _to_str(r.get(col_map.get("alternate_supplier", "")))
        alt_status = _to_str(r.get(col_map.get("alternate_status", "")))
        alt_lead = _to_float(r.get(col_map.get("alternate_lead_time", "")))
        alt_cost = _to_float(r.get(col_map.get("alternate_unit_cost", "")))
        alt_cap = _to_float(r.get(col_map.get("alternate_capacity", "")), 0.0) or 0.0
        alt_ok = bool(alt_sup) and _is_active_status(alt_status) and alt_cap > 0

        real_wh = _to_str(r.get(col_map.get("realloc_wh", "")))
        real_qty = _to_float(r.get(col_map.get("realloc_qty", "")), 0.0) or 0.0
        real_transit = _to_float(r.get(col_map.get("realloc_transit", "")), 0.0) or 0.0
        real_cost = _to_float(r.get(col_map.get("realloc_cost", "")), 0.0) or 0.0
        real_ok = bool(real_wh) and real_qty > 0

        # Also unpack pipe-separated quote_routes / quote_sources / quote_capacities / quote_transit_days / quote_rupees_per_unit
        if col_map.get("quote_routes") and r.get(col_map["quote_routes"]):
            q_routes = [x.strip().lower() for x in _to_str(r.get(col_map["quote_routes"])).split("|")]
            q_srcs = [x.strip() for x in _to_str(r.get(col_map.get("quote_sources", ""))).split("|")]
            q_caps = [_to_float(x.strip(), 0.0) or 0.0 for x in _to_str(r.get(col_map.get("quote_capacities", ""))).split("|")]
            q_days = [_to_float(x.strip(), 3.0) or 3.0 for x in _to_str(r.get(col_map.get("quote_transit_days", ""))).split("|")]
            q_costs = [_to_float(x.strip(), 0.0) or 0.0 for x in _to_str(r.get(col_map.get("quote_rupees_per_unit", ""))).split("|")]
            for qi, qrt in enumerate(q_routes):
                src_v = q_srcs[qi] if qi < len(q_srcs) else ""
                cap_v = q_caps[qi] if qi < len(q_caps) else 0.0
                day_v = q_days[qi] if qi < len(q_days) else 3.0
                cost_v = q_costs[qi] if qi < len(q_costs) else 0.0
                if "transfer" in qrt and src_v and cap_v > 0 and not real_ok:
                    real_wh, real_qty, real_transit, real_cost, real_ok = src_v, cap_v, day_v, cost_v, True
                elif "alt" in qrt and src_v and cap_v > 0 and not alt_ok:
                    alt_sup, alt_status, alt_cap, alt_lead, alt_cost, alt_ok = src_v, "ACTIVE", cap_v, day_v, cost_v, True

        skus.add(sku)
        warehouses.add(wh)

        dos = round(stock / demand, 1) if demand > 0 else None
        order_status_s = _to_str(r.get(col_map.get("order_status", ""))).lower()
        eta_gap_days = (due_days or 0.0) if (order_id and due_days is not None) else 0.0
        if is_inbound_po_mode:
            # In inbound replenishment CSVs (like data.csv), total_ordered_units is incoming PO qty, NOT outbound demand!
            order_shortfall = 0.0
            cover_horizon = min(pri_lead, 10.0)
            po_unconfirmed = (not order_id) or ("plan" in order_status_s) or (eta_gap_days > (dos or 0.0))
            window_days = max(dis_days, eta_gap_days if po_unconfirmed else 0.0, cover_horizon if po_unconfirmed else 0.0)
            demand_need = round(demand * window_days, 2) if (demand > 0 and window_days > 0) else 0.0
            demand_shortfall = max(0.0, round(demand_need - stock, 2)) if (dos is not None and dos < cover_horizon and po_unconfirmed) else 0.0
            net_shortfall = demand_shortfall
            safety_breach = (safety > 0 and stock < safety) or (dos is not None and dos < cover_horizon)
        else:
            order_shortfall = max(0.0, round((order_qty or 0.0) - stock, 2)) if order_qty is not None else 0.0
            window_days = max(dis_days, due_days or 0.0, pri_lead if not pri_down else 0.0)
            demand_need = round(demand * window_days, 2) if (demand > 0 and window_days > 0) else 0.0
            demand_shortfall = max(0.0, round(demand_need - stock, 2)) if pri_down else 0.0
            net_shortfall = max(order_shortfall, demand_shortfall)
            safety_breach = safety > 0 and stock < safety

        # Evaluate mitigation options for this row
        options: list[dict[str, Any]] = []
        if net_shortfall > 0 or (pri_down and dos is not None and dos < dis_days):
            needed_qty = net_shortfall if net_shortfall > 0 else max(1.0, round(demand * dis_days - stock, 1))
            if real_ok:
                on_time_tr = due_days is None or real_transit <= due_days
                tr_take = min(needed_qty, real_qty)
                tr_cost = round(tr_take * real_cost, 2)
                options.append({
                    "type": "TRANSFER",
                    "feasible_on_time": on_time_tr and tr_take >= max(order_shortfall, 1.0) and tr_take >= needed_qty,
                    "covers_qty": tr_take,
                    "days": real_transit,
                    "cost": tr_cost,
                    "summary": {
                        "en": f"Transfer {tr_take:g} {unit} from {real_wh} ({real_transit:g}d transit)",
                        "hinglish": f"{real_wh} se {tr_take:g} {unit} transfer karein ({real_transit:g} din me aayega)",
                        "hi": f"{real_wh} से {tr_take:g} {unit} ट्रांसफर करें ({real_transit:g} दिन)",
                    },
                })
            if alt_ok:
                on_time_alt = due_days is None or (alt_lead is not None and alt_lead <= due_days)
                alt_take = min(needed_qty, alt_cap)
                alt_total_cost = round(alt_take * (alt_cost or pri_cost), 2)
                options.append({
                    "type": "ALTERNATE_SUPPLIER",
                    "feasible_on_time": on_time_alt and alt_take >= needed_qty,
                    "covers_qty": alt_take,
                    "days": alt_lead or 0.0,
                    "cost": alt_total_cost,
                    "summary": {
                        "en": f"Buy {alt_take:g} {unit} from {alt_sup} ({alt_lead:g}d lead)",
                        "hinglish": f"{alt_sup} se {alt_take:g} {unit} order karein ({alt_lead:g} din lead time)",
                        "hi": f"{alt_sup} से {alt_take:g} {unit} खरीदें ({alt_lead:g} दिन)",
                    },
                })
            if real_ok and alt_ok:
                tr_take = min(needed_qty, real_qty)
                rem_qty = max(0.0, round(needed_qty - tr_take, 2))
                alt_take = min(rem_qty, alt_cap)
                on_time_split = (due_days is None or real_transit <= due_days) and tr_take >= order_shortfall
                if tr_take > 0 and alt_take > 0:
                    split_cost = round(tr_take * real_cost + alt_take * (alt_cost or pri_cost), 2)
                    options.append({
                        "type": "SPLIT_TRANSFER_AND_BACKUP",
                        "feasible_on_time": on_time_split and (tr_take + alt_take) >= needed_qty,
                        "covers_qty": tr_take + alt_take,
                        "days": real_transit,
                        "cost": split_cost,
                        "summary": {
                            "en": f"Transfer {tr_take:g} from {real_wh} ({real_transit:g}d, saves order) + buy {alt_take:g} from {alt_sup} ({alt_lead:g}d)",
                            "hinglish": f"{real_wh} se {tr_take:g} transfer karein ({real_transit:g} din, order bachega) + {alt_sup} se {alt_take:g} mangwayein ({alt_lead:g} din)",
                            "hi": f"{real_wh} से {tr_take:g} ट्रांसफर करें ({real_transit:g} दिन) + {alt_sup} से {alt_take:g} खरीदें",
                        },
                    })

            # Pick best option: prefer feasible_on_time + lowest cost, else highest coverage + fastest
            on_time_opts = [o for o in options if o["feasible_on_time"]]
            if on_time_opts:
                best_opt = min(on_time_opts, key=lambda o: (o["cost"], o["days"]))
            elif options:
                best_opt = max(options, key=lambda o: (o["covers_qty"], -o["days"], -o["cost"]))
            else:
                best_opt = None
        else:
            needed_qty = 0.0
            best_opt = None

        # Classify severity & whether row is shortlisted
        has_no_backup = net_shortfall > 0 and best_opt is None
        misses_due = net_shortfall > 0 and best_opt is not None and not best_opt["feasible_on_time"]
        is_crit_order = _priority_rank(priority) >= 4
        if has_no_backup or (net_shortfall > 0 and (is_crit_order or (dos is not None and dos <= 3.0))):
            severity = "CRITICAL"
            shortlisted = True
        elif net_shortfall > 0 or (pri_down and dos is not None and dos <= dis_days):
            severity = "HIGH"
            shortlisted = True
        elif safety_breach or (dos is not None and dos <= 5.0):
            severity = "MEDIUM"
            shortlisted = True
        else:
            severity = "OK"
            shortlisted = False

        if best_opt:
            best_type = best_opt["type"]
            best_summary = best_opt["summary"]
            best_cost = best_opt["cost"]
            best_days = best_opt["days"]
            if shortlisted:
                total_mitigation_cost += best_cost
        elif has_no_backup or misses_due:
            best_type = "NO_BACKUP"
            best_summary = {
                "en": "No active backup or transfer on time — escalate immediately",
                "hinglish": "Koi active backup ya transfer nahi hai — turant naya supplier ya customer hold karein",
                "hi": "कोई सक्रिय बैकअप नहीं है — तुरंत नया सप्लायर खोजें",
            }
            best_cost = None
            best_days = None
        else:
            best_type = "MONITOR"
            best_summary = {
                "en": "Stock is sufficient; keep monitoring",
                "hinglish": "Stock kaafi hai; bas nazar rakhein",
                "hi": "स्टॉक पर्याप्त है; निगरानी रखें",
            }
            best_cost = 0.0
            best_days = 0.0

        # Score for sorting shortlisted rows (highest risk & priority first)
        sev_score = {"CRITICAL": 400, "HIGH": 300, "MEDIUM": 200, "OK": 0}[severity]
        urgency_score = (
            sev_score
            + (120 if best_type == "NO_BACKUP" else 0)
            + _priority_rank(priority) * 20
            + (max(0.0, 10.0 - (dos or 10.0)) * 3.0)
            + min(50.0, needed_qty / 10.0)
        )

        row_obj: dict[str, Any] = {
            "row_num": idx,
            "sku": sku,
            "product_name": name,
            "warehouse": wh,
            "unit": unit,
            "current_stock": stock,
            "safety_stock": safety,
            "daily_demand": demand,
            "days_of_stock": dos,
            "order_id": order_id,
            "order_qty": order_qty,
            "order_due_days": due_days,
            "order_priority": priority,
            "primary_supplier": pri_sup,
            "primary_supplier_status": pri_status,
            "primary_down": pri_down,
            "disruption_days": dis_days,
            "alternate_supplier": alt_sup,
            "alternate_status": alt_status,
            "realloc_wh": real_wh,
            "net_shortfall": needed_qty,
            "severity": severity,
            "shortlisted": shortlisted,
            "urgency_score": round(urgency_score, 2),
            "best_action_type": best_type,
            "best_action_summary": best_summary,
            "best_action_cost": best_cost,
            "best_action_days": best_days,
            "options": options,
        }
        row_obj["explanations"] = _row_explanations(row_obj)
        evaluated_rows.append(row_obj)

    evaluated_rows.sort(key=lambda x: x["urgency_score"], reverse=True)
    shortlisted_rows = [r for r in evaluated_rows if r["shortlisted"]]
    safe_rows = [r for r in evaluated_rows if not r["shortlisted"]]

    crit_count = sum(1 for r in shortlisted_rows if r["severity"] == "CRITICAL")
    high_count = sum(1 for r in shortlisted_rows if r["severity"] == "HIGH")
    med_count = sum(1 for r in shortlisted_rows if r["severity"] == "MEDIUM")
    sup_down_txt = ", ".join(sorted(down_suppliers)) if down_suppliers else "None"

    # Very simple overall summaries in English, Hinglish, and Hindi
    summary_en = (
        f"Understood {filename}: {len(evaluated_rows)} rows ({len(skus)} items, {len(warehouses)} warehouses). "
        + (f"Supplier DOWN: {sup_down_txt}. " if down_suppliers else "")
        + f"Auto-shortlisted {len(shortlisted_rows)} priority problem(s): {crit_count} Critical, {high_count} High, {med_count} Medium. "
        + (f"{len(safe_rows)} row(s) are safe." if safe_rows else "")
    )
    summary_hinglish = (
        f"{filename} samajh li gayi: isme {len(evaluated_rows)} rows hain ({len(skus)} items, {len(warehouses)} warehouses). "
        + (f"Supplier BAND hai: {sup_down_txt}. " if down_suppliers else "")
        + f"System ne {len(shortlisted_rows)} zaroori items shortlist kiye hain ({crit_count} Critical, {high_count} High, {med_count} Medium). "
        + (f"{len(safe_rows)} items bilkul safe hain." if safe_rows else "")
    )
    summary_hi = (
        f"{filename} समझ ली गई है: इसमें {len(evaluated_rows)} पंक्तियाँ हैं ({len(skus)} आइटम, {len(warehouses)} गोदाम)। "
        + (f"बंद सप्लायर: {sup_down_txt}। " if down_suppliers else "")
        + f"सिस्टम ने {len(shortlisted_rows)} जरूरी समस्याएँ शॉर्टलिस्ट की हैं ({crit_count} अति आवश्यक, {high_count} उच्च, {med_count} मध्यम)।"
    )

    statistics = [
        {"label": "Rows / Items", "value": f"{len(evaluated_rows)} rows · {len(skus)} SKUs", "note": f"{len(warehouses)} warehouses"},
        {"label": "Shortlisted Problems", "value": f"{len(shortlisted_rows)}", "note": f"{crit_count} Critical · {high_count} High"},
        {"label": "Suppliers Down", "value": f"{len(down_suppliers)}", "note": sup_down_txt},
        {"label": "Est. Fix Cost", "value": f"{total_mitigation_cost:,.2f}", "note": f"{len(safe_rows)} safe rows"},
    ]

    return {
        "filename": filename,
        "row_count": len(evaluated_rows),
        "sku_count": len(skus),
        "warehouse_count": len(warehouses),
        "down_suppliers": sorted(down_suppliers),
        "detected_columns": col_map,
        "detected_details": detected_details,
        "business_profile": bprof,
        "statistics": statistics,
        "summaries": {
            "en": summary_en,
            "hinglish": summary_hinglish,
            "hi": summary_hi,
        },
        "preferred_language": preferred_lang,
        "shortlisted": shortlisted_rows,
        "safe_rows": safe_rows,
        "all_rows": evaluated_rows,
    }


def save_uploaded_file_snapshot(
    conn,
    *,
    org_id: str,
    actor_id: str,
    analysis: dict[str, Any],
) -> str:
    snap_id = f"FILE-{uuid.uuid4().hex[:8].upper()}"
    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO uploaded_file_snapshots (
            id, org_id, filename, row_count, detected_columns_json, analysis_json, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            snap_id,
            org_id,
            analysis["filename"],
            int(analysis["row_count"]),
            json.dumps(analysis["detected_columns"]),
            json.dumps(analysis),
            actor_id,
            now,
        ),
    )
    return snap_id


def get_latest_uploaded_file_analysis(conn, org_id: str) -> Optional[dict[str, Any]]:
    row = conn.execute(
        "SELECT id, analysis_json, created_at FROM uploaded_file_snapshots WHERE org_id = ? ORDER BY created_at DESC LIMIT 1",
        (org_id,),
    ).fetchone()
    if not row:
        return None
    data = json.loads(row["analysis_json"])
    data["snapshot_id"] = row["id"]
    data["uploaded_at"] = row["created_at"]
    return data


def commit_file_analysis_to_workspace(
    conn,
    *,
    org_id: str,
    actor_id: str,
    analysis: dict[str, Any],
) -> dict[str, Any]:
    """Sync parsed items, warehouses, stock, demand, suppliers, and open orders into live workspace tables."""
    now = datetime.now(timezone.utc).isoformat()
    today_s = date.today().isoformat()
    org = conn.execute("SELECT dataset_version FROM organizations WHERE id = ?", (org_id,)).fetchone()
    cur_v = org["dataset_version"] if org else "v0"
    new_v = f"v{int(cur_v[1:]) + 1}" if cur_v.startswith("v") and cur_v[1:].isdigit() else f"{cur_v}+1"
    conn.execute("UPDATE organizations SET dataset_version = ? WHERE id = ?", (new_v, org_id))

    from .geo import resolve_location_coords

    committed_rows = 0
    for r in analysis.get("all_rows", []):
        wh_raw = r["warehouse"]
        wh = wh_raw.upper()
        sku = r["sku"].upper()
        wh_geo = resolve_location_coords(name=wh_raw, code=wh)
        conn.execute(
            """
            INSERT INTO warehouses (id, org_id, code, name, city, country, lat, lng, is_assembly)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(org_id, code) DO UPDATE SET
                city = excluded.city,
                country = excluded.country,
                lat = excluded.lat,
                lng = excluded.lng
            """,
            (f"{org_id}-{wh}", org_id, wh, wh_raw, wh_geo["city"], wh_geo["country"], wh_geo["lat"], wh_geo["lng"]),
        )
        conn.execute(
            """
            INSERT INTO items (id, org_id, sku, name, item_type, unit, unit_cost, selling_price, safety_stock_days, weight_kg)
            VALUES (?, ?, ?, ?, 'finished_product', ?, 0.0, 0.0, 5, 1.0)
            ON CONFLICT(org_id, sku) DO UPDATE SET name = excluded.name, unit = excluded.unit
            """,
            (f"{org_id}-{sku}", org_id, sku, r["product_name"], r["unit"]),
        )
        conn.execute(
            """
            INSERT INTO inventory (id, org_id, warehouse_code, sku, on_hand_qty, reserved_qty, safety_stock_qty, source, observation_time, sync_time, actor_id, dataset_version, updated_at)
            VALUES (?, ?, ?, ?, ?, 0, ?, 'file_smart_import', ?, ?, ?, ?, ?)
            ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                on_hand_qty = excluded.on_hand_qty,
                safety_stock_qty = excluded.safety_stock_qty,
                source = 'file_smart_import',
                observation_time = excluded.observation_time,
                sync_time = excluded.sync_time,
                dataset_version = excluded.dataset_version,
                updated_at = excluded.updated_at
            """,
            (f"{org_id}-INV-{wh}-{sku}", org_id, wh, sku, r["current_stock"], r["safety_stock"], now, now, actor_id, new_v, now),
        )
        if r["daily_demand"] > 0:
            conn.execute(
                """
                INSERT INTO demand_baselines (id, org_id, warehouse_code, sku, daily_demand, start_date, source, observation_time, sync_time, actor_id, dataset_version, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'file_smart_import', ?, ?, ?, ?, ?)
                ON CONFLICT(org_id, warehouse_code, sku) DO UPDATE SET
                    daily_demand = excluded.daily_demand,
                    dataset_version = excluded.dataset_version,
                    updated_at = excluded.updated_at
                """,
                (f"{org_id}-DB-{wh}-{sku}", org_id, wh, sku, r["daily_demand"], today_s, now, now, actor_id, new_v, now),
            )
        if r.get("order_id") and r.get("order_qty"):
            due_d = (date.today() + timedelta(days=int(r.get("order_due_days") or 5))).isoformat()
            prio = r["order_priority"].lower()
            prio_norm = "critical" if "crit" in prio else ("high" if "high" in prio else "standard")
            conn.execute(
                """
                INSERT OR REPLACE INTO customer_orders (id, org_id, order_ref, customer_name, warehouse_code, sku, qty, due_date, priority, unit_price, penalty_per_day_late, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0, 0.0, 'open')
                """,
                (f"{org_id}-ORD-{r['order_id']}", org_id, r["order_id"], f"Order {r['order_id']}", wh, sku, r["order_qty"], due_d, prio_norm),
            )
        committed_rows += 1

    return {"status": "committed", "rows_committed": committed_rows, "dataset_version": new_v}


def answer_question_from_uploaded_file(
    *,
    analysis: dict[str, Any],
    question_text: str,
    user_name: str,
) -> Optional[dict[str, Any]]:
    """
    If user asks about the uploaded file, shortlist, or any SKU/Order/Supplier present in the uploaded file,
    return a direct brief with simple English/Hindi/Hinglish text and exact row statistics.
    """
    lang = detect_language(question_text)
    low = question_text.lower()
    all_rows = analysis.get("all_rows") or []
    shortlisted = analysis.get("shortlisted") or []

    # Check if query matches specific SKU, product name, order_id, or warehouse in the uploaded file
    matched_rows = [
        r for r in all_rows
        if (r["sku"] and r["sku"].lower() in low)
        or (r["order_id"] and r["order_id"].lower() in low)
        or (r["product_name"] and any(w in low for w in re.findall(r"[a-z0-9]{3,}", r["product_name"].lower())))
    ]
    asks_file = any(k in low for k in (
        "file", "csv", "xlsx", "sheet", "upload", "shortlist", "short list", "kya hai", "batao", "priority",
        "sabse bada", "biggest problem", "safe", "summary", "rows", "all items",
    ))

    if not matched_rows and not asks_file:
        return None

    target_rows = matched_rows if matched_rows else shortlisted
    top = target_rows[0] if target_rows else (all_rows[0] if all_rows else None)
    bprof = analysis.get("business_profile") or {"businessType": "retail shop", "summary_line": "Uploaded file workspace"}

    if matched_rows and top:
        verdict = top["explanations"].get(lang, top["explanations"]["en"])
        badge = "AT RISK" if top["severity"] in ("CRITICAL", "HIGH") else ("CONDITIONAL" if top["severity"] == "MEDIUM" else "OK")
        v_status = "infeasible" if top["severity"] == "CRITICAL" else ("conditional" if top["shortlisted"] else "feasible")
        stats = [
            {"label": "Current Stock", "value": f"{top['current_stock']:g} {top['unit']}", "note": f"{top['days_of_stock'] or '?'} days left"},
            {"label": "Order Need", "value": f"{top['order_qty'] or 0:g} {top['unit']}", "note": f"{top['order_id'] or 'N/A'} · due {top['order_due_days'] or '?'}d"},
            {"label": "Net Shortfall", "value": f"{top['net_shortfall']:g} {top['unit']}", "note": f"Primary: {top['primary_supplier_status']}"},
            {"label": "Best Fix Cost", "value": f"{top['best_action_cost']:,.2f}" if top["best_action_cost"] is not None else "N/A", "note": f"{top['best_action_days'] or '?'}d arrival"},
        ]
        alts = [
            {
                "label": o["type"],
                "status": "recommended" if o["feasible_on_time"] else "conditional",
                "detail": f"{o['summary'].get(lang, o['summary']['en'])} · Cost {o['cost']:,.2f}",
            }
            for o in top.get("options", [])
        ] or [{"label": top["best_action_type"], "status": "immediate", "detail": top["best_action_summary"].get(lang, top["best_action_summary"]["en"])}]
        return {
            "authenticated": True,
            "language": lang,
            "business_profile": bprof,
            "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
            "understood_problem_line": f"Understood: Uploaded file {analysis['filename']} · {top['sku']} ({top['warehouse']})",
            "matched_sku": top["sku"],
            "verdict_status": v_status,
            "badge_label": badge,
            "verdict_text": verdict,
            "bottleneck": top["best_action_summary"].get(lang, top["best_action_summary"]["en"]),
            "statistics": stats,
            "recommended_action": {
                "action": top["best_action_summary"].get(lang, top["best_action_summary"]["en"]),
                "qty": top["net_shortfall"],
                "unit": top["unit"],
                "sku": top["sku"],
                "owner": user_name,
                "deadline": f"Within {top['order_due_days'] or 2:g} days",
                "estimated_cost": top["best_action_cost"],
            },
            "alternatives": alts,
            "evidence": [
                {"label": f"{top['sku']} @ {top['warehouse']}", "value": f"{top['current_stock']:g} stock, {top['daily_demand']:g}/day", "source": analysis["filename"], "source_type": "official_record"},
            ],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Updates automatically when a newer file or stock count is uploaded.",
            "missing_fact": None,
            "file_analysis": analysis,
        }

    # Whole-file shortlist answer
    verdict = analysis["summaries"].get(lang, analysis["summaries"]["en"])
    top_act = top["best_action_summary"].get(lang, top["best_action_summary"]["en"]) if top else "Review file"
    return {
        "authenticated": True,
        "language": lang,
        "business_profile": bprof,
        "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
        "understood_problem_line": f"Understood: Uploaded file {analysis['filename']} ({len(shortlisted)} shortlisted)",
        "matched_sku": top["sku"] if top else None,
        "verdict_status": "infeasible" if any(r["severity"] == "CRITICAL" for r in shortlisted) else "feasible",
        "badge_label": "AT RISK" if shortlisted else "OK",
        "verdict_text": verdict,
        "bottleneck": (f"Top priority #1: {top['explanations'].get(lang, top['explanations']['en'])}" if top else "All rows healthy."),
        "statistics": analysis["statistics"],
        "recommended_action": {
            "action": f"Start with #{1}: {top['sku']} — {top_act}" if top else "All items covered",
            "qty": top["net_shortfall"] if top else 0.0,
            "unit": top["unit"] if top else "units",
            "sku": top["sku"] if top else None,
            "owner": user_name,
            "deadline": "Immediate",
            "estimated_cost": top["best_action_cost"] if top else 0.0,
        },
        "alternatives": [
            {
                "label": f"#{i+1} [{r['severity']}] {r['sku']} · {r['product_name']} @ {r['warehouse']}",
                "status": "infeasible" if r["severity"] == "CRITICAL" else "recommended",
                "detail": r["explanations"].get(lang, r["explanations"]["en"]),
            }
            for i, r in enumerate(shortlisted[:8])
        ],
        "evidence": [],
        "unresolved_assumptions": [],
        "stale_warnings": [],
        "reversal_condition": "Re-upload an updated CSV/XLSX to refresh this shortlist.",
        "missing_fact": None,
        "file_analysis": analysis,
    }
