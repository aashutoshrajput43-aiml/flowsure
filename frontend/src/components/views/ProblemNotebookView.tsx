"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  ExternalLink,
  FileSpreadsheet,
  History,
  Info,
  Lightbulb,
  Mic,
  MicOff,
  Paperclip,
  Pencil,
  RefreshCw,
  Send,
  ShieldCheck,
  User,
  Zap,
} from "lucide-react";
import { api } from "@/lib/api";
import { UniversalDatasetPanel } from "@/components/UniversalDatasetPanel";
import type {
  BusinessProfile,
  BusinessType,
  UniversalDisruptionAnalysis,
  UserOut,
} from "@/lib/types";

interface BriefData {
  authenticated?: boolean;
  language?: string;
  business_profile?: BusinessProfile;
  understood_profile_line?: string;
  understood_problem_line?: string;
  provisional?: boolean;
  provisional_label?: string;
  badge_label?: string;
  verdict_status: "feasible" | "conditional" | "infeasible";
  verdict_text: string;
  bottleneck: string;
  customer_message?: string;
  pharmacist_note?: string | null;
  affected_dishes?: string[];
  affected_products?: string[];
  affected_orders?: string[];
  statistics?: Array<{ label: string; value: string; note?: string }>;
  editable_assumptions?: Array<{ field: string; label: string; value: number; unit: string }>;
  recommended_action: {
    action: string;
    qty?: number | null;
    unit?: string;
    source_warehouse?: string | null;
    target_warehouse?: string | null;
    sku?: string | null;
    owner: string;
    deadline: string;
    estimated_cost?: number | null;
    estimated_co2_kg?: number | null;
  };
  alternatives: Array<{ label: string; status: string; detail: string }>;
  evidence: Array<{
    label: string;
    value: string;
    source: string;
    source_type?: string;
    observed_at?: string | null;
    last_successful_sync?: string | null;
    dataset_version?: string;
    is_stale?: boolean;
  }>;
  unresolved_assumptions: string[];
  stale_warnings?: string[];
  reversal_condition: string;
  missing_fact?: {
    field: string;
    question: string;
    why: string;
    choices?: Array<{ value: string; label: string; reason?: string }>;
    inline_fields?: Array<{ key: string; label: string; unit: string }>;
  } | null;
}

interface CaseVersionObj {
  id?: string;
  version: number;
  dataset_version?: string;
  source_sync_at?: string | null;
  trigger_reason?: string;
  created_at?: string;
  brief: BriefData;
}

interface CaseRecordObj {
  id: string | null;
  title?: string;
  problem_text?: string;
  latest_version?: number;
  latest_brief: CaseVersionObj;
  versions: CaseVersionObj[];
}

interface ProblemNotebookViewProps {
  user: UserOut | null;
  hasUserData?: boolean;
  draftText: string;
  onDraftChange: (text: string) => void;
  draftAssumptions: Record<string, unknown>;
  onAssumptionsChange: (next: Record<string, unknown>) => void;
  activeCaseId: string | null;
  onActiveCaseIdChange: (id: string | null) => void;
  refreshSignal: number;
  universalAnalysis?: UniversalDisruptionAnalysis | null;
  uploadedInSession?: boolean;
  onUniversalAnalysisChange?: (next: UniversalDisruptionAnalysis) => void;
  onSmartFileSynced?: () => Promise<void>;
  onProblemSubmitted?: () => void;
  onClearUploadSession?: () => void;
  onRequireSignIn: () => void;
  onOpenConnectSheet: () => void;
  onOpenUploadData: (file?: File | null) => void;
  onOpenDispatchBoard: () => void;
  onBriefUpdated?: (brief: Record<string, unknown> | null) => void;
}

const BUSINESS_TYPES: BusinessType[] = [
  "retail shop",
  "pharmacy",
  "restaurant/food",
  "wholesaler/distributor",
  "manufacturer",
  "agriculture",
  "e-commerce",
  "service",
];

function SheetCheckIllustration() {
  return (
    <div className="relative h-16 w-20 shrink-0 rounded-[8px] border border-[#CFE0E4] bg-white p-1.5 shadow-sm dark:border-[#32525E] dark:bg-[#1D323B]">
      <div className="h-2.5 w-full rounded-[3px] bg-[#D9ECEB] dark:bg-[#274754]" />
      <div className="mt-1 grid grid-cols-3 gap-1">
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
        <div className="h-2 rounded-[2px] bg-[#EBF3F5] dark:bg-[#233E49]" />
      </div>
      <div className="absolute -bottom-1 -right-1 flex h-6 w-6 items-center justify-center rounded-full border-2 border-white bg-[#1F9D6B] text-white shadow">
        <CheckCircle2 className="h-3.5 w-3.5" />
      </div>
    </div>
  );
}

