"""Strategic Model Routing for cost-efficient and high-accuracy multi-agent execution.

Routes high-frequency, low-latency tasks (intent triage, structured tool orchestration,
benchmark retrieval, checklist auditing, and history compaction) to the Fast tier
(`gemini-2.5-flash`), while reserving the Reasoning tier (`gemini-2.5-pro`) for
multi-scenario sustainability modeling, trade-off synthesis, and C-suite executive reports.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from sustainability_advisor.config.settings import AppSettings, get_settings


class ModelTier(str, Enum):
    """Logical model capability and cost/latency tiers."""

    FAST = "fast"
    REASONING = "reasoning"


class TaskComplexity(str, Enum):
    """Dynamic complexity classification for ad-hoc routing decisions."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TaskRole(str, Enum):
    """Specialist agent and background-worker roles in the sustainability workflow."""

    COORDINATOR = "coordinator"
    ONPREM_ANALYST = "onprem_emissions_analyst"
    CLOUD_BENCHMARK_SCOUT = "cloud_region_benchmark_scout"
    SAVINGS_ARCHITECT = "savings_strategy_architect"
    SUSTAINABILITY_CRITIC = "sustainability_critic"
    REPORT_REVISER = "report_reviser"
    REPORT_PUBLISHER = "executive_report_publisher"
    EVENT_COMPACTION_SUMMARIZER = "event_compaction_summarizer"


@dataclass(frozen=True)
class ModelSelection:
    """Auditable model routing decision returned by `ModelRouter`."""

    role: str
    tier: ModelTier
    model_name: str
    temperature: float
    rationale: str


_ROLE_ROUTING_POLICY: dict[TaskRole, tuple[ModelTier, float, str]] = {
    TaskRole.COORDINATOR: (
        ModelTier.FAST,
        0.1,
        "Low-latency user intent classification, intake clarification, and pipeline delegation.",
    ),
    TaskRole.ONPREM_ANALYST: (
        ModelTier.FAST,
        0.0,
        "Deterministic extraction of data center parameters and tool invocation.",
    ),
    TaskRole.CLOUD_BENCHMARK_SCOUT: (
        ModelTier.FAST,
        0.0,
        "Parallel RAG benchmark retrieval and structured GCP regional carbon lookup.",
    ),
    TaskRole.SAVINGS_ARCHITECT: (
        ModelTier.REASONING,
        0.2,
        "Multi-scenario modeling (Lift-and-Shift vs. Cloud-Optimized) and executive synthesis.",
    ),
    TaskRole.SUSTAINABILITY_CRITIC: (
        ModelTier.FAST,
        0.0,
        "Fast, deterministic rubric audit verifying math grounding, disclaimers, and PII safety.",
    ),
    TaskRole.REPORT_REVISER: (
        ModelTier.REASONING,
        0.2,
        "High-precision executive narrative revision addressing critic feedback.",
    ),
    TaskRole.REPORT_PUBLISHER: (
        ModelTier.FAST,
        0.0,
        "Structured packaging of approved report payload for HITL confirmation and export.",
    ),
    TaskRole.EVENT_COMPACTION_SUMMARIZER: (
        ModelTier.FAST,
        0.0,
        "Cost-efficient rolling summarization of conversation history to prevent context bloat.",
    ),
}


class ModelRouter:
    """Resolves the optimal Gemini model for each agent role or dynamic task complexity."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._settings = settings or get_settings()

    def _model_for_tier(self, tier: ModelTier) -> str:
        if tier == ModelTier.REASONING:
            return self._settings.model_reasoning
        return self._settings.model_fast

    def for_role(self, role: TaskRole) -> ModelSelection:
        """Return the strategic model selection for a named agent/system role."""
        tier, temperature, rationale = _ROLE_ROUTING_POLICY[role]
        return ModelSelection(
            role=role.value,
            tier=tier,
            model_name=self._model_for_tier(tier),
            temperature=temperature,
            rationale=rationale,
        )

    def select_for_complexity(
        self,
        complexity: TaskComplexity,
        *,
        multi_region_tradeoff: bool = False,
        executive_synthesis: bool = False,
    ) -> ModelSelection:
        """Dynamically route a request based on complexity and synthesis requirements."""
        requires_reasoning = (
            complexity == TaskComplexity.HIGH or multi_region_tradeoff or executive_synthesis
        )
        tier = ModelTier.REASONING if requires_reasoning else ModelTier.FAST
        rationale = (
            "Escalated to reasoning tier for multi-region trade-off analysis or executive report synthesis."
            if requires_reasoning
            else "Handled on fast tier for low-latency structured extraction or routine Q&A."
        )
        return ModelSelection(
            role=f"dynamic:{complexity.value}",
            tier=tier,
            model_name=self._model_for_tier(tier),
            temperature=0.2 if requires_reasoning else 0.0,
            rationale=rationale,
        )

    def routing_table(self) -> dict[str, dict[str, str | float]]:
        """Export the full role-to-model routing matrix for observability and diagnostics."""
        return {
            role.value: {
                "tier": (sel := self.for_role(role)).tier.value,
                "model": sel.model_name,
                "temperature": sel.temperature,
                "rationale": sel.rationale,
            }
            for role in TaskRole
        }
