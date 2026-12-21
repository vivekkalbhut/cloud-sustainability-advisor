"""ADK Observability Plugin capturing Intent vs. Outcome logs and linked OpenTelemetry spans.

Hooks globally into every agent turn, LLM call, and tool execution across the multi-agent
pipeline:
- Before execution: logs the agent's explicit *intended* action & sanitized inputs, and
  starts a correlated OpenTelemetry span.
- After execution (or error): logs the *actual* outcome, elapsed latency, `matched_intent`
  boolean, and recovery hints, then closes the span.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sustainability_advisor.observability.logging import get_logger
from sustainability_advisor.observability.pii_redaction import get_pii_redactor
from sustainability_advisor.observability.tracing import get_current_trace_context, traced_span

try:
    from google.adk.plugins.base_plugin import BasePlugin
except ImportError:  # pragma: no cover - allows offline unit testing without google-adk installed

    class BasePlugin:  # type: ignore[no-redef]
        def __init__(self, name: str) -> None:
            self.name = name


_TOOL_INTENT_DESCRIPTIONS: dict[str, str] = {
    "estimate_onprem_datacenter_emissions": (
        "Compute baseline on-premises data center annual energy, water, Scope 2, and Scope 3 emissions."
    ),
    "recommend_low_carbon_gcp_regions": (
        "Rank publicly sourced Google Cloud regions by Carbon-Free Energy % and grid intensity."
    ),
    "estimate_gcp_region_carbon_footprint": (
        "Project annual GCP workload energy, water, and Scope 2/3 carbon footprint in target region."
    ),
    "calculate_migration_sustainability_savings": (
        "Compare Lift-and-Shift vs. Cloud-Optimized carbon, energy, water, cost, and EPA savings."
    ),
    "retrieve_sustainability_benchmarks": (
        "Query persistent sustainability methodology knowledge base for authoritative RAG citations."
    ),
    "publish_executive_sustainability_report": (
        "Export finalized executive sustainability report after explicit human confirmation (HITL)."
    ),
}


@dataclass
class _PendingExecution:
    intent_id: str
    intended_action: str
    started_at: float
    span_cm: Any | None = None


class ObservabilityPlugin(BasePlugin):
    """Global ADK plugin recording Intent vs. Outcome audit events and OTel spans."""

    def __init__(self, name: str = "sustainability_observability_plugin") -> None:
        super().__init__(name=name)
        self._logger = get_logger("sustainability_advisor.observability.plugin")
        self._redactor = get_pii_redactor()
        self._pending_tools: dict[str, _PendingExecution] = {}
        self._pending_agents: dict[str, _PendingExecution] = {}
        self._pending_models: dict[str, _PendingExecution] = {}
        self._seq = 0
        self.audit_records: list[dict[str, Any]] = []

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:04d}"

    def _extract_context_meta(self, ctx: Any) -> dict[str, str]:
        session = getattr(ctx, "session", None)
        return {
            "agent_name": str(getattr(ctx, "agent_name", "unknown_agent")),
            "invocation_id": str(getattr(ctx, "invocation_id", "unknown_invocation")),
            "session_id": str(getattr(session, "id", "unknown_session")),
        }

    def _record_audit(self, entry: dict[str, Any]) -> None:
        self.audit_records.append(self._redactor.redact_structure(entry))

    # ------------------------------------------------------------------
    # Agent Lifecycle: Intent vs. Outcome
    # ------------------------------------------------------------------

    async def before_agent_callback(
        self,
        *,
        agent: Any,
        callback_context: Any,
        **kwargs: Any,
    ) -> Any | None:
        meta = self._extract_context_meta(callback_context)
        agent_name = str(getattr(agent, "name", meta["agent_name"]))
        intent_id = self._next_id("agent")
        intended_action = f"Execute specialist agent '{agent_name}'"

        span_cm = traced_span(
            f"agent.{agent_name}",
            attributes={
                "agent.name": agent_name,
                "session.id": meta["session_id"],
                "invocation.id": meta["invocation_id"],
                "intent.id": intent_id,
            },
        )
        span_cm.__enter__()

        key = f"{meta['invocation_id']}:{agent_name}"
        self._pending_agents[key] = _PendingExecution(
            intent_id=intent_id,
            intended_action=intended_action,
            started_at=time.perf_counter(),
            span_cm=span_cm,
        )

        record = {
            "event_type": "agent_intent",
            "intent_id": intent_id,
            "agent_name": agent_name,
            "session_id": meta["session_id"],
            "invocation_id": meta["invocation_id"],
            "intended_action": intended_action,
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.info("agent_intent", **record)
        return None

    async def after_agent_callback(
        self,
        *,
        agent: Any,
        callback_context: Any,
        **kwargs: Any,
    ) -> Any | None:
        meta = self._extract_context_meta(callback_context)
        agent_name = str(getattr(agent, "name", meta["agent_name"]))
        key = f"{meta['invocation_id']}:{agent_name}"
        pending = self._pending_agents.pop(key, None)

        duration_ms = round((time.perf_counter() - pending.started_at) * 1000.0, 2) if pending else 0.0
        record = {
            "event_type": "agent_outcome",
            "intent_id": pending.intent_id if pending else "untracked",
            "agent_name": agent_name,
            "session_id": meta["session_id"],
            "invocation_id": meta["invocation_id"],
            "intended_action": pending.intended_action if pending else f"Execute '{agent_name}'",
            "actual_status": "completed",
            "matched_intent": True,
            "duration_ms": duration_ms,
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.info("agent_outcome", **record)

        if pending and pending.span_cm is not None:
            pending.span_cm.__exit__(None, None, None)
        return None

    # ------------------------------------------------------------------
    # LLM Lifecycle: Intent vs. Outcome
    # ------------------------------------------------------------------

    async def before_model_callback(
        self,
        *,
        callback_context: Any,
        llm_request: Any,
        **kwargs: Any,
    ) -> Any | None:
        meta = self._extract_context_meta(callback_context)
        model_name = str(getattr(llm_request, "model", "unknown_model"))
        contents = getattr(llm_request, "contents", []) or []
        intent_id = self._next_id("llm")

        span_cm = traced_span(
            f"llm.{model_name}",
            attributes={
                "llm.model": model_name,
                "agent.name": meta["agent_name"],
                "llm.message_count": len(contents),
            },
        )
        span_cm.__enter__()

        key = f"{meta['invocation_id']}:{meta['agent_name']}"
        self._pending_models[key] = _PendingExecution(
            intent_id=intent_id,
            intended_action=f"Invoke LLM '{model_name}' for '{meta['agent_name']}'",
            started_at=time.perf_counter(),
            span_cm=span_cm,
        )

        record = {
            "event_type": "llm_intent",
            "intent_id": intent_id,
            "agent_name": meta["agent_name"],
            "model_name": model_name,
            "message_count": len(contents),
            "session_id": meta["session_id"],
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.info("llm_intent", **record)
        return None

    async def after_model_callback(
        self,
        *,
        callback_context: Any,
        llm_response: Any,
        **kwargs: Any,
    ) -> Any | None:
        meta = self._extract_context_meta(callback_context)
        key = f"{meta['invocation_id']}:{meta['agent_name']}"
        pending = self._pending_models.pop(key, None)

        duration_ms = round((time.perf_counter() - pending.started_at) * 1000.0, 2) if pending else 0.0
        usage = getattr(llm_response, "usage_metadata", None)
        total_tokens = getattr(usage, "total_token_count", None) if usage else None
        error_code = getattr(llm_response, "error_code", None)

        record = {
            "event_type": "llm_outcome",
            "intent_id": pending.intent_id if pending else "untracked",
            "agent_name": meta["agent_name"],
            "actual_status": "error" if error_code else "success",
            "matched_intent": error_code is None,
            "duration_ms": duration_ms,
            "total_tokens": total_tokens,
            "session_id": meta["session_id"],
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.info("llm_outcome", **record)

        if pending and pending.span_cm is not None:
            pending.span_cm.__exit__(None, None, None)
        return None

    # ------------------------------------------------------------------
    # Tool Lifecycle: Explicit Intent vs. Actual Outcome Capture
    # ------------------------------------------------------------------

    async def before_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        meta = self._extract_context_meta(tool_context)
        tool_name = str(getattr(tool, "name", "unknown_tool"))
        intent_id = self._next_id("tool")
        intended_action = _TOOL_INTENT_DESCRIPTIONS.get(
            tool_name, f"Execute tool '{tool_name}'"
        )
        sanitized_args = self._redactor.redact_structure(tool_args)

        span_cm = traced_span(
            f"tool.{tool_name}",
            attributes={
                "tool.name": tool_name,
                "tool.intent_id": intent_id,
                "agent.name": meta["agent_name"],
                "session.id": meta["session_id"],
            },
        )
        span_cm.__enter__()

        key = f"{meta['invocation_id']}:{tool_name}"
        self._pending_tools[key] = _PendingExecution(
            intent_id=intent_id,
            intended_action=intended_action,
            started_at=time.perf_counter(),
            span_cm=span_cm,
        )

        record = {
            "event_type": "tool_intent",
            "intent_id": intent_id,
            "tool_name": tool_name,
            "intended_action": intended_action,
            "sanitized_args": sanitized_args,
            "agent_name": meta["agent_name"],
            "session_id": meta["session_id"],
            "invocation_id": meta["invocation_id"],
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.info("tool_intent", **record)
        return None

    async def after_tool_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        result: Any,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        meta = self._extract_context_meta(tool_context)
        tool_name = str(getattr(tool, "name", "unknown_tool"))
        key = f"{meta['invocation_id']}:{tool_name}"
        pending = self._pending_tools.pop(key, None)

        duration_ms = round((time.perf_counter() - pending.started_at) * 1000.0, 2) if pending else 0.0
        actual_status = "success"
        error_code = None
        recovery_hint = None

        if isinstance(result, dict):
            actual_status = str(result.get("status", "success"))
            error_code = result.get("error_code")
            recovery_hint = result.get("recovery_hint")

        matched_intent = actual_status in {"success", "awaiting_human_confirmation"}
        record = {
            "event_type": "tool_outcome",
            "intent_id": pending.intent_id if pending else "untracked",
            "tool_name": tool_name,
            "intended_action": pending.intended_action if pending else f"Execute '{tool_name}'",
            "actual_status": actual_status,
            "matched_intent": matched_intent,
            "error_code": error_code,
            "recovery_hint": recovery_hint,
            "duration_ms": duration_ms,
            "agent_name": meta["agent_name"],
            "session_id": meta["session_id"],
            "invocation_id": meta["invocation_id"],
            **get_current_trace_context(),
        }
        self._record_audit(record)
        log_fn = self._logger.info if matched_intent else self._logger.warning
        log_fn("tool_outcome", **record)

        if pending and pending.span_cm is not None:
            pending.span_cm.__exit__(None, None, None)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: Any,
        tool_args: dict[str, Any],
        tool_context: Any,
        error: Exception,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        meta = self._extract_context_meta(tool_context)
        tool_name = str(getattr(tool, "name", "unknown_tool"))
        key = f"{meta['invocation_id']}:{tool_name}"
        pending = self._pending_tools.pop(key, None)

        duration_ms = round((time.perf_counter() - pending.started_at) * 1000.0, 2) if pending else 0.0
        scrubbed_error = self._redactor.redact_text(str(error)).sanitized_text

        record = {
            "event_type": "tool_outcome",
            "intent_id": pending.intent_id if pending else "untracked",
            "tool_name": tool_name,
            "intended_action": pending.intended_action if pending else f"Execute '{tool_name}'",
            "actual_status": "unhandled_exception",
            "matched_intent": False,
            "error_type": type(error).__name__,
            "error_message": scrubbed_error,
            "duration_ms": duration_ms,
            "agent_name": meta["agent_name"],
            "session_id": meta["session_id"],
            "invocation_id": meta["invocation_id"],
            **get_current_trace_context(),
        }
        self._record_audit(record)
        self._logger.error("tool_outcome_exception", **record)

        if pending and pending.span_cm is not None:
            pending.span_cm.__exit__(type(error), error, error.__traceback__)

        # Return guided recovery payload instead of letting a raw traceback crash the agent.
        return {
            "status": "error",
            "tool_name": tool_name,
            "error_code": "UNEXPECTED_TOOL_EXCEPTION",
            "message": f"Tool '{tool_name}' encountered an unexpected error ({type(error).__name__}).",
            "recovery_hint": (
                "Verify tool parameters and retry once; if the issue persists, inform the user "
                "clearly without inventing numerical values."
            ),
            "retryable": True,
        }
