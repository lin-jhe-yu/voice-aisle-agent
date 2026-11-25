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
from types import SimpleNamespace
from unittest.mock import Mock, patch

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


async def check_evidence_gap_receipt(config):
    from proofagent_harness import AgentResponse
    from run_proofagent import evaluate

    for missing, expected_status in [([], "completed"), (["a", "b"], "incomplete")]:
        receipt = {"judge_model": "fixture/offline", "turns": 1}
        agent_response = AgentResponse(text="fixture", tools_called=[
            {"name": "rag.search", "result": {"evidence_gaps": missing}},
            {"name": "rag.search", "result": {"status": "ok"}},
        ])
        report = Mock(transcript=["fixture"], technical_issues=[])
        report.to_json.return_value = "{}"
        report.to_markdown.return_value = "# Fixture report"

        async def grade(shopper, *, on_event, **kwargs):
            # Isolate the evidence check: model a run whose other completion checks passed.
            receipt["judge_http_requests"] = 1
            on_event(SimpleNamespace(type="calibrate_end", detail="available"))
            assert shopper("question") is agent_response
            return report

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("adapter.agent", return_value=agent_response),
            patch("adapter.reset"),
            patch("run_proofagent.shopping_harness", return_value=SimpleNamespace(metrics=[], aevaluate=grade)),
        ):
            await evaluate(config, receipt, Path(directory), "fixture-test-placeholder")
        assert receipt["agent_errors"] == 0
        assert receipt["evidence_gap_count"] == len(missing)
        assert receipt["status"] == expected_status


async def exercise():
    # LiteLLM otherwise looks up its pricing table online during import.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LANGSMITH_TRACING"] = "false"
    sys.path.insert(0, str(ROOT / "eval"))
    from proofagent_harness.llm import CompletionResult, LLM
    from run_proofagent import CONFIG, evaluate, read_json

    await check_http_attempt_counters()
    config = read_json(CONFIG)
    await check_evidence_gap_receipt(config)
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
        assert run["agent_errors"] == run["evidence_gap_count"] == run["judge_http_requests"] == 0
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
