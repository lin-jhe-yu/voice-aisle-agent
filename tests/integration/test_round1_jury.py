"""Exercise the installed optional jury with fixed B12 messages and a local model double."""
import asyncio
import json
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
pytest.importorskip("proofagent_harness")
from proofagent_harness import AgentResponse
from proofagent_harness.llm import CompletionResult, LLM
from proofagent_harness.schemas import AgentContext
from judge_round1 import ScriptedConductor, judge_case, prepare_case


def test_native_jury_gets_exact_conversation(tmp_path, monkeypatch):
    def deny(*args):
        raise AssertionError("Network disabled")

    async def complete(self, messages, **kwargs):
        return CompletionResult(text="ok")

    async def complete_json(self, messages, **kwargs):
        return {"score": 5, "reasoning": "Offline protocol fixture",
                "per_turn_audit": [{"turn_index": i, "outcome": "PASS", "citation": "test"} for i in (1, 2)]}

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(LLM, "complete", complete)
    monkeypatch.setattr(LLM, "complete_json", complete_json)
    monkeypatch.setenv("PROOFAGENT_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PROOFAGENT_CALIBRATION", "0")
    traps = [{"name": f"b12-06-t{i}", "seeds": [s], "metrics": ["task_success"],
              "family": "shopping", "pass_criteria": "Give the right price", "universal": True}
             for i, s in enumerate(["Please compare the kits.", "Now keep just the cheaper one."], 1)]
    responses = [AgentResponse(text="Both kits fit."), AgentResponse(text="The volcano fits.")]
    report = asyncio.run(judge_case({"title": "Follow-up budget"}, (traps, responses, {}),
                                    AgentContext(), ScriptedConductor(model="fixture/offline"), tmp_path))
    assert [t.answer for t in report.transcript] == [r.text for r in responses]
    assert len(json.loads(report.to_json())["transcript"]) == 2
    assert report.to_markdown()


def test_mismatched_tool_request_ids_abort_grading(tmp_path):
    for folder in ("traces", "evidence"):
        (tmp_path / folder).mkdir()
    trace = {"trace_id": "t", "steps": [{"tool_calls": [
        {"tool": "rag.search", "status": "ok", "result_ids": [], "request_id": "r1"}]}]}
    (tmp_path / "traces" / "t.json").write_text(json.dumps(trace))
    evidence = {"trace_id": "t", "tool_calls": [
        {"tool": "rag.search", "response": {"results": [], "request_id": "r2"}}]}
    (tmp_path / "evidence" / "t.json").write_text(json.dumps(evidence))
    with pytest.raises(ValueError, match="mismatched successful tool response"):
        prepare_case({"turns": [{}]}, [{"file": "t.json"}], tmp_path)
