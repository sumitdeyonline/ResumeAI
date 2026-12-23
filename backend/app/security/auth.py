"""Environment-enforced Authentication, RBAC Authorization, and Rate Limiting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from collections import defaultdict, deque
from typing import Callable

from fastapi import Depends, HTTPException, Request, status

from app.config import get_settings
from app.db import get_db, utc_now_iso
from app.models import Role, UserInfo
from app.security.audit import record_audit
from app.security.auth0 import verify_auth0_access_token


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, hex_digest = stored_hash.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt=salt)
        return hmac.compare_digest(candidate, stored_hash)
    except ValueError:
        return False


def create_access_token(user: UserInfo) -> str:
    settings = get_settings()
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    payload = {
        "sub": user.id,
        "username": user.username,
        "role": user.role,
        "iat": now,
        "exp": now + settings.jwt_expire_minutes * 60,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed bearer token.")
    h_b64, p_b64, s_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(settings.jwt_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(s_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature.")
    payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has expired.")
    return payload


def seed_default_users() -> None:
    """Create default owner & reviewer accounts if they do not exist."""
    settings = get_settings()
    db = get_db()
    defaults = [
        (settings.default_owner_username, settings.default_owner_password, "owner"),
        (settings.default_reviewer_username, settings.default_reviewer_password, "reviewer"),
    ]
    for username, password, role in defaults:
        existing = db.query_one("SELECT id FROM users WHERE username = ?", (username,))
        if not existing:
            db.execute(
                """
                INSERT INTO users (id, username, password_hash, role, api_key_hash, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    f"usr_{uuid.uuid4().hex[:12]}",
                    username,
                    hash_password(password),
                    role,
                    "",
                    utc_now_iso(),
                ),
            )


def authenticate_user(username: str, password: str) -> UserInfo | None:
    db = get_db()
    row = db.query_one("SELECT * FROM users WHERE username = ?", (username,))
    if not row or not verify_password(password, row["password_hash"]):
        record_audit(
            actor=username,
            role="anonymous",
            action="auth.login",
            resource="session",
            status="denied",
            details={"reason": "invalid_credentials"},
        )
        return None
    user = UserInfo(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        created_at=row["created_at"],
    )
    record_audit(
        actor=user.username,
        role=user.role,
        action="auth.login",
        resource="session",
        status="success",
        details={"user_id": user.id},
    )
    return user


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit_per_minute: int) -> None:
        now = time.time()
        window = self._hits[key]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= limit_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded ({limit_per_minute} req/min).",
            )
        window.append(now)


rate_limiter = SlidingWindowRateLimiter()


def _peek_jwt_header(token: str) -> dict:
    try:
        first_seg = token.split(".", 1)[0]
        return json.loads(_b64url_decode(first_seg).decode("utf-8"))
    except Exception:
        return {}


def get_current_user(request: Request) -> UserInfo:
    """FastAPI dependency enforcing Auth0 RS256 or Local HS256 Bearer JWT authentication + rate limiting."""
    settings = get_settings()
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization Bearer token.",
        )
    token = auth_header.removeprefix("Bearer ").strip()
    header = _peek_jwt_header(token)
    alg = str(header.get("alg", "")).upper()
    is_auth0_shaped = alg.startswith(("RS", "ES", "PS")) or bool(header.get("kid"))

    if is_auth0_shaped:
        if settings.auth_mode == "local":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Auth0 tokens are disabled while AUTH_MODE=local.",
            )
        user = verify_auth0_access_token(token)
        rate_limiter.check(user.id, settings.rate_limit_requests_per_minute)
        return user

    if settings.auth_mode == "auth0":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Local tokens are disabled while AUTH_MODE=auth0. Please sign in with Auth0.",
        )

    payload = decode_access_token(token)

    db = get_db()
    row = db.query_one("SELECT * FROM users WHERE id = ?", (payload["sub"],))
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

    user = UserInfo(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        created_at=row["created_at"],
    )
    rate_limiter.check(user.id, settings.rate_limit_requests_per_minute)
    return user


def require_roles(*allowed_roles: Role) -> Callable[..., UserInfo]:
    """RBAC dependency enforcing role-based permissions at the harness boundary."""

    def _dependency(user: UserInfo = Depends(get_current_user)) -> UserInfo:
        if user.role not in allowed_roles and user.role != "admin":
            record_audit(
                actor=user.username,
                role=user.role,
                action="auth.rbac_check",
                resource=f"roles:{','.join(allowed_roles)}",
                status="denied",
                details={"user_role": user.role},
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not authorized. Required: {', '.join(allowed_roles)}.",
            )
        return user

    return _dependency
