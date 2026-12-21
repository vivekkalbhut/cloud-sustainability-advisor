"""Tests for PII redaction, structured JSON logging, OpenTelemetry spans, and Intent vs. Outcome."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sustainability_advisor.config.settings import AppSettings
from sustainability_advisor.observability.logging import (
    attach_memory_sink,
    clear_memory_sink,
    configure_logging,
    get_logger,
)
from sustainability_advisor.observability.pii_redaction import PiiRedactor
from sustainability_advisor.observability.tracing import (
    configure_tracing,
    get_recorded_spans,
    reset_recorded_spans,
    traced_span,
)
from sustainability_advisor.plugins.observability import ObservabilityPlugin


def test_pii_redactor_scrubs_all_sensitive_patterns_and_dict_keys() -> None:
    redactor = PiiRedactor(AppSettings(enable_cloud_dlp=False))
    raw = (
        "Email lead@northstar.example, phone (555) 111-2222, SSN 123-45-6789, "
        "utility account #UT-99887766, IP 192.168.10.42, token AIzaSyFakeKey1234567890123456"
    )
    result = redactor.redact_text(raw)
    assert result.redaction_count >= 6
    for sensitive in ("lead@northstar.example", "555", "123-45-6789", "UT-99887766", "192.168.10.42", "AIzaSy"):
        assert sensitive not in result.sanitized_text

    scrubbed_dict = redactor.redact_structure({"api_key": "raw-secret", "contact": "lead@northstar.example"})
    assert scrubbed_dict["api_key"] == "[REDACTED_SECRET_FIELD]"
    assert scrubbed_dict["contact"] == "[REDACTED_EMAIL]"


def test_pii_redactor_uses_cloud_dlp_when_enabled() -> None:
    mock_dlp = MagicMock()
    resp = MagicMock()
    resp.item.value = "User [EMAIL_ADDRESS] meter UT-12345678"
    resp.overview.transformation_summaries = []
    mock_dlp.deidentify_content.return_value = resp

    redactor = PiiRedactor(
        AppSettings(enable_cloud_dlp=True, gcp_project_id="synthetic-gcp-proj"),
        dlp_client=mock_dlp,
    )
    result = redactor.redact_text("User alice@example.com meter UT-12345678")
    assert result.backend == "cloud_dlp+local_regex"
    assert "UT-12345678" not in result.sanitized_text
    assert mock_dlp.deidentify_content.call_count == 1


def test_structured_json_logging_correlates_spans_and_scrubs_pii() -> None:
    configure_tracing(force_in_memory=True)
    reset_recorded_spans()
    configure_logging()
    sink = attach_memory_sink()
    try:
        logger = get_logger("sustainability_advisor.tests")
        with traced_span("root.assessment", {"contact": "ops@northstar.example"}):
            with traced_span("tool.calc", {"servers": 100}):
                logger.info("calc_ran", email="ops@northstar.example", api_key="secret-xyz")

        spans = get_recorded_spans()
        assert len(spans) == 2
        assert spans[0]["trace_id"] == spans[1]["trace_id"]
        assert spans[0]["parent_span_id"] == spans[1]["span_id"]
        assert "ops@northstar.example" not in str(spans[1]["attributes"])

        assert len(sink) == 1
        assert sink[0]["severity"] == "INFO"
        assert sink[0]["trace_id"] == spans[1]["trace_id"]
        assert sink[0]["email"] == "[REDACTED_EMAIL]"
        assert sink[0]["api_key"] == "[REDACTED_SECRET_FIELD]"
    finally:
        clear_memory_sink()


@pytest.mark.asyncio
async def test_observability_plugin_captures_intent_vs_outcome_and_recovers_exceptions() -> None:
    plugin = ObservabilityPlugin()
    ctx = SimpleNamespace(
        agent_name="onprem_emissions_analyst",
        invocation_id="inv-test-1",
        session=SimpleNamespace(id="sess-test-1"),
        state={},
    )
    tool_stub = SimpleNamespace(name="estimate_onprem_datacenter_emissions")

    await plugin.before_tool_callback(
        tool=tool_stub,
        tool_args={"server_count": 150, "contact": "admin@northstar.example"},
        tool_context=ctx,
    )
    await plugin.after_tool_callback(
        tool=tool_stub,
        tool_args={"server_count": 150},
        tool_context=ctx,
        result={"status": "success"},
    )

    # Test unhandled tool exception turns into guided recovery payload
    await plugin.before_tool_callback(tool=tool_stub, tool_args={}, tool_context=ctx)
    fallback = await plugin.on_tool_error_callback(
        tool=tool_stub,
        tool_args={},
        tool_context=ctx,
        error=RuntimeError("boom for admin@northstar.example"),
    )
    assert fallback is not None and fallback["status"] == "error"
    assert len(plugin.audit_records) == 4
    assert plugin.audit_records[0]["event_type"] == "tool_intent"
    assert plugin.audit_records[1]["event_type"] == "tool_outcome"
    assert plugin.audit_records[0]["intent_id"] == plugin.audit_records[1]["intent_id"]
    assert plugin.audit_records[1]["matched_intent"] is True
    assert plugin.audit_records[3]["matched_intent"] is False
    assert "admin@northstar.example" not in str(plugin.audit_records)
