from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from ..models import DecisionOption, ExplanationEvidence, OrderExposure, ScenarioEvent
from ..services.gemini_ai import polish_grounded_text

MANAGER_COST_THRESHOLD_INR = 100_000.0

# Illustrative published emission factor basis (DEFRA / GLEC Freight v3)
EMISSIONS_BASIS = (
    "Illustrative GLEC/DEFRA-aligned freight factors: road ~0.11 kg CO2e/t-km, "
    "sea ~0.016 kg CO2e/t-km, air ~0.68 kg CO2e/t-km (per-unit catalog factors)."
)


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _is_supplier_disrupted(supplier_code: str, events: list[ScenarioEvent], target_date: str) -> tuple[bool, float]:
    td = _d(target_date)
    cap = 100.0
    disrupted = False
    for ev in events:
        if ev.affected_type == "supplier" and ev.affected_code == supplier_code:
            es = _d(ev.start_date)
            ee = es + timedelta(days=ev.duration_days - 1)
            if es <= td <= ee or es <= td + timedelta(days=3):
                # Check overlap with sourcing window
                if es <= _d(target_date) + timedelta(days=5) and ee >= _d(target_date) - timedelta(days=5):
                    disrupted = True
                    cap = min(cap, ev.capacity_pct)
    return disrupted, cap


