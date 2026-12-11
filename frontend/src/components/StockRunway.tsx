"use client";

import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  CheckCircle2,
  PieChart as PieChartIcon,
  Table2,
  TrendingUp,
} from "lucide-react";
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { formatCurrency, formatShortDate, t } from "@/lib/i18n";
import type { Locale, ProductRunway } from "@/lib/types";

interface StockRunwayProps {
  runways: ProductRunway[];
  selectedKey?: string;
  onSelectRunway: (runway: ProductRunway) => void;
  eventStartDate?: string;
  locale: Locale;
  currency: string;
  versionBadge?: number;
}

const SLICE_PALETTE = [
  "#1D5CE6",
  "#DC2626",
  "#F59E0B",
  "#10B981",
  "#6366F1",
  "#0EA5E9",
  "#EC4899",
  "#8B5CF6",
];

const RISK_COLORS: Record<string, string> = {
  Critical: "#DC2626",
  High: "#F59E0B",
  Medium: "#2563EB",
  Low: "#16A34A",
};

function rowId(r: ProductRunway): string {
  return `${r.warehouse_code}:${r.sku}`;
}

export function StockRunway({
  runways,
  selectedKey,
  onSelectRunway,
  eventStartDate,
  locale,
  currency,
  versionBadge,
}: StockRunwayProps) {
  const [showTable, setShowTable] = useState(false);
  const [pieMode, setPieMode] = useState<"exposure" | "risk">("exposure");
  const [focusKey, setFocusKey] = useState<string>(selectedKey || "ALL");
  const [barPage, setBarPage] = useState(0);
  const [barWhFilter, setBarWhFilter] = useState<string>("ALL");

  const warehousesList = useMemo(
    () => Array.from(new Set(runways.map((r) => r.warehouse_code))).sort(),
    [runways]
  );

  React.useEffect(() => {
    setBarPage(0);
  }, [runways.length, barWhFilter]);

  const dates = runways[0]?.series.map((s) => s.date) ?? [];
  const startRuleDate = eventStartDate || dates[0];

  const activeRunway = useMemo(
    () => runways.find((r) => rowId(r) === (selectedKey || focusKey)) || null,
    [runways, selectedKey, focusKey]
  );

  // Pie 1 data: Exposed Revenue (falls back to Current Stock units if all revenue = 0) OR Risk Level Mix
  const totalExposedRevenue = useMemo(
    () => runways.reduce((acc, r) => acc + Math.max(0, Number(r.exposed_revenue || 0)), 0),
    [runways]
  );

  const pieData = useMemo(() => {
    if (pieMode === "risk") {
      const counts: Record<string, number> = { Critical: 0, High: 0, Medium: 0, Low: 0 };
      for (const r of runways) {
        counts[r.risk_level] = (counts[r.risk_level] || 0) + 1;
      }
      return Object.entries(counts)
        .filter(([, count]) => count > 0)
        .map(([name, value]) => ({
          key: name,
          name,
          value,
          color: RISK_COLORS[name] || "#64748B",
          sub: `${value} SKU${value === 1 ? "" : "s"}`,
          runway: runways.find((r) => r.risk_level === name) || null,
        }));
    }

    const useRevenue = totalExposedRevenue > 0;
    const rawItems = runways
      .map((r) => {
        const val = useRevenue
          ? Math.max(0, Number(r.exposed_revenue || 0))
          : Math.max(0, Number(r.current_stock || 0));
        return {
          key: rowId(r),
          name: `${r.sku} (${r.warehouse_code})`,
          value: val,
          sub: useRevenue
            ? formatCurrency(val, locale, currency)
            : `${Math.round(val)} ${r.unit || "u"}`,
          runway: r,
        };
      })
      .filter((x) => x.value > 0)
      .sort((a, b) => b.value - a.value);

    if (rawItems.length === 0) {
      const top = runways.slice(0, 6).map((r, idx) => ({
        key: rowId(r),
        name: `${r.sku} (${r.warehouse_code})`,
        value: 1,
        color: SLICE_PALETTE[idx % SLICE_PALETTE.length],
        sub: `${r.days_of_stock}d stock`,
        runway: r,
      }));
      return top;
    }

    const MAX_SLICES = 6;
    if (rawItems.length <= MAX_SLICES) {
      return rawItems.map((it, idx) => ({
        ...it,
        color: SLICE_PALETTE[idx % SLICE_PALETTE.length],
      }));
    }

    const head = rawItems.slice(0, MAX_SLICES).map((it, idx) => ({
      ...it,
      color: SLICE_PALETTE[idx % SLICE_PALETTE.length],
    }));
    const tail = rawItems.slice(MAX_SLICES);
    const tailSum = tail.reduce((acc, x) => acc + x.value, 0);
    return [
      ...head,
      {
        key: "__OTHER__",
        name: `Other (${tail.length} items)`,
        value: tailSum,
        color: "#64748B",
        sub: useRevenue
          ? formatCurrency(tailSum, locale, currency)
          : `${Math.round(tailSum)} u`,
        runway: null,
      },
    ];
  }, [runways, pieMode, totalExposedRevenue, locale, currency]);

  const pieTotalValue = useMemo(
    () => pieData.reduce((acc, d) => acc + d.value, 0) || 1,
    [pieData]
  );

  // Bar Chart data: sorted by highest shortfall / lowest days cover, paginated 8 SKUs at a time for clean readability
  const sortedBarPool = useMemo(() => {
    const filtered =
      barWhFilter === "ALL"
        ? runways
        : runways.filter((r) => r.warehouse_code === barWhFilter);
    return [...filtered]
      .sort(
        (a, b) =>
          b.total_unfulfilled_units - a.total_unfulfilled_units ||
          a.days_of_stock - b.days_of_stock ||
          a.sku.localeCompare(b.sku)
      )
      .map((r) => {
        const cleanSku = r.sku.replace(/^PUMP-/, "");
        const cleanWh = r.warehouse_code.replace(/^WH-/, "");
        const rawShort = warehousesList.length > 1 ? `${cleanSku} · ${cleanWh}` : cleanSku;
        const shortLabel = rawShort.length > 14 ? `${rawShort.slice(0, 13)}…` : rawShort;
        return {
          key: rowId(r),
          label: `${r.sku} (${r.warehouse_code})`,
          shortLabel,
          currentStock: Math.round(r.current_stock),
          safetyStock: Math.round(r.safety_stock),
          shortfallNoAction: Math.round(r.total_unfulfilled_units),
          shortfallWithAction: Math.round(r.action_unfulfilled_units),
          daysOfStock: r.days_of_stock,
          runway: r,
        };
      });
  }, [runways, barWhFilter, warehousesList.length]);

  const BAR_PAGE_SIZE = 8;
  const totalBarPages = Math.max(1, Math.ceil(sortedBarPool.length / BAR_PAGE_SIZE));
  const safeBarPage = Math.min(barPage, totalBarPages - 1);
  const barData = useMemo(
    () => sortedBarPool.slice(safeBarPage * BAR_PAGE_SIZE, (safeBarPage + 1) * BAR_PAGE_SIZE),
    [sortedBarPool, safeBarPage]
  );

  // Trajectory Line/Area Chart data (either specific SKU or aggregate across all runways)
  const trajectoryData = useMemo(() => {
    if (activeRunway) {
      return activeRunway.series.map((pt) => ({
        rawDate: pt.date,
        date: formatShortDate(pt.date, locale),
        noActionStock: Math.round(pt.closing_stock),
        withActionStock: Math.round(pt.action_closing_stock),
        demand: Math.round(pt.demand),
        arrivals: Math.round(pt.arrivals),
        unfulfilled: Math.round(pt.unfulfilled_demand),
        safetyStock: Math.round(pt.safety_stock),
      }));
    }

    return dates.map((d, idx) => {
      let noActionStock = 0;
      let withActionStock = 0;
      let demand = 0;
      let arrivals = 0;
      let unfulfilled = 0;
      let safetyStock = 0;
      for (const r of runways) {
        const pt = r.series[idx];
        if (!pt) continue;
        noActionStock += Number(pt.closing_stock || 0);
        withActionStock += Number(pt.action_closing_stock || 0);
        demand += Number(pt.demand || 0);
        arrivals += Number(pt.arrivals || 0);
        unfulfilled += Number(pt.unfulfilled_demand || 0);
        safetyStock += Number(pt.safety_stock || 0);
      }
      return {
        rawDate: d,
        date: formatShortDate(d, locale),
        noActionStock: Math.round(noActionStock),
        withActionStock: Math.round(withActionStock),
        demand: Math.round(demand),
        arrivals: Math.round(arrivals),
        unfulfilled: Math.round(unfulfilled),
        safetyStock: Math.round(safetyStock),
      };
    });
  }, [activeRunway, dates, runways, locale]);

  const startRuleLabel = useMemo(() => {
    const match = trajectoryData.find((d) => d.rawDate === startRuleDate);
    return match?.date;
  }, [trajectoryData, startRuleDate]);

  const safetyRefValue = useMemo(() => {
    if (activeRunway) return Math.round(activeRunway.safety_stock);
    return runways.reduce((acc, r) => acc + Math.round(r.safety_stock || 0), 0);
  }, [activeRunway, runways]);

  if (!runways.length) {
    return (
      <div className="supply-card p-6 text-sm text-[var(--ink-muted)]">
        No product runway records available for the current filter.
      </div>
    );
  }

  return (
    <section aria-labelledby="stock-runway-heading" className="supply-card overflow-hidden">
      {/* Header */}
      <div className="border-b border-[var(--border)] px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2
              id="stock-runway-heading"
              className="text-[17px] font-bold tracking-tight text-[var(--ink)]"
            >
              Stock &amp; Risk Visualizations
            </h2>
            <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
              Interactive distribution pie chart, SKU stock vs. shortage bars, and daily inventory trajectory.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {typeof versionBadge === "number" && (
              <div className="flex items-center gap-1 text-xs">
                {[versionBadge, Math.max(1, versionBadge - 1), Math.max(1, versionBadge - 2), 1]
                  .filter((v, i, a) => a.indexOf(v) === i)
                  .map((ver, idx) => (
                    <span
                      key={ver}
                      className={`rounded-[8px] border px-2.5 py-1 font-mono-tabular text-[11px] font-semibold ${
                        idx === 0
                          ? "border-[#1D5CE6] bg-[#1D5CE6] text-white shadow-sm"
                          : "border-[var(--border)] bg-[var(--bg-panel)] text-[var(--ink-muted)]"
                      }`}
                    >
                      v{ver}
                    </span>
                  ))}
              </div>
            )}
            <button
              type="button"
              onClick={() => setShowTable((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--petrol)] hover:text-[var(--petrol)]"
            >
              <Table2 className="h-3.5 w-3.5" />
              {showTable ? "Hide table" : "Accessible table"}
            </button>
          </div>
        </div>
      </div>

      {/* Top Row: Pie Chart + Comparative Bar Graph */}
      <div className="grid grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        {/* Card 1: Pie / Donut Chart */}
        <div className="rounded-[12px] border border-[var(--border)] bg-[var(--bg)]/45 p-4 lg:col-span-5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold text-[var(--ink)]">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-[#EBF2FF] text-[#1D5CE6] dark:bg-blue-500/20 dark:text-[#60A5FA]">
                <PieChartIcon className="h-3.5 w-3.5" />
              </span>
              <span>
                {pieMode === "risk"
                  ? "Portfolio Risk Mix"
                  : totalExposedRevenue > 0
                  ? "Revenue at Risk Share"
                  : "Current Stock Distribution"}
              </span>
            </div>

            <div className="inline-flex rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setPieMode("exposure")}
                className={`rounded-[6px] px-2 py-0.5 font-medium transition-colors ${
                  pieMode === "exposure"
                    ? "bg-[#1D5CE6] text-white"
                    : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                }`}
              >
                {totalExposedRevenue > 0 ? "Revenue" : "Stock"}
              </button>
              <button
                type="button"
                onClick={() => setPieMode("risk")}
                className={`rounded-[6px] px-2 py-0.5 font-medium transition-colors ${
                  pieMode === "risk"
                    ? "bg-[#1D5CE6] text-white"
                    : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                }`}
              >
                Risk Tier
              </button>
            </div>
          </div>

          <div className="relative h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={pieData}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={48}
                  outerRadius={76}
                  paddingAngle={3}
                  isAnimationActive={false}
                  onClick={(entry: { runway?: ProductRunway | null }) => {
                    if (entry?.runway) {
                      setFocusKey(rowId(entry.runway));
                      onSelectRunway(entry.runway);
                    }
                  }}
                >
                  {pieData.map((entry) => (
                    <Cell
                      key={entry.key}
                      fill={entry.color}
                      stroke="var(--bg-panel)"
                      strokeWidth={2}
                      className="cursor-pointer"
                    />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(value, _name, item) => {
                    const num = Number(Array.isArray(value) ? value[0] : value || 0);
                    const pct = Math.round((num / pieTotalValue) * 100);
                    const label =
                      pieMode === "risk"
                        ? `${num} SKU${num === 1 ? "" : "s"} (${pct}%)`
                        : totalExposedRevenue > 0
                        ? `${formatCurrency(num, locale, currency)} (${pct}%)`
                        : `${num} units (${pct}%)`;
                    const payloadName = (item as { payload?: { name?: string } } | undefined)?.payload?.name || "";
                    return [label, String(payloadName)];
                  }}
                  contentStyle={{
                    backgroundColor: "var(--bg-panel)",
                    border: "1px solid var(--border)",
                    borderRadius: "8px",
                    fontSize: "11px",
                    color: "var(--ink)",
                  }}
                />
              </PieChart>
            </ResponsiveContainer>

            {/* Center Donut Readout */}
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                {pieMode === "risk" ? "Total SKUs" : totalExposedRevenue > 0 ? "Exposed" : "On Hand"}
              </span>
              <span className="font-mono-tabular text-sm font-bold text-[var(--ink)]">
                {pieMode === "risk"
                  ? `${runways.length}`
                  : totalExposedRevenue > 0
                  ? formatCurrency(totalExposedRevenue, locale, currency)
                  : `${Math.round(pieTotalValue)}u`}
              </span>
            </div>
          </div>

          {/* Interactive Legend Chips */}
          <div className="mt-1 space-y-1.5">
            {pieData.slice(0, 7).map((entry) => {
              const pct = Math.round((entry.value / pieTotalValue) * 100);
              const isSelected = entry.runway && rowId(entry.runway) === (selectedKey || focusKey);
              return (
                <button
                  key={entry.key}
                  type="button"
                  onClick={() => {
                    if (entry.runway) {
                      setFocusKey(rowId(entry.runway));
                      onSelectRunway(entry.runway);
                    }
                  }}
                  className={`flex w-full items-center justify-between rounded-[8px] px-2 py-1 text-left text-[11px] transition-colors ${
                    isSelected
                      ? "bg-[#EBF2FF] font-semibold text-[#1D4ED8] dark:bg-blue-500/20 dark:text-blue-200"
                      : "hover:bg-[var(--bg-panel)]"
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ backgroundColor: entry.color }}
                    />
                    <span className="truncate text-[var(--ink)]">{entry.name}</span>
                  </span>
                  <span className="shrink-0 font-mono-tabular text-[var(--ink-muted)]">
                    {entry.sub} · {pct}%
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Card 2: Grouped Bar Graph — Current Stock vs Safety Buffer vs Shortage */}
        <div className="flex flex-col rounded-[12px] border border-[var(--border)] bg-[var(--bg)]/45 p-4 lg:col-span-7">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs font-bold text-[var(--ink)]">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-[#EBF2FF] text-[#1D5CE6] dark:bg-blue-500/20 dark:text-[#60A5FA]">
                <BarChart3 className="h-3.5 w-3.5" />
              </span>
              <span>
                Inventory vs. Safety Stock &amp; Shortfall
                {sortedBarPool.length > BAR_PAGE_SIZE ? ` (Top ${barData.length} of ${sortedBarPool.length})` : ""}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              {warehousesList.length > 1 && (
                <select
                  aria-label="Filter bar chart by warehouse"
                  value={barWhFilter}
                  onChange={(e) => setBarWhFilter(e.target.value)}
                  className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-0.5 text-[11px] text-[var(--ink)]"
                >
                  <option value="ALL">All locations ({warehousesList.length})</option>
                  {warehousesList.map((wh) => (
                    <option key={wh} value={wh}>
                      {wh}
                    </option>
                  ))}
                </select>
              )}
              {totalBarPages > 1 && (
                <div className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-1.5 py-0.5">
                  <button
                    type="button"
                    disabled={safeBarPage === 0}
                    onClick={() => setBarPage((p) => Math.max(0, p - 1))}
                    className="px-1 font-semibold text-[var(--ink)] disabled:opacity-35"
                  >
                    ‹
                  </button>
                  <span className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                    {safeBarPage + 1}/{totalBarPages}
                  </span>
                  <button
                    type="button"
                    disabled={safeBarPage >= totalBarPages - 1}
                    onClick={() => setBarPage((p) => Math.min(totalBarPages - 1, p + 1))}
                    className="px-1 font-semibold text-[var(--ink)] disabled:opacity-35"
                  >
                    ›
                  </button>
                </div>
              )}
            </div>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={barData}
                margin={{ top: 16, right: 14, left: 4, bottom: 26 }}
                barCategoryGap="22%"
                onClick={(state) => {
                  const activePayload = state?.activePayload?.[0]?.payload as
                    | { runway?: ProductRunway }
                    | undefined;
                  if (activePayload?.runway) {
                    setFocusKey(rowId(activePayload.runway));
                    onSelectRunway(activePayload.runway);
                  }
                }}
              >
                <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="shortLabel"
                  tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
                  interval={0}
                  angle={-22}
                  textAnchor="end"
                  height={52}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
                  unit="u"
                  width={48}
                  domain={[0, (dataMax: number) => Math.max(10, Math.ceil(dataMax * 1.15))]}
                />
                <Tooltip
                  formatter={(value, name) => [
                    `${Array.isArray(value) ? value[0] : value ?? 0} units`,
                    String(name || ""),
                  ]}
                  labelFormatter={(_label, payload) =>
                    String((payload?.[0]?.payload as { label?: string } | undefined)?.label || _label || "")
                  }
                  contentStyle={{
                    backgroundColor: "var(--bg-panel)",
                    border: "1px solid var(--border)",
                    borderRadius: "8px",
                    fontSize: "11px",
                    color: "var(--ink)",
                  }}
                />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                <Bar
                  dataKey="currentStock"
                  name="Current Stock"
                  fill="#1D5CE6"
                  maxBarSize={28}
                  radius={[4, 4, 0, 0]}
                  isAnimationActive={false}
                />
                <Bar
                  dataKey="safetyStock"
                  name="Safety Buffer"
                  fill="#F59E0B"
                  maxBarSize={28}
                  radius={[4, 4, 0, 0]}
                  isAnimationActive={false}
                />
                <Bar
                  dataKey="shortfallNoAction"
                  name="Unfulfilled Shortfall"
                  fill="#DC2626"
                  maxBarSize={28}
                  radius={[4, 4, 0, 0]}
                  isAnimationActive={false}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>

          {/* Quick SKU Risk Status Pills (top 6 prioritized so large catalogs stay compact) */}
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {sortedBarPool.slice(0, 6).map((item) => {
              const r = item.runway;
              const key = item.key;
              const isSelected = key === (selectedKey || focusKey);
              const isShort = Boolean(r.first_unfulfilled_demand_date);
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => {
                    setFocusKey(key);
                    onSelectRunway(r);
                  }}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] transition-colors ${
                    isSelected
                      ? "border-[#1D5CE6] bg-[#EBF2FF] font-semibold text-[#1D4ED8] dark:bg-blue-500/20 dark:text-blue-200"
                      : "border-[var(--border)] bg-[var(--bg-panel)] text-[var(--ink)] hover:border-[#1D5CE6]"
                  }`}
                >
                  {isShort ? (
                    <AlertTriangle className="h-3 w-3 text-[#DC2626]" />
                  ) : (
                    <CheckCircle2 className="h-3 w-3 text-[#16A34A]" />
                  )}
                  <span className="font-mono-tabular">
                    {r.sku} ({r.warehouse_code})
                  </span>
                  <span className="text-[10px] text-[var(--ink-muted)]">{r.days_of_stock}d</span>
                </button>
              );
            })}
            {sortedBarPool.length > 6 && (
              <span className="px-1 text-[11px] text-[var(--ink-muted)]">
                +{sortedBarPool.length - 6} more (use arrows or table)
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Bottom Row: Full-Width Daily Stock & Action Recovery Trajectory Graph */}
      <div className="border-t border-[var(--border)] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold text-[var(--ink)]">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-[#DCFCE7] text-[#15803D] dark:bg-emerald-500/20 dark:text-emerald-300">
                <TrendingUp className="h-3.5 w-3.5" />
              </span>
              <span>
                Daily Inventory Trajectory —{" "}
                {activeRunway
                  ? `${activeRunway.sku} (${activeRunway.warehouse_code})`
                  : "All Monitored SKUs Combined"}
              </span>
            </div>
            <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
              Red area = Projected stock without action · Green line = With recovery action · Dashed blue = Daily demand
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setFocusKey("ALL")}
              className={`rounded-[8px] border px-2.5 py-1 text-[11px] font-medium ${
                !activeRunway
                  ? "border-[#1D5CE6] bg-[#1D5CE6] text-white"
                  : "border-[var(--border)] bg-[var(--bg-panel)] text-[var(--ink-muted)] hover:text-[var(--ink)]"
              }`}
            >
              All SKUs
            </button>
            {runways.length <= 6 ? (
              runways.map((r) => {
                const key = rowId(r);
                const active = activeRunway && rowId(activeRunway) === key;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setFocusKey(key)}
                    className={`rounded-[8px] border px-2.5 py-1 font-mono-tabular text-[11px] ${
                      active
                        ? "border-[#1D5CE6] bg-[#1D5CE6] text-white font-semibold"
                        : "border-[var(--border)] bg-[var(--bg-panel)] text-[var(--ink-muted)] hover:text-[var(--ink)]"
                    }`}
                  >
                    {r.sku} ({r.warehouse_code})
                  </button>
                );
              })
            ) : (
              <select
                aria-label="Select SKU trajectory"
                value={activeRunway ? rowId(activeRunway) : "ALL"}
                onChange={(e) => setFocusKey(e.target.value)}
                className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] px-2.5 py-1 text-[11px] font-medium text-[var(--ink)]"
              >
                <option value="ALL">All SKUs ({runways.length})</option>
                {sortedBarPool.map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.runway.sku} ({item.runway.warehouse_code}) · {item.daysOfStock}d
                  </option>
                ))}
              </select>
            )}
            {activeRunway && (
              <button
                type="button"
                onClick={() => onSelectRunway(activeRunway)}
                className="inline-flex items-center gap-1 rounded-[8px] border border-[#1D5CE6] bg-[#EBF2FF] px-2.5 py-1 text-[11px] font-semibold text-[#1D4ED8] hover:bg-[#DBEAFE] dark:border-blue-400/40 dark:bg-blue-500/20 dark:text-blue-200 dark:hover:bg-blue-500/30"
              >
                Inspect math <ArrowUpRight className="h-3 w-3" />
              </button>
            )}
          </div>
        </div>

        <div className="h-64 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={trajectoryData} margin={{ top: 24, right: 20, left: 4, bottom: 6 }}>
              <defs>
                <linearGradient id="stockNoActionGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#EF4444" stopOpacity={0.22} />
                  <stop offset="95%" stopColor="#EF4444" stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="date"
                tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
                minTickGap={22}
              />
              <YAxis
                tick={{ fontSize: 10, fill: "var(--ink-muted)" }}
                unit="u"
                width={50}
                domain={[0, (dataMax: number) => Math.max(10, Math.ceil(dataMax * 1.14))]}
              />
              <Tooltip
                formatter={(value, name) => [
                  `${Array.isArray(value) ? value[0] : value ?? 0} units`,
                  String(name || ""),
                ]}
                contentStyle={{
                  backgroundColor: "var(--bg-panel)",
                  border: "1px solid var(--border)",
                  borderRadius: "8px",
                  fontSize: "11px",
                  color: "var(--ink)",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              {startRuleLabel && (
                <ReferenceLine
                  x={startRuleLabel}
                  stroke="var(--petrol)"
                  strokeWidth={1.5}
                  label={{
                    value: "Start",
                    position: "insideTopLeft",
                    fill: "var(--petrol)",
                    fontSize: 11,
                  }}
                />
              )}
              {safetyRefValue > 0 && (
                <ReferenceLine
                  y={safetyRefValue}
                  stroke="var(--amber)"
                  strokeDasharray="4 4"
                  label={{
                    value: `Safety (${safetyRefValue}u)`,
                    position: "insideTopRight",
                    fill: "var(--amber)",
                    fontSize: 11,
                  }}
                />
              )}
              <Bar
                dataKey="unfulfilled"
                name="Daily Shortfall"
                fill="#DC2626"
                barSize={7}
                radius={[3, 3, 0, 0]}
                isAnimationActive={false}
              />
              <Area
                type="monotone"
                dataKey="noActionStock"
                name="Stock (No Action)"
                stroke="#EF4444"
                strokeWidth={2}
                fill="url(#stockNoActionGrad)"
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="withActionStock"
                name="Stock (With Action)"
                stroke="#10B981"
                strokeWidth={2.5}
                strokeDasharray="6 3"
                dot={false}
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="demand"
                name="Daily Demand"
                stroke="#3B82F6"
                strokeWidth={1.6}
                strokeDasharray="3 3"
                dot={false}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Accessible tabular view */}
      {showTable && (
        <div className="overflow-x-auto border-t border-[var(--border)] p-4">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                <th className="py-1.5 pr-3">SKU</th>
                <th className="py-1.5 pr-3">Warehouse</th>
                <th className="py-1.5 pr-3">Risk</th>
                <th className="py-1.5 pr-3 text-right">Days of Stock</th>
                <th className="py-1.5 pr-3">Safety Breach</th>
                <th className="py-1.5 pr-3">First Unfulfilled Demand</th>
                <th className="py-1.5 pr-3 text-right">Unfulfilled (No Act / Action)</th>
                <th className="py-1.5 text-right">Exposed Revenue</th>
              </tr>
            </thead>
            <tbody className="font-mono-tabular">
              {runways.map((r) => (
                <tr
                  key={rowId(r)}
                  onClick={() => {
                    setFocusKey(rowId(r));
                    onSelectRunway(r);
                  }}
                  className="cursor-pointer border-b border-[var(--border)]/60 hover:bg-[var(--bg)]/60"
                >
                  <td className="py-1.5 pr-3 font-semibold">{r.sku}</td>
                  <td className="py-1.5 pr-3">{r.warehouse_code}</td>
                  <td className="py-1.5 pr-3">{r.risk_level}</td>
                  <td className="py-1.5 pr-3 text-right">{r.days_of_stock}d</td>
                  <td className="py-1.5 pr-3">{r.safety_breach_date || "None"}</td>
                  <td className="py-1.5 pr-3">
                    {r.first_unfulfilled_demand_date || r.no_stockout_label}
                  </td>
                  <td className="py-1.5 pr-3 text-right">
                    {r.total_unfulfilled_units} / {r.action_unfulfilled_units}
                  </td>
                  <td className="py-1.5 text-right">
                    {formatCurrency(r.exposed_revenue, locale, currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
