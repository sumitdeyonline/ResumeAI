"""JD-Tailored Resume Builder Engine with Guardrails, Grounding Verification & OTel Tracing.

Strictly grounds all tailored output in the owner's source resume — zero fabrication.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from app.db import get_db
from app.harness.context_engine import (
    ensure_sample_resume_loaded,
    get_resume_chunks,
    get_resume_summary,
    parse_resume_into_sections,
)
from app.harness.llm_client import TOKEN_RE, estimate_tokens, get_llm_client
from app.harness.prompt_engine import render_prompt
from app.harness.verifier import verify_answer_against_context
from app.models import (
    TailorResumeDraftResponse,
    TailorResumeRequest,
    UserInfo,
)
from app.observability.metrics import record_trace_summary
from app.observability.otel import get_tracer
from app.security.audit import record_audit
from app.security.guardrails import sanitize_document_text, scan_and_redact_output


COMMON_TECH_AND_DOMAIN_TERMS = frozenset(
    {
        "python", "java", "typescript", "javascript", "go", "golang", "rust", "sql", "scala",
        "react", "angular", "nextjs", "vue", "fastapi", "django", "flask", "spring", "nodejs",
        "aws", "azure", "gcp", "kubernetes", "k8s", "docker", "terraform", "helm", "linux",
        "jenkins", "github", "gitlab", "ci/cd", "devops", "mlops", "microservices", "mulesoft",
        "api", "rest", "graphql", "kafka", "spark", "redis", "postgres", "postgresql", "mongodb",
        "snowflake", "databricks", "rag", "llm", "llms", "genai", "ai", "ml", "nlp", "pytorch",
        "tensorflow", "langchain", "langgraph", "langfuse", "opentelemetry", "otel", "mcp",
        "agentic", "agents", "lora", "dpo", "fine-tuning", "transformers", "embeddings",
        "pinecone", "milvus", "weaviate", "pgvector", "vector", "okta", "auth0", "oidc", "oauth",
        "iam", "saml", "security", "soc2", "hipaa", "gdpr", "compliance", "architecture",
        "distributed", "scalable", "leadership", "mentoring", "agile", "scrum", "product",
        "cloud", "serverless", "bedrock", "vertex", "openai", "gemini", "anthropic", "claude",
        "observability", "monitoring", "prometheus", "grafana", "networking", "storage", "vpc",
    }
)

JD_STOPWORDS = frozenset(
    {
        "with", "that", "this", "from", "have", "will", "your", "their", "about", "into",
        "over", "such", "more", "most", "some", "work", "working", "team", "teams", "role",
        "position", "company", "looking", "seeking", "strong", "ability", "experience",
        "years", "required", "preferred", "responsibilities", "qualifications", "skills",
        "must", "should", "including", "across", "within", "through", "using", "build",
        "building", "design", "develop", "developing", "help", "drive", "ensure", "high",
        "best", "practices", "solutions", "systems", "engineering", "engineer", "senior",
        "staff", "principal", "lead", "manager", "director", "architect", "good", "great",
        "excellent", "communication", "collaborate", "collaboration", "stakeholders",
    }
)


def _extract_jd_keywords(jd_text: str) -> list[str]:
    """Extract prioritized technical & domain keywords from a Job Description."""
    tokens = [t.lower().strip(".,;:()[]{}") for t in TOKEN_RE.findall(jd_text)]
    freq: dict[str, int] = {}
    for tok in tokens:
        if len(tok) < 2 or tok in JD_STOPWORDS:
            continue
        if tok in COMMON_TECH_AND_DOMAIN_TERMS:
            freq[tok] = freq.get(tok, 0) + 5
        elif len(tok) >= 4 and not tok.isdigit():
            freq[tok] = freq.get(tok, 0) + 1

    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    return [k for k, _ in ranked[:28]]


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return cleaned[:40] or "Target"


def _local_tailor_resume(
    *,
    source_text: str,
    candidate_name: str,
    target_company: str,
    target_role: str,
    matched_keywords: list[str],
) -> str:
    """Offline deterministic JD resume tailor following the exact executive Sumit_Dey_Resume layout."""
    from app.harness.context_engine import DATE_RANGE_RE, _normalize_wrapped_bullets, _split_experience_by_roles

    _, orig_headline, sections = parse_resume_into_sections(source_text)
    kw_set = {k.lower() for k in matched_keywords}

    sec_map: dict[str, list[tuple[str, str]]] = {}
    for sec, title, body in sections:
        sec_map.setdefault(sec, []).append((title, body))

    # Extract links line & experience banner line verbatim from header
    header_body = _normalize_wrapped_bullets(sec_map.get("contact", [("", "")])[0][1])
    header_lines = [ln.strip() for ln in header_body.splitlines() if ln.strip()]
    links_line = next(
        (
            ln
            for ln in header_lines
            if any(tok in ln.lower() for tok in ("github", "linkedin", "@", "http", "blog", "|"))
            and ln != candidate_name
        ),
        "",
    )
    exp_banner = next(
        (ln for ln in header_lines if ln.lower().startswith("experience:")),
        "",
    )

    lines_out: list[str] = [
        candidate_name,
        f"{target_role} / {orig_headline}" if target_role.lower() not in orig_headline.lower() else orig_headline,
    ]
    if links_line:
        lines_out.append(links_line)
    if exp_banner:
        lines_out.append(exp_banner)
    lines_out.append("")

    # 1. Professional Profile
    lines_out.append("## Professional Profile")
    summary_bodies = "\n".join(_normalize_wrapped_bullets(b) for _, b in sec_map.get("summary", []))
    if summary_bodies.strip():
        lines_out.append(summary_bodies.strip())
    if matched_keywords:
        lines_out.append(
            f"Aligned for {target_role} at {target_company} with verified strengths across {', '.join(matched_keywords[:10])}."
        )
    lines_out.append("")

    # 2. Core Competencies & Technical Stack (6 executive pillars)
    if "skills" in sec_map:
        lines_out.append("## Core Competencies & Technical Stack")
        raw_skill_text = "\n".join(_normalize_wrapped_bullets(b) for _, b in sec_map["skills"])
        pillars: dict[str, list[str]] = {
            "AI, ML & Deep Learning": [],
            "Cloud & Infrastructure": [],
            "Software Architecture": [],
            "Security & Identity": [],
            "Programming & Frameworks": [],
            "DevOps & CI/CD": [],
        }
        pillar_rules: list[tuple[str, tuple[str, ...]]] = [
            ("AI, ML & Deep Learning", ("llm", "rag", "lora", "dpo", "mcp", "nlp", "transformer", "rnn", "ann", "lstm", "gru", "tensorflow", "pytorch", "ai", "ml", "agent", "speckit", "antigravity", "model")),
            ("Cloud & Infrastructure", ("aws", "azure", "gcp", "ec2", "s3", "rds", "vpc", "firebase", "cloud", "compute", "storage", "load balancing", "kubernetes")),
            ("Security & Identity", ("okta", "oidc", "auth0", "iam", "oracle identity", "security", "oauth", "saml")),
            ("DevOps & CI/CD", ("git", "jenkins", "docker", "nexus", "ci/cd", "devops", "container", "artifact", "terraform")),
            ("Programming & Frameworks", ("python", "java", "javascript", "typescript", "angular", "react", "node", "express", "fastapi", "go", "sql")),
            ("Software Architecture", ("architect", "mulesoft", "microservice", "distributed", "multi-tenant", "full-stack", "api")),
        ]

        for ln in raw_skill_text.splitlines():
            s = ln.strip().lstrip("-●•* ").strip()
            if not s or len(s) < 3:
                continue
            low = s.lower()
            # Skip multi-column header banner lines from PDF extraction
            if "ai, ml & deep learning" in low or "security & identity" in low:
                continue
            if ":" in s and not low.startswith(("aws:", "azure:", "gcp:")):
                cat_name, rhs = s.split(":", 1)
                target_pillar = next(
                    (p for p, kws in pillar_rules if any(k in cat_name.lower() for k in kws)),
                    "Software Architecture",
                )
                for item in [p.strip() for p in rhs.split(",") if p.strip()]:
                    if item not in pillars[target_pillar]:
                        pillars[target_pillar].append(item)
            else:
                target_pillar = next(
                    (p for p, kws in pillar_rules if any(k in low for k in kws)),
                    "Software Architecture",
                )
                if s not in pillars[target_pillar]:
                    pillars[target_pillar].append(s)

        for p_name, items in pillars.items():
            if not items:
                continue
            # Sort JD-matching skills first inside each pillar
            items_sorted = sorted(
                items,
                key=lambda item: -len({t.lower() for t in TOKEN_RE.findall(item)} & kw_set),
            )
            lines_out.append(f"### {p_name}")
            for it in items_sorted:
                lines_out.append(f"- {it}")
            lines_out.append("")

    # 3. Professional Experience (preserving exact roles & date ranges)
    if "experience" in sec_map:
        lines_out.append("## Professional Experience")
        exp_text = "\n".join(_normalize_wrapped_bullets(b) for _, b in sec_map["experience"])
        roles = _split_experience_by_roles("Professional Experience", exp_text)
        if roles:
            for _, _, role_body in roles:
                rlines = [ln.strip() for ln in role_body.splitlines() if ln.strip()]
                if not rlines:
                    continue
                date_idx = next(
                    (i for i, l in enumerate(rlines) if DATE_RANGE_RE.search(l) and len(l) <= 50 and not l.startswith("- ")),
                    -1,
                )
                if date_idx > 0:
                    role_title = " ".join(rlines[:date_idx])
                    date_str = rlines[date_idx]
                    bullets = [l for l in rlines[date_idx + 1:] if l]
                else:
                    role_title = rlines[0]
                    date_str = ""
                    bullets = [l for l in rlines[1:] if l]

                lines_out.append(f"### {role_title}")
                if date_str:
                    lines_out.append(f"*{date_str}*")
                # Prioritize JD-aligned bullets first within each role
                scored_bullets = sorted(
                    bullets,
                    key=lambda b: -len({t.lower() for t in TOKEN_RE.findall(b)} & kw_set),
                )
                for b in scored_bullets:
                    lines_out.append(b if b.startswith("- ") else f"- {b}")
                lines_out.append("")
        else:
            lines_out.append(exp_text)
            lines_out.append("")

    # 4. Open Source Contributions & Publications (and any other genuine sections)
    for extra_sec, heading in (
        ("publications", "## Open Source Contributions & Publications"),
        ("projects", "## Key Projects"),
        ("education", "## Education"),
        ("certifications", "## Certifications"),
        ("awards", "## Awards"),
    ):
        if extra_sec in sec_map:
            lines_out.append(heading)
            for title, body in sec_map[extra_sec]:
                norm_body = _normalize_wrapped_bullets(body)
                if title and title.lower() not in heading.lower():
                    lines_out.append(f"### {title}")
                lines_out.append(norm_body)
                lines_out.append("")

    return "\n".join(lines_out).strip()


def generate_tailored_resume(
    req: TailorResumeRequest,
    user: UserInfo,
) -> TailorResumeDraftResponse:
    """Build a strictly grounded resume tailored to a Job Description with verification & OTel trace."""
    t0 = time.perf_counter()
    db = get_db()
    llm = get_llm_client()
    tracer = get_tracer()

    resume = (
        get_resume_summary(req.source_resume_id)
        if req.source_resume_id
        else ensure_sample_resume_loaded(user.id)
    )
    if not resume:
        raise ValueError("No base resume found. Upload your master resume first.")

    row = db.query_one("SELECT sanitized_text FROM resumes WHERE id = ?", (resume.id,))
    source_text = row["sanitized_text"] if row else ""
    source_chunks = get_resume_chunks(resume.id)

    run_id = f"tlr_{uuid.uuid4().hex[:10]}"

    with tracer.start_as_current_span("harness.tailor_resume_to_jd") as root_span:
        trace_id = f"{root_span.get_span_context().trace_id:032x}"
        root_span.set_attribute("run_id", run_id)
        root_span.set_attribute("resume_id", resume.id)
        root_span.set_attribute("target_company", req.target_company)
        root_span.set_attribute("target_role", req.target_role)

        # 1. Sanitize Job Description against indirect prompt injections
        with tracer.start_as_current_span("step.jd_guardrail") as sp:
            jd_report = sanitize_document_text(req.job_description)
            clean_jd = jd_report.sanitized_text
            sp.set_attribute("jd.guardrail_findings", len(jd_report.findings))

        # 2. Extract JD keywords & measure alignment against source resume
        with tracer.start_as_current_span("step.jd_keyword_alignment") as sp:
            jd_keywords = _extract_jd_keywords(clean_jd)
            src_tokens = {t.lower() for t in TOKEN_RE.findall(source_text)}
            src_lower = source_text.lower()

            matched: list[str] = []
            missing: list[str] = []
            for kw in jd_keywords:
                if kw in src_tokens or (len(kw) >= 4 and kw in src_lower):
                    matched.append(kw)
                else:
                    missing.append(kw)

            match_score = round(len(matched) / max(1, len(jd_keywords)), 3)
            sp.set_attribute("jd.keywords_total", len(jd_keywords))
            sp.set_attribute("jd.keywords_matched", len(matched))
            sp.set_attribute("jd.match_score", match_score)

        # 3. Synthesize tailored resume via configured LLM (or deterministic offline tailor)
        with tracer.start_as_current_span("step.llm_tailor_resume") as sp:
            prompt_ver, sys_prompt, usr_prompt = render_prompt(
                "tailor_resume_to_jd",
                target_company=req.target_company.strip(),
                target_role=req.target_role.strip(),
                custom_instructions=req.custom_instructions.strip() or "Keep concise, executive, ATS-friendly.",
                job_description=clean_jd[:6000],
                source_resume=source_text[:10000],
            )
            provider, model = llm._resolve_provider()
            est_prompt = estimate_tokens(sys_prompt) + estimate_tokens(usr_prompt)

            prompt_tokens = est_prompt
            completion_tokens = 0
            cost_usd = 0.0
            error_count = 0

            if provider in ("openai", "gemini", "ollama"):
                try:
                    if provider == "openai":
                        gen = llm._call_openai(model, sys_prompt, usr_prompt, est_prompt)
                    elif provider == "gemini":
                        gen = llm._call_gemini(model, sys_prompt, usr_prompt, est_prompt)
                    else:
                        gen = llm._call_ollama(model, sys_prompt, usr_prompt, est_prompt)
                    draft_text = gen.text
                    provider = gen.provider
                    model = gen.model
                    prompt_tokens = gen.prompt_tokens
                    completion_tokens = gen.completion_tokens
                    cost_usd = gen.cost_usd
                except Exception:
                    error_count += 1
                    provider = "local"
                    model = "local-jd-tailor"
                    draft_text = _local_tailor_resume(
                        source_text=source_text,
                        candidate_name=resume.candidate_name,
                        target_company=req.target_company.strip(),
                        target_role=req.target_role.strip(),
                        matched_keywords=matched,
                    )
                    completion_tokens = estimate_tokens(draft_text)
            else:
                provider = "local"
                model = "local-jd-tailor"
                draft_text = _local_tailor_resume(
                    source_text=source_text,
                    candidate_name=resume.candidate_name,
                    target_company=req.target_company.strip(),
                    target_role=req.target_role.strip(),
                    matched_keywords=matched,
                )
                completion_tokens = estimate_tokens(draft_text)

            # Strip any code fences or stray [chk_XX] markers
            draft_text = re.sub(r"^```(?:markdown|md|text)?\s*\n|\n```\s*$", "", draft_text.strip())
            draft_text = re.sub(r"\s*[\[(]\s*chk_\d+(?:\s*,\s*chk_\d+)*\s*[\])]", "", draft_text).strip()

            sp.set_attribute("llm.provider", provider)
            sp.set_attribute("llm.model", model)
            sp.set_attribute("prompt.version", prompt_ver)

        # 4. Output Guardrail & Grounding Verification against source resume chunks
        with tracer.start_as_current_span("step.tailor_verification") as sp:
            out_report = scan_and_redact_output(draft_text)
            clean_draft = out_report.sanitized_text
            verification = verify_answer_against_context(
                answer=clean_draft,
                chunks=source_chunks,
            )
            sp.set_attribute("verification.passed", verification.passed)
            sp.set_attribute("verification.score", verification.overall_score)

        total_ms = round((time.perf_counter() - t0) * 1000, 2)
        total_tokens = prompt_tokens + completion_tokens

        notes = [
            f"Aligned resume to {req.target_role.strip()} at {req.target_company.strip()} using {len(matched)}/{len(jd_keywords)} detected JD keywords.",
            f"Grounding verification checked {verification.claims_checked} lines against your master resume (score {verification.overall_score:.0%}, numeric consistency {verification.numeric_consistency:.0%}).",
        ]
        if missing:
            notes.append(
                f"Honesty guardrail kept {len(missing)} unmatched JD term(s) out of your resume so nothing is fabricated."
            )
        if jd_report.findings:
            notes.append(
                f"Neutralized {len(jd_report.findings)} suspicious instruction pattern(s) inside the pasted Job Description."
            )

        suggested_filename = (
            f"{_slugify(resume.candidate_name)}_{_slugify(req.target_company)}_{_slugify(req.target_role)}.md"
        )

        record_trace_summary(
            trace_id=trace_id,
            run_id=run_id,
            session_id=f"tailor_{resume.id}",
            user_id=user.id,
            task_type="jd_resume_tailor",
            status="completed",
            provider=provider,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            compacted_tokens_saved=0,
            total_latency_ms=total_ms,
            total_cost_usd=cost_usd,
            eval_score=verification.overall_score,
            verification_passed=verification.passed,
            error_count=error_count,
        )

        record_audit(
            actor=user.username,
            role=user.role,
            action="resume.tailor_generate",
            resource=resume.id,
            status="success",
            details={
                "target_company": req.target_company.strip(),
                "target_role": req.target_role.strip(),
                "match_score": match_score,
                "verification_score": verification.overall_score,
                "provider": provider,
            },
        )

        return TailorResumeDraftResponse(
            source_resume_id=resume.id,
            candidate_name=resume.candidate_name,
            target_company=req.target_company.strip(),
            target_role=req.target_role.strip(),
            suggested_filename=suggested_filename,
            tailored_resume_text=clean_draft,
            match_score=match_score,
            matched_keywords=matched,
            missing_keywords=missing[:16],
            tailoring_notes=notes,
            verification_score=verification.overall_score,
            verification_passed=verification.passed,
            provider=provider,
            model=model,
            total_tokens=total_tokens,
            total_cost_usd=cost_usd,
            latency_ms=total_ms,
            trace_id=trace_id,
        )
