"use client";

import React, { useRef, useState } from "react";
import { CheckCircle2, Database, RotateCcw, Settings2, Upload, AlertCircle } from "lucide-react";
import { api } from "@/lib/api";
import type {
  UniversalDatasetKind,
  UniversalDatasetSlotMeta,
  UniversalDisruptionAnalysis,
} from "@/lib/types";

interface SidebarDatasetUploadersProps {
  datasets: Record<UniversalDatasetKind, UniversalDatasetSlotMeta> | null;
  onAnalysisUpdated: (analysis: UniversalDisruptionAnalysis, uploadedKind?: UniversalDatasetKind) => void;
  onRequireSignIn?: () => void;
  canMutate: boolean;
  darkSidebar?: boolean;
}

const SLOT_META: Array<{
  kind: UniversalDatasetKind;
  label: string;
  hint: string;
}> = [
  { kind: "sales", label: "Sales / Demand CSV", hint: "date, product, qty, location" },
  { kind: "inventory", label: "Inventory CSV", hint: "product, stock, location" },
  { kind: "suppliers", label: "Suppliers CSV", hint: "supplier, lead_time, cost" },
];

export function SidebarDatasetUploaders({
  datasets,
  onAnalysisUpdated,
  onRequireSignIn,
  canMutate,
  darkSidebar = true,
}: SidebarDatasetUploadersProps) {
  const fileRefs = useRef<Record<UniversalDatasetKind, HTMLInputElement | null>>({
    sales: null,
    inventory: null,
    suppliers: null,
  });
  const [busyKind, setBusyKind] = useState<UniversalDatasetKind | "reset" | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [editingKind, setEditingKind] = useState<UniversalDatasetKind | null>(null);
  const [draftMapping, setDraftMapping] = useState<Record<string, string>>({});

  const hasAnyUploaded = Boolean(
    datasets &&
      (datasets.sales?.source === "uploaded" ||
        datasets.inventory?.source === "uploaded" ||
        datasets.suppliers?.source === "uploaded")
  );

  async function handleFileSelect(kind: UniversalDatasetKind, file: File | null) {
    if (!file) return;
    if (!canMutate) {
      onRequireSignIn?.();
      return;
    }
    setErrorMsg(null);
    setBusyKind(kind);
    try {
      const res = await api.uploadUniversalDataset(kind, file);
      onAnalysisUpdated(res.analysis, kind);
      const uploadedSlot = res.analysis.datasets?.[kind];
      if (uploadedSlot && uploadedSlot.missing_required && uploadedSlot.missing_required.length > 0) {
        setEditingKind(kind);
        setDraftMapping({ ...(uploadedSlot.mapping || {}) });
      } else {
        setEditingKind(null);
      }
    } catch (err) {
      setErrorMsg((err as Error).message || `Failed to upload ${kind} CSV`);
    } finally {
      setBusyKind(null);
      const input = fileRefs.current[kind];
      if (input) input.value = "";
    }
  }

  async function handleApplyMapping(kind: UniversalDatasetKind) {
    if (!canMutate) {
      onRequireSignIn?.();
      return;
    }
    setErrorMsg(null);
    setBusyKind(kind);
    try {
      const res = await api.updateUniversalDatasetMapping(kind, draftMapping);
      onAnalysisUpdated(res.analysis, kind);
      const updatedSlot = res.analysis.datasets?.[kind];
      if (!updatedSlot?.missing_required?.length) {
        setEditingKind(null);
      }
    } catch (err) {
      setErrorMsg((err as Error).message || "Failed to update column mapping");
    } finally {
      setBusyKind(null);
    }
  }

  async function handleResetAll() {
    if (!canMutate) {
      onRequireSignIn?.();
      return;
    }
    setErrorMsg(null);
    setBusyKind("reset");
    try {
      const res = await api.resetUniversalDatasets();
      setEditingKind(null);
      onAnalysisUpdated(res.analysis);
    } catch (err) {
      setErrorMsg((err as Error).message || "Failed to reset datasets");
    } finally {
      setBusyKind(null);
    }
  }

  return (
    <div
      className={`mx-3 mt-3 rounded-[12px] border p-2.5 text-[11px] ${
        darkSidebar
          ? "border-blue-400/20 bg-gradient-to-br from-[#102145]/95 to-[#0D1A36]/95 text-slate-100 shadow-lg shadow-black/20"
          : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink)]"
      }`}
    >
      <div className="mb-2 flex items-center justify-between gap-1">
        <div className="flex items-center gap-1.5 font-semibold">
          <Database className={`h-3.5 w-3.5 ${darkSidebar ? "text-[#60A5FA]" : "text-[var(--petrol)]"}`} />
          <span>Dataset Uploaders</span>
        </div>
        {hasAnyUploaded && (
          <button
            type="button"
            onClick={handleResetAll}
            disabled={busyKind !== null}
            title="Reset to default sample dataset"
            className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium ${
              darkSidebar
                ? "text-slate-300 hover:bg-white/10 hover:text-white"
                : "text-[var(--ink-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--ink)]"
            }`}
          >
            <RotateCcw className="h-2.5 w-2.5" />
            Default
          </button>
        )}
      </div>

      {errorMsg && (
        <div className="mb-2 rounded border border-red-400/40 bg-red-500/15 px-2 py-1 text-[10px] text-red-200">
          {errorMsg}
        </div>
      )}

      <div className="space-y-1.5">
        {SLOT_META.map((slot) => {
          const meta = datasets?.[slot.kind];
          const isUploaded = meta?.source === "uploaded";
          const missing = meta?.missing_required || [];
          const isEditing = editingKind === slot.kind || missing.length > 0;
          const allFields = [...(meta?.required_fields || []), ...(meta?.optional_fields || [])];

          return (
            <div
              key={slot.kind}
              className={`rounded-[8px] border p-2 ${
                darkSidebar
                  ? "border-white/10 bg-white/[0.04]"
                  : "border-[var(--border)] bg-[var(--bg-panel)]"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="truncate font-medium">{slot.label}</span>
                {isUploaded && (
                  <button
                    type="button"
                    onClick={() => {
                      if (editingKind === slot.kind) {
                        setEditingKind(null);
                      } else {
                        setEditingKind(slot.kind);
                        setDraftMapping({ ...(meta?.mapping || {}) });
                      }
                    }}
                    title="Map columns"
                    className={`rounded p-0.5 ${
                      darkSidebar
                        ? "text-slate-300 hover:bg-white/10 hover:text-white"
                        : "text-[var(--ink-muted)] hover:bg-[var(--bg-elevated)] hover:text-[var(--ink)]"
                    }`}
                  >
                    <Settings2 className="h-3 w-3" />
                  </button>
                )}
              </div>

              <div className="mt-1 flex items-center justify-between gap-1 text-[10px]">
                {isUploaded ? (
                  <span
                    className={`inline-flex max-w-[110px] items-center gap-1 truncate font-medium ${
                      missing.length > 0 ? "text-amber-300" : "text-emerald-300"
                    }`}
                    title={meta?.filename || "Uploaded"}
                  >
                    {missing.length > 0 ? (
                      <AlertCircle className="h-2.5 w-2.5 shrink-0" />
                    ) : (
                      <CheckCircle2 className="h-2.5 w-2.5 shrink-0" />
                    )}
                    <span className="truncate">{meta?.filename || "Uploaded"}</span>
                  </span>
                ) : (
                  <span className={darkSidebar ? "text-slate-400" : "text-[var(--ink-muted)]"} title={slot.hint}>
                    No file uploaded
                  </span>
                )}

                <input
                  ref={(el) => {
                    fileRefs.current[slot.kind] = el;
                  }}
                  type="file"
                  accept=".csv,.tsv,.xlsx,.xlsm,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel"
                  aria-label={`Upload ${slot.label}`}
                  className="hidden"
                  onChange={(e) => handleFileSelect(slot.kind, e.target.files?.[0] || null)}
                />
                <button
                  type="button"
                  disabled={busyKind !== null}
                  onClick={() => fileRefs.current[slot.kind]?.click()}
                  className={`inline-flex shrink-0 items-center gap-1 rounded-[6px] border px-1.5 py-0.5 text-[10px] font-medium disabled:opacity-50 ${
                    darkSidebar
                      ? "border-blue-400/30 bg-blue-500/15 text-blue-100 hover:bg-blue-500/30"
                      : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink)] hover:border-[var(--petrol)] hover:text-[var(--petrol)]"
                  }`}
                >
                  <Upload className="h-2.5 w-2.5" />
                  {busyKind === slot.kind ? "..." : "CSV"}
                </button>
              </div>

              {isEditing && meta && meta.columns.length > 0 && (
                <div className="mt-2 space-y-1.5 border-t border-white/10 pt-2">
                  <div className="text-[10px] font-semibold text-amber-300">
                    {missing.length > 0
                      ? `Map required: ${missing.join(", ")}`
                      : "Column mapping"}
                  </div>
                  {allFields.map((field) => {
                    const isReq = (meta.required_fields || []).includes(field);
                    const currentVal =
                      editingKind === slot.kind
                        ? draftMapping[field] ?? meta.mapping?.[field] ?? ""
                        : meta.mapping?.[field] ?? "";
                    return (
                      <label key={field} className="block">
                        <span className={`block text-[10px] ${darkSidebar ? "text-slate-300" : "text-[var(--ink-muted)]"}`}>
                          {field}
                          {isReq ? " *" : ""}
                        </span>
                        <select
                          aria-label={`${slot.kind} map ${field}`}
                          value={currentVal}
                          onChange={(e) => {
                            setEditingKind(slot.kind);
                            setDraftMapping((prev) => ({
                              ...(Object.keys(prev).length ? prev : meta.mapping || {}),
                              [field]: e.target.value,
                            }));
                          }}
                          className={`mt-0.5 w-full rounded border px-1.5 py-1 text-[10px] ${
                            darkSidebar
                              ? "border-white/15 bg-[#091326] text-white"
                              : "border-[var(--border)] bg-[var(--bg)] text-[var(--ink)]"
                          }`}
                        >
                          <option value="">-- unmapped --</option>
                          {meta.columns.map((col) => (
                            <option key={col} value={col}>
                              {col}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  })}
                  <button
                    type="button"
                    disabled={busyKind !== null}
                    onClick={() => handleApplyMapping(slot.kind)}
                    className="w-full rounded bg-[#2563EB] px-2 py-1 text-[10px] font-semibold text-white hover:bg-[#1D4ED8] disabled:opacity-50"
                  >
                    Apply Mapping
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
