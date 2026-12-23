"""Centralized secret management and log/output redaction.

Secrets are accessed strictly through this vault and are NEVER passed into
LLM prompts, sandbox subprocess environments, or unredacted telemetry/audit logs.
"""

from __future__ import annotations

import os
import re
from typing import Any

from app.config import get_settings


SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_key", re.compile(r"sk-[A-Za-z0-9_\-]{16,}")),
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("langfuse_key", re.compile(r"(?:pk|sk)-lf-[A-Za-z0-9\-]{10,}")),
    ("jwt_token", re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("bearer_secret", re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]{20,}=*")),
    ("generic_secret_kv", re.compile(r"(?i)(api[_-]?key|secret[_-]?key|password|jwt[_-]?secret)\s*[:=]\s*['\"]?([A-Za-z0-9_\-!@#$%^&*]{8,})['\"]?")),
]


class SecretsManager:
    """Vault abstraction with deterministic redaction for logs, traces, and outputs."""

    def __init__(self) -> None:
        self._settings = get_settings()

    def get_secret(self, name: str) -> str:
        """Retrieve a secret strictly by logical name."""
        mapping = {
            "OPENAI_API_KEY": self._settings.openai_api_key,
            "GEMINI_API_KEY": self._settings.gemini_api_key,
            "JWT_SECRET": self._settings.jwt_secret,
            "LANGFUSE_PUBLIC_KEY": self._settings.langfuse_public_key,
            "LANGFUSE_SECRET_KEY": self._settings.langfuse_secret_key,
        }
        return mapping.get(name) or os.environ.get(name, "")

    def known_secret_values(self) -> list[str]:
        candidates = [
            self._settings.openai_api_key,
            self._settings.gemini_api_key,
            self._settings.jwt_secret,
            self._settings.langfuse_secret_key,
            self._settings.default_owner_password,
            self._settings.default_reviewer_password,
        ]
        return [c for c in candidates if c and len(c) >= 8]

    def redact_text(self, text: str) -> tuple[str, list[str]]:
        """Redact any known secrets or secret-shaped tokens from text."""
        if not text:
            return text, []

        redacted = text
        matches: list[str] = []

        for secret_val in self.known_secret_values():
            if secret_val in redacted:
                redacted = redacted.replace(secret_val, "[REDACTED_SECRET]")
                matches.append("vault_secret_exact")

        for name, pattern in SECRET_PATTERNS:
            if pattern.search(redacted):
                redacted = pattern.sub(f"[REDACTED:{name.upper()}]", redacted)
                matches.append(name)

        return redacted, sorted(set(matches))

    def redact_dict(self, payload: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for k, v in payload.items():
            lower_k = k.lower()
            if any(tok in lower_k for tok in ("secret", "password", "api_key", "token", "authorization")):
                clean[k] = "[REDACTED]"
            elif isinstance(v, str):
                clean[k], _ = self.redact_text(v)
            elif isinstance(v, dict):
                clean[k] = self.redact_dict(v)
            else:
                clean[k] = v
        return clean

    def health_summary(self) -> dict[str, Any]:
        return {
            "openai_configured": bool(self._settings.openai_api_key),
            "gemini_configured": bool(self._settings.gemini_api_key),
            "langfuse_configured": bool(
                self._settings.langfuse_public_key and self._settings.langfuse_secret_key
            ),
            "otel_otlp_configured": bool(self._settings.otel_exporter_otlp_endpoint),
            "jwt_secret_is_custom": self._settings.jwt_secret
            != "resumeai-dev-secret-change-in-production-7f9a2b4c8e1d",
            "sandbox_env_isolation": True,
        }


_secrets_mgr: SecretsManager | None = None


def get_secrets_manager() -> SecretsManager:
    global _secrets_mgr
    if _secrets_mgr is None:
        _secrets_mgr = SecretsManager()
    return _secrets_mgr
