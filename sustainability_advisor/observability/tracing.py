"""OpenTelemetry distributed tracing with Google Cloud Trace & local test exporters.

Links spans end-to-end across user request → Coordinator → Parallel analysts →
LLM calls → tool executions → background async memory consolidation, ensuring every
span attribute is scrubbed of PII before export.
"""

from __future__ import annotations

import secrets
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator

from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.observability.pii_redaction import get_pii_redactor

try:
    from opentelemetry import trace as otel_trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        SimpleSpanProcessor,
        SpanExporter,
    )
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import Status, StatusCode

    _HAS_OTEL = True
except ImportError:  # pragma: no cover - lightweight fallback when OTel is not installed locally
    _HAS_OTEL = False
    otel_trace = None  # type: ignore[assignment]


@dataclass
class FallbackSpanRecord:
    """Lightweight span representation used only when opentelemetry-sdk is unavailable."""

    name: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    start_time_utc: str
    end_time_utc: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "OK"
    error_message: str | None = None


_FALLBACK_ACTIVE_SPAN: ContextVar[FallbackSpanRecord | None] = ContextVar(
    "fallback_active_span", default=None
)
_FALLBACK_SPANS: list[FallbackSpanRecord] = []
_OTEL_MEMORY_EXPORTER: Any | None = None
_TRACING_CONFIGURED = False


def _sanitize_attributes(attributes: dict[str, Any] | None) -> dict[str, Any]:
    if not attributes:
        return {}
    redactor = get_pii_redactor()
    clean: dict[str, Any] = {}
    for key, val in attributes.items():
        if val is None:
            continue
        if isinstance(val, (bool, int, float)):
            clean[key] = val
        elif isinstance(val, str):
            clean[key] = redactor.redact_text(val).sanitized_text[:512]
        else:
            clean[key] = redactor.redact_text(str(val)).sanitized_text[:512]
    return clean


def configure_tracing(
    settings: AppSettings | None = None,
    *,
    force_in_memory: bool = False,
) -> str:
    """Configure OpenTelemetry TracerProvider for Cloud Trace, OTLP, or local in-memory export.

    Returns:
        A string describing the active tracing backend/exporter.
    """
    global _OTEL_MEMORY_EXPORTER, _TRACING_CONFIGURED
    cfg = settings or get_settings()

    if not _HAS_OTEL:
        _TRACING_CONFIGURED = True
        return "fallback_in_memory"

    resource = Resource.create(
        {
            "service.name": cfg.app_name,
            "service.version": "0.1.0",
            "deployment.environment": cfg.app_env,
        }
    )
    provider = TracerProvider(resource=resource)
    backend = "otel_in_memory"

    if not force_in_memory and cfg.enable_cloud_trace and cfg.gcp_project_id:
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            exporter: SpanExporter = CloudTraceSpanExporter(project_id=cfg.gcp_project_id)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            backend = "otel_gcp_cloud_trace"
        except Exception:  # noqa: BLE001
            # Fall back to in-memory exporter if Cloud Trace credentials are absent locally.
            _OTEL_MEMORY_EXPORTER = InMemorySpanExporter()
            provider.add_span_processor(SimpleSpanProcessor(_OTEL_MEMORY_EXPORTER))
            backend = "otel_in_memory_fallback"
    elif not force_in_memory and cfg.otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter(endpoint=cfg.otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            backend = "otel_otlp_http"
        except Exception:  # noqa: BLE001
            _OTEL_MEMORY_EXPORTER = InMemorySpanExporter()
            provider.add_span_processor(SimpleSpanProcessor(_OTEL_MEMORY_EXPORTER))
            backend = "otel_in_memory_fallback"
    else:
        _OTEL_MEMORY_EXPORTER = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(_OTEL_MEMORY_EXPORTER))
        backend = "otel_in_memory"

    otel_trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True
    return backend


