from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..models import SimulationResult
from ..services.gemini_ai import polish_grounded_text

INK = colors.HexColor("#202A28")
PETROL = colors.HexColor("#195A60")
BRICK = colors.HexColor("#A03930")
EVERGREEN = colors.HexColor("#256349")
PAPER_ALT = colors.HexColor("#F1F3ED")
RULE_COLOR = colors.HexColor("#D0D6CE")


def generate_report_csv(
    sim: SimulationResult,
    decisions: list[dict[str, Any]],
    warehouse_filter: Optional[str] = None,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Report Section",
            "Scenario Name",
            "Scenario Version",
            "Dataset Version",
            "SKU / Ref",
            "Name / Customer",
            "Warehouse",
            "Result Type",
            "First Shortage / Due Date",
            "Unfulfilled Units (No Action)",
            "Unfulfilled Units (With Action)",
            "Exposed Revenue (INR)",
            "Projected Saved Revenue (INR)",
            "Incremental Cost (INR)",
            "CO2e (kg)",
            "Status / Risk",
        ]
    )

    for r in sim.product_runways:
        if warehouse_filter and r.warehouse_code != warehouse_filter:
            continue
        writer.writerow(
            [
                "Product Runway (Simulated)",
                sim.scenario.name,
                sim.scenario.version,
                sim.dataset_version,
                r.sku,
                r.name,
                r.warehouse_code,
                "simulated_projection",
                r.first_unfulfilled_demand_date or r.no_stockout_label,
                r.total_unfulfilled_units,
                r.action_unfulfilled_units,
                r.exposed_revenue,
                r.projected_saved_revenue,
                0.0,
                "",
                r.risk_level,
            ]
        )

    for o in sim.exposed_orders:
        if warehouse_filter and o.warehouse_code != warehouse_filter:
            continue
        writer.writerow(
            [
                "Customer Order Exposure (Simulated)",
                sim.scenario.name,
                sim.scenario.version,
                sim.dataset_version,
                o.order_ref,
                f"{o.customer_name} ({o.sku})",
                o.warehouse_code,
                "simulated_projection",
                o.due_date,
                o.late_units_no_action,
                o.late_units_with_action,
                o.revenue,
                "",
                o.penalty_cost_with_action,
                "",
                f"NoAction:{o.days_late_no_action}d late | WithAction:{o.days_late_with_action}d late",
            ]
        )

    for d in decisions:
        if warehouse_filter and d["target_warehouse"] != warehouse_filter:
            continue
        writer.writerow(
            [
                "Human Decision Record (Observed)",
                sim.scenario.name,
                d["scenario_version"],
                sim.dataset_version,
                d["id"],
                d["option_label"],
                d["target_warehouse"],
                "observed_decision",
                d.get("computed_delivery_date") or "",
                "",
                d["qty"],
                "",
                "",
                d["computed_cost"],
                d["computed_co2_kg"],
                f"{d['status']} ({d['required_role']})",
            ]
        )

    return buf.getvalue().encode("utf-8")


