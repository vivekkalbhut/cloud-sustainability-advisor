"""Observability primitives: PII redaction, structured JSON logging, and OpenTelemetry tracing."""

from sustainability_advisor.observability.logging import (
    attach_memory_sink,
    clear_memory_sink,
    configure_logging,
    get_logger,
)
from sustainability_advisor.observability.pii_redaction import (
    PiiRedactor,
    RedactionResult,
    get_pii_redactor,
)
from sustainability_advisor.observability.tracing import (
    configure_tracing,
    get_current_trace_context,
    get_recorded_spans,
    reset_recorded_spans,
    traced_span,
)

__all__ = [
    "PiiRedactor",
    "RedactionResult",
    "attach_memory_sink",
    "clear_memory_sink",
    "configure_logging",
    "configure_tracing",
    "get_current_trace_context",
    "get_logger",
    "get_pii_redactor",
    "get_recorded_spans",
    "reset_recorded_spans",
    "traced_span",
]
