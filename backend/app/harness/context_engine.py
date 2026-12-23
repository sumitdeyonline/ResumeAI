"""Layer 2: Context Engineering — Resume Parsing, Progressive Disclosure, Context Isolation & Compaction.

Answers: 'What information should we provide?'
"""

from __future__ import annotations

import io
import json
import math
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.config import get_settings
from app.db import dumps_json, get_db, utc_now_iso
from app.harness.llm_client import TOKEN_RE, cosine_similarity, estimate_tokens, get_llm_client
from app.models import (
    GuardrailReport,
    ResumeChunk,
    ResumeManifest,
    ResumeSummaryResponse,
    SectionIndexEntry,
)
from app.security.guardrails import sanitize_document_text


SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": (
        "summary",
        "professional summary",
        "executive summary",
        "career summary",
        "profile",
        "professional profile",
        "objective",
        "about me",
        "overview",
        "career overview",
    ),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "career experience",
        "relevant experience",
        "employment",
        "employment history",
        "career history",
        "work history",
    ),
    "skills": (
        "skills",
        "technical skills",
        "core competencies",
        "core competencies & technical stack",
        "core competencies and technical stack",
        "technical stack",
        "technical expertise",
        "technologies",
        "tech stack",
        "tools & technologies",
        "skills & technologies",
    ),
    "projects": (
        "projects",
        "selected projects",
        "key projects",
        "open source",
        "open source projects",
        "personal projects",
    ),
    "education": (
        "education",
        "academic background",
        "qualifications",
        "degrees",
        "education & training",
    ),
    "certifications": (
        "certifications",
        "licenses",
        "licenses & certifications",
        "credentials",
        "certifications & licenses",
    ),
    "publications": (
        "publications",
        "open source contributions & publications",
        "open source contributions and publications",
        "open source & publications",
        "research",
        "papers",
        "patents",
        "blogs & articles",
        "technical blogs",
    ),
    "awards": ("awards", "honors", "achievements", "recognition", "publications & awards"),
}

INTENT_SECTION_BOOST: dict[str, tuple[str, ...]] = {
    "experience": (
        "experience", "work", "role", "company", "job", "career", "years",
        "led", "managed", "tenure", "employer", "ross", "symantec", "netapp", "director", "leader",
    ),
    "skills": (
        "skill", "stack", "competenc", "language", "framework", "tool", "python", "java",
        "react", "aws", "azure", "gcp", "kubernetes", "docker", "database", "ml", "ai",
        "security", "identity", "okta", "devops", "ci/cd", "cloud", "llm", "mcp", "lora",
    ),
    "projects": ("project", "built", "architecture", "system", "open source", "rag", "agent", "platform", "app", "github", "repo"),
    "education": ("education", "degree", "university", "college", "gpa", "bachelor", "master", "phd", "graduated"),
    "certifications": ("certif", "aws certified", "cka", "license", "credential"),
    "summary": ("who", "overview", "summary", "profile", "introduce", "elevator", "pitch", "headline", "executive summary", "background"),
    "publications": ("paper", "publication", "patent", "research", "blog", "article", "open source", "github", "repositories"),
    "awards": ("award", "honor", "achievement", "prize"),
}

MONTH_TOKEN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)

MONTH_MAP: dict[str, int] = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

# Matches:
#   "September 2013 - Present", "July 2012 - September 2013",
#   "1998 - August 2009", "01/2001 - 05/2010", "2015 – 2020", "May 2000 to Current"
DATE_RANGE_RE = re.compile(
    rf"(?P<sm>{MONTH_TOKEN}|\d{{1,2}})?[\.,/\s]*(?P<sy>(?:19|20)\d{{2}})\s*"
    rf"(?:[-–—]+|\bto\b)\s*"
    rf"(?:(?P<pres>present|current|now)\b|(?:(?P<em>{MONTH_TOKEN}|\d{{1,2}})[\.,/\s]*)?(?P<ey>(?:19|20)\d{{2}})\b)",
    re.IGNORECASE,
)

EXPLICIT_YEARS_RE = re.compile(
    r"(?:(?:experience\s*[:\-–—]\s*|over\s+|more\s+than\s+|with\s+)?(?P<y1>\d{1,2})\+?\s*years?(?:\s+of)?\s+(?:extensive\s+|total\s+|relevant\s+|professional\s+|hands-on\s+|enterprise\s+)?(?:experience|in\s+|leadership|track))|"
    r"(?:experience\s*[:\-–—]\s*(?P<y2>\d{1,2})\+?\s*years?)",
    re.IGNORECASE,
)


