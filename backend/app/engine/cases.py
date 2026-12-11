from __future__ import annotations

import json
import math
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from ..models import BusinessProfileSchema, ScenarioEvent, ScenarioInput, UserOut
from ..services.gemini_ai import extract_problem_json_with_gemini, polish_grounded_text
from .nlp_multilingual import (
    CATEGORY_SYNONYMS,
    extract_problem_deterministic,
    format_business_summary_line,
    fuzzy_token_score,
    parse_inline_numbers,
)
from .playbooks import (
    _format_understood_problem,
    _loc_text,
    build_provisional_or_estimated_brief,
    build_workspace_analytics_or_advisor_brief,
    get_playbook_guidance,
)
from .file_analyzer import answer_question_from_uploaded_file, get_latest_uploaded_file_analysis
from .forecast import forecast_demand, supplier_resilience_analytics
from .simulator import simulate_scenario

EVENT_DEFAULT_DAYS = {
    "fire": 14,
    "factory_fire": 14,
    "shutdown": 14,
    "labour_strike": 7,
    "strike": 7,
    "flood": 10,
    "port_closure": 9,
    "transport_strike": 5,
    "price_spike": 15,
    "demand_surge": 10,
    "quality_defect": 7,
    "late_delivery": 5,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_business_profile(row) -> dict[str, Any]:
    traits = json.loads(row["item_traits_json"] or "{}")
    prof = BusinessProfileSchema(
        id=row["id"],
        name=row["name"],
        businessType=row["business_type"],  # type: ignore[arg-type]
        sector=row["sector"] or "general supply",
        scale=row["scale"] or "small",  # type: ignore[arg-type]
        city_region=row["city_region"] or None,
        typical_items=json.loads(row["typical_items_json"] or "[]"),
        perishable=bool(traits.get("perishable", False)),
        seasonal=bool(traits.get("seasonal", False)),
        regulated=bool(traits.get("regulated", False)),
        made_from_components=bool(traits.get("made_from_components", False)),
        summary_line=row["summary_line"] or "",
        is_default=bool(row["is_default"]),
        is_user_edited=bool(row["is_user_edited"]),
    ).model_dump()
    if not prof["summary_line"]:
        prof["summary_line"] = format_business_summary_line(prof)
    return prof


def get_workspace_business_profile(
    conn,
    org_id: str,
    business_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    if business_id:
        row = conn.execute(
            "SELECT * FROM business_profiles WHERE org_id = ? AND id = ?",
            (org_id, business_id),
        ).fetchone()
        if row:
            return _row_to_business_profile(row)
    row = conn.execute(
        "SELECT * FROM business_profiles WHERE org_id = ? ORDER BY is_default DESC, updated_at DESC LIMIT 1",
        (org_id,),
    ).fetchone()
    return _row_to_business_profile(row) if row else None


def save_workspace_business_profile(
    conn,
    org_id: str,
    profile_data: dict[str, Any],
    *,
    is_default: bool = True,
    is_user_edited: bool = False,
) -> dict[str, Any]:
    validated = BusinessProfileSchema(**profile_data).model_dump()
    validated["summary_line"] = validated.get("summary_line") or format_business_summary_line(validated)
    now = _now()
    pid = validated.get("id") or f"{org_id}-BIZ-{uuid.uuid4().hex[:6].upper()}"
    if is_default:
        conn.execute("UPDATE business_profiles SET is_default = 0 WHERE org_id = ?", (org_id,))
    traits = {
        "perishable": bool(validated.get("perishable")),
        "seasonal": bool(validated.get("seasonal")),
        "regulated": bool(validated.get("regulated")),
        "made_from_components": bool(validated.get("made_from_components")),
    }
    conn.execute(
        """
        INSERT INTO business_profiles (
            id, org_id, name, business_type, sector, scale, city_region,
            typical_items_json, item_traits_json, summary_line,
            is_default, is_user_edited, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            business_type = excluded.business_type,
            sector = excluded.sector,
            scale = excluded.scale,
            city_region = excluded.city_region,
            typical_items_json = excluded.typical_items_json,
            item_traits_json = excluded.item_traits_json,
            summary_line = excluded.summary_line,
            is_default = excluded.is_default,
            is_user_edited = excluded.is_user_edited,
            updated_at = excluded.updated_at
        """,
        (
            pid,
            org_id,
            validated["name"],
            validated["businessType"],
            validated["sector"],
            validated["scale"],
            validated.get("city_region") or "",
            json.dumps(validated.get("typical_items") or []),
            json.dumps(traits),
            validated["summary_line"],
            1 if is_default else 0,
            1 if is_user_edited else 0,
            now,
            now,
        ),
    )
    validated["id"] = pid
    validated["is_default"] = is_default
    validated["is_user_edited"] = is_user_edited
    return validated


def parse_problem_text(
    text: str,
    tz_name: str = "Asia/Kolkata",
    workspace_context: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Classify problem, detect language, infer business profile & extract validated entities."""
    ai_parsed = extract_problem_json_with_gemini(text, workspace_context=workspace_context)
    saved_profile = (workspace_context or {}).get("business_profile")
    ws_items = (workspace_context or {}).get("items")
    return extract_problem_deterministic(
        text,
        tz_name=tz_name,
        saved_profile=saved_profile,
        workspace_items=ws_items,
        ai_parsed=ai_parsed,
    )


def _collect_bom_ancestors(bom_edges: list[dict[str, Any]], start_skus: list[str]) -> list[str]:
    """Traverse BOM edges upward from components to dependent subassemblies and finished products."""
    affected = set(start_skus)
    frontier = list(start_skus)
    while frontier:
        cur = frontier.pop(0)
        for edge in bom_edges:
            if edge["child_sku"] == cur and edge["parent_sku"] not in affected:
                affected.add(edge["parent_sku"])
                frontier.append(edge["parent_sku"])
    return list(affected)


def _select_authorized_records(
    conn,
    org_id: str,
    parsed: dict[str, Any],
    assumptions: dict[str, Any],
) -> dict[str, Any]:
    """Smartly match suppliers, components, BOM dependents, inventory, and orders in org scope."""
    org = conn.execute("SELECT * FROM organizations WHERE id = ?", (org_id,)).fetchone()
    tz_name = org["timezone"] if org else "Asia/Kolkata"
    fresh_min = int(org["freshness_threshold_minutes"]) if org else 60
    dataset_version = org["dataset_version"] if org else "v0"

    items = [dict(r) for r in conn.execute("SELECT * FROM items WHERE org_id = ?", (org_id,)).fetchall()]
    suppliers = [dict(r) for r in conn.execute("SELECT * FROM suppliers WHERE org_id = ?", (org_id,)).fetchall()]
    supplier_items = [dict(r) for r in conn.execute("SELECT * FROM supplier_items WHERE org_id = ?", (org_id,)).fetchall()]
    bom_edges = [dict(r) for r in conn.execute("SELECT * FROM bom_edges WHERE org_id = ?", (org_id,)).fetchall()]
    warehouses = [dict(r) for r in conn.execute("SELECT * FROM warehouses WHERE org_id = ?", (org_id,)).fetchall()]
    orders = [dict(r) for r in conn.execute("SELECT * FROM customer_orders WHERE org_id = ?", (org_id,)).fetchall()]
    data_sources = [dict(r) for r in conn.execute("SELECT * FROM data_sources WHERE org_id = ?", (org_id,)).fetchall()]

    item_scores: dict[str, dict[str, Any]] = {}
    sup_scores: dict[str, dict[str, Any]] = {}

    explicit_sku_set = {s.upper() for s in parsed.get("explicit_skus", [])}
    tokens = parsed.get("query_tokens", [])
    item_words = parsed.get("item_words", [])
    hint_tokens = re.findall(r"[a-zA-Z0-9\-]{2,}", (parsed.get("supplier_hint") or "").lower())
    all_sup_tokens = list(dict.fromkeys(hint_tokens + tokens))

    sel_cand = assumptions.get("selected_candidate")
    sel_sku = assumptions.get("selected_sku") or (sel_cand if sel_cand and sel_cand in {i["sku"] for i in items} else None)
    sel_sup = assumptions.get("selected_supplier") or (sel_cand if sel_cand and sel_cand in {s["code"] for s in suppliers} else None)

    for it in items:
        sku = it["sku"]
        hay = f"{it['sku']} {it['name']} {it['item_type']}".lower()
        score = 0.0
        reasons: list[str] = []

        if sel_sku and sku == sel_sku:
            score = 10.0
            reasons.append("Selected by planner")
        elif sku.upper() in explicit_sku_set:
            score = 9.0
            reasons.append("Exact SKU match")
        else:
            for iw in item_words:
                for syn_kw, wt in CATEGORY_SYNONYMS.get(iw, [(iw, 1.0)]):
                    matched_kw = (
                        bool(re.search(rf"(?<![a-z0-9]){re.escape(syn_kw)}", hay))
                        if syn_kw.endswith("-")
                        else (
                            bool(re.search(rf"(?<![a-z0-9]){re.escape(syn_kw)}(?![a-z0-9])", hay))
                            if len(syn_kw) <= 3
                            else (syn_kw in hay)
                        )
                    )
                    if matched_kw:
                        pts = 2.2 * wt
                        if it["item_type"] == "component":
                            pts += 0.35
                        if pts > score:
                            score = pts
                        reasons.append(f"Category match: {iw} → {syn_kw}")
            for tk in tokens:
                if tk in CATEGORY_SYNONYMS:
                    continue
                fr = fuzzy_token_score(tk, hay)
                if fr >= 0.78:
                    pts = fr * 1.6
                    if pts > score:
                        score = pts
                    reasons.append(f"Name/SKU similarity ({fr:.2f}) on '{tk}'")

        for cp in parsed.get("candidate_proposals", []):
            if cp.get("kind") == "item" and cp.get("code") == sku.upper():
                score = max(score, 2.1)
                reasons.append(cp.get("reason") or "AI ranked candidate")

        if score >= 1.1:
            item_scores[sku] = {"item": it, "score": score, "reasons": list(dict.fromkeys(reasons))}

    for sup in suppliers:
        code = sup["code"]
        hay = f"{sup['code']} {sup['name']} {sup['city']} {sup['country']}".lower()
        score = 0.0
        reasons = []
        if sel_sup and code == sel_sup:
            score = 10.0
            reasons.append("Selected supplier")
        elif code.upper() in explicit_sku_set:
            score = 9.0
            reasons.append("Exact supplier code")
        else:
            for tk in all_sup_tokens:
                fr = fuzzy_token_score(tk, hay)
                if fr >= 0.78:
                    pts = fr * 2.0 + (0.15 if sup["status"] == "active" else 0.0)
                    if pts > score:
                        score = pts
                    reasons.append(f"Matched supplier token '{tk}' ({fr:.2f})")
            for cp in parsed.get("candidate_proposals", []):
                if cp.get("kind") == "supplier" and cp.get("code") == code.upper():
                    score = max(score, 2.0)
                    reasons.append(cp.get("reason") or "AI matched supplier")
        if score >= 1.45:
            sup_scores[code] = {"supplier": sup, "score": score, "reasons": list(dict.fromkeys(reasons))}

    ranked_items = sorted(item_scores.values(), key=lambda x: x["score"], reverse=True)
    ranked_sups = sorted(sup_scores.values(), key=lambda x: x["score"], reverse=True)

    matched_suppliers: list[dict[str, Any]] = [r["supplier"] for r in ranked_sups]
    matched_skus: list[str] = [r["item"]["sku"] for r in ranked_items]

    if matched_skus and not matched_suppliers:
        top_sc = ranked_items[0]["score"]
        primary_skus = [r["item"]["sku"] for r in ranked_items if (top_sc - r["score"]) <= 0.30] or [matched_skus[0]]
        sup_codes = {
            si["supplier_code"]
            for si in supplier_items
            if si["sku"] in primary_skus and si["qualification_status"] == "active"
        } or {si["supplier_code"] for si in supplier_items if si["sku"] in primary_skus}
        matched_suppliers = [s for s in suppliers if s["code"] in sup_codes]
        matched_skus = primary_skus
    elif matched_suppliers and not matched_skus:
        top_sup_code = matched_suppliers[0]["code"]
        sup_skus = [si["sku"] for si in supplier_items if si["supplier_code"] == top_sup_code]
        matched_skus = sup_skus
        ranked_items = [
            {"item": it, "score": 2.0, "reasons": [f"Supplied by {matched_suppliers[0]['name']}"]}
            for it in items if it["sku"] in sup_skus
        ]

    ambiguous_candidates: list[dict[str, Any]] = []
    if not sel_cand and not sel_sku and not sel_sup and len(ranked_items) > 1:
        top_sc = ranked_items[0]["score"]
        close = [r for r in ranked_items if (top_sc - r["score"]) <= 0.12]
        if len(close) > 1:
            for r in close[:5]:
                sku = r["item"]["sku"]
                sups_for_sku = [
                    next((s["name"] for s in suppliers if s["code"] == si["supplier_code"]), si["supplier_code"])
                    for si in supplier_items if si["sku"] == sku and si["qualification_status"] == "active"
                ]
                ambiguous_candidates.append({
                    "value": sku,
                    "label": f"{r['item']['name']} ({sku})" + (f" · Supplier: {', '.join(sups_for_sku)}" if sups_for_sku else ""),
                    "reason": "; ".join(r["reasons"][:2]),
                })

    matched_sku: Optional[str] = matched_skus[0] if matched_skus else None
    matched_item = next((it for it in items if it["sku"] == matched_sku), None) if matched_sku else None

    matching_orders: list[dict[str, Any]] = []
    if assumptions.get("selected_order_ref"):
        matching_orders = [o for o in orders if o["order_ref"] == assumptions["selected_order_ref"]]
    elif parsed["explicit_orders"]:
        exp_set = {x.upper() for x in parsed["explicit_orders"]}
        matching_orders = [
            o for o in orders
            if o["order_ref"].upper() in exp_set or o["order_ref"].upper().removeprefix("ORD-") in exp_set
        ]

    matched_order = matching_orders[0] if len(matching_orders) == 1 else None
    if matched_order and not matched_sku:
        matched_sku = matched_order["sku"]
        matched_item = next((it for it in items if it["sku"] == matched_sku), None)
        if matched_sku and matched_sku not in matched_skus:
            matched_skus = [matched_sku]
        if parsed["requested_qty"] is None:
            parsed["requested_qty"] = float(matched_order["qty"])
        if not parsed["deadline_date"]:
            parsed["deadline_date"] = matched_order["due_date"]
            parsed["deadline_label"] = matched_order["due_date"]

    bom_affected_skus = _collect_bom_ancestors(bom_edges, matched_skus) if matched_skus else []
    if not matching_orders and bom_affected_skus:
        matching_orders = [o for o in orders if o["sku"] in bom_affected_skus]

    if (
        not matched_sku
        and len(items) == 1
        and parsed["problem_type"] in ("stock_coverage", "order_check")
        and not parsed.get("item_words")
    ):
        matched_sku = items[0]["sku"]
        matched_item = items[0]
        matched_skus = [matched_sku]
    elif (
        not matched_sku
        and len(items) == 1
        and parsed["problem_type"] in ("stock_coverage", "supplier_disruption", "late_delivery")
        and any(fuzzy_token_score(w, items[0]["name"] + " " + items[0]["sku"]) >= 0.6 or w in ("controller", "controllers") for w in parsed.get("query_tokens", []))
    ):
        matched_sku = items[0]["sku"]
        matched_item = items[0]
        matched_skus = [matched_sku]

    inv_rows: list[dict[str, Any]] = []
    inbound_rows: list[dict[str, Any]] = []
    query_skus = list(dict.fromkeys(matched_skus + bom_affected_skus))
    if query_skus:
        ph = ",".join("?" for _ in query_skus)
        inv_rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM inventory WHERE org_id = ? AND sku IN ({ph}) ORDER BY warehouse_code",
                (org_id, *query_skus),
            ).fetchall()
        ]
        inbound_rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM inbound_deliveries WHERE org_id = ? AND sku IN ({ph}) ORDER BY expected_date",
                (org_id, *query_skus),
            ).fetchall()
        ]

    route_rows = [dict(r) for r in conn.execute("SELECT * FROM transport_routes WHERE org_id = ?", (org_id,)).fetchall()]

    return {
        "org": dict(org) if org else {},
        "timezone": tz_name,
        "freshness_threshold_minutes": fresh_min,
        "dataset_version": dataset_version,
        "items": items,
        "suppliers": suppliers,
        "supplier_items": supplier_items,
        "matched_sku": matched_sku,
        "matched_item": matched_item,
        "matched_skus": matched_skus,
        "matched_suppliers": matched_suppliers,
        "ranked_items": ranked_items,
        "ranked_sups": ranked_sups,
        "ambiguous_candidates": ambiguous_candidates,
        "bom_affected_skus": bom_affected_skus,
        "warehouses": warehouses,
        "inventory": inv_rows,
        "inbound": inbound_rows,
        "routes": route_rows,
        "matching_orders": matching_orders,
        "available_orders": [
            {"ref": o["order_ref"], "sku": o["sku"], "qty": o["qty"], "due_date": o["due_date"]}
            for o in orders[:8]
        ],
        "data_sources": data_sources,
    }


def _evaluate_summary_query(
    *,
    conn,
    user: UserOut,
    parsed: dict[str, Any],
    business_profile: dict[str, Any],
    now_iso: str,
) -> dict[str, Any]:
    """Evaluate active scenario summary when user/Ask Relay asks for 'Summarize top shortage and exposure'."""
    lang = parsed.get("language", "en")
    sc_row = conn.execute(
        "SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)
    ).fetchone()
    if not sc_row:
        return build_provisional_or_estimated_brief(
            parsed=parsed,
            business_profile=business_profile,
            assumptions={},
            user_name=user.name,
            dataset_version="v0",
            authenticated=True,
        )

    sc = ScenarioInput(
        id=sc_row["id"],
        name=sc_row["name"],
        description=sc_row["description"],
        preset_type=sc_row["preset_type"],
        horizon_start=sc_row["horizon_start"],
        horizon_days=int(sc_row["horizon_days"]),
        events=[ScenarioEvent(**e) for e in json.loads(sc_row["events_json"])],
        demand_multiplier=float(sc_row["demand_multiplier"]),
        is_active=True,
        is_baseline=bool(sc_row["is_baseline"]),
    )
    sim = simulate_scenario(conn, user.org_id, sc, include_options=True)
    understood_profile_line = f"Understood: {business_profile.get('summary_line') or business_profile.get('businessType')}"

    if sim.component_shortages:
        top_s = sim.component_shortages[0]
        best_opt = next((o for o in top_s.options if o.option_code in ("BALANCED", "FASTEST", "CHEAPEST")), None)
        verdict_txt = (
            f"{sim.briefing_headline} {sim.briefing_subtext} "
            f"Revenue at risk: ₹{sim.kpis.revenue_at_risk:,.0f} across {sim.kpis.exposed_orders_count} exposed orders."
        )
        alternatives = [
            {
                "label": f"{o.option_code}: {o.option_label}",
                "status": "recommended" if best_opt and o.option_code == best_opt.option_code else ("infeasible" if o.option_code == "DO_NOTHING" else "feasible"),
                "detail": f"{o.qty:g}u · Arrives {o.expected_delivery_date or 'N/A'} · Late {o.late_units:g}u · Cost ₹{o.incremental_cost:,.0f} · {o.co2_kg:.1f} kg CO2e",
            }
            for o in top_s.options[:5]
        ]
        evidence = [
            {
                "label": f"{top_s.component_name} ({top_s.component_sku}) @ {top_s.warehouse_code}",
                "value": f"Short {top_s.shortfall_qty:g}u on {top_s.first_shortage_date}",
                "source": "simulation_engine",
                "source_type": "official_record",
                "observed_at": sim.last_sync_at or now_iso,
                "last_successful_sync": sim.last_sync_at or now_iso,
                "dataset_version": sim.dataset_version,
                "is_stale": any(ds.get("status") == "stale" for ds in sim.data_sources),
            }
        ]
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Active scenario shortage and revenue exposure summary",
            "matched_sku": top_s.component_sku,
            "affected_products": top_s.affected_products,
            "affected_orders": top_s.affected_orders,
            "verdict_status": "conditional" if best_opt and best_opt.late_units == 0 else "infeasible",
            "badge_label": "AT RISK",
            "verdict_text": verdict_txt,
            "bottleneck": f"{top_s.component_sku} short {top_s.shortfall_qty:g}u on {top_s.first_shortage_date} → {', '.join(top_s.affected_products[:3])} (₹{sim.kpis.revenue_at_risk:,.0f} at risk).",
            "statistics": [
                {"label": "Shortfall Qty", "value": f"{top_s.shortfall_qty:g} units", "note": f"Stock-out {top_s.first_shortage_date}"},
                {"label": "Revenue at Risk", "value": f"₹{sim.kpis.revenue_at_risk:,.0f}", "note": f"{sim.kpis.exposed_orders_count} exposed orders"},
                {"label": "Affected Products", "value": f"{len(top_s.affected_products)}", "note": ", ".join(top_s.affected_products[:2])},
                {"label": "Best Mitigation Cost", "value": f"₹{best_opt.incremental_cost:,.0f}" if best_opt else "N/A", "note": f"Arrives {best_opt.expected_delivery_date}" if best_opt else ""},
            ],
            "recommended_action": {
                "action": best_opt.option_label if best_opt else "Review shortage queue",
                "qty": best_opt.qty if best_opt else top_s.shortfall_qty,
                "source_warehouse": best_opt.source_warehouse if best_opt else None,
                "target_warehouse": best_opt.target_warehouse if best_opt else top_s.warehouse_code,
                "sku": top_s.component_sku,
                "owner": f"Supply Planner ({user.name})",
                "deadline": str(best_opt.expected_delivery_date if best_opt else top_s.first_shortage_date),
                "estimated_cost": best_opt.incremental_cost if best_opt else None,
                "estimated_co2_kg": best_opt.co2_kg if best_opt else None,
            },
            "alternatives": alternatives,
            "evidence": evidence,
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Reverses when approved mitigation restores component stock above daily demand.",
            "missing_fact": None,
            "dataset_version": sim.dataset_version,
            "revenue_at_risk": sim.kpis.revenue_at_risk,
            "exposed_orders_count": sim.kpis.exposed_orders_count,
        }

    risk_runways = [r for r in sim.product_runways if r.total_unfulfilled_units > 0]
    if risk_runways:
        top_rw = sorted(risk_runways, key=lambda r: r.exposed_revenue, reverse=True)[0]
        tot_unf = sum(r.total_unfulfilled_units for r in risk_runways)
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": "Understood: Active scenario shortage and revenue exposure summary",
            "matched_sku": top_rw.sku,
            "affected_products": [r.sku for r in risk_runways[:6]],
            "affected_orders": [o.order_ref for o in sim.exposed_orders if o.days_late_no_action > 0][:6],
            "verdict_status": "infeasible",
            "badge_label": "AT RISK",
            "verdict_text": (
                f"{sim.briefing_headline} {tot_unf:g} units short across {len(risk_runways)} item-locations; "
                f"revenue at risk is ₹{sim.kpis.revenue_at_risk:,.0f} across {sim.kpis.exposed_orders_count} exposed orders."
            ),
            "bottleneck": f"Top exposure: {top_rw.sku} @ {top_rw.warehouse_code} ({top_rw.total_unfulfilled_units:g}u short, ₹{top_rw.exposed_revenue:,.0f}).",
            "statistics": [
                {"label": "Shortfall Qty", "value": f"{tot_unf:g} units", "note": f"{len(risk_runways)} item-locations"},
                {"label": "Revenue at Risk", "value": f"₹{sim.kpis.revenue_at_risk:,.0f}", "note": f"{sim.kpis.exposed_orders_count} exposed orders"},
                {"label": "Top Risk SKU", "value": top_rw.sku, "note": top_rw.warehouse_code},
                {"label": "Stock-out Date", "value": str(top_rw.first_unfulfilled_demand_date or "N/A"), "note": f"{top_rw.days_of_stock:g}d cover"},
            ],
            "recommended_action": {"action": f"Replenish or reallocate {top_rw.sku} to {top_rw.warehouse_code}", "qty": top_rw.total_unfulfilled_units, "target_warehouse": top_rw.warehouse_code, "sku": top_rw.sku, "owner": user.name, "deadline": str(top_rw.first_unfulfilled_demand_date or sc.horizon_start)},
            "alternatives": [{"label": f"{r.sku} ({r.warehouse_code})", "status": r.risk_level.lower(), "detail": f"{r.total_unfulfilled_units:g}u short · ₹{r.exposed_revenue:,.0f} at risk"} for r in risk_runways[:5]],
            "evidence": [],
            "unresolved_assumptions": [],
            "stale_warnings": [],
            "reversal_condition": "Reverses when replenishment or reallocation covers projected demand.",
            "missing_fact": None,
            "dataset_version": sim.dataset_version,
            "revenue_at_risk": sim.kpis.revenue_at_risk,
            "exposed_orders_count": sim.kpis.exposed_orders_count,
        }

    return {
        "authenticated": True,
        "parsed": parsed,
        "language": lang,
        "business_profile": business_profile,
        "understood_profile_line": understood_profile_line,
        "understood_problem_line": "Understood: Active scenario summary",
        "matched_sku": None,
        "verdict_status": "feasible",
        "badge_label": "OK",
        "verdict_text": f"{sim.briefing_headline} Revenue at risk is ₹0 across the {sim.scenario.horizon_days}-day horizon.",
        "bottleneck": "0 open component shortages in active scenario.",
        "recommended_action": {"action": "No emergency replenishment needed", "qty": 0.0, "owner": user.name, "deadline": sc.horizon_start},
        "alternatives": [],
        "evidence": [],
        "unresolved_assumptions": [],
        "stale_warnings": [],
        "reversal_condition": "Reverses if demand surges or inbound shipments slip.",
        "missing_fact": None,
        "dataset_version": sim.dataset_version,
        "revenue_at_risk": 0.0,
        "exposed_orders_count": 0,
    }


def _evaluate_disruption_brief(
    *,
    conn,
    user: UserOut,
    problem_text: str,
    parsed: dict[str, Any],
    business_profile: dict[str, Any],
    rec: dict[str, Any],
    assump: dict[str, Any],
    now_dt: datetime,
    now_iso: str,
) -> dict[str, Any]:
    """Run full read-only simulation & MILP options for disruption/spike/quality/delay problems,
    or return a business-tailored Provisional Brief when workspace lacks matching records."""
    lang = parsed.get("language", "en")
    event = parsed.get("event") or "shutdown"
    default_days = EVENT_DEFAULT_DAYS.get(event, 14)
    duration_days = int(assump.get("disruption_duration_days") or parsed.get("stated_duration_days") or default_days)
    cap_pct = float(assump["capacity_pct"]) if assump.get("capacity_pct") is not None else (
        float(parsed["stated_capacity_pct"]) if parsed.get("stated_capacity_pct") is not None else 0.0
    )
    understood_profile_line = f"Understood: {business_profile.get('summary_line') or business_profile.get('businessType')}"
    understood_problem_line = _format_understood_problem(parsed)

    if rec["ambiguous_candidates"] and not assump.get("selected_candidate"):
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": lang,
            "business_profile": business_profile,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": understood_problem_line,
            "matched_sku": None,
            "verdict_status": "conditional",
            "badge_label": "CONDITIONAL",
            "verdict_text": _loc_text(
                lang,
                f"Multiple workspace items match '{problem_text.strip()[:48]}' — select one to run the shortage and order impact simulation.",
                f"Workspace me kai items '{problem_text.strip()[:48]}' se match ho rahe hain — ek chunein taaki exact impact nikal sakein.",
                f"कार्यक्षेत्र में कई आइटम मेल खा रहे हैं — सटीक गणना के लिए एक चुनें।",
            ),
            "bottleneck": "Disambiguation needed between closely matched candidates.",
            "recommended_action": {
                "action": "Pick the affected item or supplier to evaluate impact",
                "qty": None,
                "owner": user.name,
                "deadline": "Immediate",
            },
            "alternatives": [],
            "evidence": [],
            "unresolved_assumptions": ["Candidate selection pending."],
            "stale_warnings": [],
            "reversal_condition": "Selecting a candidate computes exact days of coverage, affected orders, and options.",
            "missing_fact": {
                "field": "selected_candidate",
                "question": "Did you mean one of these workspace items?",
                "why": "Selecting the exact item traces usage and customer/order exposure.",
                "choices": rec["ambiguous_candidates"],
            },
            "dataset_version": rec["dataset_version"],
        }

    matched_suppliers = rec["matched_suppliers"]
    matched_skus = rec["matched_skus"]

    if not matched_suppliers and not matched_skus:
        return build_provisional_or_estimated_brief(
            parsed=parsed,
            business_profile=business_profile,
            assumptions=assump,
            user_name=user.name,
            dataset_version=rec["dataset_version"],
            authenticated=True,
            tz_name=rec["timezone"],
        )

    target_sup = matched_suppliers[0] if matched_suppliers else None
    target_sup_code = target_sup["code"] if target_sup else (matched_skus[0] if matched_skus else "")
    target_sup_name = target_sup["name"] if target_sup else (rec["matched_item"]["name"] if rec["matched_item"] else target_sup_code)

    sc_row = conn.execute(
        "SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)
    ).fetchone()
    if sc_row:
        h_start = sc_row["horizon_start"]
        h_days = max(int(sc_row["horizon_days"]), duration_days + 7)
        d_mult = float(sc_row["demand_multiplier"])
    else:
        h_start = date.today().isoformat()
        h_days = max(30, duration_days + 10)
        d_mult = 1.0

    h_start_dt = date.fromisoformat(h_start)
    h_end_dt = h_start_dt + timedelta(days=h_days - 1)
    today_local = datetime.now(ZoneInfo(rec["timezone"])).date()
    if h_start_dt <= today_local <= h_end_dt:
        ev_start_dt = today_local
    else:
        inb_dates = [
            date.fromisoformat(sh["expected_date"])
            for sh in rec["inbound"]
            if (not target_sup or sh.get("supplier_code") == target_sup_code)
            and h_start_dt <= date.fromisoformat(sh["expected_date"]) <= h_end_dt
        ]
        ev_start_dt = max(h_start_dt, min(inb_dates) - timedelta(days=1)) if inb_dates else min(h_end_dt, h_start_dt + timedelta(days=9))

    preset_map = {
        "fire": "factory_fire",
        "flood": "flood",
        "port_closure": "port_closure",
        "transport_strike": "transport_strike",
        "labour_strike": "labour_strike",
        "price_spike": "price_spike",
        "demand_surge": "festival_surge",
    }
    sim_event = ScenarioEvent(
        id="EVT-CASE-SIM",
        preset_type=preset_map.get(event, "labour_strike"),
        title=f"{target_sup_name} — {event.replace('_', ' ').title()}",
        start_date=ev_start_dt.isoformat(),
        duration_days=max(1, min(90, duration_days)),
        affected_type="supplier" if target_sup else "component",
        affected_code=target_sup_code,
        capacity_pct=0.0 if event in ("fire", "labour_strike", "shutdown", "port_closure") and assump.get("capacity_pct") is None and parsed.get("stated_capacity_pct") is None else cap_pct,
        cost_multiplier=1.35 if event == "price_spike" else 1.0,
        demand_multiplier=1.45 if event == "demand_surge" else 1.0,
        notes=problem_text[:140],
    )
    temp_sc = ScenarioInput(
        id=sc_row["id"] if sc_row else None,
        name="Case Impact Evaluation",
        horizon_start=h_start,
        horizon_days=min(90, h_days),
        events=[sim_event],
        demand_multiplier=d_mult,
    )
    sim = simulate_scenario(conn, user.org_id, temp_sc, include_options=True)

    matched_comp_set = set(matched_skus) | set(rec["bom_affected_skus"])
    shortages = [
        s for s in sim.component_shortages
        if s.component_sku in matched_comp_set or (target_sup and target_sup_code in (s.explaining_suppliers or []))
    ] or list(sim.component_shortages)

    affected_runways = [
        r for r in sim.product_runways
        if r.sku in matched_comp_set or any(c in matched_comp_set for c in r.dependent_components)
    ] or sim.product_runways

    exposed_orders = [
        o for o in sim.exposed_orders
        if o.days_late_no_action > 0 and (not matched_comp_set or o.sku in matched_comp_set or o.explaining_component in matched_comp_set)
    ]

    any_stale = any(ds.get("status") == "stale" for ds in sim.data_sources)
    evidence: list[dict[str, Any]] = []
    for cs in shortages[:3]:
        sup_label = ", ".join(cs.explaining_suppliers) if cs.explaining_suppliers else target_sup_code
        evidence.append({
            "label": f"{cs.component_name} ({cs.component_sku}) @ {cs.warehouse_code}",
            "value": f"Short {cs.shortfall_qty:g}u on {cs.first_shortage_date} (supplier {sup_label})",
            "source": "bom_&_inventory",
            "source_type": "official_record",
            "observed_at": sim.last_sync_at or now_iso,
            "last_successful_sync": sim.last_sync_at or now_iso,
            "dataset_version": sim.dataset_version,
            "is_stale": any_stale,
        })
    for inv in rec["inventory"][:4]:
        if inv["sku"] in matched_skus:
            it_obj = next((i for i in rec["items"] if i["sku"] == inv["sku"]), {})
            u_label = it_obj.get("unit") or "units"
            evidence.append({
                "label": f"On-hand usable {inv['sku']} @ {inv['warehouse_code']}",
                "value": f"{max(0.0, float(inv['on_hand_qty']) - float(inv.get('reserved_qty', 0.0))):g} {u_label}",
                "source": inv.get("source", "manual"),
                "source_type": "official_record",
                "observed_at": inv.get("observation_time") or inv.get("updated_at") or now_iso,
                "last_successful_sync": inv.get("sync_time") or inv.get("updated_at") or now_iso,
                "dataset_version": inv.get("dataset_version") or sim.dataset_version,
                "is_stale": any_stale,
            })

    runway_short = [r for r in affected_runways if r.total_unfulfilled_units > 0 or r.days_of_stock < duration_days]
    top_shortage = shortages[0] if shortages else None
    milp_opts = top_shortage.options if top_shortage else []
    best_action_opt = next(
        (o for o in milp_opts if o.option_code in ("BALANCED", "CHEAPEST", "FASTEST") and not o.is_policy_recommendation),
        milp_opts[0] if milp_opts else None,
    )

    alternatives: list[dict[str, str]] = []
    for o in milp_opts[:5]:
        alternatives.append({
            "label": f"{o.option_code}: {o.option_label}",
            "status": "recommended" if best_action_opt and o.option_code == best_action_opt.option_code else ("infeasible" if o.option_code == "DO_NOTHING" else "feasible"),
            "detail": (
                f"{o.qty:g}u · Arrives {o.expected_delivery_date or 'N/A'} · Late {o.late_units:g}u · "
                f"Cost ₹{o.incremental_cost:,.0f} · {o.co2_kg:.1f} kg CO2e ({o.confidence} confidence)"
            ),
        })

    guidance = get_playbook_guidance(business_profile=business_profile, parsed=parsed)
    rec_unit = rec["matched_item"]["unit"] if rec["matched_item"] else "units"

    if not shortages and not exposed_orders and not runway_short:
        badge_label = "OK"
        verdict_status = "feasible"
        comp_label = rec["matched_item"]["name"] if rec["matched_item"] else target_sup_name
        raw_verdict = _loc_text(
            lang,
            f"Covered for now: existing stock absorbs a {duration_days}-day {event.replace('_', ' ')} at {target_sup_name} on {comp_label} with 0 late customer orders through {h_end_dt.isoformat()}.",
            f"Abhi surakshit: maujooda stock {target_sup_name} par {duration_days}-din ki {event.replace('_', ' ')} ({comp_label}) ko jhel lega — {h_end_dt.isoformat()} tak 0 late orders.",
            f"अभी सुरक्षित: वर्तमान स्टॉक {target_sup_name} पर {duration_days}-दिन की बाधा ({comp_label}) को संभाल लेगा — {h_end_dt.isoformat()} तक 0 विलंबित ऑर्डर।",
        )
        bottleneck = f"0 unfulfilled units across {', '.join(r.sku for r in affected_runways[:3]) or 'monitored SKUs'}."
        rec_action_txt = _loc_text(lang, "Monitor inbound schedule; no emergency transfer or expedite needed today", "Inbound schedule monitor karein; aaj emergency order ki zaroorat nahi", "आने वाले स्टॉक की निगरानी करें; आज आपातकालीन ऑर्डर की आवश्यकता नहीं")
        rec_qty = 0.0
        rec_cost = 0.0
        rec_co2 = 0.0
        rec_deadline = h_end_dt.isoformat()
    elif not shortages and runway_short:
        rw = runway_short[0]
        rec_unit = rw.unit or parsed.get("unit") or "units"
        badge_label = "AT RISK"
        verdict_status = "infeasible" if rw.days_of_stock <= 3 else "conditional"
        stockout_dt = rw.first_unfulfilled_demand_date or "within horizon"
        cov_qty = float(math.ceil(max(0.0, rw.avg_daily_demand * max(7, duration_days) - rw.current_stock)))
        fast_qty = float(math.ceil(rw.avg_daily_demand * 2))
        cheap_qty = float(math.ceil(rw.avg_daily_demand * 4))
        raw_verdict = _loc_text(
            lang,
            f"At risk: {rw.name} ({rw.sku}) has {rw.days_of_stock:g} days of stock ({rw.current_stock:g} {rec_unit} at {rw.avg_daily_demand:g} {rec_unit}/day) and runs out on {stockout_dt}. Reorder {cov_qty:g} {rec_unit} today or switch to an alternate supplier.",
            f"At risk: {rw.name} ({rw.sku}) ka stock {rw.days_of_stock:g} din chalega ({rw.current_stock:g} {rec_unit}, roz {rw.avg_daily_demand:g} {rec_unit}) aur {stockout_dt} ko khatam hoga. Aaj hi {cov_qty:g} {rec_unit} reorder karein.",
            f"जोखिम में: {rw.name} ({rw.sku}) का स्टॉक {rw.days_of_stock:g} दिन चलेगा और {stockout_dt} को खत्म होगा। आज ही {cov_qty:g} {rec_unit} मंगाएं।",
        )
        bottleneck = f"{rw.sku} @ {rw.warehouse_code}: {rw.current_stock:g} {rec_unit} ÷ {rw.avg_daily_demand:g}/day = {rw.days_of_stock:g}d cover (unfulfilled {rw.total_unfulfilled_units:g} {rec_unit}, ₹{rw.exposed_revenue:,.0f} revenue at risk)."
        rec_action_txt = f"Replenish {cov_qty:g} {rec_unit} of {rw.name} before {stockout_dt}"
        rec_qty = cov_qty
        rec_cost = None
        rec_co2 = None
        rec_deadline = stockout_dt
        alternatives = [
            {"label": f"FASTEST: Same-day local restock ({fast_qty:g} {rec_unit})", "status": "feasible", "detail": f"Covers 2 days immediately from {ev_start_dt.isoformat()}"},
            {"label": f"CHEAPEST: Small bridge purchase ({cheap_qty:g} {rec_unit})", "status": "feasible", "detail": "Keeps working capital low while bridging 4 days"},
            {"label": f"BALANCED: Full {max(7, duration_days)}-day cover ({cov_qty:g} {rec_unit})", "status": "recommended", "detail": f"Prevents {rw.total_unfulfilled_units:g} {rec_unit} lost sales (₹{rw.exposed_revenue:,.0f})"},
            {"label": "DO NOTHING: Wait for primary supplier", "status": "infeasible", "detail": f"Stocks out on {stockout_dt} ({rw.total_unfulfilled_units:g} {rec_unit} short)"},
        ]
    else:
        badge_label = "AT RISK"
        late_days = [o.days_late_no_action for o in exposed_orders]
        delay_span = (
            f"{min(late_days)}–{max(late_days)} days late"
            if late_days and min(late_days) != max(late_days)
            else (f"{late_days[0]} days late" if late_days else "immediate production exposure")
        )
        stockout_dt = top_shortage.first_shortage_date if top_shortage else (affected_runways[0].first_unfulfilled_demand_date or "within horizon")
        comp_name = top_shortage.component_name if top_shortage else (rec["matched_item"]["name"] if rec["matched_item"] else target_sup_name)
        prod_list = ", ".join(top_shortage.affected_products[:3]) if top_shortage and top_shortage.affected_products else ", ".join(r.sku for r in affected_runways[:3])
        action_phrase = (
            f"unless you execute {best_action_opt.option_label} ({best_action_opt.qty:g} {rec_unit})"
            if best_action_opt and best_action_opt.option_code != "DO_NOTHING"
            else "and urgent alternate sourcing is needed"
        )
        raw_verdict = _loc_text(
            lang,
            f"At risk: {comp_name} runs short on {stockout_dt} during the {duration_days}-day {event.replace('_', ' ')} at {target_sup_name}; {len(exposed_orders)} order(s) across {prod_list} will be {delay_span} {action_phrase}.",
            f"At risk: {target_sup_name} par {duration_days}-din ki {event.replace('_', ' ')} ke karan {comp_name} {stockout_dt} ko khatam ho jayega; {prod_list} ke {len(exposed_orders)} orders {delay_span} honge — {best_action_opt.option_label if best_action_opt else 'alternate sourcing'} ({best_action_opt.qty if best_action_opt else ''} {rec_unit}) turant chalu karein.",
            f"जोखिम में: {target_sup_name} पर {duration_days}-दिन की बाधा के कारण {comp_name} {stockout_dt} को खत्म हो जाएगा; {prod_list} के {len(exposed_orders)} ऑर्डर प्रभावित होंगे — तुरंत {best_action_opt.option_label if best_action_opt else 'वैकल्पिक सप्लाई'} लागू करें।",
        )
        verdict_status = "feasible" if best_action_opt and best_action_opt.late_units == 0 else "infeasible"
        bottleneck = (
            f"BOM cascade: {target_sup_code} → {top_shortage.component_sku if top_shortage else matched_skus[0]} "
            f"(short {top_shortage.shortfall_qty if top_shortage else 0:g}u) → {prod_list} → "
            f"{len(exposed_orders)} late orders (₹{sim.kpis.revenue_at_risk:,.0f} revenue at risk)."
        )
        rec_action_txt = best_action_opt.option_label if best_action_opt else f"Source alternate supply for {matched_skus[0]}"
        rec_qty = best_action_opt.qty if best_action_opt else (top_shortage.shortfall_qty if top_shortage else None)
        rec_cost = best_action_opt.incremental_cost if best_action_opt else None
        rec_co2 = best_action_opt.co2_kg if best_action_opt else None
        rec_deadline = best_action_opt.expected_delivery_date if best_action_opt and best_action_opt.expected_delivery_date else stockout_dt

    verdict_text, _ = polish_grounded_text(
        "Write one clear executive verdict sentence summarizing stockout date, affected products/orders, and recommended mitigation using ONLY computed JSON facts.",
        {
            "badge": badge_label,
            "supplier": target_sup_name,
            "duration_days": duration_days,
            "stockout_date": top_shortage.first_shortage_date if top_shortage else None,
            "affected_products": top_shortage.affected_products if top_shortage else [r.sku for r in affected_runways[:3]],
            "late_orders_count": len(exposed_orders),
            "revenue_at_risk": sim.kpis.revenue_at_risk,
            "recommended_option": rec_action_txt,
        },
        raw_verdict,
        lang=lang,
    )

    disruption_stats: list[dict[str, str]] = []
    if top_shortage:
        disruption_stats.extend([
            {"label": "Stock-out Date", "value": top_shortage.first_shortage_date, "note": f"{duration_days}d disruption"},
            {"label": "Shortfall Qty", "value": f"{top_shortage.shortfall_qty:g} {rec_unit}", "note": top_shortage.component_sku},
            {"label": "Affected Orders", "value": f"{len(exposed_orders)} orders", "note": f"{len(top_shortage.affected_products)} products"},
            {"label": "Revenue at Risk", "value": f"₹{sim.kpis.revenue_at_risk:,.0f}", "note": f"Projected saved ₹{sim.kpis.projected_revenue_saved:,.0f}"},
        ])
    elif runway_short:
        rw0 = runway_short[0]
        disruption_stats.extend([
            {"label": "Days of Stock", "value": f"{rw0.days_of_stock:g} days", "note": f"{rw0.current_stock:g} {rec_unit} left"},
            {"label": "Stock-out Date", "value": str(rw0.first_unfulfilled_demand_date or "Within horizon"), "note": f"{rw0.avg_daily_demand:g} {rec_unit}/day"},
            {"label": "Unfulfilled Qty", "value": f"{rw0.total_unfulfilled_units:g} {rec_unit}", "note": rw0.sku},
            {"label": "Revenue at Risk", "value": f"₹{rw0.exposed_revenue:,.0f}", "note": f"Reorder {rec_qty or 0:g} {rec_unit}"},
        ])
    else:
        rw0 = affected_runways[0] if affected_runways else None
        disruption_stats.extend([
            {"label": "Stock Coverage", "value": f"{rw0.days_of_stock:g} days" if rw0 else "Covered", "note": f"Absorbs {duration_days}d event"},
            {"label": "Late Orders", "value": "0", "note": f"Through {h_end_dt.isoformat()}"},
            {"label": "Revenue at Risk", "value": "₹0", "note": "No unfulfilled demand"},
        ])
    if rec_cost is not None and rec_cost > 0:
        disruption_stats.append({
            "label": "Action Cost & CO₂e",
            "value": f"₹{rec_cost:,.0f}",
            "note": f"{rec_co2 or 0:.1f} kg CO₂e · Arrives {rec_deadline}",
        })

    return {
        "authenticated": True,
        "parsed": parsed,
        "language": lang,
        "business_profile": business_profile,
        "understood_profile_line": understood_profile_line,
        "understood_problem_line": understood_problem_line,
        "matched_sku": top_shortage.component_sku if top_shortage else rec["matched_sku"],
        "matched_supplier": target_sup_code,
        "affected_products": list(dict.fromkeys(top_shortage.affected_products if top_shortage else [r.sku for r in affected_runways])),
        "affected_orders": list(dict.fromkeys(o.order_ref for o in exposed_orders)),
        "verdict_status": verdict_status,
        "badge_label": badge_label,
        "verdict_text": verdict_text,
        "bottleneck": bottleneck,
        "statistics": disruption_stats,
        "recommended_action": {
            "action": rec_action_txt,
            "qty": rec_qty,
            "unit": rec_unit,
            "source_warehouse": best_action_opt.source_warehouse if best_action_opt else None,
            "target_warehouse": best_action_opt.target_warehouse if best_action_opt else (top_shortage.warehouse_code if top_shortage else None),
            "sku": top_shortage.component_sku if top_shortage else rec["matched_sku"],
            "owner": f"Supply Planner ({user.name})",
            "deadline": str(rec_deadline),
            "estimated_cost": rec_cost,
            "estimated_co2_kg": rec_co2,
        },
        "customer_message": guidance["customer_message"],
        "pharmacist_note": guidance.get("pharmacist_note"),
        "alternatives": alternatives,
        "evidence": evidence,
        "unresolved_assumptions": [
            f"Simulated {duration_days}-day {event.replace('_', ' ')} starting {ev_start_dt.isoformat()} at {sim_event.capacity_pct:g}% capacity (editable).",
        ],
        "editable_assumptions": [
            {"field": "disruption_duration_days", "label": "Outage duration", "value": duration_days, "unit": "days"},
            {"field": "capacity_pct", "label": "Remaining supplier capacity", "value": sim_event.capacity_pct, "unit": "%"},
        ],
        "stale_warnings": [
            f"Source(s) marked stale: {', '.join(ds['provider'] for ds in sim.data_sources if ds.get('status') == 'stale')}. Using last preserved records."
        ] if any_stale else [],
        "reversal_condition": (
            f"Reverses if {target_sup_name} resumes supply earlier than {duration_days} days or stock covers the {top_shortage.shortfall_qty if top_shortage else 0:g}-unit gap."
        ),
        "missing_fact": None,
        "dataset_version": sim.dataset_version,
        "revenue_at_risk": sim.kpis.revenue_at_risk,
        "milp_why_this": best_action_opt.why_this if best_action_opt else None,
    }


def evaluate_case_brief(
    *,
    conn,
    user: Optional[UserOut],
    problem_text: str,
    assumptions: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Shared retrieval, classification, and engine entry point used by BOTH the Problem Analyzer
    and Ask Relay so they always agree. Never invents data; never exposes private records anonymously.
    """
    assump = dict(assumptions or {})
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    for k in ("inline_numbers_text", "inline_stock_and_usage"):
        if isinstance(assump.get(k), str) and assump[k].strip():
            parsed_nums = parse_inline_numbers(assump[k])
            for nk, nv in parsed_nums.items():
                assump.setdefault(nk, nv)

    if user is None:
        parsed = parse_problem_text(problem_text, "Asia/Kolkata")
        bprof = parsed["business_profile"]
        adv = build_workspace_analytics_or_advisor_brief(
            conn=conn,
            user=None,
            query=problem_text,
            parsed=parsed,
            business_profile=bprof,
            sim_result=None,
        )
        if adv is not None:
            return adv
        qty = parsed["requested_qty"]
        plant_usable = assump.get("plant_usable_stock")
        transit_days = assump.get("transit_days")

        if parsed["problem_type"] in ("supplier_disruption", "late_delivery", "demand_spike", "price_spike", "quality_issue", "transport_port") or assump.get("on_hand_qty") is not None or parsed.get("days_until_stockout_hint") is not None:
            return build_provisional_or_estimated_brief(
                parsed=parsed,
                business_profile=bprof,
                assumptions=assump,
                user_name="Planner",
                dataset_version="v0",
                authenticated=False,
            )

        if qty is not None and plant_usable is not None:
            gap = max(0.0, float(qty) - float(plant_usable))
            evidence = [{"label": "Plant usable stock (typed)", "value": f"{plant_usable} {parsed['unit']}", "source": "user_assumption", "observed_at": now_iso}]
            if gap == 0:
                return {
                    "authenticated": False,
                    "parsed": parsed,
                    "language": parsed["language"],
                    "business_profile": bprof,
                    "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
                    "understood_problem_line": _format_understood_problem(parsed),
                    "verdict_status": "feasible",
                    "badge_label": "OK",
                    "verdict_text": f"No transfer needed: typed plant stock ({plant_usable:g}) covers {qty:g} units.",
                    "bottleneck": f"Needed {qty:g} − usable {plant_usable:g} = 0 gap.",
                    "recommended_action": {"action": "No transfer required", "qty": 0, "owner": "Planner", "deadline": parsed["deadline_label"] or "Cutoff"},
                    "alternatives": [{"label": "Proceed with existing plant stock", "status": "feasible", "detail": "0 transfer units"}],
                    "evidence": evidence,
                    "unresolved_assumptions": ["Using typed estimates — sign in to verify against official business records."],
                    "reversal_condition": "Reverses if usable stock drops below requested quantity or reservations increase.",
                    "missing_fact": None,
                }
            if transit_days is None:
                return {
                    "authenticated": False,
                    "parsed": parsed,
                    "language": parsed["language"],
                    "business_profile": bprof,
                    "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
                    "understood_problem_line": _format_understood_problem(parsed),
                    "verdict_status": "conditional",
                    "badge_label": "CONDITIONAL",
                    "verdict_text": f"Gap is {gap:g} units, but transit time is unknown — cannot promise on-time arrival.",
                    "bottleneck": f"Requested {qty:g} − plant usable {plant_usable:g} = {gap:g} units short.",
                    "recommended_action": {"action": f"Pending transit time for {gap:g}-unit transfer", "qty": gap, "owner": "Supply Planner", "deadline": parsed["deadline_label"] or "Cutoff"},
                    "alternatives": [{"label": "Do nothing", "status": "infeasible", "detail": f"Short {gap:g} units"}],
                    "evidence": evidence,
                    "unresolved_assumptions": ["Transit time between warehouses is unknown."],
                    "reversal_condition": "If transit time exceeds cutoff window, expedited sourcing is required.",
                    "missing_fact": {
                        "field": "transit_days",
                        "question": f"What is the transit time (in days) to transfer {gap:g} units?",
                        "why": "Without transit time, Relay cannot verify arrival before your deadline.",
                    },
                }

        return build_provisional_or_estimated_brief(
            parsed=parsed,
            business_profile=bprof,
            assumptions=assump,
            user_name="Planner",
            dataset_version="v0",
            authenticated=False,
        )

    org_row = conn.execute("SELECT * FROM organizations WHERE id = ?", (user.org_id,)).fetchone()
    tz_name = org_row["timezone"] if org_row else "Asia/Kolkata"

    saved_profile = get_workspace_business_profile(conn, user.org_id, assump.get("business_id"))
    if isinstance(assump.get("business_profile"), dict):
        saved_profile = save_workspace_business_profile(
            conn, user.org_id, assump["business_profile"], is_default=True, is_user_edited=True
        )

    ws_ctx = {
        "suppliers": [dict(r) for r in conn.execute("SELECT code, name, city, status FROM suppliers WHERE org_id = ?", (user.org_id,)).fetchall()],
        "items": [dict(r) for r in conn.execute("SELECT sku, name, item_type FROM items WHERE org_id = ?", (user.org_id,)).fetchall()],
        "business_profile": saved_profile,
    }
    parsed = parse_problem_text(problem_text, tz_name, workspace_context=ws_ctx)
    bprof = parsed["business_profile"]

    if saved_profile is None and bprof.get("businessType") not in (None, "", "unknown"):
        bprof = save_workspace_business_profile(conn, user.org_id, bprof, is_default=True, is_user_edited=False)

    # Check latest uploaded file snapshot if user asks about file / shortlist / uploaded SKUs or Orders
    latest_file = get_latest_uploaded_file_analysis(conn, user.org_id)
    if latest_file:
        file_ans = answer_question_from_uploaded_file(
            analysis=latest_file,
            question_text=problem_text,
            user_name=user.name,
        )
        if file_ans is not None:
            return file_ans

    # If custom dataset CSV/XLSX was uploaded, answer directly from the uploaded dataset's disruption & ML analysis
    has_custom_up = conn.execute(
        "SELECT COUNT(*) FROM custom_dataset_uploads WHERE org_id = ?",
        (user.org_id,),
    ).fetchone()[0]
    if has_custom_up:
        from .universal_ml import run_universal_disruption
        dur_d = int(assump.get("disruption_duration_days") or parsed.get("stated_duration_days") or 7)
        up_an = run_universal_disruption(conn, user.org_id, disruption_days=dur_d)
        # Allow selecting a matching supplier from uploaded available_suppliers
        low_p = problem_text.lower()
        for sup_name in up_an.get("available_suppliers", []):
            if sup_name.lower() in low_p or any(tok in sup_name.lower() for tok in parsed.get("query_tokens", [])):
                up_an = run_universal_disruption(conn, user.org_id, disrupted_supplier=sup_name, disruption_days=dur_d)
                break
        risk_rows = up_an.get("risk_table") or []
        short_rows = [r for r in risk_rows if float(r.get("shortfall_units") or 0) > 0]
        recs = up_an.get("recommendations") or []
        top_r = short_rows[0] if short_rows else (risk_rows[0] if risk_rows else None)
        if top_r:
            tot_sf = round(sum(float(r.get("shortfall_units") or 0) for r in short_rows), 2)
            sup_label = up_an.get("disrupted_supplier") or "Uploaded supplier"
            top_rec = recs[0] if recs else None
            bprof_up = {
                **(latest_file.get("business_profile") if latest_file and latest_file.get("business_profile") else bprof),
                "summary_line": f"Uploaded dataset ({up_an['datasets']['sales'].get('filename', 'CSV/XLSX')})",
            }
            return {
                "authenticated": True,
                "parsed": parsed,
                "language": parsed.get("language", "en"),
                "business_profile": bprof_up,
                "understood_profile_line": f"Understood: {bprof_up['summary_line']}",
                "understood_problem_line": _format_understood_problem(parsed),
                "matched_sku": top_r["product"],
                "verdict_status": "infeasible" if short_rows else "feasible",
                "badge_label": "AT RISK" if short_rows else "OK",
                "verdict_text": (
                    f"Across uploaded data ({sup_label}, {dur_d}d disruption): {len(short_rows)} SKU-locations face shortfall totaling {tot_sf:g} units. "
                    f"Highest risk: {top_r['product']} @ {top_r['location']} ({top_r['shortfall_units']:g}u short, {top_r['days_of_stock']:g}d stock)."
                    if short_rows
                    else f"Across uploaded data ({sup_label}, {dur_d}d window): all {len(risk_rows)} monitored SKU-locations remain stocked."
                ),
                "bottleneck": top_rec["action_label"] if top_rec else f"{top_r['product']} @ {top_r['location']} ({top_r['delivery_impact']})",
                "statistics": [
                    {"label": "Shortfall SKUs", "value": f"{len(short_rows)} / {len(risk_rows)}", "note": f"{tot_sf:g} units total short"},
                    {"label": "Top Risk Item", "value": str(top_r["product"]), "note": f"{top_r['location']} ({top_r['days_of_stock']}d)"},
                    {"label": "Model Forecast", "value": str(up_an["model"]["model_type"]), "note": f"MAE {up_an['model']['mae']}u"},
                    {"label": "Disrupted Supplier", "value": str(sup_label), "note": f"{dur_d}d window"},
                ],
                "recommended_action": {
                    "action": top_rec["action_label"] if top_rec else "Monitor inventory runway",
                    "qty": top_rec["qty"] if top_rec else 0.0,
                    "target_warehouse": top_r["location"],
                    "sku": top_r["product"],
                    "owner": user.name,
                    "deadline": "Immediate",
                    "estimated_cost": top_rec.get("estimated_cost") if top_rec else 0.0,
                },
                "alternatives": [
                    {
                        "label": rec["action_label"],
                        "status": "recommended" if i == 0 else "feasible",
                        "detail": f"{rec['product']} @ {rec['location']} · {rec.get('delivery_impact_after', '')}",
                    }
                    for i, rec in enumerate(recs[:6])
                ] or [
                    {
                        "label": f"{r['product']} ({r['location']})",
                        "status": r["risk_level"],
                        "detail": f"Stock {r['current_stock']} · Pred {r['predicted_daily_demand']}/d · {r['delivery_impact']}",
                    }
                    for r in risk_rows[:5]
                ],
                "evidence": [
                    {
                        "label": f"{r['product']} @ {r['location']}",
                        "value": f"Stock {r['current_stock']}, Pred {r['predicted_daily_demand']}/d, Short {r['shortfall_units']}",
                        "source": up_an["datasets"]["sales"].get("filename", "uploaded"),
                        "source_type": "official_record",
                    }
                    for r in risk_rows[:4]
                ],
                "unresolved_assumptions": [],
                "stale_warnings": [],
                "reversal_condition": "Updates immediately when a new CSV/Excel sheet is uploaded or disruption days change.",
                "missing_fact": None,
                "dataset_version": up_an["model"].get("cache_key", "uploaded")[:12],
            }

    low_q = problem_text.lower()
    if any(k in low_q for k in ("summarize top shortage", "top shortage and exposure", "summarize exposure")):
        return _evaluate_summary_query(
            conn=conn,
            user=user,
            parsed=parsed,
            business_profile=bprof,
            now_iso=now_iso,
        )

    # Check if user asked a workspace analytics, supplier resilience, forecast, what-if demand, or strategy question
    if any(k in low_q for k in (
        "resilience", "riskiest supplier", "best supplier", "which supplier", "supplier health", "otd", "kaun sa supplier",
        "revenue at risk", "margin", "how many orders", "which orders", "all shortages", "at risk products", "overall status", "kpis", "dashboard", "kitna nuksan", "kitne order", "kitna revenue",
        "forecast", "anomaly", "anomalies", "demand trend", "festival uplift", "agla mahina", "aane wale din",
        "safety stock", "eoq", "reorder point", "formula", "how to reduce", "kaise kam karein", "kaise bachaye", "tips", "strategy", "advice", "fifo", "fefo", "difference between", "explain", "kya hota hai",
    )) or ("what if" in low_q and any(k in low_q for k in ("demand", "double", "2x", "surge", "50%", "increase", "badh"))):
        sc_row = conn.execute(
            "SELECT * FROM scenarios WHERE org_id = ? AND is_active = 1 LIMIT 1", (user.org_id,)
        ).fetchone()
        sim_res = None
        if sc_row:
            d_mult = float(sc_row["demand_multiplier"])
            if "what if" in low_q and ("double" in low_q or "2x" in low_q):
                d_mult *= 2.0
            elif "what if" in low_q and any(k in low_q for k in ("50%", "surge", "increase", "badh")):
                d_mult *= 1.5
            sc_obj = ScenarioInput(
                id=sc_row["id"],
                name=sc_row["name"],
                description=sc_row["description"],
                preset_type=sc_row["preset_type"],
                horizon_start=sc_row["horizon_start"],
                horizon_days=int(sc_row["horizon_days"]),
                events=[ScenarioEvent(**e) for e in json.loads(sc_row["events_json"])],
                demand_multiplier=min(4.0, d_mult),
                is_active=True,
                is_baseline=bool(sc_row["is_baseline"]),
            )
            sim_res = simulate_scenario(conn, user.org_id, sc_obj, include_options=False)
        resil_d = None
        fc_d = None
        if any(k in low_q for k in ("resilience", "riskiest supplier", "best supplier", "which supplier", "supplier health", "otd", "kaun sa supplier")):
            try:
                resil_d = supplier_resilience_analytics(conn, user.org_id)
            except Exception:
                resil_d = None
        if any(k in low_q for k in ("forecast", "anomaly", "anomalies", "demand trend", "festival uplift")):
            try:
                sku_row = conn.execute("SELECT sku FROM items WHERE org_id = ? AND item_type = 'finished_product' LIMIT 1", (user.org_id,)).fetchone()
                if sku_row:
                    fc_d = forecast_demand(conn, user.org_id, sku_row["sku"])
            except Exception:
                fc_d = None
        adv_brief = build_workspace_analytics_or_advisor_brief(
            conn=conn,
            user=user,
            query=problem_text,
            parsed=parsed,
            business_profile=bprof,
            sim_result=sim_res,
            resilience_data=resil_d,
            forecast_data=fc_d,
        )
        if adv_brief is not None:
            return adv_brief

    rec = _select_authorized_records(conn, user.org_id, parsed, assump)

    if parsed["problem_type"] in (
        "supplier_disruption",
        "late_delivery",
        "demand_spike",
        "price_spike",
        "quality_issue",
        "transport_port",
    ):
        return _evaluate_disruption_brief(
            conn=conn,
            user=user,
            problem_text=problem_text,
            parsed=parsed,
            business_profile=bprof,
            rec=rec,
            assump=assump,
            now_dt=now_dt,
            now_iso=now_iso,
        )

    if (
        "order" in problem_text.lower()
        and len(rec["matching_orders"]) > 1
        and not assump.get("selected_order_ref")
    ):
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": parsed["language"],
            "business_profile": bprof,
            "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
            "understood_problem_line": _format_understood_problem(parsed),
            "verdict_status": "conditional",
            "badge_label": "CONDITIONAL",
            "verdict_text": f"{len(rec['matching_orders'])} customer orders match your request — select which order to analyze.",
            "bottleneck": "Multiple open orders match this SKU/reference.",
            "recommended_action": {"action": "Select target order", "qty": None, "owner": user.name, "deadline": "Immediate"},
            "alternatives": [],
            "evidence": [],
            "unresolved_assumptions": ["Order disambiguation pending."],
            "reversal_condition": "Selection determines promised date and quantity.",
            "missing_fact": {
                "field": "selected_order_ref",
                "question": "Which customer order are you evaluating?",
                "why": "Each order has a distinct promised date, quantity, and priority.",
                "choices": [
                    {"value": o["order_ref"], "label": f"{o['order_ref']} · {o['customer_name']} ({o['qty']:g}u due {o['due_date']})"}
                    for o in rec["matching_orders"]
                ],
            },
        }

    if parsed.get("explicit_orders") and not rec["matching_orders"]:
        req_ref = parsed["explicit_orders"][0]
        avail = rec.get("available_orders", [])
        choices = [
            {"value": o["ref"], "label": f"{o['ref']} ({o['sku']}, {o['qty']}u, due {o['due_date']})"}
            for o in avail
        ]
        avail_txt = (
            f"Available orders in this workspace: {', '.join(o['ref'] for o in avail[:5])}."
            if avail
            else "No customer orders are uploaded in this workspace yet."
        )
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": parsed["language"],
            "business_profile": bprof,
            "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
            "understood_problem_line": _format_understood_problem(parsed),
            "matched_sku": None,
            "verdict_status": "conditional",
            "badge_label": "NEEDS DATA",
            "provisional": True,
            "add_entity_prompt": not bool(avail),
            "verdict_text": f"Order {req_ref} was not found in authorized records for this workspace.",
            "bottleneck": avail_txt,
            "recommended_action": {
                "action": "Select an existing customer order or upload/sync your orders sheet",
                "qty": None,
                "owner": user.name,
                "deadline": parsed["deadline_label"] or "Before fulfillment cutoff",
            },
            "alternatives": [],
            "evidence": [],
            "unresolved_assumptions": [f"Customer order {req_ref} is missing from authorized workspace records."],
            "stale_warnings": [],
            "reversal_condition": "Importing or syncing the order immediately resolves availability and delivery date.",
            "missing_fact": {
                "field": "selected_order_ref",
                "question": "Which customer order do you want to evaluate?",
                "why": avail_txt,
                **({"choices": choices} if choices else {}),
            },
            "dataset_version": rec["dataset_version"],
        }

    if not rec["matched_sku"] and not rec["matching_orders"]:
        return build_provisional_or_estimated_brief(
            parsed=parsed,
            business_profile=bprof,
            assumptions=assump,
            user_name=user.name,
            dataset_version=rec["dataset_version"],
            authenticated=True,
            tz_name=rec["timezone"],
        )

    inv_rows = rec["inventory"]
    wh_map = {w["code"]: w for w in rec["warehouses"]}
    data_sources = rec["data_sources"]
    stale_sources = [s for s in data_sources if s["status"] == "stale"]
    fresh_thresh = rec["freshness_threshold_minutes"]

    sku_inv = [r for r in inv_rows if not rec["matched_sku"] or r["sku"] == rec["matched_sku"]]
    target_order = rec["matching_orders"][0] if rec["matching_orders"] else None
    plant_inv = (
        next((r for r in sku_inv if target_order and r["warehouse_code"] == target_order["warehouse_code"]), None)
        or next((r for r in sku_inv if wh_map.get(r["warehouse_code"], {}).get("is_assembly")), None)
        or (sku_inv[0] if sku_inv else None)
    )
    other_invs = [r for r in sku_inv if plant_inv is None or r["warehouse_code"] != plant_inv["warehouse_code"]]

    evidence: list[dict[str, Any]] = []
    unresolved: list[str] = []
    stale_warnings: list[str] = []

    if stale_sources:
        stale_warnings.append(
            f"Source(s) marked stale: {', '.join(s['provider'] for s in stale_sources)}. Using last preserved records."
        )

    def _check_freshness(obs_iso: Optional[str], src: str) -> bool:
        if src == "google_sheets" and any(s["provider"] == "google_sheets" and s["status"] == "stale" for s in data_sources):
            return True
        if not obs_iso:
            return False
        try:
            dt = datetime.fromisoformat(obs_iso.replace("Z", "+00:00"))
            age_min = (now_dt - dt).total_seconds() / 60.0
            return age_min > fresh_thresh
        except Exception:
            return False

    if plant_inv is not None:
        plant_wh = plant_inv["warehouse_code"]
        plant_usable = max(0.0, float(plant_inv["on_hand_qty"]) - float(plant_inv.get("reserved_qty", 0.0)))
        obs_t = plant_inv.get("observation_time") or plant_inv.get("updated_at")
        sync_t = plant_inv.get("sync_time") or plant_inv.get("updated_at")
        is_st = _check_freshness(sync_t, plant_inv.get("source", "manual"))
        if is_st and not stale_warnings:
            stale_warnings.append(f"{plant_wh} stock observation exceeds {fresh_thresh}m freshness threshold.")
        evidence.append({
            "label": f"{plant_wh} usable unreserved ({rec['matched_sku']})",
            "value": f"{plant_usable:g} units (on-hand {plant_inv['on_hand_qty']:g}, reserved {plant_inv.get('reserved_qty', 0):g})",
            "source": plant_inv.get("source", "manual"),
            "source_type": "official_record",
            "observed_at": obs_t,
            "last_successful_sync": sync_t,
            "dataset_version": plant_inv.get("dataset_version") or rec["dataset_version"],
            "is_stale": is_st or bool(stale_sources),
        })
    elif assump.get("plant_usable_stock") is not None or assump.get("on_hand_qty") is not None:
        plant_wh = assump.get("plant_warehouse", "PLANT")
        plant_usable = float(assump.get("plant_usable_stock") if assump.get("plant_usable_stock") is not None else assump["on_hand_qty"])
        evidence.append({
            "label": f"{plant_wh} usable stock (typed assumption)",
            "value": f"{plant_usable:g} units",
            "source": "user_assumption",
            "source_type": "user_assumption",
            "observed_at": now_iso,
            "last_successful_sync": None,
            "dataset_version": rec["dataset_version"],
            "is_stale": False,
        })
        unresolved.append("Usable stock is a typed assumption, not an official warehouse record.")
    else:
        plant_wh = "PLANT"
        plant_usable = None

    inbound_qty = 0.0
    deadline_d = parsed["deadline_date"]
    for sh in rec["inbound"]:
        if (not rec["matched_sku"] or sh["sku"] == rec["matched_sku"]) and (not deadline_d or sh["expected_date"] <= deadline_d):
            inbound_qty += float(sh["qty"])
    if rec["inbound"] or plant_inv is not None:
        evidence.append({
            "label": f"Inbound deliveries by {deadline_d or 'cutoff'}",
            "value": f"{inbound_qty:g} units",
            "source": "inbound_deliveries",
            "source_type": "official_record",
            "observed_at": now_iso,
            "last_successful_sync": None,
            "dataset_version": rec["dataset_version"],
            "is_stale": False,
        })

    spare_wh = None
    spare_qty = None
    if other_invs:
        best_other = max(
            other_invs,
            key=lambda r: max(0.0, float(r["on_hand_qty"]) - float(r.get("reserved_qty", 0.0)) - float(r["safety_stock_qty"])),
        )
        spare_wh = best_other["warehouse_code"]
        spare_qty = max(0.0, float(best_other["on_hand_qty"]) - float(best_other.get("reserved_qty", 0.0)))
        spare_above_ss = max(0.0, float(best_other["on_hand_qty"]) - float(best_other.get("reserved_qty", 0.0)) - float(best_other["safety_stock_qty"]))
        spare_qty = spare_above_ss if spare_above_ss > 0 else spare_qty
        evidence.append({
            "label": f"{spare_wh} spare transferable stock",
            "value": f"{spare_qty:g} units",
            "source": best_other.get("source", "manual"),
            "source_type": "official_record",
            "observed_at": best_other.get("observation_time") or best_other.get("updated_at"),
            "last_successful_sync": best_other.get("sync_time") or best_other.get("updated_at"),
            "dataset_version": best_other.get("dataset_version") or rec["dataset_version"],
            "is_stale": bool(stale_sources),
        })
    elif assump.get("spare_warehouse_stock") is not None:
        spare_wh = assump.get("spare_warehouse_code", "WH-SPARE")
        spare_qty = float(assump["spare_warehouse_stock"])
        evidence.append({
            "label": f"{spare_wh} spare stock (typed assumption)",
            "value": f"{spare_qty:g} units",
            "source": "user_assumption",
            "source_type": "user_assumption",
            "observed_at": now_iso,
            "last_successful_sync": None,
            "dataset_version": rec["dataset_version"],
            "is_stale": False,
        })
        unresolved.append("Spare warehouse stock is a typed assumption.")

    req_qty = parsed["requested_qty"]
    if req_qty is None:
        req_qty = float(assump["requested_qty"]) if assump.get("requested_qty") is not None else None

    if req_qty is None or plant_usable is None:
        missing_f = "requested_qty" if req_qty is None else "plant_usable_stock"
        q_txt = (
            "What total quantity do you need by the cutoff?"
            if missing_f == "requested_qty"
            else f"How many usable unreserved units of {rec['matched_sku'] or 'the item'} are at the plant?"
        )
        why_txt = "Without a target quantity or plant balance, the net shortfall cannot be computed."
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": parsed["language"],
            "business_profile": bprof,
            "understood_profile_line": f"Understood: {bprof.get('summary_line')}",
            "understood_problem_line": _format_understood_problem(parsed),
            "matched_sku": rec["matched_sku"],
            "verdict_status": "conditional",
            "badge_label": "NEEDS DATA",
            "provisional": True,
            "add_entity_prompt": plant_usable is None,
            "verdict_text": "Based on your description — not yet checked against live plant stock: connect a sheet, attach a snapshot, or type the plant balance.",
            "bottleneck": "Plant usable stock is missing from authorized records.",
            "recommended_action": {"action": "Supply plant stock via manual entry, file upload, or Google Sheets", "qty": None, "owner": user.name, "deadline": parsed["deadline_label"] or "Before cutoff"},
            "alternatives": [
                {"label": "1. Verify current physical balance", "status": "immediate", "detail": "Check reserved vs unreserved units"},
                {"label": "2. Inspect secondary warehouses & inbound lots", "status": "immediate", "detail": "Confirm receipts before cutoff"},
            ],
            "evidence": evidence,
            "unresolved_assumptions": unresolved + ["Plant usable unreserved stock is unknown."],
            "stale_warnings": stale_warnings,
            "reversal_condition": "Entering or syncing live stock immediately resolves the exact gap.",
            "missing_fact": {"field": missing_f, "question": q_txt, "why": why_txt},
            "dataset_version": rec["dataset_version"],
        }

    gap = max(0.0, round(req_qty - (plant_usable + inbound_qty), 2))
    understood_profile_line = f"Understood: {bprof.get('summary_line')}"
    understood_problem_line = _format_understood_problem(parsed)

    if gap <= 0:
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": parsed["language"],
            "business_profile": bprof,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": understood_problem_line,
            "matched_sku": rec["matched_sku"],
            "verdict_status": "feasible",
            "badge_label": "OK",
            "verdict_text": f"Yes, ship on time: {plant_wh} usable stock ({plant_usable:g}) covers the {req_qty:g}-unit requirement with 0 transfer needed.",
            "bottleneck": f"Need {req_qty:g} − ({plant_usable:g} usable + {inbound_qty:g} inbound) = 0 gap.",
            "statistics": [
                {"label": "Requested Qty", "value": f"{req_qty:g} {parsed['unit']}", "note": parsed["deadline_label"] or "Cutoff"},
                {"label": "Usable Stock", "value": f"{plant_usable:g} {parsed['unit']}", "note": plant_wh},
                {"label": "Inbound Before Cutoff", "value": f"{inbound_qty:g} {parsed['unit']}", "note": "Scheduled"},
                {"label": "Net Shortfall", "value": "0", "note": "Covered on time"},
            ],
            "recommended_action": {"action": "Proceed with plant stock; 0 transfer needed", "qty": 0.0, "owner": user.name, "deadline": parsed["deadline_label"] or "Cutoff"},
            "alternatives": [{"label": "Hold spare stock at secondary warehouse", "status": "feasible", "detail": "Avoids unnecessary freight cost"}],
            "evidence": evidence,
            "unresolved_assumptions": unresolved,
            "stale_warnings": stale_warnings,
            "reversal_condition": f"Reverses if {plant_wh} usable stock drops below {req_qty:g} units.",
            "missing_fact": None,
            "dataset_version": rec["dataset_version"],
        }

    route = next(
        (r for r in rec["routes"] if spare_wh and r["from_code"] == spare_wh and r["to_code"] == plant_wh),
        None,
    )
    transit_days: Optional[float] = None
    if route is not None:
        transit_days = float(route["lead_time_days"])
        evidence.append({
            "label": f"Transit time ({spare_wh} → {plant_wh}, {route['mode']})",
            "value": f"{transit_days:g} days",
            "source": "transport_routes",
            "source_type": "official_record",
            "observed_at": now_iso,
            "last_successful_sync": None,
            "dataset_version": rec["dataset_version"],
            "is_stale": False,
        })
    elif assump.get("transit_days") is not None:
        transit_days = float(assump["transit_days"])
        evidence.append({
            "label": f"Transit time ({spare_wh or 'spare'} → {plant_wh}, typed)",
            "value": f"{transit_days:g} days",
            "source": "user_assumption",
            "source_type": "user_assumption",
            "observed_at": now_iso,
            "last_successful_sync": None,
            "dataset_version": rec["dataset_version"],
            "is_stale": False,
        })
        unresolved.append("Transit time is a typed assumption.")

    lot_size = max(1, int(assump.get("lot_size") or 1))
    transfer_qty = float(math.ceil(gap / lot_size) * lot_size)

    if transit_days is None:
        return {
            "authenticated": True,
            "parsed": parsed,
            "language": parsed["language"],
            "business_profile": bprof,
            "understood_profile_line": understood_profile_line,
            "understood_problem_line": understood_problem_line,
            "matched_sku": rec["matched_sku"],
            "verdict_status": "conditional",
            "badge_label": "CONDITIONAL",
            "verdict_text": f"Shortfall is {gap:g} units ({spare_qty if spare_qty is not None else 0:g} spare at {spare_wh or 'secondary warehouse'}), but transit time is unknown — cannot promise on-time arrival.",
            "bottleneck": f"Need {req_qty:g} − ({plant_usable:g} usable + {inbound_qty:g} inbound) = {gap:g} unit gap.",
            "recommended_action": {
                "action": f"Verify transit time before dispatching {transfer_qty:g} units from {spare_wh or 'spare warehouse'}",
                "qty": transfer_qty,
                "source_warehouse": spare_wh,
                "target_warehouse": plant_wh,
                "owner": user.name,
                "deadline": parsed["deadline_label"] or "Before cutoff",
            },
            "alternatives": [{"label": "Do nothing", "status": "infeasible", "detail": f"Misses cutoff by {gap:g} units"}],
            "evidence": evidence,
            "unresolved_assumptions": unresolved + ["Inter-warehouse transit time is unknown; on-time arrival is unverified."],
            "stale_warnings": stale_warnings,
            "reversal_condition": "If transit time exceeds remaining days before cutoff, expedited air/alternate sourcing is required.",
            "missing_fact": {
                "field": "transit_days",
                "question": f"What is the transit time (days) from {spare_wh or 'your spare warehouse'} to {plant_wh}?",
                "why": "If transit exceeds the time left before cutoff, a transfer cannot save the run.",
            },
            "dataset_version": rec["dataset_version"],
        }

    days_until_deadline = None
    if deadline_d:
        try:
            days_until_deadline = max(0, (date.fromisoformat(deadline_d) - datetime.now(ZoneInfo(tz_name)).date()).days)
        except Exception:
            days_until_deadline = None

    arrives_in_time = True
    if assump.get("arrives_before_cutoff") is False:
        arrives_in_time = False
    elif days_until_deadline is not None and transit_days > days_until_deadline and assump.get("arrives_before_cutoff") is not True:
        arrives_in_time = False

    can_cover_from_spare = spare_qty is not None and spare_qty >= transfer_qty

    if can_cover_from_spare and arrives_in_time:
        verdict_status = "feasible"
        badge_label = "OK"
        raw_verdict = f"Transfer {transfer_qty:g} {parsed['unit']} from {spare_wh} to {plant_wh} before {parsed['deadline_label'] or 'cutoff'}."
    elif can_cover_from_spare and not arrives_in_time:
        verdict_status = "infeasible"
        badge_label = "AT RISK"
        raw_verdict = f"Transfer from {spare_wh} ({transit_days:g}d transit) misses {parsed['deadline_label'] or 'cutoff'} ({days_until_deadline}d left); expedite or split required."
    else:
        avail_sp = spare_qty or 0.0
        verdict_status = "infeasible"
        badge_label = "AT RISK"
        raw_verdict = f"Spare stock at {spare_wh or 'secondary warehouse'} ({avail_sp:g}u) is below the {transfer_qty:g}-unit gap; alternate sourcing needed."

    verdict_text, _ = polish_grounded_text(
        "Write a crisp 1-sentence verdict stating whether the action is feasible, conditional, or infeasible, using only the provided facts.",
        {
            "verdict_status": verdict_status,
            "requested_qty": req_qty,
            "plant_usable": plant_usable,
            "gap": gap,
            "transfer_qty": transfer_qty,
            "spare_warehouse": spare_wh,
            "plant_warehouse": plant_wh,
            "spare_qty": spare_qty,
            "transit_days": transit_days,
            "deadline": parsed["deadline_label"] or "cutoff",
        },
        raw_verdict,
        lang=parsed["language"],
    )

    est_cost = round(transfer_qty * float(route["cost_per_unit"]), 2) if route else None
    est_co2 = round(transfer_qty * float(route["co2_kg_per_unit"]), 2) if route else None

    alternatives = [
        {
            "label": f"Transfer {transfer_qty:g}u from {spare_wh or 'spare warehouse'}",
            "status": verdict_status,
            "detail": f"Transit {transit_days:g}d · Lot {lot_size}u" + (f" · ₹{est_cost:,.0f} · {est_co2} kg CO2e" if est_cost is not None else " · Needs freight rate"),
        },
        {
            "label": "Do nothing",
            "status": "infeasible",
            "detail": f"Leaves {gap:g}u short at {plant_wh} on {parsed['deadline_label'] or 'cutoff'}",
        },
    ]

    return {
        "authenticated": True,
        "parsed": parsed,
        "language": parsed["language"],
        "business_profile": bprof,
        "understood_profile_line": understood_profile_line,
        "understood_problem_line": understood_problem_line,
        "matched_sku": rec["matched_sku"],
        "verdict_status": verdict_status,
        "badge_label": badge_label,
        "verdict_text": verdict_text,
        "bottleneck": f"Need {req_qty:g} − ({plant_usable:g} usable + {inbound_qty:g} inbound) = {gap:g} gap; {spare_wh} holds {spare_qty if spare_qty is not None else 0:g} spare.",
        "statistics": [
            {"label": "Requested Qty", "value": f"{req_qty:g} {parsed['unit']}", "note": parsed["deadline_label"] or "Cutoff"},
            {"label": "Plant Usable", "value": f"{plant_usable:g} {parsed['unit']}", "note": plant_wh},
            {"label": "Net Shortfall", "value": f"{gap:g} {parsed['unit']}", "note": f"Transfer {transfer_qty:g}u"},
            {"label": "Spare Stock", "value": f"{spare_qty if spare_qty is not None else 0:g} {parsed['unit']}", "note": f"{spare_wh or 'Backup'} · {transit_days:g}d transit"},
            *([{"label": "Transfer Cost & CO₂e", "value": f"₹{est_cost:,.0f}", "note": f"{est_co2 or 0} kg CO₂e"}] if est_cost is not None else []),
        ],
        "recommended_action": {
            "action": f"Transfer {transfer_qty:g} {parsed['unit']} from {spare_wh} → {plant_wh}",
            "qty": transfer_qty,
            "source_warehouse": spare_wh,
            "target_warehouse": plant_wh,
            "sku": rec["matched_sku"],
            "owner": f"Supply Planner ({user.name})",
            "deadline": parsed["deadline_label"] or "Before assembly cutoff",
            "estimated_cost": est_cost,
            "estimated_co2_kg": est_co2,
        },
        "alternatives": alternatives,
        "evidence": evidence,
        "unresolved_assumptions": unresolved,
        "stale_warnings": stale_warnings,
        "reversal_condition": (
            f"Reverses if {plant_wh} usable stock reaches ≥ {req_qty:g}u, {spare_wh} spare drops below {transfer_qty:g}u, "
            f"or transit exceeds cutoff window."
        ),
        "missing_fact": None,
        "dataset_version": rec["dataset_version"],
    }


