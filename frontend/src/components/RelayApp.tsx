"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  Bell,
  BookOpen,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Compass,
  Database,
  FileBarChart2,
  FileSpreadsheet,
  FlaskConical,
  HelpCircle,
  Home,
  LayoutDashboard,
  Menu,
  Moon,
  PlayCircle,
  RotateCcw,
  Settings,
  Sparkles,
  Sun,
  TrendingUp,
  Upload,
  User,
  X,
} from "lucide-react";
import { AskRelayPanel } from "@/components/AskRelayPanel";
import { AuthFrontPage, saveRecentAccount } from "@/components/AuthFrontPage";
import { InspectorDrawer } from "@/components/InspectorDrawer";
import { SidebarDatasetUploaders } from "@/components/SidebarDatasetUploaders";
import { TubesBackground } from "@/components/ui/tubes-background";
import { DataWorkspaceView } from "@/components/views/DataWorkspaceView";
import { DecisionsView } from "@/components/views/DecisionsView";
import { ForecastRiskView } from "@/components/views/ForecastRiskView";
import { IntegrationsView } from "@/components/views/IntegrationsView";
import { OverviewView } from "@/components/views/OverviewView";
import { ProblemNotebookView } from "@/components/views/ProblemNotebookView";
import { ReportsView } from "@/components/views/ReportsView";
import { ScenarioLabView } from "@/components/views/ScenarioLabView";
import { api, getStoredToken, setStoredToken } from "@/lib/api";
import { t } from "@/lib/i18n";
import type {
  InspectorTarget,
  Locale,
  Role,
  ScenarioInput,
  SimulationResult,
  UniversalDatasetKind,
  UniversalDisruptionAnalysis,
  UserOut,
} from "@/lib/types";

type NavKey =
  | "notebook"
  | "overview"
  | "scenario"
  | "decisions"
  | "forecast"
  | "data"
  | "integrations"
  | "reports";

const DRAFT_STORAGE_KEY = "relay_problem_draft";