SAMPLE_RESUME_TEXT = """ALEX RIVERA
Principal AI Systems & Full-Stack Platform Engineer
San Francisco, CA | alex.rivera@example.com | github.com/alexrivera-ai | linkedin.com/in/alexrivera

PROFESSIONAL SUMMARY
Principal AI Systems Engineer with 9+ years of experience building production LLM agent platforms, retrieval-augmented generation (RAG) pipelines, and React/TypeScript developer consoles. Deep expertise in Prompt, Context, and Harness Engineering, container sandboxing, OpenTelemetry observability, and enterprise AI safety guardrails.

TECHNICAL SKILLS
Languages: Python, TypeScript, JavaScript, Go, SQL, Bash
AI & Agent Frameworks: LangGraph, OpenAI API, Google Gemini API, RAG Hybrid Retrieval (BM25 + Dense Embeddings), Context Compaction, LLM-as-a-Judge Evaluation
Frontend & APIs: React 18, Vite, Tailwind CSS, FastAPI, GraphQL, WebSockets
Infrastructure & Security: Docker, Kubernetes, MicroVMs (Firecracker), Linux seccomp/cgroups, OpenTelemetry, Langfuse, Prometheus, PostgreSQL, SQLite, Redis, AWS (EKS, Bedrock, KMS)

WORK EXPERIENCE

Staff AI Platform Engineer — NexusCloud AI (2022 - Present)
- Architected a multi-tenant Autonomous Agent Harness processing 1.8M daily RAG workflows with 99.94% reliability and SQLite/Postgres step-level checkpoint recovery.
- Designed Progressive Disclosure & Context Compaction pipelines reducing average LLM prompt token consumption by 47% and cutting p95 latency from 4.2s to 1.6s.
- Built environment-enforced AI Safety Guardrails blocking 99.7% of direct and indirect document prompt injection attacks across uploaded PDFs and knowledge bases.
- Led OpenTelemetry + Langfuse distributed tracing instrumentation across 14 microservices, surfacing real-time token cost, per-step latency, and automated faithfulness evaluation scores in a React executive dashboard.

Senior Software Engineer — FinScale Analytics (2019 - 2022)
- Engineered an isolated Docker + seccomp Python execution sandbox enabling financial analysts to run safe AI-generated pandas queries with zero host filesystem or network egress access.
- Built hybrid semantic + lexical search over 12M SEC filings using FastAPI, React, and dense embeddings, achieving 0.91 MRR@10.
- Implemented tamper-evident SHA-256 hash-chained audit logging and RBAC authorization passing SOC 2 Type II certification with zero findings.

Software Engineer — Meridian Health Systems (2017 - 2019)
- Developed HIPAA-compliant React clinical data portals and Python ETL pipelines ingesting 400GB/day of structured records.
- Automated CI/CD deployment workflows and integration test suites cutting production rollback rates by 62%.

KEY PROJECTS

ResumeAI Production Harness (Open Source, 2025)
- End-to-end reference architecture demonstrating layered Prompt, Context, and Harness Engineering with independent work verification, failure recovery checkpoints, and live acceptance test probes.

SentinelGuard Document Scanner (Open Source, 2024)
- Deterministic + ML scanner neutralizing hidden indirect prompt injections and invisible Unicode payloads in PDF/DOCX documents prior to vector indexing.

EDUCATION
M.S. in Computer Science — University of California, Berkeley (2015 - 2017)
Focus: Distributed Systems and Machine Learning. Thesis on Fault-Tolerant State Checkpointing.

B.S. in Computer Engineering — University of Washington (2011 - 2015)
Magna Cum Laude, GPA: 3.88/4.0

CERTIFICATIONS
- AWS Certified Solutions Architect – Professional (2023)
- Certified Kubernetes Security Specialist (CKS) (2022)
- Google Cloud Professional Machine Learning Engineer (2024)

PUBLICATIONS & AWARDS
- "Bounded-Context Agent Harnesses for Enterprise RAG" — ML Systems Workshop, 2024
- NexusCloud Engineering Excellence Award for Zero-Downtime Agent Recovery Architecture (2023)
"""


