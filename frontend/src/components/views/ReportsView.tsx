"use client";

import React, { useEffect, useState } from "react";
import { Download, FileText, Printer } from "lucide-react";
import { StockRunway } from "@/components/StockRunway";
import { api, downloadReportFile } from "@/lib/api";
import { formatCurrency } from "@/lib/i18n";
import type { DecisionRecord, InspectorTarget, Locale, SimulationResult } from "@/lib/types";

export function ReportsView({
  simulation,
  locale,
  onInspect,
}: {
  simulation: SimulationResult;
  locale: Locale;
  onInspect: (t: InspectorTarget) => void;
}) {
  const [decisions, setDecisions] = useState<DecisionRecord[]>([]);
  const [warehouseFilter, setWarehouseFilter] = useState<string>("");
  const [exportErr, setExportErr] = useState<string | null>(null);
  const [execSummary, setExecSummary] = useState<{ headline: string; summary: string; mode: string } | null>(null);

  useEffect(() => {
    api.listDecisions(simulation.scenario.id).then(setDecisions).catch(() => setDecisions([]));
    api.getDailyBriefing().then(setExecSummary).catch(() => setExecSummary(null));
  }, [simulation.scenario.id, simulation.scenario.version, simulation.dataset_version]);

  const warehouseOptions = Array.from(
    new Set([
      ...simulation.product_runways.map((r) => r.warehouse_code),
      ...simulation.exposed_orders.map((o) => o.warehouse_code),
    ])
  ).filter(Boolean);

  const filteredRunways = warehouseFilter
    ? simulation.product_runways.filter((r) => r.warehouse_code === warehouseFilter)
    : simulation.product_runways;

  const filteredOrders = warehouseFilter
    ? simulation.exposed_orders.filter((o) => o.warehouse_code === warehouseFilter)
    : simulation.exposed_orders;

  const filteredDecisions = warehouseFilter
    ? decisions.filter((d) => d.target_warehouse === warehouseFilter)
    : decisions;

  const approvedDecisions = filteredDecisions.filter((d) => d.status === "approved");
  const observedCost = approvedDecisions.reduce((s, d) => s + d.computed_cost, 0);
  const observedCo2 = approvedDecisions.reduce((s, d) => s + d.computed_co2_kg, 0);

  async function handleExport(fmt: "csv" | "pdf") {
    setExportErr(null);
    try {
      await downloadReportFile(fmt, simulation.scenario.id, warehouseFilter || undefined);
    } catch (e) {
      setExportErr((e as Error).message);
    }
  }

  return (
    <div className="space-y-6">
      {/* Document Toolbar (hidden when printing) */}
      <div className="no-print supply-card flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-[var(--ink)]">Post-Disruption Field Report</h1>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Printable operations brief separating simulated projections from observed human decisions.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <select
            aria-label="Filter report by warehouse"
            value={warehouseFilter}
            onChange={(e) => setWarehouseFilter(e.target.value)}
            className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2.5 py-1.5"
          >
            <option value="">All Warehouses</option>
            {warehouseOptions.map((wh) => (
              <option key={wh} value={wh}>
                {wh}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => handleExport("csv")}
            className="inline-flex items-center gap-1 border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1.5 font-medium hover:border-[var(--petrol)]"
          >
            <Download className="h-3.5 w-3.5" /> Export CSV
          </button>
          <button
            type="button"
            onClick={() => handleExport("pdf")}
            className="inline-flex items-center gap-1 border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white hover:opacity-90"
          >
            <FileText className="h-3.5 w-3.5" /> Download PDF
          </button>
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center gap-1 border border-[var(--border)] bg-[var(--bg-panel)] px-2.5 py-1.5"
          >
            <Printer className="h-3.5 w-3.5" /> Print
          </button>
        </div>
      </div>

      {exportErr && (
        <div className="border-l-2 border-l-[var(--brick)] bg-[var(--brick-soft)] px-3 py-2 text-xs text-[var(--brick)]">
          {exportErr}
        </div>
      )}

      {/* Printable Document Sheet */}
      <article className="mx-auto max-w-5xl space-y-6 rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-6 sm:p-8">
        <div className="border-b-2 border-b-[var(--ink)] pb-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2 font-mono-tabular text-[11px] uppercase tracking-wider text-[var(--ink-muted)]">
            <span>RELAY POST-DISRUPTION DISPATCH REPORT</span>
            <span>
              Scenario: {simulation.scenario.name} (v{simulation.scenario.version}) · Dataset {simulation.dataset_version}
            </span>
          </div>
          <h2 className="mt-2 text-xl font-semibold text-[var(--ink)]">
            {execSummary?.headline || simulation.briefing_headline}
          </h2>
          <p className="mt-1 text-xs text-[var(--ink-muted)]">
            Horizon: {simulation.horizon_label} · Scope: {warehouseFilter || "All Plants & Warehouses"} · Model:{" "}
            {simulation.model_version}
          </p>
          {execSummary && (
            <div className="mt-3 rounded-[6px] border border-[var(--border)] bg-[var(--bg)] p-3 text-xs">
              <div className="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">
                Executive summary ({execSummary.mode})
              </div>
              <p className="mt-1 text-[var(--ink)]">{execSummary.summary}</p>
            </div>
          )}
        </div>

        {/* Executive Digest separating Simulated vs Observed */}
        <section className="grid grid-cols-1 gap-4 border-b border-[var(--border)] pb-5 sm:grid-cols-2">
          <div className="border-l-2 border-l-[var(--petrol)] pl-3 text-xs">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--petrol)]">
              Simulated Outcomes (Model Projection)
            </div>
            <p className="mt-1 leading-relaxed text-[var(--ink)]">
              Without mitigation, exposed finished-product revenue is{" "}
              <strong className="font-mono-tabular">
                {simulation.needs_prices
                  ? "Needs prices"
                  : formatCurrency(simulation.kpis.revenue_at_risk, locale, simulation.kpis.currency)}
              </strong>{" "}
              across {simulation.kpis.exposed_orders_count} customer orders. Approved scenario decisions project{" "}
              <strong className="font-mono-tabular text-[var(--evergreen)]">
                {simulation.needs_prices
                  ? "Needs prices"
                  : formatCurrency(simulation.kpis.projected_revenue_saved, locale, simulation.kpis.currency)}
              </strong>{" "}
              revenue saved.
            </p>
          </div>
          <div className="border-l-2 border-l-[var(--evergreen)] pl-3 text-xs">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--evergreen)]">
              Observed Results (Recorded Decisions)
            </div>
            <p className="mt-1 leading-relaxed text-[var(--ink)]">
              {approvedDecisions.length} approved decision(s) logged with committed incremental expenditure of{" "}
              <strong className="font-mono-tabular">{formatCurrency(observedCost, locale)}</strong> and incremental
              freight emissions of <strong className="font-mono-tabular">{observedCo2.toFixed(1)} kg CO₂e</strong>.
            </p>
          </div>
        </section>

        {/* Stock Runway Recurring Visual Language */}
        <StockRunway
          runways={filteredRunways}
          onSelectRunway={(r) => onInspect({ kind: "runway", runway: r })}
          eventStartDate={simulation.scenario.events[0]?.start_date || simulation.scenario.horizon_start}
          locale={locale}
          currency={simulation.kpis.currency}
        />

        {/* Order Exposure Ledger */}
        <section className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[var(--ink)]">
            Customer Order Exposure Schedule (Simulated)
          </h3>
          <table className="w-full text-left text-xs font-mono-tabular">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                <th className="py-1.5">Order</th>
                <th className="py-1.5">Customer / SKU</th>
                <th className="py-1.5">Due</th>
                <th className="py-1.5 text-right">Qty</th>
                <th className="py-1.5 text-right">No-Action Delay</th>
                <th className="py-1.5 text-right">With-Action Delay</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]/60">
              {filteredOrders.map((o) => (
                <tr key={o.order_ref}>
                  <td className="py-1.5 font-semibold">{o.order_ref}</td>
                  <td className="py-1.5 font-sans">
                    {o.customer_name} · <span className="font-mono-tabular">{o.sku}</span>
                  </td>
                  <td className="py-1.5">{o.due_date}</td>
                  <td className="py-1.5 text-right">{o.qty}u</td>
                  <td className="py-1.5 text-right text-[var(--brick)]">
                    {o.days_late_no_action > 0 ? `${o.days_late_no_action}d (${o.late_units_no_action}u)` : "On time"}
                  </td>
                  <td className="py-1.5 text-right text-[var(--evergreen)]">
                    {o.days_late_with_action > 0 ? `${o.days_late_with_action}d` : "On time"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        {/* Event & Cost Assumptions */}
        <section className="border-t border-[var(--border)] pt-4 text-xs text-[var(--ink-muted)]">
          <div className="font-semibold text-[var(--ink)]">Assumptions & Event Combination</div>
          <p className="mt-1">{simulation.overlapping_events_explanation}</p>
        </section>
      </article>
    </div>
  );
}
