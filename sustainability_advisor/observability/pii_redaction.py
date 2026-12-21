"""Active PII redaction pipeline backed by Google Cloud DLP with local deterministic fallback.

Customers evaluating on-premises data centers frequently paste facility manager emails,
phone numbers, utility billing account IDs, or internal IP addresses. This scrubber runs
automatically inside both the structured logging processor and the async memory pipeline
so sensitive information is never written to logs, traces, or persistent memory stores.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from sustainability_advisor.config.settings import AppSettings, get_settings

# Ordered regex rules (most specific first) for deterministic local scrubbing & defense-in-depth.
_LOCAL_PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "API_KEY_OR_TOKEN",
        re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9\-._~+/]+=*)\b"),
        "[REDACTED_SECRET]",
    ),
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "US_SOCIAL_SECURITY_NUMBER",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED_SSN]",
    ),
    (
        "CREDIT_CARD_NUMBER",
        re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        "[REDACTED_CREDIT_CARD]",
    ),
    (
        "UTILITY_ACCOUNT_ID",
        re.compile(
            r"(?i)\b(?:utility|billing|account|meter)\s*(?:id|no|num|number|#)?\s*[:#-]?\s*[A-Z0-9]{2,4}-?\d{5,12}\b"
        ),
        "[REDACTED_UTILITY_ACCOUNT]",
    ),
    (
        "PHONE_NUMBER",
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-])?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)"),
        "[REDACTED_PHONE]",
    ),
    (
        "IP_ADDRESS",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
        "[REDACTED_IP_ADDRESS]",
    ),
]

# Dictionary keys whose entire value should always be masked regardless of format.
_SENSITIVE_KEY_SUBSTRINGS = (
    "api_key",
    "password",
    "secret",
    "token",
    "authorization",
    "ssn",
    "credit_card",
    "private_key",
)

_CLOUD_DLP_INFO_TYPES = [
    {"name": "EMAIL_ADDRESS"},
    {"name": "PHONE_NUMBER"},
    {"name": "US_SOCIAL_SECURITY_NUMBER"},
    {"name": "CREDIT_CARD_NUMBER"},
    {"name": "IP_ADDRESS"},
    {"name": "PERSON_NAME"},
    {"name": "STREET_ADDRESS"},
]


@dataclass(frozen=True)
class RedactionResult:
    """Audit summary of a PII scrubbing pass."""

    sanitized_text: str
    redaction_count: int
    findings_by_type: dict[str, int] = field(default_factory=dict)
    backend: str = "local_regex"


class PiiRedactor:
    """Scrubs sensitive PII using Google Cloud DLP (when enabled) + local deterministic rules."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        dlp_client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._dlp_client = dlp_client

    def _get_dlp_client(self) -> Any:
        if self._dlp_client is None:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _deidentify_with_cloud_dlp(self, text: str) -> tuple[str, dict[str, int]] | None:
        """Call Google Cloud Sensitive Data Protection (DLP) API when enabled in GCP."""
        if not self._settings.enable_cloud_dlp or not self._settings.gcp_project_id:
            return None

        try:
            client = self._get_dlp_client()
            parent = f"projects/{self._settings.gcp_project_id}/locations/global"
            inspect_config = {
                "info_types": _CLOUD_DLP_INFO_TYPES,
                "min_likelihood": "LIKELY",
            }
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {}
                            }
                        }
                    ]
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                }
            )
            sanitized = response.item.value
            findings: dict[str, int] = {}
            overview = getattr(response, "overview", None)
            if overview:
                for summary in getattr(overview, "transformation_summaries", []):
                    info_type = getattr(getattr(summary, "info_type", None), "name", "DLP_PII")
                    count = sum(getattr(r, "count", 0) for r in getattr(summary, "results", []))
                    if count:
                        findings[info_type] = findings.get(info_type, 0) + int(count)
            return sanitized, findings
        except Exception:  # noqa: BLE001
            # Fail safe: fall back immediately to deterministic local regex scrubbing
            # so PII is NEVER left unredacted if Cloud DLP is unreachable.
            return None

    def redact_text(self, text: str) -> RedactionResult:
        """Scrub PII from a string and report counts by info type."""
        if not text:
            return RedactionResult(sanitized_text=text, redaction_count=0)

        current = text
        findings: dict[str, int] = {}
        backend = "local_regex"

        dlp_outcome = self._deidentify_with_cloud_dlp(current)
        if dlp_outcome is not None:
            current, dlp_findings = dlp_outcome
            findings.update(dlp_findings)
            backend = "cloud_dlp+local_regex"

        # Always run local deterministic rules as defense-in-depth (e.g., API keys, utility IDs).
        for info_type, pattern, replacement in _LOCAL_PII_PATTERNS:
            current, count = pattern.subn(replacement, current)
            if count > 0:
                findings[info_type] = findings.get(info_type, 0) + count

        return RedactionResult(
            sanitized_text=current,
            redaction_count=sum(findings.values()),
            findings_by_type=findings,
            backend=backend,
        )

    def redact_structure(self, payload: Any) -> Any:
        """Recursively scrub PII and secret keys across dicts, lists, tuples, and strings."""
        if isinstance(payload, str):
            return self.redact_text(payload).sanitized_text
        if isinstance(payload, dict):
            sanitized: dict[str, Any] = {}
            for key, value in payload.items():
                key_lower = str(key).lower()
                if any(secret_sub in key_lower for secret_sub in _SENSITIVE_KEY_SUBSTRINGS):
                    sanitized[key] = "[REDACTED_SECRET_FIELD]"
                else:
                    sanitized[key] = self.redact_structure(value)
            return sanitized
        if isinstance(payload, list):
            return [self.redact_structure(item) for item in payload]
        if isinstance(payload, tuple):
            return tuple(self.redact_structure(item) for item in payload)
        return payload

    def contains_pii(self, text: str) -> bool:
        """Return True if any deterministic PII pattern is detected in `text`."""
        if not text:
            return False
        return any(pattern.search(text) for _, pattern, _ in _LOCAL_PII_PATTERNS)


@lru_cache(maxsize=1)
def get_pii_redactor() -> PiiRedactor:
    """Return the process-wide cached PiiRedactor."""
    return PiiRedactor()
