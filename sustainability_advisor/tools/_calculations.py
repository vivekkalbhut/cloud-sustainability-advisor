"""Pure deterministic GHG Protocol Scope 2/3, energy, water, and EPA math engine.

Separating pure sustainability physics & accounting formulas from LLM/ADK wrappers
ensures repeatable, auditable calculations and eliminates LLM arithmetic drift.
"""

from __future__ import annotations

import difflib
from typing import Any

from sustainability_advisor.data import (
    load_gcp_region_carbon_data,
    load_grid_baselines,
)

HOURS_PER_YEAR = 8760.0

METHODOLOGY_DISCLAIMER = (
    "Estimation Disclaimer: Figures are synthetic/illustrative sustainability projections "
    "based on publicly published GHG Protocol Scope 2/3 methodology, Google Cloud public "
    "regional CFE% data, and U.S. EPA GHG Equivalencies factors. They do not constitute "
    "a third-party assured regulatory GHG inventory or formal financial quote."
)


class DomainLookupError(ValueError):
    """Raised when a domain identifier (region or grid zone) is not recognized."""

    def __init__(
        self,
        error_code: str,
        field_name: str,
        bad_value: str,
        valid_options: list[str],
        suggestions: list[str],
    ) -> None:
        super().__init__(f"Invalid {field_name} '{bad_value}'.")
        self.error_code = error_code
        self.field_name = field_name
        self.bad_value = bad_value
        self.valid_options = valid_options
        self.suggestions = suggestions


def _round2(value: float) -> float:
    return round(value, 2)


def _fuzzy_suggestions(bad_value: str, candidates: list[str], extra_text: dict[str, str] | None = None) -> list[str]:
    """Return close valid keys based on string similarity or display-name substring match."""
    query = bad_value.strip().lower()
    matches = list(difflib.get_close_matches(query, candidates, n=4, cutoff=0.45))
    if extra_text:
        for key, label in extra_text.items():
            if query in label.lower() or query in key.lower():
                if key not in matches:
                    matches.append(key)
    return matches[:5]


