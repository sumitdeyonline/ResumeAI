import type {
  AcceptanceSuiteResult,
  AuditEntry,
  AuditVerifyResult,
  AuthConfigInfo,
  ChatResponse,
  GuardrailReport,
  HealthInfo,
  LoginResponse,
  ObservabilitySummary,
  PromptTemplateInfo,
  PublicChatResponse,
  PublicProfileInfo,
  ResumeChunk,
  ResumeSummary,
  SandboxExecResult,
  SaveTailoredResumeResponse,
  ShareLinkInfo,
  SpanItem,
  TailorResumeDraft,
  TraceRow,
  UserInfo,
} from "./types";

const TOKEN_STORAGE_KEY = "resumeai_access_token";
let dynamicTokenProvider: (() => Promise<string | null>) | null = null;

export function registerTokenProvider(provider: (() => Promise<string | null>) | null): void {
  dynamicTokenProvider = provider;
}

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

async function resolveBearerToken(): Promise<string | null> {
  if (dynamicTokenProvider) {
    try {
      const fresh = await dynamicTokenProvider();
      if (fresh) return fresh;
    } catch {
      // Fall back to stored token if silent refresh fails
    }
  }
  return getStoredToken();
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = await resolveBearerToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        message = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  return (await resp.json()) as T;
}

async function publicFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        message = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  return (await resp.json()) as T;
}

export const api = {
  health: () => apiFetch<HealthInfo>("/api/health"),

  authConfig: () => publicFetch<AuthConfigInfo>("/api/auth/config"),

  login: (username: string, password: string) =>
    apiFetch<LoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),

  me: () => apiFetch<UserInfo>("/api/auth/me"),

  prompts: () => apiFetch<PromptTemplateInfo[]>("/api/prompts"),

  listResumes: () => apiFetch<ResumeSummary[]>("/api/resumes"),

  uploadResume: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<ResumeSummary>("/api/resumes/upload", {
      method: "POST",
      body: fd,
    });
  },

  loadSampleResume: () =>
    apiFetch<ResumeSummary>("/api/resumes/sample", { method: "POST" }),

  activateResume: (resumeId: string) =>
    apiFetch<ResumeSummary>(`/api/resumes/${resumeId}/activate`, { method: "POST" }),

  deleteResume: (resumeId: string) =>
    apiFetch<{ deleted: boolean; id: string; candidate_name: string }>(
      `/api/resumes/${resumeId}`,
      { method: "DELETE" }
    ),

  updateResumeMetadata: (
    resumeId: string,
    payload: {
      candidate_name?: string;
      headline?: string;
      years_experience_estimate?: number | null;
    }
  ) =>
    apiFetch<ResumeSummary>(`/api/resumes/${resumeId}/metadata`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  recalculateResume: (resumeId: string) =>
    apiFetch<ResumeSummary>(`/api/resumes/${resumeId}/recalculate`, {
      method: "POST",
    }),

  resumeChunks: (resumeId: string) =>
    apiFetch<ResumeChunk[]>(`/api/resumes/${resumeId}/chunks`),

  chat: (payload: {
    question: string;
    session_id?: string | null;
    resume_id?: string | null;
    simulate_crash_at_step?: string | null;
    use_sandbox_analytics?: boolean;
  }) =>
    apiFetch<ChatResponse>("/api/chat", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resumeRun: (runId: string) =>
    apiFetch<ChatResponse>(`/api/chat/runs/${runId}/resume`, { method: "POST" }),

  testGuardrails: (text: string, mode: "input" | "document" | "output") =>
    apiFetch<GuardrailReport>("/api/security/guardrails/test", {
      method: "POST",
      body: JSON.stringify({ text, mode }),
    }),

  executeSandbox: (code: string, context_data: Record<string, unknown> = {}) =>
    apiFetch<SandboxExecResult>("/api/sandbox/execute", {
      method: "POST",
      body: JSON.stringify({ code, context_data }),
    }),

  auditLogs: (limit = 80) => apiFetch<AuditEntry[]>(`/api/security/audit?limit=${limit}`),

  verifyAuditChain: () => apiFetch<AuditVerifyResult>("/api/security/audit/verify"),

  observabilitySummary: () => apiFetch<ObservabilitySummary>("/api/observability/summary"),

  traceDetail: (traceId: string) =>
    apiFetch<{ trace: TraceRow | null; spans: SpanItem[] }>(`/api/observability/traces/${traceId}`),

  runAcceptance: () =>
    apiFetch<AcceptanceSuiteResult>("/api/acceptance/run", { method: "POST" }),

  listShareLinks: () => apiFetch<ShareLinkInfo[]>("/api/share-links"),

  createShareLink: (payload: {
    resume_id?: string | null;
    label: string;
    expires_in_days?: number | null;
    max_queries?: number;
    rate_limit_per_minute?: number;
  }) =>
    apiFetch<ShareLinkInfo>("/api/share-links", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeShareLink: (linkId: string) =>
    apiFetch<ShareLinkInfo>(`/api/share-links/${linkId}/revoke`, { method: "POST" }),

  publicProfile: (shareToken: string) =>
    publicFetch<PublicProfileInfo>(`/api/public/${encodeURIComponent(shareToken)}/profile`),

  publicChat: (shareToken: string, payload: { question: string; session_id?: string | null }) =>
    publicFetch<PublicChatResponse>(`/api/public/${encodeURIComponent(shareToken)}/chat`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  tailorResumeGenerate: (payload: {
    source_resume_id?: string | null;
    target_company: string;
    target_role: string;
    job_description: string;
    custom_instructions?: string;
  }) =>
    apiFetch<TailorResumeDraft>("/api/resumes/tailor/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  tailorResumeSave: (payload: {
    filename: string;
    tailored_text: string;
    set_as_active: boolean;
    create_share_link: boolean;
    share_label: string;
    expires_in_days: number | null;
    max_queries: number;
    rate_limit_per_minute: number;
  }) =>
    apiFetch<SaveTailoredResumeResponse>("/api/resumes/tailor/save", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
