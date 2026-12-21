"""Savings Strategy Architect agent (Reasoning tier — Gemini Pro).

Synthesizes parallel on-premises and cloud benchmark outputs, runs Lift-and-Shift vs.
Cloud-Optimized scenario comparisons across candidate GCP regions, and drafts a
boardroom-ready Executive Sustainability & Carbon Savings Report.
"""

from __future__ import annotations

from typing import Any

from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.prompts.constitutions import SAVINGS_ARCHITECT_INSTRUCTION
from sustainability_advisor.tools.gcp_calculator import estimate_gcp_region_carbon_footprint
from sustainability_advisor.tools.savings_calculator import (
    calculate_migration_sustainability_savings,
)


def build_savings_architect(router: ModelRouter) -> Any:
    """Build the Pro-tier `SavingsStrategyArchitect` LlmAgent."""
    from google.adk.agents import LlmAgent
    from google.genai import types as genai_types

    selection = router.for_role(TaskRole.SAVINGS_ARCHITECT)
    return LlmAgent(
        name="savings_strategy_architect",
        model=selection.model_name,
        description=(
            "Models Lift-and-Shift vs. Cloud-Optimized carbon, energy, water, and cost savings "
            "and drafts the 6-section Executive Sustainability Report."
        ),
        instruction=SAVINGS_ARCHITECT_INSTRUCTION,
        tools=[
            calculate_migration_sustainability_savings,
            estimate_gcp_region_carbon_footprint,
        ],
        output_key="executive_report_draft",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=selection.temperature,
        ),
    )
