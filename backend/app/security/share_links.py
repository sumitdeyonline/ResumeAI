"""Scoped, Revocable Share Links with Per-IP Rate Limiting for External Recruiter Search."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request, status

from app.db import get_db, utc_now_iso
from app.harness.context_engine import ensure_sample_resume_loaded, get_resume_summary
from app.models import (
    PublicProfileInfo,
    ShareLinkCreateRequest,
    ShareLinkInfo,
    UserInfo,
)
from app.security.audit import record_audit
from app.security.auth import rate_limiter


def extract_client_ip(request: Request) -> str:
    """Extract client IP safely for per-IP rate limiting."""
    xff = request.headers.get("X-Forwarded-For", "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _is_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        dt = datetime.fromisoformat(expires_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= dt
    except ValueError:
        return False


def _row_to_share_link_info(row: dict[str, Any]) -> ShareLinkInfo:
    revoked = bool(row["is_revoked"])
    expired = _is_expired(row["expires_at"])
    quota_exhausted = int(row["query_count"]) >= int(row["max_queries"])
    return ShareLinkInfo(
        id=row["id"],
        token=row["token"],
        resume_id=row["resume_id"],
        candidate_name=row["candidate_name"],
        resume_filename=row["resume_filename"],
        label=row["label"],
        expires_at=row["expires_at"],
        max_queries=int(row["max_queries"]),
        query_count=int(row["query_count"]),
        rate_limit_per_minute=int(row["rate_limit_per_minute"]),
        is_revoked=revoked,
        is_active=(not revoked) and (not expired) and (not quota_exhausted),
        created_at=row["created_at"],
        last_used_at=row["last_used_at"] or "",
    )


def create_share_link(req: ShareLinkCreateRequest, owner: UserInfo) -> ShareLinkInfo:
    db = get_db()
    resume = (
        get_resume_summary(req.resume_id)
        if req.resume_id
        else ensure_sample_resume_loaded(owner.id)
    )
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target resume not found.")

    link_id = f"lnk_{uuid.uuid4().hex[:10]}"
    token = f"shr_{secrets.token_urlsafe(24)}"
    now = datetime.now(timezone.utc)
    expires_at = (
        (now + timedelta(days=req.expires_in_days)).isoformat()
        if req.expires_in_days is not None
        else None
    )

    db.execute(
        """
        INSERT INTO share_links (
            id, token, resume_id, created_by, label, expires_at,
            max_queries, query_count, rate_limit_per_minute,
            is_revoked, created_at, last_used_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, 0, ?, '')
        """,
        (
            link_id,
            token,
            resume.id,
            owner.id,
            req.label.strip(),
            expires_at,
            req.max_queries,
            req.rate_limit_per_minute,
            now.isoformat(),
        ),
    )

    record_audit(
        actor=owner.username,
        role=owner.role,
        action="share_link.create",
        resource=link_id,
        status="success",
        details={
            "resume_id": resume.id,
            "label": req.label.strip(),
            "expires_at": expires_at,
            "max_queries": req.max_queries,
            "rate_limit_per_minute": req.rate_limit_per_minute,
        },
    )

    row = db.query_one(
        """
        SELECT sl.*, r.candidate_name, r.filename AS resume_filename
        FROM share_links sl
        JOIN resumes r ON r.id = sl.resume_id
        WHERE sl.id = ?
        """,
        (link_id,),
    )
    return _row_to_share_link_info(row)  # type: ignore[arg-type]


def list_share_links() -> list[ShareLinkInfo]:
    db = get_db()
    rows = db.query_all(
        """
        SELECT sl.*, r.candidate_name, r.filename AS resume_filename
        FROM share_links sl
        JOIN resumes r ON r.id = sl.resume_id
        ORDER BY sl.created_at DESC
        """
    )
    return [_row_to_share_link_info(r) for r in rows]


def revoke_share_link(link_id: str, owner: UserInfo) -> ShareLinkInfo:
    db = get_db()
    existing = db.query_one("SELECT id, label FROM share_links WHERE id = ?", (link_id,))
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share link not found.")

    db.execute("UPDATE share_links SET is_revoked = 1 WHERE id = ?", (link_id,))
    record_audit(
        actor=owner.username,
        role=owner.role,
        action="share_link.revoke",
        resource=link_id,
        status="success",
        details={"label": existing["label"]},
    )

    row = db.query_one(
        """
        SELECT sl.*, r.candidate_name, r.filename AS resume_filename
        FROM share_links sl
        JOIN resumes r ON r.id = sl.resume_id
        WHERE sl.id = ?
        """,
        (link_id,),
    )
    return _row_to_share_link_info(row)  # type: ignore[arg-type]


def validate_public_share_token(
    *,
    share_token: str,
    client_ip: str,
    consume_query: bool = False,
) -> tuple[dict[str, Any], PublicProfileInfo]:
    """Environment-enforced validation of a public share link + per-IP rate limit + quota."""
    db = get_db()
    row = db.query_one("SELECT * FROM share_links WHERE token = ?", (share_token,))
    if not row:
        record_audit(
            actor=f"ip:{client_ip}",
            role="external",
            action="public.access_denied",
            resource="invalid_token",
            status="denied",
            details={"reason": "not_found"},
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This recruiter share link is invalid or no longer exists.",
        )

    if bool(row["is_revoked"]):
        record_audit(
            actor=f"external:{row['label']}@{client_ip}",
            role="external",
            action="public.access_denied",
            resource=row["id"],
            status="denied",
            details={"reason": "revoked"},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This recruiter share link has been revoked by the profile owner.",
        )

    if _is_expired(row["expires_at"]):
        record_audit(
            actor=f"external:{row['label']}@{client_ip}",
            role="external",
            action="public.access_denied",
            resource=row["id"],
            status="denied",
            details={"reason": "expired"},
        )
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This recruiter share link has expired.",
        )

    # Strict per-IP sliding-window rate limit enforced at the environment boundary
    limit_per_min = int(row["rate_limit_per_minute"])
    try:
        rate_limiter.check(f"pub:{row['id']}:{client_ip}", limit_per_min)
    except HTTPException:
        record_audit(
            actor=f"external:{row['label']}@{client_ip}",
            role="external",
            action="public.rate_limited",
            resource=row["id"],
            status="blocked",
            details={"client_ip": client_ip, "limit_per_minute": limit_per_min},
        )
        raise

    query_count = int(row["query_count"])
    max_queries = int(row["max_queries"])
    if consume_query and query_count >= max_queries:
        record_audit(
            actor=f"external:{row['label']}@{client_ip}",
            role="external",
            action="public.quota_exceeded",
            resource=row["id"],
            status="blocked",
            details={"query_count": query_count, "max_queries": max_queries},
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="This recruiter share link has reached its maximum query quota.",
        )

    resume = get_resume_summary(row["resume_id"])
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared resume no longer exists.")

    if consume_query:
        query_count += 1
        db.execute(
            "UPDATE share_links SET query_count = ?, last_used_at = ? WHERE id = ?",
            (query_count, utc_now_iso(), row["id"]),
        )
        row = dict(row)
        row["query_count"] = query_count

    profile = PublicProfileInfo(
        label=row["label"],
        candidate_name=resume.candidate_name,
        headline=resume.headline,
        top_skills=resume.manifest.top_skills,
        years_experience_estimate=resume.manifest.years_experience_estimate,
        available_sections=[s.section for s in resume.manifest.sections],
        queries_remaining=max(0, max_queries - query_count),
        max_queries=max_queries,
        rate_limit_per_minute=limit_per_min,
        expires_at=row["expires_at"],
    )
    return dict(row), profile
