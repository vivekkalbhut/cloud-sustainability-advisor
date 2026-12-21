"""Interactive CLI for GreenShift Cloud Sustainability Advisor (live ADK & offline demo).

Supports:
- Live multi-turn ADK execution with persistent SQLite/GCP sessions and interactive
  Human-in-the-Loop (HITL) approval prompts whenever `publish_executive_sustainability_report`
  triggers `adk_request_confirmation`.
- `--demo-offline`: Runs a deterministic synthetic walkthrough (calculation + PII scrubbing +
  HITL approval prompt + Markdown/JSON report export) without requiring an LLM API key.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sustainability_advisor.config.settings import get_settings
from sustainability_advisor.memory.async_memory import AsyncMemoryConsolidator
from sustainability_advisor.memory.benchmark_store import PersistentBenchmarkStore
from sustainability_advisor.observability.logging import configure_logging, get_logger
from sustainability_advisor.observability.pii_redaction import get_pii_redactor
from sustainability_advisor.observability.tracing import configure_tracing, traced_span
from sustainability_advisor.tools._calculations import compute_migration_savings, rank_gcp_regions

_logger = get_logger("sustainability_advisor.cli")


def _extract_confirmation_call(event: Any) -> Any | None:
    """Return the ADK `adk_request_confirmation` function call part if present in `event`."""
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) if content else None
    if not parts:
        return None
    for part in parts:
        fn_call = getattr(part, "function_call", None)
        if fn_call and getattr(fn_call, "name", "") == "adk_request_confirmation":
            return fn_call
    return None


def _extract_event_text(event: Any) -> str:
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) if content else None
    if not parts:
        return ""
    return "\n".join(str(p.text) for p in parts if getattr(p, "text", None)).strip()


async def _run_live_chat(user_id: str, session_id: str) -> None:
    """Run an interactive ADK session handling multi-turn chat and HITL pause/resume."""
    from google.genai import types as genai_types

    from sustainability_advisor.agent import create_runner

    runner, components = create_runner()
    consolidator: AsyncMemoryConsolidator = components["memory_consolidator"]

    sys.stdout.write(
        "\n=== GreenShift Cloud Sustainability Advisor (ADK Live Mode) ===\n"
        f"Session: {session_id} | User: {user_id}\n"
        "Describe your synthetic on-premises data center (servers or kW, grid, cooling).\n"
        "Type 'exit' or 'quit' to finish.\n\n"
    )

    try:
        while True:
            try:
                user_input = input("You> ").strip()
            except EOFError:
                break
            if not user_input or user_input.lower() in {"exit", "quit"}:
                break

            message = genai_types.Content(
                role="user",
                parts=[genai_types.Part(text=user_input)],
            )

            with traced_span("cli.user_turn", {"session.id": session_id}):
                pending_confirmation: Any | None = None
                async for event in runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=message,
                ):
                    text = _extract_event_text(event)
                    if text:
                        author = getattr(event, "author", "advisor")
                        sys.stdout.write(f"\n[{author}]\n{text}\n")

                    conf_call = _extract_confirmation_call(event)
                    if conf_call is not None:
                        pending_confirmation = conf_call

                # Handle Human-in-the-Loop confirmation pause/resume seamlessly
                if pending_confirmation is not None:
                    args = dict(getattr(pending_confirmation, "args", {}) or {})
                    tool_conf = args.get("toolConfirmation", {})
                    hint = tool_conf.get("hint", "Approve high-stakes executive report publication?")
                    payload = tool_conf.get("payload", {})
                    sys.stdout.write(
                        "\n--- HUMAN-IN-THE-LOOP CONFIRMATION REQUIRED ---\n"
                        f"{hint}\n"
                        f"Preview: {json.dumps(payload, indent=2)}\n"
                    )
                    decision = input("Approve publication? [y/N]: ").strip().lower()
                    approved = decision in {"y", "yes"}

                    resume_msg = genai_types.Content(
                        role="user",
                        parts=[
                            genai_types.Part(
                                function_response=genai_types.FunctionResponse(
                                    id=getattr(pending_confirmation, "id", None),
                                    name="adk_request_confirmation",
                                    response={"confirmed": approved, "payload": payload},
                                )
                            )
                        ],
                    )
                    async for event in runner.run_async(
                        user_id=user_id,
                        session_id=session_id,
                        new_message=resume_msg,
                    ):
                        text = _extract_event_text(event)
                        if text:
                            author = getattr(event, "author", "advisor")
                            sys.stdout.write(f"\n[{author}]\n{text}\n")
    finally:
        await consolidator.flush()


async def _run_offline_demo(*, auto_approve: bool = False) -> None:
    """Deterministic end-to-end synthetic demo runnable without an LLM API key."""
    settings = get_settings()
    configure_tracing(settings, force_in_memory=True)
    configure_logging(settings)
    redactor = get_pii_redactor()
    benchmark_store = PersistentBenchmarkStore(settings)
    consolidator = AsyncMemoryConsolidator(settings)

    with traced_span("demo.offline_sustainability_assessment"):
        # 1. Rank top North American low-carbon GCP regions
        ranked = rank_gcp_regions(
            geographic_zone="north_america",
            require_low_co2_certified=True,
            top_n=3,
        )
        top_region = ranked["recommended_regions"][0]["region_id"]

        # 2. Retrieve persistent RAG methodology citations
        backend, hits = benchmark_store.search("GHG Scope 2 dual reporting CFE PUE", top_k=2)

        # 3. Calculate savings for synthetic "Northstar Logistics Corp" (250 servers, US Midwest)
        savings = compute_migration_savings(
            onprem_kwargs={
                "server_count": 250,
                "it_load_kw": None,
                "grid_region": "us_midwest",
                "cooling_type": "legacy_perimeter_crac",
                "workload_profile": "general_enterprise",
            },
            target_gcp_region=top_region,
        )

        # 4. Demonstrate PII redaction on synthetic customer notes
        raw_note = (
            "Synthetic org Northstar Logistics Corp; contact ops.lead@northstar.example "
            "or (555) 890-1234 regarding utility account #UT-44556677."
        )
        clean_note = redactor.redact_text(raw_note).sanitized_text

        baseline = savings["onprem_baseline"]
        opt = savings["cloud_optimized"]
        ls = savings["lift_and_shift"]

        report_md = (
            f"# Executive Sustainability & Carbon Savings Report — Northstar Logistics Corp\n\n"
            f"## 1. Executive Summary\n"
            f"- **Recommended GCP Region**: `{top_region}` ({savings['target_region_display_name']}, "
            f"{savings['target_region_cfe_pct']}% CFE)\n"
            f"- **Annual Avoided Emissions (Cloud-Optimized, Market-Based + Scope 3)**: "
            f"**{opt['annual_market_based_tco2e_saved']:,.2f} tCO2e/yr** ({opt['market_based_reduction_pct']}%)\n"
            f"- **Annual Avoided Emissions (Location-Based + Scope 3)**: "
            f"**{opt['annual_location_based_tco2e_saved']:,.2f} tCO2e/yr** ({opt['location_based_reduction_pct']}%)\n"
            f"- **5-Year Cumulative Carbon Savings**: **{opt['five_year_market_based_tco2e_saved']:,.2f} tCO2e**\n"
            f"- **EPA Equivalencies**: {opt['epa_equivalencies']['passenger_vehicles_removed_1yr']:,.1f} "
            f"passenger vehicles/yr | {opt['epa_equivalencies']['urban_tree_seedlings_grown_10yr']:,.0f} "
            f"urban tree seedlings grown for 10 years\n\n"
            f"## 2. Baseline vs. Migration Scenarios\n"
            f"- On-Premises Baseline ({baseline['effective_server_count']} servers, PUE {baseline['effective_pue']}): "
            f"{baseline['annual_total_facility_energy_mwh']:,.1f} MWh/yr, "
            f"{baseline['annual_total_market_based_tco2e']:,.2f} tCO2e/yr\n"
            f"- Lift-and-Shift Savings: {ls['annual_market_based_tco2e_saved']:,.2f} tCO2e/yr\n"
            f"- Cloud-Optimized Savings: {opt['annual_market_based_tco2e_saved']:,.2f} tCO2e/yr "
            f"(Modernization Bonus: +{savings['modernization_bonus_tco2e_per_year']:,.2f} tCO2e/yr)\n\n"
            f"## 3. Methodology & RAG Citations ({backend})\n"
            + "\n".join(f"- {h['title']} ({h['source_url']})" for h in hits)
            + f"\n\n## 4. Sanitized Intake Context\n{clean_note}\n\n"
            f"## 5. Estimation Disclaimer\n{savings['methodology_disclaimer']}\n"
        )

        # 5. Simulated HITL approval gate
        sys.stdout.write("\n--- OFFLINE DEMO: HITL CONFIRMATION GATE ---\n")
        sys.stdout.write(
            f"Organization: Northstar Logistics Corp | Target: {top_region} | "
            f"Headline Savings: {opt['annual_market_based_tco2e_saved']:,.2f} tCO2e/yr\n"
        )
        approved = True if auto_approve else input("Approve export? [y/N]: ").strip().lower() in {"y", "yes"}

        if approved:
            out_dir: Path = settings.report_output_dir
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / "demo-northstar-sustainability-report.md"
            out_path.write_text(report_md, encoding="utf-8")
            sys.stdout.write(f"\nExported approved Executive Report to: {out_path}\n")

            # 6. Schedule non-blocking async memory consolidation (scrubs PII automatically)
            consolidator.schedule_consolidation(
                user_id="demo_user",
                organization_name="Northstar Logistics Corp",
                summary=f"250 servers US Midwest -> {top_region}, saves {opt['annual_market_based_tco2e_saved']} tCO2e/yr. {raw_note}",
                preferred_gcp_regions=[top_region],
                tags=["demo", "north_america"],
                session_id="demo-offline-001",
            )
            await consolidator.flush()
            recalled = consolidator.recall_memories("demo_user", limit=1)
            sys.stdout.write(f"Consolidated & recalled PII-scrubbed memory: {recalled[0].summary}\n")
        else:
            sys.stdout.write("\nPublication declined by human reviewer. No files written.\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="sustainability-advisor",
        description="GreenShift Cloud Sustainability & Carbon Savings Advisor CLI",
    )
    parser.add_argument("--user-id", default="sustainability_lead", help="Logical user identifier.")
    parser.add_argument("--session-id", default="assessment-001", help="Persistent session ID.")
    parser.add_argument(
        "--demo-offline",
        action="store_true",
        help="Run a deterministic offline demo without requiring a Gemini API key.",
    )
    parser.add_argument(
        "--auto-approve",
        action="store_true",
        help="Auto-approve the HITL confirmation prompt during --demo-offline.",
    )
    args = parser.parse_args(argv)

    if args.demo_offline:
        asyncio.run(_run_offline_demo(auto_approve=args.auto_approve))
    else:
        asyncio.run(_run_live_chat(user_id=args.user_id, session_id=args.session_id))


if __name__ == "__main__":
    main()
