"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Download,
  RefreshCw,
  Upload,
} from "lucide-react";
import { StockRunway } from "@/components/StockRunway";
import { UniversalDatasetPanel } from "@/components/UniversalDatasetPanel";
import {
  BeforeAfterInventoryChart,
  DisruptionNetworkGraph,
  GanttAndGauges,
  GeographicNetworkMap,
  ProductWeekHeatmap,
} from "@/components/SupplyVisuals";
import { api, downloadBlankTemplate } from "@/lib/api";
import { formatCurrency, formatPlural, formatShortDate, t } from "@/lib/i18n";
import type {
  InspectorTarget,
  Locale,
  ProductRunway,
  SimulationResult,
  UniversalDisruptionAnalysis,
} from "@/lib/types";

interface OverviewViewProps {
  simulation: SimulationResult;
  locale: Locale;
  selectedInspector: InspectorTarget | null;
  onInspect: (target: InspectorTarget) => void;
  onNavigate: (tab: string) => void;
  onSimulationUpdated: (sim: SimulationResult) => void;
  universalAnalysis?: UniversalDisruptionAnalysis | null;
  onUniversalAnalysisChange?: (next: UniversalDisruptionAnalysis) => void;
}

export function OverviewView({
  simulation,
  locale,
  selectedInspector,
  onInspect,
  onNavigate,
  onSimulationUpdated,
  universalAnalysis,
  onUniversalAnalysisChange,
}: OverviewViewProps) {
  const [orderFilter, setOrderFilter] = useState<"all" | "late">("all");
  const [showManualForm, setShowManualForm] = useState(
    simulation.workspace_stage === "empty"
  );
  const [dailyBriefing, setDailyBriefing] = useState<{
    headline: string;
    summary: string;
    mode: string;
  } | null>(null);
  const [mapboxToken, setMapboxToken] = useState<string | null>(null);

  // Manual entry form state
  const [sku, setSku] = useState("MOTOR-100");
  const [whCode, setWhCode] = useState("WH-MAIN");
  const [onHand, setOnHand] = useState("100");
  const [dailyDemand, setDailyDemand] = useState("20");
  const [startDate, setStartDate] = useState("2026-10-01");
  const [unitPrice, setUnitPrice] = useState("");
  const [savingManual, setSavingManual] = useState(false);
  const [manualErr, setManualErr] = useState<string | null>(null);
  const [rerunning, setRerunning] = useState(false);

  const { kpis, scenario } = simulation;
  const staleSources = simulation.data_sources.filter((s) => s.status === "stale");

  useEffect(() => {
    api
      .getDailyBriefing()
      .then((b) => setDailyBriefing(b))
      .catch(() => {});
    api
      .getPublicConfig()
      .then((c) => setMapboxToken(c.mapbox_public_token))
      .catch(() => {});
  }, [simulation.dataset_version, simulation.scenario.version]);

  async function handleManualSubmit(e: React.FormEvent) {
    e.preventDefault();
    setManualErr(null);
    setSavingManual(true);
    try {
      const updated = await api.manualStockEntry({
        sku,
        warehouse_code: whCode,
        on_hand_qty: parseFloat(onHand) || 0,
        daily_demand: parseFloat(dailyDemand) || 1,
        start_date: startDate,
        selling_price: unitPrice ? parseFloat(unitPrice) : undefined,
      });
      onSimulationUpdated(updated);
      setShowManualForm(false);
    } catch (err) {
      setManualErr((err as Error).message);
    } finally {
      setSavingManual(false);
    }
  }

  async function handleQuickStockUpdate(runway: ProductRunway, nextStock: number) {
    const updated = await api.manualStockEntry({
      sku: runway.sku,
      warehouse_code: runway.warehouse_code,
      on_hand_qty: Math.max(0, nextStock),
      daily_demand: runway.avg_daily_demand || 1,
      start_date: scenario.horizon_start,
    });
    onSimulationUpdated(updated);
  }

  // STAGE 1: EMPTY WORKSPACE — "Start with your stock"
  if (simulation.workspace_stage === "empty") {
    return (
      <div className="mx-auto max-w-3xl space-y-6 py-4">
        <header className="supply-card p-5">
          <div className="font-mono-tabular text-[11px] uppercase tracking-wider text-[var(--ink-muted)]">
            Workspace ready · Dataset {simulation.dataset_version}
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight text-[var(--ink)]">
            Start with your stock
          </h1>
          <p className="mt-1.5 text-sm text-[var(--ink-muted)]">
            Enter your SKU stock, start-of-day date, and expected daily demand to calculate days of coverage and your first unmet-demand date.
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => setShowManualForm((v) => !v)}
              className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-4 py-2 text-xs font-medium text-white hover:opacity-90"
            >
              Enter inventory
            </button>
            <button
              type="button"
              onClick={() => onNavigate("data")}
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] hover:border-[var(--petrol)]"
            >
              <Upload className="h-3.5 w-3.5" /> Upload spreadsheet
            </button>
            <button
              type="button"
              onClick={() => downloadBlankTemplate("inventory", "csv")}
              className="inline-flex items-center gap-1 text-xs text-[var(--ink-muted)] underline hover:text-[var(--petrol)]"
            >
              <Download className="h-3.5 w-3.5" /> Blank template (CSV)
            </button>
            <button
              type="button"
              onClick={() => onNavigate("integrations")}
              className="text-xs text-[var(--ink-muted)] underline hover:text-[var(--petrol)]"
            >
              Connected sources
            </button>
          </div>
        </header>

        {showManualForm && (
          <form
            onSubmit={handleManualSubmit}
            className="space-y-4 rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-5 text-xs"
          >
            <div className="font-semibold text-[var(--ink)]">
              Enter initial stock and expected daily demand
            </div>
            {manualErr && (
              <div className="rounded-[6px] border-l-2 border-l-[var(--brick)] bg-[var(--brick-soft)] px-3 py-2 text-[var(--brick)]">
                {manualErr}
              </div>
            )}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label htmlFor="m-sku" className="block text-[11px] text-[var(--ink-muted)]">
                  SKU *
                </label>
                <input
                  id="m-sku"
                  required
                  value={sku}
                  onChange={(e) => setSku(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label htmlFor="m-wh" className="block text-[11px] text-[var(--ink-muted)]">
                  Warehouse *
                </label>
                <input
                  id="m-wh"
                  required
                  value={whCode}
                  onChange={(e) => setWhCode(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label htmlFor="m-date" className="block text-[11px] text-[var(--ink-muted)]">
                  Start-of-day date *
                </label>
                <input
                  id="m-date"
                  type="date"
                  required
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label htmlFor="m-oh" className="block text-[11px] text-[var(--ink-muted)]">
                  On-hand units *
                </label>
                <input
                  id="m-oh"
                  type="number"
                  min={0}
                  step="any"
                  required
                  value={onHand}
                  onChange={(e) => setOnHand(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label htmlFor="m-dem" className="block text-[11px] text-[var(--ink-muted)]">
                  Expected daily demand *
                </label>
                <input
                  id="m-dem"
                  type="number"
                  min={0.1}
                  step="any"
                  required
                  value={dailyDemand}
                  onChange={(e) => setDailyDemand(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label htmlFor="m-price" className="block text-[11px] text-[var(--ink-muted)]">
                  Selling price (optional)
                </label>
                <input
                  id="m-price"
                  type="number"
                  min={0}
                  step="any"
                  value={unitPrice}
                  onChange={(e) => setUnitPrice(e.target.value)}
                  placeholder="Leave blank → Needs prices"
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={savingManual}
              className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-4 py-2 font-medium text-white disabled:opacity-50"
            >
              {savingManual ? "Calculating coverage…" : "Save stock and calculate coverage"}
            </button>
          </form>
        )}
      </div>
    );
  }

  // STAGE 2 & 3: COVERAGE-ONLY OR POPULATED ORDER DISPATCH BOARD
  const selectedRunwayKey =
    selectedInspector?.kind === "runway"
      ? `${selectedInspector.runway.warehouse_code}:${selectedInspector.runway.sku}`
      : undefined;

  const focusRunway: ProductRunway | undefined =
    (selectedInspector?.kind === "runway" ? selectedInspector.runway : null) ||
    simulation.product_runways.find((r) => r.risk_level === "Critical") ||
    simulation.product_runways[0];

  const eventStart = scenario.events[0]?.start_date || scenario.horizon_start;

  const dispatchOrders = [...simulation.exposed_orders]
    .filter((o) => (orderFilter === "late" ? o.days_late_no_action > 0 : true))
    .sort((a, b) => b.days_late_no_action - a.days_late_no_action || a.due_date.localeCompare(b.due_date));

  const uniqueWarehouses = Array.from(new Set(simulation.product_runways.map((r) => r.warehouse_code)));

  return (
    <div className="space-y-5">
      {universalAnalysis && onUniversalAnalysisChange && (
        <UniversalDatasetPanel
          analysis={universalAnalysis}
          onAnalysisChange={onUniversalAnalysisChange}
          canMutate={true}
        />
      )}
      {/* 1-Sentence Briefing Header + Scenario Version */}
      <header className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono-tabular text-[var(--ink-muted)]">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5">
              <span
                className={`h-2 w-2 rounded-full ${
                  simulation.is_demo_org ? "bg-[var(--amber)]" : "bg-[var(--evergreen)]"
                }`}
              />
              {simulation.is_demo_org ? "SAMPLE DATA" : "LIVE WORKSPACE"}
            </span>
            <span>·</span>
            <span>Dataset {simulation.dataset_version}</span>
            <span>·</span>
            <span>
              Sync: {simulation.last_sync_at ? simulation.last_sync_at.slice(0, 16).replace("T", " ") : "Manual"}
            </span>
            {staleSources.length > 0 && (
              <span className="rounded-[4px] border border-[var(--amber)] bg-[var(--amber-soft)] px-1.5 py-0.5 font-semibold text-[var(--amber)]">
                STALE SOURCE ({staleSources.map((s) => s.provider).join(", ")})
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-[4px] border border-[var(--petrol)] bg-[var(--petrol-soft)] px-2 py-0.5 font-medium text-[var(--petrol)]">
              {scenario.name} (v{scenario.version})
              {simulation.is_pinned_snapshot ? ` · Pinned ${simulation.pinned_dataset_version || ""}` : ""}
            </span>
            {simulation.is_pinned_snapshot && scenario.id && (
              <button
                type="button"
                disabled={rerunning}
                onClick={async () => {
                  setRerunning(true);
                  try {
                    const fresh = await api.rerunScenarioLatest(scenario.id!);
                    onSimulationUpdated(fresh);
                  } finally {
                    setRerunning(false);
                  }
                }}
                className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2 py-0.5 text-[11px] text-[var(--ink)] hover:border-[var(--petrol)]"
              >
                <RefreshCw className="h-3 w-3" /> {rerunning ? "Re-running…" : "Re-run on latest"}
              </button>
            )}
          </div>
        </div>

        {/* One-sentence AI / Deterministic Daily Briefing */}
        <button
          type="button"
          onClick={() => onInspect({ kind: "briefing" })}
          className="mt-2.5 block w-full text-left group focus:outline-none"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h1 className="text-lg font-semibold tracking-tight text-[var(--ink)] group-hover:text-[var(--petrol)] sm:text-xl">
              <span className="underline decoration-[var(--brick)] decoration-2 underline-offset-4">
                {dailyBriefing?.headline || simulation.briefing_headline}
              </span>
            </h1>
            {dailyBriefing && (
              <span className="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">
                {dailyBriefing.mode}
              </span>
            )}
          </div>
          <p className="mt-1 flex items-center gap-1.5 text-xs text-[var(--ink-muted)]">
            <span>{dailyBriefing?.summary || simulation.briefing_subtext}</span>
            <span className="inline-flex items-center gap-0.5 font-medium text-[var(--petrol)]">
              Inspect evidence <ArrowRight className="h-3 w-3" />
            </span>
          </p>
        </button>

        {/* Single Row of 4 Calm Tabular KPIs */}
        <div
          key={simulation.dataset_version}
          className="sync-flash mt-4 grid grid-cols-2 divide-y divide-[var(--border)] border-t border-[var(--border)] pt-3 text-xs sm:grid-cols-4 sm:divide-x sm:divide-y-0"
        >
          <div className="py-1 pr-3">
            <div className="text-[11px] text-[var(--ink-muted)]">{t(locale, "revenueAtRisk")}</div>
            <div className="mt-0.5 font-mono-tabular text-lg font-semibold text-[var(--brick)]">
              {simulation.needs_prices
                ? "Needs prices"
                : formatCurrency(kpis.revenue_at_risk, locale, kpis.currency)}
            </div>
          </div>
          <div className="py-1 sm:px-4">
            <div className="text-[11px] text-[var(--ink-muted)]">{t(locale, "projectedSaved")}</div>
            <div className="mt-0.5 font-mono-tabular text-lg font-semibold text-[var(--evergreen)]">
              {simulation.needs_prices
                ? "Needs prices"
                : formatCurrency(kpis.projected_revenue_saved, locale, kpis.currency)}
            </div>
          </div>
          <div className="py-1 pr-3 sm:px-4">
            <div className="text-[11px] text-[var(--ink-muted)]">{t(locale, "incrementalCost")}</div>
            <div className="mt-0.5 font-mono-tabular text-lg font-semibold text-[var(--ink)]">
              {formatCurrency(kpis.incremental_cost, locale, kpis.currency)}
            </div>
          </div>
          <div className="py-1 sm:pl-4">
            <div className="text-[11px] text-[var(--ink-muted)]">
              {simulation.needs_order_dates ? "Order risk" : t(locale, "productsAtRisk")}
            </div>
            <div className="mt-0.5 font-mono-tabular text-lg font-semibold text-[var(--ink)]">
              {simulation.needs_order_dates
                ? "Needs order dates"
                : `${kpis.products_at_risk_count} / ${kpis.total_products_count} (${formatPlural(
                    locale,
                    kpis.exposed_orders_count,
                    "orderLateOne",
                    "orderLateMany"
                  )})`}
            </div>
          </div>
        </div>
      </header>

      {/* COVERAGE-ONLY STAGE */}
      {simulation.workspace_stage === "coverage_only" && (
        <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">Stock-coverage board</h2>
              <p className="text-xs text-[var(--ink-muted)]">
                Observed stock and daily demand. Upload or add customer orders to unlock the at-risk order table.
              </p>
            </div>
            <div className="flex gap-2 text-xs">
              <button
                type="button"
                onClick={() => setShowManualForm((v) => !v)}
                className="rounded-[6px] border border-[var(--petrol)] px-2.5 py-1 font-medium text-[var(--petrol)]"
              >
                + Enter / update SKU
              </button>
              <button
                type="button"
                onClick={() => onNavigate("data")}
                className="rounded-[6px] border border-[var(--border)] px-2.5 py-1 text-[var(--ink-muted)] hover:text-[var(--ink)]"
              >
                Upload orders / BOM
              </button>
            </div>
          </div>

          {showManualForm && (
            <form
              onSubmit={handleManualSubmit}
              className="grid grid-cols-2 gap-2 border-b border-[var(--border)] bg-[var(--bg-elevated)] p-3 text-xs sm:grid-cols-6"
            >
              <input value={sku} onChange={(e) => setSku(e.target.value)} placeholder="SKU" required className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 font-mono-tabular" />
              <input value={whCode} onChange={(e) => setWhCode(e.target.value)} placeholder="Warehouse" required className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 font-mono-tabular" />
              <input type="number" min={0} step="any" value={onHand} onChange={(e) => setOnHand(e.target.value)} placeholder="On-hand" required className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 font-mono-tabular" />
              <input type="number" min={0.1} step="any" value={dailyDemand} onChange={(e) => setDailyDemand(e.target.value)} placeholder="Daily demand" required className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 font-mono-tabular" />
              <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} required className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 font-mono-tabular" />
              <button type="submit" className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1 font-medium text-white">
                Save
              </button>
            </form>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 z-10">
                <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] text-[11px] text-[var(--ink-muted)]">
                  <th className="px-3 py-2">SKU / Warehouse</th>
                  <th className="px-3 py-2 text-right">On-hand</th>
                  <th className="px-3 py-2 text-right">Daily demand</th>
                  <th className="px-3 py-2 text-right">Coverage</th>
                  <th className="px-3 py-2">First unmet demand</th>
                  <th className="px-3 py-2">Quick adjust stock</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
                {simulation.product_runways.map((r) => (
                  <tr
                    key={`${r.warehouse_code}:${r.sku}`}
                    onClick={() => onInspect({ kind: "runway", runway: r })}
                    className="h-[44px] cursor-pointer hover:bg-[var(--bg-elevated)]/60"
                  >
                    <td className="px-3 py-2 font-semibold">
                      {r.sku} <span className="font-normal text-[var(--ink-muted)]">({r.warehouse_code})</span>
                    </td>
                    <td className="px-3 py-2 text-right">{r.current_stock}u</td>
                    <td className="px-3 py-2 text-right">{r.avg_daily_demand}/d</td>
                    <td className="px-3 py-2 text-right font-semibold">{r.days_of_stock}d</td>
                    <td className="px-3 py-2 font-semibold text-[var(--brick)]">
                      {r.first_unfulfilled_demand_date
                        ? formatShortDate(r.first_unfulfilled_demand_date, locale)
                        : r.no_stockout_label}
                    </td>
                    <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          const inp = e.currentTarget.elements.namedItem("newStock") as HTMLInputElement;
                          handleQuickStockUpdate(r, parseFloat(inp.value) || 0);
                        }}
                        className="flex items-center gap-1"
                      >
                        <input
                          name="newStock"
                          type="number"
                          min={0}
                          step="any"
                          defaultValue={r.current_stock}
                          aria-label={`Update stock for ${r.sku}`}
                          className="w-20 rounded-[4px] border border-[var(--border)] bg-[var(--bg)] px-1.5 py-0.5 text-right text-xs"
                        />
                        <button
                          type="submit"
                          className="rounded-[4px] border border-[var(--petrol)] px-2 py-0.5 font-sans text-[11px] text-[var(--petrol)]"
                        >
                          Update
                        </button>
                      </form>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* POPULATED STAGE: Full-Width At-Risk Orders Table (desktop) + Stacked Cards (mobile) */}
      {simulation.workspace_stage === "populated" && (
        <section
          aria-labelledby="dispatch-board-heading"
          className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] px-4 py-2.5">
            <h2 id="dispatch-board-heading" className="text-sm font-semibold text-[var(--ink)]">
              At-risk orders ({dispatchOrders.length})
            </h2>
            <div className="flex items-center gap-2 text-xs">
              <button
                type="button"
                onClick={() => setOrderFilter("all")}
                className={`rounded-[6px] border px-2.5 py-1 text-[11px] ${
                  orderFilter === "all"
                    ? "border-[var(--petrol)] bg-[var(--petrol)] text-white"
                    : "border-[var(--border)] text-[var(--ink-muted)]"
                }`}
              >
                All orders
              </button>
              <button
                type="button"
                onClick={() => setOrderFilter("late")}
                className={`rounded-[6px] border px-2.5 py-1 text-[11px] ${
                  orderFilter === "late"
                    ? "border-[var(--brick)] bg-[var(--brick)] text-white"
                    : "border-[var(--border)] text-[var(--ink-muted)]"
                }`}
              >
                Late only ({simulation.kpis.exposed_orders_count})
              </button>
            </div>
          </div>

          {/* Mobile Stacked Order Cards */}
          <div className="divide-y divide-[var(--border)] md:hidden">
            {dispatchOrders.map((o) => {
              const isLate = o.days_late_no_action > 0;
              const projDate = isLate
                ? new Date(new Date(`${o.due_date}T00:00:00`).getTime() + o.days_late_no_action * 86400000)
                    .toISOString()
                    .slice(0, 10)
                : o.due_date;
              return (
                <div
                  key={o.order_ref}
                  onClick={() => onInspect({ kind: "order", order: o })}
                  className="p-3.5 text-xs space-y-1.5 cursor-pointer hover:bg-[var(--bg-elevated)]/60"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono-tabular font-semibold">{o.order_ref}</span>
                    <span
                      className={`inline-flex items-center gap-1.5 font-mono-tabular font-semibold ${
                        isLate ? "text-[var(--brick)]" : "text-[var(--evergreen)]"
                      }`}
                    >
                      <span
                        className={`h-2 w-2 rounded-full ${
                          isLate ? "bg-[var(--brick)]" : "bg-[var(--evergreen)]"
                        }`}
                      />
                      {isLate ? `+${o.days_late_no_action}d late` : "On time"}
                    </span>
                  </div>
                  <div className="flex items-center justify-between text-[var(--ink-muted)]">
                    <span>
                      {o.customer_name} · {o.sku} ({o.qty}u)
                    </span>
                    <span className="font-mono-tabular">Proj: {formatShortDate(projDate, locale)}</span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Desktop 44px Sticky-Header Railway Timetable Table */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 z-10">
                <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] text-[11px] text-[var(--ink-muted)]">
                  <th className="px-4 py-2">Order</th>
                  <th className="px-4 py-2">Product</th>
                  <th className="px-4 py-2">Promised</th>
                  <th className="px-4 py-2">Projected</th>
                  <th className="px-4 py-2 text-right">Status / Delay</th>
                  <th className="px-4 py-2 text-right">Review</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
                {dispatchOrders.map((o) => {
                  const isLate = o.days_late_no_action > 0;
                  const projDate = isLate
                    ? new Date(new Date(`${o.due_date}T00:00:00`).getTime() + o.days_late_no_action * 86400000)
                        .toISOString()
                        .slice(0, 10)
                    : o.due_date;
                  const isSelected =
                    selectedInspector?.kind === "order" &&
                    selectedInspector.order.order_ref === o.order_ref;

                  return (
                    <tr
                      key={o.order_ref}
                      tabIndex={0}
                      onClick={() => onInspect({ kind: "order", order: o })}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onInspect({ kind: "order", order: o });
                        }
                      }}
                      className={`h-[44px] cursor-pointer focus:outline-none focus:ring-2 focus:ring-inset focus:ring-[var(--petrol)] ${
                        isSelected ? "bg-[var(--petrol-soft)]" : "hover:bg-[var(--bg-elevated)]/65"
                      }`}
                    >
                      <td className="px-4 py-2">
                        <div className="font-semibold text-[var(--ink)]">{o.order_ref}</div>
                        <div className="font-sans text-[11px] text-[var(--ink-muted)]">{o.customer_name}</div>
                      </td>
                      <td className="px-4 py-2">
                        <div>{o.sku}</div>
                        <div className="text-[11px] text-[var(--ink-muted)]">
                          {o.qty}u · {o.warehouse_code}
                        </div>
                      </td>
                      <td className="px-4 py-2">{formatShortDate(o.due_date, locale)}</td>
                      <td className={`px-4 py-2 ${isLate ? "font-semibold text-[var(--brick)]" : ""}`}>
                        {formatShortDate(projDate, locale)}
                      </td>
                      <td className="px-4 py-2 text-right">
                        {isLate ? (
                          <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--brick)]">
                            <AlertTriangle className="h-3 w-3" />+{o.days_late_no_action}d late
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 text-[var(--evergreen)]">
                            <span className="h-2 w-2 rounded-full bg-[var(--evergreen)]" />
                            On time
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2 text-right font-sans">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            if (isLate) onNavigate("decisions");
                            else onInspect({ kind: "order", order: o });
                          }}
                          className={`rounded-[6px] border px-2.5 py-1 text-[11px] ${
                            isLate
                              ? "border-[var(--petrol)] text-[var(--petrol)] hover:bg-[var(--petrol)] hover:text-white"
                              : "border-[var(--border)] text-[var(--ink-muted)]"
                          }`}
                        >
                          {isLate ? "Review options" : "Inspect"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Signature Stock Runway */}
      <StockRunway
        runways={simulation.product_runways}
        selectedKey={selectedRunwayKey}
        onSelectRunway={(r) => onInspect({ kind: "runway", runway: r })}
        eventStartDate={eventStart}
        locale={locale}
        currency={kpis.currency}
      />

      {/* Two-Column Visual Analysis Grid */}
      <section aria-label="Visual analysis grid" className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {focusRunway && <BeforeAfterInventoryChart runway={focusRunway} locale={locale} />}

        <ProductWeekHeatmap
          cells={simulation.weekly_heatmap}
          onSelectCell={(cell) => {
            const rw = simulation.product_runways.find(
              (r) => r.sku === cell.sku && r.warehouse_code === cell.warehouse_code
            );
            if (rw) onInspect({ kind: "runway", runway: rw });
          }}
        />

        <DisruptionNetworkGraph
          graph={simulation.network_graph}
          onSelectNode={(id, kind) => {
            if (kind === "supplier") onInspect({ kind: "supplier", supplierCode: id });
            else if (kind === "order") {
              const ord = simulation.exposed_orders.find((o) => o.order_ref === id);
              if (ord) onInspect({ kind: "order", order: ord });
            } else {
              const rw = simulation.product_runways.find((r) => r.sku === id);
              if (rw) onInspect({ kind: "runway", runway: rw });
            }
          }}
        />

        <GeographicNetworkMap
          suppliers={simulation.supplier_health}
          warehouses={
            simulation.warehouses && simulation.warehouses.length > 0
              ? simulation.warehouses
              : uniqueWarehouses
          }
          mapboxToken={mapboxToken}
          onSelectSupplier={(code) => onInspect({ kind: "supplier", supplierCode: code })}
        />
      </section>

      {/* Gantt & Gauges Full Width */}
      <GanttAndGauges simulation={simulation} />
    </div>
  );
}
