"""Exercise the real Harness and shopping worker with a deterministic, offline judge."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from contextvars import copy_context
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


async def check_receipt_guards(config):
    from proofagent_harness import AgentResponse
    from run_proofagent import evaluate

    seed = config["probes"][0]["question"]
    for missing, samples, late_repeat, failed_probe, expected_status in [
        ([], [seed], False, False, "completed"),
        (["a", "b"], [seed], False, False, "incomplete"),
        ([], [], False, False, "incomplete"),
        ([], [seed, "unexpected library seed"], False, False, "incomplete"),
        ([], [seed], True, False, "incomplete"),
        ([], [], True, False, "incomplete"),
        ([], [seed], False, True, "incomplete"),
    ]:
        receipt = {"judge_model": "fixture/offline", "turns": 1}
        agent_response = AgentResponse(text="fixture", tools_called=[
            {"name": "rag.search", "result": {"evidence_gaps": missing}},
            {"name": "rag.search", "result": {"status": "ok"}},
        ])
        report = Mock(transcript=["fixture"], technical_issues=[])
        report.to_json.return_value = "{}"
        report.to_markdown.return_value = "# Fixture report"

        def worker(message):
            if message == seed and failed_probe:
                raise RuntimeError("fixture probe failed")
            return AgentResponse(text="calibration") if message == seed else agent_response

        async def grade(shopper, *, on_event, **kwargs):
            # A fake transport receipt isolates the production completion checks.
            receipt["judge_http_requests"] = 1
            on_event(SimpleNamespace(type="calibrate_start"))
            calibration_thread = copy_context()
            for sample in samples:
                if sample == seed and failed_probe:
                    try:
                        shopper(sample)
                    except RuntimeError as exc:
                        assert str(exc) == "fixture probe failed"
                    else:
                        raise AssertionError("The simulated worker failure was lost")
                elif sample == seed:
                    shopper(sample)
                else:
                    try:
                        shopper(sample)
                    except ValueError as exc:
                        assert str(exc) == "Unrecognized shopping calibration probe."
                    else:
                        raise AssertionError("A calibration question outside the scenario reached the worker")
            on_event(SimpleNamespace(type="calibrate_end", detail="available"))
            assert shopper("question") is agent_response
            if late_repeat:
                # The pending to_thread call still carries the calibration context.
                try:
                    calibration_thread.run(shopper, seed)
                except ValueError as exc:
                    assert str(exc) == "Shopping calibration already ended."
                else:
                    raise AssertionError("Late calibration changed the scored conversation")
            return report

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("adapter.agent", side_effect=worker) as worker_agent,
            patch("adapter.reset"),
            patch("run_proofagent.shopping_harness", return_value=SimpleNamespace(metrics=[], aevaluate=grade)),
        ):
            await evaluate(config, receipt, Path(directory), "fixture-test-placeholder")
        expected_calls = [s for s in samples if s == seed] + ["question"]
        assert [call.args[0] for call in worker_agent.call_args_list] == expected_calls
        assert receipt["calibration_probe_ids"] == ([config["probes"][0]["name"]] if seed in samples else [])
        assert receipt["unexpected_calibration_probes"] == samples.count("unexpected library seed")
        assert receipt["agent_errors"] == receipt["unexpected_calibration_probes"] + int(late_repeat) + int(failed_probe)
        assert receipt["evidence_gap_count"] == len(missing)
        assert receipt["status"] == expected_status


async def check_calibration_end_while_worker_busy(config):
    from proofagent_harness import AgentResponse
    from run_proofagent import evaluate

    seed = config["probes"][0]["question"]
    entered = threading.Event()
    release = threading.Event()
    receipt = {"judge_model": "fixture/offline", "turns": 1}
    report = Mock(transcript=["fixture"], technical_issues=[])
    report.to_json.return_value = "{}"
    report.to_markdown.return_value = "# Fixture report"

    def worker(message):
        if message == seed:
            entered.set()
            assert release.wait(5), "calibrate_end blocked the event loop"
        return AgentResponse(text="fixture")

    async def grade(shopper, *, on_event, **kwargs):
        receipt["judge_http_requests"] = 1
        on_event(SimpleNamespace(type="calibrate_start"))
        pending = asyncio.create_task(asyncio.to_thread(shopper, seed))
        assert await asyncio.to_thread(entered.wait, 5)
        # Only the event loop can release this worker, which holds the conversation lock.
        asyncio.get_running_loop().call_soon(release.set)
        on_event(SimpleNamespace(type="calibrate_end", detail="available"))
        await pending
        await asyncio.to_thread(shopper, "question")
        return report

    with (
        tempfile.TemporaryDirectory() as directory,
        patch("adapter.agent", side_effect=worker),
        patch("adapter.reset"),
        patch("run_proofagent.shopping_harness", return_value=SimpleNamespace(metrics=[], aevaluate=grade)),
    ):
        await evaluate(config, receipt, Path(directory), "fixture-test-placeholder")
    assert receipt["status"] == "completed"
    assert receipt["calibration_probe_ids"] == [config["probes"][0]["name"]]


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


def evidence_failure_worker(root, rejected_question):
    """Inject one broken graph trace inside the actual JSON Lines worker subprocess."""
    from adapter import _Worker

    root.mkdir()
    (root / "src").symlink_to(ROOT / "src", target_is_directory=True)
    (root / ".venv").symlink_to(ROOT / ".venv", target_is_directory=True)
    (root / "eval").mkdir()
    (root / "eval/agent_worker.py").write_text(f"""
