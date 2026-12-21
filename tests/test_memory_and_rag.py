"""Tests for persistent RAG store, non-blocking async memory, compaction, routing, and secrets."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sustainability_advisor.config.models import ModelRouter, ModelTier, TaskComplexity, TaskRole
from sustainability_advisor.config.secrets import SecretProvider, SecretResolutionError
from sustainability_advisor.config.settings import AppSettings
from sustainability_advisor.memory.async_memory import AsyncMemoryConsolidator
from sustainability_advisor.memory.benchmark_store import PersistentBenchmarkStore
from sustainability_advisor.memory.compaction import SlidingWindowTokenBudget


def test_strategic_model_router_assigns_flash_and_pro_tiers() -> None:
    router = ModelRouter(AppSettings())
    assert router.for_role(TaskRole.COORDINATOR).tier == ModelTier.FAST
    assert router.for_role(TaskRole.ONPREM_ANALYST).tier == ModelTier.FAST
    assert router.for_role(TaskRole.SUSTAINABILITY_CRITIC).tier == ModelTier.FAST
    assert router.for_role(TaskRole.SAVINGS_ARCHITECT).tier == ModelTier.REASONING
    assert router.for_role(TaskRole.REPORT_REVISER).tier == ModelTier.REASONING
    assert router.select_for_complexity(TaskComplexity.LOW, executive_synthesis=True).tier == ModelTier.REASONING


def test_secret_provider_uses_gcp_secret_manager_with_ttl_cache() -> None:
    mock_client = MagicMock()
    resp = MagicMock()
    resp.payload.data = b"synthetic-secret-from-gcp"
    mock_client.access_secret_version.return_value = resp

    provider = SecretProvider(
        AppSettings(enable_secret_manager=True, gcp_project_id="synthetic-proj"),
        client=mock_client,
    )
    assert provider.get_secret("demo-secret") == "synthetic-secret-from-gcp"
    assert provider.get_secret("demo-secret") == "synthetic-secret-from-gcp"
    assert mock_client.access_secret_version.call_count == 1

    local_provider = SecretProvider(AppSettings(enable_secret_manager=False))
    with pytest.raises(SecretResolutionError):
        local_provider.get_secret("missing-secret", env_var="UNSET_SECRET_999", required=True)


def test_persistent_benchmark_store_persists_and_supports_vertex_ai_search(tmp_path: Path) -> None:
    db_path = tmp_path / "benchmarks.db"
    store = PersistentBenchmarkStore(db_path=db_path)
    backend, hits = store.search("PUE cooling efficiency hyperscale", top_k=2)
    assert backend == "persistent_sqlite_vector"
    assert hits[0]["document_id"] == "pue-efficiency-comparison"

    # Mock Vertex AI Search adapter
    mock_vertex = MagicMock()
    mock_vertex.search.return_value = [
        SimpleNamespace(
            document=SimpleNamespace(
                id="vertex-csrd",
                struct_data={
                    "title": "Vertex CSRD Guide",
                    "category": "governance",
                    "content": "EU CSRD ESRS E1 carbon reporting.",
                    "source_url": "https://cloud.google.com/carbon-footprint",
                },
            )
        )
    ]
    v_store = PersistentBenchmarkStore(
        AppSettings(
            benchmark_backend="vertex_ai_search",
            gcp_project_id="synthetic-proj",
            vertex_ai_search_datastore_id="ds-01",
        ),
        db_path=db_path,
        vertex_client=mock_vertex,
    )
    v_backend, v_hits = v_store.search("CSRD", top_k=1)
    assert v_backend == "vertex_ai_search"
    assert v_hits[0]["document_id"] == "vertex-csrd"


@pytest.mark.asyncio
async def test_async_memory_consolidator_is_non_blocking_and_scrubs_pii(tmp_path: Path) -> None:
    db_path = tmp_path / "memory.db"
    consolidator = AsyncMemoryConsolidator(db_path=db_path)

    t0 = time.perf_counter()
    consolidator.schedule_consolidation(
        user_id="architect_01",
        organization_name="Helios Synthetic Retail",
        summary="300 servers in UK; contact cto@helios.example phone (555) 444-5555",
        preferred_gcp_regions=["europe-north1"],
        session_id="sess-async-1",
        simulated_delay_seconds=0.1,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0
    assert consolidator.pending_task_count == 1

    await consolidator.flush()
    assert consolidator.pending_task_count == 0

    reloaded = AsyncMemoryConsolidator(db_path=db_path)
    recalled = reloaded.recall_memories("architect_01", query="helios")
    assert len(recalled) == 1
    assert "cto@helios.example" not in recalled[0].summary
    assert "555" not in recalled[0].summary
    assert "[REDACTED_EMAIL]" in recalled[0].summary


def test_sliding_window_compaction_reduces_token_footprint() -> None:
    compactor = SlidingWindowTokenBudget(max_tokens=100, retain_recent_turns=2)
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"Turn {i}: " + ("carbon data " * 25)}
        for i in range(6)
    ]
    res = compactor.compact_if_needed(history)
    assert res.summarized_count == 4
    assert res.retained_raw_count == 2
    assert res.estimated_tokens_after < res.estimated_tokens_before
