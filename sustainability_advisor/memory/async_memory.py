"""Non-blocking async long-term memory consolidation with PII redaction.

Expensive memory extraction and persistence run in background `asyncio` tasks triggered
after agent completion so user-facing response latency is never blocked. Every memory
record is scrubbed through `PiiRedactor` before hitting SQLite or Vertex AI Memory Bank.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.observability.logging import get_logger
from sustainability_advisor.observability.pii_redaction import get_pii_redactor
from sustainability_advisor.observability.tracing import get_current_trace_context, traced_span

_logger = get_logger("sustainability_advisor.memory.async_memory")


@dataclass(frozen=True)
class MemoryFact:
    """Sanitized cross-session sustainability memory for a synthetic organization."""

    user_id: str
    organization_name: str
    summary: str
    preferred_gcp_regions: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    session_id: str = ""
    updated_at_utc: str = ""


def create_adk_memory_service(settings: AppSettings | None = None) -> Any:
    """Create the ADK `BaseMemoryService` (Vertex AI Memory Bank in GCP or InMemory locally)."""
    cfg = settings or get_settings()
    if cfg.memory_backend == "vertex_memory_bank":
        if not cfg.gcp_project_id:
            raise ValueError(
                "GCP_PROJECT_ID must be set when MEMORY_BACKEND='vertex_memory_bank'."
            )
        from google.adk.memory import VertexAiMemoryBankService

        _logger.info(
            "adk_memory_service_initialized",
            backend="vertex_memory_bank",
            gcp_location=cfg.gcp_location,
        )
        return VertexAiMemoryBankService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.agent_engine_id or None,
        )

    from google.adk.memory import InMemoryMemoryService

    _logger.info("adk_memory_service_initialized", backend="in_memory_plus_sqlite_consolidator")
    return InMemoryMemoryService()


class AsyncMemoryConsolidator:
    """Background async worker consolidating PII-scrubbed sustainability insights across sessions."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        db_path: Path | None = None,
        adk_memory_service: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._db_path = db_path or self._settings.memory_db_path
        self._adk_memory_service = adk_memory_service
        self._redactor = get_pii_redactor()
        self._pending_tasks: set[asyncio.Task[Any]] = set()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS organization_memories (
                    memory_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    organization_name TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    preferred_regions_json TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_org_mem_user ON organization_memories(user_id)"
            )
            conn.commit()

    def schedule_consolidation(
        self,
        *,
        user_id: str,
        organization_name: str,
        summary: str,
        preferred_gcp_regions: list[str] | None = None,
        tags: list[str] | None = None,
        session_id: str = "",
        adk_session: Any | None = None,
        simulated_delay_seconds: float = 0.0,
    ) -> asyncio.Task[None]:
        """Fire-and-forget async memory consolidation that NEVER blocks the caller turn.

        Captures the active OpenTelemetry `trace_id` before returning so the background
        task links cleanly back to the originating user request span.
        """
        origin_trace_id = get_current_trace_context().get("trace_id") or None
        task = asyncio.create_task(
            self._consolidate_worker(
                user_id=user_id,
                organization_name=organization_name,
                summary=summary,
                preferred_gcp_regions=preferred_gcp_regions or [],
                tags=tags or [],
                session_id=session_id,
                adk_session=adk_session,
                origin_trace_id=origin_trace_id,
                simulated_delay_seconds=simulated_delay_seconds,
            ),
            name=f"memory-consolidate-{session_id or 'anon'}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return task

    async def _consolidate_worker(
        self,
        *,
        user_id: str,
        organization_name: str,
        summary: str,
        preferred_gcp_regions: list[str],
        tags: list[str],
        session_id: str,
        adk_session: Any | None,
        origin_trace_id: str | None,
        simulated_delay_seconds: float,
    ) -> None:
        with traced_span(
            "memory.async_consolidate",
            attributes={
                "memory.user_id": user_id,
                "memory.session_id": session_id,
                "memory.backend": self._settings.memory_backend,
            },
            parent_trace_id=origin_trace_id,
        ):
            if simulated_delay_seconds > 0:
                await asyncio.sleep(simulated_delay_seconds)

            # Mandatory PII redaction before writing to any persistent memory store.
            clean_org = self._redactor.redact_text(organization_name).sanitized_text
            clean_summary = self._redactor.redact_text(summary).sanitized_text
            clean_regions = [
                self._redactor.redact_text(r).sanitized_text for r in preferred_gcp_regions
            ]
            clean_tags = [self._redactor.redact_text(t).sanitized_text for t in tags]
            now_iso = datetime.now(tz=timezone.utc).isoformat()

            await asyncio.to_thread(
                self._write_sqlite_record,
                user_id,
                clean_org,
                clean_summary,
                clean_regions,
                clean_tags,
                session_id,
                now_iso,
            )

            # Also forward completed ADK session to Vertex AI Memory Bank when configured.
            if self._adk_memory_service is not None and adk_session is not None:
                try:
                    await self._adk_memory_service.add_session_to_memory(adk_session)
                except Exception as exc:  # noqa: BLE001
                    _logger.warning(
                        "adk_memory_bank_sync_failed",
                        error_type=type(exc).__name__,
                        session_id=session_id,
                    )

            _logger.info(
                "async_memory_consolidated",
                user_id=user_id,
                organization_name=clean_org,
                session_id=session_id,
                region_count=len(clean_regions),
            )

    def _write_sqlite_record(
        self,
        user_id: str,
        organization_name: str,
        summary: str,
        preferred_gcp_regions: list[str],
        tags: list[str],
        session_id: str,
        updated_at_utc: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO organization_memories (
                    user_id, organization_name, summary,
                    preferred_regions_json, tags_json, session_id, updated_at_utc
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    organization_name,
                    summary,
                    json.dumps(preferred_gcp_regions),
                    json.dumps(tags),
                    session_id,
                    updated_at_utc,
                ),
            )
            conn.commit()

    def recall_memories(
        self,
        user_id: str,
        *,
        query: str | None = None,
        limit: int = 5,
    ) -> list[MemoryFact]:
        """Retrieve prior PII-scrubbed sustainability assessments for `user_id`."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM organization_memories
                WHERE user_id = ?
                ORDER BY memory_id DESC
                LIMIT ?
                """,
                (user_id, max(limit * 3, 15)),
            ).fetchall()

        facts: list[MemoryFact] = []
        query_terms = set(query.lower().split()) if query else set()
        for row in rows:
            fact = MemoryFact(
                user_id=str(row["user_id"]),
                organization_name=str(row["organization_name"]),
                summary=str(row["summary"]),
                preferred_gcp_regions=list(json.loads(row["preferred_regions_json"])),
                tags=list(json.loads(row["tags_json"])),
                session_id=str(row["session_id"]),
                updated_at_utc=str(row["updated_at_utc"]),
            )
            if query_terms:
                haystack = f"{fact.organization_name} {fact.summary} {' '.join(fact.preferred_gcp_regions)} {' '.join(fact.tags)}".lower()
                if not any(term in haystack for term in query_terms):
                    continue
            facts.append(fact)
            if len(facts) >= limit:
                break
        return facts

    @property
    def pending_task_count(self) -> int:
        """Number of background consolidation tasks currently in flight."""
        return len(self._pending_tasks)

    async def flush(self) -> None:
        """Await all in-flight background memory tasks (used on shutdown and in tests)."""
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)
