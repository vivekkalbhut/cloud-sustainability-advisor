"""Parallel discovery and benchmarking sub-agents (Fast tier — Gemini Flash).

Runs `OnPremEmissionsAnalyst` and `CloudRegionBenchmarkScout` concurrently inside an ADK
`ParallelAgent`, cutting discovery wall-clock latency nearly in half compared to running
on-premises calculation and cloud/RAG lookup sequentially.
"""

from __future__ import annotations

from typing import Any

from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.prompts.constitutions import (
    CLOUD_BENCHMARK_SCOUT_INSTRUCTION,
    ONPREM_ANALYST_INSTRUCTION,
)
from sustainability_advisor.tools.benchmark_retriever import retrieve_sustainability_benchmarks
from sustainability_advisor.tools.gcp_calculator import (
    estimate_gcp_region_carbon_footprint,
    recommend_low_carbon_gcp_regions,
)
from sustainability_advisor.tools.onprem_calculator import estimate_onprem_datacenter_emissions


def build_discovery_parallel_stage(router: ModelRouter) -> Any:
    """Build the ADK `ParallelAgent` executing on-prem analysis and cloud scouting concurrently."""
    from google.adk.agents import LlmAgent, ParallelAgent
    from google.genai import types as genai_types

    onprem_model = router.for_role(TaskRole.ONPREM_ANALYST)
    scout_model = router.for_role(TaskRole.CLOUD_BENCHMARK_SCOUT)

    onprem_analyst = LlmAgent(
        name="onprem_emissions_analyst",
        model=onprem_model.model_name,
        description=(
            "Extracts on-premises data center specifications and computes annual Scope 2, "
            "Scope 3 embodied carbon, electricity, water, and cost baselines."
        ),
        instruction=ONPREM_ANALYST_INSTRUCTION,
        tools=[estimate_onprem_datacenter_emissions],
        output_key="onprem_baseline_summary",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=onprem_model.temperature,
        ),
    )

    cloud_benchmark_scout = LlmAgent(
        name="cloud_region_benchmark_scout",
        model=scout_model.model_name,
        description=(
            "Ranks low-carbon Google Cloud regions and retrieves public GHG Protocol, CFE%, "
            "PUE, and ESG disclosure benchmarks from the persistent RAG store."
        ),
        instruction=CLOUD_BENCHMARK_SCOUT_INSTRUCTION,
        tools=[
            recommend_low_carbon_gcp_regions,
            estimate_gcp_region_carbon_footprint,
            retrieve_sustainability_benchmarks,
        ],
        output_key="cloud_benchmark_summary",
        generate_content_config=genai_types.GenerateContentConfig(
            temperature=scout_model.temperature,
        ),
    )

    return ParallelAgent(
        name="discovery_and_benchmark_stage",
        description=(
            "Runs on-premises baseline emissions analysis and GCP low-carbon region/benchmark "
            "scouting in parallel."
        ),
        sub_agents=[onprem_analyst, cloud_benchmark_scout],
    )
