"""Tool computing end-to-end on-premises vs. GCP sustainability & carbon savings."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from sustainability_advisor.schemas.models import (
    MigrationSavingsInput,
    MigrationSavingsResult,
    OnPremWorkloadInput,
    ToolErrorResponse,
    format_validation_error,
)
from sustainability_advisor.tools._calculations import DomainLookupError, compute_migration_savings


def calculate_migration_sustainability_savings(
    target_gcp_region: str,
    server_count: int | None = None,
    it_load_kw: float | None = None,
    grid_region: str = "us_average",
    cooling_type: str = "standard_raised_floor",
    workload_profile: str = "general_enterprise",
    custom_pue: float | None = None,
    onprem_renewable_pct: float = 0.0,
    hardware_refresh_years: float = 4.0,
    electricity_usd_per_kwh: float = 0.12,
) -> dict[str, Any]:
    """Compare on-premises baseline against Lift-and-Shift and Cloud-Optimized migration to GCP.

    Produces an executive-ready side-by-side comparison quantifying annual, 3-year, and 5-year
    tCO2e avoided (both GHG Protocol location-based and market-based + Scope 3), electricity
    savings (MWh & estimated USD), cooling water savings (liters), the incremental
    modernization bonus, and U.S. EPA real-world GHG equivalencies.

    Args:
        target_gcp_region: Target Google Cloud region ID (e.g., ``"northamerica-northeast1"``,
            ``"europe-north1"``, ``"us-west1"``, ``"us-central1"``).
        server_count: Physical on-premises server count (required if ``it_load_kw`` is omitted).
        it_load_kw: Measured on-premises IT power draw in kW (required if ``server_count`` is omitted).
        grid_region: On-premises regional power grid key (e.g., ``"us_midwest"``, ``"eu_average"``).
        cooling_type: On-premises cooling topology (``"legacy_perimeter_crac"``,
            ``"standard_raised_floor"``, ``"hot_cold_aisle_containment"``,
            ``"modern_evaporative_or_liquid"``).
        workload_profile: Workload archetype (``"general_enterprise"``,
            ``"compute_intensive_analytics"``, ``"ai_ml_gpu"``, ``"dev_test_bursty"``).
        custom_pue: Optional measured facility PUE between ``1.05`` and ``3.50``.
        onprem_renewable_pct: Percentage (``0`` to ``100``) of on-premises renewable electricity.
        hardware_refresh_years: Physical server replacement cycle in years (``1.0`` to ``10.0``).
        electricity_usd_per_kwh: Electricity tariff in USD per kWh (default ``0.12``).

    Returns:
        A validated ``MigrationSavingsResult`` dictionary containing the full on-prem baseline,
        ``lift_and_shift`` and ``cloud_optimized`` breakdowns, EPA equivalencies, and the
        mandatory methodology disclaimer. Returns a guided ``ToolErrorResponse`` on invalid input.
    """
    tool_name = "calculate_migration_sustainability_savings"
    try:
        onprem_model = OnPremWorkloadInput(
            server_count=server_count,
            it_load_kw=it_load_kw,
            grid_region=grid_region,
            cooling_type=cooling_type,  # type: ignore[arg-type]
            workload_profile=workload_profile,  # type: ignore[arg-type]
            custom_pue=custom_pue,
            onprem_renewable_pct=onprem_renewable_pct,
            hardware_refresh_years=hardware_refresh_years,
            electricity_usd_per_kwh=electricity_usd_per_kwh,
        )
        validated = MigrationSavingsInput(
            onprem_workload=onprem_model,
            target_gcp_region=target_gcp_region,
        )
    except ValidationError as exc:
        return format_validation_error(
            tool_name,
            exc,
            custom_hint=(
                "Provide either `server_count` or `it_load_kw` alongside a valid `target_gcp_region` "
                "(discoverable via `recommend_low_carbon_gcp_regions`) and retry."
            ),
        )

    try:
        raw = compute_migration_savings(
            onprem_kwargs={
                "server_count": validated.onprem_workload.server_count,
                "it_load_kw": validated.onprem_workload.it_load_kw,
                "grid_region": validated.onprem_workload.grid_region,
                "cooling_type": validated.onprem_workload.cooling_type.value,
                "workload_profile": validated.onprem_workload.workload_profile.value,
                "custom_pue": validated.onprem_workload.custom_pue,
                "onprem_renewable_pct": validated.onprem_workload.onprem_renewable_pct,
                "hardware_refresh_years": validated.onprem_workload.hardware_refresh_years,
                "electricity_usd_per_kwh": validated.onprem_workload.electricity_usd_per_kwh,
            },
            target_gcp_region=validated.target_gcp_region,
        )
    except DomainLookupError as exc:
        suggestion_text = (
            f" Closest matches: {', '.join(exc.suggestions)}." if exc.suggestions else ""
        )
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code=exc.error_code,
            message=f"Unrecognized {exc.field_name}='{exc.bad_value}'.{suggestion_text}",
            invalid_fields=[exc.field_name],
            valid_options=exc.suggestions or exc.valid_options,
            recovery_hint=(
                f"Replace `{exc.field_name}` with a supported identifier from `valid_options` "
                "(or call `recommend_low_carbon_gcp_regions` first) and retry."
            ),
            retryable=True,
        ).model_dump(mode="json")

    return MigrationSavingsResult.model_validate(raw).model_dump(mode="json")
