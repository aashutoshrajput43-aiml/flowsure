"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  BarChart3,
  Box,
  CheckCircle2,
  ChevronUp,
  Copy,
  Flame,
  GitCompare,
  Leaf,
  Plus,
  Rocket,
  RotateCcw,
  Settings,
  Ship,
  ShoppingCart,
  TrendingUp,
} from "lucide-react";
import { StockRunway } from "@/components/StockRunway";
import { api } from "@/lib/api";
import { formatCurrency } from "@/lib/i18n";
import type {
  InspectorTarget,
  Locale,
  ScenarioEvent,
  ScenarioInput,
  SimulationResult,
} from "@/lib/types";

const PRESETS: Array<{
  key: string;
  label: string;
  affected_type: ScenarioEvent["affected_type"];
  duration_days: number;
  capacity_pct: number;
  demand_multiplier: number;
}> = [
  { key: "labour_strike", label: "Labour strike", affected_type: "supplier", duration_days: 5, capacity_pct: 0, demand_multiplier: 1 },
  { key: "factory_fire", label: "Factory fire", affected_type: "supplier", duration_days: 14, capacity_pct: 0, demand_multiplier: 1 },
  { key: "flood", label: "Monsoon flood", affected_type: "warehouse", duration_days: 6, capacity_pct: 25, demand_multiplier: 1 },
  { key: "port_closure", label: "Port closure", affected_type: "supplier", duration_days: 9, capacity_pct: 0, demand_multiplier: 1 },
  { key: "transport_strike", label: "Transport strike", affected_type: "supplier", duration_days: 5, capacity_pct: 20, demand_multiplier: 1 },
  { key: "price_spike", label: "Raw-material price spike", affected_type: "supplier", duration_days: 15, capacity_pct: 100, demand_multiplier: 1 },
  { key: "festival_surge", label: "Festival demand surge", affected_type: "demand", duration_days: 10, capacity_pct: 100, demand_multiplier: 1.45 },
];

interface ScenarioLabViewProps {
  scenarios: ScenarioInput[];
  activeSimulation: SimulationResult;
  locale: Locale;
  onInspect: (t: InspectorTarget) => void;
  onScenarioCommitted: (saved: ScenarioInput, sim: SimulationResult) => void;
  onScenariosRefresh: () => Promise<void>;
}

