"""Pydantic domain schemas for ResumeAI."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


Role = Literal["owner", "reviewer", "admin", "external"]


class UserInfo(BaseModel):
    id: str
    username: str
    role: Role
    created_at: str


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserInfo


class GuardrailFinding(BaseModel):
    rule_id: str
    category: str
    severity: Literal["low", "medium", "high", "critical"]
    message: str
    matched_snippet: str = ""
    action_taken: Literal["blocked", "sanitized", "redacted", "flagged"]


class GuardrailReport(BaseModel):
    allowed: bool
    risk_score: float = Field(ge=0.0, le=1.0)
    findings: list[GuardrailFinding] = Field(default_factory=list)
    sanitized_text: str = ""


class SectionIndexEntry(BaseModel):
    section: str
    title: str
    chunk_count: int
    token_count: int
    preview: str


class ResumeManifest(BaseModel):
    """Tier 0 Progressive Disclosure manifest — compact overview always safe in context."""

    resume_id: str
    candidate_name: str
    headline: str
    total_tokens: int
    total_chunks: int
    sections: list[SectionIndexEntry]
    top_skills: list[str] = Field(default_factory=list)
    years_experience_estimate: float | None = None


class ResumeChunk(BaseModel):
    id: str
    resume_id: str
    section: str
    title: str
    content: str
    token_count: int
    chunk_index: int
    score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResumeSummaryResponse(BaseModel):
    id: str
    filename: str
    candidate_name: str
    headline: str
    token_count: int
    is_active: bool
    created_at: str
    manifest: ResumeManifest
    guardrail_report: GuardrailReport


class ResumeMetadataUpdateRequest(BaseModel):
    candidate_name: str | None = Field(default=None, min_length=1, max_length=120)
    headline: str | None = Field(default=None, min_length=1, max_length=200)
    years_experience_estimate: float | None = Field(default=None, ge=0, le=70)


class Citation(BaseModel):
    chunk_id: str
    section: str
    title: str
    excerpt: str
    relevance_score: float


class VerificationDetail(BaseModel):
    passed: bool
    overall_score: float
    grounding_score: float
    citation_accuracy: float
    numeric_consistency: float
    claims_checked: int
    supported_claims: int
    unsupported_claims: list[str] = Field(default_factory=list)
    retries_used: int = 0
    notes: str = ""


class StepSummary(BaseModel):
    step_name: str
    status: Literal["ok", "warning", "error", "recovered"]
    latency_ms: float
    tokens_used: int = 0
    details: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    session_id: str | None = None
    resume_id: str | None = None
    simulate_crash_at_step: str | None = Field(
        default=None,
        description="Optional step name (e.g. 'llm_synthesis') to simulate a mid-run crash and test checkpoint recovery.",
    )
    use_sandbox_analytics: bool = True


class ChatResponse(BaseModel):
    run_id: str
    trace_id: str
    session_id: str
    resume_id: str
    status: Literal["completed", "blocked", "crashed_checkpointed"]
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    verification: VerificationDetail | None = None
    steps: list[StepSummary] = Field(default_factory=list)
    provider: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    compacted_tokens_saved: int = 0
    context_disclosure_tier: int = 1
    context_tokens_used: int = 0
    context_budget_tokens: int = 2400
    total_latency_ms: float = 0.0
    total_cost_usd: float = 0.0
    guardrail_report: GuardrailReport | None = None
    checkpoint_resumable: bool = False
    sandbox_output: dict[str, Any] | None = None


class SandboxExecRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000)
    context_data: dict[str, Any] = Field(default_factory=dict)


class SandboxExecResult(BaseModel):
    success: bool
    mode: str
    stdout: str = ""
    stderr: str = ""
    result: Any = None
    latency_ms: float = 0.0
    blocked_reason: str | None = None
    isolation_checks: list[str] = Field(default_factory=list)


class GuardrailTestRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    mode: Literal["input", "document", "output"] = "input"


class AcceptanceCriterionResult(BaseModel):
    id: str
    name: str
    question: str
    passed: bool
    score: float
    evidence: list[str]
    latency_ms: float


class AcceptanceSuiteResult(BaseModel):
    overall_passed: bool
    passed_count: int
    total_count: int
    ran_at: str
    criteria: list[AcceptanceCriterionResult]


class ShareLinkCreateRequest(BaseModel):
    resume_id: str | None = None
    label: str = Field(..., min_length=2, max_length=100)
    expires_in_days: int | None = Field(default=14, ge=1, le=365)
    max_queries: int = Field(default=100, ge=1, le=5000)
    rate_limit_per_minute: int = Field(default=15, ge=1, le=60)


class ShareLinkInfo(BaseModel):
    id: str
    token: str
    resume_id: str
    candidate_name: str
    resume_filename: str
    label: str
    expires_at: str | None = None
    max_queries: int
    query_count: int
    rate_limit_per_minute: int
    is_revoked: bool
    is_active: bool
    created_at: str
    last_used_at: str = ""


class PublicProfileInfo(BaseModel):
    """Sanitized Tier-0 public profile shown to external visitors on a share link."""

    label: str
    candidate_name: str
    headline: str
    top_skills: list[str] = Field(default_factory=list)
    years_experience_estimate: float | None = None
    available_sections: list[str] = Field(default_factory=list)
    queries_remaining: int
    max_queries: int
    rate_limit_per_minute: int
    expires_at: str | None = None


class PublicChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None


class PublicChatResponse(BaseModel):
    """External-safe response: grounded answer + citations only (no internal traces/secrets)."""

    status: Literal["completed", "blocked"]
    session_id: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    verified: bool = False
    verification_score: float = 0.0
    guardrail_blocked: bool = False
    latency_ms: float = 0.0
    queries_remaining: int = 0


class TailorResumeRequest(BaseModel):
    source_resume_id: str | None = None
    target_company: str = Field(..., min_length=1, max_length=120)
    target_role: str = Field(..., min_length=2, max_length=140)
    job_description: str = Field(..., min_length=30, max_length=15000)
    custom_instructions: str = Field(default="", max_length=1000)


class TailorResumeDraftResponse(BaseModel):
    source_resume_id: str
    candidate_name: str
    target_company: str
    target_role: str
    suggested_filename: str
    tailored_resume_text: str
    match_score: float
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    tailoring_notes: list[str] = Field(default_factory=list)
    verification_score: float = 0.0
    verification_passed: bool = True
    provider: str = ""
    model: str = ""
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    latency_ms: float = 0.0
    trace_id: str = ""


class SaveTailoredResumeRequest(BaseModel):
    filename: str = Field(..., min_length=3, max_length=160)
    tailored_text: str = Field(..., min_length=50, max_length=60000)
    set_as_active: bool = False
    create_share_link: bool = True
    share_label: str = Field(default="", max_length=100)
    expires_in_days: int | None = Field(default=14, ge=1, le=365)
    max_queries: int = Field(default=100, ge=1, le=5000)
    rate_limit_per_minute: int = Field(default=15, ge=1, le=60)


class SaveTailoredResumeResponse(BaseModel):
    resume: ResumeSummaryResponse
    share_link: ShareLinkInfo | None = None

