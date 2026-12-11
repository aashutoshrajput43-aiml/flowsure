"use client";

import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Eye,
  EyeOff,
  FileSpreadsheet,
  Languages,
  Lock,
  Mail,
  MousePointer2,
  ShieldCheck,
  UserCheck,
  Zap,
} from "lucide-react";
import { TubesBackground } from "@/components/ui/tubes-background";
import type { Role } from "@/lib/types";

const RECENT_LOGINS_KEY = "relay_recent_logins_v1";

interface RecentAccount {
  email: string;
  name: string;
  role: Role;
}

export function saveRecentAccount(account: RecentAccount): void {
  if (typeof window === "undefined" || !account.email) return;
  try {
    const raw = window.localStorage.getItem(RECENT_LOGINS_KEY);
    const list: RecentAccount[] = raw ? JSON.parse(raw) : [];
    const next = [
      account,
      ...list.filter((item) => item.email.toLowerCase() !== account.email.toLowerCase()),
    ].slice(0, 4);
    window.localStorage.setItem(RECENT_LOGINS_KEY, JSON.stringify(next));
  } catch {
    // ignore storage errors
  }
}

interface AuthFrontPageProps {
  draftText: string;
  authTab: "login" | "register";
  onAuthTabChange: (tab: "login" | "register") => void;
  orgName: string;
  onOrgNameChange: (val: string) => void;
  fullName: string;
  onFullNameChange: (val: string) => void;
  email: string;
  onEmailChange: (val: string) => void;
  password: string;
  onPasswordChange: (val: string) => void;
  rememberMe: boolean;
  onRememberMeChange: (val: boolean) => void;
  authError: string | null;
  onClearError: () => void;
  submitting: boolean;
  onLogin: (e: React.FormEvent) => void;
  onRegister: (e: React.FormEvent) => void;
  onDemoLogin: (role: Role, supplierId?: string) => void;
}

