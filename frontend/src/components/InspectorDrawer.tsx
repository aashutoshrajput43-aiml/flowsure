"use client";

import React, { useEffect, useState } from "react";
import { MessageSquare, X } from "lucide-react";
import { api } from "@/lib/api";
import { formatCurrency, formatShortDate } from "@/lib/i18n";
import type { InspectorTarget, Locale, SimulationResult } from "@/lib/types";

interface InspectorDrawerProps {
  target: InspectorTarget | null;
  simulation: SimulationResult;
  locale: Locale;
  onClose: () => void;
  onJumpToDecisions: (shortageKey?: string) => void;
}

export function InspectorDrawer({
  target,
  simulation,
  locale,
  onClose,
  onJumpToDecisions,
}: InspectorDrawerProps) {
  const [comments, setComments] = useState<Array<Record<string, unknown>>>([]);
  const [commentText, setCommentText] = useState("");
  const [submittingComment, setSubmittingComment] = useState(false);

  const entityKey =
    target?.kind === "runway"
      ? { type: "product", id: `${target.runway.warehouse_code}:${target.runway.sku}` }
      : target?.kind === "shortage"
      ? { type: "shortage", id: target.shortage.shortage_key }
      : target?.kind === "briefing"
      ? { type: "scenario", id: simulation.scenario.id || "active" }
      : target?.kind === "order"
      ? { type: "order", id: target.order.order_ref }
      : target?.kind === "supplier"
      ? { type: "supplier", id: target.supplierCode }
      : null;

  useEffect(() => {
    if (!entityKey) return;
    api
      .getComments(entityKey.type, entityKey.id)
      .then(setComments)
      .catch(() => setComments([]));
  }, [entityKey?.type, entityKey?.id]);

  if (!target) return null;

  async function handleAddComment(e: React.FormEvent) {
    e.preventDefault();
    if (!entityKey || !commentText.trim()) return;
    setSubmittingComment(true);
    try {
      const added = (await api.addComment(entityKey.type, entityKey.id, commentText.trim())) as Record<
        string,
        unknown
      >;
      setComments((prev) => [...prev, added]);
      setCommentText("");
    } finally {
      setSubmittingComment(false);
    }
  }

  return (
    <aside
      aria-label="Contextual Record Inspector"
      className="fixed inset-0 z-40 flex flex-col border-l border-[var(--border)] bg-[var(--bg-panel)] lg:static lg:inset-auto lg:w-[390px] lg:shrink-0"
    >
      <div className="flex items-center justify-between border-b border-[var(--border)] bg-[var(--bg-elevated)] px-4 py-3">
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--petrol)]">
            Contextual Ledger Inspector
          </div>
          <div className="text-sm font-semibold text-[var(--ink)]">
            {target.kind === "briefing" && "Briefing Causal Chain"}
            {target.kind === "runway" && `${target.runway.sku} · ${target.runway.warehouse_code}`}
            {target.kind === "shortage" && `${target.shortage.component_sku} Shortage`}
            {target.kind === "order" && `Order ${target.order.order_ref}`}
            {target.kind === "supplier" && `Supplier ${target.supplierCode}`}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close inspector"
          className="border border-[var(--border)] p-1 text-[var(--ink-muted)] hover:border-[var(--ink)] hover:text-[var(--ink)]"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto p-4 text-xs">
        {target.kind === "briefing" && (
          <div className="space-y-4">
            <div className="border-l-2 border-l-[var(--brick)] bg-[var(--brick-soft)] p-3">
              <div className="font-semibold text-[var(--brick)]">{simulation.briefing_headline}</div>
              <p className="mt-1 text-[var(--ink)]">{simulation.briefing_subtext}</p>
            </div>

            {simulation.component_shortages.map((sh) => (
              <div key={sh.shortage_key} className="space-y-2 border-b border-[var(--border)] pb-3">
                <div className="flex justify-between font-semibold">
                  <span>Component</span>
                  <span className="font-mono-tabular">
                    {sh.component_sku} ({sh.component_name})
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Explaining Suppliers</span>
                  <span className="font-mono-tabular">
                    {sh.explaining_suppliers.join(", ")}
                    {sh.single_point_of_failure ? " (Sole Source)" : ""}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Last Units Consumed</span>
                  <span className="font-mono-tabular">{sh.last_units_consumed_date || "N/A"}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">First Unfulfilled Demand</span>
                  <span className="font-mono-tabular font-semibold text-[var(--brick)]">
                    {sh.first_shortage_date} ({sh.shortfall_qty}u short)
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Dependent Products</span>
                  <span className="font-mono-tabular">{sh.affected_products.join(", ")}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Exposed Orders</span>
                  <span className="font-mono-tabular">{sh.affected_orders.join(", ") || "None"}</span>
                </div>
                <button
                  type="button"
                  onClick={() => onJumpToDecisions(sh.shortage_key)}
                  className="mt-2 w-full border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 text-center font-medium text-white hover:opacity-90"
                >
                  Open mitigation options ({sh.options.length})
                </button>
              </div>
            ))}
          </div>
        )}

        {target.kind === "runway" && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2 border border-[var(--border)] bg-[var(--bg-elevated)] p-2.5 font-mono-tabular">
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">Days of Stock</div>
                <div className="text-sm font-semibold">{target.runway.days_of_stock}d</div>
              </div>
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">Exposed Revenue</div>
                <div className="text-sm font-semibold text-[var(--brick)]">
                  {formatCurrency(target.runway.exposed_revenue, locale, simulation.kpis.currency)}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">Safety Breach</div>
                <div>{target.runway.safety_breach_date || "None"}</div>
              </div>
              <div>
                <div className="text-[10px] text-[var(--ink-muted)]">First Unfulfilled</div>
                <div className="font-semibold text-[var(--brick)]">
                  {target.runway.first_unfulfilled_demand_date || "None in horizon"}
                </div>
              </div>
            </div>

            <div>
              <div className="mb-1.5 font-semibold text-[var(--ink)]">Dependent Components & Orders</div>
              <div className="text-[var(--ink-muted)]">
                BOM Components: <span className="font-mono-tabular text-[var(--ink)]">{target.runway.dependent_components.join(", ")}</span>
              </div>
              <div className="mt-1 text-[var(--ink-muted)]">
                Exposed Orders:{" "}
                <span className="font-mono-tabular text-[var(--ink)]">
                  {target.runway.affected_orders.join(", ") || "None"}
                </span>
              </div>
            </div>

            <div>
              <div className="mb-1.5 font-semibold text-[var(--ink)]">
                Daily Inventory Ledger (End-of-Day Convention)
              </div>
              <div className="max-h-72 overflow-y-auto border border-[var(--border)]">
                <table className="w-full border-collapse text-[11px] font-mono-tabular">
                  <thead className="sticky top-0 bg-[var(--bg-elevated)] text-[var(--ink-muted)]">
                    <tr className="border-b border-[var(--border)]">
                      <th className="px-2 py-1 text-left">Date</th>
                      <th className="px-1.5 py-1 text-right">Open</th>
                      <th className="px-1.5 py-1 text-right">Dem</th>
                      <th className="px-1.5 py-1 text-right">Short</th>
                      <th className="px-1.5 py-1 text-right">Close</th>
                      <th className="px-1.5 py-1 text-right">Act</th>
                    </tr>
                  </thead>
                  <tbody>
                    {target.runway.series.map((pt) => (
                      <tr
                        key={pt.date}
                        className={`border-b border-[var(--border)]/60 ${
                          pt.status === "shortage"
                            ? "bg-[var(--brick-soft)]"
                            : pt.status === "safety_breach"
                            ? "bg-[var(--amber-soft)]"
                            : ""
                        }`}
                      >
                        <td className="px-2 py-1">{formatShortDate(pt.date, locale)}</td>
                        <td className="px-1.5 py-1 text-right">{pt.opening_stock}</td>
                        <td className="px-1.5 py-1 text-right">{pt.demand}</td>
                        <td className="px-1.5 py-1 text-right font-semibold text-[var(--brick)]">
                          {pt.unfulfilled_demand > 0 ? pt.unfulfilled_demand : "-"}
                        </td>
                        <td className="px-1.5 py-1 text-right">{pt.closing_stock}</td>
                        <td className="px-1.5 py-1 text-right text-[var(--evergreen)]">
                          {pt.action_closing_stock}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {target.kind === "order" && (() => {
          const matchingShortage = simulation.component_shortages.find(
            (cs) => cs.component_sku === target.order.explaining_component && cs.warehouse_code === target.order.warehouse_code
          );
          return (
            <div className="space-y-4">
              <div className="border-l-2 border-l-[var(--petrol)] bg-[var(--bg-elevated)] p-3">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--petrol)]">
                  Causal Chain: Supplier → Component → Product → Order
                </div>
                <div className="mt-1.5 font-mono-tabular text-[11px] leading-relaxed">
                  {matchingShortage
                    ? `${matchingShortage.explaining_suppliers.join(", ")} → ${matchingShortage.component_sku} → ${target.order.sku} → ${target.order.order_ref}`
                    : `Direct stock → ${target.order.sku} → ${target.order.order_ref}`}
                </div>
              </div>

              <div className="space-y-1.5 border border-[var(--border)] p-3 font-mono-tabular">
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Customer</span>
                  <span className="font-sans">{target.order.customer_name}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Product</span>
                  <span>
                    {target.order.sku} ({target.order.qty}u)
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">Promised Date</span>
                  <span>{target.order.due_date}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">No-Action Delay</span>
                  <span className={target.order.days_late_no_action > 0 ? "font-semibold text-[var(--brick)]" : "text-[var(--evergreen)]"}>
                    {target.order.days_late_no_action > 0 ? `+${target.order.days_late_no_action}d (${target.order.late_units_no_action}u late)` : "On time"}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-[var(--ink-muted)]">With-Action Delay</span>
                  <span className="text-[var(--evergreen)]">
                    {target.order.days_late_with_action > 0 ? `+${target.order.days_late_with_action}d` : "On time"}
                  </span>
                </div>
              </div>

              {matchingShortage && (
                <div className="space-y-2 border-t border-[var(--border)] pt-3">
                  <div className="font-semibold text-[var(--ink)]">Feasible Actions</div>
                  {matchingShortage.options
                    .filter((o) => !o.is_policy_recommendation && o.option_code !== "DO_NOTHING")
                    .slice(0, 3)
                    .map((opt) => (
                      <div key={opt.option_code} className="border border-[var(--border)] p-2.5">
                        <div className="flex justify-between font-semibold">
                          <span>{opt.option_code}</span>
                          <span className="font-mono-tabular">
                            {formatCurrency(opt.incremental_cost, locale, simulation.kpis.currency)}
                          </span>
                        </div>
                        <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">{opt.option_label}</div>
                        <div className="mt-1 font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                          Arrives {opt.expected_delivery_date} · {opt.co2_kg} kg CO₂e · Auth: {opt.required_role}
                        </div>
                      </div>
                    ))}
                  <button
                    type="button"
                    onClick={() => onJumpToDecisions(matchingShortage.shortage_key)}
                    className="w-full border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
                  >
                    Authorize action in Decisions
                  </button>
                </div>
              )}
            </div>
          );
        })()}

        {target.kind === "supplier" && (
          <div className="space-y-2">
            {simulation.supplier_health
              .filter((s) => s.code === target.supplierCode)
              .map((s) => (
                <div key={s.code} className="space-y-2 border border-[var(--border)] p-3 font-mono-tabular">
                  <div className="font-sans text-sm font-semibold">{s.name}</div>
                  <div className="flex justify-between">
                    <span className="text-[var(--ink-muted)]">Location</span>
                    <span>
                      {s.city}, {s.country}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--ink-muted)]">Status / Capacity</span>
                    <span>
                      {s.status} ({s.effective_capacity_pct}%)
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--ink-muted)]">Resilience Score</span>
                    <span>{s.resilience_score} / 100</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-[var(--ink-muted)]">On-Time Delivery</span>
                    <span>{Math.round(s.otd_score * 100)}%</span>
                  </div>
                </div>
              ))}
          </div>
        )}

        {/* Team Collaboration Comments */}
        <div className="border-t border-[var(--border)] pt-3">
          <div className="mb-2 flex items-center gap-1.5 font-semibold text-[var(--ink)]">
            <MessageSquare className="h-3.5 w-3.5 text-[var(--petrol)]" />
            Planner & Manager Notes
          </div>
          <div className="space-y-2">
            {comments.length === 0 ? (
              <div className="text-[var(--ink-muted)]">No notes logged for this record yet.</div>
            ) : (
              comments.map((c) => (
                <div key={String(c.id)} className="border border-[var(--border)] bg-[var(--bg-elevated)] p-2">
                  <div className="flex justify-between text-[10px] text-[var(--ink-muted)]">
                    <span className="font-semibold text-[var(--ink)]">
                      {String(c.author_name)} ({String(c.author_role)})
                    </span>
                    <span>{String(c.created_at).slice(0, 16).replace("T", " ")}</span>
                  </div>
                  <p className="mt-1 text-[var(--ink)]">{String(c.body)}</p>
                </div>
              ))
            )}
          </div>
          <form onSubmit={handleAddComment} className="mt-2 flex gap-1.5">
            <input
              type="text"
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
              placeholder="Add shift note or handoff reason..."
              className="flex-1 border border-[var(--border)] bg-[var(--bg-panel)] px-2 py-1 text-xs focus:border-[var(--petrol)] focus:outline-none"
            />
            <button
              type="submit"
              disabled={submittingComment || !commentText.trim()}
              className="border border-[var(--petrol)] bg-[var(--petrol)] px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
            >
              Post
            </button>
          </form>
        </div>
      </div>
    </aside>
  );
}
