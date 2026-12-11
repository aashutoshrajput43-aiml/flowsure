"use client";

import React, { useEffect, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Activity, AlertCircle, Play } from "lucide-react";
import { UniversalDatasetPanel } from "@/components/UniversalDatasetPanel";
import { api } from "@/lib/api";
import { formatCurrency } from "@/lib/i18n";
import type { Locale, UniversalDisruptionAnalysis } from "@/lib/types";

export function ForecastRiskView({
  locale,
  universalAnalysis,
  onUniversalAnalysisChange,
}: {
  locale: Locale;
  universalAnalysis?: UniversalDisruptionAnalysis | null;
  onUniversalAnalysisChange?: (next: UniversalDisruptionAnalysis) => void;
}) {
  const [skuOptions, setSkuOptions] = useState<Array<{ sku: string; name: string; warehouse: string }>>([]);
  const [sku, setSku] = useState<string>("");
  const [warehouseCode, setWarehouseCode] = useState<string>("WH-MAIN");
  const [forecast, setForecast] = useState<Record<string, unknown> | null>(null);
  const [resilience, setResilience] = useState<Record<string, unknown> | null>(null);
  const [stressJob, setStressJob] = useState<Record<string, unknown> | null>(null);
  const [stressDuration, setStressDuration] = useState(7);

  useEffect(() => {
    Promise.all([api.getMasterData().catch(() => null), api.getSupplierResilience().catch(() => null)]).then(
      ([master, res]) => {
        setResilience(res);
        if (master) {
          const items = (master.items || []) as Array<Record<string, unknown>>;
          const inv = (master.inventory || []) as Array<Record<string, unknown>>;
          const defaultWh = String(inv[0]?.warehouse_code || (master.warehouses as Array<Record<string, unknown>>)?.[0]?.code || "WH-MAIN");
          setWarehouseCode(defaultWh);
          const finished = items.filter((it) => it.item_type === "finished");
          const list = (finished.length > 0 ? finished : items).map((it) => {
            const matchInv = inv.find((r) => r.sku === it.sku);
            return {
              sku: String(it.sku),
              name: String(it.name || it.sku),
              warehouse: String(matchInv?.warehouse_code || defaultWh),
            };
          });
          setSkuOptions(list);
          if (list.length > 0 && !sku) {
            setSku(list[0].sku);
            setWarehouseCode(list[0].warehouse);
          }
        }
      }
    );
  }, []);

  useEffect(() => {
    if (!sku) {
      setForecast(null);
      return;
    }
    api.getForecast(sku, warehouseCode).then(setForecast).catch(() => setForecast(null));
  }, [sku, warehouseCode]);

  async function handleRunStressTest() {
    const started = await api.startStressTest(stressDuration);
    setStressJob({ id: started.job_id, status: "running" });
    const poll = setInterval(async () => {
      try {
        const res = await api.getJob(started.job_id);
        setStressJob(res);
        if (res.status === "completed" || res.status === "failed") {
          clearInterval(poll);
        }
      } catch {
        clearInterval(poll);
      }
    }, 350);
  }

  const metrics = (forecast?.metrics || {}) as Record<string, number>;
  const anomalies = (forecast?.anomalies || []) as Array<Record<string, unknown>>;
  const forecastSeries = (forecast?.forecast_series || []) as Array<Record<string, unknown>>;
  const holdoutSeries = (forecast?.holdout_series || []) as Array<Record<string, unknown>>;
  const suppliers = (resilience?.suppliers || []) as Array<Record<string, unknown>>;
  const weights = (resilience?.weights || {}) as Record<string, number>;
  const stressResult = stressJob?.result as { ranked_damage?: Array<Record<string, unknown>> } | null;
  const anyUploaded = Boolean(
    universalAnalysis &&
      (universalAnalysis.datasets?.sales?.source === "uploaded" ||
        universalAnalysis.datasets?.inventory?.source === "uploaded" ||
        universalAnalysis.datasets?.suppliers?.source === "uploaded")
  );

  return (
    <div className="space-y-6">
      {universalAnalysis && onUniversalAnalysisChange && (
        <UniversalDatasetPanel
          analysis={universalAnalysis}
          onAnalysisChange={onUniversalAnalysisChange}
          canMutate={true}
        />
      )}
      {!anyUploaded && (
      <>
      <header className="supply-card flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-[var(--ink)]">Demand Forecast &amp; Supplier Resilience</h1>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            Time-ordered holdout validation against Seasonal-Naive baseline, anomaly detection, and single-supplier stress testing.
          </p>
        </div>
        <select
          aria-label="Select product SKU for forecast"
          value={sku}
          onChange={(e) => {
            const nextSku = e.target.value;
            setSku(nextSku);
            const found = skuOptions.find((x) => x.sku === nextSku);
            if (found) setWarehouseCode(found.warehouse);
          }}
          className="rounded-[6px] border border-[var(--border)] bg-[var(--bg-panel)] px-2.5 py-1.5 font-mono-tabular text-xs"
        >
          {skuOptions.length === 0 ? (
            <option value="">No products in workspace yet</option>
          ) : (
            skuOptions.map((opt) => (
              <option key={opt.sku} value={opt.sku}>
                {opt.sku} ({opt.name})
              </option>
            ))
          )}
        </select>
      </header>

      {!sku && (
        <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-5 text-xs text-[var(--ink-muted)]">
          Insufficient history — enter stock or upload demand history to generate forecasts and anomaly detection.
        </section>
      )}

      {forecast && Number(forecast.train_size ?? 0) === 0 && (
        <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-5 text-xs text-[var(--ink-muted)]">
          Insufficient history for <span className="font-mono-tabular font-semibold">{sku}</span> — add at least 14–35 days of historical demand to evaluate a time-ordered holdout against Seasonal-Naive.
        </section>
      )}

      {forecast && Number(forecast.train_size ?? 0) > 0 && (
        <section className="space-y-4 border border-[var(--border)] bg-[var(--bg-panel)] p-4">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] pb-3">
            <div>
              <h2 className="text-sm font-semibold">{String(forecast.model_name)}</h2>
              <div className="mt-0.5 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                Train: {String(forecast.training_period)} (n={String(forecast.train_size)}) · Holdout:{" "}
                {String(forecast.holdout_period)} (n={String(forecast.holdout_size)}) · Seed: {String(forecast.random_seed)}
              </div>
              <div className="mt-1 text-[11px] text-[var(--amber)]">{String(forecast.disclaimer)}</div>
            </div>
            <div className="grid grid-cols-3 gap-3 border border-[var(--border)] bg-[var(--bg-elevated)] px-3 py-2 font-mono-tabular text-xs">
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">Model MAE</div>
                <div className="font-semibold text-[var(--evergreen)]">{metrics.model_mae}u</div>
              </div>
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">Naive MAE</div>
                <div className="font-semibold">{metrics.naive_mae}u</div>
              </div>
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">MAPE / Gain</div>
                <div className="font-semibold">
                  {metrics.model_mape_pct}% ({metrics.mae_improvement_pct >= 0 ? "+" : ""}
                  {metrics.mae_improvement_pct}%)
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {/* Forward Forecast with 80% & 95% intervals */}
            <div>
              <div className="mb-2 text-xs font-semibold">
                30-Day Forward Forecast (80% & 95% Prediction Intervals · Festival surge Oct 18–22)
              </div>
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={forecastSeries}>
                    <CartesianGrid stroke="var(--border)" strokeDasharray="2 3" />
                    <XAxis dataKey="date" tickFormatter={(v) => String(v).slice(5)} tick={{ fontSize: 10, fill: "var(--ink-muted)" }} />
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
                    <Area
                      type="monotone"
                      dataKey="pi95_high"
                      name="95% Upper"
                      stroke="none"
                      fill="var(--petrol)"
                      fillOpacity={0.12}
                      isAnimationActive={false}
                    />
                    <Area
                      type="monotone"
                      dataKey="pi80_high"
                      name="80% Upper"
                      stroke="none"
                      fill="var(--petrol)"
                      fillOpacity={0.22}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="forecast"
                      name="Point Forecast"
                      stroke="var(--petrol)"
                      strokeWidth={2}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Holdout vs Seasonal-Naive */}
            <div>
              <div className="mb-2 text-xs font-semibold">
                Time-Ordered Holdout: Actual vs SARIMAX-class vs Seasonal-Naive
              </div>
              <div className="h-60 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={holdoutSeries}>
                    <CartesianGrid stroke="var(--border)" strokeDasharray="2 3" />
                    <XAxis dataKey="date" tickFormatter={(v) => String(v).slice(5)} tick={{ fontSize: 10, fill: "var(--ink-muted)" }} />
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
                    <Line type="monotone" dataKey="actual" name="Actual" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} />
                    <Line type="monotone" dataKey="model_pred" name="SARIMAX-class" stroke="var(--evergreen)" strokeWidth={2} dot={false} isAnimationActive={false} />
                    <Line type="monotone" dataKey="seasonal_naive" name="Seasonal-Naive" stroke="var(--amber)" strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Historical Anomalies */}
          <div className="border-t border-[var(--border)] pt-3 text-xs">
            <div className="mb-1.5 flex items-center gap-1.5 font-semibold">
              <AlertCircle className="h-3.5 w-3.5 text-[var(--brick)]" />
              Detected Historical Demand Anomalies (|z| ≥ 2.5)
            </div>
            {anomalies.length === 0 ? (
              <div className="text-[var(--ink-muted)]">No residual anomalies flagged for {sku}.</div>
            ) : (
              <div className="flex flex-wrap gap-2 font-mono-tabular">
                {anomalies.map((a) => (
                  <span
                    key={String(a.date)}
                    className="border border-[var(--brick)]/50 bg-[var(--brick-soft)] px-2 py-1 text-[11px]"
                  >
                    {String(a.date)} · {String(a.kind).toUpperCase()}: observed {String(a.observed_qty)}u vs expected{" "}
                    {String(a.expected_qty)}u (z={String(a.z_score)})
                  </span>
                ))}
              </div>
            )}
          </div>
        </section>
      )}

      {/* Supplier Scorecards & Resilience */}
      <section className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
        <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2 border-b border-[var(--border)] pb-2">
          <div>
            <h2 className="text-sm font-semibold">Supplier Scorecards & 0–100 Resilience Index</h2>
            <p className="text-[11px] text-[var(--ink-muted)]">
              Weights: OTD {(weights.otd_delivery ?? 0.35) * 100}% · Quality {(weights.quality ?? 0.25) * 100}% · Capacity{" "}
              {(weights.capacity_headroom ?? 0.2) * 100}% · Diversification {(weights.diversification_geo ?? 0.2) * 100}%
            </p>
          </div>
          <span className="text-[11px] text-[var(--amber)]">
            Disruption risk: Rules-based estimate (insufficient outcome labels for supervised ML)
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                <th className="py-1.5 pr-3">Supplier</th>
                <th className="py-1.5 pr-3 text-right">Resilience</th>
                <th className="py-1.5 pr-3 text-right">OTD / Qual</th>
                <th className="py-1.5 pr-3 text-right">30d Risk</th>
                <th className="py-1.5 pr-3 text-right">TTR</th>
                <th className="py-1.5 pr-3 text-right">Rec. Safety Stock</th>
                <th className="py-1.5">Diversification Guidance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]/60 font-mono-tabular">
              {suppliers.map((s) => (
                <tr key={String(s.code)}>
                  <td className="py-2 pr-3 font-sans">
                    <div className="font-semibold">{String(s.name)}</div>
                    <div className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                      {String(s.code)} · {String(s.city)} · {String(s.status)}
                    </div>
                  </td>
                  <td className="py-2 pr-3 text-right font-semibold">{String(s.resilience_score)}/100</td>
                  <td className="py-2 pr-3 text-right">
                    {Math.round(Number(s.otd_score) * 100)}% / {Math.round(Number(s.quality_score) * 100)}%
                  </td>
                  <td className="py-2 pr-3 text-right text-[var(--brick)]">
                    {Math.round(Number(s.disruption_risk_30d) * 100)}%
                  </td>
                  <td className="py-2 pr-3 text-right">{String(s.estimated_ttr_days)}d</td>
                  <td className="py-2 pr-3 text-right">{String(s.recommended_safety_stock_units)}u</td>
                  <td className="py-2 font-sans text-[11px] text-[var(--ink-muted)]">
                    {(s.diversification_suggestions as string[])?.[0] || "Multi-sourced / sufficient buffer"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Background Job: Single-Supplier Stress Test */}
      <section className="border border-[var(--border)] bg-[var(--bg-panel)] p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-1.5 text-sm font-semibold">
              <Activity className="h-4 w-4 text-[var(--petrol)]" />
              Single-Supplier Stress Test (Background Worker)
            </h2>
            <p className="text-xs text-[var(--ink-muted)]">
              Fails each active supplier individually on the baseline and ranks damage by exposure and late orders.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <label htmlFor="stress-days">Outage days:</label>
            <input
              id="stress-days"
              type="number"
              min={1}
              max={20}
              value={stressDuration}
              onChange={(e) => setStressDuration(parseInt(e.target.value, 10) || 7)}
              className="w-14 border border-[var(--border)] bg-[var(--bg)] px-2 py-1 font-mono-tabular"
            />
            <button
              type="button"
              onClick={handleRunStressTest}
              className="inline-flex items-center gap-1 border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
            >
              <Play className="h-3.5 w-3.5" /> Run Stress Test
            </button>
          </div>
        </div>

        {stressJob && (
          <div className="mt-3 text-xs">
            {stressJob.status === "running" && (
              <div className="text-[var(--petrol)]">Running background stress-test job {String(stressJob.id)}…</div>
            )}
            {stressResult?.ranked_damage && (
              <table className="mt-2 w-full text-left font-mono-tabular">
                <thead>
                  <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                    <th className="py-1.5">Rank / Supplier</th>
                    <th className="py-1.5 text-right">Exposed Revenue</th>
                    <th className="py-1.5 text-right">Late Orders</th>
                    <th className="py-1.5 text-right">Recovery Time</th>
                    <th className="py-1.5 pl-3">Affected Products</th>
                  </tr>
                </thead>
                <tbody>
                  {stressResult.ranked_damage.map((row, idx) => (
                    <tr key={String(row.supplier_code)} className="border-b border-[var(--border)]/60">
                      <td className="py-1.5 font-sans">
                        #{idx + 1} <strong>{String(row.supplier_name)}</strong> ({String(row.supplier_code)})
                      </td>
                      <td className="py-1.5 text-right text-[var(--brick)]">
                        {formatCurrency(Number(row.revenue_at_risk), locale)}
                      </td>
                      <td className="py-1.5 text-right">{String(row.exposed_orders_count)}</td>
                      <td className="py-1.5 text-right">{String(row.recovery_days)}d</td>
                      <td className="py-1.5 pl-3">{(row.affected_products as string[]).join(", ") || "None"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}
      </section>
      </>
      )}
    </div>
  );
}
