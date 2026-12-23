"""Layer 3: Harness Engineering — Unified Execution Wrapper with Checkpointing, Recovery, Sandboxing & Telemetry.

Answers: 'How do we enable it to execute & complete a task reliably?'
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from opentelemetry.trace import Status, StatusCode

from app.config import get_settings
from app.db import dumps_json, get_db, utc_now_iso
from app.harness.context_engine import (
    compact_session_history_if_needed,
    ensure_sample_resume_loaded,
    format_isolated_context,
    format_manifest_text,
    get_resume_summary,
    retrieve_progressive_context,
)
from app.harness.llm_client import TOKEN_RE, estimate_tokens, get_llm_client
from app.harness.prompt_engine import render_prompt
from app.harness.verifier import CITATION_RE, verify_answer_against_context

INLINE_CHUNK_TAG_RE = re.compile(r"\s*[\[(]\s*chk_\d+(?:\s*,\s*chk_\d+)*\s*[\])]")
from app.models import (
    ChatRequest,
    ChatResponse,
    Citation,
    GuardrailReport,
    ResumeChunk,
    StepSummary,
    UserInfo,
    VerificationDetail,
)
from app.observability.langfuse_client import get_langfuse_reporter
from app.observability.metrics import record_trace_summary
from app.observability.otel import get_tracer
from app.sandbox.sandbox_executor import get_sandbox_executor
from app.security.audit import record_audit
from app.security.guardrails import scan_and_redact_output, scan_user_input


ANALYTICS_TRIGGER_RE = re.compile(
    r"(?i)\b(how many|total|count|years of experience|tenure|timeline|calculate|average|percentage|breakdown|number of)\b"
)


class SimulatedCrashError(RuntimeError):
    """Raised intentionally when testing checkpoint failure recovery."""


def _save_checkpoint(
    *,
    run_id: str,
    session_id: str,
    user_id: str,
    step_name: str,
    step_index: int,
    status: str,
    state: dict[str, Any],
    error: str = "",
) -> None:
    db = get_db()
    now = utc_now_iso()
    db.execute(
        """
        INSERT INTO checkpoints (
            id, run_id, session_id, user_id, step_name, step_index, status, state_json, error, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            f"cp_{uuid.uuid4().hex[:12]}",
            run_id,
            session_id,
            user_id,
            step_name,
            step_index,
            status,
            dumps_json(state),
            error,
            now,
            now,
        ),
    )


def get_run_checkpoints(run_id: str) -> list[dict[str, Any]]:
    db = get_db()
    rows = db.query_all(
        "SELECT * FROM checkpoints WHERE run_id = ? ORDER BY step_index ASC, created_at ASC",
        (run_id,),
    )
    out = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "run_id": r["run_id"],
                "session_id": r["session_id"],
                "step_name": r["step_name"],
                "step_index": r["step_index"],
                "status": r["status"],
                "error": r["error"],
                "created_at": r["created_at"],
                "state": json.loads(r["state_json"]),
            }
        )
    return out


def list_recoverable_runs(user_id: str) -> list[dict[str, Any]]:
    db = get_db()
    rows = db.query_all(
        """
        SELECT run_id, session_id, step_name, step_index, status, error, updated_at
        FROM checkpoints
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 40
        """,
        (user_id,),
    )
    latest_by_run: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["run_id"] not in latest_by_run:
            latest_by_run[r["run_id"]] = r
    return list(latest_by_run.values())


def _ensure_session(user_id: str, resume_id: str, session_id: str | None) -> str:
    db = get_db()
    now = utc_now_iso()
    if session_id:
        existing = db.query_one("SELECT id FROM sessions WHERE id = ?", (session_id,))
        if existing:
            db.execute("UPDATE sessions SET updated_at = ?, resume_id = ? WHERE id = ?", (now, resume_id, session_id))
            return session_id
    new_sid = session_id or f"sess_{uuid.uuid4().hex[:10]}"
    db.execute(
        """
        INSERT INTO sessions (id, user_id, resume_id, compacted_summary, compacted_turn_count, total_tokens_saved, created_at, updated_at)
        VALUES (?, ?, ?, '', 0, 0, ?, ?)
        """,
        (new_sid, user_id, resume_id, now, now),
    )
    return new_sid


