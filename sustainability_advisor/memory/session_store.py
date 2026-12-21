"""Persistent ADK SessionService factory (SQLite, Cloud SQL PostgreSQL, or Vertex AI).

Ensures multi-turn data center assessments, scenario comparisons, and HITL confirmation
checkpoints survive process restarts across both local development and GCP production.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sustainability_advisor.config.secrets import SecretProvider
from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.observability.logging import get_logger

_logger = get_logger("sustainability_advisor.memory.session_store")


def _ensure_sqlite_parent_dir(db_url: str) -> None:
    """Create parent directory for file-backed SQLite URLs like `sqlite+aiosqlite:///./data/s.db`."""
    if ":///" not in db_url or ":memory:" in db_url:
        return
    file_part = db_url.split(":///", maxsplit=1)[1]
    if file_part:
        Path(file_part).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


def create_session_service(
    settings: AppSettings | None = None,
    secret_provider: SecretProvider | None = None,
) -> Any:
    """Instantiate the configured ADK persistent SessionService.

    Supported backends (`SESSION_BACKEND`):
    - ``"sqlite"``: Local persistent SQLite via ADK ``DatabaseSessionService`` (default).
    - ``"postgres"``: Cloud SQL PostgreSQL via ADK ``DatabaseSessionService`` with DB URL
      fetched securely from Google Cloud Secret Manager.
    - ``"vertex_ai"``: Fully managed ``VertexAiSessionService`` on Vertex AI Agent Engine.
    """
    cfg = settings or get_settings()
    secrets = secret_provider or SecretProvider(cfg)

    if cfg.session_backend == "vertex_ai":
        if not cfg.gcp_project_id:
            raise ValueError("GCP_PROJECT_ID must be set when SESSION_BACKEND='vertex_ai'.")
        from google.adk.sessions import VertexAiSessionService

        _logger.info(
            "session_service_initialized",
            backend="vertex_ai",
            gcp_location=cfg.gcp_location,
            agent_engine_id=cfg.agent_engine_id or "default",
        )
        return VertexAiSessionService(
            project=cfg.gcp_project_id,
            location=cfg.gcp_location,
            agent_engine_id=cfg.agent_engine_id or None,
        )

    from google.adk.sessions import DatabaseSessionService

    if cfg.session_backend == "postgres":
        db_url = secrets.get_secret(
            cfg.secret_name_database_url,
            env_var="SESSION_DB_URL",
            required=True,
        )
        assert db_url is not None
        _logger.info("session_service_initialized", backend="postgres_database_session_service")
        return DatabaseSessionService(db_url=db_url)

    # Default persistent local SQLite database
    _ensure_sqlite_parent_dir(cfg.session_db_url)
    _logger.info(
        "session_service_initialized",
        backend="sqlite_database_session_service",
        db_url=cfg.session_db_url,
    )
    return DatabaseSessionService(db_url=cfg.session_db_url)