export function AuthFrontPage({
  draftText,
  authTab,
  onAuthTabChange,
  orgName,
  onOrgNameChange,
  fullName,
  onFullNameChange,
  email,
  onEmailChange,
  password,
  onPasswordChange,
  rememberMe,
  onRememberMeChange,
  authError,
  onClearError,
  submitting,
  onLogin,
  onRegister,
  onDemoLogin,
}: AuthFrontPageProps) {
  const [showPassword, setShowPassword] = useState(false);
  const [recentAccounts, setRecentAccounts] = useState<RecentAccount[]>([]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(RECENT_LOGINS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) setRecentAccounts(parsed);
      }
    } catch {
      // ignore invalid JSON
    }
  }, []);

  return (
    <TubesBackground enableClickInteraction>
      <div className="flex min-h-screen w-full flex-col justify-between">
        {/* Top Front-Page Header with FlowSure Logo */}
        <header
          onClick={(e) => e.stopPropagation()}
          className="pointer-events-auto flex h-16 items-center justify-between border-b border-white/10 bg-[#081226]/75 px-5 backdrop-blur-md sm:px-8"
        >
          <div className="flex items-center gap-3">
            <div className="flex items-center rounded-[10px] bg-white px-2.5 py-1 shadow-md shadow-blue-950/40">
              <img
                src="/flowsure-logo.jpg"
                alt="FlowSure — Predict. Protect. Recover."
                className="h-8 w-auto object-contain"
              />
            </div>
            <span className="hidden rounded-full border border-blue-400/30 bg-blue-500/15 px-2.5 py-0.5 text-[11px] font-medium text-blue-100 sm:inline-flex">
              Supply Planning &amp; Disruption Solver
            </span>
          </div>

          <div className="flex items-center gap-3 text-xs text-blue-100/90">
            <span className="hidden items-center gap-1.5 text-[11px] text-slate-300 md:inline-flex">
              <MousePointer2 className="h-3.5 w-3.5 text-[#60A5FA]" />
              Move cursor or click backdrop to shift 3D colors
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-400/30 bg-emerald-500/15 px-2.5 py-1 text-[11px] font-medium text-emerald-200">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
              Persistent Login Ready
            </span>
          </div>
        </header>

        {/* Main Centered Hero + Sign-In Card */}
        <main className="mx-auto grid w-full max-w-6xl flex-1 grid-cols-1 items-center gap-8 px-4 py-8 sm:px-8 lg:grid-cols-[1.08fr_0.96fr] lg:py-10">
          {/* Left Column: Glassmorphism Showcase Hero */}
          <section className="space-y-6">
            {/* Prominent FlowSure Identity Card */}
            <div
              onClick={(e) => e.stopPropagation()}
              className="pointer-events-auto inline-flex items-center gap-4 rounded-[16px] border border-white/15 bg-white/95 px-4 py-2.5 shadow-xl shadow-blue-950/40"
            >
              <img
                src="/flowsure-logo.jpg"
                alt="FlowSure"
                className="h-12 w-auto object-contain sm:h-14"
              />
            </div>

            <div className="space-y-3">
              <div className="inline-flex items-center gap-2 rounded-full border border-blue-400/35 bg-blue-500/15 px-3 py-1 text-xs font-semibold text-blue-200 backdrop-blur">
                <Zap className="h-3.5 w-3.5 text-[#60A5FA]" />
                English · हिंदी · Hinglish Supply Intelligence
              </div>

              <h1 className="text-3xl font-extrabold tracking-tight text-white drop-shadow-[0_4px_24px_rgba(0,0,0,0.65)] sm:text-4xl lg:text-[42px] lg:leading-[1.12]">
                Solve Every Supply Disruption Before Orders Slip.
              </h1>

              <p className="max-w-xl text-sm leading-relaxed text-slate-200/90 sm:text-[15px]">
                Sign in once to keep your FlowSure workspace connected — analyze any business
                disruption, auto-train ML demand forecasts, explore interactive pie &amp; inventory
                charts, and sync live Google Sheets.
              </p>
            </div>

            {draftText.trim() && (
              <div className="pointer-events-auto flex items-start gap-2.5 rounded-[12px] border border-blue-400/40 bg-blue-950/70 p-3.5 text-xs text-blue-100 backdrop-blur-md">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#60A5FA]" />
                <span>
                  Your supply problem draft is saved safely and will open immediately after you sign
                  in.
                </span>
              </div>
            )}

          {/* 3 Feature Highlight Tiles (Dark Translucent Boxes with Glowing Beam) */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="glow-glass-box p-4" style={{ backgroundColor: "rgba(10, 16, 32, 0.62)", color: "#FFFFFF", borderColor: "rgba(255,255,255,0.14)" }}>
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-blue-500/20 text-[#60A5FA]">
                <Languages className="h-4 w-4" />
              </span>
              <h2 className="mt-2.5 text-sm font-bold text-white">Multilingual Solver</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Kirana, pharmacy, food, or factory — instant plans in your own language.
              </p>
            </div>

            <div className="glow-glass-box p-4" style={{ backgroundColor: "rgba(10, 16, 32, 0.62)", color: "#FFFFFF", borderColor: "rgba(255,255,255,0.14)" }}>
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/20 text-emerald-400">
                <BarChart3 className="h-4 w-4" />
              </span>
              <h2 className="mt-2.5 text-sm font-bold text-white">Pie &amp; Runway Charts</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Interactive risk mix, shortage bars, and recovery trajectories per SKU.
              </p>
            </div>

            <div className="glow-glass-box p-4" style={{ backgroundColor: "rgba(10, 16, 32, 0.62)", color: "#FFFFFF", borderColor: "rgba(255,255,255,0.14)" }}>
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/20 text-amber-300">
                <FileSpreadsheet className="h-4 w-4" />
              </span>
              <h2 className="mt-2.5 text-sm font-bold text-white">Any CSV + Live Sync</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Auto-trains GradientBoosting forecasts on any CSV or live Google Sheet.
              </p>
            </div>
          </div>

          {/* Instant Sandbox Bar */}
          <div
            onClick={(e) => e.stopPropagation()}
            className="glow-glass-box pointer-events-auto p-4 text-white"
            style={{ backgroundColor: "rgba(10, 16, 32, 0.66)", color: "#FFFFFF", borderColor: "rgba(255,255,255,0.14)" }}
          >
              <div className="font-mono-tabular text-[10px] font-semibold uppercase tracking-wider text-[#60A5FA]">
                Instant Presentation Sandbox (org-demo)
              </div>
              <div className="mt-0.5 text-xs text-slate-200">
                Or enter immediately with a pre-loaded role (stays logged in for you):
              </div>

              <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => onDemoLogin("admin")}
                  className="flex items-center justify-between rounded-[10px] border border-white/15 bg-white/10 px-3 py-2 text-left text-xs font-medium text-white transition hover:border-[#3B82F6] hover:bg-[#1D5CE6]"
                >
                  <span>Workspace Admin</span>
                  <span className="font-mono-tabular text-[11px] text-blue-200">Vikram Nair →</span>
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => onDemoLogin("planner")}
                  className="flex items-center justify-between rounded-[10px] border border-white/15 bg-white/10 px-3 py-2 text-left text-xs font-medium text-white transition hover:border-[#3B82F6] hover:bg-[#1D5CE6]"
                >
                  <span>Supply Planner</span>
                  <span className="font-mono-tabular text-[11px] text-blue-200">
                    Rohan Deshmukh →
                  </span>
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => onDemoLogin("manager")}
                  className="flex items-center justify-between rounded-[10px] border border-white/15 bg-white/10 px-3 py-2 text-left text-xs font-medium text-white transition hover:border-[#3B82F6] hover:bg-[#1D5CE6]"
                >
                  <span>Operations Manager</span>
                  <span className="font-mono-tabular text-[11px] text-blue-200">
                    Meera Kulkarni →
                  </span>
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => onDemoLogin("supplier", "SUP-SHEN-MC")}
                  className="flex items-center justify-between rounded-[10px] border border-white/15 bg-white/10 px-3 py-2 text-left text-xs font-medium text-white transition hover:border-[#3B82F6] hover:bg-[#1D5CE6]"
                >
                  <span>Supplier Portal</span>
                  <span className="font-mono-tabular text-[11px] text-blue-200">
                    SUP-SHEN-MC →
                  </span>
                </button>
              </div>
            </div>
          </section>

          {/* Right Column: Translucent Glass Sign-In / Register Box */}
          <section
            aria-label="Workspace sign in"
            onClick={(e) => e.stopPropagation()}
            className="glow-glass-box pointer-events-auto p-6 text-white sm:p-7"
            style={{ backgroundColor: "rgba(10, 16, 32, 0.66)", color: "#FFFFFF", borderColor: "rgba(255,255,255,0.16)" }}
          >
            <div className="flex items-center justify-between gap-3 border-b border-white/15 pb-4">
              <div>
                <h2 className="text-lg font-bold text-white">
                  {authTab === "login" ? "Sign in to FlowSure" : "Create New Workspace"}
                </h2>
                <p className="mt-0.5 text-xs text-slate-300">
                  {authTab === "login"
                    ? "Use your personal account — stays signed in every time."
                    : "Creates a private workspace for your own business data."}
                </p>
              </div>
              <span className="inline-flex rounded-[8px] bg-white px-2 py-1 shadow">
                <img
                  src="/flowsure-logo.jpg"
                  alt="FlowSure"
                  className="h-7 w-auto shrink-0 object-contain"
                />
              </span>
            </div>

            {/* Mode Tabs */}
            <div className="mt-4 grid grid-cols-2 gap-1.5 rounded-[10px] border border-white/10 bg-white/5 p-1 text-xs">
              <button
                type="button"
                onClick={() => {
                  onAuthTabChange("login");
                  onClearError();
                }}
                className={`rounded-[8px] py-2 font-semibold transition ${
                  authTab === "login"
                    ? "bg-[#1D5CE6] text-white shadow-sm"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  onAuthTabChange("register");
                  onClearError();
                }}
                className={`rounded-[8px] py-2 font-semibold transition ${
                  authTab === "register"
                    ? "bg-[#1D5CE6] text-white shadow-sm"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                New Account
              </button>
            </div>

            {/* Quick-Select Recent Accounts */}
            {authTab === "login" && recentAccounts.length > 0 && (
              <div className="mt-4">
                <div className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-300">
                  Quick Fill Previous User
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {recentAccounts.map((acc) => (
                    <button
                      key={acc.email}
                      type="button"
                      onClick={() => onEmailChange(acc.email)}
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/10 px-2.5 py-1 text-[11px] font-medium text-white hover:border-[#60A5FA] hover:bg-blue-500/20"
                    >
                      <UserCheck className="h-3 w-3 text-[#60A5FA]" />
                      <span>{acc.name}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {authError && (
              <div
                role="alert"
                className="mt-4 rounded-[10px] border border-red-400/40 bg-red-950/50 px-3.5 py-2.5 text-xs font-medium text-red-200"
              >
                {authError}
              </div>
            )}

            {authTab === "login" ? (
              <form onSubmit={onLogin} className="mt-4 space-y-4">
                <div>
                  <label
                    htmlFor="front-login-email"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Work or Personal Email
                  </label>
                  <div className="relative mt-1.5">
                    <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <input
                      id="front-login-email"
                      type="email"
                      required
                      autoComplete="email"
                      value={email}
                      onChange={(e) => onEmailChange(e.target.value)}
                      placeholder="you@business.com"
                      className="w-full rounded-[10px] border border-white/15 bg-white/5 py-2.5 pl-9 pr-3 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="front-login-password"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Password
                  </label>
                  <div className="relative mt-1.5">
                    <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <input
                      id="front-login-password"
                      type={showPassword ? "text" : "password"}
                      required
                      autoComplete="current-password"
                      value={password}
                      onChange={(e) => onPasswordChange(e.target.value)}
                      placeholder="Enter your password"
                      className="w-full rounded-[10px] border border-white/15 bg-white/5 py-2.5 pl-9 pr-10 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-300 hover:text-white"
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                <label className="flex cursor-pointer items-center justify-between rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 text-xs">
                  <span className="flex items-center gap-2 font-medium text-slate-200">
                    <input
                      type="checkbox"
                      checked={rememberMe}
                      onChange={(e) => onRememberMeChange(e.target.checked)}
                      className="h-3.5 w-3.5 rounded accent-[#3B82F6]"
                    />
                    Keep me logged in every time (30 days)
                  </span>
                </label>

                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-[10px] bg-gradient-to-r from-[#2563EB] to-[#1D4ED8] px-4 py-2.5 text-xs font-semibold text-white shadow-md shadow-blue-950/40 hover:opacity-95 disabled:opacity-50"
                >
                  <span>{submitting ? "Signing in..." : "Sign in to FlowSure"}</span>
                  <ArrowRight className="h-4 w-4" />
                </button>

                <div className="rounded-[10px] border border-dashed border-white/20 bg-white/5 px-3 py-2.5 text-[11px] text-slate-300">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span>
                      Seeded workspace test login:{" "}
                      <code className="font-mono-tabular font-semibold text-white">
                        admin@apexpumps.in
                      </code>
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        onEmailChange("admin@apexpumps.in");
                        onPasswordChange("relay-demo-2026");
                      }}
                      className="font-semibold text-[#60A5FA] hover:underline"
                    >
                      Fill credentials
                    </button>
                  </div>
                </div>
              </form>
            ) : (
              <form onSubmit={onRegister} className="mt-4 space-y-3">
                <div>
                  <label
                    htmlFor="front-reg-org"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Business / Company Name
                  </label>
                  <input
                    id="front-reg-org"
                    required
                    value={orgName}
                    onChange={(e) => onOrgNameChange(e.target.value)}
                    placeholder="e.g. Sharma Kirana / Kaveri Pumps"
                    className="mt-1 w-full rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="front-reg-name"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Your Full Name
                  </label>
                  <input
                    id="front-reg-name"
                    required
                    value={fullName}
                    onChange={(e) => onFullNameChange(e.target.value)}
                    placeholder="Aayush Batole"
                    className="mt-1 w-full rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="front-reg-email"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Email Address
                  </label>
                  <input
                    id="front-reg-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => onEmailChange(e.target.value)}
                    placeholder="you@business.com"
                    className="mt-1 w-full rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="front-reg-pass"
                    className="block text-xs font-semibold text-slate-200"
                  >
                    Create Password (min 6 chars)
                  </label>
                  <div className="relative mt-1">
                    <input
                      id="front-reg-pass"
                      type={showPassword ? "text" : "password"}
                      minLength={6}
                      required
                      value={password}
                      onChange={(e) => onPasswordChange(e.target.value)}
                      placeholder="At least 6 characters"
                      className="w-full rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 pr-10 text-xs text-white placeholder:text-slate-400 focus:border-[#60A5FA] focus:bg-white/10 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((v) => !v)}
                      aria-label={showPassword ? "Hide password" : "Show password"}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-300 hover:text-white"
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                <label className="flex cursor-pointer items-center gap-2 rounded-[10px] border border-white/15 bg-white/5 px-3 py-2 text-xs font-medium text-slate-200">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => onRememberMeChange(e.target.checked)}
                    className="h-3.5 w-3.5 rounded accent-[#3B82F6]"
                  />
                  Keep me logged in every time (30 days)
                </label>

                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-[10px] bg-gradient-to-r from-[#2563EB] to-[#1D4ED8] px-4 py-2.5 text-xs font-semibold text-white shadow-md shadow-blue-950/40 hover:opacity-95 disabled:opacity-50"
                >
                  <span>{submitting ? "Creating workspace..." : "Create Account & Sign In"}</span>
                  <ArrowRight className="h-4 w-4" />
                </button>
              </form>
            )}
          </section>
        </main>
      </div>
    </TubesBackground>
  );
}