export function ProblemNotebookView({
  user,
  hasUserData = false,
  draftText,
  onDraftChange,
  draftAssumptions,
  onAssumptionsChange,
  activeCaseId,
  onActiveCaseIdChange,
  refreshSignal,
  universalAnalysis,
  uploadedInSession,
  onUniversalAnalysisChange,
  onSmartFileSynced,
  onProblemSubmitted,
  onClearUploadSession,
  onRequireSignIn,
  onOpenConnectSheet,
  onOpenUploadData,
  onOpenDispatchBoard,
  onBriefUpdated,
}: ProblemNotebookViewProps) {
  const [caseObj, setCaseObj] = useState<CaseRecordObj | null>(null);
  const [selectedVer, setSelectedVer] = useState<number | null>(null);
  const [pastCases, setPastCases] = useState<Array<Record<string, unknown>>>([]);
  const [whatChanged, setWhatChanged] = useState<Array<Record<string, unknown>>>([]);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [explicitlyAnalyzed, setExplicitlyAnalyzed] = useState(false);

  const [analyzing, setAnalyzing] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [typedFactValue, setTypedFactValue] = useState("");
  const [inlineOnHand, setInlineOnHand] = useState("");
  const [inlineDailyUse, setInlineDailyUse] = useState("");
  const [approvalMsg, setApprovalMsg] = useState<string | null>(null);
  const [attachedFile, setAttachedFile] = useState<File | null>(null);
  const [fileAnalyzing, setFileAnalyzing] = useState(false);
  const [fileAnalysis, setFileAnalysis] = useState<Record<string, unknown> | null>(null);
  const [fileLang, setFileLang] = useState<"en" | "hinglish" | "hi">("hinglish");
  const [showSafeRows, setShowSafeRows] = useState(false);
  const [syncingFileMsg, setSyncingFileMsg] = useState<string | null>(null);
  const hiddenQuickFileRef = useRef<HTMLInputElement | null>(null);

  // Business profile chip & editor
  const [savedBizProfile, setSavedBizProfile] = useState<BusinessProfile | null>(null);
  const [editingProfile, setEditingProfile] = useState(false);
  const [profType, setProfType] = useState<BusinessType>("retail shop");
  const [profSector, setProfSector] = useState("fast-moving groceries");
  const [profCity, setProfCity] = useState("");
  const [profScale, setProfScale] = useState<"small" | "medium" | "large">("small");
  const [editingAssumpField, setEditingAssumpField] = useState<string | null>(null);
  const [editingAssumpVal, setEditingAssumpVal] = useState("");

  // Voice recording state
  const [listening, setListening] = useState(false);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);

  async function runAnalyze(
    textOverride?: string,
    assumpOverride?: Record<string, unknown>,
    caseIdOverride?: string | null
  ) {
    const txt = (textOverride ?? draftText).trim();
    if (!txt) return;
    setAnalyzing(true);
    setErrorMsg(null);
    setApprovalMsg(null);
    try {
      const res = (await api.analyzeCase({
        problem_text: txt,
        assumptions: assumpOverride ?? draftAssumptions,
        case_id: caseIdOverride === undefined ? activeCaseId || undefined : caseIdOverride || undefined,
      })) as unknown as CaseRecordObj;
      setCaseObj(res);
      setExplicitlyAnalyzed(true);
      setSelectedVer(null);
      const b = res?.latest_brief?.brief;
      if (onBriefUpdated) onBriefUpdated((b as unknown as Record<string, unknown>) || null);
      if (b?.business_profile) {
        setSavedBizProfile(b.business_profile);
      }
      if (res.id) {
        onActiveCaseIdChange(res.id);
      }
      onProblemSubmitted?.();
      if (user) {
        const list = await api.listCases();
        setPastCases(list);
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setAnalyzing(false);
    }
  }

  useEffect(() => {
    if (!user || user.role === "supplier") {
      setPastCases([]);
      setWhatChanged([]);
      setSavedBizProfile(null);
      return;
    }
    Promise.all([
      api.listCases().catch(() => []),
      api.getWhatChanged().catch(() => []),
      api.listBusinessProfiles().catch(() => ({ profiles: [], active: null })),
    ]).then(([list, deltas, bp]) => {
      setPastCases(list);
      setWhatChanged(deltas);
      if (bp.active && !bp.active.sector?.toLowerCase().includes("pump")) {
        setSavedBizProfile(bp.active);
      }
      if (activeCaseId && explicitlyAnalyzed) {
        const hit = list.find((c) => c.id === activeCaseId) as unknown as CaseRecordObj | undefined;
        if (hit) {
          setCaseObj(hit);
          if (onBriefUpdated) {
            onBriefUpdated((hit.latest_brief?.brief as unknown as Record<string, unknown>) || null);
          }
        }
      }
    });
  }, [user?.id, refreshSignal, activeCaseId, explicitlyAnalyzed]);

  useEffect(() => {
    if (!hasUserData && !fileAnalysis) {
      setCaseObj(null);
      setExplicitlyAnalyzed(false);
      if (onBriefUpdated) onBriefUpdated(null);
    }
  }, [hasUserData, fileAnalysis]);

  async function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!draftText.trim()) return;
    await runAnalyze(draftText, draftAssumptions, activeCaseId);
  }

  async function handleSmartFileUpload(file: File) {
    setAttachedFile(file);
    setFileAnalyzing(true);
    setErrorMsg(null);
    setSyncingFileMsg(null);
    try {
      const res = await api.smartAnalyzeFile(file, fileLang, false);
      setFileAnalysis(res);
      if (res.business_profile) {
        setSavedBizProfile(res.business_profile as BusinessProfile);
      }
      const summaries = (res.summaries as Record<string, string>) || {};
      if (onBriefUpdated) {
        onBriefUpdated({
          verdict_text: summaries[fileLang] || summaries.en || "",
          statistics: res.statistics || [],
        });
      }
      // Also feed the uploaded sheet into the universal ML & workspace dataset engine
      // so Overview, Scenario Lab, Decisions, Forecast & Risk, and Reports reflect this file immediately.
      if (user && user.role !== "supplier") {
        try {
          let up = await api.uploadUniversalDataset("sales", file, undefined, true);
          const missingSales = (up.dataset?.missing_required as string[] | undefined) || [];
          if (missingSales.length > 0) {
            const upInv = await api.uploadUniversalDataset("inventory", file, undefined, true);
            const missingInv = (upInv.dataset?.missing_required as string[] | undefined) || [];
            if (missingInv.length === 0) {
              up = upInv;
            } else {
              const upSup = await api.uploadUniversalDataset("suppliers", file, undefined, true);
              const missingSup = (upSup.dataset?.missing_required as string[] | undefined) || [];
              if (missingSup.length === 0) {
                up = upSup;
              }
            }
          }
          onUniversalAnalysisChange?.(up.analysis);
          await onSmartFileSynced?.();
        } catch {
          // Non-tabular or partial sheet still works via fileAnalysis above
        }
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    } finally {
      setFileAnalyzing(false);
    }
  }

  async function handleSaveBusinessProfile(e: React.FormEvent) {
    e.preventDefault();
    const payload: Partial<BusinessProfile> = {
      id: savedBizProfile?.id || undefined,
      businessType: profType,
      sector: profSector.trim() || "general supply",
      city_region: profCity.trim() || null,
      scale: profScale,
    };
    const nextAssump = { ...draftAssumptions, business_profile: payload };
    onAssumptionsChange(nextAssump);
    if (user) {
      try {
        const saved = await api.saveBusinessProfile(payload);
        setSavedBizProfile(saved);
      } catch {
        // fallback to assumption-only update
      }
    }
    setEditingProfile(false);
    if (draftText.trim()) {
      await runAnalyze(draftText, nextAssump, activeCaseId);
    }
  }

  async function handleVoiceToggle() {
    setVoiceNote(null);
    if (listening && recorderRef.current) {
      recorderRef.current.stop();
      setListening(false);
      return;
    }
    const win = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
      };
      webkitSpeechRecognition?: new () => {
        lang: string;
        onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        onerror: () => void;
        onend: () => void;
        start: () => void;
      };
    };

    const SpeechCtor = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (SpeechCtor) {
      try {
        const rec = new SpeechCtor();
        rec.lang = "en-IN";
        setListening(true);
        rec.onresult = (evt) => {
          const spoken = evt.results?.[0]?.[0]?.transcript || "";
          if (spoken) onDraftChange(draftText ? `${draftText} ${spoken}` : spoken);
          setListening(false);
        };
        rec.onerror = () => {
          setListening(false);
          setVoiceNote("Browser speech recognition unavailable; type directly.");
        };
        rec.onend = () => setListening(false);
        rec.start();
        return;
      } catch {
        setListening(false);
      }
    }
    setVoiceNote("Voice capture unavailable in this browser; please type your problem.");
  }

  async function handleAnswerMissingFact(e: React.FormEvent) {
    e.preventDefault();
    const mf = activeBrief?.missing_fact;
    if (!mf) return;

    const nextAssump = { ...draftAssumptions };
    if (mf.field === "inline_stock_and_usage") {
      if (inlineOnHand.trim() && inlineDailyUse.trim()) {
        nextAssump.on_hand_qty = Math.max(0, parseFloat(inlineOnHand) || 0);
        nextAssump.daily_usage = Math.max(0.01, parseFloat(inlineDailyUse) || 1);
      } else if (typedFactValue.trim()) {
        nextAssump.inline_numbers_text = typedFactValue.trim();
      } else {
        return;
      }
    } else {
      const raw = typedFactValue.trim();
      if (!raw) return;
      if (mf.field === "selected_order_ref") {
        nextAssump.selected_order_ref = raw;
      } else if (mf.field === "transit_days") {
        nextAssump.transit_days = Math.max(0, parseFloat(raw) || 0);
        nextAssump.lot_size = nextAssump.lot_size || 1;
      } else if (/[a-zA-Z,]/.test(raw) && raw.includes(",")) {
        nextAssump.inline_numbers_text = raw;
      } else {
        nextAssump[mf.field] = Math.max(0, parseFloat(raw) || 0);
      }
    }
    onAssumptionsChange(nextAssump);
    setTypedFactValue("");
    setInlineOnHand("");
    setInlineDailyUse("");
    await runAnalyze(draftText, nextAssump, activeCaseId);
  }

  const displayedVersionObj =
    caseObj && selectedVer
      ? caseObj.versions.find((v) => v.version === selectedVer) || caseObj.latest_brief
      : caseObj?.latest_brief;

  const dataReady = hasUserData || Boolean(fileAnalysis);
  const activeBrief = dataReady && explicitlyAnalyzed ? displayedVersionObj?.brief : undefined;
  const activeProfile =
    activeBrief?.business_profile ||
    (fileAnalysis?.business_profile as BusinessProfile | undefined) ||
    (dataReady ? savedBizProfile : null);
  const chipLabel = activeProfile
    ? `${activeProfile.businessType === "manufacturer" && activeProfile.sector.includes("pump") ? "Pump manufacturer" : activeProfile.businessType === "retail shop" && activeProfile.sector.includes("grocer") ? "Kirana shop" : activeProfile.businessType}${activeProfile.city_region ? ` · ${activeProfile.city_region}` : ""}`
    : "Upload CSV / Excel or enter problem";

  const badgeText =
    activeBrief?.badge_label ||
    (activeBrief?.verdict_status === "feasible"
      ? "OK"
      : activeBrief?.verdict_status === "conditional"
      ? "CONDITIONAL"
      : "AT RISK");

  const badgeStyles =
    badgeText === "OK"
      ? "bg-[#E6F7F0] text-[#1F9D6B] border-[#B8EBD4] dark:border-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300"
      : badgeText === "CONDITIONAL" || badgeText === "NEEDS DATA"
      ? "bg-[#E6F4F3] text-[#0E4F5C] border-[#BCE0DD] dark:border-blue-400/35 dark:bg-blue-500/15 dark:text-blue-200"
      : "bg-[#FDECEA] text-[#B9382C] border-[#F6C8C4] dark:border-red-400/35 dark:bg-red-500/15 dark:text-red-300";

  return (
    <div className="space-y-5">
      {/* Problem Input Card */}
      <section className="supply-card p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3.5">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[10px] bg-gradient-to-br from-[#0E4F5C] to-[#0A353F] text-white shadow-sm">
              <Zap className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-[19px] font-bold tracking-tight text-[var(--ink)] sm:text-[21px]">
                What supply problem are you trying to solve?
              </h1>
              <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
                Describe the issue or goal in your own words…
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            <button
              type="button"
              onClick={() => {
                if (activeProfile) {
                  setProfType(activeProfile.businessType);
                  setProfSector(activeProfile.sector);
                  setProfCity(activeProfile.city_region || "");
                  setProfScale(activeProfile.scale);
                }
                setEditingProfile((v) => !v);
              }}
              title="Click to edit business profile"
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg)] px-2.5 py-1 font-medium text-[var(--ink)] hover:border-[var(--petrol)]"
            >
              <Building2 className="h-3 w-3 text-[var(--petrol)]" />
              <span className="capitalize">{chipLabel}</span>
              <Pencil className="h-2.5 w-2.5 text-[var(--ink-muted)]" />
            </button>

            {user && (
              <span className="inline-flex items-center gap-1.5 font-medium text-[var(--ink-muted)]">
                <span
                  className={`rounded-md px-2 py-0.5 font-mono-tabular text-[10px] font-semibold uppercase ${
                    dataReady
                      ? "bg-[#E6F7F0] text-[#1F9D6B] dark:bg-emerald-500/20 dark:text-emerald-300"
                      : "bg-slate-500/15 text-[var(--ink-muted)]"
                  }`}
                >
                  {dataReady ? "DATA LOADED" : "NO DATA UPLOADED"}
                </span>
                <span>• WORKSPACE</span>
                <span className="inline-flex items-center gap-1 text-[var(--ink)]">
                  <User className="h-3 w-3 text-[var(--ink-muted)]" />
                  {user.name}
                </span>
              </span>
            )}
          </div>
        </div>

        {/* Inline Business Profile Editor */}
        {editingProfile && (
          <form
            onSubmit={handleSaveBusinessProfile}
            className="mt-3 grid grid-cols-1 gap-2 rounded-[10px] border border-[var(--petrol)]/40 bg-[var(--petrol-soft)]/50 p-3 text-xs sm:grid-cols-5"
          >
            <select
              aria-label="Business type"
              value={profType}
              onChange={(e) => setProfType(e.target.value as BusinessType)}
              className="rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2 py-1.5"
            >
              {BUSINESS_TYPES.map((bt) => (
                <option key={bt} value={bt}>
                  {bt}
                </option>
              ))}
            </select>
            <input
              type="text"
              aria-label="Sector"
              value={profSector}
              onChange={(e) => setProfSector(e.target.value)}
              placeholder="Sector (e.g. fast-moving groceries)"
              className="rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1.5 sm:col-span-2"
            />
            <input
              type="text"
              aria-label="City or region"
              value={profCity}
              onChange={(e) => setProfCity(e.target.value)}
              placeholder="City (e.g. Indore)"
              className="rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1.5"
            />
            <div className="flex items-center gap-1.5">
              <select
                aria-label="Business scale"
                value={profScale}
                onChange={(e) => setProfScale(e.target.value as "small" | "medium" | "large")}
                className="rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2 py-1.5"
              >
                <option value="small">small</option>
                <option value="medium">medium</option>
                <option value="large">large</option>
              </select>
              <button
                type="submit"
                className="rounded-[6px] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
              >
                Save
              </button>
            </div>
          </form>
        )}

        <form onSubmit={handleFormSubmit} className="mt-4 space-y-3">
          <div className="relative">
            <textarea
              aria-label="Describe your supply problem"
              rows={3}
              maxLength={1000}
              value={draftText}
              onChange={(e) => onDraftChange(e.target.value)}
              placeholder="Write in English, Hindi or Hinglish — e.g. mere shop me atta 2 din me khatam ho jayega"
              className="w-full rounded-[10px] border border-[var(--border-strong)] bg-[#F9FAFB] p-3.5 pb-7 text-[15px] leading-relaxed text-[var(--ink)] placeholder:text-[var(--ink-muted)] focus:border-[var(--petrol)] focus:bg-[var(--bg-panel)] focus:outline-none dark:bg-[#0D182F] dark:text-[#F1F5F9]"
            />
            <span className="pointer-events-none absolute bottom-2.5 right-3.5 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
              {draftText.length}/1000
            </span>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-2 font-medium text-[var(--ink)] hover:border-[var(--petrol)]">
                <Paperclip className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
                <span>
                  {fileAnalyzing
                    ? "Understanding file…"
                    : attachedFile
                    ? attachedFile.name
                    : "Attach CSV / Excel (XLSX)"}
                </span>
                <input
                  ref={hiddenQuickFileRef}
                  type="file"
                  accept=".csv,.tsv,.xlsx,.xlsm,.xls"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    e.target.value = "";
                    if (f) handleSmartFileUpload(f);
                  }}
                />
              </label>

              <button
                type="button"
                onClick={() =>
                  onDraftChange("We need 80 controllers by Thursday's assembly cutoff. How many do we need to transfer?")
                }
                className="inline-flex items-center gap-1 rounded-[8px] bg-[var(--petrol-soft)] px-3 py-2 text-xs font-medium text-[var(--petrol)] hover:opacity-90"
              >
                <span>Example: 80 controllers by Thursday&apos;s assembly cutoff</span>
                <ExternalLink className="h-3 w-3" />
              </button>

              <button
                type="button"
                onClick={handleVoiceToggle}
                aria-label="Voice input"
                className={`inline-flex items-center gap-1 rounded-[8px] border px-2.5 py-2 ${
                  listening
                    ? "border-[var(--brick)] bg-[var(--brick-soft)] text-[var(--brick)]"
                    : "border-[var(--border-strong)] bg-[var(--bg-panel)] text-[var(--ink-muted)] hover:border-[var(--petrol)] hover:text-[var(--ink)]"
                }`}
              >
                {listening ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
              </button>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setCaseObj(null);
                  setExplicitlyAnalyzed(false);
                  setFileAnalysis(null);
                  setAttachedFile(null);
                  setSyncingFileMsg(null);
                  setErrorMsg(null);
                  onClearUploadSession?.();
                  onActiveCaseIdChange(null);
                  onAssumptionsChange({});
                  onDraftChange("");
                  if (onBriefUpdated) onBriefUpdated(null);
                }}
                className="rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-4 py-2 text-xs font-semibold text-[var(--ink)] hover:border-[var(--petrol)]"
              >
                New problem
              </button>
              <button
                type="submit"
                disabled={analyzing || !draftText.trim()}
                className="inline-flex items-center gap-1.5 rounded-[8px] bg-[var(--petrol)] px-5 py-2 text-xs font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-45"
              >
                <Send className="h-3.5 w-3.5" />
                {analyzing ? "Analyzing…" : "Analyze problem →"}
              </button>
            </div>
          </div>
        </form>

        {voiceNote && (
          <div className="mt-2 rounded-[8px] border border-[var(--border)] bg-[var(--bg-elevated)] px-3 py-1.5 text-xs text-[var(--ink-muted)]">
            {voiceNote}
          </div>
        )}
        {errorMsg && (
          <div className="mt-3 rounded-[8px] border-l-4 border-l-[var(--brick)] bg-[var(--brick-soft)] px-3 py-2 text-xs text-[var(--brick)]">
            {errorMsg}
          </div>
        )}
      </section>

      {/* Auto-Understood Uploaded File & Smart Shortlist Card */}
      {fileAnalysis && (
        <section className="supply-card p-5 sm:p-6">
          {(() => {
            const summaries = (fileAnalysis.summaries as Record<string, string>) || {};
            const shortlisted = (fileAnalysis.shortlisted as Array<Record<string, unknown>>) || [];
            const safeRows = (fileAnalysis.safe_rows as Array<Record<string, unknown>>) || [];
            const detectedDetails = (fileAnalysis.detected_details as string[]) || [];
            const fileStats = (fileAnalysis.statistics as Array<{ label: string; value: string; note?: string }>) || [];
            const snapId = fileAnalysis.snapshot_id as string | undefined;

            return (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--border)] pb-3.5">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 rounded-[6px] border border-[#BCE0DD] bg-[var(--petrol-soft)] px-2.5 py-0.5 font-mono-tabular text-[11px] font-bold uppercase text-[var(--petrol)]">
                        AUTO-SHORTLIST
                      </span>
                      <span className="text-sm font-bold text-[var(--ink)]">
                        {String(fileAnalysis.filename || "Uploaded File")}
                      </span>
                      <span className="text-xs text-[var(--ink-muted)]">
                        · {String(fileAnalysis.row_count || 0)} rows · {String(fileAnalysis.sku_count || 0)} items
                      </span>
                    </div>
                    {detectedDetails.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {detectedDetails.map((d) => (
                          <span
                            key={d}
                            className="rounded-full border border-[var(--border)] bg-[var(--bg)] px-2.5 py-0.5 text-[11px] text-[var(--ink-muted)]"
                          >
                            {d}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Simple Language Selector + Sync Button */}
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <div className="inline-flex rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg)] p-0.5">
                      {(
                        [
                          { id: "en", label: "Simple English" },
                          { id: "hinglish", label: "Hinglish" },
                          { id: "hi", label: "सरल हिंदी" },
                        ] as const
                      ).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => setFileLang(opt.id)}
                          className={`rounded-[6px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                            fileLang === opt.id
                              ? "bg-[var(--petrol)] text-white"
                              : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>

                    {user && snapId && (
                      <button
                        type="button"
                        onClick={async () => {
                          const res = await api.commitFileSnapshot(snapId);
                          setSyncingFileMsg(
                            `Synced ${res.rows_committed} rows into workspace (${res.dataset_version}).`
                          );
                        }}
                        className="inline-flex items-center gap-1 rounded-[8px] border border-[var(--petrol)] bg-[var(--petrol-soft)] px-3 py-1.5 text-[11px] font-semibold text-[var(--petrol)] hover:bg-[var(--petrol)] hover:text-white"
                      >
                        <FileSpreadsheet className="h-3.5 w-3.5" /> Sync to Workspace
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={() => onOpenUploadData(attachedFile)}
                      className="rounded-[8px] border border-[var(--border-strong)] px-2.5 py-1.5 text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink)]"
                    >
                      Open Data &amp; Imports
                    </button>
                  </div>
                </div>

                {syncingFileMsg && (
                  <div className="mt-3 rounded-[8px] border border-[#B8EBD4] bg-[#E6F7F0] px-3 py-2 text-xs font-medium text-[#1F9D6B] dark:border-emerald-500/35 dark:bg-emerald-950/45 dark:text-emerald-200">
                    {syncingFileMsg}
                  </div>
                )}

                {/* Simple 1-line File Summary */}
                <p className="mt-3 text-[15px] font-semibold leading-snug text-[var(--ink)]">
                  {summaries[fileLang] || summaries.en}
                </p>

                {/* File Statistics */}
                {fileStats.length > 0 && (
                  <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    {fileStats.map((st, idx) => (
                      <div key={idx} className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] px-3 py-2">
                        <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                          {st.label}
                        </div>
                        <div className="mt-0.5 font-mono-tabular text-sm font-bold text-[var(--ink)]">
                          {st.value}
                        </div>
                        {st.note && <div className="text-[11px] text-[var(--ink-muted)]">{st.note}</div>}
                      </div>
                    ))}
                  </div>
                )}

                {/* Auto-Shortlisted Priority Items */}
                <div className="mt-4 space-y-2.5">
                  <div className="flex items-center justify-between text-xs font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                    <span>Shortlisted Priority Items ({shortlisted.length})</span>
                    {safeRows.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setShowSafeRows((v) => !v)}
                        className="font-semibold normal-case text-[var(--petrol)] hover:underline"
                      >
                        {showSafeRows ? "Hide safe items" : `Show ${safeRows.length} safe / OK items`}
                      </button>
                    )}
                  </div>

                  {shortlisted.length === 0 ? (
                    <div className="rounded-[8px] border border-[#B8EBD4] bg-[#E6F7F0] p-3 text-xs text-[#1F9D6B] dark:border-emerald-500/35 dark:bg-emerald-950/40 dark:text-emerald-200">
                      All rows in this file look healthy — zero shortages or overdue orders detected!
                    </div>
                  ) : (
                    shortlisted.slice(0, 50).map((row, idx) => {
                      const sev = String(row.severity || "HIGH");
                      const exps = (row.explanations as Record<string, string>) || {};
                      const bestSum = (row.best_action_summary as Record<string, string>) || {};
                      const badgeCls =
                        sev === "CRITICAL"
                          ? "border-[#F6C8C4] bg-[#FDECEA] text-[#B9382C] dark:border-red-500/40 dark:bg-red-950/45 dark:text-red-200"
                          : sev === "HIGH"
                          ? "border-[#F6C453] bg-[#FEF4D6] text-[#8F5A14] dark:border-amber-500/40 dark:bg-amber-950/45 dark:text-amber-200"
                          : "border-[#BCE0DD] bg-[#E6F4F3] text-[#0E4F5C] dark:border-teal-500/40 dark:bg-teal-950/45 dark:text-teal-200";
                      return (
                        <div
                          key={`${row.sku}-${row.warehouse}-${idx}`}
                          className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] p-3.5 text-xs"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono-tabular text-[11px] font-bold text-[var(--ink-muted)]">
                                #{idx + 1}
                              </span>
                              <span className={`rounded-[5px] border px-2 py-0.5 font-mono-tabular text-[10px] font-bold ${badgeCls}`}>
                                {sev}
                              </span>
                              <span className="font-bold text-[var(--ink)]">
                                {String(row.sku)} · {String(row.product_name)}
                              </span>
                              <span className="rounded bg-[var(--bg-panel)] px-2 py-0.5 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                                {String(row.warehouse)}
                              </span>
                              {Boolean(row.order_id) && (
                                <span className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                                  Order {String(row.order_id)} ({String(row.order_priority)})
                                </span>
                              )}
                            </div>

                            <button
                              type="button"
                              onClick={() => {
                                const q = `Check ${String(row.sku)} at ${String(row.warehouse)} in uploaded file`;
                                onDraftChange(q);
                                runAnalyze(q, draftAssumptions, null);
                              }}
                              className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1 text-[11px] font-semibold text-[var(--petrol)] hover:border-[var(--petrol)]"
                            >
                              Inspect / Ask <ArrowRight className="h-3 w-3" />
                            </button>
                          </div>

                          <p className="mt-2 text-[13px] font-medium leading-relaxed text-[var(--ink)]">
                            {exps[fileLang] || exps.en}
                          </p>

                          <div className="mt-2 flex flex-wrap items-center gap-3 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                            <span>Stock: {String(row.current_stock)} ({String(row.days_of_stock ?? "?")}d)</span>
                            <span>Shortfall: {String(row.net_shortfall)} {String(row.unit)}</span>
                            <span className="font-sans font-semibold text-[var(--petrol)]">
                              Action: {bestSum[fileLang] || bestSum.en}
                            </span>
                            {row.best_action_cost != null && (
                              <span>Cost: {Number(row.best_action_cost).toLocaleString("en-IN")}</span>
                            )}
                          </div>
                        </div>
                      );
                    })
                  )}
                  {shortlisted.length > 50 && (
                    <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-center text-[11px] text-[var(--ink-muted)]">
                      Showing top 50 priority issues out of {shortlisted.length} shortlisted rows.
                    </div>
                  )}

                  {showSafeRows && safeRows.length > 0 && (
                    <div className="space-y-1.5 border-t border-[var(--border)] pt-2.5">
                      <div className="text-[11px] font-semibold text-[#1F9D6B] dark:text-emerald-300">Safe / OK Items ({safeRows.length})</div>
                      {safeRows.slice(0, 50).map((row, idx) => {
                        const exps = (row.explanations as Record<string, string>) || {};
                        return (
                          <div
                            key={`safe-${row.sku}-${idx}`}
                            className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[#B8EBD4]/60 bg-[#E6F7F0]/40 px-3 py-2 text-xs dark:border-emerald-500/25 dark:bg-emerald-950/25"
                          >
                            <span className="font-semibold text-[var(--ink)]">
                              {String(row.sku)} · {String(row.product_name)} ({String(row.warehouse)})
                            </span>
                            <span className="text-[var(--ink-muted)]">{exps[fileLang] || exps.en}</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </>
            );
          })()}
        </section>
      )}

      {/* Result Card */}
      {activeBrief && (
        <article className="supply-card p-5 sm:p-6">
          {/* Header & Version Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-3.5 text-xs">
            <div className="flex flex-wrap items-center gap-2.5 font-mono-tabular">
              <span
                className={`inline-flex items-center gap-1.5 rounded-[6px] border px-2.5 py-0.5 text-[11px] font-bold uppercase ${badgeStyles}`}
              >
                {badgeText}
              </span>
              {caseObj?.id && (
                <span className="text-[var(--ink-muted)]">
                  Case <strong className="font-semibold text-[var(--ink)]">{caseObj.id}</strong>
                </span>
              )}
              {displayedVersionObj?.source_sync_at && (
                <span className="text-[var(--ink-muted)]">
                  • Synced: {displayedVersionObj.source_sync_at.slice(0, 19).replace("T", " ")} UTC
                </span>
              )}
            </div>

            {caseObj && caseObj.versions.length > 0 && (
              <div className="flex items-center gap-1.5 font-mono-tabular">
                <History className="mr-0.5 h-3.5 w-3.5 text-[var(--ink-muted)]" />
                {caseObj.versions.map((v) => {
                  const isCur = (selectedVer ?? caseObj.latest_brief.version) === v.version;
                  return (
                    <button
                      key={v.version}
                      type="button"
                      onClick={() => setSelectedVer(v.version)}
                      className={`rounded-[6px] border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                        isCur
                          ? "border-[var(--petrol)] bg-[var(--petrol)] text-white"
                          : "border-[var(--border-strong)] bg-[var(--bg-panel)] text-[var(--ink-muted)] hover:border-[var(--petrol)]"
                      }`}
                    >
                      v{v.version}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {/* Understood Line + Editable Chips */}
          {(activeBrief.understood_profile_line || activeBrief.understood_problem_line || (activeBrief.editable_assumptions && activeBrief.editable_assumptions.length > 0)) && (
            <div className="mt-3.5 flex flex-wrap items-center gap-2 rounded-[8px] bg-[var(--bg)] px-3 py-2 text-xs">
              <div className="flex flex-wrap items-center gap-2 text-[var(--ink-muted)]">
                <span className="font-medium text-[var(--ink)]">
                  {activeBrief.understood_profile_line || `Understood: ${activeProfile?.summary_line || ""}`}
                </span>
                {activeBrief.understood_problem_line && (
                  <span className="text-[var(--ink-muted)]">
                    · {activeBrief.understood_problem_line.replace(/^Understood:\s*/i, "")}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => setEditingProfile(true)}
                  className="font-medium text-[var(--petrol)] hover:underline"
                >
                  Edit
                </button>
              </div>

              {activeBrief.editable_assumptions?.map((ea) =>
                editingAssumpField === ea.field ? (
                  <form
                    key={ea.field}
                    onSubmit={(e) => {
                      e.preventDefault();
                      const num = parseFloat(editingAssumpVal);
                      if (!Number.isNaN(num)) {
                        const next = { ...draftAssumptions, [ea.field]: num };
                        onAssumptionsChange(next);
                        setEditingAssumpField(null);
                        runAnalyze(draftText, next, activeCaseId);
                      }
                    }}
                    className="inline-flex items-center gap-1"
                  >
                    <input
                      type="number"
                      step="any"
                      value={editingAssumpVal}
                      onChange={(e) => setEditingAssumpVal(e.target.value)}
                      className="w-16 rounded border border-[var(--petrol)] bg-[var(--bg-panel)] px-1.5 py-0.5 font-mono-tabular text-[11px]"
                    />
                    <button type="submit" className="rounded bg-[var(--petrol)] px-2 py-0.5 text-[11px] text-white">
                      Apply
                    </button>
                  </form>
                ) : (
                  <button
                    key={ea.field}
                    type="button"
                    onClick={() => {
                      setEditingAssumpField(ea.field);
                      setEditingAssumpVal(String(ea.value));
                    }}
                    className="inline-flex items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-0.5 text-[11px] text-[var(--ink)] hover:border-[var(--petrol)]"
                  >
                    <span>
                      {ea.label}: <strong>{ea.value} {ea.unit}</strong>
                    </span>
                    <Pencil className="h-2.5 w-2.5 text-[var(--ink-muted)]" />
                  </button>
                )
              )}
            </div>
          )}

          {/* Provisional Disclaimer Banner */}
          {activeBrief.provisional_label && (
            <div className="mt-3 flex items-center gap-2 rounded-[8px] border border-[#F6C453] bg-[var(--amber-soft)] px-3 py-2 text-xs font-medium text-[var(--amber)]">
              <Info className="h-4 w-4 shrink-0" />
              <span>{activeBrief.provisional_label}</span>
            </div>
          )}

          {activeBrief.stale_warnings && activeBrief.stale_warnings.length > 0 && (
            <div className="mt-3 flex items-center gap-2 rounded-[8px] border-l-4 border-l-[var(--amber)] bg-[var(--amber-soft)] px-3 py-2 text-xs text-[var(--amber)]">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{activeBrief.stale_warnings.join(" ")}</span>
            </div>
          )}

          {/* Did you mean chips */}
          {activeBrief.missing_fact?.choices && (
            <div className="mt-3 rounded-[10px] border border-[var(--petrol)]/35 bg-[var(--petrol-soft)] p-3 text-xs">
              <div className="font-semibold text-[var(--petrol)]">{activeBrief.missing_fact.question}</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {activeBrief.missing_fact.choices.map((ch) => (
                  <button
                    key={ch.value}
                    type="button"
                    onClick={() => {
                      const next =
                        activeBrief.missing_fact?.field === "selected_order_ref"
                          ? { ...draftAssumptions, selected_order_ref: ch.value }
                          : { ...draftAssumptions, selected_candidate: ch.value };
                      onAssumptionsChange(next);
                      runAnalyze(draftText, next, activeCaseId);
                    }}
                    className="rounded-[8px] border border-[var(--petrol)] bg-[var(--bg-panel)] px-3 py-1.5 text-left font-medium text-[var(--ink)] hover:bg-[var(--petrol)] hover:text-white"
                  >
                    <div>{ch.label}</div>
                    {ch.reason && <div className="text-[10px] opacity-75">{ch.reason}</div>}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Main Verdict + Recommended Action Split */}
          <div className="mt-4 grid grid-cols-1 gap-5 md:grid-cols-[1.35fr_1fr]">
            <div>
              <div className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[var(--ink-muted)]">
                <CheckCircle2
                  className={`h-4 w-4 ${
                    badgeText === "AT RISK" ? "text-[var(--brick)]" : "text-[var(--evergreen)]"
                  }`}
                />
                <span>VERDICT</span>
              </div>
              <h2 className="mt-1.5 text-[22px] font-bold leading-[1.24] tracking-tight text-[var(--ink)] sm:text-[24px]">
                {activeBrief.verdict_text}
              </h2>
              <div className="mt-3 flex items-start gap-2 text-xs text-[var(--ink-muted)]">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--ink-muted)]" />
                <span>
                  <strong className="font-semibold text-[var(--ink)]">Bottleneck:</strong> {activeBrief.bottleneck}
                </span>
              </div>

              {activeBrief.pharmacist_note && (
                <div className="mt-3 rounded-[8px] border border-[var(--amber)]/40 bg-[var(--amber-soft)] px-3 py-2 text-xs text-[var(--ink)]">
                  <strong>Pharmacist safety note:</strong> {activeBrief.pharmacist_note}
                </div>
              )}

              {activeBrief.affected_dishes && activeBrief.affected_dishes.length > 0 && (
                <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className="font-semibold text-[var(--ink)]">Affected dishes:</span>
                  {activeBrief.affected_dishes.map((d) => (
                    <span
                      key={d}
                      className="rounded-full border border-[var(--border-strong)] bg-[var(--bg)] px-2 py-0.5 text-[var(--ink)]"
                    >
                      {d}
                    </span>
                  ))}
                </div>
              )}

              {activeBrief.customer_message && (
                <div className="mt-3 rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-xs text-[var(--ink-muted)]">
                  <strong className="text-[var(--ink)]">What to tell customers:</strong> {activeBrief.customer_message}
                </div>
              )}
            </div>

            {/* Teal-tinted Recommended Action Panel matching reference screenshot */}
            <div className="flex flex-col justify-between rounded-[12px] border border-[#CFE7E5] bg-[var(--petrol-soft)] p-4 text-xs dark:border-[#244A54]">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1 text-[10px] font-bold uppercase tracking-wider text-[var(--petrol)]">
                    <Zap className="h-3.5 w-3.5" />
                    <span>RECOMMENDED ACTION</span>
                  </div>
                  <div className="mt-1.5 text-[15px] font-bold leading-snug text-[var(--ink)]">
                    {activeBrief.recommended_action.action}
                  </div>
                  <div className="mt-2.5 space-y-1.5 text-[12px] text-[var(--ink)]">
                    <div className="flex items-center gap-1.5">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[var(--evergreen)]" />
                      <span>Deadline: {activeBrief.recommended_action.deadline}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[var(--evergreen)]" />
                      <span>Owner: {activeBrief.recommended_action.owner}</span>
                    </div>
                    {activeBrief.recommended_action.estimated_cost != null && (
                      <div className="flex items-center gap-1.5 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                        <Clock className="h-3.5 w-3.5 shrink-0" />
                        <span>
                          Est. ₹{activeBrief.recommended_action.estimated_cost.toLocaleString("en-IN")} ·{" "}
                          {activeBrief.recommended_action.estimated_co2_kg} kg CO₂e
                        </span>
                      </div>
                    )}
                  </div>
                </div>
                <SheetCheckIllustration />
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                {!user ? (
                  <button
                    type="button"
                    onClick={onRequireSignIn}
                    className="rounded-[8px] bg-[var(--petrol)] px-3.5 py-2 text-xs font-semibold text-white"
                  >
                    Sign in to check live records
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={onOpenDispatchBoard}
                      className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3.5 py-2 text-xs font-semibold text-[var(--ink)] shadow-sm hover:border-[var(--petrol)]"
                    >
                      Open Dispatch Board <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                    {caseObj?.id && activeBrief.verdict_status === "feasible" && (
                      <button
                        type="button"
                        onClick={async () => {
                          const res = await api.requestCaseApproval(caseObj.id!);
                          setApprovalMsg(
                            `Recorded ${res.decision_id} (${res.status}) against v${res.case_version}. Simulation only.`
                          );
                        }}
                        className="inline-flex items-center gap-1 rounded-[8px] bg-[var(--evergreen)] px-3 py-2 text-xs font-semibold text-white"
                      >
                        <ShieldCheck className="h-3.5 w-3.5" /> Request approval
                      </button>
                    )}
                  </>
                )}
              </div>
              {approvalMsg && (
                <div className="mt-2 flex items-center gap-1 text-[11px] text-[var(--evergreen)]">
                  <CheckCircle2 className="h-3.5 w-3.5" /> {approvalMsg}
                </div>
              )}
            </div>
          </div>

          {/* Problem-Specific Statistics Strip */}
          {activeBrief.statistics && activeBrief.statistics.length > 0 && (
            <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              {activeBrief.statistics.map((st, idx) => (
                <div
                  key={idx}
                  className="rounded-[10px] border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5"
                >
                  <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                    {st.label}
                  </div>
                  <div className="mt-0.5 font-mono-tabular text-sm font-bold text-[var(--ink)]">
                    {st.value}
                  </div>
                  {st.note && (
                    <div className="mt-0.5 text-[11px] text-[var(--ink-muted)]">{st.note}</div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Bottom "One detail needed" box (ONLY when missing_fact needs user input) */}
          {activeBrief.missing_fact && !activeBrief.missing_fact.choices && (
            <div className="mt-5 rounded-[10px] border border-[#BCE0DD] bg-[var(--petrol-soft)]/70 p-4 text-xs dark:border-[#244A54]">
              <div className="flex items-start gap-2">
                <Lightbulb className="mt-0.5 h-4 w-4 shrink-0 text-[var(--petrol)]" />
                <div>
                  <div className="font-semibold text-[var(--petrol)]">
                    One detail needed: {activeBrief.missing_fact.question}
                  </div>
                  <p className="mt-0.5 text-[var(--ink-muted)]">{activeBrief.missing_fact.why}</p>
                </div>
              </div>

              <form onSubmit={handleAnswerMissingFact} className="mt-3 flex flex-wrap items-center gap-2">
                {activeBrief.missing_fact.inline_fields ? (
                  <>
                    <input
                      type="number"
                      min={0}
                      step="any"
                      aria-label={activeBrief.missing_fact.inline_fields[0]?.label || "Current stock"}
                      value={inlineOnHand}
                      onChange={(e) => setInlineOnHand(e.target.value)}
                      placeholder={`${activeBrief.missing_fact.inline_fields[0]?.label} (${activeBrief.missing_fact.inline_fields[0]?.unit})`}
                      className="w-40 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-2 font-mono-tabular text-xs"
                    />
                    <input
                      type="number"
                      min={0.1}
                      step="any"
                      aria-label={activeBrief.missing_fact.inline_fields[1]?.label || "Daily usage"}
                      value={inlineDailyUse}
                      onChange={(e) => setInlineDailyUse(e.target.value)}
                      placeholder={`${activeBrief.missing_fact.inline_fields[1]?.label} (${activeBrief.missing_fact.inline_fields[1]?.unit})`}
                      className="w-44 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-2 font-mono-tabular text-xs"
                    />
                    <span className="text-[11px] text-[var(--ink-muted)]">or</span>
                  </>
                ) : null}

                <input
                  type="text"
                  aria-label="Type missing detail"
                  value={typedFactValue}
                  onChange={(e) => setTypedFactValue(e.target.value)}
                  placeholder={
                    activeBrief.missing_fact.inline_fields
                      ? "e.g. 15 bags, 6 per day"
                      : `Type: ${activeBrief.missing_fact.field}…`
                  }
                  className="min-w-[180px] flex-1 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-2 font-mono-tabular text-xs"
                />
                <button
                  type="submit"
                  className="rounded-[8px] bg-[var(--petrol)] px-4 py-2 text-xs font-semibold text-white hover:opacity-95"
                >
                  Type the value (estimate)
                </button>
                <button
                  type="button"
                  onClick={() => hiddenQuickFileRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] hover:border-[var(--petrol)]"
                >
                  <Paperclip className="h-3.5 w-3.5 text-[var(--ink-muted)]" /> Attach a file
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (!user) onRequireSignIn();
                    else onOpenConnectSheet();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3.5 py-2 text-xs font-medium text-[var(--ink)] hover:border-[#1F9D6B]"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-[#1F9D6B]" /> Connect my sheet
                </button>
              </form>
            </div>
          )}

          {/* Options / Immediate Steps & Reversal */}
          <div className="mt-5 space-y-3 border-t border-[var(--border)] pt-4 text-xs">
            <div className="font-semibold text-[var(--ink)]">
              {activeBrief.provisional && !activeBrief.evidence?.length
                ? "Immediate action plan (in order)"
                : "Options (Fastest / Cheapest / Balanced vs Do nothing)"}
            </div>
            <div className="overflow-x-auto rounded-[8px] border border-[var(--border)]">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--bg)] text-[11px] text-[var(--ink-muted)]">
                    <th className="px-3 py-2">Option / Step</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2">Details &amp; Outcome</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)]">
                  {activeBrief.alternatives.map((alt, idx) => (
                    <tr key={idx}>
                      <td className="px-3 py-2 font-medium text-[var(--ink)]">{alt.label}</td>
                      <td className="px-3 py-2 font-mono-tabular text-[11px] uppercase text-[var(--ink-muted)]">
                        {alt.status}
                      </td>
                      <td className="px-3 py-2 text-[var(--ink-muted)]">{alt.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <div className="font-semibold text-[var(--ink)]">What would reverse this recommendation</div>
                <p className="mt-1 text-[var(--ink-muted)]">{activeBrief.reversal_condition}</p>
              </div>
              {activeBrief.unresolved_assumptions.length > 0 && (
                <div>
                  <div className="font-semibold text-[var(--amber)]">Notes &amp; assumptions</div>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[var(--ink-muted)]">
                    {activeBrief.unresolved_assumptions.map((u, i) => (
                      <li key={i}>{u}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>

          {/* Collapsible Evidence Ledger */}
          <div className="mt-4 border-t border-[var(--border)] pt-3">
            <button
              type="button"
              onClick={() => setEvidenceOpen((v) => !v)}
              className="flex w-full items-center justify-between text-left text-xs font-semibold text-[var(--ink)] hover:text-[var(--petrol)]"
            >
              <span>Evidence ledger ({activeBrief.evidence.length} official &amp; entered figures)</span>
              {evidenceOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>

            {evidenceOpen && (
              <div className="mt-2.5 overflow-x-auto rounded-[8px] border border-[var(--border)]">
                {activeBrief.evidence.length === 0 ? (
                  <div className="p-3 text-xs text-[var(--ink-muted)]">No workspace inventory figures linked yet.</div>
                ) : (
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border)] bg-[var(--bg)] text-[11px] text-[var(--ink-muted)]">
                        <th className="px-3 py-1.5">Figure</th>
                        <th className="px-3 py-1.5 text-right">Value</th>
                        <th className="px-3 py-1.5">Source / Type</th>
                        <th className="px-3 py-1.5">Synced / Observed</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border)] font-mono-tabular">
                      {activeBrief.evidence.map((ev, idx) => (
                        <tr key={idx}>
                          <td className="px-3 py-1.5 font-sans font-medium">{ev.label}</td>
                          <td className="px-3 py-1.5 text-right">{ev.value}</td>
                          <td className="px-3 py-1.5">
                            <span
                              className={`inline-flex items-center gap-1 rounded-[4px] px-1.5 py-0.5 text-[10px] ${
                                ev.source === "user_assumption"
                                  ? "bg-[var(--amber-soft)] text-[var(--amber)]"
                                  : ev.is_stale
                                  ? "bg-[var(--brick-soft)] text-[var(--brick)]"
                                  : "bg-[var(--evergreen-soft)] text-[var(--evergreen)]"
                              }`}
                            >
                              {ev.source} {ev.dataset_version ? `(${ev.dataset_version})` : ""}
                            </span>
                          </td>
                          <td className="px-3 py-1.5 text-[11px] text-[var(--ink-muted)]">
                            {(ev.last_successful_sync || ev.observed_at || "N/A").slice(0, 19).replace("T", " ")}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </div>
        </article>
      )}

      {/* Universal Sidebar CSV ML Forecast & Disruption Result (only after sidebar CSV upload) */}
      {uploadedInSession && universalAnalysis && onUniversalAnalysisChange && (
        <UniversalDatasetPanel
          analysis={universalAnalysis}
          onAnalysisChange={onUniversalAnalysisChange}
          canMutate={Boolean(user && user.role !== "supplier")}
          onRequireSignIn={onRequireSignIn}
        />
      )}

      {/* Recent Cases & What Changed Feed — hidden cleanly until user analyzes or uploads something */}
      {user &&
        (Boolean(activeBrief) || Boolean(fileAnalysis) || Boolean(uploadedInSession)) &&
        (pastCases.length > 0 || whatChanged.length > 0) && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {pastCases.length > 0 && (
            <section className="supply-card p-4 text-xs">
              <div className="mb-2 font-semibold text-[var(--ink)]">Recent cases ({pastCases.length})</div>
              <div className="divide-y divide-[var(--border)]">
                {pastCases.slice(0, 5).map((c) => (
                  <button
                    key={String(c.id)}
                    type="button"
                    onClick={() => {
                      const typed = c as unknown as CaseRecordObj;
                      setCaseObj(typed);
                      setExplicitlyAnalyzed(true);
                      onActiveCaseIdChange(typed.id);
                      onDraftChange(String(c.problem_text || ""));
                      setSelectedVer(null);
                      if (onBriefUpdated) {
                        onBriefUpdated((typed.latest_brief?.brief as unknown as Record<string, unknown>) || null);
                      }
                    }}
                    className="flex h-[38px] w-full items-center justify-between text-left hover:text-[var(--petrol)]"
                  >
                    <span className="truncate font-medium">{String(c.title)}</span>
                    <span className="ml-3 shrink-0 font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                      v{String(c.latest_version)} · {String(c.updated_at).slice(0, 16).replace("T", " ")}
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}

          {whatChanged.length > 0 && (
            <section className="supply-card p-4 text-xs">
              <div className="mb-2 flex items-center gap-1.5 font-semibold text-[var(--ink)]">
                <RefreshCw className="h-3.5 w-3.5 text-[var(--petrol)]" />
                What changed after live syncs
              </div>
              <div className="space-y-2">
                {whatChanged.slice(0, 3).map((ev) => {
                  const details = (ev.details as Record<string, unknown>) || {};
                  return (
                    <div
                      key={String(ev.id)}
                      className="rounded-[8px] border border-[var(--border)] bg-[var(--bg)] px-3 py-2"
                    >
                      <div className="flex items-center justify-between font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                        <span>{String(details.note_mode || ev.action)}</span>
                        <span>{String(ev.created_at || "").slice(0, 19).replace("T", " ")} UTC</span>
                      </div>
                      <p className="mt-1 text-[var(--ink)]">{String(details.change_note || "Workspace dataset updated.")}</p>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      )}
    </div>
  );
}