def save_case_and_version(
    *,
    conn,
    user: UserOut,
    problem_text: str,
    assumptions: dict[str, Any],
    brief: dict[str, Any],
    case_id: Optional[str] = None,
    trigger_reason: str = "initial_analysis",
) -> dict[str, Any]:
    now = _now()
    cid = case_id or f"CASE-{uuid.uuid4().hex[:8].upper()}"
    existing = conn.execute(
        "SELECT * FROM cases WHERE id = ? AND org_id = ?", (cid, user.org_id)
    ).fetchone()

    sync_times = [e.get("last_successful_sync") for e in brief.get("evidence", []) if e.get("last_successful_sync")]
    latest_sync = max(sync_times) if sync_times else now
    ds_ver = brief.get("dataset_version", "v1")
    biz_id = (brief.get("business_profile") or {}).get("id")

    if existing:
        next_ver = int(existing["latest_version"]) + 1
        conn.execute(
            """
            UPDATE cases
            SET problem_text = ?, assumptions_json = ?, matched_entities_json = ?,
                business_id = COALESCE(?, business_id), latest_version = ?, updated_at = ?
            WHERE id = ? AND org_id = ?
            """,
            (
                problem_text,
                json.dumps(assumptions),
                json.dumps({"sku": brief.get("matched_sku"), "supplier": brief.get("matched_supplier")}),
                biz_id,
                next_ver,
                now,
                cid,
                user.org_id,
            ),
        )
    else:
        next_ver = 1
        title = problem_text.strip()[:72]
        conn.execute(
            """
            INSERT INTO cases (
                id, org_id, created_by, business_id, title, problem_text, status,
                assumptions_json, matched_entities_json, latest_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                cid,
                user.org_id,
                user.id,
                biz_id,
                title,
                problem_text,
                "needs_info" if brief.get("missing_fact") else "analyzed",
                json.dumps(assumptions),
                json.dumps({"sku": brief.get("matched_sku"), "supplier": brief.get("matched_supplier")}),
                now,
                now,
            ),
        )

    ver_id = f"{cid}-V{next_ver}"
    conn.execute(
        """
        INSERT INTO case_versions (
            id, case_id, org_id, version, dataset_version, source_sync_at,
            verdict_status, verdict_text, brief_json, trigger_reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ver_id,
            cid,
            user.org_id,
            next_ver,
            ds_ver,
            latest_sync,
            brief["verdict_status"],
            brief["verdict_text"],
            json.dumps(brief),
            trigger_reason,
            now,
        ),
    )
    return get_case_with_versions(conn, user.org_id, cid)


