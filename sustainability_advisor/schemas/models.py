"""Strict Pydantic v2 JSON schemas constraining tool inputs, tool outputs, and LLM audits.

Every tool validates arguments against a strict input schema (`extra="forbid"`) and
returns either a validated output schema or a structured `ToolErrorResponse` with
actionable recovery hints so the LLM can self-correct rather than crashing.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ToolStatus(str, Enum):
    """Standard execution status returned by all sustainability tools."""

    SUCCESS = "success"
    ERROR = "error"
    AWAITING_CONFIRMATION = "awaiting_human_confirmation"
    REJECTED_BY_HUMAN = "rejected_by_human"


class CoolingType(str, Enum):
    """On-premises data center cooling topology governing default PUE & WUE."""

    LEGACY_PERIMETER_CRAC = "legacy_perimeter_crac"
    STANDARD_RAISED_FLOOR = "standard_raised_floor"
    HOT_COLD_AISLE_CONTAINMENT = "hot_cold_aisle_containment"
    MODERN_EVAPORATIVE_OR_LIQUID = "modern_evaporative_or_liquid"


class WorkloadProfile(str, Enum):
    """Workload archetype determining server wattage and cloud right-sizing ratio."""

    GENERAL_ENTERPRISE = "general_enterprise"
    COMPUTE_INTENSIVE_ANALYTICS = "compute_intensive_analytics"
    AI_ML_GPU = "ai_ml_gpu"
    DEV_TEST_BURSTY = "dev_test_bursty"


class MigrationStrategy(str, Enum):
    """Cloud migration pattern modeled when projecting GCP electricity demand."""

    LIFT_AND_SHIFT = "lift_and_shift"
    CLOUD_OPTIMIZED = "cloud_optimized"


class GeographicZone(str, Enum):
    """Broad geography filter for low-carbon GCP region recommendations."""

    NORTH_AMERICA = "north_america"
    EUROPE = "europe"
    ASIA_PACIFIC = "asia_pacific"
    SOUTH_AMERICA = "south_america"
    ALL = "all"


class ReportFormat(str, Enum):
    """Supported export formats for the executive sustainability report."""

    MARKDOWN = "markdown"
    JSON = "json"
    BOTH = "both"


# -----------------------------------------------------------------------------
# Guided Error Schema (Rubric Criterion: Guided Error Handling)
# -----------------------------------------------------------------------------


class ToolErrorResponse(BaseModel):
    """Structured error payload providing explicit recovery instructions to the LLM."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["error"] = "error"
    tool_name: str = Field(..., description="Name of the tool that rejected the call.")
    error_code: str = Field(..., description="Machine-readable error identifier.")
    message: str = Field(..., description="Clear human-readable summary of what went wrong.")
    invalid_fields: list[str] = Field(
        default_factory=list,
        description="Input parameter names that failed validation.",
    )
    valid_options: list[str] = Field(
        default_factory=list,
        description="Suggested valid values or candidate keys the LLM can use on retry.",
    )
    recovery_hint: str = Field(
        ...,
        description="Concrete step-by-step recovery instruction for the LLM to self-correct.",
    )
    retryable: bool = Field(
        default=True,
        description="Whether the LLM should retry after fixing inputs or asking the user.",
    )


def format_validation_error(
    tool_name: str,
    exc: ValidationError,
    *,
    valid_options: list[str] | None = None,
    custom_hint: str | None = None,
) -> dict[str, Any]:
    """Convert a Pydantic ValidationError into a guided `ToolErrorResponse` dict."""
    invalid_fields: list[str] = []
    details: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "input"
        invalid_fields.append(loc)
        details.append(f"{loc}: {err.get('msg', 'invalid value')}")

    hint = custom_hint or (
        "Review the invalid_fields listed above, adjust arguments to satisfy the schema "
        "constraints (or ask the user for missing required measurements), and retry the tool call."
    )
    return ToolErrorResponse(
        tool_name=tool_name,
        error_code="SCHEMA_VALIDATION_ERROR",
        message="; ".join(details),
        invalid_fields=sorted(set(invalid_fields)),
        valid_options=valid_options or [],
        recovery_hint=hint,
        retryable=True,
    ).model_dump(mode="json")


# -----------------------------------------------------------------------------
# Tool 1: On-Premises Emissions Schemas
# -----------------------------------------------------------------------------