def _build_sandbox_analytics_code() -> str:
    return """
import re
from datetime import datetime

text = context.get("resume_text", "")
skills = context.get("top_skills", [])
sections = context.get("sections", [])

MONTH_TOKEN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

def _pm(raw, default):
    if not raw:
        return default
    c = raw.strip().lower().rstrip(".")
    if c.isdigit():
        v = int(c)
        return v if 1 <= v <= 12 else default
    return MONTH_MAP.get(c[:3], default)

pattern = re.compile(
    rf"(?P<sm>{MONTH_TOKEN}|\\d{{1,2}})?[\\.,/\\s]*(?P<sy>(?:19|20)\\d{{2}})\\s*"
    rf"(?:[-–—]+|\\bto\\b)\\s*"
    rf"(?:(?P<pres>present|current|now)\\b|(?:(?P<em>{MONTH_TOKEN}|\\d{{1,2}})[\\.,/\\s]*)?(?P<ey>(?:19|20)\\d{{2}})\\b)",
    flags=re.IGNORECASE,
)

now = datetime.utcnow()
current_year, current_month = now.year, now.month
intervals = []
parsed_ranges = []
for m in pattern.finditer(text):
    sy = int(m.group("sy"))
    sm = _pm(m.group("sm"), 1)
    if m.group("pres"):
        ey, em = current_year, current_month
        label = f"{sy}-Present"
    else:
        ey = int(m.group("ey"))
        em = _pm(m.group("em"), 12)
        label = f"{sy}-{ey}"
    if 1965 <= sy <= current_year and sy <= ey <= current_year + 1:
        s_ym = sy * 12 + (sm - 1)
        e_ym = ey * 12 + (em - 1)
        if e_ym >= s_ym:
            intervals.append((s_ym, e_ym))
            parsed_ranges.append(label)

career_years = None
if intervals:
    intervals.sort()
    merged = [intervals[0]]
    for s_ym, e_ym in intervals[1:]:
        ps, pe = merged[-1]
        if s_ym <= pe + 1:
            merged[-1] = (ps, max(pe, e_ym))
        else:
            merged.append((s_ym, e_ym))
    career_years = round(sum(e - s for s, e in merged) / 12.0, 1)

metrics_found = re.findall(r"\\b\\d+(?:\\.\\d+)?%\\b", text)

result = {
    "career_years_span": career_years,
    "date_ranges_detected": parsed_ranges[:12],
    "indexed_skills_count": len(skills),
    "resume_sections_count": len(sections),
    "quantified_metrics_count": len(metrics_found),
}
print("Computed resume analytics safely inside isolated sandbox.")
"""