export function RelayApp() {
  const [user, setUser] = useState<UserOut | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [showAuthPanel, setShowAuthPanel] = useState(false);
  const [postAuthNav, setPostAuthNav] = useState<NavKey>("notebook");

  // Preserved problem draft across sign-in
  const [draftText, setDraftText] = useState<string>(() => {
    if (typeof window === "undefined") return "";
    return window.localStorage.getItem(DRAFT_STORAGE_KEY) || "";
  });
  const [draftAssumptions, setDraftAssumptions] = useState<Record<string, unknown>>({});
  const [activeCaseId, setActiveCaseId] = useState<string | null>(null);
  const [refreshSignal, setRefreshSignal] = useState(0);

  // Login / Register form state
  const [authTab, setAuthTab] = useState<"login" | "register">("login");
  const [orgName, setOrgName] = useState("");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(true);
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  // App state: opens FIRST on the Planner's Notebook!
  const [nav, setNav] = useState<NavKey>("notebook");
  const [locale, setLocale] = useState<Locale>("en");
  const [darkMode, setDarkMode] = useState(true);
  const [scenarios, setScenarios] = useState<ScenarioInput[]>([]);
  const [simulation, setSimulation] = useState<SimulationResult | null>(null);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const [inspector, setInspector] = useState<InspectorTarget | null>(null);
  const [askRelayOpen, setAskRelayOpen] = useState(true);
  const [mobileAskOpen, setMobileAskOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [latestBriefSync, setLatestBriefSync] = useState<Record<string, unknown> | null>(null);
  const [showTour, setShowTour] = useState(false);
  const [loadingSim, setLoadingSim] = useState(false);
  const [pendingUploadFile, setPendingUploadFile] = useState<File | null>(null);
  const [syncToast, setSyncToast] = useState<string | null>(null);
  const [universalAnalysis, setUniversalAnalysis] = useState<UniversalDisruptionAnalysis | null>(null);
  const [uploadedInSession, setUploadedInSession] = useState(false);
  const [hasEnteredProblem, setHasEnteredProblem] = useState(false);
  const [manualDataReady, setManualDataReady] = useState(false);
  const [gateUploading, setGateUploading] = useState<UniversalDatasetKind | null>(null);
  const [gateError, setGateError] = useState<string | null>(null);

  const loadingWorkspaceRef = useRef(false);
  const lastWorkspaceLoadRef = useRef(0);
  const simVersionRef = useRef<{ dataset: string; scId: string | undefined; scVer: number }>({
    dataset: "",
    scId: undefined,
    scVer: 0,
  });

  const hasUploadedDataset = Boolean(
    universalAnalysis &&
      (universalAnalysis.datasets?.sales?.source === "uploaded" ||
        universalAnalysis.datasets?.inventory?.source === "uploaded" ||
        universalAnalysis.datasets?.suppliers?.source === "uploaded")
  );
  const hasUserData =
    hasUploadedDataset ||
    uploadedInSession ||
    hasEnteredProblem ||
    manualDataReady ||
    Boolean(user && !user.is_demo_org && simulation && simulation.workspace_stage !== "empty");

  useEffect(() => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(DRAFT_STORAGE_KEY, draftText);
    }
  }, [draftText]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
  }, [darkMode]);

  useEffect(() => {
    const tok = getStoredToken();
    if (!tok) {
      setAuthChecked(true);
      return;
    }
    api
      .me()
      .then((u) => {
        setUser(u);
        setAuthChecked(true);
      })
      .catch(() => {
        setStoredToken(null);
        setAuthChecked(true);
      });
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onExpired = () => {
      setUser(null);
      setShowAuthPanel(true);
      setAuthError("Your session expired after a server update. Please sign in again.");
    };
    window.addEventListener("relay:auth-expired", onExpired);
    return () => window.removeEventListener("relay:auth-expired", onExpired);
  }, []);

  async function loadWorkspace(targetUser: UserOut, force = false) {
    if (targetUser.role === "supplier") {
      setNav("integrations");
      return;
    }
    const now = Date.now();
    if (!force && (loadingWorkspaceRef.current || now - lastWorkspaceLoadRef.current < 400)) {
      return;
    }
    loadingWorkspaceRef.current = true;
    lastWorkspaceLoadRef.current = now;
    setLoadingSim(true);
    try {
      const [scList, simRes, alerts, univ] = await Promise.all([
        api.listScenarios(),
        api.simulate(),
        api.listAlerts(),
        api.getUniversalDatasetAnalysis().catch(() => null),
      ]);
      setScenarios(scList);
      setSimulation(simRes);
      simVersionRef.current = {
        dataset: simRes.dataset_version,
        scId: simRes.scenario.id,
        scVer: simRes.scenario.version,
      };
      setUnreadAlerts(alerts.filter((a) => !a.is_read).length);
      if (univ) setUniversalAnalysis(univ);
    } finally {
      loadingWorkspaceRef.current = false;
      setLoadingSim(false);
    }
  }

  useEffect(() => {
    if (user) {
      loadWorkspace(user, true);
    }
  }, [user?.id, authChecked]);

  // Real-time Server-Sent Events (SSE) + version polling fallback for zero-reload updates
  useEffect(() => {
    if (!user || user.role === "supplier") return;
    const tok = getStoredToken();
    let es: EventSource | null = null;
    if (tok && typeof EventSource !== "undefined") {
      es = new EventSource(`/api/events/stream?token=${encodeURIComponent(tok)}`);
      es.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data);
          if (data.type === "workspace_updated" || data.type === "source_status") {
            setRefreshSignal((s) => s + 1);
            setSyncToast(
              `Workspace updated (${String(data.dataset_version || "latest")}) — views refreshed live.`
            );
            setTimeout(() => setSyncToast(null), 6000);
            loadWorkspace(user);
          }
        } catch {
          // ignore keepalive parse
        }
      };
    }

    const timer = setInterval(async () => {
      const cur = simVersionRef.current;
      if (!cur.dataset) return;
      try {
        const ver = await api.workspaceVersion();
        if (
          ver.dataset_version !== cur.dataset ||
          ver.active_scenario_version !== cur.scVer ||
          ver.active_scenario_id !== cur.scId
        ) {
          setRefreshSignal((s) => s + 1);
          await loadWorkspace(user);
        }
      } catch {
        // ignore transient background check
      }
    }, 8000);
    return () => {
      if (es) es.close();
      clearInterval(timer);
    };
  }, [user?.id]);

  async function handleCredentialLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    setAuthSubmitting(true);
    try {
      const res = await api.login(email, password);
      setStoredToken(res.token, rememberMe);
      saveRecentAccount({ email: res.user.email, name: res.user.name, role: res.user.role });
      setUser(res.user);
      setShowAuthPanel(false);
      setNav(postAuthNav);
      setInspector(null);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthSubmitting(false);
    }
  }

  async function handleRegister(e: React.FormEvent) {
    e.preventDefault();
    setAuthError(null);
    setAuthSubmitting(true);
    try {
      const res = await api.register(orgName, fullName, email, password);
      setStoredToken(res.token, rememberMe);
      saveRecentAccount({ email: res.user.email, name: res.user.name, role: res.user.role });
      setUser(res.user);
      setShowAuthPanel(false);
      setNav(postAuthNav);
      setInspector(null);
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthSubmitting(false);
    }
  }

  async function handleDemoLogin(role: Role, supplierId?: string) {
    setAuthError(null);
    setAuthSubmitting(true);
    try {
      const res = await api.demoSession(role, supplierId);
      setStoredToken(res.token, rememberMe);
      setUser(res.user);
      setShowAuthPanel(false);
      setInspector(null);
      if (role === "supplier") setNav("integrations");
      if (typeof window !== "undefined" && !window.localStorage.getItem("relay_tour_seen")) {
        setShowTour(true);
      }
    } catch (err) {
      setAuthError((err as Error).message);
    } finally {
      setAuthSubmitting(false);
    }
  }

  function handleSignOut() {
    setStoredToken(null);
    setUser(null);
    setSimulation(null);
    setUniversalAnalysis(null);
    setUploadedInSession(false);
    setHasEnteredProblem(false);
    setManualDataReady(false);
    setInspector(null);
    setActiveCaseId(null);
    setDraftText("");
    if (typeof window !== "undefined") {
      window.localStorage.removeItem(DRAFT_STORAGE_KEY);
    }
    setNav("notebook");
  }

  async function handleGateUpload(kind: UniversalDatasetKind, file: File | null) {
    if (!file || !user) return;
    setGateError(null);
    setGateUploading(kind);
    try {
      const res = await api.uploadUniversalDataset(kind, file, undefined, true);
      setUniversalAnalysis(res.analysis);
      setUploadedInSession(true);
      await loadWorkspace(user, true);
      setRefreshSignal((s) => s + 1);
    } catch (err) {
      setGateError((err as Error).message || `Failed to upload ${kind} file`);
    } finally {
      setGateUploading(null);
    }
  }

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#040711] px-4">
        <div className="glow-glass-box flex min-w-[300px] items-center justify-center px-12 py-14 text-center sm:min-w-[420px]">
          <span className="text-base font-semibold tracking-tight text-white">
            Syncing your workspace
          </span>
        </div>
      </div>
    );
  }

  // Dedicated Login Front Page when user is not signed in
  if (!user) {
    return (
      <AuthFrontPage
        draftText={draftText}
        authTab={authTab}
        onAuthTabChange={setAuthTab}
        orgName={orgName}
        onOrgNameChange={setOrgName}
        fullName={fullName}
        onFullNameChange={setFullName}
        email={email}
        onEmailChange={setEmail}
        password={password}
        onPasswordChange={setPassword}
        rememberMe={rememberMe}
        onRememberMeChange={setRememberMe}
        authError={authError}
        onClearError={() => setAuthError(null)}
        submitting={authSubmitting}
        onLogin={handleCredentialLogin}
        onRegister={handleRegister}
        onDemoLogin={handleDemoLogin}
      />
    );
  }

  const navItems: Array<{ key: NavKey; label: string; icon: React.ReactNode }> =
    user?.role === "supplier"
      ? [{ key: "integrations", label: t(locale, "navSupplierPortal"), icon: <Settings className="h-4 w-4" /> }]
      : [
          { key: "notebook", label: "Problem Notebook", icon: <BookOpen className="h-4 w-4" /> },
          { key: "overview", label: "Overview", icon: <LayoutDashboard className="h-4 w-4" /> },
          { key: "scenario", label: "Scenario Lab", icon: <FlaskConical className="h-4 w-4" /> },
          { key: "decisions", label: "Decisions", icon: <CheckSquare className="h-4 w-4" /> },
          { key: "forecast", label: "Forecast & Risk", icon: <TrendingUp className="h-4 w-4" /> },
          { key: "data", label: "Data & Imports", icon: <Database className="h-4 w-4" /> },
          { key: "integrations", label: "Alerts & Sync", icon: <Bell className="h-4 w-4" /> },
          { key: "reports", label: "Reports", icon: <FileBarChart2 className="h-4 w-4" /> },
        ];

  const activeNavLabel = navItems.find((i) => i.key === nav)?.label || "Problem Notebook";
  const staleSource = simulation?.data_sources?.find((s) => s.status === "stale");
  const syncClock = simulation?.last_sync_at
    ? simulation.last_sync_at.slice(11, 16)
    : "manual";
  const initials = (user?.name || "VN")
    .split(/\s+/)
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  function selectNav(target: NavKey) {
    setMobileNavOpen(false);
    if (!user && target !== "notebook") {
      setPostAuthNav(target);
      setShowAuthPanel(true);
      return;
    }
    setNav(target);
  }

  return (
    <TubesBackground
      enableClickInteraction
      lightsIntensity={90}
      canvasClassName="opacity-25 dark:opacity-45"
      className="flex min-h-screen w-full max-w-[100vw] flex-col"
    >
    <div className="flex min-h-screen w-full max-w-[100vw] flex-col overflow-x-clip text-[var(--ink)]">
      {/* 64px Translucent Midnight Top Bar */}
      <header className="no-print pointer-events-auto flex h-16 shrink-0 items-center justify-between gap-3 border-b border-white/10 bg-[#081226]/85 px-4 text-xs text-white backdrop-blur-md sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => setMobileNavOpen((v) => !v)}
            aria-label="Open navigation menu"
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-white/15 bg-white/5 text-white md:hidden"
          >
            {mobileNavOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>

          <button
            type="button"
            onClick={() => selectNav("notebook")}
            className="flex shrink-0 items-center gap-2.5 text-[16px] font-bold tracking-tight text-white"
          >
            <span className="inline-flex items-center rounded-[8px] bg-white px-2 py-1 shadow-sm">
              <img
                src="/flowsure-logo.jpg"
                alt="FlowSure"
                className="h-6 w-auto object-contain"
              />
            </span>
          </button>

          <div className="hidden items-center gap-2 border-l border-white/15 pl-3 text-[12px] text-white/75 lg:flex">
            <button
              type="button"
              onClick={() => selectNav("notebook")}
              aria-label="Workspace Home"
              className="text-white/80 hover:text-white"
            >
              <Home className="h-3.5 w-3.5" />
            </button>
            <span>FlowSure</span>
            <ChevronRight className="h-3 w-3 text-white/40" />
            <span>Supply Planning &amp; Disruption</span>
            <ChevronRight className="h-3 w-3 text-white/40" />
            <span>FlowSure API</span>
            <ChevronRight className="h-3 w-3 text-white/40" />
            <span className="font-semibold text-white">Workspace</span>
          </div>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <button
            type="button"
            onClick={() => selectNav("integrations")}
            aria-label={`Notifications (${unreadAlerts} unread)`}
            className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg text-white/85 hover:bg-white/10 hover:text-white"
          >
            <Bell className="h-4 w-4" />
            {unreadAlerts > 0 && (
              <span className="absolute right-1 top-1 flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[#E53935] px-1 font-mono-tabular text-[10px] font-bold text-white">
                {unreadAlerts}
              </span>
            )}
          </button>

          {user ? (
            <button
              type="button"
              onClick={handleSignOut}
              aria-label="Account menu / Sign out"
              title="Sign out"
              className="flex items-center gap-1.5 rounded-full bg-white/10 py-1 pl-1 pr-2 text-white hover:bg-white/20"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/20 text-[11px] font-bold">
                {initials}
              </span>
              <ChevronDown className="h-3.5 w-3.5 text-white/80" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => {
                setPostAuthNav("notebook");
                setShowAuthPanel(true);
              }}
              className="rounded-lg bg-white px-3 py-1.5 text-xs font-semibold text-[#0F2233] hover:bg-white/90"
            >
              Sign in / Workspace
            </button>
          )}
        </div>
      </header>

      {/* Sub-header Bar */}
      <div className="no-print pointer-events-auto flex flex-wrap items-center justify-between gap-2 border-b border-white/20 bg-white/95 px-4 py-2 text-xs text-[#0F1D36] backdrop-blur-md dark:border-white/10 dark:bg-[#0D1730]/90 dark:text-slate-100 sm:px-6">
        <div className="flex flex-wrap items-center gap-2.5">
          {user ? (
            user.is_demo_org ? (
              <div className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--ink)]">
                <User className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
                <select
                  aria-label="Switch demo role"
                  value={user.role === "supplier" ? `supplier:${user.supplier_id}` : user.role}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val.startsWith("supplier:")) {
                      handleDemoLogin("supplier", val.split(":")[1]);
                    } else {
                      handleDemoLogin(val as Role);
                    }
                  }}
                  className="bg-transparent font-medium text-[var(--ink)] focus:outline-none"
                >
                  <option value="admin">Role: Admin</option>
                  <option value="planner">Role: Planner</option>
                  <option value="manager">Role: Manager</option>
                  <option value="supplier:SUP-SHEN-MC">Role: Supplier (Shenzhen)</option>
                  <option value="supplier:SUP-COIM-BK">Role: Supplier (Coimbatore)</option>
                </select>
              </div>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--ink)]">
                <User className="h-3.5 w-3.5 text-[var(--ink-muted)]" />
                Role: <span className="capitalize">{user.role}</span>
              </span>
            )
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--ink-muted)]">
              <User className="h-3.5 w-3.5" /> Guest Notebook
            </span>
          )}

          {user && user.role !== "supplier" && (
            hasUserData ? (
              <span
                aria-live="polite"
                className="inline-flex items-center gap-1.5 rounded-full border border-[#B8EBD4] bg-[#E6F7F0] px-3 py-1 font-mono-tabular text-[11px] font-semibold text-[#1F9D6B] dark:border-[#1F9D6B]/40 dark:bg-[#1F9D6B]/15"
              >
                <span className={`h-2 w-2 rounded-full ${staleSource ? "bg-[#F6C453]" : "bg-[#1F9D6B]"}`} />
                {staleSource ? "STALE SYNC · preserved" : `UPLOADED DATA ACTIVE · ${syncClock}`}
              </span>
            ) : (
              <span className="inline-flex items-center rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1 font-mono-tabular text-[11px] font-semibold tracking-wide text-[var(--ink-muted)]">
                AWAITING DATA • UPLOAD CSV / EXCEL
              </span>
            )
          )}

          {user && hasUserData && hasUploadedDataset && (
            <button
              type="button"
              onClick={async () => {
                await api.resetUniversalDatasets();
                if (user.is_demo_org) await api.resetDemo();
                setUploadedInSession(false);
                setHasEnteredProblem(false);
                setManualDataReady(false);
                await loadWorkspace(user, true);
                setInspector(null);
              }}
              className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--brick)]"
            >
              <RotateCcw className="h-3 w-3 text-[var(--ink-muted)]" />
              Clear Uploaded Data
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              if (typeof window !== "undefined" && window.innerWidth < 1024) {
                setMobileAskOpen((v) => !v);
              } else {
                setAskRelayOpen((v) => !v);
              }
            }}
            className={`inline-flex items-center gap-1.5 rounded-[8px] border px-3 py-1.5 text-[11px] font-semibold transition-colors ${
              askRelayOpen
                ? "border-[var(--petrol)] bg-[var(--petrol-soft)] text-[var(--petrol)]"
                : "border-[var(--petrol)] bg-[var(--bg-panel)] text-[var(--petrol)] hover:bg-[var(--petrol-soft)]"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" /> {t(locale, "askRelay")}
          </button>

          <button
            type="button"
            onClick={() => setShowTour((v) => !v)}
            className="hidden items-center gap-1 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--petrol)] sm:inline-flex"
          >
            <PlayCircle className="h-3.5 w-3.5 text-[var(--ink-muted)]" /> Tour
          </button>

          <button
            type="button"
            onClick={() => setLocale((l) => (l === "en" ? "hi" : "en"))}
            className="rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--petrol)]"
          >
            {locale === "en" ? "EN / हिंदी" : "हिंदी / EN"}
          </button>

          <button
            type="button"
            onClick={() => setDarkMode((d) => !d)}
            aria-label={darkMode ? t(locale, "lightMode") : t(locale, "darkMode")}
            className="rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] p-1.5 text-[var(--ink-muted)] hover:border-[var(--petrol)] hover:text-[var(--ink)]"
          >
            {darkMode ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>

          {user && (
            <button
              type="button"
              onClick={handleSignOut}
              title="Sign out"
              className="hidden items-center gap-1 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-2.5 py-1.5 text-[11px] font-medium text-[var(--ink)] hover:border-[var(--brick)] sm:inline-flex"
            >
              <span>
                {user.name} (<span className="uppercase">{user.role}</span>)
              </span>
              <ChevronDown className="h-3 w-3 text-[var(--ink-muted)]" />
            </button>
          )}
        </div>
      </div>

      {/* Live Sync Toast Notification */}
      {syncToast && (
        <div
          role="status"
          aria-live="polite"
          className="no-print pointer-events-auto flex items-center justify-between border-b border-[var(--evergreen)] bg-[var(--evergreen-soft)] px-4 py-1.5 text-xs text-[var(--evergreen)]"
        >
          <span>{syncToast}</span>
          <button type="button" onClick={() => setSyncToast(null)} className="text-[11px] underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Optional First-Run Tour */}
      {showTour && (
        <div className="no-print pointer-events-auto border-b border-[var(--petrol)]/30 bg-[var(--petrol-soft)] px-4 py-2.5 text-xs">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
            <div>
              <strong>Quick walkthrough:</strong> 1) Describe any business supply issue in English, Hindi, or Hinglish · 2) Inspect at-risk stock &amp; orders on <em>Overview</em> · 3) Test disruptions in <em>Scenario Lab</em> · 4) Approve actions in <em>Decisions</em> or sync Google Sheets in <em>Alerts &amp; Sync</em>.
            </div>
            <button
              type="button"
              onClick={() => {
                setShowTour(false);
                window.localStorage.setItem("relay_tour_seen", "1");
              }}
              className="rounded-[6px] border border-[var(--petrol)] px-2.5 py-0.5 text-[11px] font-semibold text-[var(--petrol)]"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* Mobile Sidebar Drawer (<768px) */}
      {mobileNavOpen && (
        <div className="pointer-events-auto fixed inset-0 z-50 flex md:hidden">
          <div className="fixed inset-0 bg-black/50" onClick={() => setMobileNavOpen(false)} aria-hidden="true" />
          <aside
            aria-label="Mobile navigation drawer"
            className="sidebar-midnight relative z-10 flex w-[240px] flex-col justify-between overflow-y-auto p-3 text-white shadow-xl"
          >
            <div>
              <div className="mb-3 flex items-center justify-between border-b border-white/10 pb-2">
                <span className="text-sm font-bold text-white">FlowSure</span>
                <button type="button" onClick={() => setMobileNavOpen(false)} aria-label="Close menu" className="p-1 text-slate-300">
                  <X className="h-4 w-4" />
                </button>
              </div>
              <nav className="space-y-1">
                {navItems.map((item) => {
                  const active = nav === item.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => selectNav(item.key)}
                      className={`flex w-full items-center gap-2.5 rounded-[10px] px-3 py-2.5 text-left text-xs transition-all ${
                        active
                          ? "bg-gradient-to-r from-[#1E64F0] to-[#2B7AFC] font-semibold text-white shadow-md shadow-blue-950/50"
                          : "text-[#9EB1CF] hover:bg-white/[0.06] hover:text-white"
                      }`}
                    >
                      {item.icon}
                      <span>{item.label}</span>
                    </button>
                  );
                })}
              </nav>
              <SidebarDatasetUploaders
                datasets={universalAnalysis?.datasets || null}
                canMutate={Boolean(user && user.role !== "supplier")}
                darkSidebar
                onRequireSignIn={() => {
                  setMobileNavOpen(false);
                  setShowAuthPanel(true);
                }}
                onAnalysisUpdated={async (next, uploadedKind) => {
                  setUniversalAnalysis(next);
                  setUploadedInSession(Boolean(uploadedKind));
                  if (user) await loadWorkspace(user);
                  setRefreshSignal((s) => s + 1);
                  setMobileNavOpen(false);
                }}
              />
            </div>
            <div className="mt-3 rounded-[12px] border border-white/10 bg-white/[0.05] p-3 text-xs">
              <div className="flex items-center gap-2 font-semibold text-white">
                <HelpCircle className="h-4 w-4 text-[#60A5FA]" />
                <span>Need Help?</span>
              </div>
              <p className="mt-1 text-[11px] text-slate-300">Check our docs or contact support.</p>
              <button
                type="button"
                onClick={() => selectNav("integrations")}
                className="mt-2 text-[11px] font-semibold text-[#60A5FA] hover:underline"
              >
                View Docs →
              </button>
            </div>
          </aside>
        </div>
      )}

      {/* Main Layout: Midnight Left Sidebar + Frosted Right Workspace */}
      <div className="flex min-w-0 w-full flex-1">
        <aside
          style={{ colorScheme: "dark" }}
          className="no-print sidebar-scroll-hidden pointer-events-auto z-20 hidden w-[232px] shrink-0 flex-col justify-between overflow-y-auto border-r border-white/10 bg-[#091326]/90 backdrop-blur-md md:sticky md:top-0 md:flex md:h-screen"
        >
          <div className="sidebar-scroll-hidden min-h-0 flex-1 overflow-y-auto pb-2">
            <nav aria-label="Primary navigation" className="space-y-1 p-3 pb-1">
              {navItems.map((item) => {
                const active = nav === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => selectNav(item.key)}
                    className={`flex w-full items-center gap-2.5 rounded-[10px] px-3 py-2.5 text-left text-[13px] transition-all ${
                      active
                        ? "bg-gradient-to-r from-[#1E64F0] to-[#2B7AFC] font-semibold text-white shadow-md shadow-blue-950/50"
                        : "font-medium text-[#9EB1CF] hover:bg-white/[0.06] hover:text-white"
                    }`}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>
            <SidebarDatasetUploaders
              datasets={universalAnalysis?.datasets || null}
              canMutate={Boolean(user && user.role !== "supplier")}
              darkSidebar
              onRequireSignIn={() => setShowAuthPanel(true)}
              onAnalysisUpdated={async (next, uploadedKind?: UniversalDatasetKind) => {
                setUniversalAnalysis(next);
                setUploadedInSession(Boolean(uploadedKind));
                if (user) await loadWorkspace(user);
                setRefreshSignal((s) => s + 1);
              }}
            />
          </div>

          {/* Bottom Need Help? Card matching Midnight Sidebar Reference */}
          <div className="p-3">
            <div className="rounded-[12px] border border-white/10 bg-white/[0.05] p-3.5 text-xs backdrop-blur">
              <div className="flex items-center gap-2 font-semibold text-white">
                <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-[#2563EB] text-[11px] font-bold text-white shadow-sm">
                  ?
                </span>
                <span>Need Help?</span>
              </div>
              <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
                Check our docs or contact support.
              </p>
              <button
                type="button"
                onClick={() => selectNav("integrations")}
                className="mt-2 inline-flex items-center gap-1 text-[11px] font-semibold text-[#60A5FA] hover:underline"
              >
                View Docs →
              </button>
            </div>
          </div>
        </aside>

        <main className="relative min-w-0 flex-1 p-3 sm:p-5">
          <div className="tubes-main-glass pointer-events-auto relative z-10 min-h-full rounded-[18px] border border-[#DCE5F2] p-4 shadow-xl dark:border-white/15 sm:p-5">
          {nav === "notebook" && user?.role !== "supplier" ? (
            <div className="flex min-w-0 items-start gap-5">
              <div className="min-w-0 flex-1">
                <ProblemNotebookView
                  user={user}
                  hasUserData={hasUserData}
                  draftText={draftText}
                  onDraftChange={setDraftText}
                  draftAssumptions={draftAssumptions}
                  onAssumptionsChange={setDraftAssumptions}
                  activeCaseId={activeCaseId}
                  onActiveCaseIdChange={setActiveCaseId}
                  refreshSignal={refreshSignal}
                  universalAnalysis={universalAnalysis}
                  uploadedInSession={uploadedInSession}
                  onUniversalAnalysisChange={(next) => {
                    setUniversalAnalysis(next);
                    setUploadedInSession(true);
                  }}
                  onSmartFileSynced={async () => {
                    setUploadedInSession(true);
                    if (user) await loadWorkspace(user, true);
                  }}
                  onProblemSubmitted={() => setHasEnteredProblem(true)}
                  onClearUploadSession={() => {
                    setUploadedInSession(false);
                    setHasEnteredProblem(false);
                    setManualDataReady(false);
                  }}
                  onRequireSignIn={() => {
                    setPostAuthNav("notebook");
                    setShowAuthPanel(true);
                  }}
                  onOpenConnectSheet={() => selectNav("integrations")}
                  onOpenUploadData={(file) => {
                    if (file) setPendingUploadFile(file);
                    selectNav("data");
                  }}
                  onOpenDispatchBoard={() => selectNav("overview")}
                  onBriefUpdated={(b) => setLatestBriefSync(b)}
                />
              </div>

              {/* Docked 25% Ask Relay Panel on >= 1024px */}
              <AskRelayPanel
                open={askRelayOpen}
                docked
                hasUserData={hasUserData}
                onClose={() => setAskRelayOpen(false)}
                scenarioId={simulation?.scenario.id}
                externalQuery={draftText}
                externalBrief={latestBriefSync}
                onBranchCreated={async (branchId) => {
                  if (!user) {
                    setShowAuthPanel(true);
                    return;
                  }
                  await api.activateScenario(branchId);
                  await loadWorkspace(user);
                  setNav("scenario");
                }}
              />
            </div>
          ) : !user ? null : user.role === "supplier" ? (
            <IntegrationsView user={user} onWorkspaceUpdated={() => loadWorkspace(user)} />
          ) : !hasUserData && (nav === "overview" || nav === "scenario" || nav === "decisions" || nav === "forecast" || nav === "reports") ? (
            <section className="supply-card mx-auto my-6 max-w-2xl space-y-5 p-6 sm:p-8">
              <div className="flex items-start gap-3.5">
                <span className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-[12px] bg-[var(--petrol-soft)] text-[var(--petrol)]">
                  <FileSpreadsheet className="h-5 w-5" />
                </span>
                <div>
                  <h1 className="text-lg font-bold tracking-tight text-[var(--ink)]">
                    Enter a problem or attach your CSV / Excel sheet first
                  </h1>
                  <p className="mt-1 text-xs leading-relaxed text-[var(--ink-muted)]">
                    Nothing is shown in other sections until you either enter a supply problem or attach a CSV / Excel (.xlsx) sheet in{" "}
                    <strong className="text-[var(--ink)]">Problem Notebook</strong> (or upload via{" "}
                    <strong className="text-[var(--ink)]">Dataset Uploaders</strong>).
                  </p>
                </div>
              </div>

              {gateError && (
                <div className="rounded-[8px] border border-[var(--brick)] bg-[var(--brick-soft)] px-3 py-2 text-xs text-[var(--brick)]">
                  {gateError}
                </div>
              )}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                {(
                  [
                    { kind: "sales", title: "Sales / Demand Sheet", hint: "CSV or XLSX (date, product, qty)" },
                    { kind: "inventory", title: "Inventory / Stock Sheet", hint: "CSV or XLSX (product, stock)" },
                    { kind: "suppliers", title: "Suppliers Sheet", hint: "CSV or XLSX (supplier, lead time, cost)" },
                  ] as const
                ).map((slot) => (
                  <label
                    key={slot.kind}
                    className="flex cursor-pointer flex-col justify-between rounded-[12px] border border-dashed border-[var(--border-strong)] bg-[var(--bg)] p-3.5 text-xs transition hover:border-[var(--petrol)]"
                  >
                    <div>
                      <div className="font-semibold text-[var(--ink)]">{slot.title}</div>
                      <div className="mt-1 text-[11px] text-[var(--ink-muted)]">{slot.hint}</div>
                    </div>
                    <div className="mt-3 inline-flex items-center gap-1.5 font-semibold text-[var(--petrol)]">
                      <Upload className="h-3.5 w-3.5" />
                      {gateUploading === slot.kind ? "Uploading…" : "Choose CSV / XLSX"}
                    </div>
                    <input
                      type="file"
                      accept=".csv,.tsv,.xlsx,.xlsm,.xls"
                      disabled={gateUploading !== null}
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        e.target.value = "";
                        handleGateUpload(slot.kind, f);
                      }}
                    />
                  </label>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2 border-t border-[var(--border)] pt-4 text-xs">
                <button
                  type="button"
                  onClick={() => selectNav("data")}
                  className="rounded-[8px] border border-[var(--petrol)] bg-[var(--petrol)] px-3.5 py-2 font-semibold text-white hover:opacity-95"
                >
                  Open Data &amp; Imports
                </button>
                <button
                  type="button"
                  onClick={() => selectNav("notebook")}
                  className="rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-panel)] px-3.5 py-2 font-medium text-[var(--ink)] hover:border-[var(--petrol)]"
                >
                  Go to Problem Notebook
                </button>
              </div>
            </section>
          ) : loadingSim && !simulation ? (
            <div className="supply-card p-8 text-xs font-mono-tabular text-[var(--ink-muted)]">
              Running supply simulation…
            </div>
          ) : !simulation ? (
            <div className="supply-card p-8 text-xs text-[var(--brick)]">
              Unable to load active scenario simulation.
            </div>
          ) : (
            <>
              {nav === "overview" && (
                <OverviewView
                  simulation={simulation}
                  locale={locale}
                  selectedInspector={inspector}
                  onInspect={setInspector}
                  onNavigate={(tab) => selectNav(tab as NavKey)}
                  onSimulationUpdated={setSimulation}
                  universalAnalysis={universalAnalysis}
                  onUniversalAnalysisChange={setUniversalAnalysis}
                />
              )}
              {nav === "scenario" && (
                <ScenarioLabView
                  scenarios={scenarios}
                  activeSimulation={simulation}
                  locale={locale}
                  onInspect={setInspector}
                  onScenarioCommitted={(_saved, sim) => setSimulation(sim)}
                  onScenariosRefresh={async () => setScenarios(await api.listScenarios())}
                />
              )}
              {nav === "decisions" && (
                <DecisionsView
                  simulation={simulation}
                  user={user}
                  locale={locale}
                  onRefreshAll={() => loadWorkspace(user)}
                />
              )}
              {nav === "forecast" && (
                <ForecastRiskView
                  locale={locale}
                  universalAnalysis={universalAnalysis}
                  onUniversalAnalysisChange={setUniversalAnalysis}
                />
              )}
              {nav === "data" && (
                <DataWorkspaceView
                  initialFile={pendingUploadFile}
                  hasUserData={hasUserData}
                  onDataChanged={async () => {
                    setManualDataReady(true);
                    await loadWorkspace(user);
                  }}
                />
              )}
              {nav === "integrations" && (
                <IntegrationsView user={user} onWorkspaceUpdated={() => loadWorkspace(user)} />
              )}
              {nav === "reports" && (
                <ReportsView simulation={simulation} locale={locale} onInspect={setInspector} />
              )}
            </>
          )}
          </div>
        </main>

        {hasUserData && simulation && user && user.role !== "supplier" && nav !== "notebook" && (
          <div className="pointer-events-auto">
            <InspectorDrawer
              target={inspector}
              simulation={simulation}
              locale={locale}
              onClose={() => setInspector(null)}
              onJumpToDecisions={() => {
                setInspector(null);
                setNav("decisions");
              }}
            />
          </div>
        )}
      </div>

      {/* Slide-over Ask Relay below 1024px OR when on non-notebook tabs */}
      <div className={`pointer-events-auto ${nav === "notebook" ? "lg:hidden" : ""}`}>
        <AskRelayPanel
          open={nav === "notebook" ? mobileAskOpen : askRelayOpen}
          hasUserData={hasUserData}
          onClose={() => {
            setMobileAskOpen(false);
            if (nav !== "notebook") setAskRelayOpen(false);
          }}
          scenarioId={simulation?.scenario.id}
          externalQuery={draftText}
          externalBrief={latestBriefSync}
          onBranchCreated={async (branchId) => {
            if (!user) {
              setShowAuthPanel(true);
              return;
            }
            await api.activateScenario(branchId);
            await loadWorkspace(user);
            setNav("scenario");
            setMobileAskOpen(false);
            setAskRelayOpen(false);
          }}
        />
      </div>
    </div>
    </TubesBackground>
  );
}
