"""Loaders for publicly sourced sustainability reference datasets."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_DATA_DIR = Path(__file__).resolve().parent


def _load_json(filename: str) -> dict[str, Any]:
    path = _DATA_DIR / filename
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def load_gcp_region_carbon_data() -> dict[str, Any]:
    """Return publicly sourced GCP region CFE% and grid carbon intensity dataset."""
    return _load_json("gcp_region_carbon.json")


@lru_cache(maxsize=1)
def load_grid_baselines() -> dict[str, Any]:
    """Return regional grid intensities, PUE/WUE baselines, and EPA equivalencies."""
    return _load_json("grid_baselines.json")


@lru_cache(maxsize=1)
def load_sustainability_benchmarks() -> list[dict[str, Any]]:
    """Return curated public sustainability methodology benchmark documents."""
    data = _load_json("sustainability_benchmarks.json")
    return list(data.get("documents", []))
