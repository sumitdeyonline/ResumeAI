"""OpenTelemetry SDK instrumentation with SQLite persistence + optional OTLP HTTP export."""

from __future__ import annotations

from typing import Any, Sequence

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult

from app.config import get_settings
from app.db import dumps_json, get_db, utc_now_iso
from app.security.secrets_manager import get_secrets_manager


class SQLiteSpanExporter(SpanExporter):
    """Exports every OpenTelemetry span into SQLite for instant React Dashboard inspection."""

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        db = get_db()
        secrets = get_secrets_manager()
        try:
            with db.session() as conn:
                for span in spans:
                    ctx = span.get_span_context()
                    trace_id = f"{ctx.trace_id:032x}"
                    span_id = f"{ctx.span_id:016x}"
                    parent_id = f"{span.parent.span_id:016x}" if span.parent else ""
                    start_ns = span.start_time or 0
                    end_ns = span.end_time or start_ns
                    duration_ms = round((end_ns - start_ns) / 1_000_000.0, 3)

                    attrs: dict[str, Any] = {}
                    if span.attributes:
                        for k, v in span.attributes.items():
                            attrs[str(k)] = v
                    attrs = secrets.redact_dict(attrs)

                    events = [
                        {
                            "name": ev.name,
                            "timestamp": ev.timestamp,
                            "attributes": secrets.redact_dict(dict(ev.attributes or {})),
                        }
                        for ev in (span.events or [])
                    ]

                    status_name = span.status.status_code.name if span.status else "UNSET"
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO spans (
                            span_id, trace_id, parent_span_id, name,
                            start_time_ns, end_time_ns, duration_ms,
                            status, attributes_json, events_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            span_id,
                            trace_id,
                            parent_id,
                            span.name,
                            start_ns,
                            end_ns,
                            duration_ms,
                            status_name,
                            dumps_json(attrs),
                            dumps_json(events),
                            utc_now_iso(),
                        ),
                    )
            return SpanExportResult.SUCCESS
        except Exception:
            return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        return None


_initialized = False


def init_telemetry() -> trace.Tracer:
    global _initialized
    settings = get_settings()
    if not _initialized:
        resource = Resource.create({"service.name": settings.otel_service_name})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(SimpleSpanProcessor(SQLiteSpanExporter()))

        if settings.otel_exporter_otlp_endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                otlp_exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
                provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
            except Exception:
                pass

        trace.set_tracer_provider(provider)
        _initialized = True

    return trace.get_tracer(settings.otel_service_name)


def get_tracer() -> trace.Tracer:
    return init_telemetry()
