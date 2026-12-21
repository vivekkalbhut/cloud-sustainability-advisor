"""HITL Executive Report Publisher and end-to-end Sequential Assessment Pipeline.

Wires together:
1. `DiscoveryAndBenchmarkStage` (`ParallelAgent` — Flash)
2. `SavingsStrategyArchitect` (`LlmAgent` — Pro)
3. `ReportQualityRefinementLoop` (`LoopAgent` — Flash Critic + Pro Reviser)
4. `ExecutiveReportPublisher` (`LlmAgent` — Flash + ADK HITL `ToolConfirmation` + non-blocking
   `AsyncMemoryConsolidator` triggered in `after_agent_callback`).
"""

from __future__ import annotations

from typing import Any

from sustainability_advisor.agents.analysts import build_discovery_parallel_stage
from sustainability_advisor.agents.architect import build_savings_architect
from sustainability_advisor.agents.critic import build_refinement_loop
from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.memory.async_memory import AsyncMemoryConsolidator
from sustainability_advisor.observability.logging import get_logger
from sustainability_advisor.prompts.constitutions import EXECUTIVE_REPORT_PUBLISHER_INSTRUCTION
from sustainability_advisor.tools.report_publisher import build_publish_report_tool

_logger = get_logger("sustainability_advisor.agents.publisher")


def _make_async_memory_callback(consolidator: AsyncMemoryConsolidator) -> Any:
    """Create an `after_agent_callback` firing non-blocking background memory consolidation."""

    async def schedule_post_assessment_memory(callback_context: Any) -> None:
        state = getattr(callback_context, "state", {}) or {}
        draft = str(state.get("executive_report_draft", "")).strip()
        baseline = str(state.get("onprem_baseline_summary", "")).strip()
        if not draft and not baseline:
            return

        session = getattr(callback_context, "session", None)
        user_id = str(getattr(session, "user_id", "default_user"))
        session_id = str(getattr(session, "id", "unknown_session"))
        org_name = str(state.get("organization_name", "Synthetic Enterprise Organization"))
        preferred_regions = list(state.get("recommended_gcp_regions", []))

        summary = (
            f"Baseline: {baseline[:350]} | Report Summary: {draft[:450]}"
            if baseline
            else draft[:800]
        )

        # Fire-and-forget background task so user response returns immediately.
        consolidator.schedule_consolidation(
            user_id=user_id,
            organization_name=org_name,
            summary=summary,
            preferred_gcp_regions=preferred_regions,
            tags=["sustainability_assessment", "onprem_vs_gcp"],
            session_id=session_id,
            adk_session=session,
        )
        _logger.info(
            "async_memory_task_scheduled",
            user_id=user_id,
            session_id=session_id,
            pending_tasks=consolidator.pending_task_count,
        )
        return None

    return schedule_post_assessment_memory


def build_report_publisher(
    router: ModelRouter,
    memory_consolidator: AsyncMemoryConsolidator,
) -> Any:
    """Build the HITL-gated `ExecutiveReportPublisher` with async memory consolidation."""
    from google.adk.agents import LlmAgent
    from google.genai import types as genai_types

    selection = router.for_role(TaskRole.REPORT_PUBLISHER)
    return LlmAgent(
        name="executive_report_publisher",
        model=selection.model_name,
        description=(
            "Packages the critic-approved executive sustainability report and requests explicit "
            "human-in-the-loop (HITL) approval before exporting report artifacts."
        ),
        instruction=EXECUTIVE_REPORT_PUBLISHER_INSTRUCTION,
        tools=[build_publish_report_tool()],
        after_agent_callback=_make_async_memory_callback(memory_consolidator),
        output_key="publication_result",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=selection.temperature,
        ),
    )


def build_assessment_pipeline(
    router: ModelRouter,
    memory_consolidator: AsyncMemoryConsolidator,
) -> Any:
    """Assemble the full 4-stage `SequentialAgent` sustainability assessment workflow."""
    from google.adk.agents import SequentialAgent

    discovery_stage = build_discovery_parallel_stage(router)
    architect_stage = build_savings_architect(router)
    refinement_stage = build_refinement_loop(router, max_iterations=2)
    publisher_stage = build_report_publisher(router, memory_consolidator)

    return SequentialAgent(
        name="assessment_pipeline",
        description=(
            "End-to-end sustainability assessment pipeline: Parallel Discovery -> Pro Savings "
            "Architect -> Critic/Reviser Refinement Loop -> HITL Report Publisher."
        ),
        sub_agents=[
            discovery_stage,
            architect_stage,
            refinement_stage,
            publisher_stage,
        ],
    )
