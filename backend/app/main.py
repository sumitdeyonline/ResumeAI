"""FastAPI entrypoint for ResumeAI — Production Resume RAG Agent Harness."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import get_db 
from app.harness.acceptance import run_acceptance_suite
from app.harness.agent_harness import (
    get_agent_harness,
    get_run_checkpoints,
    list_recoverable_runs, 
)
from app.harness.context_engine import (
    SAMPLE_RESUME_TEXT,
    delete_resume,
    ensure_sample_resume_loaded,
    extract_text_from_bytes,
    get_resume_chunks,
    get_resume_summary,
    ingest_resume,
    list_resumes,
    recalculate_resume_experience,
    update_resume_metadata,
)
from app.harness.llm_client import get_llm_client
from app.harness.prompt_engine import list_prompt_templates
from app.harness.resume_tailor import generate_tailored_resume
from app.models import (
    AcceptanceSuiteResult,
    ChatRequest,
    ChatResponse,
    GuardrailReport,
    GuardrailTestRequest,
    LoginRequest,
    LoginResponse,
    PublicChatRequest,
    PublicChatResponse,
    PublicProfileInfo,
    ResumeChunk,
    ResumeMetadataUpdateRequest,
    ResumeSummaryResponse,
    SandboxExecRequest,
    SandboxExecResult,
    SaveTailoredResumeRequest,
    SaveTailoredResumeResponse,
    ShareLinkCreateRequest,
    ShareLinkInfo,
    TailorResumeDraftResponse,
    TailorResumeRequest,
    UserInfo,
)
from app.observability.langfuse_client import get_langfuse_reporter
from app.observability.metrics import get_observability_summary, get_trace_detail, list_traces
from app.observability.otel import init_telemetry
from app.sandbox.sandbox_executor import get_sandbox_executor
from app.security.audit import list_audit_logs, record_audit, verify_audit_chain
from app.security.auth import (
    authenticate_user,
    create_access_token,
    get_current_user,
    require_roles,
    seed_default_users,
)
from app.security.auth0 import get_public_auth_config
from app.security.guardrails import (
    sanitize_document_text,
    scan_and_redact_output,
    scan_user_input,
)
from app.security.secrets_manager import get_secrets_manager
from app.security.share_links import (
    create_share_link,
    extract_client_ip,
    list_share_links,
    revoke_share_link,
    validate_public_share_token,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_telemetry()
    get_db()
    seed_default_users()
    # Ensure a default sample resume is indexed for instant onboarding
    db = get_db()
    owner = db.query_one("SELECT id FROM users WHERE role = 'owner' LIMIT 1")
    if owner:
        ensure_sample_resume_loaded(owner["id"])
    yield


settings = get_settings()
app = FastAPI(
    title="ResumeAI — Production RAG Agent Harness",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Health & System Overview
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "version": "1.0.0",
        "llm": get_llm_client().active_provider_info(),
        "sandbox": {
            "mode": s.sandbox_mode,
            "timeout_seconds": s.sandbox_timeout_seconds,
            "max_memory_mb": s.sandbox_max_memory_mb,
        },
        "context_budgets": {
            "max_context_tokens": s.max_context_tokens,
            "compaction_threshold_tokens": s.compaction_threshold_tokens,
            "recent_window_turns": s.recent_window_turns,
            "verification_min_score": s.verification_min_score,
        },
        "observability": {
            "otel_service_name": s.otel_service_name,
            "otel_otlp_configured": bool(s.otel_exporter_otlp_endpoint),
            "langfuse": get_langfuse_reporter().status(),
        },
        "auth": get_public_auth_config(),
        "secrets": get_secrets_manager().health_summary(),
    }


# ---------------------------------------------------------------------------
# Authentication & Authorization
# ---------------------------------------------------------------------------


@app.get("/api/auth/config")
def auth_config() -> dict[str, Any]:
    """Public OIDC/Auth0 configuration used by the React SPA to initialize Auth0Provider."""
    return get_public_auth_config()


@app.post("/api/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest) -> LoginResponse:
    if get_settings().auth_mode == "auth0":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local password login is disabled (AUTH_MODE=auth0). Use Auth0 Universal Login.",
        )
    user = authenticate_user(payload.username, payload.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    token = create_access_token(user)
    return LoginResponse(
        access_token=token,
        expires_in_minutes=get_settings().jwt_expire_minutes,
        user=user,
    )


@app.get("/api/auth/me", response_model=UserInfo)
def me(user: UserInfo = Depends(get_current_user)) -> UserInfo:
    return user


# ---------------------------------------------------------------------------
# Prompt Engineering Registry
# ---------------------------------------------------------------------------


@app.get("/api/prompts")
def get_prompts(_user: UserInfo = Depends(get_current_user)) -> list[dict[str, str]]:
    return list_prompt_templates()


# ---------------------------------------------------------------------------
# Resume Ingestion & Progressive Disclosure Context Studio
# ---------------------------------------------------------------------------


@app.get("/api/resumes", response_model=list[ResumeSummaryResponse])
def get_resumes(user: UserInfo = Depends(get_current_user)) -> list[ResumeSummaryResponse]:
    items = list_resumes()
    if not items:
        seeded = ensure_sample_resume_loaded(user.id)
        if seeded:
            items = list_resumes()
    return items


@app.post("/api/resumes/upload", response_model=ResumeSummaryResponse)
async def upload_resume(
    file: UploadFile = File(...),
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ResumeSummaryResponse:
    filename = file.filename or "resume.txt"
    allowed_ext = (".pdf", ".docx", ".txt", ".md")
    if not filename.lower().endswith(allowed_ext):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type. Allowed extensions: {', '.join(allowed_ext)}",
        )
    raw_bytes = await file.read()
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Resume file exceeds 5 MB limit.",
        )
    try:
        text = extract_text_from_bytes(filename, raw_bytes)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not parse file '{filename}': {exc}",
        ) from exc

    if len(text.strip()) < 30:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file contains too little extractable text.",
        )

    summary = ingest_resume(owner_id=user.id, filename=filename, raw_text=text)
    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.upload",
        resource=summary.id,
        status="success",
        details={
            "filename": filename,
            "tokens": summary.token_count,
            "indirect_injection_findings": len(summary.guardrail_report.findings),
        },
    )
    return summary


@app.post("/api/resumes/sample", response_model=ResumeSummaryResponse)
def load_sample_resume(
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ResumeSummaryResponse:
    summary = ingest_resume(
        owner_id=user.id,
        filename="Alex_Rivera_Principal_AI_Engineer_Resume.txt",
        raw_text=SAMPLE_RESUME_TEXT,
    )
    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.load_sample",
        resource=summary.id,
        status="success",
        details={"candidate_name": summary.candidate_name},
    )
    return summary


@app.get("/api/resumes/{resume_id}/chunks", response_model=list[ResumeChunk])
def resume_chunks(
    resume_id: str,
    _user: UserInfo = Depends(get_current_user),
) -> list[ResumeChunk]:
    if not get_resume_summary(resume_id):
        raise HTTPException(status_code=404, detail="Resume not found.")
    return get_resume_chunks(resume_id)


@app.post("/api/resumes/{resume_id}/activate", response_model=ResumeSummaryResponse)
def activate_resume(
    resume_id: str,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ResumeSummaryResponse:
    db = get_db()
    summary = get_resume_summary(resume_id)
    if not summary:
        raise HTTPException(status_code=404, detail="Resume not found.")
    with db.session() as conn:
        conn.execute("UPDATE resumes SET is_active = 0")
        conn.execute("UPDATE resumes SET is_active = 1 WHERE id = ?", (resume_id,))
    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.activate",
        resource=resume_id,
        status="success",
    )
    return get_resume_summary(resume_id)  # type: ignore[return-value]


@app.delete("/api/resumes/{resume_id}")
def remove_resume(
    resume_id: str,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> dict[str, Any]:
    deleted = delete_resume(resume_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Resume not found.")
    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.delete",
        resource=resume_id,
        status="success",
        details={
            "filename": deleted["filename"],
            "candidate_name": deleted["candidate_name"],
        },
    )
    return {"deleted": True, "id": resume_id, "candidate_name": deleted["candidate_name"]}


@app.patch("/api/resumes/{resume_id}/metadata", response_model=ResumeSummaryResponse)
def patch_resume_metadata(
    resume_id: str,
    payload: ResumeMetadataUpdateRequest,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ResumeSummaryResponse:
    updated = update_resume_metadata(
        resume_id,
        candidate_name=payload.candidate_name,
        headline=payload.headline,
        years_experience_estimate=payload.years_experience_estimate,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Resume not found.")
    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.update_metadata",
        resource=resume_id,
        status="success",
        details={"years_experience_estimate": updated.manifest.years_experience_estimate},
    )
    return updated


@app.post("/api/resumes/{resume_id}/recalculate", response_model=ResumeSummaryResponse)
def recalculate_resume(
    resume_id: str,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ResumeSummaryResponse:
    updated = recalculate_resume_experience(resume_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Resume not found.")
    return updated


# ---------------------------------------------------------------------------
# Owner JD-Tailored Resume Builder & Scoped Recruiter Share Link Creation
# ---------------------------------------------------------------------------


@app.post("/api/resumes/tailor/generate", response_model=TailorResumeDraftResponse)
def tailor_resume_generate(
    payload: TailorResumeRequest,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> TailorResumeDraftResponse:
    try:
        return generate_tailored_resume(payload, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/resumes/tailor/save", response_model=SaveTailoredResumeResponse)
def tailor_resume_save(
    payload: SaveTailoredResumeRequest,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> SaveTailoredResumeResponse:
    filename = payload.filename.strip()
    if not filename.lower().endswith((".md", ".txt")):
        filename = f"{filename}.md"

    saved_resume = ingest_resume(
        owner_id=user.id,
        filename=filename,
        raw_text=payload.tailored_text,
        set_active=payload.set_as_active,
    )

    record_audit(
        actor=user.username,
        role=user.role,
        action="resume.tailor_save",
        resource=saved_resume.id,
        status="success",
        details={
            "filename": filename,
            "set_as_active": payload.set_as_active,
            "create_share_link": payload.create_share_link,
        },
    )

    created_link: ShareLinkInfo | None = None
    if payload.create_share_link:
        label = payload.share_label.strip() or f"Recruiter — {filename.rsplit('.', 1)[0]}"
        created_link = create_share_link(
            ShareLinkCreateRequest(
                resume_id=saved_resume.id,
                label=label[:100],
                expires_in_days=payload.expires_in_days,
                max_queries=payload.max_queries,
                rate_limit_per_minute=payload.rate_limit_per_minute,
            ),
            owner=user,
        )

    return SaveTailoredResumeResponse(resume=saved_resume, share_link=created_link)


# ---------------------------------------------------------------------------
# RAG Agent Harness Execution & Checkpoint Recovery
# ---------------------------------------------------------------------------


@app.post("/api/chat", response_model=ChatResponse)
def chat(
    req: ChatRequest,
    user: UserInfo = Depends(get_current_user),
) -> ChatResponse:
    try:
        return get_agent_harness().run_chat(req, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/chat/runs/{run_id}/resume", response_model=ChatResponse)
def resume_crashed_run(
    run_id: str,
    user: UserInfo = Depends(get_current_user),
) -> ChatResponse:
    try:
        return get_agent_harness().resume_run(run_id, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/chat/runs/{run_id}/checkpoints")
def run_checkpoints(
    run_id: str,
    _user: UserInfo = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return get_run_checkpoints(run_id)


@app.get("/api/chat/runs")
def recent_runs(user: UserInfo = Depends(get_current_user)) -> list[dict[str, Any]]:
    return list_recoverable_runs(user.id)


@app.get("/api/chat/sessions/{session_id}")
def get_session_state(
    session_id: str,
    _user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    db = get_db()
    sess = db.query_one("SELECT * FROM sessions WHERE id = ?", (session_id,))
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    msgs = db.query_all(
        "SELECT id, role, content, citations_json, trace_id, run_id, is_compacted, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
        (session_id,),
    )
    for m in msgs:
        m["citations"] = json.loads(m.pop("citations_json"))
        m["is_compacted"] = bool(m["is_compacted"])
    return {
        "session": sess,
        "messages": msgs,
    }


# ---------------------------------------------------------------------------
# Security Guardrails, Isolated Sandbox Playground & Tamper-Evident Audit Log
# ---------------------------------------------------------------------------


@app.post("/api/security/guardrails/test", response_model=GuardrailReport)
def test_guardrails(
    payload: GuardrailTestRequest,
    user: UserInfo = Depends(get_current_user),
) -> GuardrailReport:
    if payload.mode == "input":
        report = scan_user_input(payload.text)
    elif payload.mode == "document":
        report = sanitize_document_text(payload.text)
    else:
        report = scan_and_redact_output(payload.text)

    record_audit(
        actor=user.username,
        role=user.role,
        action=f"guardrail.test.{payload.mode}",
        resource="security_workbench",
        status="allowed" if report.allowed else "blocked",
        details={"risk_score": report.risk_score, "findings": len(report.findings)},
    )
    return report


@app.post("/api/sandbox/execute", response_model=SandboxExecResult)
def execute_in_sandbox(
    payload: SandboxExecRequest,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> SandboxExecResult:
    res = get_sandbox_executor().execute(payload.code, context_data=payload.context_data)
    record_audit(
        actor=user.username,
        role=user.role,
        action="sandbox.execute",
        resource=f"mode:{res.mode}",
        status="success" if res.success else "blocked",
        details={"blocked_reason": res.blocked_reason, "latency_ms": res.latency_ms},
    )
    return res


@app.get("/api/security/audit")
def get_audit_entries(
    limit: int = 80,
    _user: UserInfo = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return list_audit_logs(limit=limit)


@app.get("/api/security/audit/verify")
def verify_audit(_user: UserInfo = Depends(get_current_user)) -> dict[str, Any]:
    return verify_audit_chain()


# ---------------------------------------------------------------------------
# Observability (OpenTelemetry + Langfuse + Real-Time Metrics)
# ---------------------------------------------------------------------------


@app.get("/api/observability/summary")
def observability_summary(_user: UserInfo = Depends(get_current_user)) -> dict[str, Any]:
    return get_observability_summary()


@app.get("/api/observability/traces")
def observability_traces(
    limit: int = 50,
    _user: UserInfo = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return list_traces(limit=limit)


@app.get("/api/observability/traces/{trace_id}")
def observability_trace_detail(
    trace_id: str,
    _user: UserInfo = Depends(get_current_user),
) -> dict[str, Any]:
    detail = get_trace_detail(trace_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Trace not found.")
    return detail


# ---------------------------------------------------------------------------
# Autonomous AI Production Acceptance Checklist
# ---------------------------------------------------------------------------


@app.post("/api/acceptance/run", response_model=AcceptanceSuiteResult)
def run_acceptance(
    user: UserInfo = Depends(get_current_user),
) -> AcceptanceSuiteResult:
    result = run_acceptance_suite(user=user)
    record_audit(
        actor=user.username,
        role=user.role,
        action="acceptance.suite_run",
        resource="production_checklist",
        status="passed" if result.overall_passed else "failed",
        details={"passed": result.passed_count, "total": result.total_count},
    )
    return result


# ---------------------------------------------------------------------------
# Scoped Shareable Recruiter Links (Owner Management — RBAC Enforced)
# ---------------------------------------------------------------------------


@app.get("/api/share-links", response_model=list[ShareLinkInfo])
def get_share_links(
    _user: UserInfo = Depends(require_roles("owner", "admin")),
) -> list[ShareLinkInfo]:
    return list_share_links()


@app.post("/api/share-links", response_model=ShareLinkInfo)
def create_new_share_link(
    payload: ShareLinkCreateRequest,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ShareLinkInfo:
    return create_share_link(payload, owner=user)


@app.post("/api/share-links/{link_id}/revoke", response_model=ShareLinkInfo)
def revoke_existing_share_link(
    link_id: str,
    user: UserInfo = Depends(require_roles("owner", "admin")),
) -> ShareLinkInfo:
    return revoke_share_link(link_id, owner=user)


# ---------------------------------------------------------------------------
# External Recruiter Search Portal (Zero-Login, Token-Scoped, IP Rate-Limited)
# ---------------------------------------------------------------------------


@app.get("/api/public/{share_token}/profile", response_model=PublicProfileInfo)
def public_profile(share_token: str, request: Request) -> PublicProfileInfo:
    client_ip = extract_client_ip(request)
    link, profile = validate_public_share_token(
        share_token=share_token,
        client_ip=client_ip,
        consume_query=False,
    )
    record_audit(
        actor=f"external:{link['label']}@{client_ip}",
        role="external",
        action="public.profile_view",
        resource=link["id"],
        status="success",
        details={"resume_id": link["resume_id"]},
    )
    return profile


@app.post("/api/public/{share_token}/chat", response_model=PublicChatResponse)
def public_chat(
    share_token: str,
    payload: PublicChatRequest,
    request: Request,
) -> PublicChatResponse:
    client_ip = extract_client_ip(request)
    link, profile = validate_public_share_token(
        share_token=share_token,
        client_ip=client_ip,
        consume_query=True,
    )

    external_user = UserInfo(
        id=f"ext_{link['id']}",
        username=f"external:{link['label']}@{client_ip}",
        role="external",
        created_at=link["created_at"],
    )

    # Namespace session per link to guarantee isolation across external visitors
    scoped_session = (
        payload.session_id
        if payload.session_id and payload.session_id.startswith(f"pub_{link['id']}_")
        else f"pub_{link['id']}_{payload.session_id or 's1'}"
    )

    resp = get_agent_harness().run_chat(
        ChatRequest(
            question=payload.question,
            session_id=scoped_session,
            resume_id=link["resume_id"],
            simulate_crash_at_step=None,
            use_sandbox_analytics=True,
        ),
        user=external_user,
    )

    return PublicChatResponse(
        status="blocked" if resp.status == "blocked" else "completed",
        session_id=resp.session_id,
        answer=resp.answer,
        citations=resp.citations,
        verified=bool(resp.verification and resp.verification.passed),
        verification_score=resp.verification.overall_score if resp.verification else 0.0,
        guardrail_blocked=resp.status == "blocked",
        latency_ms=resp.total_latency_ms,
        queries_remaining=profile.queries_remaining,
    )
