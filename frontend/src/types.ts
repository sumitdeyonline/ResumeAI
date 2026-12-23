export type Role = "owner" | "reviewer" | "admin";

export interface UserInfo {
  id: string;
  username: string;
  role: Role;
  created_at: string;
}

export interface AuthConfigInfo {
  auth_mode: "hybrid" | "auth0" | "local";
  auth0_enabled: boolean;
  auth0_domain: string;
  auth0_client_id: string;
  auth0_audience: string;
  local_login_enabled: boolean;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  user: UserInfo;
}

export interface HealthInfo {
  status: string;
  version: string;
  llm: {
    configured_mode: string;
    active_provider: string;
    active_model: string;
    available_providers: Record<string, boolean>;
  };
  sandbox: {
    mode: string;
    timeout_seconds: number;
    max_memory_mb: number;
  };
  context_budgets: {
    max_context_tokens: number;
    compaction_threshold_tokens: number;
    recent_window_turns: number;
    verification_min_score: number;
  };
  observability: {
    otel_service_name: string;
    otel_otlp_configured: boolean;
    langfuse: { enabled: boolean; host: string; mode: string };
  };
  secrets: Record<string, boolean>;
}

export interface GuardrailFinding {
  rule_id: string;
  category: string;
  severity: "low" | "medium" | "high" | "critical";
  message: string;
  matched_snippet: string;
  action_taken: "blocked" | "sanitized" | "redacted" | "flagged";
}

export interface GuardrailReport {
  allowed: boolean;
  risk_score: number;
  findings: GuardrailFinding[];
  sanitized_text: string;
}

export interface SectionIndexEntry {
  section: string;
  title: string;
  chunk_count: number;
  token_count: number;
  preview: string;
}

export interface ResumeManifest {
  resume_id: string;
  candidate_name: string;
  headline: string;
  total_tokens: number;
  total_chunks: number;
  sections: SectionIndexEntry[];
  top_skills: string[];
  years_experience_estimate: number | null;
}

export interface ResumeSummary {
  id: string;
  filename: string;
  candidate_name: string;
  headline: string;
  token_count: number;
  is_active: boolean;
  created_at: string;
  manifest: ResumeManifest;
  guardrail_report: GuardrailReport;
}

export interface ResumeChunk {
  id: string;
  resume_id: string;
  section: string;
  title: string;
  content: string;
  token_count: number;
  chunk_index: number;
  score: number;
  metadata: Record<string, unknown>;
}

export interface Citation {
  chunk_id: string;
  section: string;
  title: string;
  excerpt: string;
  relevance_score: number;
}

export interface VerificationDetail {
  passed: boolean;
  overall_score: number;
  grounding_score: number;
  citation_accuracy: number;
  numeric_consistency: number;
  claims_checked: number;
  supported_claims: number;
  unsupported_claims: string[];
  retries_used: number;
  notes: string;
}

export interface StepSummary {
  step_name: string;
  status: "ok" | "warning" | "error" | "recovered";
  latency_ms: number;
  tokens_used: number;
  details: Record<string, unknown>;
}

export interface ChatResponse {
  run_id: string;
  trace_id: string;
  session_id: string;
  resume_id: string;
  status: "completed" | "blocked" | "crashed_checkpointed";
  answer: string;
  citations: Citation[];
  verification: VerificationDetail | null;
  steps: StepSummary[];
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  compacted_tokens_saved: number;
  context_disclosure_tier: number;
  context_tokens_used: number;
  context_budget_tokens: number;
  total_latency_ms: number;
  total_cost_usd: number;
  guardrail_report: GuardrailReport | null;
  checkpoint_resumable: boolean;
  sandbox_output: SandboxExecResult | null;
}

export interface SandboxExecResult {
  success: boolean;
  mode: string;
  stdout: string;
  stderr: string;
  result: unknown;
  latency_ms: number;
  blocked_reason: string | null;
  isolation_checks: string[];
}