def compute_onprem_emissions(
    *,
    server_count: int | None,
    it_load_kw: float | None,
    grid_region: str = "us_average",
    cooling_type: str = "standard_raised_floor",
    workload_profile: str = "general_enterprise",
    custom_pue: float | None = None,
    onprem_renewable_pct: float = 0.0,
    hardware_refresh_years: float = 4.0,
    electricity_usd_per_kwh: float = 0.12,
) -> dict[str, Any]:
    """Compute annual energy, water, cost, Scope 2 (loc/mkt), and Scope 3 on-prem metrics."""
    baselines = load_grid_baselines()
    grid_map: dict[str, float] = baselines["onprem_grid_intensity_gco2_per_kwh"]
    cooling_map: dict[str, dict[str, Any]] = baselines["cooling_profiles"]
    workload_map: dict[str, dict[str, Any]] = baselines["workload_profiles"]
    embodied_cfg: dict[str, Any] = baselines["embodied_carbon"]

    normalized_grid = grid_region.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized_grid not in grid_map:
        valid_grids = sorted(grid_map.keys())
        raise DomainLookupError(
            error_code="UNKNOWN_ONPREM_GRID_REGION",
            field_name="grid_region",
            bad_value=grid_region,
            valid_options=valid_grids,
            suggestions=_fuzzy_suggestions(normalized_grid, valid_grids),
        )

    if cooling_type not in cooling_map:
        valid_cooling = sorted(cooling_map.keys())
        raise DomainLookupError(
            error_code="UNKNOWN_COOLING_TYPE",
            field_name="cooling_type",
            bad_value=cooling_type,
            valid_options=valid_cooling,
            suggestions=_fuzzy_suggestions(cooling_type, valid_cooling),
        )

    if workload_profile not in workload_map:
        valid_profiles = sorted(workload_map.keys())
        raise DomainLookupError(
            error_code="UNKNOWN_WORKLOAD_PROFILE",
            field_name="workload_profile",
            bad_value=workload_profile,
            valid_options=valid_profiles,
            suggestions=_fuzzy_suggestions(workload_profile, valid_profiles),
        )

    cooling = cooling_map[cooling_type]
    profile = workload_map[workload_profile]
    grid_intensity = float(grid_map[normalized_grid])

    avg_watts = float(profile["avg_watts_per_server"])
    overhead_pct = float(profile["storage_and_network_overhead_pct"])
    watts_with_overhead = avg_watts * (1.0 + overhead_pct)

    assumptions: list[str] = []
    server_count_estimated = False

    if it_load_kw is not None:
        effective_it_load_kw = float(it_load_kw)
        if server_count is not None:
            effective_servers = int(server_count)
        else:
            effective_servers = max(1, round((effective_it_load_kw * 1000.0) / watts_with_overhead))
            server_count_estimated = True
            assumptions.append(
                f"Estimated {effective_servers} physical servers from {effective_it_load_kw:.1f} kW "
                f"IT load using {avg_watts:.0f}W/server + {overhead_pct * 100:.0f}% storage/network overhead."
            )
    else:
        assert server_count is not None
        effective_servers = int(server_count)
        effective_it_load_kw = (effective_servers * watts_with_overhead) / 1000.0
        assumptions.append(
            f"Derived {effective_it_load_kw:.2f} kW continuous IT load from {effective_servers} servers "
            f"({avg_watts:.0f}W/server avg + {overhead_pct * 100:.0f}% storage/network overhead)."
        )

    if custom_pue is not None:
        effective_pue = float(custom_pue)
        assumptions.append(f"Used customer-provided measured PUE of {effective_pue:.2f}.")
    else:
        effective_pue = float(cooling["default_pue"])
        assumptions.append(
            f"Applied industry baseline PUE of {effective_pue:.2f} for cooling_type='{cooling_type}'."
        )

    annual_it_kwh = effective_it_load_kw * HOURS_PER_YEAR
    annual_total_kwh = annual_it_kwh * effective_pue

    scope2_location_tco2e = (annual_total_kwh * grid_intensity) / 1_000_000.0
    scope2_market_tco2e = scope2_location_tco2e * (1.0 - (onprem_renewable_pct / 100.0))

    embodied_kg_per_server = float(embodied_cfg["onprem_kgco2e_per_server_lifecycle"])
    scope3_embodied_tco2e = (
        (effective_servers * embodied_kg_per_server) / hardware_refresh_years
    ) / 1000.0

    annual_water_liters = annual_it_kwh * float(cooling["wue_liters_per_kwh"])
    annual_electricity_cost = annual_total_kwh * electricity_usd_per_kwh

    assumptions.extend(
        [
            f"On-premises regional grid intensity: {grid_intensity:.1f} gCO2eq/kWh ({normalized_grid}).",
            f"Scope 3 hardware embodied carbon amortized at {embodied_kg_per_server:.0f} kgCO2e/server "
            f"over a {hardware_refresh_years:.1f}-year refresh cycle.",
            f"Electricity cost modeled at ${electricity_usd_per_kwh:.3f}/kWh.",
        ]
    )

    return {
        "status": "success",
        "grid_region": normalized_grid,
        "grid_carbon_intensity_gco2_per_kwh": _round2(grid_intensity),
        "workload_profile": workload_profile,
        "cooling_type": cooling_type,
        "effective_server_count": effective_servers,
        "server_count_estimated": server_count_estimated,
        "effective_it_load_kw": _round2(effective_it_load_kw),
        "effective_pue": _round2(effective_pue),
        "annual_it_energy_kwh": _round2(annual_it_kwh),
        "annual_total_facility_energy_kwh": _round2(annual_total_kwh),
        "annual_total_facility_energy_mwh": _round2(annual_total_kwh / 1000.0),
        "annual_scope2_location_based_tco2e": _round2(scope2_location_tco2e),
        "annual_scope2_market_based_tco2e": _round2(scope2_market_tco2e),
        "annual_scope3_embodied_tco2e": _round2(scope3_embodied_tco2e),
        "annual_total_location_based_tco2e": _round2(scope2_location_tco2e + scope3_embodied_tco2e),
        "annual_total_market_based_tco2e": _round2(scope2_market_tco2e + scope3_embodied_tco2e),
        "annual_water_consumption_liters": _round2(annual_water_liters),
        "annual_electricity_cost_usd": _round2(annual_electricity_cost),
        "assumptions": assumptions,
    }


