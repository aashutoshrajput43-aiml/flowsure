"use client";

import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  CloudLightning,
  FileSpreadsheet,
  KeyRound,
  Link2,
  MapPin,
  Newspaper,
  RefreshCw,
  Send,
  Shield,
  Unlink,
} from "lucide-react";
import { api } from "@/lib/api";
import type { UserOut } from "@/lib/types";

interface IntegrationCatalogRow {
  key: string;
  tier: "required" | "optional";
  label: string;
  env_vars: string[];
  status: "connected" | "not_configured" | "error" | "stale";
  missing_keys: string[];
  detail: string;
  last_checked: string | null;
}

export function IntegrationsView({
  user,
  onWorkspaceUpdated,
}: {
  user: UserOut | null;
  onWorkspaceUpdated?: () => void;
}) {
  const [catalog, setCatalog] = useState<IntegrationCatalogRow[]>([]);
  const [testingKey, setTestingKey] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, { status: string; message: string }>>({});

  const [alerts, setAlerts] = useState<Array<Record<string, unknown>>>([]);
  const [conflicts, setConflicts] = useState<Array<Record<string, unknown>>>([]);
  const [supplierState, setSupplierState] = useState<Record<string, unknown> | null>(null);

  // Weather & News signals
  const [signals, setSignals] = useState<Array<Record<string, unknown>>>([]);
  const [signalsLoading, setSignalsLoading] = useState(false);

  // Geocode test
  const [geoInput, setGeoInput] = useState("Pune, Maharashtra, India");
  const [geoResult, setGeoResult] = useState<Record<string, unknown> | null>(null);
  const [geoLoading, setGeoLoading] = useState(false);

  // Alert send test
  const [alertChannel, setAlertChannel] = useState<"email" | "slack" | "whatsapp">("email");
  const [alertRecipient, setAlertRecipient] = useState("");
  const [alertSubject, setAlertSubject] = useState("Relay supply risk alert");
  const [alertBody, setAlertBody] = useState("Live stock coverage check triggered from Settings.");
  const [alertSendMsg, setAlertSendMsg] = useState<string | null>(null);

  // Google Sheets form
  const [sheetId, setSheetId] = useState("");
  const [sheetTab, setSheetTab] = useState("Stock");
  const [pollInterval, setPollInterval] = useState(5);
  const [skuCol, setSkuCol] = useState("sku");
  const [whCol, setWhCol] = useState("warehouse");
  const [qtyCol, setQtyCol] = useState("on_hand");
  const [demandCol, setDemandCol] = useState("daily_demand");
  const [syncNotice, setSyncNotice] = useState<string | null>(null);
  const [oauthUrl, setOauthUrl] = useState<string | null>(null);
  const [oauthMsg, setOauthMsg] = useState<string | null>(null);

  // Supplier Portal form
  const [capPct, setCapPct] = useState(100);
  const [etaDate, setEtaDate] = useState("2026-10-16");
  const [portalNote, setPortalNote] = useState("");
  const [portalMsg, setPortalMsg] = useState<string | null>(null);

  async function loadAll() {
    if (!user) return;
    if (user.role === "supplier") {
      try {
        const s = await api.supplierPortalMe();
        setSupplierState(s);
        const sup = s.supplier as Record<string, unknown>;
        setCapPct(Number(sup?.capacity_pct ?? 100));
        setPortalNote(String(sup?.portal_note ?? ""));
      } catch {
        // ignore
      }
      return;
    }

    const [cat, al, cf, oa] = await Promise.all([
      api.listIntegrations().catch(() => []),
      api.listAlerts().catch(() => []),
      api.listSheetsConflicts().catch(() => []),
      api.getSheetsOAuthUrl().catch(() => ({ configured: false, auth_url: null, message: "" })),
    ]);
    setCatalog(cat as unknown as IntegrationCatalogRow[]);
    setAlerts(al);
    setConflicts(cf);
    setOauthUrl(oa.auth_url);
    setOauthMsg(oa.message || null);
  }

  useEffect(() => {
    loadAll();
  }, [user?.id]);

  async function handleTestConnection(key: string) {
    setTestingKey(key);
    try {
      const res = await api.testIntegrationKey(key);
      setTestResults((prev) => ({ ...prev, [key]: { status: res.status, message: res.message } }));
      const fresh = await api.listIntegrations().catch(() => []);
      setCatalog(fresh as unknown as IntegrationCatalogRow[]);
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [key]: { status: "error", message: (err as Error).message },
      }));
    } finally {
      setTestingKey(null);
    }
  }

  async function handleFetchSignals() {
    setSignalsLoading(true);
    try {
      const res = await api.getWeatherNewsSignals();
      setSignals(res.signals || []);
    } catch (err) {
      setSyncNotice((err as Error).message);
    } finally {
      setSignalsLoading(false);
    }
  }

  async function handleGeocode(e: React.FormEvent) {
    e.preventDefault();
    if (!geoInput.trim()) return;
    setGeoLoading(true);
    try {
      const res = await api.geocodeAddress(geoInput.trim());
      setGeoResult(res);
    } catch (err) {
      setGeoResult({ status: "error", note: (err as Error).message });
    } finally {
      setGeoLoading(false);
    }
  }

  async function handleSendTestAlert(e: React.FormEvent) {
    e.preventDefault();
    setAlertSendMsg(null);
    try {
      const res = await api.sendAlert({
        channel: alertChannel,
        recipient: alertRecipient.trim() || undefined,
        subject: alertSubject,
        body: alertBody,
      });
      setAlertSendMsg(String(res.note || res.status || "Processed"));
    } catch (err) {
      setAlertSendMsg((err as Error).message);
    }
  }

  async function handleConfigureSheets(e: React.FormEvent) {
    e.preventDefault();
    setSyncNotice(null);
    try {
      const res = await api.configureSheets({
        spreadsheet_id: sheetId,
        sheet_name: sheetTab,
        poll_interval_minutes: pollInterval,
        column_mapping: { sku: skuCol, warehouse: whCol, on_hand: qtyCol, daily_demand: demandCol },
      });
      setSyncNotice(
        `Configured ${String(res.spreadsheet_id)} (${String(res.status)}). Polling every ${String(res.poll_interval_minutes)} min.`
      );
      await loadAll();
    } catch (err) {
      setSyncNotice((err as Error).message);
    }
  }

  async function handleSyncNow() {
    setSyncNotice(null);
    try {
      const res = await api.syncSheets();
      setSyncNotice(
        `Synced: ${String(res.updated_rows ?? 0)} rows updated · version ${String(res.dataset_version)}.`
      );
      await loadAll();
      onWorkspaceUpdated?.();
    } catch (err) {
      setSyncNotice((err as Error).message);
      await loadAll();
    }
  }

  async function handleRevokeSheets() {
    setSyncNotice(null);
    try {
      const res = await api.revokeSheets();
      setSyncNotice(String(res.note || "Access revoked; last good records preserved and marked stale."));
      await loadAll();
      onWorkspaceUpdated?.();
    } catch (err) {
      setSyncNotice((err as Error).message);
    }
  }

  async function handleSupplierUpdate(e: React.FormEvent) {
    e.preventDefault();
    setPortalMsg(null);
    try {
      await api.supplierPortalUpdate({
        capacity_pct: capPct,
        status: capPct === 0 ? "disrupted" : capPct < 100 ? "partial" : "operational",
        eta_date: etaDate,
        note: portalNote,
      });
      setPortalMsg("Supplier capacity and ETA saved to Relay.");
      await loadAll();
      onWorkspaceUpdated?.();
    } catch (err) {
      setPortalMsg((err as Error).message);
    }
  }

  if (!user) {
    return (
      <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-6 text-sm text-[var(--ink-muted)]">
        Sign in to view API integrations, Google Sheets sync settings, and supplier portal controls.
      </div>
    );
  }

  if (user.role === "supplier" && supplierState) {
    const sup = supplierState.supplier as Record<string, unknown>;
    return (
      <div className="max-w-2xl space-y-4">
        <div className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-5">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Shield className="h-4 w-4 text-[var(--petrol)]" />
            Supplier Portal — Scoped Access Only ({String(sup?.code || "")})
          </div>
          <p className="mt-1 text-xs text-[var(--ink-muted)]">
            Visible scope: {String(sup?.name || "Supplier")} only. Other suppliers and internal planner decisions remain isolated on the server.
          </p>

          <form onSubmit={handleSupplierUpdate} className="mt-4 space-y-3 text-xs">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label className="block text-[var(--ink-muted)]">Current Capacity %</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={capPct}
                  onChange={(e) => setCapPct(parseFloat(e.target.value) || 0)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
              <div>
                <label className="block text-[var(--ink-muted)]">Updated Dispatch ETA</label>
                <input
                  type="date"
                  value={etaDate}
                  onChange={(e) => setEtaDate(e.target.value)}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
            </div>
            <div>
              <label className="block text-[var(--ink-muted)]">Dispatch Note</label>
              <textarea
                rows={2}
                value={portalNote}
                onChange={(e) => setPortalNote(e.target.value)}
                className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] p-2"
              />
            </div>
            <button
              type="submit"
              className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3.5 py-1.5 font-medium text-white"
            >
              Submit Status Update
            </button>
            {portalMsg && <div className="text-[var(--evergreen)]">{portalMsg}</div>}
          </form>
        </div>
      </div>
    );
  }

  const requiredRows = catalog.filter((r) => r.tier === "required");
  const optionalRows = catalog.filter((r) => r.tier === "optional");

  function renderStatusBadge(status: IntegrationCatalogRow["status"]) {
    const map: Record<IntegrationCatalogRow["status"], { dot: string; text: string; label: string }> = {
      connected: { dot: "bg-[var(--evergreen)]", text: "text-[var(--evergreen)]", label: "Connected" },
      not_configured: { dot: "bg-[var(--ink-muted)]", text: "text-[var(--ink-muted)]", label: "Not configured" },
      error: { dot: "bg-[var(--brick)]", text: "text-[var(--brick)]", label: "Error" },
      stale: { dot: "bg-[var(--amber)]", text: "text-[var(--amber)]", label: "Stale" },
    };
    const cfg = map[status] || map.not_configured;
    return (
      <span className={`inline-flex items-center gap-1.5 font-mono-tabular text-[11px] font-medium ${cfg.text}`}>
        <span className={`h-2 w-2 rounded-full ${cfg.dot}`} />
        {cfg.label}
      </span>
    );
  }

  return (
    <div className="space-y-6">
      <header className="supply-card flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[var(--ink)]">
            Settings and integrations
          </h1>
          <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
            All keys are read from server-side environment variables. Required keys power core persistence, AI extraction, and Google Sheets sync; optional keys unlock external channels without blocking planning.
          </p>
        </div>
        <button
          type="button"
          onClick={() => loadAll()}
          className="inline-flex items-center gap-1.5 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs font-semibold text-[var(--ink)] hover:border-[var(--petrol)]"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh status
        </button>
      </header>

      {/* 1. REQUIRED API KEYS & CONNECTIONS */}
      <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)]">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <KeyRound className="h-4 w-4 text-[var(--petrol)]" />
            Required environment keys
          </div>
          <span className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
            {requiredRows.filter((r) => r.status === "connected").length} / {requiredRows.length} connected
          </span>
        </div>
        <div className="divide-y divide-[var(--border)]">
          {requiredRows.map((row) => {
            const tr = testResults[row.key];
            return (
              <div key={row.key} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-semibold text-[var(--ink)]">{row.label}</span>
                    {renderStatusBadge(row.status)}
                    {row.missing_keys.length > 0 && (
                      <span className="rounded-[4px] border border-[var(--border)] bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                        Add {row.missing_keys.join(" + ")} in settings to enable
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-[var(--ink-muted)]">{row.detail}</div>
                  {tr && (
                    <div
                      className={`font-mono-tabular text-[11px] ${
                        tr.status === "connected" ? "text-[var(--evergreen)]" : "text-[var(--brick)]"
                      }`}
                    >
                      Test result ({tr.status}): {tr.message}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  disabled={testingKey === row.key}
                  onClick={() => handleTestConnection(row.key)}
                  className="shrink-0 rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:border-[var(--petrol)] disabled:opacity-50"
                >
                  {testingKey === row.key ? "Testing…" : "Test connection"}
                </button>
              </div>
            );
          })}
        </div>
      </section>

      {/* 2. OPTIONAL EXTERNAL ADAPTERS */}
      <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)]">
        <div className="flex items-center justify-between border-b border-[var(--border)] px-4 py-3">
          <div className="text-sm font-semibold">Optional adapters (weather, news, maps, alerts, carbon, voice)</div>
          <span className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
            {optionalRows.filter((r) => r.status === "connected").length} / {optionalRows.length} ready
          </span>
        </div>
        <div className="divide-y divide-[var(--border)]">
          {optionalRows.map((row) => {
            const tr = testResults[row.key];
            return (
              <div key={row.key} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="font-semibold text-[var(--ink)]">{row.label}</span>
                    {renderStatusBadge(row.status)}
                    {row.missing_keys.length > 0 && (
                      <span className="rounded-[4px] border border-[var(--border)] bg-[var(--bg-elevated)] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                        Add {row.missing_keys.join(" + ")} in settings to enable
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-[var(--ink-muted)]">{row.detail}</div>
                  {tr && (
                    <div
                      className={`font-mono-tabular text-[11px] ${
                        tr.status === "connected" ? "text-[var(--evergreen)]" : "text-[var(--brick)]"
                      }`}
                    >
                      Test result ({tr.status}): {tr.message}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  disabled={testingKey === row.key}
                  onClick={() => handleTestConnection(row.key)}
                  className="shrink-0 rounded-[6px] border border-[var(--border-strong)] bg-[var(--bg)] px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:border-[var(--petrol)] disabled:opacity-50"
                >
                  {testingKey === row.key ? "Testing…" : "Test connection"}
                </button>
              </div>
            );
          })}
        </div>
      </section>

      {/* 3. GOOGLE SHEETS LIVE SYNC & APPS SCRIPT WEBHOOK */}
      <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] pb-3">
          <div className="flex items-center gap-2">
            <FileSpreadsheet className="h-4 w-4 text-[var(--petrol)]" />
            <h2 className="text-sm font-semibold">Google Sheets live sync and Apps Script webhook</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {oauthUrl ? (
              <a
                href={oauthUrl}
                className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-2.5 py-1 font-medium text-white"
              >
                <Link2 className="h-3.5 w-3.5" /> Authorize Private Google Sheet
              </a>
            ) : (
              <span className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                {oauthMsg || "Service Account or OAuth sync ready when keys are configured"}
              </span>
            )}
            <button
              type="button"
              onClick={handleSyncNow}
              className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] px-2.5 py-1 text-[var(--petrol)] hover:bg-[var(--petrol-soft)]"
            >
              <RefreshCw className="h-3 w-3" /> Sync now
            </button>
            <button
              type="button"
              onClick={handleRevokeSheets}
              className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--brick)] px-2.5 py-1 text-[var(--brick)] hover:bg-[var(--brick-soft)]"
            >
              <Unlink className="h-3 w-3" /> Revoke access
            </button>
          </div>
        </div>

        <form onSubmit={handleConfigureSheets} className="mt-4 grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
          <div>
            <label className="block text-[11px] text-[var(--ink-muted)]">Spreadsheet ID</label>
            <input
              required
              value={sheetId}
              onChange={(e) => setSheetId(e.target.value)}
              placeholder="Paste Sheet ID or leave blank to use GOOGLE_SHEET_ID"
              className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--ink-muted)]">Tab / Range</label>
            <input
              required
              value={sheetTab}
              onChange={(e) => setSheetTab(e.target.value)}
              className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--ink-muted)]">Polling Interval (min)</label>
            <input
              type="number"
              min={1}
              max={1440}
              value={pollInterval}
              onChange={(e) => setPollInterval(parseInt(e.target.value, 10) || 5)}
              className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--ink-muted)]">SKU Column Header</label>
            <input
              value={skuCol}
              onChange={(e) => setSkuCol(e.target.value)}
              className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
            />
          </div>
          <div>
            <label className="block text-[11px] text-[var(--ink-muted)]">Warehouse Column Header</label>
            <input
              value={whCol}
              onChange={(e) => setWhCol(e.target.value)}
              className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-[var(--ink-muted)]">On-Hand Header</label>
              <input
                value={qtyCol}
                onChange={(e) => setQtyCol(e.target.value)}
                className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 font-mono-tabular"
              />
            </div>
            <div>
              <label className="block text-[11px] text-[var(--ink-muted)]">Demand Header</label>
              <input
                value={demandCol}
                onChange={(e) => setDemandCol(e.target.value)}
                className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 font-mono-tabular"
              />
            </div>
          </div>

          <div className="sm:col-span-3 flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
              Apps Script webhook endpoint: <code className="text-[var(--ink)]">POST /api/webhooks/sheets</code> (header <code className="text-[var(--ink)]">X-Relay-Webhook-Secret</code>)
            </div>
            <button
              type="submit"
              className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
            >
              Save sheet mapping
            </button>
          </div>
        </form>

        {syncNotice && (
          <div className="mt-3 flex items-center gap-2 rounded-[6px] border-l-2 border-l-[var(--petrol)] bg-[var(--petrol-soft)] px-3 py-2 text-xs text-[var(--ink)]">
            <CheckCircle2 className="h-3.5 w-3.5 text-[var(--petrol)] shrink-0" />
            <span>{syncNotice}</span>
          </div>
        )}

        {conflicts.length > 0 && (
          <div className="mt-4 border-t border-[var(--border)] pt-3">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-[var(--amber)]">
              <AlertTriangle className="h-3.5 w-3.5" /> Sheet vs manual edit conflicts ({conflicts.length})
            </div>
            <div className="space-y-1.5 text-xs">
              {conflicts
                .filter((c) => c.resolution === "pending")
                .map((c) => (
                  <div
                    key={String(c.id)}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-[6px] border border-[var(--border)] px-3 py-2 font-mono-tabular"
                  >
                    <span>
                      {String(c.entity_key)} · Manual={String(c.manual_value)} vs Sheet={String(c.sheet_value)}
                    </span>
                    <div className="flex gap-1.5 font-sans">
                      <button
                        type="button"
                        onClick={async () => {
                          await api.resolveSheetsConflict(String(c.id), "kept_manual");
                          setConflicts(await api.listSheetsConflicts());
                        }}
                        className="rounded-[6px] border border-[var(--border)] px-2 py-0.5"
                      >
                        Keep manual
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.resolveSheetsConflict(String(c.id), "accepted_sheet");
                          setConflicts(await api.listSheetsConflicts());
                          onWorkspaceUpdated?.();
                        }}
                        className="rounded-[6px] border border-[var(--petrol)] px-2 py-0.5 text-[var(--petrol)]"
                      >
                        Accept sheet
                      </button>
                    </div>
                  </div>
                ))}
            </div>
          </div>
        )}
      </section>

      {/* 4. LIVE WEATHER, NEWS, GEOCODING & ALERT CHANNELS */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Weather & News Signals */}
        <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs space-y-3">
          <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
            <div className="flex items-center gap-2 font-semibold text-sm">
              <CloudLightning className="h-4 w-4 text-[var(--petrol)]" />
              Live weather and news near suppliers
            </div>
            <button
              type="button"
              disabled={signalsLoading}
              onClick={handleFetchSignals}
              className="rounded-[6px] border border-[var(--border-strong)] px-2.5 py-1 font-medium hover:border-[var(--petrol)]"
            >
              {signalsLoading ? "Fetching…" : "Check signals"}
            </button>
          </div>
          <p className="text-[11px] text-[var(--ink-muted)]">
            Uses Open-Meteo (no key) and GDELT or NEWS_API_KEY, cached 15 minutes. A weather warning or news headline is an external signal, not confirmed plant closure.
          </p>
          {signals.length === 0 ? (
            <div className="rounded-[6px] border border-dashed border-[var(--border)] p-3 text-[var(--ink-muted)]">
              Click &quot;Check signals&quot; to query weather &amp; news for suppliers present in your workspace.
            </div>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {signals.map((sig, i) => {
                const weather = sig.weather as Record<string, unknown> | undefined;
                const news = sig.news as Record<string, unknown> | undefined;
                const articles = (news?.articles as Array<Record<string, unknown>>) || [];
                return (
                  <div key={i} className="rounded-[6px] border border-[var(--border)] bg-[var(--bg)] p-2.5 space-y-1">
                    <div className="flex items-center justify-between font-semibold">
                      <span>
                        {String(sig.supplier_name || sig.supplier_code)} ({String(sig.city || "")})
                      </span>
                      <span className="font-mono-tabular text-[10px] text-[var(--ink-muted)]">
                        {String(weather?.source || "Open-Meteo")}
                      </span>
                    </div>
                    <div className="text-[11px] text-[var(--ink-muted)]">
                      Weather: {String(weather?.summary || weather?.note || "Unavailable")}
                      {weather?.observed_at ? ` · ${String(weather.observed_at).slice(0, 16)}` : ""}
                    </div>
                    <div className="text-[11px] text-[var(--ink-muted)] flex items-start gap-1">
                      <Newspaper className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                      <span>
                        {articles.length > 0
                          ? `${articles.length} headline(s) via ${String(news?.source)}: "${String(articles[0].title || "")}"`
                          : String(news?.note || `No regional disruption alerts via ${String(news?.source || "GDELT")}`)}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* Geocode Address Tester */}
          <form onSubmit={handleGeocode} className="border-t border-[var(--border)] pt-3 space-y-2">
            <label className="block text-[11px] font-semibold text-[var(--ink)]">
              <MapPin className="inline h-3.5 w-3.5 mr-1 text-[var(--petrol)]" />
              Geocode supplier or warehouse city (Nominatim / Google Maps)
            </label>
            <div className="flex gap-2">
              <input
                value={geoInput}
                onChange={(e) => setGeoInput(e.target.value)}
                placeholder="City or street address"
                className="flex-1 rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 text-xs"
              />
              <button
                type="submit"
                disabled={geoLoading}
                className="rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 text-xs font-medium text-white"
              >
                {geoLoading ? "…" : "Locate"}
              </button>
            </div>
            {geoResult && (
              <div className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">
                {geoResult.lat !== undefined
                  ? `${String(geoResult.source)}: lat ${String(geoResult.lat)}, lng ${String(geoResult.lng)}`
                  : String(geoResult.note || geoResult.status)}
              </div>
            )}
          </form>
        </section>

        {/* Alert Delivery & Inbox */}
        <section className="rounded-[8px] border border-[var(--border)] bg-[var(--bg-panel)] p-4 text-xs space-y-3">
          <div className="flex items-center justify-between border-b border-[var(--border)] pb-2">
            <div className="flex items-center gap-2 font-semibold text-sm">
              <Bell className="h-4 w-4 text-[var(--petrol)]" />
              Alert delivery channels and inbox ({alerts.length})
            </div>
          </div>

          <form onSubmit={handleSendTestAlert} className="space-y-2 border-b border-[var(--border)] pb-3">
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)]">Channel</label>
                <select
                  value={alertChannel}
                  onChange={(e) => setAlertChannel(e.target.value as "email" | "slack" | "whatsapp")}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5"
                >
                  <option value="email">Email (RESEND_API_KEY)</option>
                  <option value="slack">Slack (SLACK_WEBHOOK_URL)</option>
                  <option value="whatsapp">WhatsApp (TWILIO_*)</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-[var(--ink-muted)]">Recipient (Email / Phone)</label>
                <input
                  value={alertRecipient}
                  onChange={(e) => setAlertRecipient(e.target.value)}
                  placeholder={alertChannel === "slack" ? "Optional for Slack webhook" : "planner@company.com / +91..."}
                  className="mt-1 w-full rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5 font-mono-tabular"
                />
              </div>
            </div>
            <div className="flex gap-2">
              <input
                value={alertSubject}
                onChange={(e) => setAlertSubject(e.target.value)}
                aria-label="Alert subject"
                className="flex-1 rounded-[6px] border border-[var(--border)] bg-[var(--bg)] px-2.5 py-1.5"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 rounded-[6px] border border-[var(--petrol)] bg-[var(--petrol)] px-3 py-1.5 font-medium text-white"
              >
                <Send className="h-3.5 w-3.5" /> Send test alert
              </button>
            </div>
            {alertSendMsg && (
              <div className="font-mono-tabular text-[11px] text-[var(--ink-muted)]">{alertSendMsg}</div>
            )}
          </form>

          <div className="divide-y divide-[var(--border)] max-h-56 overflow-y-auto">
            {alerts.length === 0 ? (
              <div className="py-3 text-[var(--ink-muted)]">No workspace alerts recorded yet.</div>
            ) : (
              alerts.map((a) => (
                <div key={String(a.id)} className="flex items-start justify-between gap-2 py-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-[var(--ink)]">{String(a.title)}</span>
                      <span className="font-mono-tabular text-[10px] uppercase text-[var(--ink-muted)]">
                        {String(a.severity)} · {String(a.channel)}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[11px] text-[var(--ink-muted)]">{String(a.message)}</p>
                  </div>
                  {!a.is_read && (
                    <button
                      type="button"
                      onClick={async () => {
                        await api.markAlertRead(String(a.id));
                        setAlerts(await api.listAlerts());
                      }}
                      className="shrink-0 rounded-[6px] border border-[var(--border)] px-2 py-0.5 text-[11px] hover:border-[var(--petrol)]"
                    >
                      Mark read
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
