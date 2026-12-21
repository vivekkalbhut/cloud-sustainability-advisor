"""Deploy GreenShift Cloud Sustainability Advisor to Vertex AI Agent Engine or Cloud Run.

Aligned with Google Cloud Agent Starter Pack & ADK CLI conventions (`adk deploy agent_engine`
and `vertexai.agent_engines`). Supports `--dry-run` to preview the deployment manifest
without making cloud mutations.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from sustainability_advisor.config.settings import get_settings


def build_agent_engine_command(
    *,
    project_id: str,
    region: str,
    staging_bucket: str,
    display_name: str,
) -> list[str]:
    """Construct the official ADK CLI deployment command for Vertex AI Agent Engine."""
    return [
        "adk",
        "deploy",
        "agent_engine",
        "--project",
        project_id,
        "--region",
        region,
        "--staging_bucket",
        staging_bucket,
        "--display_name",
        display_name,
        "sustainability_advisor",
    ]


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        description="Deploy GreenShift Cloud Sustainability Advisor to Vertex AI Agent Engine."
    )
    parser.add_argument(
        "--project",
        default=settings.gcp_project_id,
        help="Target GCP project ID (defaults to GCP_PROJECT_ID).",
    )
    parser.add_argument(
        "--region",
        default=settings.gcp_location,
        help="Low-carbon GCP region (e.g., us-west1, us-central1, europe-north1).",
    )
    parser.add_argument(
        "--staging-bucket",
        default="",
        help="GCS staging bucket URI (e.g., gs://my-project-agent-staging).",
    )
    parser.add_argument(
        "--display-name",
        default="GreenShift Cloud Sustainability Advisor",
        help="Display name registered in Vertex AI Agent Engine.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print deployment manifest and ADK CLI command without executing.",
    )
    args = parser.parse_args(argv)

    if not args.project:
        sys.stderr.write("Error: --project or GCP_PROJECT_ID is required.\n")
        return 2

    staging_bucket = args.staging_bucket or f"gs://{args.project}-greenshift-staging"
    cmd = build_agent_engine_command(
        project_id=args.project,
        region=args.region,
        staging_bucket=staging_bucket,
        display_name=args.display_name,
    )

    manifest = {
        "target": "vertex_ai_agent_engine",
        "project_id": args.project,
        "region": args.region,
        "staging_bucket": staging_bucket,
        "display_name": args.display_name,
        "agent_package": str(Path("sustainability_advisor").resolve()),
        "command": cmd,
    }

    sys.stdout.write(json.dumps(manifest, indent=2) + "\n")
    if args.dry_run:
        sys.stdout.write("Dry-run complete. Re-run without --dry-run to execute deployment.\n")
        return 0

    completed = subprocess.run(cmd, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
