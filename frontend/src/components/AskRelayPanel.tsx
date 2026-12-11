"use client";

import React, { useEffect, useState } from "react";
import { GitBranch, Mic, MicOff, Send, Sparkles, X } from "lucide-react";
import { api } from "@/lib/api";

interface StatItem {
  label: string;
  value: string;
  note?: string;
}

interface AskRelayPanelProps {
  open: boolean;
  onClose: () => void;
  scenarioId?: string;
  hasUserData?: boolean;
  docked?: boolean;
  externalQuery?: string;
  externalBrief?: Record<string, unknown> | null;
  onBranchCreated: (branchId: string) => Promise<void>;
}

const PRESET_PROMPTS = [
  "Summarize top shortage and exposure",
  "Which supplier has highest risk?",
  "What is our revenue at risk & orders?",
  "Show 30-day demand forecast",
  "What if Supplier B also fails?",
  "How to calculate safety stock & reduce stockouts?",
  "mere shop pe aata 2 din me khatam ho jayega",
];

export function AskRelayPanel({
  open,
  onClose,
  scenarioId,
  hasUserData = true,
  docked = false,
  externalQuery,
  externalBrief,
  onBranchCreated,
}: AskRelayPanelProps) {
  const [query, setQuery] = useState("");
  const [selectedPreset, setSelectedPreset] = useState(PRESET_PROMPTS[0]);
  const [voiceLang, setVoiceLang] = useState<"en-IN" | "hi-IN">("en-IN");
  const [listening, setListening] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [bullets, setBullets] = useState<string[]>([]);
  const [stats, setStats] = useState<StatItem[]>([]);
  const [modeLabel, setModeLabel] = useState("Deterministic evidence summary (no LLM fluff)");
  const [history, setHistory] = useState<
    Array<{
      q: string;
      mode: string;
      answer: string;
      stats?: StatItem[];
      branchId?: string;
      branchName?: string;
    }>
  >([]);

  // Keep evidence bullets & stats synced when external brief updates
  useEffect(() => {
    if (!externalBrief) return;
    const b = externalBrief as {
      verdict_text?: string;
      bottleneck?: string;
      statistics?: StatItem[];
      recommended_action?: { action?: string; qty?: number | null; unit?: string; deadline?: string; estimated_cost?: number | null };
    };
    const nextBullets: string[] = [];
    if (b.verdict_text) nextBullets.push(b.verdict_text);
    if (b.bottleneck) nextBullets.push(b.bottleneck);
    if (b.recommended_action?.action) {
      const ra = b.recommended_action;
      const qtyTxt = ra.qty != null ? ` (${ra.qty} ${ra.unit || "units"})` : "";
      const costTxt = ra.estimated_cost != null ? `, ₹${ra.estimated_cost.toLocaleString("en-IN")}` : "";
      nextBullets.push(`Recommended: ${ra.action}${qtyTxt}${costTxt}, deadline ${ra.deadline || "immediate"}.`);
    }
    if (nextBullets.length > 0) setBullets(nextBullets);
    if (Array.isArray(b.statistics)) setStats(b.statistics);
  }, [externalBrief, externalQuery]);

  // Reset stale sample summary when workspace has no uploaded data yet
  useEffect(() => {
    if (!hasUserData) {
      setBullets([]);
      setStats([]);
      setHistory([]);
    }
  }, [hasUserData]);

  // Fetch initial active scenario summary only when user has uploaded/committed data
  useEffect(() => {
    if (!open || !hasUserData || history.length > 0 || bullets.length > 0 || !scenarioId) return;
    api
      .askRelay(PRESET_PROMPTS[0], scenarioId)
      .then((res) => {
        setModeLabel(res.llm_configured ? "LLM Grounded" : "Deterministic evidence summary (no LLM fluff)");
        if (res.answer) {
          setBullets(
            res.answer
              .split(/(?<=[.!?])\s+/)
              .map((s) => s.trim())
              .filter(Boolean)
              .slice(0, 4)
          );
        }
        const bStats = (res.brief as { statistics?: StatItem[] } | undefined)?.statistics;
        if (Array.isArray(bStats)) setStats(bStats);
      })
      .catch(() => {
        // user may be signed out; keep helpful static prompt
      });
  }, [open, scenarioId]);

  if (!open) return null;

  function handleVoiceInput() {
    const win = window as unknown as Record<string, unknown>;
    const SpeechRecognition = win.SpeechRecognition || win.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      setVoiceNotice("Browser speech recognition unavailable; type your question below.");
      return;
    }

    try {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const rec = new (SpeechRecognition as any)();
      rec.lang = voiceLang;
      rec.interimResults = false;
      setListening(true);
      setVoiceNotice(`Listening (${voiceLang === "hi-IN" ? "Hindi" : "English IN"})… speak now.`);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      rec.onresult = (evt: any) => {
        const transcript = evt.results?.[0]?.[0]?.transcript || "";
        setQuery(transcript);
        setListening(false);
        setVoiceNotice("Transcript captured — review or press Send.");
      };
      rec.onerror = () => {
        setListening(false);
        setVoiceNotice("Microphone permission denied or unavailable. Type below.");
      };
      rec.onend = () => setListening(false);
      rec.start();
    } catch {
      setListening(false);
      setVoiceNotice("Voice capture unavailable; type below.");
    }
  }

  async function runAsk(qText: string) {
    if (!qText.trim()) return;
    if (!hasUserData) {
      setHistory((prev) => [
        ...prev,
        {
          q: qText.trim(),
          mode: "Upload Required",
          answer: "Please upload your CSV or Excel (.xlsx) sheet first before asking Relay.",
        },
      ]);
      return;
    }
    setLoading(true);
    try {
      const res = await api.askRelay(qText.trim(), scenarioId, undefined, externalQuery);
      const m = res.llm_configured ? "LLM Grounded" : "Deterministic evidence summary (no LLM fluff)";
      const bStats = (res.brief as { statistics?: StatItem[] } | undefined)?.statistics || [];
      setModeLabel(m);
      setBullets(
        res.answer
          .split(/(?<=[.!?])\s+/)
          .map((s) => s.trim())
          .filter(Boolean)
          .slice(0, 4)
      );
      if (bStats.length > 0) setStats(bStats);
      setHistory((prev) => [
        ...prev,
        {
          q: qText.trim(),
          mode: m,
          answer: res.answer,
          stats: bStats,
          branchId: res.proposed_branch_id,
          branchName: res.proposed_branch_name,
        },
      ]);
      setQuery("");
    } catch (err) {
      setHistory((prev) => [
        ...prev,
        { q: qText.trim(), mode: "Notice", answer: (err as Error).message },
      ]);
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    await runAsk(query);
  }

  const panelBody = (
    <div className="supply-card flex h-full flex-col overflow-hidden">
      {/* Header */}
      <div className="flex items-start justify-between border-b border-[var(--border)] px-4 py-3.5">
        <div>
          <div className="flex items-center gap-1.5 text-sm font-semibold text-[var(--ink)]">
            <Sparkles className="h-4 w-4 text-[var(--petrol)]" />
            <span>Ask Relay</span>
          </div>
          <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">
            Ask any supply, supplier, forecast, or strategy question in EN / हिंदी / Hinglish.
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close Ask Relay"
          className="rounded-md p-1 text-[var(--ink-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--ink)]"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Summary & Analytics Dropdown */}
      <div className="border-b border-[var(--border)] px-4 py-3">
        <label htmlFor="ask-relay-preset" className="sr-only">
          Select summary or scenario question
        </label>
        <select
          id="ask-relay-preset"
          value={selectedPreset}
          onChange={(e) => {
            const val = e.target.value;
            setSelectedPreset(val);
            runAsk(val);
          }}
          className="w-full rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-2 text-xs font-medium text-[var(--ink)] focus:border-[var(--petrol)] focus:outline-none"
        >
          {PRESET_PROMPTS.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
      </div>

      {/* Evidence Bullets, Key Statistics & Conversation */}
      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3.5 text-xs">
        {!hasUserData ? (
          <div className="rounded-[10px] border border-dashed border-[var(--border-strong)] bg-[var(--bg)] p-3.5 text-[12px] leading-relaxed text-[var(--ink-muted)]">
            Upload a CSV or Excel sheet first (via <strong className="text-[var(--ink)]">Attach CSV / XLSX</strong> or{" "}
            <strong className="text-[var(--ink)]">Dataset Uploaders</strong>) to ask questions grounded in your data.
          </div>
        ) : (
          <>
            <div className="font-semibold text-[var(--ink)]">{modeLabel}:</div>
            {bullets.length > 0 ? (
              <ul className="list-disc space-y-2 pl-4 text-[12px] leading-relaxed text-[var(--ink-muted)]">
                {bullets.map((b, i) => (
                  <li key={i} className="text-[var(--ink)]/90">
                    {b}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[12px] text-[var(--ink-muted)]">
                Ask anything — stockouts, suppliers, revenue at risk, forecasts, safety stock formulas, or any business problem.
              </p>
            )}
          </>
        )}

        {stats.length > 0 && (
          <div className="grid grid-cols-2 gap-1.5 pt-1">
            {stats.slice(0, 4).map((st, idx) => (
              <div key={idx} className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5">
                <div className="text-[9px] font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                  {st.label}
                </div>
                <div className="font-mono-tabular text-xs font-bold text-[var(--ink)]">{st.value}</div>
              </div>
            ))}
          </div>
        )}

        {history.length > 0 && (
          <div className="space-y-2.5 border-t border-[var(--border)] pt-3">
            {history.slice(-4).map((item, idx) => (
              <div key={idx} className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] p-2.5">
                <div className="font-semibold text-[var(--petrol)]">&gt; {item.q}</div>
                <p className="mt-1 text-[11px] leading-relaxed text-[var(--ink)]">{item.answer}</p>
                {item.stats && item.stats.length > 0 && (
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {item.stats.slice(0, 3).map((s, si) => (
                      <span
                        key={si}
                        className="rounded border border-[var(--border)] bg-[var(--bg-panel)] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[var(--ink)]"
                      >
                        {s.label}: <strong>{s.value}</strong>
                      </span>
                    ))}
                  </div>
                )}
                {item.branchId && (
                  <button
                    type="button"
                    onClick={() => onBranchCreated(item.branchId!)}
                    className="mt-1.5 inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol-soft)] px-2 py-1 text-[11px] font-medium text-[var(--petrol)]"
                  >
                    <GitBranch className="h-3 w-3" /> Open branch: {item.branchName}
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {voiceNotice && (
        <div className="border-t border-[var(--border)] bg-[var(--bg-elevated)] px-3 py-1 text-[10px] text-[var(--ink-muted)]">
          {voiceNotice}
        </div>
      )}

      {/* Input + Mic (hi-IN / en-IN) + Send */}
      <form onSubmit={handleSubmit} className="border-t border-[var(--border)] p-3">
        <div className="mb-1.5 flex items-center justify-between text-[10px] text-[var(--ink-muted)]">
          <span>Voice language:</span>
          <div className="flex items-center gap-1">
            {(["en-IN", "hi-IN"] as const).map((lng) => (
              <button
                key={lng}
                type="button"
                onClick={() => setVoiceLang(lng)}
                className={`rounded px-1.5 py-0.5 font-mono-tabular ${
                  voiceLang === lng
                    ? "bg-[var(--petrol-soft)] font-semibold text-[var(--petrol)]"
                    : "hover:text-[var(--ink)]"
                }`}
              >
                {lng === "hi-IN" ? "हिंदी (hi-IN)" : "EN (en-IN)"}
              </button>
            ))}
          </div>
        </div>
        <div className="flex items-center gap-1.5 rounded-[10px] border border-[var(--border-strong)] bg-[var(--bg-panel)] p-1.5 focus-within:border-[var(--petrol)]">
          <button
            type="button"
            onClick={handleVoiceInput}
            aria-label={`Voice input (${voiceLang})`}
            title={`Voice input (${voiceLang})`}
            className={`rounded-[7px] p-1.5 transition-colors ${
              listening
                ? "bg-[var(--brick-soft)] text-[var(--brick)]"
                : "text-[var(--petrol)] hover:bg-[var(--petrol-soft)]"
            }`}
          >
            {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>
          <input
            type="text"
            aria-label="Ask Relay question"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Ask any problem, stats, or what-if..."
            className="min-w-0 flex-1 bg-transparent px-1 py-1 text-xs text-[var(--ink)] placeholder:text-[var(--ink-muted)] focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading || !query.trim()}
            aria-label="Send Ask Relay query"
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] bg-[var(--petrol)] text-white transition-opacity hover:opacity-90 disabled:opacity-45"
          >
            <Send className="h-3.5 w-3.5" />
          </button>
        </div>
      </form>
    </div>
  );

  if (docked) {
    return (
      <aside aria-label="Ask Relay panel" className="hidden w-[300px] shrink-0 lg:block xl:w-[330px]">
        {panelBody}
      </aside>
    );
  }

  return (
    <div
      role="dialog"
      aria-label="Ask Relay slide-over panel"
      className="fixed inset-y-0 right-0 z-50 flex w-[92vw] max-w-[360px] p-3 shadow-2xl drawer-fade"
    >
      <div className="fixed inset-0 -z-10 bg-black/30" onClick={onClose} aria-hidden="true" />
      <div className="h-full w-full">{panelBody}</div>
    </div>
  );
}