def rank_gcp_regions(
    *,
    geographic_zone: str = "all",
    min_cfe_pct: float = 0.0,
    require_low_co2_certified: bool = False,
    top_n: int = 5,
) -> dict[str, Any]:
    """Filter and rank public GCP regions by lowest effective carbon intensity & highest CFE%."""
    dataset = load_gcp_region_carbon_data()
    metadata = dataset["metadata"]
    regions: dict[str, dict[str, Any]] = dataset["regions"]

    candidates: list[dict[str, Any]] = []
    for region_id, info in regions.items():
        if geographic_zone != "all" and info["geographic_zone"] != geographic_zone:
            continue
        cfe_pct = float(info["cfe_pct"])
        grid_intensity = float(info["grid_carbon_intensity_gco2_per_kwh"])
        low_co2 = bool(info["low_co2_certified"])

        if cfe_pct < min_cfe_pct:
            continue
        if require_low_co2_certified and not low_co2:
            continue

        effective_market_intensity = grid_intensity * (1.0 - cfe_pct / 100.0)
        candidates.append(
            {
                "region_id": region_id,
                "display_name": info["display_name"],
                "geographic_zone": info["geographic_zone"],
                "cfe_pct": _round2(cfe_pct),
                "grid_carbon_intensity_gco2_per_kwh": _round2(grid_intensity),
                "effective_market_intensity_gco2_per_kwh": _round2(effective_market_intensity),
                "low_co2_certified": low_co2,
            }
        )

    # Sort primarily by lowest effective market intensity, then lowest location grid intensity,
    # then highest CFE%.
    candidates.sort(
        key=lambda r: (
            r["effective_market_intensity_gco2_per_kwh"],
            r["grid_carbon_intensity_gco2_per_kwh"],
            -r["cfe_pct"],
        )
    )

    ranked = []
    for idx, item in enumerate(candidates[:top_n], start=1):
        ranked.append({**item, "rank": idx})

    return {
        "status": "success",
        "geographic_zone": geographic_zone,
        "total_matching_regions": len(candidates),
        "recommended_regions": ranked,
        "gcp_fleet_average_pue": float(metadata["gcp_fleet_average_pue"]),
        "source_url": str(metadata["source_url"]),
    }