def get_current_trace_context() -> dict[str, str]:
    """Return active `{trace_id, span_id}` hex strings for log/trace correlation."""
    if _HAS_OTEL:
        span = otel_trace.get_current_span()
        ctx = span.get_span_context() if span else None
        if ctx and ctx.is_valid:
            return {
                "trace_id": format(ctx.trace_id, "032x"),
                "span_id": format(ctx.span_id, "016x"),
            }
        return {"trace_id": "", "span_id": ""}

    active = _FALLBACK_ACTIVE_SPAN.get()
    if active is not None:
        return {"trace_id": active.trace_id, "span_id": active.span_id}
    return {"trace_id": "", "span_id": ""}


@contextmanager
def traced_span(
    name: str,
    attributes: dict[str, Any] | None = None,
    *,
    parent_trace_id: str | None = None,
) -> Iterator[Any]:
    """Create a PII-scrubbed OpenTelemetry child span (or fallback span in minimal envs)."""
    if not _TRACING_CONFIGURED:
        configure_tracing()

    clean_attrs = _sanitize_attributes(attributes)

    if _HAS_OTEL:
        tracer = otel_trace.get_tracer("sustainability_advisor")
        with tracer.start_as_current_span(name) as span:
            for key, val in clean_attrs.items():
                span.set_attribute(key, val)
            if parent_trace_id:
                span.set_attribute("linked.origin_trace_id", parent_trace_id)
            try:
                yield span
            except Exception as exc:
                span.set_status(Status(StatusCode.ERROR, str(exc)))
                span.record_exception(exc)
                raise
        return

    parent = _FALLBACK_ACTIVE_SPAN.get()
    trace_id = parent_trace_id or (parent.trace_id if parent else secrets.token_hex(16))
    parent_span_id = parent.span_id if parent else None
    record = FallbackSpanRecord(
        name=name,
        trace_id=trace_id,
        span_id=secrets.token_hex(8),
        parent_span_id=parent_span_id,
        start_time_utc=datetime.now(tz=timezone.utc).isoformat(),
        attributes=clean_attrs,
    )
    token = _FALLBACK_ACTIVE_SPAN.set(record)
    try:
        yield record
    except Exception as exc:
        record.status = "ERROR"
        record.error_message = get_pii_redactor().redact_text(str(exc)).sanitized_text
        raise
    finally:
        record.end_time_utc = datetime.now(tz=timezone.utc).isoformat()
        _FALLBACK_SPANS.append(record)
        _FALLBACK_ACTIVE_SPAN.reset(token)


def get_recorded_spans() -> list[dict[str, Any]]:
    """Return captured spans as normalized dicts (used in local diagnostics & tests)."""
    if _HAS_OTEL and _OTEL_MEMORY_EXPORTER is not None:
        normalized: list[dict[str, Any]] = []
        for sp in _OTEL_MEMORY_EXPORTER.get_finished_spans():
            ctx = sp.context
            parent = sp.parent
            normalized.append(
                {
                    "name": sp.name,
                    "trace_id": format(ctx.trace_id, "032x"),
                    "span_id": format(ctx.span_id, "016x"),
                    "parent_span_id": format(parent.span_id, "016x") if parent else None,
                    "attributes": dict(sp.attributes or {}),
                    "status": sp.status.status_code.name,
                }
            )
        return normalized

    return [
        {
            "name": sp.name,
            "trace_id": sp.trace_id,
            "span_id": sp.span_id,
            "parent_span_id": sp.parent_span_id,
            "attributes": dict(sp.attributes),
            "status": sp.status,
        }
        for sp in _FALLBACK_SPANS
    ]


def reset_recorded_spans() -> None:
    """Clear recorded in-memory spans between test runs."""
    if _HAS_OTEL and _OTEL_MEMORY_EXPORTER is not None:
        _OTEL_MEMORY_EXPORTER.clear()
    _FALLBACK_SPANS.clear()