function MiniSparkWave({ strokeColor, fillId }: { strokeColor: string; fillId: string }) {
  return (
    <svg viewBox="0 0 120 34" className="h-6 w-14 shrink-0" aria-hidden="true">
      <defs>
        <linearGradient id={fillId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={strokeColor} stopOpacity="0.32" />
          <stop offset="100%" stopColor={strokeColor} stopOpacity="0.02" />
        </linearGradient>
      </defs>
      <path
        d="M2,28 C18,22 28,29 44,20 C60,11 72,22 88,12 C100,4 110,12 118,5 L118,34 L2,34 Z"
        fill={`url(#${fillId})`}
      />
      <path
        d="M2,28 C18,22 28,29 44,20 C60,11 72,22 88,12 C100,4 110,12 118,5"
        fill="none"
        stroke={strokeColor}
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function ScenarioLabView({
  scenarios,
  activeSimulation,
  locale,
  onInspect,
  onScenarioCommitted,
  onScenariosRefresh,
}: ScenarioLabViewProps) {
  const [draft, setDraft] = useState<ScenarioInput>(activeSimulation.scenario);
  const [liveSim, setLiveSim] = useState<SimulationResult>(activeSimulation);
  const [pending, setPending] = useState(false);
  const [simError, setSimError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [configOpen, setConfigOpen] = useState(true);

  const [compareLeft, setCompareLeft] = useState<string>(
    scenarios.find((s) => s.is_baseline)?.id || scenarios[0]?.id || ""
  );
  const [compareRight, setCompareRight] = useState<string>(
    scenarios.find((s) => s.is_active)?.id || scenarios[1]?.id || ""
  );
  const [comparison, setComparison] = useState<{
    left: SimulationResult;
    right: SimulationResult;
    deltas: Record<string, number>;
  } | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const seqRef = useRef(0);

  useEffect(() => {
    setDraft(activeSimulation.scenario);
    setLiveSim(activeSimulation);
  }, [activeSimulation.scenario.id, activeSimulation.scenario.version, activeSimulation.dataset_version]);

  function scheduleLiveSimulate(nextDraft: ScenarioInput) {
    setDraft(nextDraft);
    setPending(true);
    setSimError(null);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const mySeq = ++seqRef.current;

    debounceRef.current = setTimeout(async () => {
      if (abortRef.current) abortRef.current.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      try {
        const res = await api.simulate(nextDraft, undefined, ctrl.signal, false);
        if (mySeq === seqRef.current) {
          setLiveSim(res);
          setPending(false);
        }
      } catch (err) {
        if (mySeq === seqRef.current) {
          setPending(false);
          if ((err as Error).name !== "AbortError") {
            setSimError((err as Error).message || "Live simulation failed");
          }
        }
      }
    }, 80);
  }

  function updateEvent(idx: number, patch: Partial<ScenarioEvent>) {
    const nextEvents = draft.events.map((ev, i) => (i === idx ? { ...ev, ...patch } : ev));
    scheduleLiveSimulate({ ...draft, events: nextEvents });
  }

  function applyPreset(presetKey: string) {
    const p = PRESETS.find((x) => x.key === presetKey);
    if (!p) return;
    const workspaceWarehouses = Array.from(
      new Set(activeSimulation.product_runways.map((r) => r.warehouse_code))
    );
    const usedTargets = new Set(draft.events.map((ev) => ev.affected_code));
    const freeSupplier = activeSimulation.supplier_health.find((s) => !usedTargets.has(s.code))?.code;
    const defaultSupplier = freeSupplier || activeSimulation.supplier_health[0]?.code || "";
    const freeWarehouse = workspaceWarehouses.find((w) => !usedTargets.has(w));
    const defaultWarehouse = freeWarehouse || workspaceWarehouses[0] || "";
    const targetCode =
      p.affected_type === "supplier"
        ? defaultSupplier || defaultWarehouse
        : defaultWarehouse || defaultSupplier;
    const defaultStart =
      draft.events[0]?.start_date ||
      (activeSimulation.scenario.horizon_start === "2026-10-01"
        ? "2026-10-10"
        : activeSimulation.scenario.horizon_start || "2026-10-10");
    const newEv: ScenarioEvent = {
      id: `EVT-${Date.now().toString().slice(-5)}`,
      preset_type: p.key,
      title: p.label,
      start_date: defaultStart,
      duration_days: p.duration_days,
      affected_type:
        p.affected_type === "demand"
          ? "demand"
          : workspaceWarehouses.includes(targetCode)
          ? "warehouse"
          : p.affected_type,
      affected_code: targetCode,
      capacity_pct: p.capacity_pct,
      cost_multiplier: p.key === "price_spike" ? 1.35 : 1.0,
      demand_multiplier: p.demand_multiplier,
      notes: `Preset ${p.label}`,
    };
    scheduleLiveSimulate({
      ...draft,
      preset_type: p.key,
      events: [...draft.events, newEv],
    });
  }

  async function handleSaveScenario() {
    setSaving(true);
    setStatusMsg(null);
    try {
      const saved = await api.saveScenario(draft);
      if (saved.id) await api.activateScenario(saved.id);
      const freshSim = await api.simulate(undefined, saved.id);
      await onScenariosRefresh();
      onScenarioCommitted(saved, freshSim);
      setStatusMsg(`Saved '${saved.name}' (v${saved.version}) and updated active workspace.`);
    } catch (e) {
      setStatusMsg((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDuplicate() {
    if (!draft.id) return;
    const dup = await api.duplicateScenario(draft.id, `${draft.name} (Branch)`);
    await onScenariosRefresh();
    if (dup.id) {
      await api.activateScenario(dup.id);
      const freshSim = await api.simulate(undefined, dup.id);
      onScenarioCommitted(dup, freshSim);
      setStatusMsg(`Duplicated into '${dup.name}'.`);
    }
  }

  async function handleRunCompare() {
    if (!compareLeft || !compareRight) return;
    const cmp = await api.compareScenarios(compareLeft, compareRight);
    setComparison(cmp);
  }

  const compShortfallUnits = liveSim.component_shortages.reduce(
    (sum, c) => sum + Number(c.shortfall_qty || 0),
    0
  );
  const runwayShortfallUnits = liveSim.product_runways.reduce(
    (sum, r) => sum + Number(r.total_unfulfilled_units || 0),
    0
  );
  const totalShortfallUnits = Math.round(compShortfallUnits > 0 ? compShortfallUnits : runwayShortfallUnits);

  return (
    <div className="space-y-5">
      {/* Frosted Hero Banner matching Reference Workbench */}
      <header className="workbench-hero flex flex-wrap items-center justify-between gap-4 px-5 py-4">
        <div className="flex items-center gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-[14px] bg-gradient-to-br from-[#6366F1] via-[#3B82F6] to-[#1D4ED8] text-white shadow-lg shadow-blue-500/30">
            <BarChart3 className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-[20px] font-bold tracking-tight text-[var(--ink)]">
              Scenario Workbench
            </h1>
            <p className="text-xs text-[var(--ink-muted)]">
              Live simulation sandbox — inputs never mutate operational inventory. Last slider value always wins.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Load saved scenario"
            value={draft.id || ""}
            onChange={async (e) => {
              const id = e.target.value;
              await api.activateScenario(id);
              const sim = await api.simulate(undefined, id);
              onScenarioCommitted(sim.scenario, sim);
            }}
            className="rounded-[10px] border border-[var(--border)] bg-white/90 px-3 py-2 text-xs font-medium text-[var(--ink)] shadow-sm dark:bg-[#0F1C36]"
          >
            {scenarios.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} (v{s.version})
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={handleDuplicate}
            className="inline-flex items-center gap-1.5 rounded-[10px] border border-[var(--border)] bg-white/90 px-3 py-2 text-xs font-medium text-[var(--ink)] shadow-sm hover:border-[var(--petrol)] dark:bg-[#0F1C36]"
          >
            <Copy className="h-3.5 w-3.5 text-[var(--ink-muted)]" /> Duplicate
          </button>
          <button
            type="button"
            onClick={handleSaveScenario}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-[10px] bg-gradient-to-r from-[#0F2B6B] to-[#1D5CE6] px-4 py-2 text-xs font-semibold text-white shadow-md shadow-blue-900/25 hover:opacity-95 disabled:opacity-50"
          >
            <Rocket className="h-3.5 w-3.5" /> {saving ? "Saving..." : "Save & Activate"}
          </button>
        </div>
      </header>

      {(statusMsg || simError) && (
        <div className={`rounded-[12px] border px-4 py-2.5 text-xs font-medium ${
          simError
            ? "border-[var(--brick)] bg-[var(--brick-soft)] text-[var(--brick)]"
            : "border-[#93C5FD] bg-[#EFF6FF] text-[#1E3A8A] dark:border-blue-400/30 dark:bg-blue-950/60 dark:text-blue-100"
        }`}>
          {simError || statusMsg}
        </div>
      )}

      {/* Two-Column Split: Scenario Configuration (330px) + Live Consequences */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[330px_1fr]">
        {/* Left: Scenario Configuration Card */}
        <section className="supply-card h-fit p-4 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto">
          <div className="flex items-center justify-between border-b border-[var(--border)] pb-3">
            <div className="flex items-center gap-2 text-sm font-bold text-[var(--ink)]">
              <span className="inline-flex h-6 w-6 items-center justify-center rounded-lg bg-[#EBF2FF] text-[#1D5CE6] dark:bg-blue-500/20 dark:text-[#60A5FA]">
                <Settings className="h-3.5 w-3.5" />
              </span>
              <span>Scenario Configuration</span>
            </div>
            <button
              type="button"
              onClick={() => setConfigOpen((v) => !v)}
              aria-label="Toggle configuration"
              className="rounded p-1 text-[var(--ink-muted)] hover:bg-[var(--bg)]"
            >
              <ChevronUp className={`h-4 w-4 transition-transform ${configOpen ? "" : "rotate-180"}`} />
            </button>
          </div>

          {configOpen && (
            <div className="mt-4 space-y-4">
              <div>
                <label className="block text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                  Scenario Name
                </label>
                <input
                  type="text"
                  value={draft.name}
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  className="mt-1.5 w-full rounded-[10px] border border-[var(--border)] bg-[var(--bg)]/60 px-3 py-2 text-xs font-medium text-[var(--ink)]"
                />
              </div>

              <div>
                <div className="flex items-center justify-between text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                  <label htmlFor="global-demand-mult">Global Demand Multiplier</label>
                  <span className="font-mono-tabular text-xs font-bold text-[var(--ink)]">
                    {draft.demand_multiplier.toFixed(2)}x
                  </span>
                </div>
                <div className="mt-2 flex items-center gap-2.5">
                  <input
                    id="global-demand-mult"
                    type="range"
                    min={0.6}
                    max={2.0}
                    step={0.05}
                    value={draft.demand_multiplier}
                    onChange={(e) =>
                      scheduleLiveSimulate({ ...draft, demand_multiplier: parseFloat(e.target.value) })
                    }
                    className="flex-1 accent-[#1D5CE6]"
                  />
                  <input
                    aria-label="Global Demand Multiplier numeric"
                    type="number"
                    min={0.6}
                    max={2.0}
                    step={0.05}
                    value={draft.demand_multiplier}
                    onChange={(e) =>
                      scheduleLiveSimulate({
                        ...draft,
                        demand_multiplier: Math.max(0.5, Math.min(3.0, parseFloat(e.target.value) || 1.0)),
                      })
                    }
                    className="w-16 rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2 py-1 text-center font-mono-tabular text-xs font-semibold"
                  />
                </div>
              </div>

              <div className="border-t border-[var(--border)] pt-3.5">
                <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                  Add Disruption Preset
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  {PRESETS.map((p) => (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => applyPreset(p.key)}
                      className="inline-flex items-center gap-1 rounded-[9px] border border-[#D4E2FA] bg-[#F4F8FF] px-2.5 py-1.5 text-left text-[11px] font-medium text-[#1E3A8A] transition-colors hover:border-[#1D5CE6] hover:bg-[#E7F0FF] dark:border-blue-400/20 dark:bg-blue-500/10 dark:text-blue-100"
                    >
                      <Plus className="h-3 w-3 shrink-0 text-[#1D5CE6]" />
                      <span className="truncate">{p.label}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="space-y-3 border-t border-[var(--border)] pt-3.5">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                    Active Events ({draft.events.length})
                  </span>
                  {draft.events.length > 0 && (
                    <button
                      type="button"
                      onClick={() => scheduleLiveSimulate({ ...draft, events: [] })}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1D5CE6] hover:text-[var(--brick)] dark:text-[#60A5FA]"
                    >
                      <RotateCcw className="h-3 w-3" /> Clear all
                    </button>
                  )}
                </div>

                {draft.events.map((ev, idx) => (
                  <div
                    key={ev.id}
                    className="space-y-2.5 rounded-[12px] border border-[#D4E2FA] bg-[#F7FAFF] p-3 text-xs dark:border-blue-400/20 dark:bg-[#0F1C36]"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 font-semibold text-[var(--ink)]">
                        <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-[#E0ECFF] text-[#1D5CE6] dark:bg-blue-500/20 dark:text-[#60A5FA]">
                          {ev.preset_type === "factory_fire" ? (
                            <Flame className="h-3.5 w-3.5" />
                          ) : (
                            <Ship className="h-3.5 w-3.5" />
                          )}
                        </span>
                        <span className="leading-snug">{ev.title}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          scheduleLiveSimulate({
                            ...draft,
                            events: draft.events.filter((_, i) => i !== idx),
                          })
                        }
                        className="shrink-0 text-[11px] font-medium text-[var(--brick)] hover:underline"
                      >
                        Remove
                      </button>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="block text-[10px] font-medium text-[var(--ink-muted)]">
                          Target
                        </label>
                        <select
                          aria-label={`Target entity for ${ev.title}`}
                          value={ev.affected_code}
                          onChange={(e) => {
                            const code = e.target.value;
                            const isSup = activeSimulation.supplier_health.some((s) => s.code === code);
                            const tType = isSup ? "supplier" : "warehouse";
                            updateEvent(idx, { affected_code: code, affected_type: tType });
                          }}
                          className="mt-0.5 w-full rounded-[7px] border border-[var(--border)] bg-white px-2 py-1 text-[11px] dark:bg-[#132240]"
                        >
                          {activeSimulation.supplier_health.map((s) => (
                            <option key={s.code} value={s.code}>
                              {s.code} ({s.city})
                            </option>
                          ))}
                          {Array.from(
                            new Set(activeSimulation.product_runways.map((r) => r.warehouse_code))
                          ).map((wh) => (
                            <option key={wh} value={wh}>
                              {wh} (Warehouse)
                            </option>
                          ))}
                          {ev.affected_code &&
                            !activeSimulation.supplier_health.some((s) => s.code === ev.affected_code) &&
                            !activeSimulation.product_runways.some(
                              (r) => r.warehouse_code === ev.affected_code
                            ) && <option value={ev.affected_code}>{ev.affected_code}</option>}
                        </select>
                      </div>
                      <div>
                        <label className="block text-[10px] font-medium text-[var(--ink-muted)]">
                          Start Date
                        </label>
                        <input
                          type="date"
                          value={ev.start_date}
                          onChange={(e) => updateEvent(idx, { start_date: e.target.value })}
                          className="mt-0.5 w-full rounded-[7px] border border-[var(--border)] bg-white px-2 py-1 font-mono-tabular text-[11px] dark:bg-[#132240]"
                        />
                      </div>
                    </div>

                    <div>
                      <div className="flex justify-between text-[11px]">
                        <label htmlFor={`dur-${ev.id}`} className="text-[var(--ink-muted)]">
                          Duration (days)
                        </label>
                        <span className="font-mono-tabular font-semibold">{ev.duration_days}d</span>
                      </div>
                      <div className="mt-1 flex items-center gap-2">
                        <input
                          id={`dur-${ev.id}`}
                          type="range"
                          min={1}
                          max={25}
                          step={1}
                          value={ev.duration_days}
                          onChange={(e) => updateEvent(idx, { duration_days: parseInt(e.target.value, 10) })}
                          className="flex-1 accent-[#1D5CE6]"
                        />
                        <input
                          aria-label={`Duration days numeric for ${ev.title}`}
                          type="number"
                          min={1}
                          max={60}
                          value={ev.duration_days}
                          onChange={(e) =>
                            updateEvent(idx, {
                              duration_days: Math.max(1, parseInt(e.target.value, 10) || 1),
                            })
                          }
                          className="w-14 rounded-[7px] border border-[var(--border)] bg-white px-1.5 py-0.5 text-center font-mono-tabular text-xs dark:bg-[#132240]"
                        />
                      </div>
                    </div>

                    <div>
                      <div className="flex justify-between text-[11px]">
                        <label htmlFor={`cap-${ev.id}`} className="text-[var(--ink-muted)]">
                          Remaining Capacity (%)
                        </label>
                        <span className="font-mono-tabular font-semibold">
                          {ev.capacity_pct === 0 ? "0% (Full Shutdown)" : `${ev.capacity_pct}%`}
                        </span>
                      </div>
                      <div className="mt-1 flex items-center gap-2">
                        <input
                          id={`cap-${ev.id}`}
                          type="range"
                          min={0}
                          max={100}
                          step={10}
                          value={ev.capacity_pct}
                          onChange={(e) => updateEvent(idx, { capacity_pct: parseFloat(e.target.value) })}
                          className="flex-1 accent-[#1D5CE6]"
                        />
                        <input
                          aria-label={`Capacity percent numeric for ${ev.title}`}
                          type="number"
                          min={0}
                          max={100}
                          step={5}
                          value={ev.capacity_pct}
                          onChange={(e) =>
                            updateEvent(idx, {
                              capacity_pct: Math.max(0, Math.min(100, parseFloat(e.target.value) || 0)),
                            })
                          }
                          className="w-14 rounded-[7px] border border-[var(--border)] bg-white px-1.5 py-0.5 text-center font-mono-tabular text-xs dark:bg-[#132240]"
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>

        {/* Right: Green Alert + 4 Pastel Sparkline KPIs + Rounded Stock Runway */}
        <div className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-[14px] border border-[#BCEBD2] bg-gradient-to-r from-[#E9F9F1] to-[#F3FCF7] px-4 py-3 shadow-sm dark:border-emerald-400/35 dark:from-emerald-950/80 dark:to-emerald-900/55">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#16A34A] text-white">
                <CheckCircle2 className="h-3.5 w-3.5" />
              </span>
              <div>
                <div className="text-xs font-bold text-[#0F1D36] dark:text-white">
                  {liveSim.briefing_headline}
                </div>
                <div className="text-[11px] text-[#475569] dark:text-emerald-100/85">
                  {liveSim.overlapping_events_explanation}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              {pending && (
                <span className="rounded-full border border-[#1D5CE6] bg-[#EBF2FF] px-2.5 py-0.5 font-mono-tabular text-[11px] text-[#1D5CE6] dark:border-blue-400/40 dark:bg-blue-500/20 dark:text-blue-200">
                  Recalculating…
                </span>
              )}
              {liveSim.product_runways[0] && (
                <button
                  type="button"
                  onClick={() => onInspect({ kind: "runway", runway: liveSim.product_runways[0] })}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-[#1D5CE6] hover:underline dark:text-[#60A5FA]"
                >
                  View Details <ArrowRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {/* 4 Pastel Sparkline KPI Cards (no sparkline/currency collision) */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="flex flex-col justify-between gap-2 rounded-[14px] border border-[#FECDD3] bg-gradient-to-br from-[#FFF5F6] to-[#FFE4E8] p-3.5 shadow-sm dark:border-rose-500/35 dark:from-rose-950/45 dark:to-rose-900/25">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#9F1239] dark:text-rose-200">
                  <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#FECDD3] text-[#E11D48] dark:bg-rose-500/30 dark:text-rose-200">
                    <TrendingUp className="h-3 w-3" />
                  </span>
                  <span>Revenue at Risk</span>
                </div>
                <MiniSparkWave strokeColor="#EF4444" fillId="kpi-rose" />
              </div>
              <div className="whitespace-nowrap font-mono-tabular text-lg font-bold text-[#DC2626] dark:text-rose-300">
                {formatCurrency(liveSim.kpis.revenue_at_risk, locale, liveSim.kpis.currency)}
              </div>
            </div>

            <div className="flex flex-col justify-between gap-2 rounded-[14px] border border-[#BFDBFE] bg-gradient-to-br from-[#F4F9FF] to-[#DBEAFE] p-3.5 shadow-sm dark:border-blue-500/35 dark:from-blue-950/45 dark:to-blue-900/25">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#1E3A8A] dark:text-blue-200">
                  <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#BFDBFE] text-[#1D4ED8] dark:bg-blue-500/30 dark:text-blue-200">
                    <Box className="h-3 w-3" />
                  </span>
                  <span>Shortages</span>
                </div>
                <MiniSparkWave strokeColor="#2563EB" fillId="kpi-blue" />
              </div>
              <div className="whitespace-nowrap font-mono-tabular text-lg font-bold text-[#0F1D36] dark:text-white">
                {liveSim.kpis.open_shortages_count} ({totalShortfallUnits}u)
              </div>
            </div>

            <div className="flex flex-col justify-between gap-2 rounded-[14px] border border-[#BBF7D0] bg-gradient-to-br from-[#F2FDF6] to-[#DCFCE7] p-3.5 shadow-sm dark:border-emerald-500/35 dark:from-emerald-950/45 dark:to-emerald-900/25">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#166534] dark:text-emerald-200">
                  <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#BBF7D0] text-[#15803D] dark:bg-emerald-500/30 dark:text-emerald-200">
                    <ShoppingCart className="h-3 w-3" />
                  </span>
                  <span>Late Orders</span>
                </div>
                <MiniSparkWave strokeColor="#16A34A" fillId="kpi-green" />
              </div>
              <div className="whitespace-nowrap font-mono-tabular text-lg font-bold text-[#14532D] dark:text-emerald-200">
                {liveSim.kpis.exposed_orders_count}
              </div>
            </div>

            <div className="flex flex-col justify-between gap-2 rounded-[14px] border border-[#FED7AA] bg-gradient-to-br from-[#FFF9F2] to-[#FFEDD5] p-3.5 shadow-sm dark:border-amber-500/35 dark:from-amber-950/45 dark:to-amber-900/25">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#9A3412] dark:text-amber-200">
                  <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#FED7AA] text-[#C2410C] dark:bg-amber-500/30 dark:text-amber-200">
                    <Leaf className="h-3 w-3" />
                  </span>
                  <span>Est. Freight CO₂e</span>
                </div>
                <MiniSparkWave strokeColor="#D97706" fillId="kpi-amber" />
              </div>
              <div className="whitespace-nowrap font-mono-tabular text-lg font-bold text-[#7C2D12] dark:text-amber-200">
                {liveSim.kpis.total_co2_kg_action.toFixed(0)} kg
              </div>
            </div>
          </div>

          <StockRunway
            runways={liveSim.product_runways}
            onSelectRunway={(r) => onInspect({ kind: "runway", runway: r })}
            eventStartDate={draft.events[0]?.start_date || draft.horizon_start}
            locale={locale}
            currency={liveSim.kpis.currency}
            versionBadge={draft.version || 4}
          />
        </div>
      </div>

      {/* Side-by-Side Scenario Comparison on Identical Horizon */}
      <section className="supply-card p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] pb-3">
          <div>
            <h2 className="text-sm font-bold text-[var(--ink)]">Side-by-Side Scenario Comparison</h2>
            <p className="text-xs text-[var(--ink-muted)]">
              Evaluated on identical snapshot & planning horizon ({draft.horizon_start}, {draft.horizon_days}d).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              aria-label="Left comparison scenario"
              value={compareLeft}
              onChange={(e) => setCompareLeft(e.target.value)}
              className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5"
            >
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <span className="text-[var(--ink-muted)]">vs</span>
            <select
              aria-label="Right comparison scenario"
              value={compareRight}
              onChange={(e) => setCompareRight(e.target.value)}
              className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5"
            >
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleRunCompare}
              className="inline-flex items-center gap-1.5 rounded-[8px] bg-[#1D5CE6] px-3.5 py-1.5 font-semibold text-white hover:bg-[#1549BF]"
            >
              <GitCompare className="h-3.5 w-3.5" /> Compare
            </button>
          </div>
        </div>

        {comparison && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs font-mono-tabular">
              <thead>
                <tr className="border-b border-[var(--border)] text-[var(--ink-muted)]">
                  <th className="py-1.5">Metric</th>
                  <th className="py-1.5 text-right">{comparison.left.scenario.name}</th>
                  <th className="py-1.5 text-right">{comparison.right.scenario.name}</th>
                  <th className="py-1.5 text-right">Delta (Right − Left)</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-[var(--border)]/60">
                  <td className="py-1.5 font-sans">Revenue at Risk</td>
                  <td className="py-1.5 text-right">
                    {formatCurrency(comparison.left.kpis.revenue_at_risk, locale)}
                  </td>
                  <td className="py-1.5 text-right text-[var(--brick)]">
                    {formatCurrency(comparison.right.kpis.revenue_at_risk, locale)}
                  </td>
                  <td className="py-1.5 text-right font-semibold">
                    {formatCurrency(comparison.deltas.revenue_at_risk_diff, locale)}
                  </td>
                </tr>
                <tr className="border-b border-[var(--border)]/60">
                  <td className="py-1.5 font-sans">Exposed Orders</td>
                  <td className="py-1.5 text-right">{comparison.left.kpis.exposed_orders_count}</td>
                  <td className="py-1.5 text-right">{comparison.right.kpis.exposed_orders_count}</td>
                  <td className="py-1.5 text-right font-semibold">
                    {comparison.deltas.exposed_orders_diff >= 0 ? "+" : ""}
                    {comparison.deltas.exposed_orders_diff}
                  </td>
                </tr>
                <tr>
                  <td className="py-1.5 font-sans">Incremental Action Cost</td>
                  <td className="py-1.5 text-right">
                    {formatCurrency(comparison.left.kpis.incremental_cost, locale)}
                  </td>
                  <td className="py-1.5 text-right">
                    {formatCurrency(comparison.right.kpis.incremental_cost, locale)}
                  </td>
                  <td className="py-1.5 text-right font-semibold">
                    {formatCurrency(comparison.deltas.incremental_cost_diff, locale)}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