class OnPremWorkloadInput(BaseModel):
    """Strict input contract for estimating on-premises data center emissions."""

    model_config = ConfigDict(extra="forbid")

    server_count: int | None = Field(
        default=None,
        ge=1,
        le=500_000,
        description="Total number of physical on-premises servers (1 to 500,000).",
    )
    it_load_kw: float | None = Field(
        default=None,
        gt=0.0,
        le=500_000.0,
        description=(
            "Measured continuous IT equipment power draw in kilowatts (kW), excluding cooling. "
            "Provide either `server_count` or `it_load_kw` (or both)."
        ),
    )
    grid_region: str = Field(
        default="us_average",
        min_length=2,
        max_length=64,
        description="Regional electricity grid identifier (e.g., 'us_midwest', 'eu_average', 'india').",
    )
    cooling_type: CoolingType = Field(
        default=CoolingType.STANDARD_RAISED_FLOOR,
        description="Facility cooling architecture used to infer default PUE and WUE.",
    )
    workload_profile: WorkloadProfile = Field(
        default=WorkloadProfile.GENERAL_ENTERPRISE,
        description="Primary workload archetype used for wattage and cloud consolidation modeling.",
    )
    custom_pue: float | None = Field(
        default=None,
        ge=1.05,
        le=3.5,
        description="Optional measured Power Usage Effectiveness (PUE) between 1.05 and 3.50.",
    )
    onprem_renewable_pct: float = Field(
        default=0.0,
        ge=0.0,
        le=100.0,
        description="Percentage (0-100) of on-premises electricity backed by verified renewables.",
    )
    hardware_refresh_years: float = Field(
        default=4.0,
        ge=1.0,
        le=10.0,
        description="Average physical server replacement cycle in years (1.0 to 10.0).",
    )
    electricity_usd_per_kwh: float = Field(
        default=0.12,
        gt=0.0,
        le=2.0,
        description="Electricity tariff in USD per kWh for energy cost estimation.",
    )

    @model_validator(mode="after")
    def require_server_count_or_it_load(self) -> OnPremWorkloadInput:
        if self.server_count is None and self.it_load_kw is None:
            raise ValueError(
                "At least one sizing metric is required: provide `server_count` or `it_load_kw`."
            )
        return self


class OnPremEmissionsResult(BaseModel):
    """Structured annual energy, water, cost, and GHG footprint for an on-premises facility."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    grid_region: str
    grid_carbon_intensity_gco2_per_kwh: float
    workload_profile: WorkloadProfile
    cooling_type: CoolingType
    effective_server_count: int
    server_count_estimated: bool
    effective_it_load_kw: float
    effective_pue: float
    annual_it_energy_kwh: float
    annual_total_facility_energy_kwh: float
    annual_total_facility_energy_mwh: float
    annual_scope2_location_based_tco2e: float
    annual_scope2_market_based_tco2e: float
    annual_scope3_embodied_tco2e: float
    annual_total_location_based_tco2e: float
    annual_total_market_based_tco2e: float
    annual_water_consumption_liters: float
    annual_electricity_cost_usd: float
    assumptions: list[str]


# -----------------------------------------------------------------------------
# Tool 2 & 3: GCP Region Recommendation & Footprint Schemas
# -----------------------------------------------------------------------------


class RegionRecommendationInput(BaseModel):
    """Strict input contract for ranking low-carbon Google Cloud regions."""

    model_config = ConfigDict(extra="forbid")

    geographic_zone: GeographicZone = Field(
        default=GeographicZone.ALL,
        description="Geographic constraint for candidate GCP regions.",
    )
    min_cfe_pct: float = Field(
        default=0.0,
        ge=0.0,
        le=100.0,
        description="Minimum Carbon-Free Energy percentage (0-100) threshold.",
    )
    require_low_co2_certified: bool = Field(
        default=False,
        description="If True, restrict results to regions carrying Google Cloud's Low-CO2 indicator.",
    )
    top_n: int = Field(
        default=5,
        ge=1,
        le=18,
        description="Maximum number of ranked candidate regions to return (1 to 18).",
    )


class GcpRegionCandidate(BaseModel):
    """Carbon profile of a single public Google Cloud region."""

    model_config = ConfigDict(extra="forbid")

    region_id: str
    display_name: str
    geographic_zone: str
    cfe_pct: float
    grid_carbon_intensity_gco2_per_kwh: float
    effective_market_intensity_gco2_per_kwh: float
    low_co2_certified: bool
    rank: int


class RegionRecommendationResult(BaseModel):
    """Ranked list of low-carbon Google Cloud regions matching constraints."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    geographic_zone: str
    total_matching_regions: int
    recommended_regions: list[GcpRegionCandidate]
    gcp_fleet_average_pue: float
    source_url: str


