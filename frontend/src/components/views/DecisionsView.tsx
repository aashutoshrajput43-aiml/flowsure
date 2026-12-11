"use client";

import React, { useEffect, useState } from "react";
import { Check, History, RotateCcw, ShieldCheck, Sliders, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { formatCurrency } from "@/lib/i18n";
import type {
  DecisionOption,
  DecisionRecord,
  Locale,
  SimulationResult,
  UserOut,
} from "@/lib/types";

interface DecisionsViewProps {
  simulation: SimulationResult;
  user: UserOut;
  locale: Locale;
  onRefreshAll: () => Promise<void>;
}

export function DecisionsView({
  simulation,
  user,
  locale,
  onRefreshAll,
}: DecisionsViewProps) {
  const [records, setRecords] = useState<DecisionRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<Array<Record<string, unknown>>>([]);
  const [governance, setGovernance] = useState<{
    preferences: {
      w_cost: number;
      w_service: number;
      w_co2: number;
      approvals_count: number;
      rejections_count: number;
      history_influence: Array<{ timestamp: string; option_code: string; outcome: string; resulting_weights: Record<string, number> }>;
    };
    approval_rules: Array<{ id: string; name: string; enabled: number; max_incremental_cost: number }>;
  } | null>(null);

  const [selectedShortageIdx, setSelectedShortageIdx] = useState(0);
  const [rejectedCodes, setRejectedCodes] = useState<Record<string, boolean>>({});
  const [editingOpt, setEditingOpt] = useState<{
    option: DecisionOption;
    qty: number;
    supplier_code: string;
    transport_mode: "road" | "air" | "sea" | "none";
    reason: string;
    repriced?: {
      computed_cost: number;
      computed_margin_effect: number;
      computed_co2_kg: number;
      computed_delivery_date: string;
      required_role: "planner" | "manager";
    };
  } | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  async function loadDecisionsData() {
    const [decs, gov, aud] = await Promise.all([
      api.listDecisions(simulation.scenario.id),
      api.getGovernance(),
      api.getAuditLogs(),
    ]);
    setRecords(decs);
    setGovernance(gov);
    setAuditLogs(aud);
  }

  useEffect(() => {
    loadDecisionsData();
  }, [simulation.scenario.id, simulation.scenario.version]);

  const shortages = simulation.component_shortages;
  const activeShortage = shortages[selectedShortageIdx] || shortages[0];

  async function handleStartModify(opt: DecisionOption) {
    setEditingOpt({
      option: opt,
      qty: opt.qty,
      supplier_code: opt.supplier_code || "",
      transport_mode: opt.transport_mode,
      reason: "",
    });
  }

  async function handleRepriceEdit(nextQty: number, nextMode: "road" | "air" | "sea" | "none", nextSup: string) {
    if (!editingOpt) return;
    setEditingOpt({ ...editingOpt, qty: nextQty, transport_mode: nextMode, supplier_code: nextSup });
    try {
      const repriced = await api.revalidateOption({
        scenario_id: simulation.scenario.id,
        scenario_version: simulation.scenario.version,
        shortage_key: activeShortage.shortage_key,
        option_code: editingOpt.option.option_code,
        option_label: editingOpt.option.option_label,
        action_type: editingOpt.option.action_type,
        supplier_code: nextSup || null,
        source_warehouse: editingOpt.option.source_warehouse || null,
        target_warehouse: editingOpt.option.target_warehouse,
        sku: editingOpt.option.sku,
        qty: nextQty,
        transport_mode: nextMode,
      });
      setEditingOpt((prev) => (prev ? { ...prev, repriced } : null));
      setFeedback(null);
    } catch (e) {
      setFeedback({ kind: "err", text: (e as Error).message });
    }
  }

  async function handleSubmitOption(
    opt: DecisionOption,
    qtyOverride?: number,
    modeOverride?: "road" | "air" | "sea" | "none",
    supOverride?: string,
    reason = ""
  ) {
    setFeedback(null);
    try {
      const res = await api.submitDecision({
        scenario_id: simulation.scenario.id,
        scenario_version: simulation.scenario.version,
        shortage_key: activeShortage.shortage_key,
        option_code: opt.option_code,
        option_label: opt.option_label,
        action_type: opt.action_type,
        supplier_code: supOverride !== undefined ? supOverride || null : opt.supplier_code || null,
        source_warehouse: opt.source_warehouse || null,
        target_warehouse: opt.target_warehouse,
        sku: opt.sku,
        qty: qtyOverride ?? opt.qty,
        transport_mode: modeOverride ?? opt.transport_mode,
        reason: reason || `Submitted ${opt.option_code} option`,
        idempotency_key: `${simulation.scenario.id}:${simulation.scenario.version}:${opt.option_code}:${qtyOverride ?? opt.qty}:${Date.now()}`,
      });
      setEditingOpt(null);
      setFeedback({
        kind: "ok",
        text:
          res.status === "pending_manager"
            ? `Decision ${res.id} submitted and queued for Manager approval (exceeds ₹1,00,000 threshold).`
            : `Decision ${res.id} approved and applied to scenario projection.`,
      });
      await loadDecisionsData();
      await onRefreshAll();
    } catch (e) {
      setFeedback({ kind: "err", text: (e as Error).message });
    }
  }

  async function handleApproveRecord(id: string) {
    setFeedback(null);
    try {
      await api.approveDecision(id, `Approved by ${user.name}`);
      setFeedback({ kind: "ok", text: `Decision ${id} approved.` });
      await loadDecisionsData();
      await onRefreshAll();
    } catch (e) {
      setFeedback({ kind: "err", text: (e as Error).message });
    }
  }

  async function handleRejectRecord(id: string) {
    setFeedback(null);
    try {
      await api.rejectDecision(id, `Rejected by ${user.name}`);
      setFeedback({ kind: "ok", text: `Decision ${id} rejected.` });
      await loadDecisionsData();
      await onRefreshAll();
    } catch (e) {
      setFeedback({ kind: "err", text: (e as Error).message });
    }
  }

  async function handleUndoRecord(id: string) {
    setFeedback(null);
    try {
      await api.undoDecision(id, `Compensating undo by ${user.name}`);
      setFeedback({
        kind: "ok",
        text: `Logged compensating undo for ${id}. Original decision preserved in audit log.`,
      });
      await loadDecisionsData();
      await onRefreshAll();
    } catch (e) {
      setFeedback({ kind: "err", text: (e as Error).message });
    }
  }

  return (
    <div className="space-y-6">
      <header className="supply-card flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-[var(--ink)]">Decision Review Queue</h1>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            MILP-computed alternatives beside constraint evidence. Manager approval required above ₹1,00,000.
          </p>
        </div>
        {governance && (
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 font-mono-tabular font-medium text-[var(--ink)]">
              Balanced weights: Cost {(governance.preferences.w_cost * 100).toFixed(0)}% · Service{" "}
              {(governance.preferences.w_service * 100).toFixed(0)}% · CO₂e{" "}
              {(governance.preferences.w_co2 * 100).toFixed(0)}%
            </div>
            <button
              type="button"
              onClick={async () => {
                await api.resetPreferences();
                await loadDecisionsData();
                await onRefreshAll();
              }}
              className="rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1.5 text-[11px] font-semibold text-[var(--ink)] hover:border-[var(--petrol)] hover:text-[var(--petrol)]"
            >
              Reset learned weights
            </button>
          </div>
        )}
      </header>

      {feedback && (
        <div
          role="status"
          className={`border-l-2 px-3 py-2 text-xs ${
            feedback.kind === "err"
              ? "border-l-[var(--brick)] bg-[var(--brick-soft)] text-[var(--brick)]"
              : "border-l-[var(--evergreen)] bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Queue list on the left, selected decision detail on the right */}
      {!activeShortage ? (
        <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-6 text-xs text-[var(--evergreen)]">
          No open shortages in active scenario. All demand is covered.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-[300px_1fr]">
          {/* Left Queue + Constraint Evidence + Governance */}
          <aside className="space-y-4">
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-3 text-xs">
              <div className="mb-2 font-semibold uppercase tracking-wider text-[11px] text-[var(--ink-muted)]">
                Shortage queue ({shortages.length})
              </div>
              <div className="space-y-1.5">
                {shortages.map((s, idx) => {
                  const isSel = idx === selectedShortageIdx;
                  return (
                    <button
                      key={s.shortage_key}
                      type="button"
                      onClick={() => setSelectedShortageIdx(idx)}
                      className={`flex w-full items-center justify-between rounded-[6px] border px-3 py-2 text-left ${
                        isSel
                          ? "border-[var(--petrol)] bg-[var(--petrol-soft)] text-[var(--ink)]"
                          : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink-muted)] hover:border-[var(--petrol)]"
                      }`}
                    >
                      <div>
                        <div className="font-mono-tabular font-semibold text-[var(--ink)]">{s.component_sku}</div>
                        <div className="text-[11px]">
                          {s.warehouse_code} · from {s.first_shortage_date}
                        </div>
                      </div>
                      <span className="font-mono-tabular font-semibold text-[var(--brick)]">
                        -{s.shortfall_qty}u
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs">
              <h3 className="font-semibold text-[var(--ink)]">Constraint &amp; emissions evidence</h3>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-[var(--ink-muted)]">
                {activeShortage.options[0]?.evidence.constraints_quoted.map((c, i) => (
                  <li key={i}>{c}</li>
                ))}
              </ul>
              <div className="mt-3 border-t border-[var(--border)] pt-2 text-[11px] text-[var(--ink-muted)]">
                {activeShortage.options[0]?.evidence.emissions_basis}
              </div>
            </div>

            {governance && (
              <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                  <ShieldCheck className="h-4 w-4 text-[var(--petrol)]" />
                  Scoped auto-approval rules
                </div>
                <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
                  Disabled by default. Only Manager or Admin can enable scoped low-cost rules.
                </p>
                <div className="mt-2 space-y-2">
                  {governance.approval_rules.map((r) => (
                    <div key={r.id} className="flex items-center justify-between rounded-[6px] border border-[var(--border)] p-2">
                      <div>
                        <div className="font-medium">{r.name}</div>
                        <div className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                          Max cost ≤ {formatCurrency(r.max_incremental_cost, locale)}
                        </div>
                      </div>
                      <button
                        type="button"
                        disabled={user.role !== "manager" && user.role !== "admin"}
                        onClick={async () => {
                          await api.toggleRule(r.id, !r.enabled);
                          await loadDecisionsData();
                        }}
                        className={`rounded-[4px] border px-2 py-1 font-mono-tabular text-[10px] font-semibold disabled:opacity-50 ${
                          r.enabled
                            ? "border-[var(--evergreen)] bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                            : "border-[var(--border)] text-[var(--ink-muted)]"
                        }`}
                      >
                        {r.enabled ? "ENABLED" : "DISABLED"}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </aside>

          {/* Right: Aligned Alternatives Comparison & Detail with Sticky Action Bar */}
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[var(--border)] bg-[var(--bg-elevated)] px-4 py-2.5 text-xs">
              <div>
                <span className="font-mono-tabular font-semibold">{activeShortage.component_sku}</span> —{" "}
                {activeShortage.component_name} at {activeShortage.warehouse_code} (Short{" "}
                <strong className="font-mono-tabular text-[var(--brick)]">
                  {activeShortage.shortfall_qty}u
                </strong>{" "}
                from {activeShortage.first_shortage_date})
              </div>
            </div>

            <div className="space-y-3">
              {activeShortage.options
                .filter((o) => !rejectedCodes[o.option_code])
                .map((opt) => (
                  <div
                    key={opt.option_code}
                    className={`rounded-[8px] border bg-[var(--bg-panel)] p-4 ${
                      opt.is_policy_recommendation
                        ? "border-dashed border-[var(--petrol)]"
                        : opt.option_code === "DO_NOTHING"
                        ? "border-[var(--brick)]/50"
                        : "border-[var(--border)]"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="rounded-[4px] border border-[var(--border-strong)] px-1.5 py-0.5 font-mono-tabular text-[10px] font-semibold">
                            {opt.option_code}
                          </span>
                          <span className="text-sm font-semibold text-[var(--ink)]">{opt.option_label}</span>
                          {opt.is_policy_recommendation && (
                            <span className="rounded-[4px] bg-[var(--petrol-soft)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--petrol)]">
                              Future policy (not immediate)
                            </span>
                          )}
                        </div>
                        <p className="mt-1.5 text-xs text-[var(--ink-muted)]">{opt.why_this}</p>
                      </div>
                      <span
                        className={`rounded-[4px] px-2 py-0.5 font-mono-tabular text-[10px] font-semibold ${
                          opt.required_role === "manager"
                            ? "bg-[var(--amber-soft)] text-[var(--amber)]"
                            : "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                        }`}
                      >
                        Auth: {opt.required_role.toUpperCase()}
                      </span>
                    </div>

                    <div className="mt-3 grid grid-cols-2 gap-2 border-y border-[var(--border)] py-2 font-mono-tabular text-xs sm:grid-cols-6">
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">Quantity</div>
                        <div className="font-semibold">
                          {opt.qty}u (lot {opt.lot_size})
                        </div>
                      </div>
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">Delivery</div>
                        <div>{opt.expected_delivery_date || "N/A"}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">Late units</div>
                        <div className={opt.late_units > 0 ? "text-[var(--brick)]" : "text-[var(--evergreen)]"}>
                          {opt.late_units}u
                        </div>
                      </div>
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">Inc. cost</div>
                        <div>{formatCurrency(opt.incremental_cost, locale)}</div>
                      </div>
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">Margin effect</div>
                        <div className={opt.margin_effect >= 0 ? "text-[var(--evergreen)]" : "text-[var(--brick)]"}>
                          {simulation.needs_prices ? "Unknown prices" : formatCurrency(opt.margin_effect, locale)}
                        </div>
                      </div>
                      <div>
                        <div className="text-[10px] text-[var(--ink-muted)]">CO₂e</div>
                        <div>{opt.co2_kg} kg</div>
                      </div>
                    </div>

                    <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                      <div className="text-[var(--ink-muted)]">
                        Confidence: <strong className="text-[var(--ink)]">{opt.confidence}</strong> — {opt.confidence_basis}
                      </div>
                      {!opt.is_policy_recommendation && (
                        <div className="flex flex-wrap gap-2">
                          {opt.option_code !== "DO_NOTHING" && (
                            <button
                              type="button"
                              onClick={() => handleStartModify(opt)}
                              className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--border)] px-2.5 py-1 text-xs hover:border-[var(--petrol)]"
                            >
                              <Sliders className="h-3 w-3" /> Modify qty / mode
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => setRejectedCodes((prev) => ({ ...prev, [opt.option_code]: true }))}
                            className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--border)] px-2.5 py-1 text-xs text-[var(--brick)] hover:border-[var(--brick)]"
                          >
                            <XCircle className="h-3 w-3" /> Reject candidate
                          </button>
                          <button
                            type="button"
                            onClick={() => handleSubmitOption(opt)}
                            className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1 text-xs font-medium text-white hover:opacity-90"
                          >
                            <Check className="h-3 w-3" /> Submit decision
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
            </div>

            {/* Sticky Quick Decision Action Bar */}
            {(() => {
              const primaryOpt = activeShortage.options.find(
                (o) => !rejectedCodes[o.option_code] && !o.is_policy_recommendation && o.option_code !== "DO_NOTHING"
              );
              if (!primaryOpt) return null;
              return (
                <div className="sticky bottom-3 z-20 flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-[#1D5CE6]/30 bg-[var(--bg-panel)] px-4 py-3 text-xs shadow-xl ring-1 ring-black/5">
                  <div>
                    <span className="font-semibold text-[var(--ink)]">Top feasible candidate:</span>{" "}
                    <span className="font-mono-tabular text-[var(--petrol)]">{primaryOpt.option_label}</span>{" "}
                    <span className="font-mono-tabular text-[var(--ink-muted)]">
                      ({primaryOpt.qty}u · {formatCurrency(primaryOpt.incremental_cost, locale)})
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleSubmitOption(primaryOpt)}
                      className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
                    >
                      <Check className="h-3.5 w-3.5" /> Approve &amp; submit
                    </button>
                    <button
                      type="button"
                      onClick={() => handleStartModify(primaryOpt)}
                      className="rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 font-medium"
                    >
                      Modify
                    </button>
                    <button
                      type="button"
                      onClick={() => setRejectedCodes((prev) => ({ ...prev, [primaryOpt.option_code]: true }))}
                      className="rounded-[6px] border border-[var(--brick)] px-3 py-1.5 font-medium text-[var(--brick)]"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              );
            })()}

            {/* Inline Modification & Live Repricing Panel */}
            {editingOpt && (
              <div className="border-2 border-[var(--petrol)] bg-[var(--bg-panel)] p-4 text-xs">
                <div className="mb-2 flex items-center justify-between font-semibold">
                  <span>Modify & Revalidate: {editingOpt.option.option_label}</span>
                  <button type="button" onClick={() => setEditingOpt(null)} className="text-[var(--ink-muted)]">
                    Cancel
                  </button>
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="block text-[10px] text-[var(--ink-muted)]">
                      Quantity (lot multiple {editingOpt.option.lot_size}u)
                    </label>
                    <input
                      type="number"
                      step={editingOpt.option.lot_size}
                      min={editingOpt.option.lot_size}
                      value={editingOpt.qty}
                      onChange={(e) =>
                        handleRepriceEdit(
                          parseFloat(e.target.value) || 0,
                          editingOpt.transport_mode,
                          editingOpt.supplier_code
                        )
                      }
                      className="mt-1 w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1 font-mono-tabular"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-[var(--ink-muted)]">Transport Mode</label>
                    <select
                      value={editingOpt.transport_mode}
                      onChange={(e) =>
                        handleRepriceEdit(
                          editingOpt.qty,
                          e.target.value as "road" | "air" | "sea",
                          editingOpt.supplier_code
                        )
                      }
                      className="mt-1 w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1"
                    >
                      <option value="road">Road (lower CO₂e)</option>
                      <option value="air">Air (faster arrival)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[10px] text-[var(--ink-muted)]">Reason</label>
                    <input
                      type="text"
                      value={editingOpt.reason}
                      onChange={(e) => setEditingOpt({ ...editingOpt, reason: e.target.value })}
                      placeholder="Planner justification..."
                      className="mt-1 w-full border border-[var(--border)] bg-[var(--bg)] px-2 py-1"
                    />
                  </div>
                </div>

                {editingOpt.repriced && (
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--border)] pt-2 font-mono-tabular">
                    <div>
                      Repriced: <strong>{formatCurrency(editingOpt.repriced.computed_cost, locale)}</strong> ·{" "}
                      {editingOpt.repriced.computed_co2_kg} kg CO₂e · Arrival{" "}
                      {editingOpt.repriced.computed_delivery_date} · Authority:{" "}
                      <strong>{editingOpt.repriced.required_role.toUpperCase()}</strong>
                    </div>
                    <button
                      type="button"
                      onClick={() =>
                        handleSubmitOption(
                          editingOpt.option,
                          editingOpt.qty,
                          editingOpt.transport_mode,
                          editingOpt.supplier_code,
                          editingOpt.reason
                        )
                      }
                      className="border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1 font-sans text-xs font-medium text-white"
                    >
                      Submit Modified Plan
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Recorded Decisions Queue & Immutable Decision Log */}
      <section className="supply-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <History className="h-4 w-4 text-[var(--petrol)]" />
            Decision Queue & Immutable Audit Trail ({records.length})
          </div>
          <span className="text-[11px] text-[var(--ink-muted)]">
            Undo logs a compensating reversal; simulation undos never dispatch external ERP orders.
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-[var(--border)] bg-[var(--bg-elevated)] text-[var(--ink-muted)]">
                <th className="px-3 py-2">ID / Timestamp</th>
                <th className="px-3 py-2">Action</th>
                <th className="px-3 py-2 text-right">Qty / Cost</th>
                <th className="px-3 py-2">Authority</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Reason</th>
                <th className="px-3 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
              {records.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-4 font-sans text-[var(--ink-muted)]">
                    No decisions submitted for this scenario yet.
                  </td>
                </tr>
              ) : (
                records.map((d) => (
                  <tr key={d.id}>
                    <td className="px-3 py-2">
                      <div className="font-semibold">{d.id}</div>
                      <div className="text-[10px] text-[var(--ink-muted)]">
                        v{d.scenario_version} · {d.created_at.slice(0, 16).replace("T", " ")}
                      </div>
                    </td>
                    <td className="px-3 py-2 font-sans">
                      <div className="font-medium">{d.option_label}</div>
                      <div className="text-[11px] text-[var(--ink-muted)]">
                        {d.sku} → {d.target_warehouse} ({d.transport_mode})
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div>{d.qty}u</div>
                      <div className="text-[11px] text-[var(--ink-muted)]">
                        {formatCurrency(d.computed_cost, locale)}
                      </div>
                    </td>
                    <td className="px-3 py-2 uppercase">{d.required_role}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                          d.status === "approved"
                            ? "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                            : d.status === "pending_manager"
                            ? "bg-[var(--amber-soft)] text-[var(--amber)]"
                            : "bg-[var(--brick-soft)] text-[var(--brick)]"
                        }`}
                      >
                        {d.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-sans text-[11px] text-[var(--ink-muted)]">{d.reason}</td>
                    <td className="px-3 py-2 text-right font-sans">
                      <div className="inline-flex gap-1.5">
                        {(d.status === "proposed" || d.status === "pending_manager") && (
                          <>
                            <button
                              type="button"
                              onClick={() => handleApproveRecord(d.id)}
                              className="border border-[var(--evergreen)] px-2 py-0.5 text-[11px] text-[var(--evergreen)] hover:bg-[var(--evergreen-soft)]"
                            >
                              Approve
                            </button>
                            <button
                              type="button"
                              onClick={() => handleRejectRecord(d.id)}
                              className="border border-[var(--brick)] px-2 py-0.5 text-[11px] text-[var(--brick)] hover:bg-[var(--brick-soft)]"
                            >
                              Reject
                            </button>
                          </>
                        )}
                        {d.status === "approved" && (
                          <button
                            type="button"
                            onClick={() => handleUndoRecord(d.id)}
                            className="inline-flex items-center gap-1 border border-[var(--border)] px-2 py-0.5 text-[11px] hover:border-[var(--brick)]"
                          >
                            <RotateCcw className="h-3 w-3" /> Compensating Undo
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Audit Event Log */}
        <div className="border-t border-[var(--border)] bg-[var(--bg-elevated)]/40 px-4 py-3">
          <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
            Recent Server Audit Events
          </div>
          <div className="max-h-36 space-y-1 overflow-y-auto font-mono-tabular text-[11px] text-[var(--ink-muted)]">
            {auditLogs.slice(0, 12).map((a) => (
              <div key={String(a.id)} className="flex flex-wrap justify-between gap-2">
                <span>
                  <strong className="text-[var(--ink)]">{String(a.action)}</strong> · {String(a.entity_type)}:{String(a.entity_id)} · actor={String(a.actor_id)} ({String(a.actor_role)})
                </span>
                <span>{String(a.created_at).slice(0, 19).replace("T", " ")}</span>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
