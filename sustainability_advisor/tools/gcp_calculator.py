"""Tools for ranking low-carbon GCP regions and projecting GCP workload carbon footprints."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from sustainability_advisor.schemas.models import (
    GcpFootprintInput,
    GcpFootprintResult,
    RegionRecommendationInput,
    RegionRecommendationResult,
    ToolErrorResponse,
    format_validation_error,
)
from sustainability_advisor.tools._calculations import (
    DomainLookupError,
    compute_gcp_region_footprint,
    rank_gcp_regions,
)


def recommend_low_carbon_gcp_regions(
    geographic_zone: str = "all",
    min_cfe_pct: float = 0.0,
    require_low_co2_certified: bool = False,
    top_n: int = 5,
) -> dict[str, Any]:
    """Rank Google Cloud regions by Carbon-Free Energy (CFE%) and low grid carbon intensity.

    Consults the publicly sourced Google Cloud regional carbon dataset to surface the
    cleanest candidate regions matching geographic latency/residency preferences.

    Args:
        geographic_zone: Broad geographic filter. Valid values: ``"north_america"``,
            ``"europe"``, ``"asia_pacific"``, ``"south_america"``, or ``"all"``.
        min_cfe_pct: Optional minimum Carbon-Free Energy percentage threshold (``0.0`` to ``100.0``).
        require_low_co2_certified: When ``True``, filters strictly to regions carrying
            Google Cloud's Low-CO2 indicator.
        top_n: Maximum number of ranked regions to return (``1`` to ``18``, default ``5``).

    Returns:
        A validated ``RegionRecommendationResult`` dictionary with ranked GCP regions,
        CFE%, grid gCO2eq/kWh, effective market-based intensity, and Low-CO2 status.
        If filters eliminate all regions, returns a guided ``ToolErrorResponse`` advising
        how to relax the filter criteria.
    """
    tool_name = "recommend_low_carbon_gcp_regions"
    try:
        validated = RegionRecommendationInput(
            geographic_zone=geographic_zone,  # type: ignore[arg-type]
            min_cfe_pct=min_cfe_pct,
            require_low_co2_certified=require_low_co2_certified,
            top_n=top_n,
        )
    except ValidationError as exc:
        return format_validation_error(
            tool_name,
            exc,
            valid_options=["north_america", "europe", "asia_pacific", "south_america", "all"],
            custom_hint=(
                "Set `geographic_zone` to one of: north_america, europe, asia_pacific, "
                "south_america, or all, with `min_cfe_pct` in [0, 100] and `top_n` in [1, 18]."
            ),
        )

    raw = rank_gcp_regions(
        geographic_zone=validated.geographic_zone.value,
        min_cfe_pct=validated.min_cfe_pct,
        require_low_co2_certified=validated.require_low_co2_certified,
        top_n=validated.top_n,
    )
    if raw["total_matching_regions"] == 0:
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code="NO_MATCHING_GCP_REGIONS",
            message=(
                f"No GCP regions in geographic_zone='{validated.geographic_zone.value}' met "
                f"min_cfe_pct>={validated.min_cfe_pct} and "
                f"require_low_co2_certified={validated.require_low_co2_certified}."
            ),
            invalid_fields=["min_cfe_pct", "require_low_co2_certified"],
            valid_options=["min_cfe_pct=0", "require_low_co2_certified=False", "geographic_zone='all'"],
            recovery_hint=(
                "Retry with `require_low_co2_certified=False` and a lower `min_cfe_pct` (e.g., 0) "
                "to see the cleanest available regions in that geographic zone, or widen `geographic_zone='all'`."
            ),
            retryable=True,
        ).model_dump(mode="json")

    return RegionRecommendationResult.model_validate(raw).model_dump(mode="json")


def estimate_gcp_region_carbon_footprint(
    onprem_annual_it_energy_kwh: float,
    gcp_region: str,
    workload_profile: str = "general_enterprise",
    migration_strategy: str = "cloud_optimized",
    onprem_annual_scope3_embodied_tco2e: float = 0.0,
) -> dict[str, Any]:
    """Project annual energy, water, Scope 2, and Scope 3 emissions for a workload running on GCP.

    Applies Google Cloud's hyperscale fleet average PUE (1.09), workload-specific cloud
    consolidation/right-sizing ratios, and the target GCP region's public CFE% and grid
    carbon intensity.

    Args:
        onprem_annual_it_energy_kwh: Baseline annual IT equipment electricity consumption
            in kWh (excluding cooling), typically taken from ``estimate_onprem_datacenter_emissions``.
        gcp_region: Target Google Cloud region identifier (e.g., ``"northamerica-northeast1"``,
            ``"us-west1"``, ``"us-central1"``, ``"europe-north1"``, ``"europe-west1"``).
        workload_profile: Workload archetype: ``"general_enterprise"``,
            ``"compute_intensive_analytics"``, ``"ai_ml_gpu"``, or ``"dev_test_bursty"``.
        migration_strategy: Either ``"lift_and_shift"`` (IaaS rehost with moderate consolidation)
            or ``"cloud_optimized"`` (right-sized compute, autoscaling, managed/serverless services).
        onprem_annual_scope3_embodied_tco2e: Baseline on-premises amortized Scope 3 hardware
            emissions (tCO2e/yr) used to project reduced hyperscale embodied carbon.

    Returns:
        A validated ``GcpFootprintResult`` dictionary containing projected MWh, location-based
        and market-based Scope 2 tCO2e, Scope 3 embodied tCO2e, and water consumption.
        On an unknown region ID, returns a guided ``ToolErrorResponse`` listing closest valid regions.
    """
    tool_name = "estimate_gcp_region_carbon_footprint"
    try:
        validated = GcpFootprintInput(
            onprem_annual_it_energy_kwh=onprem_annual_it_energy_kwh,
            gcp_region=gcp_region,
            workload_profile=workload_profile,  # type: ignore[arg-type]
            migration_strategy=migration_strategy,  # type: ignore[arg-type]
            onprem_annual_scope3_embodied_tco2e=onprem_annual_scope3_embodied_tco2e,
        )
    except ValidationError as exc:
        return format_validation_error(
            tool_name,
            exc,
            custom_hint=(
                "Ensure `onprem_annual_it_energy_kwh` is positive (obtain it by calling "
                "estimate_onprem_datacenter_emissions first) and `migration_strategy` is "
                "'lift_and_shift' or 'cloud_optimized'."
            ),
        )

    try:
        raw = compute_gcp_region_footprint(
            onprem_annual_it_energy_kwh=validated.onprem_annual_it_energy_kwh,
            gcp_region=validated.gcp_region,
            workload_profile=validated.workload_profile.value,
            migration_strategy=validated.migration_strategy.value,
            onprem_annual_scope3_embodied_tco2e=validated.onprem_annual_scope3_embodied_tco2e,
        )
    except DomainLookupError as exc:
        suggestion_text = (
            f" Did you mean: {', '.join(exc.suggestions)}?" if exc.suggestions else ""
        )
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code=exc.error_code,
            message=f"Unknown Google Cloud region '{exc.bad_value}'.{suggestion_text}",
            invalid_fields=[exc.field_name],
            valid_options=exc.suggestions or exc.valid_options,
            recovery_hint=(
                "Call `recommend_low_carbon_gcp_regions` to discover supported GCP region IDs, "
                "or retry with a valid region ID from `valid_options`."
            ),
            retryable=True,
        ).model_dump(mode="json")

    return GcpFootprintResult.model_validate(raw).model_dump(mode="json")
