"""Run the evaluation worker against A8's graph and its fixture dependencies."""

import json
from io import StringIO
from pathlib import Path

import pytest

from eval.agent_worker import EvidenceError, FixtureAgent, _agent_response, serve


def test_fixture_conversation_reset_and_inherited_evidence():
    agent = FixtureAgent()
    first = agent.turn("Is a science kit under $30 for a 9-year-old in stock today?")
    rag, web = first["tools_called"]
    assert [rag["name"], web["name"]] == ["rag.search", "web.search"]
    assert rag["result"]["status"] == "ok"
    assert web["result"]["result_ids"]
    assert [item["source"] for item in first["retrievals"]] == rag["result"]["result_ids"]
    assert first["retrievals"]
    for item in first["retrievals"]:
        assert json.loads(item["chunk"])["doc_id"] == item["source"]
        assert isinstance(item["score"], (int, float))

    followup = agent.turn("Which of those is the cheapest?")
    assert [tool["name"] for tool in followup["tools_called"]] == ["rag.search"]
    assert followup["tools_called"][0]["args"]["filters"] == {"max_price": 30, "child_age_years": 9}
    assert agent.conversation.turn_index == 2
    assert len(agent.conversation.messages) == 4

    refusal = Path(__file__).resolve().parents[2] / "fixtures" / "agent_trace_blocked.json"
    blocked = agent.turn(json.loads(refusal.read_text())["input"]["text"])
    assert blocked["tools_called"] == blocked["retrievals"] == []
    assert len(agent.conversation.messages) == 4

    old_id = agent.conversation.conversation_id
    agent.reset()
    assert agent.conversation.conversation_id != old_id
    assert not agent.conversation.messages and not agent.conversation.memory_constraints
    assert agent.conversation.turn_index == 0
    after = agent.turn("Which of those is the cheapest?")
    assert after["tools_called"] == after["retrievals"] == []


def _rag_call(ids, *, error=None):
    return {
        "tool": "rag.search", "arguments": {"top_k": 3},
        "status": "error" if error else "ok", "result_ids": ids, "error": error,
    }


def _trace(*calls):
    return {"answer": {"text": "answer"}, "steps": [{"tool_calls": list(calls)}]}


def _row(doc_id, title, score):
    return {"doc_id": doc_id, "product": {"doc_id": doc_id, "title": title}, "score": score}


def test_multiple_calls_keep_actual_first_observation_and_record_errors():
    calls = [_rag_call(["a"]), _rag_call([], error="fixture timeout"), _rag_call(["a", "b"])]
    batches = [[_row("a", "first", 0.75)], None, [_row("a", "later", 0.88), _row("b", "second", 0.50)]]
    response = _agent_response(_trace(*calls), batches)
    assert response["text"] == "answer"
    assert [item["source"] for item in response["retrievals"]] == ["a", "b"]
    assert json.loads(response["retrievals"][0]["chunk"])["title"] == "first"
    assert response["retrievals"][0]["score"] == 0.75
    assert response["tools_called"][1]["result"]["error"] == "fixture timeout"


@pytest.mark.parametrize("calls,batches", [
    ([_rag_call(["a"])], []),
    ([], [[_row("a", "one", 0.5)]]),
    ([_rag_call(["a"])], [[_row("b", "another", 0.75)]]),
    ([_rag_call(["a"])], [[{"doc_id": "a", "product": {"doc_id": "b"}, "score": 0.4}]]),
])
def test_evidence_gaps_cannot_produce_a_score(calls, batches):
    with pytest.raises(EvidenceError):
        _agent_response(_trace(*calls), batches)


def test_worker_protocol_returns_one_reply_per_request_and_stops_on_close():
    source = StringIO('\n'.join(['invalid', '{"op":"reset"}', '{"op":"turn","message":"Hello"}',
                                 '{"op":"close"}', '{"op":"turn","message":"Hello again"}']))
    output = StringIO()
    serve(source, output)
    invalid, reset, turn, close = [json.loads(line) for line in output.getvalue().splitlines()]
    assert invalid["ok"] is False
    assert reset == close == {"ok": True}
    assert turn["ok"] is True
    assert turn["response"]["text"]
    assert turn["response"]["tools_called"] == turn["response"]["retrievals"] == []
