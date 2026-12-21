"""Application settings with clean local-development vs. GCP-production toggles.

Non-secret configuration is read from environment variables (and an optional local
`.env` file). Secrets are NEVER stored here — use `SecretProvider` in
`sustainability_advisor.config.secrets` instead.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional when python-dotenv is absent
    load_dotenv = None

SessionBackend = Literal["sqlite", "postgres", "vertex_ai"]
MemoryBackend = Literal["local_sqlite", "vertex_memory_bank"]
BenchmarkBackend = Literal["local_vector", "vertex_ai_search"]

_VALID_SESSION_BACKENDS = {"sqlite", "postgres", "vertex_ai"}
_VALID_MEMORY_BACKENDS = {"local_sqlite", "vertex_memory_bank"}
_VALID_BENCHMARK_BACKENDS = {"local_vector", "vertex_ai_search"}


def _parse_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw.strip())
    if value < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum}, got {value}")
    return value


@dataclass(frozen=True)
class AppSettings:
    """Immutable runtime settings for the Cloud Sustainability Advisor."""

    # Runtime identity
    app_env: str = "local"
    app_name: str = "cloud_sustainability_advisor"

    # Google Cloud / Vertex AI targeting
    use_vertex_ai: bool = False
    gcp_project_id: str = ""
    gcp_location: str = "us-central1"
    agent_engine_id: str = ""

    # Secret Manager configuration (names only — never raw secret values)
    enable_secret_manager: bool = False
    secret_cache_ttl_seconds: int = 300
    secret_name_google_api_key: str = "sustainability-advisor-gemini-api-key"
    secret_name_database_url: str = "sustainability-advisor-database-url"

    # Strategic Model Routing tiers
    model_fast: str = "gemini-2.5-flash"
    model_reasoning: str = "gemini-2.5-pro"

    # Session, Memory, Compaction, and RAG Benchmark backends
    session_backend: SessionBackend = "sqlite"
    session_db_url: str = "sqlite+aiosqlite:///./data_runtime/sessions.db"
    memory_backend: MemoryBackend = "local_sqlite"
    memory_db_path: Path = Path("./data_runtime/long_term_memory.db")
    benchmark_backend: BenchmarkBackend = "local_vector"
    vertex_ai_search_datastore_id: str = ""
    compaction_interval: int = 4
    compaction_overlap_size: int = 1
    enable_context_cache: bool = False

    # Observability, Tracing & Guardrails
    log_level: str = "INFO"
    enable_cloud_trace: bool = False
    otlp_endpoint: str = ""
    enable_cloud_dlp: bool = False
    enable_model_armor: bool = False

    # Executive Report Export & HITL
    report_output_dir: Path = Path("./reports_output")
    require_hitl_for_publish: bool = True

    def __post_init__(self) -> None:
        if self.session_backend not in _VALID_SESSION_BACKENDS:
            raise ValueError(
                f"Invalid SESSION_BACKEND='{self.session_backend}'. "
                f"Expected one of: {sorted(_VALID_SESSION_BACKENDS)}"
            )
        if self.memory_backend not in _VALID_MEMORY_BACKENDS:
            raise ValueError(
                f"Invalid MEMORY_BACKEND='{self.memory_backend}'. "
                f"Expected one of: {sorted(_VALID_MEMORY_BACKENDS)}"
            )
        if self.benchmark_backend not in _VALID_BENCHMARK_BACKENDS:
            raise ValueError(
                f"Invalid BENCHMARK_BACKEND='{self.benchmark_backend}'. "
                f"Expected one of: {sorted(_VALID_BENCHMARK_BACKENDS)}"
            )
        if self.compaction_overlap_size >= self.compaction_interval:
            raise ValueError(
                "COMPACTION_OVERLAP_SIZE must be strictly less than COMPACTION_INTERVAL."
            )

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


def load_settings(*, load_dotenv_file: bool = True) -> AppSettings:
    """Build AppSettings from environment variables (and optional .env file)."""
    if load_dotenv_file and load_dotenv is not None:
        load_dotenv(override=False)

    return AppSettings(
        app_env=os.getenv("APP_ENV", "local"),
        app_name=os.getenv("APP_NAME", "cloud_sustainability_advisor"),
        use_vertex_ai=_parse_bool("GOOGLE_GENAI_USE_VERTEXAI", False),
        gcp_project_id=os.getenv("GCP_PROJECT_ID", ""),
        gcp_location=os.getenv("GCP_LOCATION", "us-central1"),
        agent_engine_id=os.getenv("AGENT_ENGINE_ID", ""),
        enable_secret_manager=_parse_bool("ENABLE_SECRET_MANAGER", False),
        secret_cache_ttl_seconds=_parse_int("SECRET_CACHE_TTL_SECONDS", 300, minimum=1),
        secret_name_google_api_key=os.getenv(
            "SECRET_NAME_GOOGLE_API_KEY", "sustainability-advisor-gemini-api-key"
        ),
        secret_name_database_url=os.getenv(
            "SECRET_NAME_DATABASE_URL", "sustainability-advisor-database-url"
        ),
        model_fast=os.getenv("MODEL_FAST", "gemini-2.5-flash"),
        model_reasoning=os.getenv("MODEL_REASONING", "gemini-2.5-pro"),
        session_backend=os.getenv("SESSION_BACKEND", "sqlite"),  # type: ignore[arg-type]
        session_db_url=os.getenv(
            "SESSION_DB_URL", "sqlite+aiosqlite:///./data_runtime/sessions.db"
        ),
        memory_backend=os.getenv("MEMORY_BACKEND", "local_sqlite"),  # type: ignore[arg-type]
        memory_db_path=Path(os.getenv("MEMORY_DB_PATH", "./data_runtime/long_term_memory.db")),
        benchmark_backend=os.getenv("BENCHMARK_BACKEND", "local_vector"),  # type: ignore[arg-type]
        vertex_ai_search_datastore_id=os.getenv("VERTEX_AI_SEARCH_DATASTORE_ID", ""),
        compaction_interval=_parse_int("COMPACTION_INTERVAL", 4, minimum=2),
        compaction_overlap_size=_parse_int("COMPACTION_OVERLAP_SIZE", 1, minimum=0),
        enable_context_cache=_parse_bool("ENABLE_CONTEXT_CACHE", False),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        enable_cloud_trace=_parse_bool("ENABLE_CLOUD_TRACE", False),
        otlp_endpoint=os.getenv("OTLP_ENDPOINT", ""),
        enable_cloud_dlp=_parse_bool("ENABLE_CLOUD_DLP", False),
        enable_model_armor=_parse_bool("ENABLE_MODEL_ARMOR", False),
        report_output_dir=Path(os.getenv("REPORT_OUTPUT_DIR", "./reports_output")),
        require_hitl_for_publish=_parse_bool("REQUIRE_HITL_FOR_PUBLISH", True),
    )


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached process-wide AppSettings."""
    return load_settings()
