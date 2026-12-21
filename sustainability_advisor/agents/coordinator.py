"""Root CoordinatorAgent handling intake, memory recall, quick Q&A, and pipeline routing."""

from __future__ import annotations

from typing import Any

from sustainability_advisor.agents.publisher import build_assessment_pipeline
from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.memory.async_memory import AsyncMemoryConsolidator
from sustainability_advisor.prompts.constitutions import COORDINATOR_INSTRUCTION
from sustainability_advisor.tools.benchmark_retriever import retrieve_sustainability_benchmarks
from sustainability_advisor.tools.gcp_calculator import recommend_low_carbon_gcp_regions


def _build_memory_recall_tool(consolidator: AsyncMemoryConsolidator) -> Any:
    """Create a descriptive long-term memory recall tool bound to `consolidator`."""

    def recall_organization_memory(
        query: str = "",
        limit: int = 3,
        tool_context: Any | None = None,
    ) -> dict[str, Any]:
        """Recall prior PII-scrubbed sustainability assessments for the current user across sessions.

        Queries persistent long-term memory (local SQLite or Vertex AI Memory Bank) to retrieve
        previously modeled data center baselines, target GCP regions, and organization profiles.

        Args:
            query: Optional keyword filter (e.g., organization name or GCP region ID).
            limit: Maximum number of prior memory records to return (1 to 10, default 3).
            tool_context: ADK ``ToolContext`` injected automatically by the runtime.

        Returns:
            Dictionary containing matching sanitized memory records and count.
        """
        bounded_limit = max(1, min(int(limit), 10))
        session = getattr(tool_context, "session", None) if tool_context else None
        user_id = str(getattr(session, "user_id", "default_user"))
        facts = consolidator.recall_memories(
            user_id=user_id,
            query=query.strip() or None,
            limit=bounded_limit,
        )
        return {
            "status": "success",
            "user_id": user_id,
            "match_count": len(facts),
            "memories": [
                {
                    "organization_name": f.organization_name,
                    "preferred_gcp_regions": f.preferred_gcp_regions,
                    "summary": f.summary,
                    "updated_at_utc": f.updated_at_utc,
                }
                for f in facts
            ],
        }

    return recall_organization_memory


def build_coordinator_agent(
    router: ModelRouter,
    memory_consolidator: AsyncMemoryConsolidator,
) -> Any:
    """Build the root `CoordinatorAgent` orchestrating direct Q&A and full assessments."""
    from google.adk.agents import LlmAgent
    from google.genai import types as genai_types

    coord_sel = router.for_role(TaskRole.COORDINATOR)
    assessment_pipeline = build_assessment_pipeline(router, memory_consolidator)
    recall_tool = _build_memory_recall_tool(memory_consolidator)

    return LlmAgent(
        name="greenshift_coordinator",
        model=coord_sel.model_name,
        description=(
            "GreenShift Cloud Sustainability Advisor root coordinator. Answers quick GCP carbon "
            "and methodology questions directly, recalls prior organization assessments, and "
            "delegates complete on-prem vs. GCP executive reports to `assessment_pipeline`."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        tools=[
            recommend_low_carbon_gcp_regions,
            retrieve_sustainability_benchmarks,
            recall_tool,
        ],
        sub_agents=[assessment_pipeline],
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=coord_sel.temperature,
        ),
    )
