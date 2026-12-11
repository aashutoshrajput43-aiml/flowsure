from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import math
from typing import Any, Optional

from .geo import resolve_location_coords

from ..models import (
    ComponentShortage,
    DailyStockPoint,
    DeterministicFixtureRequest,
    OrderExposure,
    ProductRunway,
    RiskLevel,
    ScenarioEvent,
    ScenarioInput,
    SimulationKPIs,
    SimulationResult,
)

DATASET_VERSION = "v2026.10.1"
MODEL_VERSION = "relay-sim-2.1.0"
RANDOM_SEED = 42

RISK_THRESHOLDS = {
    "Critical": "Unfulfilled demand within 14 days of horizon start, >= 30 unfulfilled units, or critical-priority order delayed",
    "High": "Unfulfilled demand within planning horizon (> 14 days out) or < 5 days of stock",
    "Medium": "Safety stock breached without unfulfilled customer demand",
    "Low": "No safety stock breach or unfulfilled demand through horizon end",
}


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _fmt_short(s: str) -> str:
    dt = _d(s)
    return dt.strftime("%d %b").lstrip("0")


def run_deterministic_fixture(req: DeterministicFixtureRequest) -> dict[str, Any]:
    """
    Deterministic verification fixture:
    End-of-day consumption convention:
      - available = opening + arrivals_before_demand
      - fulfilled = min(available, demand)
      - unfulfilled = demand - fulfilled
      - closing = available - fulfilled
    """
    start = _d(req.start_date)
    arrival_d = _d(req.transfer_arrival_date)
    stock = float(req.initial_stock)
    last_consumed_date: Optional[str] = None
    first_unfulfilled_date: Optional[str] = None
    series: list[dict[str, Any]] = []

    for offset in range(req.horizon_days):
        cur = start + timedelta(days=offset)
        cur_s = cur.isoformat()
        opening = stock
        arrivals = float(req.transfer_qty) if cur == arrival_d else 0.0
        available = opening + arrivals
        fulfilled = min(available, req.daily_demand)
        unfulfilled = max(0.0, req.daily_demand - fulfilled)
        closing = available - fulfilled

        if fulfilled > 0 and closing == 0 and last_consumed_date is None:
            last_consumed_date = cur_s
        elif fulfilled > 0 and unfulfilled == 0:
            # Keep updating last day positive stock was fully or partially consumed before depletion
            last_consumed_date = cur_s

        if unfulfilled > 0 and first_unfulfilled_date is None:
            first_unfulfilled_date = cur_s

        series.append(
            {
                "date": cur_s,
                "opening_stock": round(opening, 2),
                "arrivals": round(arrivals, 2),
                "demand": round(req.daily_demand, 2),
                "fulfilled_demand": round(fulfilled, 2),
                "unfulfilled_demand": round(unfulfilled, 2),
                "closing_stock": round(closing, 2),
            }
        )
        stock = closing

    horizon_end = (start + timedelta(days=req.horizon_days - 1)).isoformat()
    return {
        "convention": "end_of_day_consumption",
        "last_units_consumed_date": last_consumed_date,
        "first_unfulfilled_demand_date": first_unfulfilled_date,
        "no_stockout_label": None if first_unfulfilled_date else f"None projected through {horizon_end}",
        "series": series,
    }


def _explode_bom(
    sku: str,
    bom_map: dict[str, list[tuple[str, float]]],
    item_map: dict[str, dict[str, Any]],
) -> dict[str, float]:
    """Explode multi-level BOM down to leaf components."""
    reqs: dict[str, float] = defaultdict(float)

    def _walk(cur_sku: str, mult: float) -> None:
        children = bom_map.get(cur_sku, [])
        if not children:
            if item_map.get(cur_sku, {}).get("item_type") == "component":
                reqs[cur_sku] += mult
            return
        for child_sku, qty in children:
            child_type = item_map.get(child_sku, {}).get("item_type", "component")
            if child_type == "subassembly" and child_sku in bom_map:
                _walk(child_sku, mult * qty)
            else:
                reqs[child_sku] += mult * qty

    _walk(sku, 1.0)
    return dict(reqs)


def _combine_overlapping_events(events: list[ScenarioEvent]) -> tuple[str, dict[str, list[ScenarioEvent]]]:
    """
    Documented event combination rule:
    - Capacity: bottleneck governs -> min(capacity_pct) across active events on the same entity/day.
    - Cost & demand multipliers: multiplicative across overlapping active events.
    """
    by_entity: dict[str, list[ScenarioEvent]] = defaultdict(list)
    for ev in events:
        by_entity[f"{ev.affected_type}:{ev.affected_code}"].append(ev)

    overlaps = []
    for key, evs in by_entity.items():
        if len(evs) > 1:
            overlaps.append(
                f"{key} has {len(evs)} overlapping events: effective capacity = min(capacity%), cost/demand multipliers combine multiplicatively."
            )
    if not overlaps and len(events) > 1:
        explanation = (
            f"{len(events)} active events combine independently by target entity; "
            "capacity uses bottleneck min(capacity%), cost and demand multipliers multiply across overlapping days."
        )
    elif overlaps:
        explanation = " | ".join(overlaps)
    elif len(events) == 1:
        ev = events[0]
        cap_desc = "full shutdown (0% capacity)" if ev.capacity_pct == 0 else f"{ev.capacity_pct:.0f}% partial capacity"
        explanation = f"Single active event '{ev.title}' on {ev.affected_code}: {cap_desc} from {ev.start_date} for {ev.duration_days}d."
    else:
        explanation = "No disruption events active; running clean baseline supply schedule."
    return explanation, by_entity


def _event_window(ev: ScenarioEvent) -> tuple[date, date]:
    s = _d(ev.start_date)
    e = s + timedelta(days=ev.duration_days - 1)
    return s, e