def compute_gcp_region_footprint(
    *,
    onprem_annual_it_energy_kwh: float,
    gcp_region: str,
    workload_profile: str = "general_enterprise",
    migration_strategy: str = "cloud_optimized",
    onprem_annual_scope3_embodied_tco2e: float = 0.0,
) -> dict[str, Any]:
    """Project annual energy, water, Scope 2 (loc/mkt), and Scope 3 emissions on GCP."""
    gcp_data = load_gcp_region_carbon_data()
    regions: dict[str, dict[str, Any]] = gcp_data["regions"]
    gcp_meta = gcp_data["metadata"]

    baselines = load_grid_baselines()
    workload_map: dict[str, dict[str, Any]] = baselines["workload_profiles"]
    embodied_cfg: dict[str, Any] = baselines["embodied_carbon"]

    normalized_region = gcp_region.strip().lower()
    if normalized_region not in regions:
        valid_regions = sorted(regions.keys())
        display_map = {k: v["display_name"] for k, v in regions.items()}
        raise DomainLookupError(
            error_code="UNKNOWN_GCP_REGION",
            field_name="gcp_region",
            bad_value=gcp_region,
            valid_options=valid_regions,
            suggestions=_fuzzy_suggestions(normalized_region, valid_regions, extra_text=display_map),
        )

    region_info = regions[normalized_region]
    profile = workload_map[workload_profile]

    if migration_strategy == "lift_and_shift":
        efficiency_ratio = float(profile["lift_and_shift_it_efficiency_ratio"])
    else:
        efficiency_ratio = float(profile["cloud_optimized_it_efficiency_ratio"])

    gcp_pue = float(gcp_meta["gcp_fleet_average_pue"])
    gcp_wue = float(gcp_meta["gcp_reference_wue_liters_per_kwh"])
    cfe_pct = float(region_info["cfe_pct"])
    grid_intensity = float(region_info["grid_carbon_intensity_gco2_per_kwh"])

    projected_it_kwh = onprem_annual_it_energy_kwh * efficiency_ratio
    projected_total_kwh = projected_it_kwh * gcp_pue

    scope2_location = (projected_total_kwh * grid_intensity) / 1_000_000.0
    scope2_market = scope2_location * (1.0 - cfe_pct / 100.0)

    cloud_embodied_factor = float(embodied_cfg["cloud_embodied_reduction_factor"])
    projected_scope3 = onprem_annual_scope3_embodied_tco2e * cloud_embodied_factor * efficiency_ratio
    projected_water_liters = projected_it_kwh * gcp_wue

    assumptions = [
        f"GCP hyperscale trailing fleet average PUE of {gcp_pue:.2f} applied.",
        f"IT energy efficiency ratio of {efficiency_ratio:.2f} applied for "
        f"strategy='{migration_strategy}' on workload_profile='{workload_profile}'.",
        f"Target region '{normalized_region}' ({region_info['display_name']}) public reference: "
        f"{cfe_pct:.0f}% CFE, {grid_intensity:.1f} gCO2eq/kWh grid intensity.",
        f"Scope 3 cloud embodied carbon scaled by multi-tenant utilization factor ({cloud_embodied_factor:.2f}) "
        f"and IT consolidation ratio ({efficiency_ratio:.2f}).",
    ]

    return {
        "status": "success",
        "gcp_region": normalized_region,
        "region_display_name": str(region_info["display_name"]),
        "geographic_zone": str(region_info["geographic_zone"]),
        "migration_strategy": migration_strategy,
        "region_cfe_pct": _round2(cfe_pct),
        "region_grid_intensity_gco2_per_kwh": _round2(grid_intensity),
        "low_co2_certified": bool(region_info["low_co2_certified"]),
        "it_energy_efficiency_ratio": _round2(efficiency_ratio),
        "gcp_pue": _round2(gcp_pue),
        "projected_it_energy_kwh": _round2(projected_it_kwh),
        "projected_total_energy_kwh": _round2(projected_total_kwh),
        "projected_total_energy_mwh": _round2(projected_total_kwh / 1000.0),
        "projected_scope2_location_based_tco2e": _round2(scope2_location),
        "projected_scope2_market_based_tco2e": _round2(scope2_market),
        "projected_scope3_embodied_tco2e": _round2(projected_scope3),
        "projected_total_location_based_tco2e": _round2(scope2_location + projected_scope3),
        "projected_total_market_based_tco2e": _round2(scope2_market + projected_scope3),
        "projected_water_consumption_liters": _round2(projected_water_liters),
        "assumptions": assumptions,
    }


def _safe_pct(delta: float, baseline: float) -> float:
    if baseline <= 0:
        return 0.0
    return _round2((delta / baseline) * 100.0)


def compute_epa_equivalencies(annual_tco2e_saved: float, *, basis: str) -> dict[str, Any]:
    """Translate annual avoided tCO2e into U.S. EPA everyday equivalencies."""
    epa = load_grid_baselines()["epa_equivalencies"]
    positive_saved = max(0.0, annual_tco2e_saved)
    return {
        "passenger_vehicles_removed_1yr": _round2(
            positive_saved / float(epa["tco2e_per_passenger_vehicle_year"])
        ),
        "homes_electricity_1yr": _round2(
            positive_saved / float(epa["tco2e_per_home_electricity_year"])
        ),
        "urban_tree_seedlings_grown_10yr": _round2(
            positive_saved / float(epa["tco2e_per_urban_tree_seedling_10yr"])
        ),
        "basis": basis,
        "source_url": str(epa["source_url"]),
    }