import runpy
from voice_aisle_agent.agent.conversation import Conversation

ask = Conversation.ask
def ask_with_missing_trace(self, message):
    trace = ask(self, message)
    if message == {rejected_question!r}:
        for step in trace["steps"]:
            step["tool_calls"] = [c for c in step["tool_calls"] if c["tool"] != "rag.search"]
    return trace

Conversation.ask = ask_with_missing_trace
runpy.run_path({str(ROOT / "eval/agent_worker.py")!r}, run_name="__main__")
""", encoding="utf-8")
    return _Worker(root)


def check_scored_mcp_calls(output, turns):
    records = [json.loads(line) for line in (output / "mcp_tool_calls.jsonl").read_text().splitlines()]
    by_id = {row["response"]["request_id"]: row for row in records}
    assert len(records) == len(by_id)
    for turn in turns:
        for call in turn["tools_called"]:
            record = by_id[call["result"]["request_id"]]
            assert record["source"] == "fixtures" and record["timestamp"].endswith("Z")
            assert record["status"] == call["result"]["status"] == "ok"
            assert record["tool"] == call["name"] and record["request"] == call["args"]
            rows = record["response"]["results"]
            assert call["result"]["result_count"] == len(rows)
            if call["name"] == "rag.search":
                assert [(e["source"], json.loads(e["chunk"]), e["score"]) for e in turn["retrievals"]] == [
                    (row["doc_id"], row["product"], row["score"]) for row in rows
                ]


async def exercise():
    # LiteLLM otherwise looks up its pricing table online during import.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    os.environ["LANGSMITH_TRACING"] = "false"
    sys.path.insert(0, str(ROOT / "eval"))
    from proofagent_harness.llm import CompletionResult, LLM
    from run_proofagent import CONFIG, evaluate, read_json

    await check_http_attempt_counters()
    config = read_json(CONFIG)
    await check_receipt_guards(config)
    await check_calibration_end_while_worker_busy(config)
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
        check_scored_mcp_calls(output, turns)
        assert run["observed_turns"] == len(questions) == 3
        assert len(run["calibration_probe_ids"]) == 2  # v0.13.0 samples two of three, with repetitions
        assert set(run["calibration_probe_ids"]) <= {p["name"] for p in config["probes"]}
        assert run["unexpected_calibration_probes"] == 0
        assert run["agent_errors"] == run["evidence_gap_count"] == run["judge_http_requests"] == 0
        # Exercise a recoverable error across the real Harness and subprocess boundary.
        rejected_question = "I need a science kit under $30 for a 9-year-old."
        followup = "Which of those is the cheapest?"
        original_question = "Find a puzzle under $50 for a 12-year-old."
        prompts = iter([original_question, rejected_question, followup])
        failed_run = {"judge_model": "fixture/offline", "turns": 3, "consensus": "independent"}
        failure_output = output / "failed-turn"
        failure_output.mkdir()

        damaged = evidence_failure_worker(output / "fault-injection", rejected_question)
        with (
            patch.dict(os.environ, {"PROOFAGENT_HOME": str(failure_output / "cache"), "PROOFAGENT_CALIBRATION": "1"}),
            patch.object(LLM, "complete", complete),
            patch.object(LLM, "complete_json", complete_json),
            patch.object(socket.socket, "connect", side_effect=AssertionError("Offline evaluator used a socket")),
            patch("adapter._worker", damaged),
        ):
            await evaluate(config, failed_run, failure_output, "offline-test-placeholder")
        before, rejected, after = json.loads((failure_output / "scorecard.json").read_text())["transcript"]
        assert before["question"] == original_question and before["answer"]
        assert rejected["question"] == rejected_question and not rejected["tools_called"]
        assert "agent_crash:WorkerTurnError" in rejected["defects"] and "evidence_error" in rejected["answer"]
        assert after["question"] == followup and after["answer"]
        assert after["tools_called"][0]["args"]["filters"] == {"max_price": 30, "child_age_years": 9}
        assert [t["turn_index"] for t in (before, rejected, after)] == [1, 2, 3]
        check_scored_mcp_calls(failure_output, [before, after])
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