def _simulate_timeline(
    *,
    horizon_dates: list[date],
    warehouses: dict[str, dict[str, Any]],
    items: dict[str, dict[str, Any]],
    bom_map: dict[str, list[tuple[str, float]]],
    inventory_init: dict[tuple[str, str], dict[str, float]],
    demand_baselines: dict[tuple[str, str], float],
    inbound: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    events: list[ScenarioEvent],
    base_demand_mult: float,
    approved_actions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Runs either baseline/no-action or with-action daily simulation using single-pool shared-component allocation."""
    # Daily demand loaded from persisted demand_baselines (never hard-coded)
    base_daily_rates: dict[tuple[str, str], float] = dict(demand_baselines)
    for o in orders:
        key = (o["warehouse_code"], o["sku"])
        if key not in base_daily_rates:
            base_daily_rates[key] = max(1.0, round(o["qty"] / 10.0, 1))

    # Map product -> component BOM
    prod_bom: dict[str, dict[str, float]] = {}
    for sku, item in items.items():
        if item["item_type"] == "finished_product":
            prod_bom[sku] = _explode_bom(sku, bom_map, items)

    # Calculate adjusted inbound arrivals per (warehouse, sku, date)
    arrivals: dict[tuple[str, str, str], float] = defaultdict(float)
    delayed_shipments: list[dict[str, Any]] = []
    for sh in inbound:
        exp_d = _d(sh["expected_date"])
        sup_code = sh["supplier_code"]
        wh_code = sh["warehouse_code"]
        sku = sh["sku"]
        qty = float(sh["qty"])

        # Find worst overlapping disruption affecting this supplier/warehouse/sku around expected_date
        affecting: list[ScenarioEvent] = []
        for ev in events:
            es, ee = _event_window(ev)
            if ev.affected_type == "supplier" and ev.affected_code == sup_code:
                # Shipment impacted if expected date falls inside event or within 2d post-event port queue
                if es <= exp_d <= ee:
                    affecting.append(ev)
            elif ev.affected_type == "warehouse" and ev.affected_code == wh_code:
                if es <= exp_d <= ee:
                    affecting.append(ev)
            elif ev.affected_type == "component" and ev.affected_code == sku:
                if es <= exp_d <= ee:
                    affecting.append(ev)

        if not affecting:
            arrivals[(wh_code, sku, exp_d.isoformat())] += qty
        else:
            # Bottleneck governs: min capacity_pct, max delay duration
            min_cap_pct = min(ev.capacity_pct for ev in affecting)
            max_dur = max(ev.duration_days for ev in affecting)
            on_time_qty = round(qty * (min_cap_pct / 100.0), 2)
            delayed_qty = round(qty - on_time_qty, 2)
            if on_time_qty > 0:
                arrivals[(wh_code, sku, exp_d.isoformat())] += on_time_qty
            new_d = exp_d + timedelta(days=max_dur)
            if delayed_qty > 0:
                arrivals[(wh_code, sku, new_d.isoformat())] += delayed_qty
            delayed_shipments.append(
                {
                    "delivery_ref": sh["delivery_ref"],
                    "supplier_code": sup_code,
                    "sku": sku,
                    "qty": qty,
                    "on_time_qty": on_time_qty,
                    "delayed_qty": delayed_qty,
                    "original_date": exp_d.isoformat(),
                    "revised_date": new_d.isoformat(),
                    "capacity_pct": min_cap_pct,
                }
            )

    # Apply approved mitigation actions (transfers, backup orders, expedited shipments)
    outbound_transfers: dict[tuple[str, str, str], float] = defaultdict(float)
    action_incremental_cost = 0.0
    action_co2_delta = 0.0
    for act in approved_actions:
        if act["status"] != "approved":
            continue
        act_qty = float(act["qty"])
        if act_qty <= 0:
            continue
        arr_date = act.get("computed_delivery_date") or horizon_dates[min(2, len(horizon_dates) - 1)].isoformat()
        arrivals[(act["target_warehouse"], act["sku"], arr_date)] += act_qty
        if act.get("source_warehouse") and act["action_type"] == "transfer":
            # Deduct from source warehouse immediately (day 0 or 1 before arrival)
            ship_date = horizon_dates[0].isoformat()
            outbound_transfers[(act["source_warehouse"], act["sku"], ship_date)] += act_qty
        action_incremental_cost += float(act.get("computed_cost", 0.0))
        action_co2_delta += float(act.get("computed_co2_kg", 0.0))

    # Initialize stock pools (single pool per (warehouse, sku)!)
    stock: dict[tuple[str, str], float] = {
        k: float(v["on_hand_qty"]) for k, v in inventory_init.items()
    }
    safety_map: dict[tuple[str, str], float] = {
        k: float(v["safety_stock_qty"]) for k, v in inventory_init.items()
    }

    # Priority order for finished products when sharing constrained components:
    # Sort by unit margin descending (PUMP-IND-400 > PUMP-AGR-220 > PUMP-VALVE-90)
    finished_skus = sorted(
        [s for s, it in items.items() if it["item_type"] == "finished_product"],
        key=lambda s: float(items[s]["selling_price"]) - float(items[s]["unit_cost"]),
        reverse=True,
    )

    prod_series: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    comp_series: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    # Track component daily shortages
    comp_shortfall_days: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for cur_d in horizon_dates:
        cur_s = cur_d.isoformat()

        # Demand multiplier active on cur_d
        day_dem_mult = base_demand_mult
        for ev in events:
            es, ee = _event_window(ev)
            if ev.affected_type == "demand" and es <= cur_d <= ee:
                day_dem_mult *= ev.demand_multiplier

        # 1. Apply component & finished-goods arrivals and outbound transfers
        all_keys = set(stock.keys()) | {(wh, sku) for (wh, sku, d_s) in arrivals if d_s == cur_s}
        for wh, sku in all_keys:
            arr_qty = arrivals.get((wh, sku, cur_s), 0.0)
            out_qty = outbound_transfers.get((wh, sku, cur_s), 0.0)
            if (wh, sku) not in stock:
                stock[(wh, sku)] = 0.0
            stock[(wh, sku)] = max(0.0, stock[(wh, sku)] + arr_qty - out_qty)

        # Snapshot opening stock for components after arrivals
        comp_opening: dict[tuple[str, str], float] = {}
        comp_demand_today: dict[tuple[str, str], float] = defaultdict(float)
        comp_fulfilled_today: dict[tuple[str, str], float] = defaultdict(float)
        comp_shortfall_today: dict[tuple[str, str], float] = defaultdict(float)
        for (wh, sku), qty in stock.items():
            if items.get(sku, {}).get("item_type") == "component":
                comp_opening[(wh, sku)] = qty

        # 2. Process finished product demand at each warehouse
        # Compute how much finished demand can be met from finished stock first, then assembled from shared component pools!
        for wh in warehouses:
            wh_cap_pct = min(
                (
                    ev.capacity_pct
                    for ev in events
                    if ev.affected_type == "warehouse"
                    and ev.affected_code == wh
                    and _event_window(ev)[0] <= cur_d <= _event_window(ev)[1]
                ),
                default=100.0,
            )
            wh_cap_ratio = max(0.0, min(1.0, wh_cap_pct / 100.0))
            for p_sku in finished_skus:
                rate = base_daily_rates.get((wh, p_sku), 0.0)
                if rate <= 0:
                    continue
                demand_today = round(rate * day_dem_mult, 2)
                dispatch_cap = round(demand_today * wh_cap_ratio, 2) if wh_cap_ratio < 1.0 else demand_today
                fg_opening = stock.get((wh, p_sku), 0.0)
                from_fg = min(fg_opening, dispatch_cap)
                stock[(wh, p_sku)] = fg_opening - from_fg
                need_to_assemble = max(0.0, round(dispatch_cap - from_fg, 2))

                bom = prod_bom.get(p_sku, {})
                for c_sku, per_unit in bom.items():
                    comp_demand_today[(wh, c_sku)] += round(need_to_assemble * per_unit, 2)

                # Single-pool component check: max buildable units across all required components
                if need_to_assemble > 0 and bom:
                    max_buildable = need_to_assemble
                    short_comps_for_prod: list[tuple[str, float]] = []
                    for c_sku, per_unit in bom.items():
                        avail_c = stock.get((wh, c_sku), 0.0)
                        can_build = int(avail_c // per_unit) if per_unit >= 1 else avail_c / per_unit
                        if can_build < max_buildable:
                            max_buildable = float(can_build)
                        if avail_c < need_to_assemble * per_unit:
                            short_comps_for_prod.append((c_sku, round(need_to_assemble * per_unit - avail_c, 2)))
                    assembled = max(0.0, min(need_to_assemble, max_buildable))
                    for c_sku, per_unit in bom.items():
                        used = round(assembled * per_unit, 2)
                        stock[(wh, c_sku)] = max(0.0, stock.get((wh, c_sku), 0.0) - used)
                        comp_fulfilled_today[(wh, c_sku)] += used
                    for c_sku, deficit in short_comps_for_prod:
                        comp_shortfall_today[(wh, c_sku)] += deficit
                        comp_shortfall_days[(wh, c_sku)].append(
                            {
                                "date": cur_s,
                                "product_sku": p_sku,
                                "shortfall_qty": deficit,
                            }
                        )
                else:
                    assembled = 0.0

                fulfilled = round(from_fg + assembled, 2)
                unfulfilled = round(max(0.0, demand_today - fulfilled), 2)
                # Effective runway stock for assembly-to-order product: finished stock + component-backed buildable units
                buildable_remaining = 0.0
                if bom:
                    buildable_remaining = min(
                        stock.get((wh, c_sku), 0.0) / per_unit for c_sku, per_unit in bom.items()
                    )
                effective_closing = round(stock.get((wh, p_sku), 0.0) + buildable_remaining, 2)
                effective_opening = round(effective_closing + fulfilled, 2)
                ss_qty = safety_map.get((wh, p_sku), round(rate * float(items[p_sku]["safety_stock_days"]), 2))

                if unfulfilled > 0:
                    st = "shortage"
                elif effective_closing < ss_qty:
                    st = "safety_breach"
                else:
                    st = "healthy"

                prod_series[(wh, p_sku)].append(
                    {
                        "date": cur_s,
                        "opening_stock": effective_opening,
                        "arrivals": round(arrivals.get((wh, p_sku, cur_s), 0.0), 2),
                        "demand": demand_today,
                        "fulfilled_demand": fulfilled,
                        "unfulfilled_demand": unfulfilled,
                        "closing_stock": effective_closing,
                        "safety_stock": ss_qty,
                        "status": st,
                    }
                )

        # Record component series
        for (wh, c_sku), c_open in comp_opening.items():
            c_dem = round(comp_demand_today.get((wh, c_sku), 0.0), 2)
            c_ful = round(comp_fulfilled_today.get((wh, c_sku), 0.0), 2)
            c_unf = round(comp_shortfall_today.get((wh, c_sku), 0.0), 2)
            c_close = round(stock.get((wh, c_sku), 0.0), 2)
            c_ss = safety_map.get((wh, c_sku), 0.0)
            c_st = "shortage" if c_unf > 0 else ("safety_breach" if c_close < c_ss else "healthy")
            comp_series[(wh, c_sku)].append(
                {
                    "date": cur_s,
                    "opening_stock": round(c_open, 2),
                    "arrivals": round(arrivals.get((wh, c_sku, cur_s), 0.0), 2),
                    "demand": c_dem,
                    "fulfilled_demand": c_ful,
                    "unfulfilled_demand": c_unf,
                    "closing_stock": c_close,
                    "safety_stock": c_ss,
                    "status": c_st,
                }
            )

    return {
        "prod_series": prod_series,
        "comp_series": comp_series,
        "comp_shortfall_days": comp_shortfall_days,
        "delayed_shipments": delayed_shipments,
        "action_incremental_cost": action_incremental_cost,
        "action_co2_delta": action_co2_delta,
        "prod_bom": prod_bom,
        "base_daily_rates": base_daily_rates,
    }


def _evaluate_orders(
    orders: list[dict[str, Any]],
    items: dict[str, dict[str, Any]],
    prod_bom: dict[str, dict[str, float]],
    no_action_series: dict[tuple[str, str], list[dict[str, Any]]],
    with_action_series: dict[tuple[str, str], list[dict[str, Any]]],
    comp_shortfall_days: dict[tuple[str, str], list[dict[str, Any]]],
) -> list[OrderExposure]:
    """Compute per-order late days & late units by comparing cumulative fulfilled production up to due_date."""
    # Precompute cumulative fulfilled per (wh, sku, date)
    def _cum_by_date(series_map: dict[tuple[str, str], list[dict[str, Any]]]) -> dict[tuple[str, str], dict[str, float]]:
        out: dict[tuple[str, str], dict[str, float]] = {}
        for key, rows in series_map.items():
            cum = 0.0
            dmap: dict[str, float] = {}
            for r in rows:
                cum += r["fulfilled_demand"]
                dmap[r["date"]] = cum
            out[key] = dmap
        return out

    cum_no = _cum_by_date(no_action_series)
    cum_act = _cum_by_date(with_action_series)

    # Sort orders by due_date then priority so earlier/higher-priority orders claim cumulative output first
    prio_rank = {"critical": 0, "high": 1, "standard": 2}
    sorted_orders = sorted(orders, key=lambda o: (o["due_date"], prio_rank.get(o["priority"], 2)))

    claimed_no: dict[tuple[str, str], float] = defaultdict(float)
    claimed_act: dict[tuple[str, str], float] = defaultdict(float)
    exposures: list[OrderExposure] = []

    for o in sorted_orders:
        key = (o["warehouse_code"], o["sku"])
        qty = float(o["qty"])
        due = o["due_date"]
        series_no = no_action_series.get(key, [])
        series_act = with_action_series.get(key, [])

        # Determine if order is fulfilled by due_date
        needed_cum_no = claimed_no[key] + qty
        claimed_no[key] = needed_cum_no

        needed_cum_act = claimed_act[key] + qty
        claimed_act[key] = needed_cum_act

        def _calc_lateness(series_rows: list[dict[str, Any]], cum_map: dict[str, float], target_cum: float) -> tuple[int, float]:
            if not series_rows:
                return 0, 0.0
            avail_by_due = cum_map.get(due, 0.0)
            if avail_by_due >= target_cum:
                return 0, 0.0
            # Find first date where cumulative fulfilled >= target_cum
            due_d = _d(due)
            late_units = round(min(qty, max(0.0, target_cum - avail_by_due)), 2)
            for r in series_rows:
                if cum_map.get(r["date"], 0.0) >= target_cum:
                    delay = max(0, (_d(r["date"]) - due_d).days)
                    return delay, late_units
            last_d = _d(series_rows[-1]["date"])
            return max(1, (last_d - due_d).days + 1), late_units

        days_no, units_no = _calc_lateness(series_no, cum_no.get(key, {}), needed_cum_no)
        days_act, units_act = _calc_lateness(series_act, cum_act.get(key, {}), needed_cum_act)

        # Find explaining component
        explaining_comp = None
        for c_sku in prod_bom.get(o["sku"], {}):
            if comp_shortfall_days.get((o["warehouse_code"], c_sku)):
                explaining_comp = c_sku
                break

        price = float(o["unit_price"])
        pen = float(o["penalty_per_day_late"])
        exposures.append(
            OrderExposure(
                order_ref=o["order_ref"],
                customer_name=o["customer_name"],
                warehouse_code=o["warehouse_code"],
                sku=o["sku"],
                product_name=items[o["sku"]]["name"],
                qty=qty,
                due_date=due,
                priority=o["priority"],
                unit_price=price,
                revenue=round(qty * price, 2),
                days_late_no_action=days_no,
                late_units_no_action=units_no,
                days_late_with_action=days_act,
                late_units_with_action=units_act,
                penalty_cost_no_action=round(days_no * pen, 2),
                penalty_cost_with_action=round(days_act * pen, 2),
                explaining_component=explaining_comp,
            )
        )

    return exposures


def _build_uploaded_dataset_snapshot(
    conn,
    org_id: str,
    scenario: ScenarioInput,
) -> Optional[dict[str, Any]]:
    """
    When the user has uploaded custom CSV/XLSX datasets (`custom_dataset_uploads`),
    build a full simulation snapshot using the uploaded inventory/suppliers/orders
    and GradientBoosting predicted daily demand so Overview, Scenario Lab, Decisions,
    and Reports all reflect the uploaded file.
    """
    has_uploads = conn.execute(
        "SELECT COUNT(*) FROM custom_dataset_uploads WHERE org_id = ?",
        (org_id,),
    ).fetchone()[0]
    if not has_uploads:
        return None

    from .universal_ml import _load_effective_datasets, train_demand_model

    ds = _load_effective_datasets(conn, org_id)
    trained = train_demand_model(conn, org_id)
    pred_map = trained.get("predicted_daily_by_key") or {}

    inv_rows = ds.get("inventory") or []
    sup_rows = ds.get("suppliers") or []
    sales_rows = ds.get("sales") or []
    orders_by_key = ds.get("orders_by_key") or {}
    quotes_by_key = ds.get("quotes_by_key") or {}

    if not inv_rows and pred_map:
        for k in pred_map:
            p, l = k.split("::", 1)
            inv_rows.append({"product": p, "location": l, "stock": 0.0, "safety_stock": 0.0})

    wh_codes = sorted(
        {str(r["location"]) for r in inv_rows if r.get("location")}
        | {str(r["location"]) for r in sales_rows if r.get("location")}
        | {"MAIN"}
        if not inv_rows and not sales_rows
        else ({str(r["location"]) for r in inv_rows if r.get("location")} | {str(r["location"]) for r in sales_rows if r.get("location")})
    )
    if not wh_codes:
        wh_codes = ["MAIN"]

    wh_explicit_coords: dict[str, tuple[Any, Any]] = {}
    for r in inv_rows:
        loc_k = str(r.get("location") or "").strip()
        if loc_k and r.get("lat") is not None and r.get("lng") is not None:
            wh_explicit_coords[loc_k] = (r.get("lat"), r.get("lng"))

    warehouses = []
    wh_coord_map: dict[str, tuple[float, float]] = {}
    for idx_w, wc in enumerate(wh_codes):
        exp_lat, exp_lng = wh_explicit_coords.get(wc, (None, None))
        geo = resolve_location_coords(
            name=wc,
            code=wc,
            lat=exp_lat,
            lng=exp_lng,
            fallback_coords=(21.1458 + (idx_w % 3) * 0.12, 79.0882 + (idx_w // 3) * 0.12),
        )
        wh_coord_map[wc] = (geo["lat"], geo["lng"])
        warehouses.append({
            "code": wc,
            "name": wc,
            "city": geo["city"],
            "country": geo["country"],
            "lat": geo["lat"],
            "lng": geo["lng"],
            "coordinate_source": geo["coordinate_source"],
            "is_assembly": 1 if idx_w == 0 else 0,
        })

    # Map products -> warehouses so suppliers link cleanly to the hubs they serve
    wh_by_product: dict[str, set[str]] = defaultdict(set)
    for r in inv_rows:
        if r.get("product") and r.get("location"):
            wh_by_product[str(r["product"]).strip().lower()].add(str(r["location"]).strip())
    for r in sales_rows:
        if r.get("product") and r.get("location"):
            wh_by_product[str(r["product"]).strip().lower()].add(str(r["location"]).strip())

    # Deduplicate suppliers & resolve authentic coordinates
    sup_by_code: dict[str, dict[str, Any]] = {}
    used_est_coords: set[tuple[float, float]] = set()
    for idx_s, s in enumerate(sup_rows):
        code = str(s.get("supplier_code") or s["supplier"]).strip()
        prod_k = str(s.get("product") or "").strip().lower()
        served_whs = set(s.get("served_warehouses") or []) | wh_by_product.get(prod_k, set())
        if not served_whs and wh_codes:
            served_whs = {wh_codes[0]}

        if code not in sup_by_code:
            anchor_wh = sorted(served_whs)[0] if served_whs else wh_codes[0]
            anchor_coords = wh_coord_map.get(anchor_wh, (21.1458, 79.0882))
            geo = resolve_location_coords(
                name=str(s["supplier"]),
                code=code,
                city=str(s.get("city") or ""),
                country=str(s.get("country") or ""),
                lat=s.get("lat"),
                lng=s.get("lng"),
                fallback_coords=anchor_coords,
                try_live_geocode=True,
            )
            la, ln = geo["lat"], geo["lng"]
            if geo["coordinate_source"] == "estimated":
                # Keep estimated pins near their served warehouse without overlapping invisibly
                attempt = 0
                while (round(la, 3), round(ln, 3)) in used_est_coords or (
                    abs(la - anchor_coords[0]) < 0.01 and abs(ln - anchor_coords[1]) < 0.01
                ):
                    angle = (idx_s + attempt + 1) * 1.15
                    radius = 0.14 + 0.04 * attempt
                    la = round(anchor_coords[0] + radius * math.sin(angle), 5)
                    ln = round(anchor_coords[1] + radius * math.cos(angle), 5)
                    attempt += 1
                used_est_coords.add((round(la, 3), round(ln, 3)))

            sup_by_code[code] = {
                "code": code,
                "name": str(s["supplier"]),
                "city": geo["city"],
                "country": geo["country"],
                "lat": la,
                "lng": ln,
                "coordinate_source": geo["coordinate_source"],
                "served_warehouses": sorted(served_whs),
                "status": s.get("status", "active"),
                "otd_score": float(s.get("reliability", 0.88)),
                "quality_score": 0.94,
                "cost_score": 0.80,
                "capacity_headroom": 0.75,
                "lead_time_days": max(1, int(round(float(s.get("lead_time", 5))))),
            }
        else:
            existing = sup_by_code[code]
            existing_whs = set(existing.get("served_warehouses", [])) | served_whs
            existing["served_warehouses"] = sorted(existing_whs)
            # Upgrade placeholder name/estimated coords if a later row provides richer supplier/city/coords
            cand_name = str(s["supplier"]).strip()
            if existing["name"] == code and cand_name and cand_name != code:
                existing["name"] = cand_name
            if existing.get("coordinate_source") == "estimated" and (s.get("city") or s.get("lat") is not None):
                geo = resolve_location_coords(
                    name=cand_name or existing["name"],
                    code=code,
                    city=str(s.get("city") or ""),
                    country=str(s.get("country") or ""),
                    lat=s.get("lat"),
                    lng=s.get("lng"),
                    fallback_coords=wh_coord_map.get(sorted(existing_whs)[0], (21.1458, 79.0882)),
                    try_live_geocode=True,
                )
                if geo["coordinate_source"] != "estimated":
                    existing["city"] = geo["city"]
                    existing["country"] = geo["country"]
                    existing["lat"] = geo["lat"]
                    existing["lng"] = geo["lng"]
                    existing["coordinate_source"] = geo["coordinate_source"]

    if not sup_by_code:
        anchor_coords = wh_coord_map.get(wh_codes[0], (21.1458, 79.0882))
        sup_by_code["SUP-PRIMARY"] = {
            "code": "SUP-PRIMARY",
            "name": "Primary Uploaded Supplier",
            "city": warehouses[0]["city"] if warehouses else "India",
            "country": warehouses[0]["country"] if warehouses else "India",
            "lat": round(anchor_coords[0] + 0.15, 5),
            "lng": round(anchor_coords[1] + 0.15, 5),
            "coordinate_source": "estimated",
            "served_warehouses": list(wh_codes),
            "status": "active",
            "otd_score": 0.90,
            "quality_score": 0.94,
            "cost_score": 0.80,
            "capacity_headroom": 0.75,
            "lead_time_days": 5,
        }
    suppliers_list = list(sup_by_code.values())

    # Products & prices
    prod_costs: dict[str, float] = {}
    for s in sup_rows:
        p = str(s.get("product") or "").strip()
        c = float(s.get("cost") or 0.0)
        if p and c > 0:
            prod_costs[p] = c

    prod_codes = sorted(
        {str(r["product"]) for r in inv_rows if r.get("product")}
        | {str(r["product"]) for r in sales_rows if r.get("product")}
    )
    items_list = []
    for p in prod_codes:
        uc = prod_costs.get(p, 120.0)
        sp = round(max(150.0, uc * 1.45), 2)
        items_list.append({
            "sku": p,
            "name": p,
            "item_type": "finished_product",
            "unit": "units",
            "unit_cost": round(uc, 2),
            "selling_price": sp,
            "safety_stock_days": 5,
        })

    # Product average demand fallback
    prod_avg: dict[str, float] = defaultdict(float)
    prod_cnt: dict[str, int] = defaultdict(int)
    for k, v in pred_map.items():
        pn = k.split("::", 1)[0]
        prod_avg[pn] += float(v)
        prod_cnt[pn] += 1
    for pn in list(prod_avg.keys()):
        prod_avg[pn] = round(prod_avg[pn] / max(1, prod_cnt[pn]), 2)

    inventory_list = []
    demand_baselines_list = []
    seen_inv: set[tuple[str, str]] = set()
    for r in inv_rows:
        wh = str(r["location"])
        sku = str(r["product"])
        if (wh, sku) in seen_inv:
            continue
        seen_inv.add((wh, sku))
        dem = max(0.5, float(pred_map.get(f"{sku}::{wh}", prod_avg.get(sku, 5.0))))
        ss = float(r.get("safety_stock") or 0.0)
        if ss <= 0:
            ss = round(dem * 4.0, 1)
        inventory_list.append({
            "warehouse_code": wh,
            "sku": sku,
            "on_hand_qty": float(r["stock"]),
            "reserved_qty": 0.0,
            "safety_stock_qty": ss,
        })
        demand_baselines_list.append({
            "warehouse_code": wh,
            "sku": sku,
            "daily_demand": round(dem, 2),
        })

    h_start_dt = _d(scenario.horizon_start)
    # Supplier items & scheduled inbound replenishments aligned into scenario window
    supplier_items_list = []
    inbound_list = []
    sup_codes_cycle = [s["code"] for s in suppliers_list]
    for idx_p, p in enumerate(prod_codes):
        matched_sups = [
            s for s in sup_rows
            if s.get("product") and str(s["product"]).strip().lower() == p.lower()
        ]
        if not matched_sups:
            matched_sups = [
                {
                    "supplier_code": sup["code"],
                    "supplier": sup["name"],
                    "lead_time": sup["lead_time_days"],
                    "cost": prod_costs.get(p, 120.0),
                    "status": sup["status"],
                }
                for sup in suppliers_list[:2]
            ]
        for s_idx, ms in enumerate(matched_sups):
            sc_code = str(ms.get("supplier_code") or ms["supplier"]).strip()
            lt = max(1, int(round(float(ms.get("lead_time") or 5))))
            uc = float(ms.get("cost") or prod_costs.get(p, 120.0))
            supplier_items_list.append({
                "supplier_code": sc_code,
                "sku": p,
                "qualification_status": "active" if ms.get("status", "active") == "active" else "qualified_inactive",
                "unit_cost": round(uc, 2),
                "lead_time_days": lt,
                "moq": 1,
                "lot_size": 1,
                "co2_kg_per_unit_sea": 2.4,
                "co2_kg_per_unit_road": 1.2,
                "co2_kg_per_unit_air": 6.8,
                "expedited_cost_multiplier": 1.35,
                "capacity_per_day": 500.0,
            })
            if s_idx == 0:
                for inv_r in inventory_list:
                    if inv_r["sku"] != p:
                        continue
                    dem_r = next((d["daily_demand"] for d in demand_baselines_list if d["warehouse_code"] == inv_r["warehouse_code"] and d["sku"] == p), 5.0)
                    arr_offset = min(max(3, lt), max(5, scenario.horizon_days - 5))
                    exp_d = (h_start_dt + timedelta(days=arr_offset)).isoformat()
                    inbound_list.append({
                        "delivery_ref": f"PO-{idx_p+1:02d}-{inv_r['warehouse_code'][:4]}",
                        "supplier_code": sc_code,
                        "warehouse_code": inv_r["warehouse_code"],
                        "sku": p,
                        "qty": round(dem_r * 7.0, 1),
                        "expected_date": exp_d,
                        "status": "scheduled",
                    })

    # Orders from combined CSV or synthesized from exposed demand
    orders_list = []
    item_price_map = {it["sku"]: it["selling_price"] for it in items_list}
    for key_str, o in orders_by_key.items():
        prod, wh = key_str.split("::", 1)
        if wh not in wh_codes:
            continue
        due_d = o.get("eta_date") or (h_start_dt + timedelta(days=12)).isoformat()
        try:
            _d(due_d)
        except Exception:
            due_d = (h_start_dt + timedelta(days=12)).isoformat()
        orders_list.append({
            "order_ref": o.get("order_id") or f"ORD-{len(orders_list)+1:03d}",
            "customer_name": f"{wh} Fulfillment",
            "warehouse_code": wh,
            "sku": prod,
            "qty": max(1.0, float(o.get("ordered_qty") or 10.0)),
            "due_date": due_d,
            "priority": "high",
            "unit_price": item_price_map.get(prod, 150.0),
            "penalty_per_day_late": 500.0,
        })
    if not orders_list:
        for idx_o, inv_r in enumerate(inventory_list[:10]):
            dem_r = next((d["daily_demand"] for d in demand_baselines_list if d["warehouse_code"] == inv_r["warehouse_code"] and d["sku"] == inv_r["sku"]), 5.0)
            orders_list.append({
                "order_ref": f"ORD-UP-{idx_o+1:03d}",
                "customer_name": f"{inv_r['warehouse_code']} Demand",
                "warehouse_code": inv_r["warehouse_code"],
                "sku": inv_r["sku"],
                "qty": round(max(5.0, dem_r * 5.0), 1),
                "due_date": (h_start_dt + timedelta(days=12 + (idx_o % 6))).isoformat(),
                "priority": "critical" if inv_r["on_hand_qty"] < dem_r * 4 else "high",
                "unit_price": item_price_map.get(inv_r["sku"], 150.0),
                "penalty_per_day_late": 400.0,
            })

    # Transport routes for optimization & transfers
    routes_list = []
    for s in suppliers_list:
        for wc in wh_codes:
            routes_list.append({
                "from_code": s["code"],
                "to_code": wc,
                "transport_mode": "road",
                "transit_days": max(1, min(6, s["lead_time_days"])),
                "cost_per_unit": 18.0,
                "co2_kg_per_unit": 1.2,
                "capacity_per_day": 500.0,
            })
            routes_list.append({
                "from_code": s["code"],
                "to_code": wc,
                "transport_mode": "air",
                "transit_days": 1,
                "cost_per_unit": 55.0,
                "co2_kg_per_unit": 5.5,
                "capacity_per_day": 300.0,
            })
    for w_from in wh_codes:
        for w_to in wh_codes:
            if w_from != w_to:
                routes_list.append({
                    "from_code": w_from,
                    "to_code": w_to,
                    "transport_mode": "road",
                    "transit_days": 2,
                    "cost_per_unit": 12.0,
                    "co2_kg_per_unit": 0.9,
                    "capacity_per_day": 400.0,
                })

    fhash = str(ds["sales_meta"].get("file_hash") or ds["inventory_meta"].get("file_hash") or "custom")[:8]
    return {
        "dataset_version": f"uploaded-{fhash}",
        "warehouses": warehouses,
        "suppliers": suppliers_list,
        "items": items_list,
        "bom_edges": [],
        "inventory": inventory_list,
        "demand_baselines": demand_baselines_list,
        "inbound": inbound_list,
        "orders": orders_list,
        "supplier_items": supplier_items_list,
        "routes": routes_list,
        "_is_uploaded_snapshot": True,
    }


def capture_org_snapshot(conn, org_id: str) -> dict[str, Any]:
    """Capture a reproducible snapshot of operational master/stock/demand data for pinned scenarios."""
    org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    return {
        "dataset_version": org["dataset_version"] if org else "v0",
        "warehouses": [dict(r) for r in conn.execute("SELECT * FROM warehouses WHERE org_id = ?", (org_id,)).fetchall()],
        "suppliers": [dict(r) for r in conn.execute("SELECT * FROM suppliers WHERE org_id = ?", (org_id,)).fetchall()],
        "items": [dict(r) for r in conn.execute("SELECT * FROM items WHERE org_id = ?", (org_id,)).fetchall()],
        "bom_edges": [
            dict(r)
            for r in conn.execute(
                "SELECT parent_sku, child_sku, qty_per_parent FROM bom_edges WHERE org_id = ? AND is_substitute = 0",
                (org_id,),
            ).fetchall()
        ],
        "inventory": [dict(r) for r in conn.execute("SELECT * FROM inventory WHERE org_id = ?", (org_id,)).fetchall()],
        "demand_baselines": [
            dict(r) for r in conn.execute("SELECT * FROM demand_baselines WHERE org_id = ?", (org_id,)).fetchall()
        ],
        "inbound": [dict(r) for r in conn.execute("SELECT * FROM inbound_deliveries WHERE org_id = ?", (org_id,)).fetchall()],
        "orders": [dict(r) for r in conn.execute("SELECT * FROM customer_orders WHERE org_id = ?", (org_id,)).fetchall()],
        "supplier_items": [dict(r) for r in conn.execute("SELECT * FROM supplier_items WHERE org_id = ?", (org_id,)).fetchall()],
        "routes": [dict(r) for r in conn.execute("SELECT * FROM transport_routes WHERE org_id = ?", (org_id,)).fetchall()],
    }


def simulate_scenario(
    conn,
    org_id: str,
    scenario: ScenarioInput,
    approved_actions: Optional[list[dict[str, Any]]] = None,
    include_options: bool = True,
    ignore_pinned: bool = False,
) -> SimulationResult:
    import json
    from .optimizer import build_shortage_options

    org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    currency = org["currency"] if org else "INR"
    is_demo_org = bool(org["is_demo"]) if org else False
    dataset_version = org["dataset_version"] if org else DATASET_VERSION

    # Load pinned snapshot if saved scenario has one and ignore_pinned is False
    pinned_snapshot = None
    pinned_version = None
    if scenario.id and not ignore_pinned:
        sc_meta = conn.execute(
            "SELECT pinned_snapshot_json, pinned_dataset_version FROM scenarios WHERE id = ? AND org_id = ?",
            (scenario.id, org_id),
        ).fetchone()
        if sc_meta and sc_meta["pinned_snapshot_json"]:
            pinned_snapshot = json.loads(sc_meta["pinned_snapshot_json"])
            pinned_version = sc_meta["pinned_dataset_version"]
            dataset_version = pinned_version or dataset_version

    uploaded_snap = None if pinned_snapshot else _build_uploaded_dataset_snapshot(conn, org_id, scenario)
    snap = pinned_snapshot or uploaded_snap or capture_org_snapshot(conn, org_id)
    if uploaded_snap:
        dataset_version = uploaded_snap["dataset_version"]

    warehouses = {r["code"]: r for r in snap["warehouses"]}
    suppliers = {r["code"]: r for r in snap["suppliers"]}
    items = {r["sku"]: r for r in snap["items"]}

    # If simulating an uploaded dataset while demo scenario events still reference old demo codes,
    # map unmatched targets to the uploaded primary supplier/warehouse so charts & KPIs react cleanly.
    if uploaded_snap and scenario.events:
        first_sup = next(iter(suppliers.keys()), "")
        first_wh = next(iter(warehouses.keys()), "")
        remapped_events = []
        for ev in scenario.events:
            if ev.affected_type == "supplier" and ev.affected_code not in suppliers and first_sup:
                remapped_events.append(ev.model_copy(update={"affected_code": first_sup, "title": f"{suppliers[first_sup]['name']} Disruption"}))
            elif ev.affected_type == "warehouse" and ev.affected_code not in warehouses and first_wh:
                remapped_events.append(ev.model_copy(update={"affected_code": first_wh}))
            else:
                remapped_events.append(ev)
        scenario = scenario.model_copy(update={"events": remapped_events})
    bom_map: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for r in snap["bom_edges"]:
        bom_map[r["parent_sku"]].append((r["child_sku"], float(r["qty_per_parent"])))

    inventory_init = {(r["warehouse_code"], r["sku"]): r for r in snap["inventory"]}
    demand_baselines = {
        (r["warehouse_code"], r["sku"]): float(r["daily_demand"])
        for r in snap.get("demand_baselines", [])
    }
    inbound = snap["inbound"]
    orders = snap["orders"]
    supplier_items = snap["supplier_items"]
    routes = snap["routes"]

    data_sources = [
        {
            "provider": r["provider"],
            "label": r["label"],
            "status": r["status"],
            "last_sync_at": r["last_sync_at"],
            "last_error": r["last_error"],
        }
        for r in conn.execute("SELECT * FROM data_sources WHERE org_id = ?", (org_id,)).fetchall()
    ]
    sync_times = [ds["last_sync_at"] for ds in data_sources if ds["last_sync_at"]]
    inv_times = [r.get("sync_time") or r.get("updated_at") for r in snap["inventory"] if r.get("sync_time") or r.get("updated_at")]
    last_sync_at = max(sync_times + inv_times) if (sync_times or inv_times) else None

    pref_row = conn.execute("SELECT * FROM preference_weights WHERE org_id = ?", (org_id,)).fetchone()
    pref_weights = (
        {"cost": float(pref_row["w_cost"]), "service": float(pref_row["w_service"]), "co2": float(pref_row["w_co2"])}
        if pref_row
        else {"cost": 0.45, "service": 0.40, "co2": 0.15}
    )

    if approved_actions is None and scenario.id:
        approved_actions = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM decisions WHERE org_id = ? AND scenario_id = ? AND status = 'approved'",
                (org_id, scenario.id),
            ).fetchall()
        ]
    approved_actions = approved_actions or []

    h_start = _d(scenario.horizon_start)
    horizon_dates = [h_start + timedelta(days=i) for i in range(scenario.horizon_days)]
    horizon_end_str = horizon_dates[-1].isoformat()

    overlap_text, _ = _combine_overlapping_events(scenario.events)

    # Run No-Action projection
    no_action = _simulate_timeline(
        horizon_dates=horizon_dates,
        warehouses=warehouses,
        items=items,
        bom_map=bom_map,
        inventory_init=inventory_init,
        demand_baselines=demand_baselines,
        inbound=inbound,
        orders=orders,
        events=scenario.events,
        base_demand_mult=scenario.demand_multiplier,
        approved_actions=[],
    )

    # Run With-Action projection (same scenario + approved decisions)
    with_action = _simulate_timeline(
        horizon_dates=horizon_dates,
        warehouses=warehouses,
        items=items,
        bom_map=bom_map,
        inventory_init=inventory_init,
        demand_baselines=demand_baselines,
        inbound=inbound,
        orders=orders,
        events=scenario.events,
        base_demand_mult=scenario.demand_multiplier,
        approved_actions=approved_actions,
    )

    # Evaluate customer order exposures
    order_exposures = _evaluate_orders(
        orders=orders,
        items=items,
        prod_bom=no_action["prod_bom"],
        no_action_series=no_action["prod_series"],
        with_action_series=with_action["prod_series"],
        comp_shortfall_days=no_action["comp_shortfall_days"],
    )

    # Build ProductRunways & WeeklyHeatmap
    product_runways: list[ProductRunway] = []
    weekly_heatmap: list[dict[str, Any]] = []
    total_exposed_rev = 0.0
    total_saved_rev = 0.0
    total_realized_loss = 0.0
    products_at_risk = 0

    for (wh_code, p_sku), no_rows in sorted(no_action["prod_series"].items()):
        act_rows = with_action["prod_series"].get((wh_code, p_sku), no_rows)
        item = items[p_sku]
        wh = warehouses[wh_code]

        merged_series: list[DailyStockPoint] = []
        safety_breach_date = None
        last_consumed_date = None
        first_unf_no = None
        first_unf_act = None
        total_unf_no = 0.0
        total_unf_act = 0.0

        for nr, ar in zip(no_rows, act_rows):
            if nr["status"] in ("safety_breach", "shortage") and safety_breach_date is None:
                safety_breach_date = nr["date"]
            if nr["fulfilled_demand"] > 0:
                last_consumed_date = nr["date"]
            if nr["unfulfilled_demand"] > 0 and first_unf_no is None:
                first_unf_no = nr["date"]
            if ar["unfulfilled_demand"] > 0 and first_unf_act is None:
                first_unf_act = ar["date"]
            total_unf_no += nr["unfulfilled_demand"]
            total_unf_act += ar["unfulfilled_demand"]

            merged_series.append(
                DailyStockPoint(
                    date=nr["date"],
                    opening_stock=nr["opening_stock"],
                    arrivals=nr["arrivals"],
                    demand=nr["demand"],
                    fulfilled_demand=nr["fulfilled_demand"],
                    unfulfilled_demand=nr["unfulfilled_demand"],
                    closing_stock=nr["closing_stock"],
                    safety_stock=nr["safety_stock"],
                    status=nr["status"],
                    action_opening_stock=ar["opening_stock"],
                    action_arrivals=ar["arrivals"],
                    action_fulfilled_demand=ar["fulfilled_demand"],
                    action_unfulfilled_demand=ar["unfulfilled_demand"],
                    action_closing_stock=ar["closing_stock"],
                    action_status=ar["status"],
                )
            )

        # Days of stock from horizon start
        avg_dem = sum(r["demand"] for r in no_rows) / max(1, len(no_rows))
        opening_day0 = no_rows[0]["opening_stock"] if no_rows else 0.0
        # Calculate continuous days before first unfulfilled demand
        if first_unf_no:
            dos = float((_d(first_unf_no) - h_start).days)
        else:
            dos = round(opening_day0 / max(0.1, avg_dem), 1)
            dos = max(dos, float(scenario.horizon_days))

        # Exposed orders for this (wh, p_sku)
        rel_orders = [o for o in order_exposures if o.warehouse_code == wh_code and o.sku == p_sku]
        late_orders = [o for o in rel_orders if o.days_late_no_action > 0]
        has_critical_late = any(o.priority == "critical" and o.days_late_no_action > 0 for o in rel_orders)

        if first_unf_no and ((_d(first_unf_no) - h_start).days <= 14 or total_unf_no >= 30 or has_critical_late):
            risk: RiskLevel = "Critical"
        elif first_unf_no or dos < 5:
            risk = "High"
        elif safety_breach_date:
            risk = "Medium"
        else:
            risk = "Low"

        if risk in ("Critical", "High"):
            products_at_risk += 1

        # Exposed revenue avoids double counting: only finished-product unfulfilled revenue + late order exposure (never component + product)
        unit_price = float(item["selling_price"])
        unit_margin = unit_price - float(item["unit_cost"])
        exposed_rev = round(total_unf_no * unit_price, 2)
        saved_rev = round(max(0.0, total_unf_no - total_unf_act) * unit_price, 2)
        realized_loss = round(total_unf_no * unit_margin, 2)
        total_exposed_rev += exposed_rev
        total_saved_rev += saved_rev
        total_realized_loss += realized_loss

        product_runways.append(
            ProductRunway(
                sku=p_sku,
                name=item["name"],
                warehouse_code=wh_code,
                warehouse_name=wh["name"],
                unit=item["unit"],
                current_stock=round(opening_day0, 2),
                safety_stock=round(no_rows[0]["safety_stock"], 2) if no_rows else 0.0,
                avg_daily_demand=round(avg_dem, 2),
                days_of_stock=round(dos, 1),
                risk_level=risk,
                safety_breach_date=safety_breach_date,
                last_units_consumed_date=last_consumed_date,
                first_unfulfilled_demand_date=first_unf_no,
                no_stockout_label=None if first_unf_no else f"None projected through {horizon_end_str}",
                action_first_unfulfilled_date=first_unf_act,
                action_no_stockout_label=None if first_unf_act else f"None projected through {horizon_end_str}",
                total_unfulfilled_units=round(total_unf_no, 2),
                action_unfulfilled_units=round(total_unf_act, 2),
                exposed_revenue=exposed_rev,
                projected_saved_revenue=saved_rev,
                affected_orders=[o.order_ref for o in late_orders],
                dependent_components=sorted(list(no_action["prod_bom"].get(p_sku, {}).keys())),
                series=merged_series,
            )
        )

        # Weekly heatmap cells (7-day buckets)
        for w_idx in range(0, len(merged_series), 7):
            chunk = merged_series[w_idx : w_idx + 7]
            if not chunk:
                continue
            w_num = (w_idx // 7) + 1
            w_start = chunk[0].date
            min_stock = min(c.closing_stock for c in chunk)
            w_unf = sum(c.unfulfilled_demand for c in chunk)
            w_breaches = sum(1 for c in chunk if c.status in ("safety_breach", "shortage"))
            w_risk: RiskLevel = (
                "Critical" if w_unf >= 20 else ("High" if w_unf > 0 else ("Medium" if w_breaches > 0 else "Low"))
            )
            weekly_heatmap.append(
                {
                    "sku": p_sku,
                    "product_name": item["name"],
                    "warehouse_code": wh_code,
                    "week_label": f"W{w_num} ({_fmt_short(w_start)})",
                    "week_start": w_start,
                    "min_closing_stock": round(min_stock, 1),
                    "unfulfilled_units": round(w_unf, 1),
                    "safety_breaches": w_breaches,
                    "risk_level": w_risk,
                }
            )

    # Build Component Shortages & MILP Decision Options
    component_shortages: list[ComponentShortage] = []
    for (wh_code, c_sku), c_rows in sorted(no_action["comp_series"].items()):
        unf_days = [r for r in c_rows if r["unfulfilled_demand"] > 0]
        if not unf_days:
            continue
        first_short_date = unf_days[0]["date"]
        # Last units consumed before first shortage
        last_pos_days = [r["date"] for r in c_rows if r["fulfilled_demand"] > 0 and r["date"] < first_short_date]
        last_consumed = last_pos_days[-1] if last_pos_days else None
        shortfall_qty = round(sum(r["unfulfilled_demand"] for r in unf_days), 2)

        # Affected products using this component at this warehouse
        aff_prods = sorted(
            [
                p_sku
                for p_sku, bom in no_action["prod_bom"].items()
                if c_sku in bom and (wh_code, p_sku) in no_action["prod_series"]
            ]
        )
        aff_orders = [
            o.order_ref
            for o in order_exposures
            if o.warehouse_code == wh_code and o.sku in aff_prods and o.days_late_no_action > 0
        ]
        # Explaining suppliers
        sup_links = [si for si in supplier_items if si["sku"] == c_sku]
        active_sups = [si["supplier_code"] for si in sup_links if si["qualification_status"] == "active"]
        single_source = len(active_sups) <= 1

        days_to_short = (_d(first_short_date) - h_start).days
        c_risk: RiskLevel = "Critical" if days_to_short <= 14 or shortfall_qty >= 30 else "High"
        shortage_key = f"{wh_code}:{c_sku}:{first_short_date}"

        options = []
        if include_options:
            options = build_shortage_options(
                shortage_key=shortage_key,
                component_sku=c_sku,
                component_item=items[c_sku],
                target_warehouse=wh_code,
                first_shortage_date=first_short_date,
                horizon_start=scenario.horizon_start,
                shortfall_qty=shortfall_qty,
                affected_products=aff_prods,
                affected_orders=aff_orders,
                explaining_suppliers=active_sups,
                events=scenario.events,
                inventory_init=inventory_init,
                supplier_items=supplier_items,
                suppliers=suppliers,
                routes=routes,
                items=items,
                orders=order_exposures,
                pref_weights=pref_weights,
            )

        component_shortages.append(
            ComponentShortage(
                shortage_key=shortage_key,
                component_sku=c_sku,
                component_name=items[c_sku]["name"],
                warehouse_code=wh_code,
                warehouse_name=warehouses[wh_code]["name"],
                last_units_consumed_date=last_consumed,
                first_shortage_date=first_short_date,
                shortfall_qty=shortfall_qty,
                risk_level=c_risk,
                single_point_of_failure=single_source,
                affected_products=aff_prods,
                affected_orders=aff_orders,
                explaining_suppliers=active_sups,
                options=options,
            )
        )

    # Emissions baseline (sea/road inbound deliveries) scaled by demand & delayed-shipment rerouting
    base_co2 = 0.0
    si_map = {(si["supplier_code"], si["sku"]): si for si in supplier_items}
    for sh in inbound:
        si = si_map.get((sh["supplier_code"], sh["sku"]))
        factor = float(si["co2_kg_per_unit_sea"]) if si else 3.0
        base_co2 += float(sh["qty"]) * factor
    delayed_qty_total = sum(float(ds.get("delayed_qty", 0.0)) for ds in no_action["delayed_shipments"])
    base_co2 = base_co2 * max(0.5, scenario.demand_multiplier) + delayed_qty_total * 1.4

    # Build Network Graph (disrupted suppliers -> components -> subassemblies -> products -> orders)
    disrupted_sups = {
        ev.affected_code for ev in scenario.events if ev.affected_type == "supplier"
    }
    short_comps = {cs.component_sku for cs in component_shortages}
    risk_prods = {pr.sku for pr in product_runways if pr.risk_level in ("Critical", "High")}
    exposed_ord_refs = {o.order_ref for o in order_exposures if o.days_late_no_action > 0}

    nodes = []
    edges = []
    for code, sup in suppliers.items():
        nodes.append(
            {
                "id": code,
                "label": sup["name"],
                "type": "supplier",
                "status": "disrupted" if code in disrupted_sups else sup["status"],
                "city": sup["city"],
                "lat": sup["lat"],
                "lng": sup["lng"],
            }
        )
    for si in supplier_items:
        edges.append(
            {
                "from": si["supplier_code"],
                "to": si["sku"],
                "label": si["qualification_status"],
                "affected": si["supplier_code"] in disrupted_sups and si["sku"] in short_comps,
            }
        )
    for sku, item in items.items():
        nodes.append(
            {
                "id": sku,
                "label": item["name"],
                "type": item["item_type"],
                "status": "shortage" if (sku in short_comps or sku in risk_prods) else "healthy",
            }
        )
    for parent, children in bom_map.items():
        for child, qty in children:
            edges.append(
                {
                    "from": child,
                    "to": parent,
                    "label": f"{qty:g}x",
                    "affected": child in short_comps or parent in risk_prods,
                }
            )
    for o in order_exposures:
        nodes.append(
            {
                "id": o.order_ref,
                "label": f"{o.order_ref} ({o.customer_name})",
                "type": "order",
                "status": "late" if o.order_ref in exposed_ord_refs else "on_time",
            }
        )
        edges.append(
            {
                "from": o.sku,
                "to": o.order_ref,
                "label": f"{o.qty:g}u",
                "affected": o.order_ref in exposed_ord_refs,
            }
        )

    # Gantt Timeline (events + delayed shipments + mitigation windows)
    gantt_timeline = []
    for ev in scenario.events:
        es, ee = _event_window(ev)
        gantt_timeline.append(
            {
                "id": ev.id,
                "label": ev.title,
                "kind": "disruption",
                "start": es.isoformat(),
                "end": ee.isoformat(),
                "target": ev.affected_code,
                "detail": "0% shutdown" if ev.capacity_pct == 0 else f"{ev.capacity_pct:.0f}% capacity",
            }
        )
    for ds in no_action["delayed_shipments"]:
        gantt_timeline.append(
            {
                "id": ds["delivery_ref"],
                "label": f"{ds['delivery_ref']} ({ds['sku']})",
                "kind": "delayed_delivery",
                "start": ds["original_date"],
                "end": ds["revised_date"],
                "target": ds["supplier_code"],
                "detail": f"{ds['delayed_qty']:g}u delayed to {_fmt_short(ds['revised_date'])}",
            }
        )
    for act in approved_actions:
        if act["status"] == "approved":
            gantt_timeline.append(
                {
                    "id": act["id"],
                    "label": f"Approved: {act['option_label']}",
                    "kind": "mitigation",
                    "start": scenario.horizon_start,
                    "end": act.get("computed_delivery_date") or scenario.horizon_start,
                    "target": act["target_warehouse"],
                    "detail": f"{act['qty']:g}u via {act['transport_mode']}",
                }
            )

    # Supplier health panel & warehouse coordinates
    served_by_sup: dict[str, set[str]] = defaultdict(set)
    wh_by_sku: dict[str, set[str]] = defaultdict(set)
    for (wh_k, sku_k) in inventory_init.keys():
        wh_by_sku[sku_k].add(wh_k)
    for (wh_k, sku_k) in demand_baselines.keys():
        wh_by_sku[sku_k].add(wh_k)
    for si in supplier_items:
        sc = str(si.get("supplier_code") or "")
        if sc:
            served_by_sup[sc].update(wh_by_sku.get(str(si.get("sku") or ""), set()))
    for ib in inbound:
        sc = str(ib.get("supplier_code") or "")
        wh_k = str(ib.get("warehouse_code") or "")
        if sc and wh_k:
            served_by_sup[sc].add(wh_k)

    warehouses_out: list[dict[str, Any]] = []
    for wc, wh in warehouses.items():
        geo = resolve_location_coords(
            name=str(wh.get("name") or wc),
            code=wc,
            city=str(wh.get("city") or ""),
            country=str(wh.get("country") or ""),
            lat=wh.get("lat"),
            lng=wh.get("lng"),
        )
        wh_runways = [r for r in product_runways if r.warehouse_code == wc]
        warehouses_out.append({
            "code": wc,
            "name": str(wh.get("name") or wc),
            "city": geo["city"],
            "country": geo["country"],
            "lat": geo["lat"],
            "lng": geo["lng"],
            "coordinate_source": wh.get("coordinate_source") or geo["coordinate_source"],
            "sku_count": len(wh_runways),
            "total_stock": round(sum(r.current_stock for r in wh_runways), 2),
        })

    supplier_health = []
    for code, sup in suppliers.items():
        disrupted = code in disrupted_sups
        active_ev = next((ev for ev in scenario.events if ev.affected_code == code), None)
        eff_cap = active_ev.capacity_pct if active_ev else (100.0 if sup["status"] == "active" else 0.0)
        resilience = round(
            100.0
            * (
                0.35 * sup["otd_score"]
                + 0.25 * sup["quality_score"]
                + 0.20 * sup["capacity_headroom"]
                + 0.20 * (0.45 if code in ("SUP-SHEN-MC",) else 0.85)
            ),
            1,
        )
        sup_served = sup.get("served_warehouses") or sorted(served_by_sup.get(code, set())) or list(warehouses.keys())
        sup_geo = resolve_location_coords(
            name=str(sup.get("name") or code),
            code=code,
            city=str(sup.get("city") or ""),
            country=str(sup.get("country") or ""),
            lat=sup.get("lat"),
            lng=sup.get("lng"),
        )
        supplier_health.append(
            {
                "code": code,
                "name": sup["name"],
                "city": sup_geo["city"],
                "country": sup_geo["country"],
                "lat": sup_geo["lat"],
                "lng": sup_geo["lng"],
                "coordinate_source": sup.get("coordinate_source") or sup_geo["coordinate_source"],
                "served_warehouses": sup_served,
                "status": "disrupted" if disrupted else sup["status"],
                "effective_capacity_pct": eff_cap,
                "otd_score": sup["otd_score"],
                "quality_score": sup["quality_score"],
                "cost_score": sup["cost_score"],
                "capacity_headroom": sup["capacity_headroom"],
                "lead_time_days": sup["lead_time_days"],
                "resilience_score": resilience,
            }
        )

    # Workspace progressive stage & missing-input flags
    if not inventory_init and not demand_baselines:
        workspace_stage = "empty"
    elif len(orders) == 0:
        workspace_stage = "coverage_only"
    else:
        workspace_stage = "populated"

    needs_prices = bool(product_runways) and any(
        float(items[r.sku]["selling_price"]) <= 0.0 for r in product_runways if r.sku in items
    )
    needs_order_dates = len(orders) == 0

    # Dynamic briefing headline (derived purely from computed shortages & runways!)
    if workspace_stage == "empty":
        briefing_headline = "Start with your stock."
        briefing_subtext = "Enter SKU stock, start-of-day date, and daily demand to calculate days of coverage and your first unmet-demand date."
        briefing_evidence = {}
    elif component_shortages:
        primary = sorted(component_shortages, key=lambda c: c.first_shortage_date)[0]
        wh_short_name = "Pune assembly line" if primary.warehouse_code == "WH-PUNE" else primary.warehouse_name
        comp_label = primary.component_name.lower()
        if "motor controller" in comp_label:
            comp_label = "motor controllers"
        briefing_headline = (
            f"The {wh_short_name} runs short of {comp_label} on {_fmt_short(primary.first_shortage_date)}."
        )
        briefing_subtext = (
            f"{primary.shortfall_qty:g} units short across {len(primary.affected_products)} dependent products "
            f"({', '.join(primary.affected_products)}) and {len(primary.affected_orders)} customer orders."
        )
        briefing_evidence = {
            "shortage_key": primary.shortage_key,
            "component_sku": primary.component_sku,
            "warehouse_code": primary.warehouse_code,
            "first_shortage_date": primary.first_shortage_date,
            "last_units_consumed_date": primary.last_units_consumed_date,
            "shortfall_qty": primary.shortfall_qty,
            "affected_products": primary.affected_products,
            "affected_orders": primary.affected_orders,
            "explaining_suppliers": primary.explaining_suppliers,
        }
    elif any(r.first_unfulfilled_demand_date for r in product_runways):
        first_rw = sorted(
            [r for r in product_runways if r.first_unfulfilled_demand_date],
            key=lambda x: x.first_unfulfilled_demand_date or "9999-12-31",
        )[0]
        briefing_headline = (
            f"{first_rw.sku} ({first_rw.warehouse_code}) has {first_rw.days_of_stock:g} days of coverage; "
            f"first unmet demand on {_fmt_short(first_rw.first_unfulfilled_demand_date or '')}."
        )
        briefing_subtext = (
            f"{first_rw.total_unfulfilled_units:g} unfulfilled units through {_fmt_short(horizon_end_str)}."
            + (" Add customer orders to map order-level delivery risk." if needs_order_dates else "")
        )
        briefing_evidence = {"sku": first_rw.sku, "warehouse_code": first_rw.warehouse_code}
    else:
        briefing_headline = f"All lines remain stocked through {_fmt_short(horizon_end_str)}."
        briefing_subtext = "No component shortages or unfulfilled customer demand projected within the active horizon."
        briefing_evidence = {}

    # Procurement price-spike surcharge from active cost_multiplier events
    price_spike_surcharge = 0.0
    for ev in scenario.events:
        if ev.cost_multiplier > 1.0:
            sup_unit_total = sum(
                float(si["unit_cost"]) * float(ev.duration_days) * 4.0
                for si in supplier_items
                if ev.affected_type != "supplier" or si["supplier_code"] == ev.affected_code
            )
            if sup_unit_total <= 0:
                sup_unit_total = float(ev.duration_days) * 50000.0
            price_spike_surcharge += sup_unit_total * (ev.cost_multiplier - 1.0)

    exposed_orders_count = sum(1 for o in order_exposures if o.days_late_no_action > 0)
    inc_cost = round(no_action["action_incremental_cost"] + with_action["action_incremental_cost"] + price_spike_surcharge, 2)
    net_margin = round(total_saved_rev - total_realized_loss - inc_cost, 2)

    open_shortages_count = (
        len(component_shortages)
        if component_shortages
        else sum(1 for r in product_runways if r.total_unfulfilled_units > 0)
    )
    kpis = SimulationKPIs(
        currency=currency,
        horizon_days=scenario.horizon_days,
        revenue_at_risk=round(total_exposed_rev, 2),
        projected_revenue_saved=round(total_saved_rev, 2),
        realized_loss_no_action=round(total_realized_loss, 2),
        incremental_cost=inc_cost,
        net_margin_effect=net_margin,
        total_co2_kg_no_action=round(base_co2, 2),
        total_co2_kg_action=round(base_co2 + with_action["action_co2_delta"], 2),
        products_at_risk_count=products_at_risk,
        total_products_count=len(product_runways),
        open_shortages_count=open_shortages_count,
        exposed_orders_count=exposed_orders_count,
    )

    clean_sc_name = scenario.name
    if uploaded_snap and (clean_sc_name.startswith("Monday Briefing") or clean_sc_name == "Baseline Operations"):
        clean_sc_name = "Uploaded Dataset — Disruption Sandbox"

    scenario_out = scenario.model_copy(
        update={
            "name": clean_sc_name,
            "is_pinned": bool(pinned_snapshot),
            "pinned_dataset_version": pinned_version,
        }
    )

    return SimulationResult(
        workspace_stage=workspace_stage,
        is_demo_org=is_demo_org,
        needs_prices=needs_prices,
        needs_order_dates=needs_order_dates,
        is_pinned_snapshot=bool(pinned_snapshot),
        pinned_dataset_version=pinned_version,
        last_sync_at=last_sync_at,
        data_sources=data_sources,
        dataset_version=dataset_version,
        model_version=MODEL_VERSION,
        random_seed=RANDOM_SEED,
        scenario=scenario_out,
        horizon_label=f"{_fmt_short(scenario.horizon_start)} – {_fmt_short(horizon_end_str)} ({scenario.horizon_days}d)",
        briefing_headline=briefing_headline,
        briefing_subtext=briefing_subtext,
        briefing_evidence=briefing_evidence,
        overlapping_events_explanation=overlap_text,
        kpis=kpis,
        product_runways=product_runways,
        component_shortages=component_shortages,
        weekly_heatmap=weekly_heatmap,
        exposed_orders=order_exposures,
        network_graph={"nodes": nodes, "edges": edges},
        gantt_timeline=gantt_timeline,
        supplier_health=supplier_health,
        warehouses=warehouses_out,
        risk_thresholds=RISK_THRESHOLDS,
        active_decisions_applied=len([a for a in approved_actions if a["status"] == "approved"]),
    )