def compute_migration_savings(
    *,
    onprem_kwargs: dict[str, Any],
    target_gcp_region: str,
) -> dict[str, Any]:
    """Compare on-premises baseline against Lift-and-Shift and Cloud-Optimized GCP scenarios."""
    baseline = compute_onprem_emissions(**onprem_kwargs)
    electricity_rate = float(onprem_kwargs.get("electricity_usd_per_kwh", 0.12))

    scenarios: dict[str, dict[str, Any]] = {}
    for strategy in ("lift_and_shift", "cloud_optimized"):
        gcp = compute_gcp_region_footprint(
            onprem_annual_it_energy_kwh=baseline["annual_it_energy_kwh"],
            gcp_region=target_gcp_region,
            workload_profile=baseline["workload_profile"],
            migration_strategy=strategy,
            onprem_annual_scope3_embodied_tco2e=baseline["annual_scope3_embodied_tco2e"],
        )

        energy_saved_kwh = baseline["annual_total_facility_energy_kwh"] - gcp["projected_total_energy_kwh"]
        energy_saved_mwh = energy_saved_kwh / 1000.0

        loc_saved = (
            baseline["annual_total_location_based_tco2e"]
            - gcp["projected_total_location_based_tco2e"]
        )
        mkt_saved = (
            baseline["annual_total_market_based_tco2e"]
            - gcp["projected_total_market_based_tco2e"]
        )
        water_saved = baseline["annual_water_consumption_liters"] - gcp["projected_water_consumption_liters"]

        scenarios[strategy] = {
            "strategy": strategy,
            "gcp_projected_energy_mwh": gcp["projected_total_energy_mwh"],
            "annual_energy_saved_mwh": _round2(energy_saved_mwh),
            "energy_reduction_pct": _safe_pct(
                energy_saved_kwh, baseline["annual_total_facility_energy_kwh"]
            ),
            "annual_location_based_tco2e_saved": _round2(loc_saved),
            "location_based_reduction_pct": _safe_pct(
                loc_saved, baseline["annual_total_location_based_tco2e"]
            ),
            "annual_market_based_tco2e_saved": _round2(mkt_saved),
            "market_based_reduction_pct": _safe_pct(
                mkt_saved, baseline["annual_total_market_based_tco2e"]
            ),
            "three_year_market_based_tco2e_saved": _round2(mkt_saved * 3.0),
            "five_year_market_based_tco2e_saved": _round2(mkt_saved * 5.0),
            "five_year_location_based_tco2e_saved": _round2(loc_saved * 5.0),
            "annual_water_saved_liters": _round2(water_saved),
            "estimated_annual_electricity_cost_savings_usd": _round2(
                energy_saved_kwh * electricity_rate
            ),
            "epa_equivalencies": compute_epa_equivalencies(
                mkt_saved,
                basis="Annual market-based Scope 2 + Scope 3 avoided tCO2e",
            ),
        }

    # Grab region metadata from the cloud_optimized lookup via dataset
    gcp_region_norm = target_gcp_region.strip().lower()
    region_meta = load_gcp_region_carbon_data()["regions"][gcp_region_norm]

    modernization_bonus = _round2(
        scenarios["cloud_optimized"]["annual_market_based_tco2e_saved"]
        - scenarios["lift_and_shift"]["annual_market_based_tco2e_saved"]
    )

    return {
        "status": "success",
        "target_gcp_region": gcp_region_norm,
        "target_region_display_name": str(region_meta["display_name"]),
        "target_region_cfe_pct": _round2(float(region_meta["cfe_pct"])),
        "target_region_low_co2_certified": bool(region_meta["low_co2_certified"]),
        "onprem_baseline": baseline,
        "lift_and_shift": scenarios["lift_and_shift"],
        "cloud_optimized": scenarios["cloud_optimized"],
        "modernization_bonus_tco2e_per_year": modernization_bonus,
        "methodology_disclaimer": METHODOLOGY_DISCLAIMER,
    }
