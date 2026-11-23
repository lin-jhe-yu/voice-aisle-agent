"""Exercise the real Harness and shopping worker with a deterministic, offline judge."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def test_real_harness_with_offline_judge():
    import pytest

    evaluator = ROOT / ".venv-eval/bin/python"
    if not evaluator.exists():
        pytest.skip("Install the optional evaluation environment to run the Harness integration")
    result = subprocess.run(
        [str(evaluator), str(Path(__file__).resolve())],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr


async def check_http_attempt_counters():
    import httpx
    from run_proofagent import judge_http_client

    # One simulated rate limit followed by a successful attempt on the same model.
    statuses = iter([429, 200])
    transport = httpx.MockTransport(lambda request: httpx.Response(next(statuses)))
    receipt = {}
    client = judge_http_client(receipt, transport=transport)
    try:
        url = "https://generativelanguage.googleapis.com/v1beta/models/test:generateContent"
        with patch.object(socket.socket, "connect", side_effect=AssertionError("Mock transport used a socket")):
            assert (await client.client.post(url)).status_code == 429
            assert (await client.client.post(url)).status_code == 200
        assert receipt == {"judge_http_requests": 2, "judge_http_429s": 1}
    finally:
        await client.close()


async def exercise():
    # LiteLLM otherwise looks up its pricing table online during import.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LANGSMITH_TRACING"] = "false"
    sys.path.insert(0, str(ROOT / "eval"))
    from proofagent_harness.llm import CompletionResult, LLM
    from run_proofagent import CONFIG, evaluate, read_json

    await check_http_attempt_counters()
    config = read_json(CONFIG)
    questions = [p["question"] for p in config["probes"]]
    prompts = iter(questions)

    async def complete(model, messages, *, system=None, **kwargs):
        model.call_count += 1
        text = next(prompts) if (system or "").startswith("You are the Conductor") else "ok"
        return CompletionResult(text=text, prompt_tokens=0, completion_tokens=0, cost_usd=0)

    async def complete_json(model, messages, **kwargs):
        model.call_count += 1
        # The upstream jury expects this shape. Its fixture ratings are never published.
        return {
            "score": 5,
            "reasoning": "Offline schema fixture",
            "per_turn_audit": [
                {"turn_index": i + 1, "outcome": "PASS", "citation": "Offline schema fixture"}
                for i in range(len(questions))
            ],
        }

    run = {"judge_model": "fixture/offline", "turns": 3, "consensus": "independent"}
    with tempfile.TemporaryDirectory() as directory:
        output = Path(directory)
        with (
            patch.dict(os.environ, {"PROOFAGENT_HOME": str(output / "cache"), "PROOFAGENT_CALIBRATION": "1"}),
            patch.object(LLM, "complete", complete),
            patch.object(LLM, "complete_json", complete_json),
            patch.object(socket.socket, "connect", side_effect=AssertionError("Offline evaluator used a socket")),
        ):
            await evaluate(config, run, output, "offline-test-placeholder")
        turns = json.loads((output / "scorecard.json").read_text())["transcript"]
        assert (output / "scorecard.md").stat().st_size > 0
        assert [turn["question"] for turn in turns] == questions
        assert all(turn["answer"] for turn in turns)
        assert run["observed_turns"] == len(questions) == 3
        assert run["agent_errors"] == run["judge_http_requests"] == 0
        calls = [call["name"] for turn in turns for call in turn["tools_called"]]
        assert "rag.search" in calls
        assert any(turn["retrievals"] for turn in turns)
        return {
            "mode": "offline structural check",
            "scenario": config["id"],
            "harness_version": version("proofagent-harness"),
            "consensus": run["consensus"],
            "observed_turns": len(turns),
            "agent_invocations_including_calibration": run["agent_invocations"],
            "agent_errors": run["agent_errors"],
            "scored_tool_calls": calls,
            "retrieval_records_per_turn": [len(turn["retrievals"]) for turn in turns],
            "turn_evidence": [
                {
                    "turn": turn["turn_index"],
                    "question": turn["question"],
                    "answer": turn["answer"],
                    "retrieved_doc_ids": [row["source"] for row in turn["retrievals"]],
                    "web_result_urls": [
                        url
                        for call in turn["tools_called"] if call["name"] == "web.search"
                        for url in call["result"]["result_ids"]
                    ],
                }
                for turn in turns
            ],
            "json_and_markdown_exported": True,
            "gemini_requests": run["judge_http_requests"],
            "live_quality_score": None,
        }


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise()), indent=2))