def _build_candidates(
    *,
    component_sku: str,
    component_item: dict[str, Any],
    target_warehouse: str,
    horizon_start: str,
    first_shortage_date: str,
    shortfall_qty: float,
    events: list[ScenarioEvent],
    inventory_init: dict[tuple[str, str], dict[str, float]],
    supplier_items: list[dict[str, Any]],
    suppliers: dict[str, dict[str, Any]],
    routes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Enumerate physically and contractually feasible sourcing/transfer channels."""
    candidates: list[dict[str, Any]] = []
    h_start = _d(horizon_start)
    short_d = _d(first_shortage_date)
    base_unit_cost = float(component_item["unit_cost"])

    # 1. Inter-warehouse transfers (surplus above safety stock)
    for (wh_code, sku), inv in inventory_init.items():
        if sku == component_sku and wh_code != target_warehouse:
            surplus = max(0.0, float(inv["on_hand_qty"]) - float(inv["safety_stock_qty"]))
            if surplus < 1.0:
                continue
            wh_routes = [r for r in routes if r["from_code"] == wh_code and r["to_code"] == target_warehouse]
            for rt in wh_routes:
                lt = int(rt["lead_time_days"])
                # Earliest decision execution: day 1 or day before shortage
                order_day = max(h_start, short_d - timedelta(days=max(1, lt)))
                arr_d = order_day + timedelta(days=lt)
                candidates.append(
                    {
                        "channel_id": f"XFER-{wh_code}-{rt['mode']}",
                        "action_type": "transfer",
                        "label": f"Transfer from {wh_code} ({rt['mode']})",
                        "supplier_code": None,
                        "supplier_name": None,
                        "source_warehouse": wh_code,
                        "transport_mode": rt["mode"],
                        "lot_size": 10,
                        "max_units": int(surplus),
                        "fixed_cost": 0.0,
                        "unit_inc_cost": float(rt["cost_per_unit"]),
                        "co2_per_unit": float(rt["co2_kg_per_unit"]),
                        "lead_time_days": lt,
                        "arrival_date": arr_d.isoformat(),
                        "qualification": "internal_transfer",
                    }
                )

    # 2. Supplier options (active non-disrupted OR qualified_inactive backups)
    for si in supplier_items:
        if si["sku"] != component_sku:
            continue
        if si["qualification_status"] == "disqualified":
            continue
        sup_code = si["supplier_code"]
        sup = suppliers.get(sup_code, {})
        disrupted, cap_pct = _is_supplier_disrupted(sup_code, events, first_shortage_date)
        if disrupted and cap_pct <= 0.0:
            continue  # Supplier shut down during outage window

        eff_weekly_cap = int(float(si["weekly_capacity"]) * (cap_pct / 100.0 if disrupted else 1.0))
        if eff_weekly_cap < int(si["lot_size"]):
            continue

        is_backup = si["qualification_status"] == "qualified_inactive"
        act_cost = float(si["activation_cost"]) if is_backup else 0.0

        # Standard route & Expedite route
        modes = [
            ("road" if sup.get("country") == "India" else "sea", int(si["lead_time_days"]), 1.0),
            ("air", int(si["expedite_lead_time_days"]), float(si["expedite_cost_multiplier"])),
        ]
        for mode, lt, mult in modes:
            unit_price = float(si["unit_cost"]) * mult
            # Incremental unit cost relative to baseline unit cost + freight estimate
            rt = next((r for r in routes if r["from_code"] == sup_code and r["to_code"] == target_warehouse and r["mode"] == mode), None)
            freight = float(rt["cost_per_unit"]) if rt else (850.0 if mode == "air" else 280.0)
            unit_inc_cost = max(0.0, unit_price - base_unit_cost) + freight
            co2 = (
                float(si["co2_kg_per_unit_air"])
                if mode == "air"
                else (float(si["co2_kg_per_unit_road"]) if mode == "road" else float(si["co2_kg_per_unit_sea"]))
            )
            order_day = max(h_start, short_d - timedelta(days=max(2, lt)))
            arr_d = order_day + timedelta(days=lt)
            action_t = "activate_backup" if is_backup else "expedite"
            label = (
                f"{'Activate ' if is_backup else 'Expedite '}{sup.get('name', sup_code)} ({mode})"
            )
            candidates.append(
                {
                    "channel_id": f"SUP-{sup_code}-{mode}",
                    "action_type": action_t,
                    "label": label,
                    "supplier_code": sup_code,
                    "supplier_name": sup.get("name", sup_code),
                    "source_warehouse": None,
                    "transport_mode": mode,
                    "lot_size": int(si["lot_size"]),
                    "max_units": eff_weekly_cap * 2,  # 2-week recovery capacity
                    "fixed_cost": act_cost,
                    "unit_inc_cost": round(unit_inc_cost, 2),
                    "co2_per_unit": round(co2, 2),
                    "lead_time_days": lt,
                    "arrival_date": arr_d.isoformat(),
                    "qualification": si["qualification_status"],
                }
            )

    return candidates


def _solve_milp_plan(
    candidates: list[dict[str, Any]],
    shortfall_qty: float,
    first_shortage_date: str,
    unit_margin_value: float,
    w_cost: float,
    w_late: float,
    w_co2: float,
) -> Optional[dict[str, Any]]:
    """
    Solve integer lot-count MILP:
      Variables:
        n_k (int >= 0): lots sourced via candidate k -> units = lot_size_k * n_k
        y_k (bin 0/1): whether candidate k is activated (pays fixed_cost)
        u_unmet (cont >= 0): unfulfilled units remaining
    """
    if not candidates or shortfall_qty <= 0:
        return None

    m = len(candidates)
    # Variables: [n_0..n_{m-1}, y_0..y_{m-1}, u_unmet]
    total_vars = 2 * m + 1
    integrality = np.array([1] * (2 * m) + [0], dtype=int)
    lb = np.zeros(total_vars, dtype=float)
    ub = np.zeros(total_vars, dtype=float)

    for k, c in enumerate(candidates):
        max_lots = max(0, int(c["max_units"] // c["lot_size"]))
        ub[k] = float(max_lots)
        ub[m + k] = 1.0
    ub[2 * m] = float(shortfall_qty)

    # Objective coefficients
    c_vec = np.zeros(total_vars, dtype=float)
    short_d = _d(first_shortage_date)
    for k, c in enumerate(candidates):
        lot = float(c["lot_size"])
        arr_delay_days = max(0, (_d(c["arrival_date"]) - short_d).days)
        # Delay penalty if candidate arrives after first_shortage_date
        delay_factor = arr_delay_days * 18.0
        c_vec[k] = (
            w_cost * (lot * float(c["unit_inc_cost"]))
            + w_late * (lot * delay_factor)
            + w_co2 * (lot * float(c["co2_per_unit"]) * 120.0)
        )
        c_vec[m + k] = w_cost * float(c["fixed_cost"])

    # Unmet demand penalty
    c_vec[2 * m] = w_late * 12000.0 + w_cost * unit_margin_value

    # Constraints:
    # 1. Supply + unmet >= shortfall_qty  =>  sum(lot_k * n_k) + u_unmet >= shortfall_qty
    rows_A = []
    rows_lb = []
    rows_ub = []

    row_dem = np.zeros(total_vars, dtype=float)
    for k, c in enumerate(candidates):
        row_dem[k] = float(c["lot_size"])
    row_dem[2 * m] = 1.0
    rows_A.append(row_dem)
    rows_lb.append(float(shortfall_qty))
    rows_ub.append(np.inf)

    # 2. Big-M linking: n_k <= max_lots_k * y_k  =>  n_k - max_lots_k * y_k <= 0
    for k, c in enumerate(candidates):
        max_lots = max(0, int(c["max_units"] // c["lot_size"]))
        row_link = np.zeros(total_vars, dtype=float)
        row_link[k] = 1.0
        row_link[m + k] = -float(max_lots)
        rows_A.append(row_link)
        rows_lb.append(-np.inf)
        rows_ub.append(0.0)

    A = np.vstack(rows_A)
    constraints = LinearConstraint(A, lb=rows_lb, ub=rows_ub)
    res = milp(c=c_vec, integrality=integrality, bounds=Bounds(lb, ub), constraints=constraints)
    if not res.success:
        return None

    x = res.x
    chosen: list[dict[str, Any]] = []
    total_qty = 0.0
    total_cost = 0.0
    total_co2 = 0.0
    latest_arr = first_shortage_date

    for k, c in enumerate(candidates):
        lots = int(round(x[k]))
        if lots > 0:
            qty = float(lots * int(c["lot_size"]))
            cost = float(c["fixed_cost"]) + qty * float(c["unit_inc_cost"])
            co2 = qty * float(c["co2_per_unit"])
            total_qty += qty
            total_cost += cost
            total_co2 += co2
            if c["arrival_date"] > latest_arr:
                latest_arr = c["arrival_date"]
            chosen.append({**c, "chosen_qty": qty, "chosen_lots": lots, "channel_cost": round(cost, 2), "channel_co2": round(co2, 2)})

    unmet = max(0.0, round(float(x[2 * m]), 2))
    if not chosen:
        return None

    # Primary channel (largest qty) drives editable fields in UI, while secondary details remain in evidence
    primary = max(chosen, key=lambda ch: ch["chosen_qty"])
    return {
        "chosen": chosen,
        "primary": primary,
        "total_qty": round(total_qty, 2),
        "unmet_qty": unmet,
        "total_cost": round(total_cost, 2),
        "total_co2": round(total_co2, 2),
        "delivery_date": primary["arrival_date"] if len(chosen) == 1 else latest_arr,
    }


def build_shortage_options(
    *,
    shortage_key: str,
    component_sku: str,
    component_item: dict[str, Any],
    target_warehouse: str,
    first_shortage_date: str,
    horizon_start: str,
    shortfall_qty: float,
    affected_products: list[str],
    affected_orders: list[str],
    explaining_suppliers: list[str],
    events: list[ScenarioEvent],
    inventory_init: dict[tuple[str, str], dict[str, float]],
    supplier_items: list[dict[str, Any]],
    suppliers: dict[str, dict[str, Any]],
    routes: list[dict[str, Any]],
    items: dict[str, dict[str, Any]],
    orders: list[OrderExposure],
    pref_weights: dict[str, float],
) -> list[DecisionOption]:
    candidates = _build_candidates(
        component_sku=component_sku,
        component_item=component_item,
        target_warehouse=target_warehouse,
        horizon_start=horizon_start,
        first_shortage_date=first_shortage_date,
        shortfall_qty=shortfall_qty,
        events=events,
        inventory_init=inventory_init,
        supplier_items=supplier_items,
        suppliers=suppliers,
        routes=routes,
    )

    # Margin at risk per component unit across affected finished products (never invent margin if prices are missing)
    margins = [
        float(items[p]["selling_price"]) - float(items[p]["unit_cost"])
        for p in affected_products
        if p in items and float(items[p]["selling_price"]) > 0
    ]
    prices_known = len(margins) > 0
    avg_margin = (sum(margins) / len(margins)) if prices_known else 0.0

    w_c = pref_weights.get("cost", 0.45)
    w_s = pref_weights.get("service", 0.40)
    w_e = pref_weights.get("co2", 0.15)

    objective_specs = [
        ("FASTEST", "Fastest Recovery", 0.08, 0.90, 0.02),
        ("CHEAPEST", "Cheapest Feasible", 0.85, 0.12, 0.03),
        ("BALANCED", "Balanced (Cost / Service / CO2e)", w_c, w_s, w_e),
    ]

    options: list[DecisionOption] = []
    seen_signatures: set[tuple[tuple[str, float], ...]] = set()

    for code, title, wc, ws, we in objective_specs:
        sol = _solve_milp_plan(
            candidates=candidates,
            shortfall_qty=shortfall_qty,
            first_shortage_date=first_shortage_date,
            unit_margin_value=avg_margin,
            w_cost=wc,
            w_late=ws,
            w_co2=we,
        )
        if not sol:
            continue
        sig = tuple(sorted((ch["channel_id"], ch["chosen_qty"]) for ch in sol["chosen"]))
        if sig in seen_signatures:
            # Don't invent duplicate options when only one distinct feasible plan exists!
            continue
        seen_signatures.add(sig)

        p = sol["primary"]
        recovered_units = max(0.0, shortfall_qty - sol["unmet_qty"])
        saved_margin = round(recovered_units * avg_margin - sol["total_cost"], 2)
        req_role = "manager" if sol["total_cost"] > MANAGER_COST_THRESHOLD_INR else "planner"

        constraints_quoted = [
            f"Shortfall: {shortfall_qty:g} units of {component_sku} at {target_warehouse} starting {first_shortage_date}",
            f"Lot constraint: {p['lot_size']} units/lot; max channel capacity {p['max_units']} units",
            f"Arrival: {sol['delivery_date']} via {p['transport_mode']} ({p['lead_time_days']}d lead time)",
            f"Authority threshold: {'Manager (> ₹1,00,000)' if req_role == 'manager' else 'Planner (≤ ₹1,00,000)'}",
        ]
        if len(sol["chosen"]) > 1:
            split_desc = " + ".join(f"{ch['chosen_qty']:g}u from {ch['label']}" for ch in sol["chosen"])
            constraints_quoted.append(f"Multi-source MILP split: {split_desc}")

        why_fallback = (
            f"Selected {p['label']} for {p['chosen_qty']:g} units (total plan {sol['total_qty']:g}u, "
            f"remaining unmet {sol['unmet_qty']:g}u). Delivers by {sol['delivery_date']} at ₹{sol['total_cost']:,.0f} "
            f"incremental cost and {sol['total_co2']:,.1f} kg CO2e"
            + (f", protecting ₹{max(0.0, saved_margin):,.0f} net margin." if prices_known else " (product prices missing — margin unresolved).")
        )
        why_text, _ = polish_grounded_text(
            "Explain in 1-2 plain sentences why this sourcing option is selected, quoting only computed numbers and constraints.",
            {
                "option": code,
                "channel": p["label"],
                "qty": p["chosen_qty"],
                "delivery_date": sol["delivery_date"],
                "cost_inr": sol["total_cost"],
                "co2_kg": sol["total_co2"],
                "late_units": sol["unmet_qty"],
                "constraints": constraints_quoted,
            },
            why_fallback,
        )

        options.append(
            DecisionOption(
                option_code=code,
                option_label=f"{title}: {p['label']}" if len(sol["chosen"]) == 1 else f"{title}: Split ({len(sol['chosen'])} sources)",
                action_type=p["action_type"],
                supplier_code=p["supplier_code"],
                supplier_name=p["supplier_name"],
                source_warehouse=p["source_warehouse"],
                target_warehouse=target_warehouse,
                sku=component_sku,
                qty=p["chosen_qty"],
                lot_size=int(p["lot_size"]),
                transport_mode=p["transport_mode"],
                expected_delivery_date=sol["delivery_date"],
                late_units=sol["unmet_qty"],
                incremental_cost=sol["total_cost"],
                margin_effect=saved_margin,
                co2_kg=sol["total_co2"],
                confidence="High" if sol["unmet_qty"] == 0 else "Medium",
                confidence_basis="Computed via SciPy MILP over verified stock, lead-time, and capacity constraints",
                required_role=req_role,
                objective_weights={"cost": round(wc, 2), "service": round(ws, 2), "co2": round(we, 2)},
                why_this=why_text,
                evidence=ExplanationEvidence(
                    shortage_key=shortage_key,
                    component_sku=component_sku,
                    warehouse_code=target_warehouse,
                    shortfall_qty=shortfall_qty,
                    constraints_quoted=constraints_quoted,
                    solver_method="scipy.optimize.milp (integer lot-size constrained)",
                    preference_influence=pref_weights,
                    emissions_basis=EMISSIONS_BASIS,
                    linked_records=[
                        {"type": "component", "id": component_sku},
                        *[{"type": "order", "id": oref} for oref in affected_orders],
                        *[{"type": "supplier", "id": sc} for sc in explaining_suppliers],
                    ],
                ),
                feasible=True,
            )
        )

    # Always include explicit Do-Nothing baseline
    no_act_loss = round(shortfall_qty * avg_margin, 2)
    options.append(
        DecisionOption(
            option_code="DO_NOTHING",
            option_label="Do Nothing (Accept Shortage)",
            action_type="do_nothing",
            supplier_code=None,
            supplier_name=None,
            source_warehouse=None,
            target_warehouse=target_warehouse,
            sku=component_sku,
            qty=0.0,
            lot_size=1,
            transport_mode="none",
            expected_delivery_date=None,
            late_units=shortfall_qty,
            incremental_cost=0.0,
            margin_effect=-no_act_loss,
            co2_kg=0.0,
            confidence="High",
            confidence_basis="Deterministic simulation baseline with zero mitigation actions",
            required_role="planner",
            objective_weights={"cost": 0.0, "service": 0.0, "co2": 0.0},
            why_this=f"Taking no action leaves {shortfall_qty:g} units unfulfilled from {first_shortage_date}, causing ₹{no_act_loss:,.0f} margin loss across {len(affected_orders)} customer orders.",
            evidence=ExplanationEvidence(
                shortage_key=shortage_key,
                component_sku=component_sku,
                warehouse_code=target_warehouse,
                shortfall_qty=shortfall_qty,
                constraints_quoted=[f"No-action shortfall: {shortfall_qty:g} units on {first_shortage_date}"],
                solver_method="baseline_simulation",
                preference_influence=pref_weights,
                emissions_basis=EMISSIONS_BASIS,
                linked_records=[{"type": "order", "id": oref} for oref in affected_orders],
            ),
            feasible=True,
        )
    )

    # Future Policy Recommendation (clearly separate from immediate operational actions)
    # SS = z * sqrt(LT * sigma_d^2 + d_bar^2 * sigma_LT^2), z=1.645 (95% service level)
    cur_ss = float(inventory_init.get((target_warehouse, component_sku), {}).get("safety_stock_qty", 0.0))
    d_bar = max(1.0, round(shortfall_qty / 3.0, 2))
    sigma_d = round(d_bar * 0.15, 2)
    lt_days = float(suppliers[explaining_suppliers[0]]["lead_time_days"]) if explaining_suppliers and explaining_suppliers[0] in suppliers else 5.0
    sigma_lt = 2.5
    rec_ss = math.ceil(1.645 * math.sqrt(lt_days * (sigma_d ** 2) + (d_bar ** 2) * (sigma_lt ** 2)))
    backup_si = next((si for si in supplier_items if si["sku"] == component_sku and si["qualification_status"] == "qualified_inactive"), None)
    if rec_ss > cur_ss:
        options.append(
            DecisionOption(
                option_code="POLICY_SAFETY_STOCK",
                option_label=f"Future Policy: Raise {component_sku} Safety Stock to {rec_ss}u",
                action_type="policy_safety_stock",
                is_policy_recommendation=True,
                supplier_code=backup_si["supplier_code"] if backup_si else None,
                supplier_name="Dual-source policy (80/20 split)" if backup_si else "Safety-buffer policy",
                source_warehouse=None,
                target_warehouse=target_warehouse,
                sku=component_sku,
                qty=float(rec_ss - cur_ss),
                lot_size=10,
                transport_mode="road",
                expected_delivery_date=None,
                late_units=0.0,
                incremental_cost=round((rec_ss - cur_ss) * float(component_item["unit_cost"]), 2),
                margin_effect=0.0,
                co2_kg=0.0,
                confidence="Medium",
                confidence_basis=f"95% service-level formula (z=1.645, d_bar={d_bar:g}/d, sigma_LT={sigma_lt:g}d)",
                required_role="manager",
                objective_weights={"cost": 0.5, "service": 0.5, "co2": 0.0},
                why_this=(
                    f"Future policy change (does not resolve today's outage): raising safety stock from {cur_ss:g}u to {rec_ss}u "
                    "absorbs up to 2.5 days of lead-time variance at 95% cycle service level."
                ),
                evidence=ExplanationEvidence(
                    shortage_key=shortage_key,
                    component_sku=component_sku,
                    warehouse_code=target_warehouse,
                    shortfall_qty=shortfall_qty,
                    constraints_quoted=[
                        f"Formula: SS = 1.645 * sqrt({lt_days:g} * {sigma_d:g}^2 + {d_bar:g}^2 * {sigma_lt:g}^2) = {rec_ss} units",
                        "Separate from immediate outage mitigation",
                    ],
                    solver_method="analytical_safety_stock_policy",
                    preference_influence=pref_weights,
                    emissions_basis="Inventory holding only; no immediate freight dispatch",
                    linked_records=[{"type": "component", "id": component_sku}],
                ),
                feasible=True,
            )
        )

    return options


def revalidate_modified_option(
    *,
    conn,
    org_id: str,
    horizon_start: str,
    sku: str,
    target_warehouse: str,
    action_type: str,
    supplier_code: Optional[str],
    source_warehouse: Optional[str],
    qty: float,
    transport_mode: str,
    events: list[ScenarioEvent],
) -> dict[str, Any]:
    """Server-side validation and repricing when a planner modifies supplier/qty/mode."""
    item = conn.execute("SELECT * FROM items WHERE org_id = ? AND sku = ?", (org_id, sku)).fetchone()
    if not item:
        raise ValueError(f"Unknown SKU: {sku}")

    base_cost = float(item["unit_cost"])
    h_start = _d(horizon_start)

    if action_type == "transfer":
        if not source_warehouse or source_warehouse == target_warehouse:
            raise ValueError("Transfer requires a valid source warehouse distinct from target warehouse.")
        inv = conn.execute(
            "SELECT * FROM inventory WHERE org_id = ? AND warehouse_code = ? AND sku = ?",
            (org_id, source_warehouse, sku),
        ).fetchone()
        avail_surplus = max(0.0, float(inv["on_hand_qty"]) - float(inv["safety_stock_qty"])) if inv else 0.0
        if qty > avail_surplus:
            raise ValueError(
                f"Requested transfer {qty:g}u exceeds transferable surplus above safety stock at {source_warehouse} ({avail_surplus:g}u)."
            )
        rt = conn.execute(
            "SELECT * FROM transport_routes WHERE org_id = ? AND from_code = ? AND to_code = ? AND mode = ?",
            (org_id, source_warehouse, target_warehouse, transport_mode),
        ).fetchone()
        if not rt:
            raise ValueError(f"No {transport_mode} transfer route from {source_warehouse} to {target_warehouse}.")
        lt = int(rt["lead_time_days"])
        arr_date = (h_start + timedelta(days=lt + 1)).isoformat()
        inc_cost = round(qty * float(rt["cost_per_unit"]), 2)
        co2_kg = round(qty * float(rt["co2_kg_per_unit"]), 2)
    else:
        if not supplier_code:
            raise ValueError("Supplier sourcing action requires a supplier_code.")
        si = conn.execute(
            "SELECT * FROM supplier_items WHERE org_id = ? AND supplier_code = ? AND sku = ?",
            (org_id, supplier_code, sku),
        ).fetchone()
        if not si:
            raise ValueError(f"Supplier {supplier_code} does not supply {sku}.")
        if si["qualification_status"] == "disqualified":
            raise ValueError(f"Supplier {supplier_code} is disqualified for {sku}.")
        disrupted, cap_pct = _is_supplier_disrupted(supplier_code, events, horizon_start)
        if disrupted and cap_pct <= 0.0:
            raise ValueError(f"Supplier {supplier_code} is at 0% capacity under active scenario events.")
        max_cap = float(si["weekly_capacity"]) * 2.0 * (cap_pct / 100.0 if disrupted else 1.0)
        if qty > max_cap:
            raise ValueError(f"Requested quantity {qty:g}u exceeds 2-week capacity ({max_cap:g}u) at {supplier_code}.")
        lot_size = int(si["lot_size"])
        if qty > 0 and int(qty) % lot_size != 0:
            raise ValueError(f"Quantity {qty:g} must be a whole multiple of supplier lot size ({lot_size}u).")

        is_air = transport_mode == "air"
        lt = int(si["expedite_lead_time_days"]) if is_air else int(si["lead_time_days"])
        mult = float(si["expedite_cost_multiplier"]) if is_air else 1.0
        act_cost = float(si["activation_cost"]) if si["qualification_status"] == "qualified_inactive" else 0.0
        freight = 860.0 if is_air else 280.0
        unit_inc = max(0.0, float(si["unit_cost"]) * mult - base_cost) + freight
        inc_cost = round(act_cost + qty * unit_inc, 2)
        co2_factor = float(si["co2_kg_per_unit_air"]) if is_air else float(si["co2_kg_per_unit_road"])
        co2_kg = round(qty * co2_factor, 2)
        arr_date = (h_start + timedelta(days=lt + 2)).isoformat()

    req_role = "manager" if inc_cost > MANAGER_COST_THRESHOLD_INR else "planner"
    prod_margins = [
        float(r["selling_price"]) - float(r["unit_cost"])
        for r in conn.execute(
            "SELECT selling_price, unit_cost FROM items WHERE org_id = ? AND item_type = 'finished_product' AND selling_price > 0",
            (org_id,),
        ).fetchall()
    ]
    avg_m = (sum(prod_margins) / len(prod_margins)) if prod_margins else 0.0
    margin_effect = round(qty * avg_m - inc_cost, 2) if prod_margins else round(-inc_cost, 2)
    return {
        "computed_cost": inc_cost,
        "computed_margin_effect": margin_effect,
        "computed_co2_kg": co2_kg,
        "computed_delivery_date": arr_date,
        "required_role": req_role,
    }
