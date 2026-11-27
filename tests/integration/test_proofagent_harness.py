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
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]


def test_evaluation_evidence_matches_stdio_mcp_records_across_turns(tmp_path):
    from eval.agent_worker import EvidenceAgent
    from voice_aisle_agent.agent.deps import Dependencies
    from voice_aisle_agent.mcp_server.calllog import read_records
    from voice_aisle_agent.mcp_server.client import McpToolClient

    with McpToolClient(env={"MCP_BACKEND": "fixtures", "LOG_DIR": str(tmp_path)}) as client:
        agent = EvidenceAgent(Dependencies(rag_search=client.rag_search, web_search=client.web_search))
        first = agent.turn("Is a science kit under $30 for a 9-year-old in stock today?")
        followup = agent.turn("Which of those is the cheapest?")
        agent.reset()
        fresh = agent.turn("Which of those is the cheapest?")

    assert [c["name"] for c in first["tools_called"]] == ["rag.search", "web.search"]
    assert [c["name"] for c in followup["tools_called"]] == ["rag.search"]
    assert fresh["tools_called"] == fresh["retrievals"] == []
    records = read_records(tmp_path / "mcp_tool_calls.jsonl")
    assert len(records) == 3
    logged = iter(records)
    for turn in (first, followup):
        assert turn["retrievals"]
        for call in turn["tools_called"]:
            record = next(logged)
            result, reply = call["result"], record["response"]
            assert call["name"] == record["tool"] and call["args"] == record["request"]
            assert result["status"] == record["status"] == "ok"
            assert result["request_id"] == reply["request_id"] and result["request_id"]
            assert result["called_at"].endswith("Z") and result["latency_ms"] >= 0
            assert result["result_count"] == len(reply["results"])
            if call["name"] == "rag.search":
                evidence = [(r["source"], json.loads(r["chunk"]), r["score"]) for r in turn["retrievals"]]
                assert evidence == [(r["doc_id"], r["product"], r["score"]) for r in reply["results"]]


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


async def check_worker_cleanup_failure(config):
    from run_proofagent import evaluate

    receipt = {"judge_model": "fixture/offline", "turns": 1}
    report = Mock(transcript=["fixture"], technical_issues=[])
    report.to_json.return_value = "{}"
    report.to_markdown.return_value = "# Fixture report"

    async def grade(shopper, *, on_event, **kwargs):
        receipt["judge_http_requests"] = 1
        on_event(SimpleNamespace(type="calibrate_end", detail="available"))
        return report

    client = Mock(close=AsyncMock())
    with (
        tempfile.TemporaryDirectory() as directory,
        patch("adapter.reset"),
        patch("adapter.close", side_effect=OSError("fixture cleanup failed")),
        patch("run_proofagent.judge_http_client", return_value=client),
        patch("run_proofagent.shopping_harness", return_value=SimpleNamespace(metrics=[], aevaluate=grade)),
    ):
        try:
            await evaluate(config, receipt, Path(directory), "fixture-test-placeholder")
        except OSError as error:
            assert str(error) == "fixture cleanup failed"
        else:
            raise AssertionError("A failed worker cleanup must fail the evaluation")
    client.close.assert_awaited_once()
    assert receipt["status"] == "failed"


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
    await check_worker_cleanup_failure(config)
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
        worker_log = output / "worker.log"
        assert worker_log.stat().st_mode & 0o077 == 0
        assert '"tool_call"' in worker_log.read_text()
        assert "offline-test-placeholder" not in worker_log.read_text()
        assert [turn["question"] for turn in turns] == questions
        assert all(turn["answer"] for turn in turns)
        assert run["observed_turns"] == len(questions) == 3
        assert run["agent_errors"] == run["evidence_gap_count"] == run["judge_http_requests"] == 0
        # Exercise a recoverable error across the real Harness and subprocess boundary.
        from adapter import agent as real_agent

        rejected_question = "Simulate one invalid turn."
        prompts = iter([questions[0], rejected_question, questions[2]])
        failed_run = {"judge_model": "fixture/offline", "turns": 3, "consensus": "independent"}
        failure_output = output / "failed-turn"
        failure_output.mkdir()

        def inject_rejection(message):
            # The worker rejects a non-string message and replies on the same JSONL stream.
            return real_agent(None if message == rejected_question else message)

        with (
            patch.dict(os.environ, {"PROOFAGENT_HOME": str(failure_output / "cache"), "PROOFAGENT_CALIBRATION": "1"}),
            patch.object(LLM, "complete", complete),
            patch.object(LLM, "complete_json", complete_json),
            patch.object(socket.socket, "connect", side_effect=AssertionError("Offline evaluator used a socket")),
            patch("adapter.agent", side_effect=inject_rejection),
        ):
            await evaluate(config, failed_run, failure_output, "offline-test-placeholder")
        before, rejected, after = json.loads((failure_output / "scorecard.json").read_text())["transcript"]
        assert before["question"] == questions[0] and before["answer"]
        assert rejected["question"] == rejected_question and not rejected["tools_called"]
        assert any(defect.startswith("agent_crash:") for defect in rejected["defects"])
        assert after["question"] == questions[2] and after["answer"] and after["tools_called"]
        assert failed_run["agent_errors"] == 1 and failed_run["observed_turns"] == 3
        assert failed_run["status"] == "incomplete"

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
