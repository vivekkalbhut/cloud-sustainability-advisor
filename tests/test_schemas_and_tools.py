"""Unit and contract tests for Pydantic schemas, GHG math, and all 6 sustainability tools."""

from __future__ import annotations

import pytest

from sustainability_advisor.schemas.models import export_all_json_schemas
from sustainability_advisor.tools.benchmark_retriever import retrieve_sustainability_benchmarks
from sustainability_advisor.tools.gcp_calculator import (
    estimate_gcp_region_carbon_footprint,
    recommend_low_carbon_gcp_regions,
)
from sustainability_advisor.tools.onprem_calculator import estimate_onprem_datacenter_emissions
from sustainability_advisor.tools.savings_calculator import (
    calculate_migration_sustainability_savings,
)


def test_export_all_json_schemas_contains_core_contracts() -> None:
    schemas = export_all_json_schemas()
    assert "OnPremWorkloadInput" in schemas
    assert "OnPremEmissionsResult" in schemas
    assert "MigrationSavingsResult" in schemas
    assert "PublishExecutiveReportInput" in schemas
    assert "ToolErrorResponse" in schemas
    assert schemas["OnPremWorkloadInput"]["additionalProperties"] is False


def test_estimate_onprem_emissions_happy_path() -> None:
    result = estimate_onprem_datacenter_emissions(
        server_count=200,
        grid_region="us_midwest",
        cooling_type="standard_raised_floor",
        workload_profile="general_enterprise",
    )
    assert result["status"] == "success"
    assert result["effective_server_count"] == 200
    assert result["effective_pue"] == pytest.approx(1.65)
    assert result["annual_total_facility_energy_mwh"] == pytest.approx(1364.46, rel=1e-3)
    assert result["annual_scope2_location_based_tco2e"] == pytest.approx(654.94, rel=1e-3)
    assert result["annual_scope3_embodied_tco2e"] == pytest.approx(60.0, rel=1e-3)


def test_estimate_onprem_guided_error_when_missing_sizing_metrics() -> None:
    result = estimate_onprem_datacenter_emissions(grid_region="us_average")
    assert result["status"] == "error"
    assert result["error_code"] == "SCHEMA_VALIDATION_ERROR"
    assert "server count" in result["recovery_hint"].lower()


def test_estimate_onprem_guided_error_for_impossible_pue() -> None:
    result = estimate_onprem_datacenter_emissions(server_count=50, custom_pue=0.7)
    assert result["status"] == "error"
    assert "custom_pue" in result["invalid_fields"]
    assert "1.0" in result["recovery_hint"]


def test_recommend_low_carbon_gcp_regions_europe_and_filter_recovery() -> None:
    eu = recommend_low_carbon_gcp_regions(
        geographic_zone="europe",
        require_low_co2_certified=True,
        top_n=3,
    )
    assert eu["status"] == "success"
    assert eu["recommended_regions"][0]["region_id"] == "europe-north1"

    # Impossible filter triggers guided error recovery
    impossible = recommend_low_carbon_gcp_regions(
        geographic_zone="asia_pacific",
        min_cfe_pct=95.0,
        require_low_co2_certified=True,
    )
    assert impossible["status"] == "error"
    assert impossible["error_code"] == "NO_MATCHING_GCP_REGIONS"
    assert impossible["retryable"] is True


def test_estimate_gcp_footprint_fuzzy_recovery_for_city_name() -> None:
    err = estimate_gcp_region_carbon_footprint(
        onprem_annual_it_energy_kwh=500_000.0,
        gcp_region="oregon",
    )
    assert err["status"] == "error"
    assert err["error_code"] == "UNKNOWN_GCP_REGION"
    assert "us-west1" in err["valid_options"]


def test_calculate_migration_savings_dual_scope2_and_modernization_bonus() -> None:
    savings = calculate_migration_sustainability_savings(
        target_gcp_region="us-central1",
        server_count=200,
        grid_region="us_midwest",
        cooling_type="standard_raised_floor",
    )
    assert savings["status"] == "success"
    opt = savings["cloud_optimized"]
    ls = savings["lift_and_shift"]
    assert opt["annual_market_based_tco2e_saved"] > opt["annual_location_based_tco2e_saved"]
    assert opt["annual_market_based_tco2e_saved"] > ls["annual_market_based_tco2e_saved"]
    assert savings["modernization_bonus_tco2e_per_year"] > 0
    assert opt["epa_equivalencies"]["passenger_vehicles_removed_1yr"] > 100
    assert "disclaimer" in savings["methodology_disclaimer"].lower()


def test_retrieve_sustainability_benchmarks_and_invalid_category_recovery() -> None:
    ok = retrieve_sustainability_benchmarks("GHG Scope 2 location based vs market based", top_k=2)
    assert ok["status"] == "success"
    assert ok["hits"][0]["document_id"] == "ghg-scope2-dual-reporting"

    bad = retrieve_sustainability_benchmarks("Scope 2", category="made_up_category")
    assert bad["status"] == "error"
    assert bad["error_code"] == "INVALID_BENCHMARK_CATEGORY"
    assert "methodology" in bad["valid_options"]
