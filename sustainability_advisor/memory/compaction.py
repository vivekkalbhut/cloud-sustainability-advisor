"""Context bloat management via ADK EventsCompactionConfig and Vertex Context Caching.

Multi-turn sustainability consultations frequently compare 4-6 GCP regions and iterate
on executive drafts. Without compaction, raw tool JSON payloads bloat the prompt window,
driving up latency and cost. This module wires:
1. ADK `EventsCompactionConfig` with `LlmEventSummarizer` on the Fast tier (Flash) to
   summarize older event windows non-destructively while keeping raw history in the DB.
2. Optional ADK `ContextCacheConfig` to cache static system constitutions & tool schemas
   on Gemini / Vertex AI.
3. A deterministic `SlidingWindowTokenBudget` helper for offline compaction verification.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sustainability_advisor.config.models import ModelRouter, TaskRole
from sustainability_advisor.config.settings import AppSettings, get_settings


def build_compaction_config(
    settings: AppSettings | None = None,
    router: ModelRouter | None = None,
) -> Any:
    """Build ADK `EventsCompactionConfig` backed by a Flash-tier `LlmEventSummarizer`."""
    cfg = settings or get_settings()
    model_router = router or ModelRouter(cfg)
    summarizer_selection = model_router.for_role(TaskRole.EVENT_COMPACTION_SUMMARIZER)

    from google.adk.apps.app import EventsCompactionConfig
    from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
    from google.adk.models import Gemini

    return EventsCompactionConfig(
        compaction_interval=cfg.compaction_interval,
        overlap_size=cfg.compaction_overlap_size,
        summarizer=LlmEventSummarizer(
            llm=Gemini(model=summarizer_selection.model_name),
        ),
    )


def build_context_cache_config(settings: AppSettings | None = None) -> Any | None:
    """Build ADK `ContextCacheConfig` when `ENABLE_CONTEXT_CACHE=true`."""
    cfg = settings or get_settings()
    if not cfg.enable_context_cache:
        return None

    from google.adk.agents.context_cache_config import ContextCacheConfig

    return ContextCacheConfig(
        min_tokens=2048,
        ttl_seconds=600,
        cache_intervals=5,
    )


@dataclass(frozen=True)
class CompactionWindowResult:
    """Outcome of a sliding-window token-budget compaction pass."""

    compacted_messages: list[dict[str, str]]
    summarized_count: int
    retained_raw_count: int
    estimated_tokens_before: int
    estimated_tokens_after: int


class SlidingWindowTokenBudget:
    """Deterministic sliding-window history compactor for bounded context testing/CLI."""

    def __init__(
        self,
        *,
        max_tokens: int = 4000,
        retain_recent_turns: int = 2,
    ) -> None:
        if retain_recent_turns < 1:
            raise ValueError("retain_recent_turns must be >= 1")
        self._max_tokens = max_tokens
        self._retain_recent_turns = retain_recent_turns

    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Fast ~4-chars-per-token heuristic used for budget checks."""
        return max(1, (len(text) + 3) // 4)

    def compact_if_needed(self, messages: list[dict[str, str]]) -> CompactionWindowResult:
        """Condense older turns into a rolling summary bullet block when exceeding budget."""
        before = sum(self.estimate_tokens(m.get("content", "")) for m in messages)
        if before <= self._max_tokens or len(messages) <= self._retain_recent_turns:
            return CompactionWindowResult(
                compacted_messages=list(messages),
                summarized_count=0,
                retained_raw_count=len(messages),
                estimated_tokens_before=before,
                estimated_tokens_after=before,
            )

        older = messages[: -self._retain_recent_turns]
        recent = messages[-self._retain_recent_turns :]

        bullet_lines = []
        for msg in older:
            role = msg.get("role", "user")
            snippet = " ".join(msg.get("content", "").split())[:140]
            bullet_lines.append(f"- [{role}] {snippet}")

        summary_message = {
            "role": "system",
            "content": "Compacted prior conversation summary:\n" + "\n".join(bullet_lines),
        }
        compacted = [summary_message, *recent]
        after = sum(self.estimate_tokens(m.get("content", "")) for m in compacted)
        return CompactionWindowResult(
            compacted_messages=compacted,
            summarized_count=len(older),
            retained_raw_count=len(recent),
            estimated_tokens_before=before,
            estimated_tokens_after=after,
        )
