import type {
  BusinessProfile,
  DecisionRecord,
  Role,
  ScenarioInput,
  SimulationResult,
  UserOut,
} from "./types";

const TOKEN_KEY = "relay_auth_token";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY) || window.sessionStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null, remember = true): void {
  if (typeof window === "undefined") return;
  if (token) {
    if (remember) {
      window.localStorage.setItem(TOKEN_KEY, token);
      window.sessionStorage.removeItem(TOKEN_KEY);
    } else {
      window.sessionStorage.setItem(TOKEN_KEY, token);
      window.localStorage.removeItem(TOKEN_KEY);
    }
  } else {
    window.localStorage.removeItem(TOKEN_KEY);
    window.sessionStorage.removeItem(TOKEN_KEY);
  }
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal,
  timeoutMs = 45000
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  const timeoutCtrl = new AbortController();
  const timer = setTimeout(() => timeoutCtrl.abort(), timeoutMs);
  if (signal) {
    signal.addEventListener("abort", () => timeoutCtrl.abort(), { once: true });
  }
  let res: Response;
  try {
    res = await fetch(path, { ...options, headers, signal: timeoutCtrl.signal });
  } catch (err) {
    if ((err as Error).name === "AbortError" && !signal?.aborted) {
      throw new Error("Request timed out — please try again.");
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (data.detail) message = JSON.stringify(data.detail);
    } catch {
      // ignore non-json error
    }
    if (
      res.status === 401 &&
      typeof window !== "undefined" &&
      getStoredToken() &&
      path !== "/api/auth/login" &&
      path !== "/api/auth/me"
    ) {
      setStoredToken(null);
      window.dispatchEvent(new CustomEvent("relay:auth-expired", { detail: { message } }));
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export const api = {
  login: (email: string, password: string) =>
    apiFetch<{ token: string; user: UserOut }>(
      "/api/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      undefined,
      10000
    ),
  register: (org_name: string, name: string, email: string, password: string) =>
    apiFetch<{ token: string; user: UserOut }>(
      "/api/auth/register",
      {
        method: "POST",
        body: JSON.stringify({ org_name, name, email, password }),
      },
      undefined,
      10000
    ),
  demoSession: (role: Role, supplier_id?: string) =>
    apiFetch<{ token: string; user: UserOut }>(
      "/api/auth/demo-session",
      {
        method: "POST",
        body: JSON.stringify({ role, supplier_id }),
      },
      undefined,
      10000
    ),
  me: () => apiFetch<UserOut>("/api/auth/me", {}, undefined, 10000),
  resetDemo: () => apiFetch<{ status: string }>("/api/demo/reset", { method: "POST" }),
  workspaceVersion: () =>
    apiFetch<{
      org_id: string;
      dataset_version: string;
      active_scenario_id: string | null;
      active_scenario_version: number;
    }>("/api/workspace/version"),
  manualStockEntry: (payload: {
    sku: string;
    warehouse_code: string;
    on_hand_qty: number;
    daily_demand: number;
    start_date: string;
    unit_cost?: number;
    selling_price?: number;
    product_name?: string;
  }) =>
    apiFetch<SimulationResult>("/api/workspace/manual-stock", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rerunScenarioLatest: (id: string) =>
    apiFetch<SimulationResult>(`/api/scenarios/${id}/rerun-latest`, { method: "POST" }),
  getTemplatesGuide: () => apiFetch<Record<string, { title: string; unlocks: string; notes: string }>>("/api/templates-guide"),
  configureSheets: (payload: Record<string, unknown>) =>
    apiFetch<Record<string, unknown>>("/api/connectors/sheets/configure", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  syncSheets: () =>
    apiFetch<Record<string, unknown>>("/api/connectors/sheets/sync", { method: "POST" }),
  revokeSheets: () =>
    apiFetch<Record<string, unknown>>("/api/connectors/sheets/revoke", { method: "POST" }),
  getSheetsOAuthUrl: () =>
    apiFetch<{ configured: boolean; auth_url: string | null; message?: string }>(
      "/api/connectors/sheets/oauth-url"
    ),
  listSheetsConflicts: () =>
    apiFetch<Array<Record<string, unknown>>>("/api/connectors/sheets/conflicts"),
  resolveSheetsConflict: (id: string, resolution: "kept_manual" | "accepted_sheet") =>
    apiFetch(`/api/connectors/sheets/conflicts/${id}/resolve?resolution=${resolution}`, {
      method: "POST",
    }),

  analyzeCase: (payload: { problem_text: string; assumptions?: Record<string, unknown>; case_id?: string }) =>
    apiFetch<Record<string, unknown>>("/api/cases/analyze", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listBusinessProfiles: () =>
    apiFetch<{ profiles: BusinessProfile[]; active: BusinessProfile | null }>("/api/workspace/business-profiles"),
  saveBusinessProfile: (payload: Partial<BusinessProfile>) =>
    apiFetch<BusinessProfile>("/api/workspace/business-profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  listCases: () => apiFetch<Array<Record<string, unknown>>>("/api/cases"),
  getCase: (id: string) => apiFetch<Record<string, unknown>>(`/api/cases/${id}`),
  requestCaseApproval: (id: string, reason = "") =>
    apiFetch<{ decision_id: string; status: string; case_version: number; simulation_only: boolean }>(
      `/api/cases/${id}/request-approval`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  listScenarios: () => apiFetch<ScenarioInput[]>("/api/scenarios"),
  saveScenario: (sc: ScenarioInput) =>
    apiFetch<ScenarioInput>("/api/scenarios", { method: "POST", body: JSON.stringify(sc) }),
  duplicateScenario: (id: string, name?: string) =>
    apiFetch<ScenarioInput>(`/api/scenarios/${id}/duplicate${name ? `?name=${encodeURIComponent(name)}` : ""}`, {
      method: "POST",
    }),
  activateScenario: (id: string) =>
    apiFetch<ScenarioInput>(`/api/scenarios/${id}/activate`, { method: "POST" }),
  simulate: (sc?: ScenarioInput, scenarioId?: string, signal?: AbortSignal, includeOptions = true) => {
    const params = new URLSearchParams();
    if (scenarioId) params.set("scenario_id", scenarioId);
    if (!includeOptions) params.set("include_options", "false");
    const qs = params.toString();
    return apiFetch<SimulationResult>(
      qs ? `/api/simulate?${qs}` : "/api/simulate",
      {
        method: "POST",
        body: sc ? JSON.stringify(sc) : undefined,
      },
      signal
    );
  },
  compareScenarios: (leftId: string, rightId: string) =>
    apiFetch<{ left: SimulationResult; right: SimulationResult; deltas: Record<string, number> }>(
      `/api/scenarios/compare?left_id=${encodeURIComponent(leftId)}&right_id=${encodeURIComponent(rightId)}`
    ),

  listDecisions: (scenarioId?: string) =>
    apiFetch<DecisionRecord[]>(
      scenarioId ? `/api/decisions?scenario_id=${encodeURIComponent(scenarioId)}` : "/api/decisions"
    ),
  submitDecision: (payload: Record<string, unknown>) =>
    apiFetch<DecisionRecord>("/api/decisions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  approveDecision: (id: string, reason: string) =>
    apiFetch<DecisionRecord>(`/api/decisions/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  rejectDecision: (id: string, reason: string) =>
    apiFetch<DecisionRecord>(`/api/decisions/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  modifyDecision: (id: string, payload: Record<string, unknown>) =>
    apiFetch<DecisionRecord>(`/api/decisions/${id}/modify`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  undoDecision: (id: string, reason: string) =>
    apiFetch<DecisionRecord>(`/api/decisions/${id}/undo`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  revalidateOption: (payload: Record<string, unknown>) =>
    apiFetch<{
      computed_cost: number;
      computed_margin_effect: number;
      computed_co2_kg: number;
      computed_delivery_date: string;
      required_role: "planner" | "manager";
    }>("/api/decisions/revalidate-option", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getGovernance: () =>
    apiFetch<{
      preferences: {
        w_cost: number;
        w_service: number;
        w_co2: number;
        approvals_count: number;
        rejections_count: number;
        history_influence: Array<{ timestamp: string; option_code: string; outcome: string; resulting_weights: Record<string, number> }>;
      };
      approval_rules: Array<{
        id: string;
        name: string;
        enabled: number;
        max_incremental_cost: number;
      }>;
    }>("/api/governance/preferences"),
  resetPreferences: () => apiFetch("/api/governance/preferences/reset", { method: "POST" }),
  toggleRule: (ruleId: string, enabled: boolean) =>
    apiFetch(`/api/governance/rules/${ruleId}/toggle?enabled=${enabled}`, { method: "POST" }),
  getAuditLogs: () => apiFetch<Array<Record<string, unknown>>>("/api/audit-logs"),
  getComments: (entityType: string, entityId: string) =>
    apiFetch<Array<Record<string, unknown>>>(`/api/comments?entity_type=${encodeURIComponent(entityType)}&entity_id=${encodeURIComponent(entityId)}`),
  addComment: (entity_type: string, entity_id: string, body: string) =>
    apiFetch("/api/comments", { method: "POST", body: JSON.stringify({ entity_type, entity_id, body }) }),

  getMasterData: () => apiFetch<Record<string, Array<Record<string, unknown>>>>("/api/workspace/master-data"),
  updateItem: (sku: string, payload: Record<string, unknown>) =>
    apiFetch(`/api/workspace/items/${sku}`, { method: "PUT", body: JSON.stringify(payload) }),
  updateSupplier: (code: string, payload: Record<string, unknown>) =>
    apiFetch(`/api/workspace/suppliers/${code}`, { method: "PUT", body: JSON.stringify(payload) }),
  previewImport: (formData: FormData) =>
    apiFetch<Record<string, unknown>>("/api/import/preview", { method: "POST", body: formData }),
  commitImport: (formData: FormData) =>
    apiFetch<Record<string, unknown>>("/api/import/commit", { method: "POST", body: formData }),
  smartAnalyzeFile: (file: File, preferredLanguage = "hinglish", commitToWorkspace = false) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("preferred_language", preferredLanguage);
    fd.append("commit_to_workspace", String(commitToWorkspace));
    return apiFetch<Record<string, unknown>>("/api/files/smart-analyze", { method: "POST", body: fd });
  },
  getLatestFileAnalysis: () =>
    apiFetch<{ analysis: Record<string, unknown> | null }>("/api/files/latest-analysis"),
  commitFileSnapshot: (snapshotId: string) =>
    apiFetch<{ status: string; rows_committed: number; dataset_version: string }>(
      `/api/files/${encodeURIComponent(snapshotId)}/commit`,
      { method: "POST" }
    ),

  getForecast: (sku: string, warehouse = "WH-PUNE") =>
    apiFetch<Record<string, unknown>>(`/api/forecast?sku=${encodeURIComponent(sku)}&warehouse_code=${encodeURIComponent(warehouse)}`),
  getSupplierResilience: () => apiFetch<Record<string, unknown>>("/api/suppliers/resilience"),
  startStressTest: (durationDays = 7) =>
    apiFetch<{ job_id: string; status: string }>(`/api/jobs/stress-test?duration_days=${durationDays}`, {
      method: "POST",
    }),
  getJob: (jobId: string) => apiFetch<Record<string, unknown>>(`/api/jobs/${jobId}`),

  askRelay: (query: string, scenario_id?: string, assumptions?: Record<string, unknown>, context_problem_text?: string) =>
    apiFetch<{
      mode: string;
      llm_configured: boolean;
      action_taken: string;
      proposed_branch_id?: string;
      proposed_branch_name?: string;
      answer: string;
      brief?: Record<string, unknown>;
      evidence_links: Array<{ type: string; id: string; label: string }>;
    }>("/api/ask-relay", { method: "POST", body: JSON.stringify({ query, scenario_id, assumptions, context_problem_text }) }),

  listAlerts: () => apiFetch<Array<Record<string, unknown>>>("/api/alerts"),
  markAlertRead: (id: string) => apiFetch(`/api/alerts/${id}/read`, { method: "POST" }),
  sendAlert: (payload: { channel: "email" | "slack" | "whatsapp"; recipient?: string; subject: string; body: string }) =>
    apiFetch<Record<string, unknown>>("/api/alerts/send", { method: "POST", body: JSON.stringify(payload) }),
  listIntegrations: () => apiFetch<Array<Record<string, unknown>>>("/api/integrations"),
  testIntegrationKey: (key: string) =>
    apiFetch<{ key: string; status: string; message: string }>(`/api/integrations/${encodeURIComponent(key)}/test`, {
      method: "POST",
    }),
  getWeatherNewsSignals: () =>
    apiFetch<{ signals: Array<Record<string, unknown>> }>("/api/integrations/weather-news"),
  geocodeAddress: (address: string) =>
    apiFetch<Record<string, unknown>>(`/api/integrations/geocode?address=${encodeURIComponent(address)}`),
  getWhatChanged: () => apiFetch<Array<Record<string, unknown>>>("/api/workspace/what-changed"),
  getDailyBriefing: () =>
    apiFetch<{ headline: string; summary: string; mode: string; pending_decisions?: number }>("/api/briefing/daily"),
  getPublicConfig: () =>
    apiFetch<{ gemini_configured: boolean; mapbox_public_token: string | null; sheets_configured: boolean }>(
      "/api/config/public"
    ),
  transcribeAudio: (formData: FormData) =>
    apiFetch<{ status: string; transcript: string; message?: string }>("/api/cases/transcribe-audio", {
      method: "POST",
      body: formData,
    }),

  supplierPortalMe: () => apiFetch<Record<string, unknown>>("/api/supplier-portal/me"),
  supplierPortalUpdate: (payload: Record<string, unknown>) =>
    apiFetch("/api/supplier-portal/status", { method: "PUT", body: JSON.stringify(payload) }),

  uploadUniversalDataset: (
    kind: "sales" | "inventory" | "suppliers",
    file: File,
    mapping?: Record<string, string>,
    replaceAll = false
  ) => {
    const fd = new FormData();
    fd.append("kind", kind);
    fd.append("file", file);
    if (mapping) fd.append("mapping_json", JSON.stringify(mapping));
    if (replaceAll) fd.append("replace_all", "true");
    return apiFetch<{ dataset: Record<string, unknown>; analysis: import("./types").UniversalDisruptionAnalysis }>(
      "/api/datasets/upload",
      { method: "POST", body: fd }
    );
  },
  updateUniversalDatasetMapping: (kind: "sales" | "inventory" | "suppliers", mapping: Record<string, string>) =>
    apiFetch<{ dataset: Record<string, unknown>; analysis: import("./types").UniversalDisruptionAnalysis }>(
      "/api/datasets/mapping",
      { method: "POST", body: JSON.stringify({ kind, mapping }) }
    ),
  getUniversalDatasetAnalysis: (disruptedSupplier?: string | null, disruptionDays = 7) => {
    const params = new URLSearchParams({ disruption_days: String(disruptionDays) });
    if (disruptedSupplier) params.set("disrupted_supplier", disruptedSupplier);
    return apiFetch<import("./types").UniversalDisruptionAnalysis>(`/api/datasets/analysis?${params.toString()}`);
  },
  resetUniversalDatasets: () =>
    apiFetch<{ status: string; analysis: import("./types").UniversalDisruptionAnalysis }>("/api/datasets/reset", {
      method: "POST",
    }),
  decideUniversalRecommendation: (payload: {
    recommendation_key: string;
    product: string;
    location: string;
    action_label: string;
    qty: number;
    status: "approved" | "rejected";
  }) =>
    apiFetch<{ decision: Record<string, unknown>; analysis: import("./types").UniversalDisruptionAnalysis }>(
      "/api/datasets/decisions",
      { method: "POST", body: JSON.stringify(payload) }
    ),
};

export async function downloadReportFile(format: "csv" | "pdf", scenarioId?: string, warehouse?: string): Promise<void> {
  const token = getStoredToken();
  const params = new URLSearchParams({ format });
  if (scenarioId) params.set("scenario_id", scenarioId);
  if (warehouse) params.set("warehouse", warehouse);
  const res = await fetch(`/api/reports/export?${params.toString()}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    throw new Error(`Export failed (${res.status})`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `relay-report-${scenarioId || "active"}.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function downloadBlankTemplate(
  entityKind: "inventory" | "products" | "suppliers" | "bom" | "demand" | "orders",
  format: "csv" | "xlsx"
): Promise<void> {
  const token = getStoredToken();
  const res = await fetch(`/api/templates/${entityKind}?format=${format}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error(`Template download failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `relay-blank-${entityKind}.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
