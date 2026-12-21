"""Self-evaluation Critic & Reviser refinement loop (ADK `LoopAgent`).

Implements an automated self-evaluation guardrail:
- `SustainabilityCriticAgent` (Fast tier — Flash) audits the drafted executive report for
  numerical grounding, GHG Protocol dual Scope 2 reporting, disclaimer presence, zero PII,
  and 6-section executive completeness.
- When all checks pass, the critic invokes `approve_report_quality`, which sets
  `state["critic_approved"] = True` (unlocking the guardrail policy gate) AND
  `tool_context.actions.escalate = True` (immediately terminating the `LoopAgent`).
- If defects are found, `ReportReviserAgent` (Reasoning tier — Pro) repairs the draft and
  loops back for a verification pass (bounded by `max_iterations=2`).
"""

from __future__ import annotations

from typing import Any

from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.observability.logging import get_logger
from sustainability_advisor.prompts.constitutions import (
    REPORT_REVISER_INSTRUCTION,
    SUSTAINABILITY_CRITIC_INSTRUCTION,
)

_logger = get_logger("sustainability_advisor.agents.critic")


def approve_report_quality(
    audit_summary: str,
    numerical_grounding_passed: bool,
    dual_scope2_reporting_passed: bool,
    disclaimer_present: bool,
    pii_free: bool,
    tool_context: Any | None = None,
) -> dict[str, Any]:
    """Approve the Executive Sustainability Report draft and exit the critic refinement loop.

    Call this tool ONLY when ALL four verification booleans are ``True``. Approving unlocks
    the policy guardrail (`state["critic_approved"] = True`) and signals the ADK
    ``LoopAgent`` to escalate and proceed to human-in-the-loop publication.

    Args:
        audit_summary: Concise rationale confirming why all rubric/quality checks passed.
        numerical_grounding_passed: True if all tCO2e, MWh, CFE%, and EPA values match tool outputs.
        dual_scope2_reporting_passed: True if both Location-based and Market-based Scope 2 figures appear.
        disclaimer_present: True if methodology assumptions and the non-audit disclaimer are included.
        pii_free: True if zero personal emails, phone numbers, SSNs, or utility account IDs appear.
        tool_context: ADK ``ToolContext`` automatically injected by the runtime.

    Returns:
        Confirmation dictionary indicating approval and loop escalation, or a guided error
        if any verification gate was False.
    """
    failed_gates = [
        gate_name
        for gate_name, passed in (
            ("numerical_grounding_passed", numerical_grounding_passed),
            ("dual_scope2_reporting_passed", dual_scope2_reporting_passed),
            ("disclaimer_present", disclaimer_present),
            ("pii_free", pii_free),
        )
        if not passed
    ]

    if failed_gates:
        _logger.warning("critic_approval_rejected_failed_gates", failed_gates=failed_gates)
        return {
            "status": "error",
            "error_code": "INCOMPLETE_QUALITY_GATES",
            "message": f"Cannot approve report while quality gates failed: {failed_gates}.",
            "invalid_fields": failed_gates,
            "recovery_hint": (
                "Do NOT call `approve_report_quality` when any gate is False. Instead, output "
                "a numbered list of exact fixes for ReportReviserAgent."
            ),
            "retryable": False,
        }

    if tool_context is not None:
        state = getattr(tool_context, "state", None)
        if isinstance(state, dict):
            state["critic_approved"] = True
            state["critic_audit_summary"] = audit_summary
        actions = getattr(tool_context, "actions", None)
        if actions is not None:
            actions.escalate = True

    _logger.info("critic_report_approved", audit_summary=audit_summary)
    return {
        "status": "success",
        "approved": True,
        "escalated": True,
        "audit_summary": audit_summary,
    }


def build_refinement_loop(router: ModelRouter, *, max_iterations: int = 2) -> Any:
    """Build the ADK `LoopAgent` combining Flash Critic auditing and Pro report revision."""
    from google.adk.agents import LlmAgent, LoopAgent
    from google.genai import types as genai_types

    critic_sel = router.for_role(TaskRole.SUSTAINABILITY_CRITIC)
    reviser_sel = router.for_role(TaskRole.REPORT_REVISER)

    critic_agent = LlmAgent(
        name="sustainability_critic_agent",
        model=critic_sel.model_name,
        description=(
            "Self-evaluation auditor verifying factual grounding, dual Scope 2 reporting, "
            "non-audit disclaimer, and PII safety before HITL publication."
        ),
        instruction=SUSTAINABILITY_CRITIC_INSTRUCTION,
        tools=[approve_report_quality],
        output_key="critic_feedback",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=critic_sel.temperature,
        ),
    )

    reviser_agent = LlmAgent(
        name="report_reviser_agent",
        model=reviser_sel.model_name,
        description=(
            "Revises the Executive Sustainability Report draft whenever the critic identifies "
            "grounding, methodology, disclaimer, or completeness defects."
        ),
        instruction=REPORT_REVISER_INSTRUCTION,
        output_key="executive_report_draft",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=reviser_sel.temperature,
        ),
    )

    return LoopAgent(
        name="report_quality_refinement_loop",
        description=(
            "Iteratively audits and refines the executive report draft until approved by the "
            "critic (escalate=True) or max_iterations is reached."
        ),
        sub_agents=[critic_agent, reviser_agent],
        max_iterations=max_iterations,
    )
