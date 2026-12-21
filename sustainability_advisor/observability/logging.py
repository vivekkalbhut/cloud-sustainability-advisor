"""Structured JSON logging formatted for Google Cloud Logging with automatic PII scrubbing.

Replaces unstructured `print()` statements with machine-parseable JSON log entries
containing Cloud Logging `severity`, UTC timestamp, OpenTelemetry `trace_id`/`span_id`,
service metadata, and active PII redaction across every logged field.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.observability.pii_redaction import get_pii_redactor
from sustainability_advisor.observability.tracing import get_current_trace_context

try:
    import structlog

    _HAS_STRUCTLOG = True
except ImportError:  # pragma: no cover - stdlib JSON logger fallback in minimal environments
    _HAS_STRUCTLOG = False
    structlog = None  # type: ignore[assignment]

_MEMORY_SINK: list[dict[str, Any]] | None = None
_LOGGING_CONFIGURED = False


def attach_memory_sink() -> list[dict[str, Any]]:
    """Capture structured JSON log dicts in memory (useful for unit tests & eval assertions)."""
    global _MEMORY_SINK
    _MEMORY_SINK = []
    return _MEMORY_SINK


def clear_memory_sink() -> None:
    """Detach and clear the in-memory log sink."""
    global _MEMORY_SINK
    _MEMORY_SINK = None


def _enrich_and_scrub(
    logger_name: str,
    level_name: str,
    event_dict: dict[str, Any],
    settings: AppSettings,
) -> dict[str, Any]:
    """Attach Cloud Logging metadata + OTel trace correlation and scrub all PII."""
    redactor = get_pii_redactor()
    trace_ctx = get_current_trace_context()

    enriched: dict[str, Any] = {
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "severity": level_name.upper(),
        "logger": logger_name,
        "service": settings.app_name,
        "environment": settings.app_env,
        "trace_id": trace_ctx["trace_id"],
        "span_id": trace_ctx["span_id"],
    }
    if settings.gcp_project_id and trace_ctx["trace_id"]:
        enriched["logging.googleapis.com/trace"] = (
            f"projects/{settings.gcp_project_id}/traces/{trace_ctx['trace_id']}"
        )
        enriched["logging.googleapis.com/spanId"] = trace_ctx["span_id"]

    # Scrub event message, sensitive key names (e.g. api_key/token), and nested values.
    scrubbed_event = redactor.redact_structure(event_dict)
    for key, value in scrubbed_event.items():
        if key in {"timestamp", "severity"}:
            continue
        enriched[key] = value

    if _MEMORY_SINK is not None:
        _MEMORY_SINK.append(dict(enriched))
    return enriched


def configure_logging(settings: AppSettings | None = None) -> str:
    """Initialize process-wide structured JSON logging with PII & trace processors."""
    global _LOGGING_CONFIGURED
    cfg = settings or get_settings()
    numeric_level = getattr(logging, cfg.log_level.upper(), logging.INFO)

    if _HAS_STRUCTLOG:
        def _cloud_and_pii_processor(
            logger: Any, method_name: str, event_dict: dict[str, Any]
        ) -> dict[str, Any]:
            name = getattr(logger, "name", "sustainability_advisor")
            return _enrich_and_scrub(name, method_name, event_dict, cfg)

        structlog.configure(
            processors=[
                structlog.contextvars.merge_contextvars,
                structlog.processors.StackInfoRenderer(),
                structlog.processors.format_exc_info,
                _cloud_and_pii_processor,
                structlog.processors.JSONRenderer(sort_keys=True),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
            logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
            cache_logger_on_first_use=False,
        )
        _LOGGING_CONFIGURED = True
        return "structlog_json"

    # Stdlib structured JSON handler fallback (identical JSON schema & PII redaction).
    root = logging.getLogger("sustainability_advisor")
    root.setLevel(numeric_level)
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(handler)
        root.propagate = False
    _LOGGING_CONFIGURED = True
    return "stdlib_json"


class _StructuredFallbackLogger:
    """Minimal structlog-compatible interface backed by Python's stdlib JSON logging."""

    def __init__(self, name: str, settings: AppSettings) -> None:
        self._name = name
        self._settings = settings
        self._logger = logging.getLogger(name)

    def _emit(self, level_name: str, event: str, **kwargs: Any) -> None:
        level_no = getattr(logging, level_name.upper(), logging.INFO)
        if not self._logger.isEnabledFor(level_no):
            return
        payload = _enrich_and_scrub(
            self._name,
            level_name,
            {"event": event, **kwargs},
            self._settings,
        )
        self._logger.log(level_no, json.dumps(payload, sort_keys=True, default=str))

    def debug(self, event: str, **kwargs: Any) -> None:
        self._emit("DEBUG", event, **kwargs)

    def info(self, event: str, **kwargs: Any) -> None:
        self._emit("INFO", event, **kwargs)

    def warning(self, event: str, **kwargs: Any) -> None:
        self._emit("WARNING", event, **kwargs)

    def error(self, event: str, **kwargs: Any) -> None:
        self._emit("ERROR", event, **kwargs)


def get_logger(name: str = "sustainability_advisor") -> Any:
    """Return a structured JSON logger bound to `name`."""
    if not _LOGGING_CONFIGURED:
        configure_logging()
    if _HAS_STRUCTLOG:
        return structlog.get_logger(name)
    return _StructuredFallbackLogger(name, get_settings())
