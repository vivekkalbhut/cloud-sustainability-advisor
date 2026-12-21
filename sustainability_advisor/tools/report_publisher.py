"""Human-in-the-Loop (HITL) gated tool for publishing Executive Sustainability Reports.

Publishing and exporting an executive sustainability assessment to stakeholders is a
high-stakes action. This tool integrates ADK's native `ToolConfirmation` pause/resume
mechanism (`tool_context.request_confirmation`) so execution halts cleanly until a human
reviewer inspects the headline carbon savings, disclaimers, and audience and explicitly
approves or rejects publication.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from sustainability_advisor.config.settings import get_settings
from sustainability_advisor.schemas.models import (
    PublishExecutiveReportInput,
    PublishReportResult,
    ReportFormat,
    ToolErrorResponse,
    format_validation_error,
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}")


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "executive-report"


def _contains_raw_pii(text: str) -> bool:
    return bool(_EMAIL_RE.search(text) or _PHONE_RE.search(text))


def publish_executive_sustainability_report(
    organization_name: str,
    recommended_gcp_region: str,
    annual_tco2e_saved_market_based: float,
    annual_tco2e_saved_location_based: float,
    five_year_tco2e_saved: float,
    executive_summary: str,
    report_markdown: str,
    output_format: str = "both",
    stakeholder_audience: str = "Executive Sustainability Committee",
    tool_context: Any | None = None,
) -> dict[str, Any]:
    """Finalize and export an Executive Sustainability Report after explicit human confirmation.

    High-stakes action protected by an ADK Human-in-the-Loop (HITL) confirmation hook.
    Before writing report artifacts to disk/storage, this tool verifies strict schema
    compliance, ensures no raw personal emails/phones are embedded in the report, and
    pauses via ``tool_context.request_confirmation(...)`` for human sign-off.

    Args:
        organization_name: Synthetic/fictional organization name for the report header.
        recommended_gcp_region: Primary recommended Google Cloud region ID.
        annual_tco2e_saved_market_based: Headline annual avoided tCO2e (market-based + Scope 3).
        annual_tco2e_saved_location_based: Annual avoided tCO2e (location-based + Scope 3).
        five_year_tco2e_saved: Cumulative 5-year avoided tCO2e under the recommended plan.
        executive_summary: Concise C-suite executive summary (30 to 3,000 characters).
        report_markdown: Full Markdown executive sustainability report (minimum 100 characters)
            including methodology assumptions and non-audit disclaimer.
        output_format: Artifact export format: ``"markdown"``, ``"json"``, or ``"both"``.
        stakeholder_audience: Role-based recipient label (e.g., ``"CFO & VP Infrastructure"``).
            Must NOT contain personal email addresses or phone numbers.
        tool_context: ADK ``ToolContext`` automatically injected by the ADK runtime for
            HITL confirmation state (do not supply manually in LLM tool arguments).

    Returns:
        A validated ``PublishReportResult`` dictionary indicating either:
        - ``status="awaiting_human_confirmation"`` while paused for human sign-off,
        - ``status="rejected_by_human"`` if the reviewer declined publication, or
        - ``status="success"`` with exported report file paths after approval.
        Returns a guided ``ToolErrorResponse`` if validation or PII checks fail.
    """
    tool_name = "publish_executive_sustainability_report"
    try:
        validated = PublishExecutiveReportInput(
            organization_name=organization_name,
            recommended_gcp_region=recommended_gcp_region,
            annual_tco2e_saved_market_based=annual_tco2e_saved_market_based,
            annual_tco2e_saved_location_based=annual_tco2e_saved_location_based,
            five_year_tco2e_saved=five_year_tco2e_saved,
            executive_summary=executive_summary,
            report_markdown=report_markdown,
            output_format=output_format,  # type: ignore[arg-type]
            stakeholder_audience=stakeholder_audience,
        )
    except ValidationError as exc:
        return format_validation_error(
            tool_name,
            exc,
            valid_options=["markdown", "json", "both"],
            custom_hint=(
                "Verify all numeric savings fields are non-negative, `executive_summary` has at "
                "least 30 characters, `report_markdown` has at least 100 characters, and retry."
            ),
        )

    # Privacy guardrail: never publish reports containing raw personal emails or phone numbers.
    if _contains_raw_pii(validated.stakeholder_audience) or _contains_raw_pii(
        validated.report_markdown
    ):
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code="PII_DETECTED_IN_REPORT",
            message="Detected raw personal email address or phone number in report content or audience.",
            invalid_fields=["stakeholder_audience", "report_markdown"],
            valid_options=["Executive Sustainability Committee", "CIO & Sustainability Leadership"],
            recovery_hint=(
                "Remove or redact all personal email addresses and phone numbers from "
                "`stakeholder_audience` and `report_markdown`, replace with role titles, and retry."
            ),
            retryable=True,
        ).model_dump(mode="json")

    settings = get_settings()

    # Human-in-the-Loop Confirmation Gate (ADK native ToolConfirmation)
    if settings.require_hitl_for_publish and tool_context is not None:
        confirmation = getattr(tool_context, "tool_confirmation", None)
        if confirmation is None:
            preview_payload = {
                "organization_name": validated.organization_name,
                "recommended_gcp_region": validated.recommended_gcp_region,
                "annual_tco2e_saved_market_based": validated.annual_tco2e_saved_market_based,
                "annual_tco2e_saved_location_based": validated.annual_tco2e_saved_location_based,
                "five_year_tco2e_saved": validated.five_year_tco2e_saved,
                "stakeholder_audience": validated.stakeholder_audience,
                "output_format": validated.output_format.value,
            }
            tool_context.request_confirmation(
                hint=(
                    f"Approve publishing the Executive Sustainability Report for "
                    f"'{validated.organization_name}' (Target: {validated.recommended_gcp_region}, "
                    f"Headline Savings: {validated.annual_tco2e_saved_market_based:,.1f} tCO2e/yr "
                    f"market-based; {validated.five_year_tco2e_saved:,.1f} tCO2e over 5 years) "
                    f"for audience '{validated.stakeholder_audience}'?"
                ),
                payload=preview_payload,
            )
            return PublishReportResult(
                status="awaiting_human_confirmation",
                organization_name=validated.organization_name,
                recommended_gcp_region=validated.recommended_gcp_region,
                exported_files=[],
                message=(
                    "Publication paused pending explicit human reviewer confirmation of headline "
                    "carbon savings, regional selection, and methodology disclaimers."
                ),
                hitl_confirmation_required=True,
            ).model_dump(mode="json")

        if not getattr(confirmation, "confirmed", False):
            return PublishReportResult(
                status="rejected_by_human",
                organization_name=validated.organization_name,
                recommended_gcp_region=validated.recommended_gcp_region,
                exported_files=[],
                message=(
                    "Human reviewer declined publication. Ask the user which assumptions, target "
                    "regions, or report sections they would like revised before resubmitting."
                ),
                hitl_confirmation_required=True,
            ).model_dump(mode="json")

    # Approved (or HITL disabled for automated non-interactive unit tests): write artifacts.
    output_dir: Path = settings.report_output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    report_id = f"sustainability-report-{_slugify(validated.organization_name)}-{timestamp}"
    exported_files: list[str] = []

    if validated.output_format in (ReportFormat.MARKDOWN, ReportFormat.BOTH):
        md_path = output_dir / f"{report_id}.md"
        md_path.write_text(validated.report_markdown, encoding="utf-8")
        exported_files.append(str(md_path))

    if validated.output_format in (ReportFormat.JSON, ReportFormat.BOTH):
        json_path = output_dir / f"{report_id}.json"
        envelope = {
            "report_id": report_id,
            "generated_at_utc": datetime.now(tz=timezone.utc).isoformat(),
            "organization_name": validated.organization_name,
            "recommended_gcp_region": validated.recommended_gcp_region,
            "stakeholder_audience": validated.stakeholder_audience,
            "headline_metrics": {
                "annual_tco2e_saved_market_based": validated.annual_tco2e_saved_market_based,
                "annual_tco2e_saved_location_based": validated.annual_tco2e_saved_location_based,
                "five_year_tco2e_saved": validated.five_year_tco2e_saved,
            },
            "executive_summary": validated.executive_summary,
            "report_markdown": validated.report_markdown,
        }
        json_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
        exported_files.append(str(json_path))

    return PublishReportResult(
        status="success",
        report_id=report_id,
        organization_name=validated.organization_name,
        recommended_gcp_region=validated.recommended_gcp_region,
        exported_files=exported_files,
        message=(
            f"Executive Sustainability Report '{report_id}' successfully approved and exported."
        ),
        hitl_confirmation_required=settings.require_hitl_for_publish,
    ).model_dump(mode="json")


def build_publish_report_tool() -> Any:
    """Wrap `publish_executive_sustainability_report` in an ADK HITL FunctionTool."""
    from google.adk.tools import FunctionTool

    settings = get_settings()
    return FunctionTool(
        func=publish_executive_sustainability_report,
        require_confirmation=settings.require_hitl_for_publish,
    )