def generate_report_pdf(
    sim: SimulationResult,
    decisions: list[dict[str, Any]],
    org_name: str,
    generated_by: str,
    warehouse_filter: Optional[str] = None,
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Relay Post-Disruption Report — {sim.scenario.name}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RelayTitle", parent=styles["Heading1"], fontSize=16, textColor=INK, spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "RelaySub", parent=styles["Normal"], fontSize=9, textColor=PETROL, spaceAfter=10
    )
    h2_style = ParagraphStyle(
        "RelayH2", parent=styles["Heading2"], fontSize=11, textColor=INK, spaceBefore=10, spaceAfter=4
    )
    body_style = ParagraphStyle(
        "RelayBody", parent=styles["Normal"], fontSize=9, leading=13, textColor=INK
    )

    story: list[Any] = []
    story.append(Paragraph(f"RELAY SUPPLY BRIEFING & POST-DISRUPTION REPORT", title_style))
    story.append(
        Paragraph(
            f"{org_name} | Scenario: {sim.scenario.name} (v{sim.scenario.version}) | "
            f"Dataset: {sim.dataset_version} | Horizon: {sim.horizon_label} | "
            f"Filter: {warehouse_filter or 'All Warehouses'} | Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by {generated_by}",
            sub_style,
        )
    )

    # Evidence-grounded executive summary (explicitly separates simulated vs observed)
    approved_count = sum(1 for d in decisions if d["status"] == "approved")
    total_action_cost = sum(float(d["computed_cost"]) for d in decisions if d["status"] == "approved")
    total_action_co2 = sum(float(d["computed_co2_kg"]) for d in decisions if d["status"] == "approved")

    story.append(Paragraph("1. Executive Summary (Evidence-Grounded Digest)", h2_style))
    fallback_exec = (
        f"Headline: {sim.briefing_headline} {sim.briefing_subtext} "
        f"Simulated Outcomes: Exposed revenue is INR {sim.kpis.revenue_at_risk:,.0f} across {sim.kpis.exposed_orders_count} exposed orders; "
        f"approved mitigations project INR {sim.kpis.projected_revenue_saved:,.0f} saved against INR {sim.kpis.incremental_cost:,.0f} incremental cost. "
        f"Observed Decisions: {approved_count} approved decision(s) logged (INR {total_action_cost:,.0f} committed, {total_action_co2:,.1f} kg CO2e)."
    )
    exec_text, exec_mode = polish_grounded_text(
        "Write a concise 3-sentence executive summary separating simulated projections from observed human decisions using only the provided figures.",
        {
            "headline": sim.briefing_headline,
            "revenue_at_risk": sim.kpis.revenue_at_risk,
            "projected_saved": sim.kpis.projected_revenue_saved,
            "incremental_cost": sim.kpis.incremental_cost,
            "exposed_orders": sim.kpis.exposed_orders_count,
            "approved_decisions_count": approved_count,
            "observed_cost": total_action_cost,
            "observed_co2_kg": total_action_co2,
        },
        fallback_exec,
    )
    story.append(Paragraph(f"<i>Basis: {exec_mode}</i><br/>{exec_text}", body_style))
    story.append(Spacer(1, 6))

    # 2. KPI Summary Table
    story.append(Paragraph("2. Simulated Financial & Carbon Ledger (INR / kg CO2e)", h2_style))
    kpi_data = [
        ["Metric", "Simulated Value", "Basis / Separation"],
        ["Revenue at Risk (No Action)", f"INR {sim.kpis.revenue_at_risk:,.0f}", "Simulated finished-product unfulfilled demand"],
        ["Projected Revenue Saved", f"INR {sim.kpis.projected_revenue_saved:,.0f}", "Simulated delta vs no-action baseline"],
        ["Committed Action Cost", f"INR {sim.kpis.incremental_cost:,.0f}", "Observed from approved decision records"],
        ["Products at Risk", f"{sim.kpis.products_at_risk_count} / {sim.kpis.total_products_count}", "Simulated Critical/High risk products"],
        ["Total Freight CO2e (Action)", f"{sim.kpis.total_co2_kg_action:,.1f} kg CO2e", "Baseline inbound + approved mitigation freight"],
    ]
    t_kpi = Table(kpi_data, colWidths=[60 * mm, 45 * mm, 73 * mm])
    t_kpi.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), PETROL),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, RULE_COLOR),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER_ALT]),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(t_kpi)

    # 3. Product Runways (Simulated)
    story.append(Paragraph("3. Simulated Product Stock Runways", h2_style))
    runway_rows = [["SKU", "WH", "Risk", "First Shortage (No Action)", "Unfulfilled (No Act)", "Unfulfilled (With Act)", "Exposed Rev (INR)"]]
    for r in sim.product_runways:
        if warehouse_filter and r.warehouse_code != warehouse_filter:
            continue
        runway_rows.append(
            [
                r.sku,
                r.warehouse_code,
                r.risk_level,
                r.first_unfulfilled_demand_date or "None in horizon",
                f"{r.total_unfulfilled_units:g}",
                f"{r.action_unfulfilled_units:g}",
                f"{r.exposed_revenue:,.0f}",
            ]
        )
    t_run = Table(runway_rows, colWidths=[30 * mm, 20 * mm, 18 * mm, 38 * mm, 24 * mm, 24 * mm, 24 * mm])
    t_run.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), INK),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("GRID", (0, 0), (-1, -1), 0.4, RULE_COLOR),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER_ALT]),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(t_run)

    # 4. Observed Decisions Log
    story.append(Paragraph("4. Observed Decisions & Authorization Audit", h2_style))
    dec_rows = [["Option", "SKU / WH", "Qty", "Mode", "Cost (INR)", "CO2e (kg)", "Status / Authority"]]
    filtered_decs = [d for d in decisions if not warehouse_filter or d["target_warehouse"] == warehouse_filter]
    if not filtered_decs:
        dec_rows.append(["No decisions recorded for active scenario", "-", "-", "-", "-", "-", "-"])
    else:
        for d in filtered_decs:
            dec_rows.append(
                [
                    d["option_label"][:32],
                    f"{d['sku']} / {d['target_warehouse']}",
                    f"{d['qty']:g}",
                    d["transport_mode"],
                    f"{d['computed_cost']:,.0f}",
                    f"{d['computed_co2_kg']:,.1f}",
                    f"{d['status']} ({d['required_role']})",
                ]
            )
    t_dec = Table(dec_rows, colWidths=[46 * mm, 32 * mm, 14 * mm, 16 * mm, 22 * mm, 20 * mm, 28 * mm])
    t_dec.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), EVERGREEN),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                ("GRID", (0, 0), (-1, -1), 0.4, RULE_COLOR),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER_ALT]),
                ("PADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(t_dec)

    # 5. Assumptions & Event Timeline
    story.append(Paragraph("5. Active Disruption Assumptions & Event Combination", h2_style))
    story.append(Paragraph(sim.overlapping_events_explanation, body_style))

    doc.build(story)
    return buf.getvalue()
