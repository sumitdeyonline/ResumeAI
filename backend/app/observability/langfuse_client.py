"""Langfuse integration (SDK or Ingestion API) activated via .env credentials.

Gracefully operates in local-only mode when Langfuse keys are not configured.
"""

from __future__ import annotations

import base64
import uuid
from typing import Any

import httpx

from app.config import get_settings
from app.db import utc_now_iso


class LangfuseReporter:
    """Exports complete agent traces, generations, and eval scores to Langfuse when configured."""

    def __init__(self) -> None:
        self._settings = get_settings()

    @property
    def is_enabled(self) -> bool:
        return bool(self._settings.langfuse_public_key and self._settings.langfuse_secret_key)

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.is_enabled,
            "host": self._settings.langfuse_host,
            "mode": "cloud_or_self_hosted" if self.is_enabled else "local_sqlite_mirror",
        }

    def export_trace(
        self,
        *,
        trace_id: str,
        run_id: str,
        session_id: str,
        user_id: str,
        question: str,
        answer: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_cost_usd: float,
        eval_score: float,
        steps: list[dict[str, Any]],
    ) -> str:
        """Send trace + generation + verification score to Langfuse ingestion API."""
        if not self.is_enabled:
            return ""

        host = self._settings.langfuse_host.rstrip("/")
        auth_raw = f"{self._settings.langfuse_public_key}:{self._settings.langfuse_secret_key}".encode("utf-8")
        auth_b64 = base64.b64encode(auth_raw).decode("ascii")
        now = utc_now_iso()

        batch = [
            {
                "id": str(uuid.uuid4()),
                "timestamp": now,
                "type": "trace-create",
                "body": {
                    "id": trace_id,
                    "name": "resume-rag-agent-turn",
                    "sessionId": session_id,
                    "userId": user_id,
                    "input": {"question": question},
                    "output": {"answer": answer[:1500]},
                    "metadata": {"run_id": run_id, "steps": steps},
                },
            },
            {
                "id": str(uuid.uuid4()),
                "timestamp": now,
                "type": "generation-create",
                "body": {
                    "id": str(uuid.uuid4()),
                    "traceId": trace_id,
                    "name": "rag-synthesis",
                    "model": model,
                    "usage": {
                        "input": prompt_tokens,
                        "output": completion_tokens,
                        "total": prompt_tokens + completion_tokens,
                        "totalCost": total_cost_usd,
                    },
                },
            },
            {
                "id": str(uuid.uuid4()),
                "timestamp": now,
                "type": "score-create",
                "body": {
                    "id": str(uuid.uuid4()),
                    "traceId": trace_id,
                    "name": "work_verification_grounding",
                    "value": eval_score,
                },
            },
        ]

        try:
            with httpx.Client(timeout=4.0) as client:
                resp = client.post(
                    f"{host}/api/public/ingestion",
                    headers={
                        "Authorization": f"Basic {auth_b64}",
                        "Content-Type": "application/json",
                    },
                    json={"batch": batch},
                )
                if resp.status_code < 300:
                    return f"{host}/trace/{trace_id}"
        except Exception:
            pass
        return ""


_reporter: LangfuseReporter | None = None


def get_langfuse_reporter() -> LangfuseReporter:
    global _reporter
    if _reporter is None:
        _reporter = LangfuseReporter()
    return _reporter
