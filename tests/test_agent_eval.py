"""ADK AgentEvaluator integration harness & golden dataset integrity tests."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
EVALSET_PATH = REPO_ROOT / "evals" / "golden_dataset.evalset.json"
TEST_CONFIG_PATH = REPO_ROOT / "evals" / "test_config.json"


def test_golden_evalset_structure_is_valid() -> None:
    payload = json.loads(EVALSET_PATH.read_text(encoding="utf-8"))
    assert payload["eval_set_id"] == "greenshift_sustainability_golden_v1"
    cases = payload["eval_cases"]
    assert len(cases) >= 5
    for case in cases:
        assert case["eval_id"]
        assert len(case["conversation"]) >= 1
        turn = case["conversation"][0]
        assert turn["user_content"]["role"] == "user"
        assert turn["final_response"]["role"] == "model"
        assert "tool_uses" in turn["intermediate_data"]

    cfg = json.loads(TEST_CONFIG_PATH.read_text(encoding="utf-8"))
    assert cfg["criteria"]["tool_trajectory_avg_score"] >= 0.8


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_ADK_EVAL", "false").lower() != "true",
    reason="Set RUN_LIVE_ADK_EVAL=true with Gemini/Vertex AI credentials to run live LLM evals.",
)
async def test_live_adk_agent_evaluator_against_golden_dataset() -> None:
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    await AgentEvaluator.evaluate(
        agent_module="sustainability_advisor.agent",
        eval_dataset_file_path_or_dir=str(EVALSET_PATH),
    )
