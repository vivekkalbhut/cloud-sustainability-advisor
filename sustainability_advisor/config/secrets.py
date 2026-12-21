"""Secure secret management backed by Google Cloud Secret Manager.

Enforces zero hardcoded credentials across the repository:
- In staging/production (`ENABLE_SECRET_MANAGER=true`), secrets are retrieved
  programmatically from Google Cloud Secret Manager via Application Default
  Credentials (Workload Identity / service account IAM) and cached in memory
  with a bounded TTL.
- In local development (`ENABLE_SECRET_MANAGER=false`), falls back cleanly to
  explicitly named environment variables without ever printing secret values.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any

from sustainability_advisor.config.settings import AppSettings, get_settings


class SecretResolutionError(RuntimeError):
    """Raised when a required secret cannot be securely resolved."""


@dataclass(frozen=True)
class _CachedSecret:
    value: str
    expires_at: float
    source: str


class SecretProvider:
    """Retrieves runtime secrets from Google Cloud Secret Manager with TTL caching."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._cache: dict[str, _CachedSecret] = {}

    def _get_client(self) -> Any:
        """Lazily initialize the Secret Manager client so local tests stay offline."""
        if self._client is None:
            try:
                from google.cloud import secretmanager
            except ImportError as exc:
                raise SecretResolutionError(
                    "google-cloud-secret-manager is not installed. "
                    "Install project dependencies or set ENABLE_SECRET_MANAGER=false locally."
                ) from exc
            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def _fetch_from_gcp(self, secret_name: str, version: str = "latest") -> str:
        project_id = self._settings.gcp_project_id
        if not project_id:
            raise SecretResolutionError(
                "GCP_PROJECT_ID must be configured when ENABLE_SECRET_MANAGER=true."
            )
        resource_path = f"projects/{project_id}/secrets/{secret_name}/versions/{version}"
        try:
            client = self._get_client()
            response = client.access_secret_version(request={"name": resource_path})
            payload = response.payload.data.decode("utf-8").strip()
        except Exception as exc:  # noqa: BLE001
            raise SecretResolutionError(
                f"Failed to access secret '{secret_name}' (version='{version}') "
                f"from Google Cloud Secret Manager."
            ) from exc

        if not payload:
            raise SecretResolutionError(
                f"Secret '{secret_name}' in Google Cloud Secret Manager resolved to an empty value."
            )
        return payload

    def get_secret(
        self,
        secret_name: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = True,
    ) -> str | None:
        """Resolve a secret by logical Secret Manager name, with local env fallback.

        Args:
            secret_name: The secret ID in Google Cloud Secret Manager.
            env_var: Local environment variable name used ONLY when Secret Manager
                is disabled (local dev / CI unit tests).
            version: Secret Manager version (defaults to ``"latest"``).
            required: If True, raises ``SecretResolutionError`` when unavailable.

        Returns:
            The resolved secret string, or ``None`` if ``required=False`` and unset.
        """
        cache_key = f"{secret_name}:{version}"
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached and cached.expires_at > now:
            return cached.value

        value: str | None = None
        source = "unset"

        if self._settings.enable_secret_manager:
            value = self._fetch_from_gcp(secret_name, version=version)
            source = "gcp_secret_manager"
        elif env_var:
            env_val = os.getenv(env_var, "").strip()
            if env_val:
                value = env_val
                source = f"env:{env_var}"

        if value is None:
            if required:
                hint = (
                    f"Create secret '{secret_name}' in GCP Secret Manager"
                    if self._settings.enable_secret_manager
                    else f"Set environment variable '{env_var}' in your local .env file"
                )
                raise SecretResolutionError(f"Missing required secret '{secret_name}'. {hint}.")
            return None

        self._cache[cache_key] = _CachedSecret(
            value=value,
            expires_at=now + self._settings.secret_cache_ttl_seconds,
            source=source,
        )
        return value

    def hydrate_runtime_credentials(self) -> dict[str, str]:
        """Load non-ADC runtime credentials into process env without logging values.

        When `GOOGLE_GENAI_USE_VERTEXAI=true`, Google Cloud ADC/Workload Identity is
        preferred and `GOOGLE_API_KEY` is optional. Otherwise, resolves the Gemini API
        key securely from Secret Manager (or local `.env`).

        Returns:
            Safe diagnostic dictionary describing resolution sources (NEVER raw values).
        """
        status: dict[str, str] = {}

        if not self._settings.use_vertex_ai:
            api_key = self.get_secret(
                self._settings.secret_name_google_api_key,
                env_var="GOOGLE_API_KEY",
                required=False,
            )
            if api_key:
                os.environ["GOOGLE_API_KEY"] = api_key
                status["google_api_key"] = self._source_for(
                    self._settings.secret_name_google_api_key
                )
            else:
                status["google_api_key"] = "unset"
        else:
            status["vertex_ai_auth"] = "application_default_credentials"

        if self._settings.session_backend == "postgres":
            db_url = self.get_secret(
                self._settings.secret_name_database_url,
                env_var="SESSION_DB_URL",
                required=True,
            )
            if db_url:
                os.environ["SESSION_DB_URL"] = db_url
                status["session_db_url"] = self._source_for(
                    self._settings.secret_name_database_url
                )

        return status

    def _source_for(self, secret_name: str, version: str = "latest") -> str:
        cached = self._cache.get(f"{secret_name}:{version}")
        return cached.source if cached else "unknown"

    def clear_cache(self) -> None:
        """Invalidate in-memory cached secrets (useful for rotation and tests)."""
        self._cache.clear()