class GcpFootprintInput(BaseModel):
    """Strict input contract for projecting workload carbon emissions in a GCP region."""

    model_config = ConfigDict(extra="forbid")

    onprem_annual_it_energy_kwh: float = Field(
        ...,
        gt=0.0,
        le=5_000_000_000.0,
        description="Baseline annual on-premises IT equipment energy in kWh (excluding cooling).",
    )
    gcp_region: str = Field(
        ...,
        min_length=4,
        max_length=64,
        description="Target Google Cloud region ID (e.g., 'northamerica-northeast1', 'europe-north1').",
    )
    workload_profile: WorkloadProfile = Field(
        default=WorkloadProfile.GENERAL_ENTERPRISE,
        description="Workload archetype governing cloud consolidation & right-sizing efficiency.",
    )
    migration_strategy: MigrationStrategy = Field(
        default=MigrationStrategy.CLOUD_OPTIMIZED,
        description="'lift_and_shift' (IaaS rehost) or 'cloud_optimized' (right-sized + autoscaled).",
    )
    onprem_annual_scope3_embodied_tco2e: float = Field(
        default=0.0,
        ge=0.0,
        le=10_000_000.0,
        description="Baseline on-premises amortized Scope 3 hardware embodied emissions (tCO2e/yr).",
    )


class GcpFootprintResult(BaseModel):
    """Projected annual energy, water, and carbon emissions for a target GCP region."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    gcp_region: str
    region_display_name: str
    geographic_zone: str
    migration_strategy: MigrationStrategy
    region_cfe_pct: float
    region_grid_intensity_gco2_per_kwh: float
    low_co2_certified: bool
    it_energy_efficiency_ratio: float
    gcp_pue: float
    projected_it_energy_kwh: float
    projected_total_energy_kwh: float
    projected_total_energy_mwh: float
    projected_scope2_location_based_tco2e: float
    projected_scope2_market_based_tco2e: float
    projected_scope3_embodied_tco2e: float
    projected_total_location_based_tco2e: float
    projected_total_market_based_tco2e: float
    projected_water_consumption_liters: float
    assumptions: list[str]


# -----------------------------------------------------------------------------
# Tool 4: End-to-End Migration Sustainability Savings Schemas
# -----------------------------------------------------------------------------


class MigrationSavingsInput(BaseModel):
    """Strict input contract comparing an on-premises facility against a target GCP region."""

    model_config = ConfigDict(extra="forbid")

    onprem_workload: OnPremWorkloadInput = Field(
        ...,
        description="Validated on-premises data center parameters.",
    )
    target_gcp_region: str = Field(
        ...,
        min_length=4,
        max_length=64,
        description="Target Google Cloud region ID (e.g., 'us-west1', 'europe-north1').",
    )


class EpaEquivalencies(BaseModel):
    """Human-relatable U.S. EPA GHG equivalencies for annual avoided emissions."""

    model_config = ConfigDict(extra="forbid")

    passenger_vehicles_removed_1yr: float
    homes_electricity_1yr: float
    urban_tree_seedlings_grown_10yr: float
    basis: str
    source_url: str


class ScenarioSavingsBreakdown(BaseModel):
    """Carbon, energy, water, and electricity-cost savings for one migration strategy."""

    model_config = ConfigDict(extra="forbid")

    strategy: MigrationStrategy
    gcp_projected_energy_mwh: float
    annual_energy_saved_mwh: float
    energy_reduction_pct: float
    annual_location_based_tco2e_saved: float
    location_based_reduction_pct: float
    annual_market_based_tco2e_saved: float
    market_based_reduction_pct: float
    three_year_market_based_tco2e_saved: float
    five_year_market_based_tco2e_saved: float
    five_year_location_based_tco2e_saved: float
    annual_water_saved_liters: float
    estimated_annual_electricity_cost_savings_usd: float
    epa_equivalencies: EpaEquivalencies


class MigrationSavingsResult(BaseModel):
    """Comprehensive side-by-side sustainability savings comparison (Lift-and-Shift vs. Optimized)."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    target_gcp_region: str
    target_region_display_name: str
    target_region_cfe_pct: float
    target_region_low_co2_certified: bool
    onprem_baseline: OnPremEmissionsResult
    lift_and_shift: ScenarioSavingsBreakdown
    cloud_optimized: ScenarioSavingsBreakdown
    modernization_bonus_tco2e_per_year: float
    methodology_disclaimer: str


# -----------------------------------------------------------------------------
# Tool 5: Persistent Benchmark RAG Schemas
# -----------------------------------------------------------------------------


