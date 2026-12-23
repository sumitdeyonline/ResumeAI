"""Auth0 OIDC / OAuth2 RS256 JWKS Token Verification, JIT User Provisioning & RBAC Mapping."""

from __future__ import annotations

import hashlib
import time
from typing import Any

import httpx
import jwt
from fastapi import HTTPException, status

from app.config import get_settings
from app.db import get_db, utc_now_iso
from app.models import Role, UserInfo
from app.security.audit import record_audit


_jwk_clients: dict[str, jwt.PyJWKClient] = {}
_userinfo_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_USERINFO_TTL_SECONDS = 600.0


def _get_jwk_client(jwks_url: str) -> jwt.PyJWKClient:
    client = _jwk_clients.get(jwks_url)
    if client is None:
        client = jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
        _jwk_clients[jwks_url] = client
    return client


def _fetch_auth0_userinfo(issuer: str, access_token: str, sub: str) -> dict[str, Any]:
    """Optional cached /userinfo lookup when email/name aren't embedded in the Auth0 access token."""
    now = time.time()
    cached = _userinfo_cache.get(sub)
    if cached and (now - cached[0]) < _USERINFO_TTL_SECONDS:
        return cached[1]

    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.get(
                f"{issuer}userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code == 200:
                data = resp.json()
                _userinfo_cache[sub] = (now, data)
                return data
    except Exception:
        pass
    return {}


def resolve_auth0_role(payload: dict[str, Any], email: str | None) -> Role:
    """Resolve ResumeAI RBAC role from Auth0 roles claim, permissions claim, or owner email allowlist."""
    settings = get_settings()

    # 1. Explicit roles claim (custom namespace or standard 'roles')
    raw_roles: list[str] = []
    for key in (settings.auth0_roles_claim, "roles"):
        val = payload.get(key)
        if isinstance(val, list):
            raw_roles.extend(str(r).strip().lower() for r in val)
        elif isinstance(val, str):
            raw_roles.append(val.strip().lower())

    if "admin" in raw_roles:
        return "admin"
    if "owner" in raw_roles:
        return "owner"

    # 2. Auth0 API RBAC permissions claim
    perms = payload.get("permissions") or []
    if isinstance(perms, list):
        perm_set = {str(p).strip().lower() for p in perms}
        if "admin:resumeai" in perm_set:
            return "admin"
        if perm_set & {"owner:resumeai", "write:resumes", "manage:share_links"}:
            return "owner"

    # 3. Owner email allowlist (zero-Action convenience for single-owner deployments)
    if email and email.strip().lower() in settings.auth0_owner_email_set:
        return "owner"

    # Default least-privilege role for authenticated external/team users
    return "reviewer"


def verify_auth0_access_token(
    token: str,
    *,
    signing_key_override: Any | None = None,
) -> UserInfo:
    """Cryptographically verify an Auth0 RS256 JWT and JIT-provision the user in SQLite."""
    settings = get_settings()
    if not settings.auth0_enabled:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Auth0 authentication is not configured on this server.",
        )

    try:
        if signing_key_override is not None:
            key = signing_key_override
        else:
            jwk_client = _get_jwk_client(settings.auth0_jwks_url)
            signing_key = jwk_client.get_signing_key_from_jwt(token)
            key = signing_key.key

        payload = jwt.decode(
            token,
            key=key,
            algorithms=settings.auth0_algorithm_list,
            audience=settings.auth0_audience,
            issuer=settings.auth0_issuer,
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Auth0 access token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        record_audit(
            actor="auth0:unverified",
            role="anonymous",
            action="auth0.verify_failed",
            resource="bearer_token",
            status="denied",
            details={"reason": str(exc)[:140]},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid Auth0 access token: {exc}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Failed to verify Auth0 signing key: {exc}",
        ) from exc

    sub = str(payload["sub"])
    email = (
        payload.get("email")
        or payload.get("https://resumeai.app/email")
        or ""
    )
    nickname = payload.get("nickname") or payload.get("name") or ""

    if not email and signing_key_override is None:
        uinfo = _fetch_auth0_userinfo(settings.auth0_issuer, token, sub)
        email = str(uinfo.get("email") or "")
        nickname = nickname or str(uinfo.get("name") or uinfo.get("nickname") or "")

    role = resolve_auth0_role(payload, email or None)
    stable_id = f"auth0_{hashlib.sha256(sub.encode('utf-8')).hexdigest()[:14]}"
    display_username = (email or nickname or sub)[:80]

    # Atomic thread-safe Just-In-Time (JIT) user sync into local users table
    db = get_db()
    now = utc_now_iso()
    provisioned = False
    role_changed: tuple[str, str] | None = None

    with db.session() as conn:
        existing = conn.execute("SELECT * FROM users WHERE id = ?", (stable_id,)).fetchone()
        if not existing:
            collision = conn.execute(
                "SELECT id FROM users WHERE username = ?", (display_username,)
            ).fetchone()
            stored_username = f"{display_username} (auth0)" if collision else display_username
            conn.execute(
                """
                INSERT OR IGNORE INTO users (id, username, password_hash, role, api_key_hash, created_at)
                VALUES (?, ?, ?, ?, '', ?)
                """,
                (stable_id, stored_username, "auth0_oidc_managed", role, now),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (stable_id,)).fetchone()
            created_at = row["created_at"]
            final_username = row["username"]
            provisioned = True
        else:
            created_at = existing["created_at"]
            final_username = existing["username"]
            if existing["role"] != role:
                conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, stable_id))
                role_changed = (existing["role"], role)

    if provisioned:
        record_audit(
            actor=final_username,
            role=role,
            action="auth0.jit_provision",
            resource=stable_id,
            status="success",
            details={"sub": sub, "role": role},
        )
    elif role_changed:
        record_audit(
            actor=final_username,
            role=role,
            action="auth0.role_sync",
            resource=stable_id,
            status="success",
            details={"old_role": role_changed[0], "new_role": role_changed[1]},
        )

    return UserInfo(
        id=stable_id,
        username=final_username,
        role=role,
        created_at=created_at,
    )


def get_public_auth_config() -> dict[str, Any]:
    """Return ONLY public OIDC client metadata (zero secrets) for React initialization."""
    settings = get_settings()
    dom = settings.auth0_domain.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
    auth0_ready = bool(dom and settings.auth0_client_id.strip() and settings.auth0_audience.strip())
    return {
        "auth_mode": settings.auth_mode,
        "auth0_enabled": auth0_ready and settings.auth_mode in ("hybrid", "auth0"),
        "auth0_domain": dom if auth0_ready else "",
        "auth0_client_id": settings.auth0_client_id.strip() if auth0_ready else "",
        "auth0_audience": settings.auth0_audience.strip() if auth0_ready else "",
        "local_login_enabled": settings.auth_mode in ("hybrid", "local"),
    }