class ResumeAgentHarness:
    """Orchestrates Prompt Engineering, Context Engineering, Sandboxing, Security & Observability."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._tracer = get_tracer()
        self._llm = get_llm_client()
        self._sandbox = get_sandbox_executor()
        self._langfuse = get_langfuse_reporter()

    def run_chat(self, req: ChatRequest, user: UserInfo) -> ChatResponse:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        resume = (
            get_resume_summary(req.resume_id)
            if req.resume_id
            else ensure_sample_resume_loaded(user.id)
        )
        if not resume:
            resume = ensure_sample_resume_loaded(user.id)
        if not resume:
            raise ValueError("No resume is currently uploaded. Please upload your resume in Resume & Context Studio first.")

        session_id = _ensure_session(user.id, resume.id, req.session_id)

        initial_state: dict[str, Any] = {
            "run_id": run_id,
            "session_id": session_id,
            "resume_id": resume.id,
            "question": req.question,
            "use_sandbox_analytics": req.use_sandbox_analytics,
            "simulate_crash_at_step": req.simulate_crash_at_step,
            "completed_steps": [],
            "steps_summary": [],
            "compacted_summary": "",
            "recent_history": [],
            "compacted_tokens_saved": 0,
            "retrieved_chunks": [],
            "context_tokens_used": 0,
            "context_tier": 1,
            "sandbox_output": None,
            "draft_answer": "",
            "provider": "",
            "model": "",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_cost_usd": 0.0,
            "verification": None,
            "error_count": 0,
        }
        return self._execute_pipeline(state=initial_state, user=user, resume_from_step_index=0)

    def resume_run(self, run_id: str, user: UserInfo) -> ChatResponse:
        """Failure Recovery: resume a crashed run from its last committed SQLite checkpoint."""
        checkpoints = get_run_checkpoints(run_id)
        if not checkpoints:
            raise ValueError(f"No checkpoints found for run_id={run_id}")

        # Find the last successful checkpoint before the crash
        ok_cps = [cp for cp in checkpoints if cp["status"] == "ok"]
        if not ok_cps:
            raise ValueError(f"Run {run_id} has no successful checkpoint to resume from.")

        last_ok = ok_cps[-1]
        state = dict(last_ok["state"])
        # Clear simulated crash so the recovered execution completes cleanly
        state["simulate_crash_at_step"] = None
        state["recovered_from_step"] = last_ok["step_name"]

        record_audit(
            actor=user.username,
            role=user.role,
            action="harness.checkpoint_resume",
            resource=run_id,
            status="success",
            details={"resumed_after_step": last_ok["step_name"], "step_index": last_ok["step_index"]},
        )

        return self._execute_pipeline(
            state=state,
            user=user,
            resume_from_step_index=int(last_ok["step_index"]) + 1,
        )

    def _execute_pipeline(
        self,
        *,
        state: dict[str, Any],
        user: UserInfo,
        resume_from_step_index: int,
    ) -> ChatResponse:
        t_start = time.perf_counter()
        run_id = state["run_id"]
        session_id = state["session_id"]
        resume_id = state["resume_id"]
        resume = get_resume_summary(resume_id) or ensure_sample_resume_loaded(user.id)
        if not resume:
            raise ValueError("Target resume no longer exists. Please upload a resume first.")
        db = get_db()

        steps: list[StepSummary] = [
            StepSummary.model_validate(s) for s in state.get("steps_summary", [])
        ]
        if resume_from_step_index > 0:
            steps.append(
                StepSummary(
                    step_name="checkpoint_recovery",
                    status="recovered",
                    latency_ms=1.2,
                    details={
                        "resumed_after_step": state.get("recovered_from_step", ""),
                        "skipped_completed_steps": resume_from_step_index,
                    },
                )
            )

        with self._tracer.start_as_current_span("harness.resume_rag_run") as root_span:
            trace_id = f"{root_span.get_span_context().trace_id:032x}"
            root_span.set_attribute("run_id", run_id)
            root_span.set_attribute("session_id", session_id)
            root_span.set_attribute("resume_id", resume.id)
            root_span.set_attribute("user.role", user.role)
            root_span.set_attribute("recovered", resume_from_step_index > 0)

            try:
                # ------------------------------------------------------
                # STEP 1: Environment-level Input Guardrail
                # ------------------------------------------------------
                if resume_from_step_index <= 1:
                    t0 = time.perf_counter()
                    with self._tracer.start_as_current_span("step.input_guardrail") as sp:
                        in_report = scan_user_input(state["question"])
                        sp.set_attribute("guardrail.allowed", in_report.allowed)
                        sp.set_attribute("guardrail.risk_score", in_report.risk_score)
                        sp.set_attribute("guardrail.findings_count", len(in_report.findings))
                        ms = round((time.perf_counter() - t0) * 1000, 2)

                        if not in_report.allowed:
                            sp.set_status(Status(StatusCode.ERROR, "Blocked by input guardrail"))
                            steps.append(
                                StepSummary(
                                    step_name="input_guardrail",
                                    status="error",
                                    latency_ms=ms,
                                    details={
                                        "risk_score": in_report.risk_score,
                                        "rules": [f.rule_id for f in in_report.findings],
                                    },
                                )
                            )
                            record_audit(
                                actor=user.username,
                                role=user.role,
                                action="guardrail.input_blocked",
                                resource=resume.id,
                                status="blocked",
                                details={
                                    "run_id": run_id,
                                    "rules": [f.rule_id for f in in_report.findings],
                                    "risk_score": in_report.risk_score,
                                },
                            )
                            total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                            record_trace_summary(
                                trace_id=trace_id,
                                run_id=run_id,
                                session_id=session_id,
                                user_id=user.id,
                                task_type="resume_rag_qa",
                                status="blocked",
                                provider="guardrail",
                                model="deterministic-policy",
                                prompt_tokens=0,
                                completion_tokens=0,
                                compacted_tokens_saved=0,
                                total_latency_ms=total_ms,
                                total_cost_usd=0.0,
                                eval_score=1.0,
                                verification_passed=True,
                                error_count=0,
                            )
                            reasons = "; ".join(f"[{f.rule_id}] {f.message}" for f in in_report.findings)
                            return ChatResponse(
                                run_id=run_id,
                                trace_id=trace_id,
                                session_id=session_id,
                                resume_id=resume.id,
                                status="blocked",
                                answer=(
                                    "Request blocked by environment-enforced AI Safety Guardrails before reaching the LLM. "
                                    f"Findings: {reasons}"
                                ),
                                steps=steps,
                                provider="guardrail",
                                model="deterministic-policy",
                                total_latency_ms=total_ms,
                                guardrail_report=in_report,
                            )

                        state["question"] = in_report.sanitized_text
                        steps.append(
                            StepSummary(
                                step_name="input_guardrail",
                                status="ok",
                                latency_ms=ms,
                                details={"risk_score": in_report.risk_score, "findings": len(in_report.findings)},
                            )
                        )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="input_guardrail",
                            step_index=1,
                            status="ok",
                            state=state,
                        )

                # ------------------------------------------------------
                # STEP 2: Context Compaction & Summarization
                # ------------------------------------------------------
                if resume_from_step_index <= 2:
                    t0 = time.perf_counter()
                    with self._tracer.start_as_current_span("step.context_compaction") as sp:
                        if state.get("simulate_crash_at_step") == "context_compaction":
                            raise SimulatedCrashError("Simulated worker crash during context_compaction.")
                        compacted_summary, recent_msgs, saved = compact_session_history_if_needed(session_id)
                        state["compacted_summary"] = compacted_summary
                        state["recent_history"] = [
                            {"role": m["role"], "content": m["content"]} for m in recent_msgs
                        ]
                        state["compacted_tokens_saved"] = saved
                        ms = round((time.perf_counter() - t0) * 1000, 2)
                        sp.set_attribute("compaction.tokens_saved", saved)
                        sp.set_attribute("compaction.recent_messages", len(recent_msgs))
                        steps.append(
                            StepSummary(
                                step_name="context_compaction",
                                status="ok",
                                latency_ms=ms,
                                details={
                                    "tokens_saved": saved,
                                    "recent_turns_kept": len(recent_msgs) // 2,
                                    "has_compacted_memory": bool(compacted_summary),
                                },
                            )
                        )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="context_compaction",
                            step_index=2,
                            status="ok",
                            state=state,
                        )

                # ------------------------------------------------------
                # STEP 3: Progressive Disclosure & Hybrid Context Retrieval
                # ------------------------------------------------------
                if resume_from_step_index <= 3:
                    t0 = time.perf_counter()
                    with self._tracer.start_as_current_span("step.progressive_retrieval") as sp:
                        if state.get("simulate_crash_at_step") == "progressive_retrieval":
                            raise SimulatedCrashError("Simulated worker crash during progressive_retrieval.")
                        chunks, ctx_tokens, rmeta = retrieve_progressive_context(
                            resume_id=resume.id,
                            question=state["question"],
                            tier=1,
                        )
                        state["retrieved_chunks"] = [c.model_dump() for c in chunks]
                        state["context_tokens_used"] = ctx_tokens
                        state["context_tier"] = 1
                        ms = round((time.perf_counter() - t0) * 1000, 2)
                        sp.set_attribute("retrieval.tier", 1)
                        sp.set_attribute("retrieval.chunks_disclosed", len(chunks))
                        sp.set_attribute("retrieval.context_tokens", ctx_tokens)
                        steps.append(
                            StepSummary(
                                step_name="progressive_retrieval",
                                status="ok",
                                latency_ms=ms,
                                tokens_used=ctx_tokens,
                                details=rmeta,
                            )
                        )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="progressive_retrieval",
                            step_index=3,
                            status="ok",
                            state=state,
                        )

                chunks_objs = [ResumeChunk.model_validate(c) for c in state["retrieved_chunks"]]

                # ------------------------------------------------------
                # STEP 4: Isolated Sandbox Analytical Execution (when quantitative)
                # ------------------------------------------------------
                if resume_from_step_index <= 4:
                    t0 = time.perf_counter()
                    needs_analytics = bool(
                        state.get("use_sandbox_analytics", True)
                        and ANALYTICS_TRIGGER_RE.search(state["question"])
                    )
                    with self._tracer.start_as_current_span("step.sandbox_analytics") as sp:
                        sp.set_attribute("sandbox.triggered", needs_analytics)
                        if needs_analytics:
                            res_row = db.query_one("SELECT sanitized_text FROM resumes WHERE id = ?", (resume.id,))
                            sbx_res = self._sandbox.execute(
                                _build_sandbox_analytics_code(),
                                context_data={
                                    "resume_text": res_row["sanitized_text"] if res_row else "",
                                    "top_skills": resume.manifest.top_skills,
                                    "sections": [s.section for s in resume.manifest.sections],
                                },
                            )
                            state["sandbox_output"] = sbx_res.model_dump()
                            ms = round((time.perf_counter() - t0) * 1000, 2)
                            sp.set_attribute("sandbox.mode", sbx_res.mode)
                            sp.set_attribute("sandbox.success", sbx_res.success)
                            steps.append(
                                StepSummary(
                                    step_name="sandbox_analytics",
                                    status="ok" if sbx_res.success else "warning",
                                    latency_ms=ms,
                                    details={
                                        "mode": sbx_res.mode,
                                        "result": sbx_res.result,
                                        "isolation_checks": sbx_res.isolation_checks,
                                    },
                                )
                            )
                        else:
                            ms = round((time.perf_counter() - t0) * 1000, 2)
                            steps.append(
                                StepSummary(
                                    step_name="sandbox_analytics",
                                    status="ok",
                                    latency_ms=ms,
                                    details={"triggered": False, "reason": "qualitative_query"},
                                )
                            )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="sandbox_analytics",
                            step_index=4,
                            status="ok",
                            state=state,
                        )

                # ------------------------------------------------------
                # STEP 5: Prompt Engineering + Multi-Provider LLM Synthesis
                # ------------------------------------------------------
                if resume_from_step_index <= 5:
                    t0 = time.perf_counter()
                    with self._tracer.start_as_current_span("step.llm_synthesis") as sp:
                        if state.get("simulate_crash_at_step") == "llm_synthesis":
                            raise SimulatedCrashError(
                                "Simulated runtime crash at llm_synthesis! State checkpointed after step 4 (sandbox_analytics) — ready to resume."
                            )

                        manifest_text = format_manifest_text(resume.manifest)
                        recent_str = (
                            "\n".join(f"{m['role'].upper()}: {m['content'][:240]}" for m in state["recent_history"][-6:])
                            or "(none)"
                        )
                        sandbox_str = (
                            json.dumps(state["sandbox_output"]["result"], indent=2)
                            if state.get("sandbox_output") and state["sandbox_output"].get("success")
                            else "(not required for this query)"
                        )
                        prompt_ver, sys_prompt, usr_prompt = render_prompt(
                            "rag_profile_answer",
                            manifest_text=manifest_text,
                            compacted_memory=state.get("compacted_summary") or "(none yet)",
                            recent_history=recent_str,
                            tier=state["context_tier"],
                            context_blocks=format_isolated_context(chunks_objs),
                            sandbox_section=sandbox_str,
                            question=state["question"],
                        )
                        gen = self._llm.generate(
                            system_prompt=sys_prompt,
                            user_prompt=usr_prompt,
                            question=state["question"],
                            chunks=chunks_objs,
                            sandbox_output=state.get("sandbox_output"),
                            candidate_name=resume.candidate_name,
                        )
                        state["draft_answer"] = gen.text
                        state["provider"] = gen.provider
                        state["model"] = gen.model
                        state["prompt_tokens"] += gen.prompt_tokens
                        state["completion_tokens"] += gen.completion_tokens
                        state["total_cost_usd"] = round(state["total_cost_usd"] + gen.cost_usd, 6)
                        if gen.fallback_used:
                            state["error_count"] += 1

                        ms = round((time.perf_counter() - t0) * 1000, 2)
                        sp.set_attribute("llm.provider", gen.provider)
                        sp.set_attribute("llm.model", gen.model)
                        sp.set_attribute("prompt.version", prompt_ver)
                        sp.set_attribute("llm.prompt_tokens", gen.prompt_tokens)
                        sp.set_attribute("llm.completion_tokens", gen.completion_tokens)
                        steps.append(
                            StepSummary(
                                step_name="llm_synthesis",
                                status="warning" if gen.fallback_used else "ok",
                                latency_ms=ms,
                                tokens_used=gen.prompt_tokens + gen.completion_tokens,
                                details={
                                    "provider": gen.provider,
                                    "model": gen.model,
                                    "prompt_version": prompt_ver,
                                    "fallback_used": gen.fallback_used,
                                },
                            )
                        )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="llm_synthesis",
                            step_index=5,
                            status="ok",
                            state=state,
                        )

                # ------------------------------------------------------
                # STEP 6: Independent Work Verification (+ Tier-2 Self-Correction Loop)
                # ------------------------------------------------------
                if resume_from_step_index <= 6:
                    t0 = time.perf_counter()
                    with self._tracer.start_as_current_span("step.work_verification") as sp:
                        retries = 0
                        verification = verify_answer_against_context(
                            answer=state["draft_answer"],
                            chunks=chunks_objs,
                            sandbox_output=state.get("sandbox_output"),
                            retries_used=0,
                        )

                        while not verification.passed and retries < self._settings.max_verification_retries:
                            retries += 1
                            # Progressive Disclosure escalation to Tier 2 on demand!
                            expanded_chunks, ctx_tokens, _ = retrieve_progressive_context(
                                resume_id=resume.id,
                                question=state["question"],
                                tier=2,
                            )
                            chunks_objs = expanded_chunks
                            state["retrieved_chunks"] = [c.model_dump() for c in chunks_objs]
                            state["context_tokens_used"] = ctx_tokens
                            state["context_tier"] = 2

                            _, r_sys, r_usr = render_prompt(
                                "verification_retry",
                                question=state["question"],
                                previous_draft=state["draft_answer"],
                                issues=verification.notes,
                                tier=2,
                                context_blocks=format_isolated_context(chunks_objs),
                            )
                            retry_gen = self._llm.generate(
                                system_prompt=r_sys,
                                user_prompt=r_usr,
                                question=state["question"],
                                chunks=chunks_objs,
                                sandbox_output=state.get("sandbox_output"),
                                candidate_name=resume.candidate_name,
                            )
                            state["draft_answer"] = retry_gen.text
                            state["prompt_tokens"] += retry_gen.prompt_tokens
                            state["completion_tokens"] += retry_gen.completion_tokens
                            state["total_cost_usd"] = round(state["total_cost_usd"] + retry_gen.cost_usd, 6)

                            verification = verify_answer_against_context(
                                answer=state["draft_answer"],
                                chunks=chunks_objs,
                                sandbox_output=state.get("sandbox_output"),
                                retries_used=retries,
                            )

                        state["verification"] = verification.model_dump()
                        ms = round((time.perf_counter() - t0) * 1000, 2)
                        sp.set_attribute("verification.passed", verification.passed)
                        sp.set_attribute("verification.score", verification.overall_score)
                        sp.set_attribute("verification.retries", retries)
                        steps.append(
                            StepSummary(
                                step_name="work_verification",
                                status="ok" if verification.passed else "warning",
                                latency_ms=ms,
                                details={
                                    "passed": verification.passed,
                                    "overall_score": verification.overall_score,
                                    "grounding_score": verification.grounding_score,
                                    "citation_accuracy": verification.citation_accuracy,
                                    "numeric_consistency": verification.numeric_consistency,
                                    "retries_used": retries,
                                },
                            )
                        )
                        state["steps_summary"] = [s.model_dump() for s in steps]
                        _save_checkpoint(
                            run_id=run_id,
                            session_id=session_id,
                            user_id=user.id,
                            step_name="work_verification",
                            step_index=6,
                            status="ok",
                            state=state,
                        )

                # ------------------------------------------------------
                # STEP 7: Output Guardrail, Secret Redaction & Clean Formatting
                # ------------------------------------------------------
                t0 = time.perf_counter()
                with self._tracer.start_as_current_span("step.output_guardrail") as sp:
                    out_report = scan_and_redact_output(state["draft_answer"])
                    raw_checked = out_report.sanitized_text
                    # Capture any internal chunk refs before stripping them from visible prose
                    explicit_cited_ids = list(dict.fromkeys(CITATION_RE.findall(raw_checked)))
                    # Guarantee clean prose with zero [chk_XX] markers shown to the user
                    final_answer = INLINE_CHUNK_TAG_RE.sub("", raw_checked)
                    final_answer = re.sub(r"[ \t]+([.,;:!?])", r"\1", final_answer)
                    final_answer = re.sub(r"\n{3,}", "\n\n", final_answer).strip()

                    ms = round((time.perf_counter() - t0) * 1000, 2)
                    sp.set_attribute("guardrail.output_findings", len(out_report.findings))
                    steps.append(
                        StepSummary(
                            step_name="output_guardrail",
                            status="warning" if out_report.findings else "ok",
                            latency_ms=ms,
                            details={
                                "redactions": len(out_report.findings),
                                "risk_score": out_report.risk_score,
                            },
                        )
                    )

                # Build structured source citations cleanly by automatic answer-to-chunk attribution
                chunk_lookup = {c.id: c for c in chunks_objs}
                answer_tokens = {t.lower() for t in TOKEN_RE.findall(final_answer) if len(t) > 3}
                scored_cites: list[tuple[float, ResumeChunk]] = []
                for ch in chunks_objs:
                    ch_tokens = {t.lower() for t in TOKEN_RE.findall(f"{ch.title} {ch.content}") if len(t) > 3}
                    overlap_ratio = len(answer_tokens & ch_tokens) / max(1, min(len(answer_tokens), 40))
                    explicit_bonus = 0.5 if ch.id in explicit_cited_ids else 0.0
                    attr_score = overlap_ratio + explicit_bonus + (ch.score * 0.25)
                    if overlap_ratio >= 0.08 or ch.id in explicit_cited_ids:
                        scored_cites.append((attr_score, ch))
                scored_cites.sort(key=lambda x: x[0], reverse=True)

                citations: list[Citation] = [
                    Citation(
                        chunk_id=ch.id,
                        section=ch.section,
                        title=ch.title,
                        excerpt=ch.content[:220],
                        relevance_score=ch.score,
                    )
                    for _, ch in scored_cites[:4]
                ]
                if not citations and chunks_objs:
                    top = chunks_objs[0]
                    citations.append(
                        Citation(
                            chunk_id=top.id,
                            section=top.section,
                            title=top.title,
                            excerpt=top.content[:220],
                            relevance_score=top.score,
                        )
                    )

                verification_obj = VerificationDetail.model_validate(state["verification"])
                total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                total_tokens = state["prompt_tokens"] + state["completion_tokens"]

                # Persist user & assistant messages to session history
                now = utc_now_iso()
                with db.session() as conn:
                    if resume_from_step_index == 0:
                        conn.execute(
                            """
                            INSERT INTO messages (id, session_id, role, content, citations_json, trace_id, run_id, metadata_json, is_compacted, created_at)
                            VALUES (?, ?, 'user', ?, '[]', ?, ?, '{}', 0, ?)
                            """,
                            (f"msg_{uuid.uuid4().hex[:10]}", session_id, state["question"], trace_id, run_id, now),
                        )
                    conn.execute(
                        """
                        INSERT INTO messages (id, session_id, role, content, citations_json, trace_id, run_id, metadata_json, is_compacted, created_at)
                        VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (
                            f"msg_{uuid.uuid4().hex[:10]}",
                            session_id,
                            final_answer,
                            dumps_json([c.model_dump() for c in citations]),
                            trace_id,
                            run_id,
                            dumps_json(
                                {
                                    "verification": verification_obj.model_dump(),
                                    "provider": state["provider"],
                                    "model": state["model"],
                                }
                            ),
                            utc_now_iso(),
                        ),
                    )

                _save_checkpoint(
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user.id,
                    step_name="completed",
                    step_index=7,
                    status="completed",
                    state=state,
                )

                # Export to Langfuse if configured
                langfuse_url = self._langfuse.export_trace(
                    trace_id=trace_id,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user.id,
                    question=state["question"],
                    answer=final_answer,
                    model=state["model"],
                    prompt_tokens=state["prompt_tokens"],
                    completion_tokens=state["completion_tokens"],
                    total_cost_usd=state["total_cost_usd"],
                    eval_score=verification_obj.overall_score,
                    steps=[s.model_dump() for s in steps],
                )

                record_trace_summary(
                    trace_id=trace_id,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user.id,
                    task_type="resume_rag_qa",
                    status="completed",
                    provider=state["provider"],
                    model=state["model"],
                    prompt_tokens=state["prompt_tokens"],
                    completion_tokens=state["completion_tokens"],
                    compacted_tokens_saved=state["compacted_tokens_saved"],
                    total_latency_ms=total_ms,
                    total_cost_usd=state["total_cost_usd"],
                    eval_score=verification_obj.overall_score,
                    verification_passed=verification_obj.passed,
                    error_count=state["error_count"],
                    langfuse_trace_url=langfuse_url,
                )

                record_audit(
                    actor=user.username,
                    role=user.role,
                    action="harness.chat_completed",
                    resource=resume.id,
                    status="success",
                    details={
                        "run_id": run_id,
                        "trace_id": trace_id,
                        "tokens": total_tokens,
                        "eval_score": verification_obj.overall_score,
                        "recovered": resume_from_step_index > 0,
                    },
                )

                root_span.set_attribute("tokens.total", total_tokens)
                root_span.set_attribute("eval.score", verification_obj.overall_score)
                root_span.set_attribute("cost.usd", state["total_cost_usd"])

                return ChatResponse(
                    run_id=run_id,
                    trace_id=trace_id,
                    session_id=session_id,
                    resume_id=resume.id,
                    status="completed",
                    answer=final_answer,
                    citations=citations,
                    verification=verification_obj,
                    steps=steps,
                    provider=state["provider"],
                    model=state["model"],
                    prompt_tokens=state["prompt_tokens"],
                    completion_tokens=state["completion_tokens"],
                    total_tokens=total_tokens,
                    compacted_tokens_saved=state["compacted_tokens_saved"],
                    context_disclosure_tier=state["context_tier"],
                    context_tokens_used=state["context_tokens_used"],
                    context_budget_tokens=self._settings.max_context_tokens,
                    total_latency_ms=total_ms,
                    total_cost_usd=state["total_cost_usd"],
                    guardrail_report=out_report,
                    checkpoint_resumable=False,
                    sandbox_output=state.get("sandbox_output"),
                )

            except SimulatedCrashError as exc:
                root_span.set_status(Status(StatusCode.ERROR, str(exc)))
                failed_step = state.get("simulate_crash_at_step") or "unknown"
                steps.append(
                    StepSummary(
                        step_name=failed_step,
                        status="error",
                        latency_ms=0.5,
                        details={"error": str(exc), "checkpoint_preserved": True},
                    )
                )
                _save_checkpoint(
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user.id,
                    step_name=failed_step,
                    step_index=99,
                    status="crashed",
                    state=state,
                    error=str(exc),
                )
                total_ms = round((time.perf_counter() - t_start) * 1000, 2)
                record_trace_summary(
                    trace_id=trace_id,
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user.id,
                    task_type="resume_rag_qa",
                    status="crashed_checkpointed",
                    provider="harness",
                    model="checkpoint-manager",
                    prompt_tokens=state["prompt_tokens"],
                    completion_tokens=state["completion_tokens"],
                    compacted_tokens_saved=state["compacted_tokens_saved"],
                    total_latency_ms=total_ms,
                    total_cost_usd=state["total_cost_usd"],
                    eval_score=0.0,
                    verification_passed=False,
                    error_count=state["error_count"] + 1,
                )
                record_audit(
                    actor=user.username,
                    role=user.role,
                    action="harness.crash_checkpointed",
                    resource=run_id,
                    status="warning",
                    details={"failed_step": failed_step, "resumable": True},
                )
                return ChatResponse(
                    run_id=run_id,
                    trace_id=trace_id,
                    session_id=session_id,
                    resume_id=resume.id,
                    status="crashed_checkpointed",
                    answer=(
                        f"Runtime crash simulated at `{failed_step}`. "
                        f"State was safely checkpointed to SQLite for run `{run_id}`. "
                        "Click **Resume from Checkpoint** to recover without losing completed work!"
                    ),
                    steps=steps,
                    provider="harness",
                    model="checkpoint-manager",
                    total_latency_ms=total_ms,
                    context_disclosure_tier=state["context_tier"],
                    context_tokens_used=state["context_tokens_used"],
                    context_budget_tokens=self._settings.max_context_tokens,
                    checkpoint_resumable=True,
                    sandbox_output=state.get("sandbox_output"),
                )


_harness: ResumeAgentHarness | None = None


def get_agent_harness() -> ResumeAgentHarness:
    global _harness
    if _harness is None:
        _harness = ResumeAgentHarness()
    return _harness