def get_case_with_versions(conn, org_id: str, case_id: str) -> dict[str, Any]:
    c_row = conn.execute("SELECT * FROM cases WHERE id = ? AND org_id = ?", (case_id, org_id)).fetchone()
    if not c_row:
        raise KeyError("Case not found.")
    v_rows = conn.execute(
        "SELECT * FROM case_versions WHERE case_id = ? AND org_id = ? ORDER BY version DESC",
        (case_id, org_id),
    ).fetchall()
    versions = []
    for vr in v_rows:
        versions.append({
            "id": vr["id"],
            "version": int(vr["version"]),
            "dataset_version": vr["dataset_version"],
            "source_sync_at": vr["source_sync_at"],
            "verdict_status": vr["verdict_status"],
            "verdict_text": vr["verdict_text"],
            "brief": json.loads(vr["brief_json"]),
            "trigger_reason": vr["trigger_reason"],
            "created_at": vr["created_at"],
        })
    return {
        "id": c_row["id"],
        "org_id": c_row["org_id"],
        "business_id": c_row["business_id"] if "business_id" in c_row.keys() else None,
        "title": c_row["title"],
        "problem_text": c_row["problem_text"],
        "status": c_row["status"],
        "assumptions": json.loads(c_row["assumptions_json"] or "{}"),
        "latest_version": int(c_row["latest_version"]),
        "updated_at": c_row["updated_at"],
        "latest_brief": versions[0] if versions else None,
        "versions": versions,
    }


def recalculate_active_cases(conn, org_id: str, trigger_reason: str) -> list[str]:
    """Recalculate all open cases in org_id when data/sync updates, creating new immutable versions."""
    rows = conn.execute("SELECT * FROM cases WHERE org_id = ?", (org_id,)).fetchall()
    updated_ids: list[str] = []
    for c_row in rows:
        assump = json.loads(c_row["assumptions_json"] or "{}")
        u = UserOut(
            id=c_row["created_by"],
            org_id=org_id,
            email="system@relay",
            name="Scheduled Sync",
            role="planner",
            supplier_id=None,
            is_demo_org=(org_id == "org-demo"),
        )
        brief = evaluate_case_brief(
            conn=conn,
            user=u,
            problem_text=c_row["problem_text"],
            assumptions=assump,
        )
        save_case_and_version(
            conn=conn,
            user=u,
            problem_text=c_row["problem_text"],
            assumptions=assump,
            brief=brief,
            case_id=c_row["id"],
            trigger_reason=trigger_reason,
        )
        updated_ids.append(c_row["id"])
    return updated_ids
