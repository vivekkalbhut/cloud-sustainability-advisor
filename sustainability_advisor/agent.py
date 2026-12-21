"""ADK Application entrypoint exporting `app`, `root_agent`, and runtime factory helpers.

Discovered automatically by `adk web`, `adk run`, `adk eval`, and Vertex AI Agent Engine.
Wires together:
- OpenTelemetry distributed tracing + structured JSON logging with active PII redaction
- Google Cloud Secret Manager credential hydration (zero hardcoded API keys)
- Persistent RAG benchmark store (SQLite vector store / Vertex AI Search)
- Non-blocking AsyncMemoryConsolidator + Vertex AI Memory Bank
- Multi-agent ADK graph with Flash/Pro Strategic Model Routing
- `EventsCompactionConfig`, optional `ContextCacheConfig`, `ResumabilityConfig` (HITL),
  and global `SustainabilityGuardrailPlugin` + `ObservabilityPlugin`.
"""

from __future__ import annotations

from typing import Any

from sustainability_advisor.agents.coordinator import build_coordinator_agent
from sustainability_advisor.config.models import ModelRouter
from sustainability_advisor.config.secrets import SecretProvider
from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.memory.async_memory import (
    AsyncMemoryConsolidator,
    create_adk_memory_service,
)
from sustainability_advisor.memory.benchmark_store import PersistentBenchmarkStore
from sustainability_advisor.memory.compaction import (
    build_compaction_config,
    build_context_cache_config,
)
from sustainability_advisor.memory.session_store import create_session_service
from sustainability_advisor.observability.logging import configure_logging, get_logger
from sustainability_advisor.observability.tracing import configure_tracing
from sustainability_advisor.plugins.guardrails import SustainabilityGuardrailPlugin
from sustainability_advisor.plugins.observability import ObservabilityPlugin
from sustainability_advisor.tools.benchmark_retriever import register_benchmark_search_backend

_logger = get_logger("sustainability_advisor.agent")


def build_runtime_components(
    settings: AppSettings | None = None,
) -> dict[str, Any]:
    """Bootstrap observability, secrets, persistent RAG, memory consolidator, and ADK App."""
    cfg = settings or get_settings()

    trace_backend = configure_tracing(cfg)
    log_backend = configure_logging(cfg)

    secret_provider = SecretProvider(cfg)
    cred_status = secret_provider.hydrate_runtime_credentials()

    # Bind persistent SQLite vector store / Vertex AI Search into the benchmark tool.
    benchmark_store = PersistentBenchmarkStore(cfg)
    register_benchmark_search_backend(benchmark_store.search)

    router = ModelRouter(cfg)
    adk_memory_service = create_adk_memory_service(cfg)
    memory_consolidator = AsyncMemoryConsolidator(
        cfg,
        adk_memory_service=adk_memory_service,
    )

    coordinator = build_coordinator_agent(router, memory_consolidator)

    from google.adk.apps.app import App, ResumabilityConfig

    guardrail_plugin = SustainabilityGuardrailPlugin(cfg, enforce_critic_approval=True)
    observability_plugin = ObservabilityPlugin()

    app_kwargs: dict[str, Any] = {
        "name": cfg.app_name,
        "root_agent": coordinator,
        "plugins": [guardrail_plugin, observability_plugin],
        "events_compaction_config": build_compaction_config(cfg, router),
        "resumability_config": ResumabilityConfig(is_resumable=True),
    }
    cache_cfg = build_context_cache_config(cfg)
    if cache_cfg is not None:
        app_kwargs["context_cache_config"] = cache_cfg

    adk_app = App(**app_kwargs)

    _logger.info(
        "sustainability_advisor_bootstrapped",
        app_name=cfg.app_name,
        environment=cfg.app_env,
        trace_backend=trace_backend,
        log_backend=log_backend,
        credential_sources=cred_status,
        model_routing=router.routing_table(),
        hitl_enabled=cfg.require_hitl_for_publish,
        compaction_interval=cfg.compaction_interval,
    )

    return {
        "settings": cfg,
        "app": adk_app,
        "root_agent": coordinator,
        "router": router,
        "secret_provider": secret_provider,
        "benchmark_store": benchmark_store,
        "memory_consolidator": memory_consolidator,
        "adk_memory_service": adk_memory_service,
        "guardrail_plugin": guardrail_plugin,
        "observability_plugin": observability_plugin,
    }


def create_runner(settings: AppSettings | None = None) -> tuple[Any, dict[str, Any]]:
    """Create a production-configured ADK `Runner` with persistent sessions & memory."""
    from google.adk.runners import Runner

    components = build_runtime_components(settings)
    cfg: AppSettings = components["settings"]
    session_service = create_session_service(cfg, components["secret_provider"])

    runner = Runner(
        app=components["app"],
        session_service=session_service,
        memory_service=components["adk_memory_service"],
        auto_create_session=True,
    )
    components["session_service"] = session_service
    components["runner"] = runner
    return runner, components


# Module-level exports expected by `adk web`, `adk run`, and `adk eval`.
_DEFAULT_COMPONENTS: dict[str, Any] | None = None
app: Any = None
root_agent: Any = None

try:
    _DEFAULT_COMPONENTS = build_runtime_components()
    app = _DEFAULT_COMPONENTS["app"]
    root_agent = _DEFAULT_COMPONENTS["root_agent"]
except ImportError:  # pragma: no cover - allows importing in environments without google-adk
    pass
