"""Tool for estimating on-premises data center energy, water, and carbon emissions."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from sustainability_advisor.data import load_grid_baselines
from sustainability_advisor.schemas.models import (
    OnPremEmissionsResult,
    OnPremWorkloadInput,
    ToolErrorResponse,
    format_validation_error,
)
from sustainability_advisor.tools._calculations import DomainLookupError, compute_onprem_emissions


def estimate_onprem_datacenter_emissions(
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
    """Calculate the annual carbon, energy, water, and electricity-cost baseline of an on-premises data center.

    Models GHG Protocol Scope 2 emissions (both location-based and market-based) plus
    amortized Scope 3 server manufacturing embodied carbon, facility cooling overhead
    (Power Usage Effectiveness, PUE), and estimated cooling water usage (WUE).

    Args:
        server_count: Total number of physical servers in the on-premises facility
            (integer between 1 and 500,000). Required if ``it_load_kw`` is not supplied.
        it_load_kw: Measured continuous IT equipment load in kilowatts (kW), excluding
            facility cooling overhead. Required if ``server_count`` is not supplied.
        grid_region: Regional electricity grid key for on-premises emission factors.
            Examples: ``"us_average"``, ``"us_midwest"``, ``"us_east"``, ``"us_west"``,
            ``"uk"``, ``"germany"``, ``"eu_average"``, ``"india"``, ``"singapore"``.
        cooling_type: Cooling architecture used when ``custom_pue`` is omitted. Valid values:
            ``"legacy_perimeter_crac"`` (PUE 1.95), ``"standard_raised_floor"`` (PUE 1.65),
            ``"hot_cold_aisle_containment"`` (PUE 1.45), ``"modern_evaporative_or_liquid"`` (PUE 1.25).
        workload_profile: Dominant workload archetype controlling average server wattage and
            overhead. Valid values: ``"general_enterprise"``, ``"compute_intensive_analytics"``,
            ``"ai_ml_gpu"``, ``"dev_test_bursty"``.
        custom_pue: Optional measured facility PUE between ``1.05`` and ``3.50``. Overrides
            the default PUE inferred from ``cooling_type``.
        onprem_renewable_pct: Percentage (``0.0`` to ``100.0``) of on-premises electricity
            covered by contractual renewable power purchase agreements (PPAs/RECs).
        hardware_refresh_years: Average server replacement lifecycle in years (``1.0`` to ``10.0``),
            used to amortize Scope 3 embodied hardware emissions.
        electricity_usd_per_kwh: Electricity rate in USD per kWh (default ``0.12``).

    Returns:
        A validated ``OnPremEmissionsResult`` dictionary containing annual IT/facility MWh,
        location-based and market-based Scope 2 tCO2e, Scope 3 embodied tCO2e, water liters,
        estimated electricity cost, and transparent modeling assumptions. On invalid inputs,
        returns a structured ``ToolErrorResponse`` with explicit recovery hints.
    """
    tool_name = "estimate_onprem_datacenter_emissions"
    try:
        validated = OnPremWorkloadInput(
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
    except ValidationError as exc:
        custom_hint = None
        if server_count is None and it_load_kw is None:
            custom_hint = (
                "Ask the user for either their total physical server count (e.g., 200 servers) "
                "or their measured IT power load in kW (e.g., 100 kW), then retry."
            )
        elif custom_pue is not None and (custom_pue < 1.05 or custom_pue > 3.5):
            custom_hint = (
                "Physical data center PUE cannot be below 1.0 and typically ranges from 1.25 to 2.20. "
                "Ask the user to confirm their PUE or omit `custom_pue` to use the cooling_type baseline."
            )
        return format_validation_error(tool_name, exc, custom_hint=custom_hint)

    try:
        raw = compute_onprem_emissions(
            server_count=validated.server_count,
            it_load_kw=validated.it_load_kw,
            grid_region=validated.grid_region,
            cooling_type=validated.cooling_type.value,
            workload_profile=validated.workload_profile.value,
            custom_pue=validated.custom_pue,
            onprem_renewable_pct=validated.onprem_renewable_pct,
            hardware_refresh_years=validated.hardware_refresh_years,
            electricity_usd_per_kwh=validated.electricity_usd_per_kwh,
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
                f"Map the customer's location to one of the supported {exc.field_name} keys "
                f"({', '.join(sorted(load_grid_baselines()['onprem_grid_intensity_gco2_per_kwh'].keys()))}) "
                "and call estimate_onprem_datacenter_emissions again."
            ),
            retryable=True,
        ).model_dump(mode="json")

    return OnPremEmissionsResult.model_validate(raw).model_dump(mode="json")