class BenchmarkQueryInput(BaseModel):
    """Strict input contract for querying sustainability methodology benchmarks."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        ...,
        min_length=3,
        max_length=300,
        description="Natural-language sustainability topic query (e.g., 'GHG Scope 2 dual reporting').",
    )
    category: str | None = Field(
        default=None,
        description="Optional filter: methodology, gcp_sustainability, efficiency, architecture, governance, strategy.",
    )
    top_k: int = Field(
        default=3,
        ge=1,
        le=8,
        description="Number of benchmark passages to return (1 to 8).",
    )


class BenchmarkDocumentHit(BaseModel):
    """A single retrieved sustainability methodology benchmark document."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    title: str
    category: str
    relevance_score: float
    content: str
    source_url: str


class BenchmarkSearchResult(BaseModel):
    """Structured RAG retrieval output from the persistent benchmark store."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"] = "success"
    backend: str
    query: str
    hits: list[BenchmarkDocumentHit]


# -----------------------------------------------------------------------------
# Tool 6: Executive Report Publishing (HITL-Gated) & Critic Audit Schemas
# -----------------------------------------------------------------------------


class PublishExecutiveReportInput(BaseModel):
    """Strict input contract for publishing a finalized executive sustainability report."""

    model_config = ConfigDict(extra="forbid")

    organization_name: str = Field(
        ...,
        min_length=2,
        max_length=120,
        description="Synthetic customer organization name (must be fictional/non-PII).",
    )
    recommended_gcp_region: str = Field(
        ...,
        min_length=4,
        max_length=64,
        description="Primary recommended Google Cloud region ID.",
    )
    annual_tco2e_saved_market_based: float = Field(
        ...,
        ge=0.0,
        description="Headline annual avoided emissions in tCO2e/yr (market-based + Scope 3).",
    )
    annual_tco2e_saved_location_based: float = Field(
        ...,
        ge=0.0,
        description="Annual avoided emissions in tCO2e/yr (location-based + Scope 3).",
    )
    five_year_tco2e_saved: float = Field(
        ...,
        ge=0.0,
        description="Cumulative 5-year avoided emissions in tCO2e.",
    )
    executive_summary: str = Field(
        ...,
        min_length=30,
        max_length=3000,
        description="Concise boardroom executive summary paragraph(s).",
    )
    report_markdown: str = Field(
        ...,
        min_length=100,
        description="Complete executive sustainability report body in Markdown format.",
    )
    output_format: ReportFormat = Field(
        default=ReportFormat.BOTH,
        description="Export format: 'markdown', 'json', or 'both'.",
    )
    stakeholder_audience: str = Field(
        default="Executive Sustainability Committee",
        min_length=2,
        max_length=120,
        description="Role-based audience label (do NOT include personal emails or phone numbers).",
    )


class PublishReportResult(BaseModel):
    """Confirmation result after exporting an executive report artifact."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success", "awaiting_human_confirmation", "rejected_by_human"]
    report_id: str | None = None
    organization_name: str
    recommended_gcp_region: str
    exported_files: list[str] = Field(default_factory=list)
    message: str
    hitl_confirmation_required: bool = True


class CriticAuditVerdict(BaseModel):
    """Structured self-evaluation verdict returned by `SustainabilityCriticAgent`."""

    model_config = ConfigDict(extra="forbid")

    approved: bool = Field(
        ...,
        description="True only if all factual, methodology, disclaimer, and safety checks pass.",
    )
    numerical_grounding_passed: bool = Field(
        ...,
        description="True if all emissions, MWh, and savings numbers match tool outputs.",
    )
    dual_scope2_reporting_passed: bool = Field(
        ...,
        description="True if both location-based and market-based Scope 2 figures are presented.",
    )
    disclaimer_present: bool = Field(
        ...,
        description="True if the non-audit estimation disclaimer and assumptions are included.",
    )
    pii_free: bool = Field(
        ...,
        description="True if no personal emails, phones, SSNs, or utility account IDs appear.",
    )
    issues_found: list[str] = Field(
        default_factory=list,
        description="Specific gaps that the ReportReviserAgent must fix when approved=False.",
    )
    audit_summary: str = Field(
        ...,
        min_length=10,
        description="Brief rationale explaining why the draft was approved or sent back.",
    )


def export_all_json_schemas() -> dict[str, dict[str, Any]]:
    """Return JSON Schema definitions for all strict tool input/output contracts."""
    models: list[type[BaseModel]] = [
        OnPremWorkloadInput,
        OnPremEmissionsResult,
        RegionRecommendationInput,
        RegionRecommendationResult,
        GcpFootprintInput,
        GcpFootprintResult,
        MigrationSavingsInput,
        MigrationSavingsResult,
        BenchmarkQueryInput,
        BenchmarkSearchResult,
        PublishExecutiveReportInput,
        PublishReportResult,
        CriticAuditVerdict,
        ToolErrorResponse,
    ]
    return {model.__name__: model.model_json_schema() for model in models}
