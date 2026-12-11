"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRightLeft,
  CheckCircle2,
  Cpu,
  RefreshCw,
  ShieldAlert,
  TrendingUp,
  XCircle,
} from "lucide-react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "@/lib/api";
import type {
  UniversalDisruptionAnalysis,
  UniversalRecommendation,
} from "@/lib/types";

interface UniversalDatasetPanelProps {
  analysis: UniversalDisruptionAnalysis | null;
  onAnalysisChange: (next: UniversalDisruptionAnalysis) => void;
  canMutate: boolean;
  onRequireSignIn?: () => void;
  compactHeader?: string;
}

export function UniversalDatasetPanel({
  analysis,
  onAnalysisChange,
  canMutate,
  onRequireSignIn,
  compactHeader,
}: UniversalDatasetPanelProps) {
  const [selectedSupplier, setSelectedSupplier] = useState<string>("");
  const [disruptionDays, setDisruptionDays] = useState<number>(7);
  const [loading, setLoading] = useState<boolean>(false);
  const [busyDecisionKey, setBusyDecisionKey] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  useEffect(() => {
    if (analysis) {
      setSelectedSupplier((prev) =>
        prev && analysis.available_suppliers.includes(prev)
          ? prev
          : analysis.disrupted_supplier || analysis.available_suppliers[0] || ""
      );
      if (analysis.disruption_days) {
        setDisruptionDays(analysis.disruption_days);
      }
    }
  }, [analysis?.disrupted_supplier, analysis?.available_suppliers?.join(",")]);

  async function runSimulation(supplierOverride?: string, daysOverride?: number) {
    setLoading(true);
    setErrMsg(null);
    try {
      const next = await api.getUniversalDatasetAnalysis(
        supplierOverride ?? (selectedSupplier || null),
        daysOverride ?? disruptionDays
      );
      onAnalysisChange(next);
    } catch (err) {
      setErrMsg((err as Error).message || "Failed to analyze dataset");
    } finally {
      setLoading(false);
    }
  }

  async function handleDecide(
    rec: UniversalRecommendation,
    status: "approved" | "rejected"
  ) {
    if (!canMutate) {
      onRequireSignIn?.();
      return;
    }
    setBusyDecisionKey(rec.key);
    setErrMsg(null);
    try {
      const res = await api.decideUniversalRecommendation({
        recommendation_key: rec.key,
        product: rec.product,
        location: rec.location,
        action_label: rec.action_label,
        qty: rec.qty,
        status,
      });
      onAnalysisChange(res.analysis);
    } catch (err) {
      setErrMsg((err as Error).message || "Could not record decision");
    } finally {
      setBusyDecisionKey(null);
    }
  }

  if (!analysis) {
    return null;
  }

  const { model, risk_table, ranked_alternate_suppliers, reallocation_suggestions, recommendations } =
    analysis;

  const anyUploaded =
    analysis.datasets.sales?.source === "uploaded" ||
    analysis.datasets.inventory?.source === "uploaded" ||
    analysis.datasets.suppliers?.source === "uploaded";

  return (
    <section className="supply-card space-y-5 p-5">
      {/* Header + Dataset Source Badges + Supplier Disruption Simulator */}
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--border)] pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Cpu className="h-4 w-4 text-[var(--petrol)]" />
            <h2 className="text-base font-semibold text-[var(--ink)]">
              {compactHeader || "Universal Supply ML Forecast & Disruption Agent"}
            </h2>
            <span
              className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                anyUploaded
                  ? "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                  : "bg-[var(--petrol-soft)] text-[var(--petrol)]"
              }`}
            >
              {anyUploaded ? "Using Uploaded Dataset" : "Using Default Dataset"}
            </span>
          </div>
          <p className="mt-1 text-xs text-[var(--ink-muted)]">
            {model.fallback_used
              ? "Moving-average baseline active (< 14 history days)."
              : `${model.model_type} trained on daily aggregated demand with 80/20 time split (lag_1, lag_7, rolling_7_mean).`}
          </p>
        </div>

        {/* Disruption Selector + Days */}
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-[11px] text-[var(--ink-muted)]">
            <span className="block font-semibold text-[var(--ink)]">Disrupted supplier</span>
            <select
              aria-label="Disrupted supplier"
              value={selectedSupplier}
              onChange={(e) => {
                const val = e.target.value;
                setSelectedSupplier(val);
                runSimulation(val, disruptionDays);
              }}
              className="mt-1 rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
            >
              {analysis.available_suppliers.length === 0 && (
                <option value="">No suppliers</option>
              )}
              {analysis.available_suppliers.map((sup) => (
                <option key={sup} value={sup}>
                  {sup}
                </option>
              ))}
            </select>
          </label>

          <label className="text-[11px] text-[var(--ink-muted)]">
            <span className="block font-semibold text-[var(--ink)]">Days</span>
            <input
              type="number"
              min={1}
              max={90}
              aria-label="Disruption days"
              value={disruptionDays}
              onChange={(e) => setDisruptionDays(Math.max(1, parseInt(e.target.value || "7", 10)))}
              className="mt-1 w-16 rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 text-xs font-mono-tabular text-[var(--ink)]"
            />
          </label>

          <button
            type="button"
            onClick={() => runSimulation()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-[8px] bg-[var(--petrol)] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[var(--petrol-hover)] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Run Disruption
          </button>
        </div>
      </div>

      {errMsg && (
        <div className="rounded-[8px] border border-[var(--brick)] bg-[var(--brick-soft)] px-3 py-2 text-xs text-[var(--brick)]">
          {errMsg}
        </div>
      )}

      {model.warning && (
        <div className="flex items-start gap-2 rounded-[8px] border border-[var(--amber)] bg-[var(--amber-soft)] px-3 py-2.5 text-xs text-[var(--amber)]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{model.warning}</span>
        </div>
      )}

      {/* KPI Metrics + Actual vs Predicted Chart */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="grid grid-cols-2 gap-3 lg:col-span-4">
          <div className="min-w-0 rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3">
            <div className="text-[11px] font-medium text-[var(--ink-muted)]">Model Type</div>
            <div className="mt-1 break-words text-sm font-semibold leading-snug text-[var(--ink)]">{model.model_type}</div>
          </div>
          <div className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3">
            <div className="text-[11px] font-medium text-[var(--ink-muted)]">Holdout MAE</div>
            <div className="mt-1 text-lg font-bold font-mono-tabular text-[var(--petrol)]">
              {model.mae.toFixed(2)} units
            </div>
          </div>
          <div className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3">
            <div className="text-[11px] font-medium text-[var(--ink-muted)]">History Span</div>
            <div className="mt-1 text-base font-semibold font-mono-tabular text-[var(--ink)]">
              {model.history_days} days
            </div>
          </div>
          <div className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3">
            <div className="text-[11px] font-medium text-[var(--ink-muted)]">80/20 Split Rows</div>
            <div className="mt-1 text-sm font-semibold font-mono-tabular text-[var(--ink)]">
              {model.train_rows} train / {model.test_rows} test
            </div>
          </div>
        </div>

        <div className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3 lg:col-span-8">
          <div className="mb-2 flex items-center justify-between text-xs font-semibold text-[var(--ink)]">
            <span className="inline-flex items-center gap-1.5">
              <TrendingUp className="h-3.5 w-3.5 text-[var(--petrol)]" />
              Actual vs Predicted Demand (Holdout 20% Window)
            </span>
            <span className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
              hash {model.cache_key.slice(0, 8)}
            </span>
          </div>
          {model.actual_vs_predicted.length === 0 ? (
            <div className="flex h-[170px] items-center justify-center text-xs text-[var(--ink-muted)]">
              Upload sales history CSV with valid dates &amp; quantities to view holdout chart.
            </div>
          ) : (
            <div className="h-[180px] w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={model.actual_vs_predicted.slice(-40)}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="date" tick={{ fontSize: 10, fill: "var(--ink-muted)" }} />
                  <YAxis tick={{ fontSize: 10, fill: "var(--ink-muted)" }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "var(--bg-panel)",
                      border: "1px solid var(--border)",
                      borderRadius: "8px",
                      fontSize: "12px",
                      color: "var(--ink)",
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Line
                    type="monotone"
                    dataKey="actual"
                    name="Actual Demand"
                    stroke="#0E4F5C"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="predicted"
                    name="Predicted Demand"
                    stroke="#1F9D6B"
                    strokeWidth={2}
                    strokeDasharray="4 4"
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>

      {/* Risk Table & Delivery Impact */}
      <div>
        <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
          <ShieldAlert className="h-3.5 w-3.5 text-[var(--brick)]" />
          Inventory Risk &amp; Delivery Impact ({risk_table.length} product-locations)
        </h3>
        <div className="overflow-x-auto rounded-[10px] border border-[var(--border)]">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg)] text-[11px] text-[var(--ink-muted)]">
                <th className="px-3 py-2">Product</th>
                <th className="px-3 py-2">Location</th>
                <th className="px-3 py-2 text-right">Stock</th>
                <th className="px-3 py-2 text-right">Pred / Day</th>
                <th className="px-3 py-2 text-right">Days Cover</th>
                <th className="px-3 py-2 text-right">Shortfall</th>
                <th className="px-3 py-2">Delivery Impact</th>
                <th className="px-3 py-2">Risk</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {risk_table.slice(0, 12).map((row, idx) => (
                <tr key={`${row.product}-${row.location}-${idx}`}>
                  <td className="px-3 py-2 font-medium text-[var(--ink)]">{row.product}</td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.location}</td>
                  <td className="px-3 py-2 text-right font-mono-tabular">{row.current_stock}</td>
                  <td className="px-3 py-2 text-right font-mono-tabular">
                    {row.predicted_daily_demand}
                  </td>
                  <td className="px-3 py-2 text-right font-mono-tabular">{row.days_of_stock}d</td>
                  <td className="px-3 py-2 text-right font-mono-tabular font-semibold text-[var(--brick)]">
                    {row.shortfall_units > 0 ? row.shortfall_units : "0"}
                  </td>
                  <td className="px-3 py-2 text-[var(--ink-muted)]">{row.delivery_impact}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                        row.risk_level === "critical"
                          ? "bg-[var(--brick-soft)] text-[var(--brick)]"
                          : row.risk_level === "high"
                          ? "bg-[var(--amber-soft)] text-[var(--amber)]"
                          : "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                      }`}
                    >
                      {row.risk_level}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Alternate Suppliers Ranking + Surplus Location Reallocation */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-[10px] border border-[var(--border)] p-3">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
            Ranked Alternate Suppliers
          </h3>
          <p className="mb-2 text-[11px] text-[var(--ink-muted)]">
            Score = 0.4·reliability + 0.3·norm(1/lead_time) + 0.3·norm(1/cost)
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[var(--border)] text-[11px] text-[var(--ink-muted)]">
                  <th className="py-1.5 pr-2">Supplier</th>
                  <th className="py-1.5 pr-2 text-right">Rel.</th>
                  <th className="py-1.5 pr-2 text-right">Lead</th>
                  <th className="py-1.5 pr-2 text-right">Cost</th>
                  <th className="py-1.5 text-right">Score</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)]">
                {ranked_alternate_suppliers.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-3 text-[var(--ink-muted)]">
                      No active alternate suppliers available.
                    </td>
                  </tr>
                ) : (
                  ranked_alternate_suppliers.slice(0, 6).map((sup) => (
                    <tr key={sup.supplier}>
                      <td className="py-1.5 pr-2 font-medium text-[var(--ink)]">{sup.supplier}</td>
                      <td className="py-1.5 pr-2 text-right font-mono-tabular">
                        {(sup.reliability * 100).toFixed(0)}%
                      </td>
                      <td className="py-1.5 pr-2 text-right font-mono-tabular">
                        {sup.lead_time_days}d
                      </td>
                      <td className="py-1.5 pr-2 text-right font-mono-tabular">{sup.cost}</td>
                      <td className="py-1.5 text-right font-mono-tabular font-semibold text-[var(--petrol)]">
                        {sup.score.toFixed(3)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="rounded-[10px] border border-[var(--border)] p-3">
          <h3 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
            <ArrowRightLeft className="h-3.5 w-3.5 text-[var(--petrol)]" />
            Surplus Location Reallocations
          </h3>
          {reallocation_suggestions.length === 0 ? (
            <p className="py-3 text-xs text-[var(--ink-muted)]">
              No surplus warehouse stock transfers needed right now.
            </p>
          ) : (
            <ul className="space-y-2 text-xs">
              {reallocation_suggestions.map((rel, idx) => (
                <li
                  key={`${rel.product}-${rel.from_location}-${rel.to_location}-${idx}`}
                  className="flex items-center justify-between rounded-[8px] bg-[var(--bg)] px-3 py-2"
                >
                  <div>
                    <div className="font-semibold text-[var(--ink)]">{rel.product}</div>
                    <div className="text-[11px] text-[var(--ink-muted)]">
                      Move from <strong>{rel.from_location}</strong> →{" "}
                      <strong>{rel.to_location}</strong> (surplus {rel.source_surplus_qty})
                    </div>
                  </div>
                  <span className="rounded-full bg-[var(--petrol-soft)] px-2.5 py-0.5 font-mono-tabular text-xs font-semibold text-[var(--petrol)]">
                    {rel.suggested_qty} units
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      {/* Recommendations with Approve / Reject Buttons */}
      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
          Agent Recommendations ({recommendations.length})
        </h3>
        {recommendations.length === 0 ? (
          <div className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3 text-xs text-[var(--ink-muted)]">
            All monitored stock covers the {analysis.disruption_days}-day disruption window.
          </div>
        ) : (
          <div className="space-y-2">
            {recommendations.map((rec) => {
              const busy = busyDecisionKey === rec.key;
              return (
                <div
                  key={rec.key}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3 text-xs"
                >
                  <div className="min-w-0 flex-1">
                    <div className="font-semibold text-[var(--ink)]">{rec.action_label}</div>
                    <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
                      {rec.product} · {rec.location} · Qty:{" "}
                      <span className="font-mono-tabular font-medium">{rec.qty}</span>
                      {typeof rec.estimated_cost === "number" && (
                        <> · Est. cost {rec.estimated_cost.toLocaleString()}</>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    {rec.decision_status !== "pending" && (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold uppercase ${
                          rec.decision_status === "approved"
                            ? "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                            : "bg-[var(--brick-soft)] text-[var(--brick)]"
                        }`}
                      >
                        {rec.decision_status === "approved" ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <XCircle className="h-3 w-3" />
                        )}
                        {rec.decision_status}
                      </span>
                    )}

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDecide(rec, "approved")}
                      className="rounded-[7px] bg-[var(--evergreen)] px-2.5 py-1 text-[11px] font-semibold text-white hover:opacity-90 disabled:opacity-50"
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDecide(rec, "rejected")}
                      className="rounded-[7px] border border-[var(--border)] bg-[var(--bg-panel)] px-2.5 py-1 text-[11px] font-semibold text-[var(--ink)] hover:border-[var(--brick)] hover:text-[var(--brick)] disabled:opacity-50"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