export interface PromptTemplateInfo {
  id: string;
  version: string;
  purpose: string;
  system_prompt: string;
}

export interface AuditEntry {
  id: number;
  timestamp: string;
  actor: string;
  role: string;
  action: string;
  resource: string;
  status: string;
  details: Record<string, unknown>;
  prev_hash: string;
  entry_hash: string;
}

export interface AuditVerifyResult {
  valid: boolean;
  total_entries: number;
  head_hash?: string;
  broken_at_id?: number;
  reason: string;
}

export interface TraceRow {
  trace_id: string;
  run_id: string;
  session_id: string;
  task_type: string;
  status: string;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  compacted_tokens_saved: number;
  total_latency_ms: number;
  total_cost_usd: number;
  eval_score: number;
  verification_passed: number;
  error_count: number;
  langfuse_trace_url?: string;
  created_at: string;
}

export interface SpanItem {
  span_id: string;
  trace_id: string;
  parent_span_id: string;
  name: string;
  offset_ms: number;
  duration_ms: number;
  status: string;
  attributes: Record<string, unknown>;
  events: Array<{ name: string; timestamp: number; attributes: Record<string, unknown> }>;
}

export interface ObservabilitySummary {
  kpis: {
    total_tasks: number;
    total_prompt_tokens: number;
    total_completion_tokens: number;
    total_tokens: number;
    total_compacted_tokens_saved: number;
    avg_latency_ms: number;
    total_cost_usd: number;
    avg_eval_score: number;
    verification_pass_rate: number;
    total_errors: number;
  };
  step_latencies: Array<{
    step_name: string;
    count: number;
    avg_ms: number;
    max_ms: number;
    error_count: number;
  }>;
  recent_traces: TraceRow[];
  exporters: {
    otel_service_name: string;
    otel_sqlite_mirror: boolean;
    otel_otlp_endpoint: string | null;
    langfuse: { enabled: boolean; host: string; mode: string };
  };
}

export interface AcceptanceCriterion {
  id: string;
  name: string;
  question: string;
  passed: boolean;
  score: number;
  evidence: string[];
  latency_ms: number;
}

export interface AcceptanceSuiteResult {
  overall_passed: boolean;
  passed_count: number;
  total_count: number;
  ran_at: string;
  criteria: AcceptanceCriterion[];
}

export interface ShareLinkInfo {
  id: string;
  token: string;
  resume_id: string;
  candidate_name: string;
  resume_filename: string;
  label: string;
  expires_at: string | null;
  max_queries: number;
  query_count: number;
  rate_limit_per_minute: number;
  is_revoked: boolean;
  is_active: boolean;
  created_at: string;
  last_used_at: string;
}

export interface PublicProfileInfo {
  label: string;
  candidate_name: string;
  headline: string;
  top_skills: string[];
  years_experience_estimate: number | null;
  available_sections: string[];
  queries_remaining: number;
  max_queries: number;
  rate_limit_per_minute: number;
  expires_at: string | null;
}

export interface PublicChatResponse {
  status: "completed" | "blocked";
  session_id: string;
  answer: string;
  citations: Citation[];
  verified: boolean;
  verification_score: number;
  guardrail_blocked: boolean;
  latency_ms: number;
  queries_remaining: number;
}

export interface TailorResumeDraft {
  source_resume_id: string;
  candidate_name: string;
  target_company: string;
  target_role: string;
  suggested_filename: string;
  tailored_resume_text: string;
  match_score: number;
  matched_keywords: string[];
  missing_keywords: string[];
  tailoring_notes: string[];
  verification_score: number;
  verification_passed: boolean;
  provider: string;
  model: string;
  total_tokens: number;
  total_cost_usd: number;
  latency_ms: number;
  trace_id: string;
}

export interface SaveTailoredResumeResponse {
  resume: ResumeSummary;
  share_link: ShareLinkInfo | null;
}
