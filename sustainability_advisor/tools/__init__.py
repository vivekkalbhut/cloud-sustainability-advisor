"""Descriptive, schema-validated sustainability calculation and reporting tools.

Uses PEP 562 lazy attribute loading so pure-Python calculation submodules
(`_calculations`) can be imported without requiring optional runtime extras first.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "build_publish_report_tool": (
        "sustainability_advisor.tools.report_publisher",
        "build_publish_report_tool",
    ),
    "calculate_migration_sustainability_savings": (
        "sustainability_advisor.tools.savings_calculator",
        "calculate_migration_sustainability_savings",
    ),
    "estimate_gcp_region_carbon_footprint": (
        "sustainability_advisor.tools.gcp_calculator",
        "estimate_gcp_region_carbon_footprint",
    ),
    "estimate_onprem_datacenter_emissions": (
        "sustainability_advisor.tools.onprem_calculator",
        "estimate_onprem_datacenter_emissions",
    ),
    "publish_executive_sustainability_report": (
        "sustainability_advisor.tools.report_publisher",
        "publish_executive_sustainability_report",
    ),
    "recommend_low_carbon_gcp_regions": (
        "sustainability_advisor.tools.gcp_calculator",
        "recommend_low_carbon_gcp_regions",
    ),
    "register_benchmark_search_backend": (
        "sustainability_advisor.tools.benchmark_retriever",
        "register_benchmark_search_backend",
    ),
    "retrieve_sustainability_benchmarks": (
        "sustainability_advisor.tools.benchmark_retriever",
        "retrieve_sustainability_benchmarks",
    ),
}

__all__ = sorted(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name in _EXPORTS:
        module_path, attr_name = _EXPORTS[name]
        module = import_module(module_path)
        return getattr(module, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
