"""Real-time metrics storage and query helpers for the Observability Dashboard."""

from __future__ import annotations

import json
from typing import Any

from app.db import get_db, utc_now_iso
from app.observability.langfuse_client import get_langfuse_reporter
from app.config import get_settings


def record_trace_summary(
    *,
    trace_id: str,
    run_id: str,
    session_id: str,
    user_id: str,
    task_type: str,
    status: str,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    compacted_tokens_saved: int,
    total_latency_ms: float,
    total_cost_usd: float,
    eval_score: float,
    verification_passed: bool,
    error_count: int,
    langfuse_trace_url: str = "",
) -> None:
    db = get_db()
    db.execute(
        """
        INSERT OR REPLACE INTO traces (
            trace_id, run_id, session_id, user_id, task_type, status,
            provider, model, prompt_tokens, completion_tokens, total_tokens,
            compacted_tokens_saved, total_latency_ms, total_cost_usd,
            eval_score, verification_passed, error_count, langfuse_trace_url, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            trace_id,
            run_id,
            session_id,
            user_id,
            task_type,
            status,
            provider,
            model,
            prompt_tokens,
            completion_tokens,
            prompt_tokens + completion_tokens,
            compacted_tokens_saved,
            round(total_latency_ms, 2),
            round(total_cost_usd, 6),
            round(eval_score, 3),
            1 if verification_passed else 0,
            error_count,
            langfuse_trace_url,
            utc_now_iso(),
        ),
    )


def get_observability_summary() -> dict[str, Any]:
    db = get_db()
    settings = get_settings()
    agg = db.query_one(
        """
        SELECT
            COUNT(*) AS total_tasks,
            COALESCE(SUM(prompt_tokens), 0) AS total_prompt_tokens,
            COALESCE(SUM(completion_tokens), 0) AS total_completion_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(compacted_tokens_saved), 0) AS total_compacted_tokens_saved,
            COALESCE(AVG(total_latency_ms), 0.0) AS avg_latency_ms,
            COALESCE(SUM(total_cost_usd), 0.0) AS total_cost_usd,
            COALESCE(AVG(eval_score), 0.0) AS avg_eval_score,
            COALESCE(SUM(error_count), 0) AS total_errors,
            COALESCE(SUM(CASE WHEN verification_passed = 1 THEN 1 ELSE 0 END), 0) AS verified_tasks
        FROM traces
        """
    ) or {}

    step_latencies = db.query_all(
        """
        SELECT
            name AS step_name,
            COUNT(*) AS count,
            ROUND(AVG(duration_ms), 2) AS avg_ms,
            ROUND(MAX(duration_ms), 2) AS max_ms,
            SUM(CASE WHEN status = 'ERROR' THEN 1 ELSE 0 END) AS error_count
        FROM spans
        GROUP BY name
        ORDER BY avg_ms DESC
        """
    )

    recent_series = db.query_all(
        """
        SELECT
            trace_id, run_id, task_type, status, provider, model,
            prompt_tokens, completion_tokens, total_tokens, compacted_tokens_saved,
            total_latency_ms, total_cost_usd, eval_score, verification_passed,
            error_count, created_at
        FROM traces
        ORDER BY created_at DESC
        LIMIT 30
        """
    )

    total_tasks = int(agg.get("total_tasks", 0))
    verified_tasks = int(agg.get("verified_tasks", 0))

    return {
        "kpis": {
            "total_tasks": total_tasks,
            "total_prompt_tokens": int(agg.get("total_prompt_tokens", 0)),
            "total_completion_tokens": int(agg.get("total_completion_tokens", 0)),
            "total_tokens": int(agg.get("total_tokens", 0)),
            "total_compacted_tokens_saved": int(agg.get("total_compacted_tokens_saved", 0)),
            "avg_latency_ms": round(float(agg.get("avg_latency_ms", 0.0)), 2),
            "total_cost_usd": round(float(agg.get("total_cost_usd", 0.0)), 6),
            "avg_eval_score": round(float(agg.get("avg_eval_score", 0.0)), 3),
            "verification_pass_rate": round(verified_tasks / total_tasks, 3) if total_tasks else 1.0,
            "total_errors": int(agg.get("total_errors", 0)),
        },
        "step_latencies": step_latencies,
        "recent_traces": recent_series,
        "exporters": {
            "otel_service_name": settings.otel_service_name,
            "otel_sqlite_mirror": True,
            "otel_otlp_endpoint": settings.otel_exporter_otlp_endpoint or None,
            "langfuse": get_langfuse_reporter().status(),
        },
    }


def list_traces(limit: int = 50) -> list[dict[str, Any]]:
    db = get_db()
    return db.query_all(
        "SELECT * FROM traces ORDER BY created_at DESC LIMIT ?",
        (max(1, min(limit, 200)),),
    )


def get_trace_detail(trace_id: str) -> dict[str, Any] | None:
    db = get_db()
    trace_row = db.query_one("SELECT * FROM traces WHERE trace_id = ?", (trace_id,))
    spans = db.query_all(
        "SELECT * FROM spans WHERE trace_id = ? ORDER BY start_time_ns ASC",
        (trace_id,),
    )
    if not trace_row and not spans:
        return None

    parsed_spans = []
    min_start = min((s["start_time_ns"] for s in spans), default=0)
    for s in spans:
        parsed_spans.append(
            {
                "span_id": s["span_id"],
                "trace_id": s["trace_id"],
                "parent_span_id": s["parent_span_id"],
                "name": s["name"],
                "offset_ms": round((s["start_time_ns"] - min_start) / 1_000_000.0, 3),
                "duration_ms": s["duration_ms"],
                "status": s["status"],
                "attributes": json.loads(s["attributes_json"]),
                "events": json.loads(s["events_json"]),
            }
        )

    return {
        "trace": trace_row,
        "spans": parsed_spans,
    }