def extract_text_from_bytes(filename: str, content: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(pages).strip()
    if lower.endswith(".docx"):
        doc = DocxDocument(io.BytesIO(content))
        paras = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    paras.append(" | ".join(cells))
        return "\n".join(paras).strip()
    return content.decode("utf-8", errors="replace").strip()


BULLET_PREFIX_RE = re.compile(r"^\s*(?:[●•▪▫‣◦\-*]+|\d+[.)])\s+")


def _detect_section_header(line: str) -> str | None:
    stripped = re.sub(r"^[#*\-●•\s]+|[:\s]+$", "", line).strip().lower()
    if not stripped or len(stripped) > 64:
        return None
    # Reject sentences ending in punctuation
    if stripped.endswith(".") or stripped.endswith(","):
        return None
    for canonical, aliases in SECTION_ALIASES.items():
        if stripped in aliases:
            return canonical
    # Fuzzy keyword detection for compound resume headers (e.g. "Core Competencies & Technical Stack")
    word_count = len(stripped.split())
    if word_count <= 7:
        if any(k in stripped for k in ("professional experience", "work experience", "employment history")):
            return "experience"
        if any(k in stripped for k in ("competencies", "technical stack", "technical skills", "tech stack", "core skills")):
            return "skills"
        if any(k in stripped for k in ("publication", "open source", "blogs & articles", "technical blogs")):
            return "publications"
        if any(k in stripped for k in ("professional profile", "executive summary", "career summary", "professional summary")):
            return "summary"
        if "certification" in stripped and "education" not in stripped:
            return "certifications"
        if "education" in stripped:
            return "education"
    return None


def _normalize_wrapped_bullets(text: str) -> str:
    """Re-join PDF hard-wrapped bullet points and mid-sentence line wraps cleanly."""
    raw_lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[str] = []
    for raw in raw_lines:
        stripped = raw.strip()
        if not stripped:
            if out and out[-1] != "":
                out.append("")
            continue
        is_bullet = bool(BULLET_PREFIX_RE.match(stripped))
        is_date = bool(DATE_RANGE_RE.search(stripped)) and len(stripped) <= 45
        if is_bullet:
            cleaned = BULLET_PREFIX_RE.sub("- ", stripped)
            out.append(cleaned)
        elif (
            out
            and out[-1]
            and out[-1].startswith("- ")
            and not is_date
            and not _detect_section_header(stripped)
            and not out[-1].endswith((".", "!", "?"))
        ):
            out[-1] = f"{out[-1]} {stripped}"
        elif (
            out
            and out[-1]
            and not out[-1].startswith("- ")
            and not is_date
            and not _detect_section_header(stripped)
            and len(out[-1]) > 42
            and not out[-1].endswith((".", "!", "?", ":"))
            and stripped[0].islower()
        ):
            out[-1] = f"{out[-1]} {stripped}"
        else:
            out.append(stripped)
    return "\n".join(out).strip()


def _parse_month_num(raw: str | None, default: int) -> int:
    if not raw:
        return default
    cleaned = raw.strip().lower().rstrip(".")
    if cleaned.isdigit():
        val = int(cleaned)
        return val if 1 <= val <= 12 else default
    return MONTH_MAP.get(cleaned[:3], default)


def _estimate_years_experience(
    experience_text: str,
    summary_and_header_text: str = "",
) -> float | None:
    """Compute accurate non-overlapping career duration from month+year ranges and explicit mentions."""
    now = datetime.now(timezone.utc)
    current_year, current_month = now.year, now.month

    intervals: list[tuple[int, int]] = []
    scan_text = experience_text.strip() or summary_and_header_text

    for m in DATE_RANGE_RE.finditer(scan_text):
        sy = int(m.group("sy"))
        sm = _parse_month_num(m.group("sm"), default=1)
        if m.group("pres"):
            ey, em = current_year, current_month
        else:
            ey = int(m.group("ey"))
            em = _parse_month_num(m.group("em"), default=12)

        if not (1965 <= sy <= current_year and sy <= ey <= current_year + 1):
            continue
        start_ym = sy * 12 + (sm - 1)
        end_ym = ey * 12 + (em - 1)
        if end_ym >= start_ym:
            intervals.append((start_ym, end_ym))

    computed_years: float | None = None
    if intervals:
        intervals.sort()
        merged: list[tuple[int, int]] = [intervals[0]]
        for s_ym, e_ym in intervals[1:]:
            prev_s, prev_e = merged[-1]
            if s_ym <= prev_e + 1:
                merged[-1] = (prev_s, max(prev_e, e_ym))
            else:
                merged.append((s_ym, e_ym))
        total_months = sum((e - s) for s, e in merged)
        computed_years = round(total_months / 12.0, 1)
        if computed_years.is_integer():
            computed_years = float(int(computed_years))

    # Also check explicit statements like "Experience: 25+ Years" or "over 25 years"
    combined_for_explicit = f"{summary_and_header_text}\n{experience_text}"
    explicit_candidates: list[int] = []
    for em in EXPLICIT_YEARS_RE.finditer(combined_for_explicit):
        val_s = em.group("y1") or em.group("y2")
        if val_s:
            v = int(val_s)
            if 1 <= v <= 60:
                explicit_candidates.append(v)
    explicit_max = float(max(explicit_candidates)) if explicit_candidates else None

    if computed_years is not None and explicit_max is not None:
        # Prefer the larger reliable signal (e.g., if older roles were omitted or formatted differently)
        return float(round(max(computed_years, explicit_max)))
    if computed_years is not None:
        return float(round(computed_years))
    return explicit_max


def _extract_top_skills(sections: dict[str, list[str]]) -> list[str]:
    skill_text = "\n".join(sections.get("skills", []))
    if not skill_text:
        return []
    normalized = _normalize_wrapped_bullets(skill_text)
    found: list[str] = []
    for line in normalized.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("- "):
            item_raw = line[2:].strip()
            # Split comma-separated lists inside a bullet if short items
            parts = [p.strip() for p in re.split(r"[,|]+", item_raw)] if "," in item_raw else [item_raw]
            for p in parts:
                cleaned = re.sub(r"\s+", " ", p).strip(" -*•●:")
                if 2 <= len(cleaned) <= 44 and cleaned not in found:
                    found.append(cleaned)
        elif ":" in line:
            _, rhs = line.split(":", 1)
            for item in re.split(r"[,|•/]+", rhs):
                cleaned = re.sub(r"\(.*?\)", "", item).strip(" -*•●")
                if 2 <= len(cleaned) <= 38 and cleaned not in found:
                    found.append(cleaned)
    return found[:18]


def parse_resume_into_sections(sanitized_text: str) -> tuple[str, str, list[tuple[str, str, str]]]:
    """Parse sanitized resume text into (candidate_name, headline, [(section_key, title, body)])."""
    lines = [ln.rstrip() for ln in sanitized_text.splitlines()]
    non_empty = [ln.strip() for ln in lines if ln.strip()]

    candidate_name = non_empty[0][:80] if non_empty else "Candidate"
    headline = non_empty[1][:140] if len(non_empty) > 1 else "Professional Profile"

    current_section = "contact"
    current_title = "Header & Contact"
    buckets: list[tuple[str, str, list[str]]] = [(current_section, current_title, [])]

    for line in lines:
        detected = _detect_section_header(line)
        if detected:
            current_section = detected
            current_title = line.strip(" #*:-").title() or detected.title()
            buckets.append((current_section, current_title, []))
        else:
            buckets[-1][2].append(line)

    structured: list[tuple[str, str, str]] = []
    for sec, title, body_lines in buckets:
        body = "\n".join(body_lines).strip()
        if body:
            structured.append((sec, title, body))

    return candidate_name, headline, structured


def _split_experience_by_roles(title: str, body: str) -> list[tuple[str, str, str]]:
    """Split an Experience section cleanly on each role/company + date-range boundary."""
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if not lines:
        return []

    role_starts: list[int] = [0]
    for idx, ln in enumerate(lines):
        if DATE_RANGE_RE.search(ln) and len(ln) <= 50 and not ln.startswith("- "):
            start_idx = idx
            # Walk back 1 or 2 short non-bullet lines to capture role title & company name
            for back in (1, 2):
                prev_i = idx - back
                if prev_i >= 0:
                    prev_ln = lines[prev_i]
                    if (
                        not prev_ln.startswith("- ")
                        and len(prev_ln) <= 95
                        and not prev_ln.endswith(".")
                        and not DATE_RANGE_RE.search(prev_ln)
                    ):
                        start_idx = prev_i
                    else:
                        break
            if start_idx > role_starts[-1]:
                role_starts.append(start_idx)

    if len(role_starts) <= 1:
        return []

    chunks: list[tuple[str, str, str]] = []
    for i, s_idx in enumerate(role_starts):
        e_idx = role_starts[i + 1] if i + 1 < len(role_starts) else len(lines)
        role_lines = lines[s_idx:e_idx]
        if not role_lines:
            continue
        # Combine wrapped 2-line role title (e.g. "Team Leader - Symantec (Acquired by" + "Broadcom Inc.)")
        role_heading = role_lines[0].lstrip("#* ").rstrip("* ")
        if (
            len(role_lines) > 1
            and not role_lines[1].startswith("- ")
            and not DATE_RANGE_RE.search(role_lines[1])
            and len(role_heading) + len(role_lines[1]) <= 95
        ):
            role_heading = f"{role_heading} {role_lines[1].lstrip('#* ').rstrip('* ')}"
        chunks.append(("experience", f"{title} — {role_heading[:80]}", "\n".join(role_lines)))
    return chunks


def _split_section_into_chunks(section: str, title: str, body: str, max_chunk_tokens: int = 180) -> list[tuple[str, str, str]]:
    """Split sections along role, paragraph, or line boundaries to keep retrieval granular."""
    normalized = _normalize_wrapped_bullets(body)

    if section == "experience":
        role_chunks = _split_experience_by_roles(title, normalized)
        if role_chunks:
            return role_chunks

    if estimate_tokens(normalized) <= max_chunk_tokens:
        return [(section, title, normalized)]

    # Try paragraph blocks first; if PDF lacks blank lines, fall back to individual lines
    blocks = [b.strip() for b in re.split(r"\n\s*\n", normalized) if b.strip()]
    if len(blocks) == 1:
        blocks = [ln.strip() for ln in normalized.splitlines() if ln.strip()]

    chunks: list[tuple[str, str, str]] = []
    buf: list[str] = []
    buf_tokens = 0
    part_num = 0

    for block in blocks:
        bt = estimate_tokens(block)
        if buf and buf_tokens + bt > max_chunk_tokens:
            part_num += 1
            first_line = buf[0].lstrip("- ")[:56]
            sub_title = (
                f"{title} — {first_line}"
                if section in ("experience", "projects", "publications")
                else f"{title} (Part {part_num})"
            )
            chunks.append((section, sub_title, "\n".join(buf)))
            buf = [block]
            buf_tokens = bt
        else:
            buf.append(block)
            buf_tokens += bt

    if buf:
        part_num += 1
        first_line = buf[0].lstrip("- ")[:56]
        sub_title = (
            f"{title} — {first_line}"
            if section in ("experience", "projects", "publications")
            else (f"{title} (Part {part_num})" if part_num > 1 else title)
        )
        chunks.append((section, sub_title, "\n".join(buf)))

    return chunks


def ingest_resume(
    *,
    owner_id: str,
    filename: str,
    raw_text: str,
    set_active: bool = True,
) -> ResumeSummaryResponse:
    """Scan for indirect prompt injection, parse structured sections, embed chunks, and store Tier-0 manifest."""
    db = get_db()
    llm = get_llm_client()

    guardrail_report = sanitize_document_text(raw_text)
    sanitized_text = guardrail_report.sanitized_text
    candidate_name, headline, parsed_sections = parse_resume_into_sections(sanitized_text)

    resume_id = f"res_{uuid.uuid4().hex[:10]}"
    chunk_rows: list[dict[str, Any]] = []
    section_map: dict[str, list[str]] = {}

    chunk_counter = 0
    for sec, title, body in parsed_sections:
        section_map.setdefault(sec, []).append(body)
        sub_chunks = _split_section_into_chunks(sec, title, body)
        for s_key, s_title, s_body in sub_chunks:
            chunk_counter += 1
            cid = f"chk_{chunk_counter:02d}"
            tok_count = estimate_tokens(s_body)
            emb = llm.embed_text(f"{s_title}\n{s_body}")
            chunk_rows.append(
                {
                    "id": cid,
                    "resume_id": resume_id,
                    "section": s_key,
                    "title": s_title,
                    "content": s_body,
                    "token_count": tok_count,
                    "embedding_json": dumps_json(emb),
                    "metadata_json": dumps_json({"section": s_key, "title": s_title}),
                    "chunk_index": chunk_counter,
                }
            )

    # Build Tier-0 Progressive Disclosure Manifest
    sec_index: list[SectionIndexEntry] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for cr in chunk_rows:
        grouped.setdefault(cr["section"], []).append(cr)
    for sec, items in grouped.items():
        sec_index.append(
            SectionIndexEntry(
                section=sec,
                title=items[0]["title"].split(" — ")[0],
                chunk_count=len(items),
                token_count=sum(i["token_count"] for i in items),
                preview=items[0]["content"].replace("\n", " ")[:110],
            )
        )

    total_tokens = sum(c["token_count"] for c in chunk_rows)
    top_skills = _extract_top_skills(section_map)
    years_est = _estimate_years_experience(
        experience_text="\n".join(section_map.get("experience", [])),
        summary_and_header_text="\n".join(
            section_map.get("contact", []) + section_map.get("summary", [])
        ),
    )

    manifest = ResumeManifest(
        resume_id=resume_id,
        candidate_name=candidate_name,
        headline=headline,
        total_tokens=total_tokens,
        total_chunks=len(chunk_rows),
        sections=sec_index,
        top_skills=top_skills,
        years_experience_estimate=years_est,
    )

    profile_json = {
        "candidate_name": candidate_name,
        "headline": headline,
        "top_skills": top_skills,
        "years_experience_estimate": years_est,
        "sections": {k: "\n\n".join(v) for k, v in section_map.items()},
    }

    created_at = utc_now_iso()
    with db.session() as conn:
        if set_active:
            conn.execute("UPDATE resumes SET is_active = 0 WHERE owner_id = ?", (owner_id,))
        conn.execute(
            """
            INSERT INTO resumes (
                id, owner_id, filename, candidate_name, headline,
                raw_text, sanitized_text, manifest_json, profile_json,
                guardrail_report_json, token_count, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resume_id,
                owner_id,
                filename,
                candidate_name,
                headline,
                raw_text,
                sanitized_text,
                manifest.model_dump_json(),
                dumps_json(profile_json),
                guardrail_report.model_dump_json(),
                total_tokens,
                1 if set_active else 0,
                created_at,
            ),
        )
        for cr in chunk_rows:
            conn.execute(
                """
                INSERT INTO resume_chunks (
                    id, resume_id, section, title, content,
                    token_count, embedding_json, metadata_json, chunk_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cr["id"],
                    cr["resume_id"],
                    cr["section"],
                    cr["title"],
                    cr["content"],
                    cr["token_count"],
                    cr["embedding_json"],
                    cr["metadata_json"],
                    cr["chunk_index"],
                ),
            )

    return ResumeSummaryResponse(
        id=resume_id,
        filename=filename,
        candidate_name=candidate_name,
        headline=headline,
        token_count=total_tokens,
        is_active=set_active,
        created_at=created_at,
        manifest=manifest,
        guardrail_report=guardrail_report,
    )


def is_sample_dismissed() -> bool:
    db = get_db()
    row = db.query_one("SELECT value FROM app_state WHERE key = 'sample_dismissed'")
    return bool(row and row["value"] == "1")


def mark_sample_dismissed() -> None:
    db = get_db()
    db.execute(
        "INSERT OR REPLACE INTO app_state (key, value) VALUES ('sample_dismissed', '1')"
    )


def ensure_sample_resume_loaded(owner_id: str, force: bool = False) -> ResumeSummaryResponse | None:
    db = get_db()
    existing = db.query_one("SELECT id FROM resumes ORDER BY is_active DESC, created_at DESC LIMIT 1")
    if existing:
        return get_resume_summary(existing["id"])
    if not force and is_sample_dismissed():
        return None
    return ingest_resume(
        owner_id=owner_id,
        filename="Alex_Rivera_Principal_AI_Engineer_Resume.txt",
        raw_text=SAMPLE_RESUME_TEXT,
    )


def delete_resume(resume_id: str) -> dict[str, Any] | None:
    """Delete a resume (cascading chunks & share links) and promote next resume if needed."""
    db = get_db()
    existing = db.query_one("SELECT id, filename, candidate_name, is_active FROM resumes WHERE id = ?", (resume_id,))
    if not existing:
        return None

    with db.session() as conn:
        conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
        if bool(existing["is_active"]):
            nxt = conn.execute(
                "SELECT id FROM resumes ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            if nxt:
                conn.execute("UPDATE resumes SET is_active = 1 WHERE id = ?", (nxt["id"],))
        conn.execute(
            "INSERT OR REPLACE INTO app_state (key, value) VALUES ('sample_dismissed', '1')"
        )
    return existing


def update_resume_metadata(
    resume_id: str,
    *,
    candidate_name: str | None = None,
    headline: str | None = None,
    years_experience_estimate: float | None = None,
) -> ResumeSummaryResponse | None:
    """Update Tier-0 display metadata (name, headline, years of experience) for a resume."""
    db = get_db()
    row = db.query_one("SELECT * FROM resumes WHERE id = ?", (resume_id,))
    if not row:
        return None

    manifest = ResumeManifest.model_validate_json(row["manifest_json"])
    profile = json.loads(row["profile_json"])

    new_name = candidate_name.strip() if candidate_name else row["candidate_name"]
    new_headline = headline.strip() if headline else row["headline"]
    manifest.candidate_name = new_name
    manifest.headline = new_headline
    if years_experience_estimate is not None:
        manifest.years_experience_estimate = years_experience_estimate

    profile["candidate_name"] = new_name
    profile["headline"] = new_headline
    profile["years_experience_estimate"] = manifest.years_experience_estimate

    db.execute(
        """
        UPDATE resumes
        SET candidate_name = ?, headline = ?, manifest_json = ?, profile_json = ?
        WHERE id = ?
        """,
        (new_name, new_headline, manifest.model_dump_json(), dumps_json(profile), resume_id),
    )
    return get_resume_summary(resume_id)


def recalculate_resume_experience(resume_id: str) -> ResumeSummaryResponse | None:
    """Re-parse sections, re-chunk, re-embed, and recalculate manifest for a stored resume."""
    db = get_db()
    llm = get_llm_client()
    row = db.query_one("SELECT * FROM resumes WHERE id = ?", (resume_id,))
    if not row:
        return None

    candidate_name, headline, parsed_sections = parse_resume_into_sections(row["sanitized_text"])
    chunk_rows: list[dict[str, Any]] = []
    section_map: dict[str, list[str]] = {}
    chunk_counter = 0

    for sec, title, body in parsed_sections:
        section_map.setdefault(sec, []).append(body)
        for s_key, s_title, s_body in _split_section_into_chunks(sec, title, body):
            chunk_counter += 1
            cid = f"chk_{chunk_counter:02d}"
            tok_count = estimate_tokens(s_body)
            emb = llm.embed_text(f"{s_title}\n{s_body}")
            chunk_rows.append(
                {
                    "id": cid,
                    "resume_id": resume_id,
                    "section": s_key,
                    "title": s_title,
                    "content": s_body,
                    "token_count": tok_count,
                    "embedding_json": dumps_json(emb),
                    "metadata_json": dumps_json({"section": s_key, "title": s_title}),
                    "chunk_index": chunk_counter,
                }
            )

    sec_index: list[SectionIndexEntry] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for cr in chunk_rows:
        grouped.setdefault(cr["section"], []).append(cr)
    for sec, items in grouped.items():
        sec_index.append(
            SectionIndexEntry(
                section=sec,
                title=items[0]["title"].split(" — ")[0],
                chunk_count=len(items),
                token_count=sum(i["token_count"] for i in items),
                preview=items[0]["content"].replace("\n", " ")[:110],
            )
        )

    total_tokens = sum(c["token_count"] for c in chunk_rows)
    top_skills = _extract_top_skills(section_map)
    years_est = _estimate_years_experience(
        experience_text="\n".join(section_map.get("experience", [])),
        summary_and_header_text="\n".join(
            section_map.get("contact", []) + section_map.get("summary", [])
        ),
    )

    manifest = ResumeManifest(
        resume_id=resume_id,
        candidate_name=candidate_name,
        headline=headline,
        total_tokens=total_tokens,
        total_chunks=len(chunk_rows),
        sections=sec_index,
        top_skills=top_skills,
        years_experience_estimate=years_est,
    )
    profile_json = {
        "candidate_name": candidate_name,
        "headline": headline,
        "top_skills": top_skills,
        "years_experience_estimate": years_est,
        "sections": {k: "\n\n".join(v) for k, v in section_map.items()},
    }

    with db.session() as conn:
        conn.execute("DELETE FROM resume_chunks WHERE resume_id = ?", (resume_id,))
        conn.execute(
            """
            UPDATE resumes
            SET candidate_name = ?, headline = ?, manifest_json = ?, profile_json = ?, token_count = ?
            WHERE id = ?
            """,
            (
                candidate_name,
                headline,
                manifest.model_dump_json(),
                dumps_json(profile_json),
                total_tokens,
                resume_id,
            ),
        )
        for cr in chunk_rows:
            conn.execute(
                """
                INSERT INTO resume_chunks (
                    id, resume_id, section, title, content,
                    token_count, embedding_json, metadata_json, chunk_index
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cr["id"],
                    cr["resume_id"],
                    cr["section"],
                    cr["title"],
                    cr["content"],
                    cr["token_count"],
                    cr["embedding_json"],
                    cr["metadata_json"],
                    cr["chunk_index"],
                ),
            )
    return get_resume_summary(resume_id)


def get_resume_summary(resume_id: str) -> ResumeSummaryResponse | None:
    db = get_db()
    row = db.query_one("SELECT * FROM resumes WHERE id = ?", (resume_id,))
    if not row:
        return None
    return ResumeSummaryResponse(
        id=row["id"],
        filename=row["filename"],
        candidate_name=row["candidate_name"],
        headline=row["headline"],
        token_count=row["token_count"],
        is_active=bool(row["is_active"]),
        created_at=row["created_at"],
        manifest=ResumeManifest.model_validate_json(row["manifest_json"]),
        guardrail_report=GuardrailReport.model_validate_json(row["guardrail_report_json"]),
    )


def list_resumes() -> list[ResumeSummaryResponse]:
    db = get_db()
    rows = db.query_all("SELECT * FROM resumes ORDER BY is_active DESC, created_at DESC")
    return [
        ResumeSummaryResponse(
            id=r["id"],
            filename=r["filename"],
            candidate_name=r["candidate_name"],
            headline=r["headline"],
            token_count=r["token_count"],
            is_active=bool(r["is_active"]),
            created_at=r["created_at"],
            manifest=ResumeManifest.model_validate_json(r["manifest_json"]),
            guardrail_report=GuardrailReport.model_validate_json(r["guardrail_report_json"]),
        )
        for r in rows
    ]


def get_resume_chunks(resume_id: str) -> list[ResumeChunk]:
    db = get_db()
    rows = db.query_all(
        "SELECT * FROM resume_chunks WHERE resume_id = ? ORDER BY chunk_index ASC",
        (resume_id,),
    )
    return [
        ResumeChunk(
            id=r["id"],
            resume_id=r["resume_id"],
            section=r["section"],
            title=r["title"],
            content=r["content"],
            token_count=r["token_count"],
            chunk_index=r["chunk_index"],
            metadata=json.loads(r["metadata_json"]),
        )
        for r in rows
    ]


def _bm25_scores(query_tokens: list[str], docs_tokens: list[list[str]]) -> list[float]:
    n_docs = len(docs_tokens)
    if not n_docs or not query_tokens:
        return [0.0] * n_docs
    avgdl = sum(len(d) for d in docs_tokens) / max(1, n_docs)
    df: Counter[str] = Counter()
    for d in docs_tokens:
        for tok in set(d):
            df[tok] += 1

    k1, b = 1.5, 0.75
    scores: list[float] = []
    for d in docs_tokens:
        tf = Counter(d)
        dl = len(d)
        s = 0.0
        for q in query_tokens:
            if q not in tf:
                continue
            idf = math.log((n_docs - df[q] + 0.5) / (df[q] + 0.5) + 1.0)
            freq = tf[q]
            s += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * dl / max(1.0, avgdl)))
        scores.append(s)
    max_s = max(scores) if scores else 0.0
    if max_s > 0:
        scores = [round(x / max_s, 4) for x in scores]
    return scores


def retrieve_progressive_context(
    *,
    resume_id: str,
    question: str,
    tier: int = 1,
    token_budget: int | None = None,
) -> tuple[list[ResumeChunk], int, dict[str, Any]]:
    """Progressive Disclosure hybrid retrieval (Dense + BM25 + Intent Section Routing).

    - Tier 1: Tight top-K selection (up to 4 chunks, bounded by 45% of max_context_tokens).
    - Tier 2: Expanded drill-down (up to 8 chunks, up to 75% of max_context_tokens) triggered
              only when independent Work Verification flags insufficient evidence.
    """
    settings = get_settings()
    db = get_db()
    llm = get_llm_client()

    budget = token_budget or settings.max_context_tokens
    effective_budget = int(budget * (0.48 if tier == 1 else 0.78))
    max_chunks = 4 if tier == 1 else 8

    rows = db.query_all(
        "SELECT * FROM resume_chunks WHERE resume_id = ? ORDER BY chunk_index ASC",
        (resume_id,),
    )
    if not rows:
        return [], 0, {"tier": tier, "budget_tokens": effective_budget, "matched_intents": []}

    q_emb = llm.embed_text(question)
    q_tokens = [t.lower() for t in TOKEN_RE.findall(question) if len(t) > 1]
    q_lower = question.lower()

    matched_intents: list[str] = []
    for sec, kws in INTENT_SECTION_BOOST.items():
        if any(kw in q_lower for kw in kws):
            matched_intents.append(sec)

    docs_tokens = [
        [t.lower() for t in TOKEN_RE.findall(f"{r['title']} {r['content']}")]
        for r in rows
    ]
    bm25_list = _bm25_scores(q_tokens, docs_tokens)

    scored: list[ResumeChunk] = []
    for idx, r in enumerate(rows):
        emb = json.loads(r["embedding_json"])
        dense = max(0.0, cosine_similarity(q_emb, emb)) if len(emb) == len(q_emb) else 0.0
        bm25 = bm25_list[idx]
        intent_boost = 0.42 if r["section"] in matched_intents else 0.0
        # Exact title/entity match boost (e.g. company name "NetApp", "Symantec", "Ross", "GitHub")
        title_tokens = {t.lower() for t in TOKEN_RE.findall(r["title"]) if len(t) > 2}
        q_specific = {t for t in q_tokens if len(t) > 2}
        title_hit_boost = 0.35 if (title_tokens & q_specific) else 0.0
        combined = round(0.35 * dense + 0.50 * bm25 + intent_boost + title_hit_boost, 4)

        scored.append(
            ResumeChunk(
                id=r["id"],
                resume_id=r["resume_id"],
                section=r["section"],
                title=r["title"],
                content=r["content"],
                token_count=r["token_count"],
                chunk_index=r["chunk_index"],
                score=combined,
                metadata=json.loads(r["metadata_json"]),
            )
        )

    scored.sort(key=lambda c: c.score, reverse=True)

    selected: list[ResumeChunk] = []
    used_tokens = 0
    for ch in scored:
        if len(selected) >= max_chunks:
            break
        if selected and used_tokens + ch.token_count > effective_budget:
            continue
        selected.append(ch)
        used_tokens += ch.token_count

    meta = {
        "tier": tier,
        "budget_tokens": effective_budget,
        "used_tokens": used_tokens,
        "total_resume_chunks": len(rows),
        "disclosed_chunks": len(selected),
        "matched_intents": matched_intents,
    }
    return selected, used_tokens, meta


def format_isolated_context(chunks: list[ResumeChunk]) -> str:
    """Context Isolation: wrap untrusted resume content in explicit tagged boundaries."""
    blocks = []
    for ch in chunks:
        blocks.append(
            f'<untrusted_resume_context chunk_id="{ch.id}" section="{ch.section}" title="{ch.title}">\n'
            f"{ch.content}\n"
            f"</untrusted_resume_context>"
        )
    return "\n\n".join(blocks)


def format_manifest_text(manifest: ResumeManifest) -> str:
    sec_lines = [
        f"  - {s.section} ({s.chunk_count} chunks, ~{s.token_count} tok): {s.preview}..."
        for s in manifest.sections
    ]
    return (
        f"Candidate: {manifest.candidate_name}\n"
        f"Headline: {manifest.headline}\n"
        f"Estimated Experience: {manifest.years_experience_estimate or 'N/A'} years\n"
        f"Top Skills: {', '.join(manifest.top_skills[:12])}\n"
        f"Available Sections (progressive disclosure catalog):\n" + "\n".join(sec_lines)
    )


def compact_session_history_if_needed(session_id: str) -> tuple[str, list[dict[str, str]], int]:
    """Context Compaction & Summarization: condense older turns once over token/turn budget."""
    settings = get_settings()
    db = get_db()
    llm = get_llm_client()

    sess = db.query_one("SELECT * FROM sessions WHERE id = ?", (session_id,))
    if not sess:
        return "", [], 0

    existing_summary = sess["compacted_summary"] or ""
    active_msgs = db.query_all(
        """
        SELECT id, role, content FROM messages
        WHERE session_id = ? AND is_compacted = 0
        ORDER BY created_at ASC
        """,
        (session_id,),
    )

    active_tokens = sum(estimate_tokens(m["content"]) for m in active_msgs)
    keep_count = settings.recent_window_turns * 2

    tokens_saved = 0
    if (active_tokens > settings.compaction_threshold_tokens or len(active_msgs) > keep_count) and len(active_msgs) > 2:
        cutoff = max(2, len(active_msgs) - keep_count)
        to_compact = active_msgs[:cutoff]
        recent = active_msgs[cutoff:]

        before_tokens = sum(estimate_tokens(m["content"]) for m in to_compact) + estimate_tokens(existing_summary)
        new_summary = llm.summarize_turns(existing_summary, to_compact)
        after_tokens = estimate_tokens(new_summary)
        tokens_saved = max(0, before_tokens - after_tokens)

        compact_ids = [m["id"] for m in to_compact]
        with db.session() as conn:
            conn.executemany(
                "UPDATE messages SET is_compacted = 1 WHERE id = ?",
                [(mid,) for mid in compact_ids],
            )
            conn.execute(
                """
                UPDATE sessions
                SET compacted_summary = ?,
                    compacted_turn_count = compacted_turn_count + ?,
                    total_tokens_saved = total_tokens_saved + ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (new_summary, len(to_compact) // 2, tokens_saved, utc_now_iso(), session_id),
            )
        return new_summary, recent, tokens_saved

    return existing_summary, active_msgs, 0
