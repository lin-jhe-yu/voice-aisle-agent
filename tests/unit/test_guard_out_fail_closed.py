"""An exception from the guard on the OUTPUT scan fails closed (B5 PR-1; beyond #77 item 11, which is about the input).

The answer is replaced by the safe text, the error is recorded, nothing crashes. The refusal path scans its own
text with the same guard, so a guard that raises for every call must still end the turn with a full trace.
"""
import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.graph import build_graph, run_turn
from voice_aisle_agent.agent.nodes.guards import SAFE_TEXT, guard_out

ANSWER = {"text": "Here is a toy.", "spoken_summary": "A toy.", "comparison_table": [{"doc_id": "d1"}],
          "citations": [{"type": "private", "doc_id": "d1"}], "safety": {"blocked": False, "flags": []}, "missing_info": []}


def deps_with(guard):
    return Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), guard=guard)


def raising_on(direction_to_break, error=RuntimeError("scanner down")):
    def guard(direction, text):
        if direction == direction_to_break or direction_to_break == "both":
            raise error
        return {"action": "ALLOW", "reasons": ["ok"]}
    return guard


def test_an_exception_on_the_output_scan_replaces_the_answer_and_records_the_error():
    result = guard_out({"draft_answer": ANSWER}, deps_with(raising_on("output")))
    answer = result.updates["draft_answer"]
    assert answer["text"] == SAFE_TEXT and answer["spoken_summary"] == SAFE_TEXT
    assert answer["comparison_table"] == [] and answer["citations"] == []
    assert answer["safety"]["blocked"] is True and "blocked_by_guard_out" in answer["safety"]["flags"]
    assert result.updates["guard_out"]["action"] == "BLOCK" and result.guard["action"] == "BLOCK"
    assert result.errors == ["guard_out failed: RuntimeError: scanner down"]


def test_an_exception_on_one_of_two_texts_still_blocks_the_whole_answer():
    calls = []

    def guard(direction, text):
        calls.append(text)
        if len(calls) == 2:
            raise ValueError("second scan failed")
        return {"action": "ALLOW", "reasons": ["ok"]}
    result = guard_out({"draft_answer": ANSWER}, deps_with(guard))
    assert result.updates["draft_answer"]["text"] == SAFE_TEXT and result.errors == ["guard_out failed: ValueError: second scan failed"]


def test_a_normal_output_scan_has_no_errors_and_keeps_the_answer():
    result = guard_out({"draft_answer": ANSWER}, deps_with(raising_on("input")))
    assert "draft_answer" not in result.updates and result.errors == [] and result.updates["guard_out"]["action"] == "ALLOW"


def test_no_guard_configured_still_allows_the_output():
    result = guard_out({"draft_answer": ANSWER}, deps_with(None))
    assert result.updates["guard_out"] == {"action": "ALLOW", "reasons": ["guard disabled"]} and result.errors == []


@pytest.mark.parametrize("breaks", ["output", "both"])
def test_a_whole_turn_ends_with_a_full_trace_when_the_output_guard_raises(breaks):
    deps = deps_with(raising_on(breaks))
    trace = run_turn(build_graph(deps), deps, user_text="a volcano science kit under $30", conversation_id="c1")
    nodes = [s["node"] for s in trace["steps"]]
    assert nodes[0] == "guard_in" and nodes[-1] == "guard_out"
    assert trace["answer"]["text"] == SAFE_TEXT and trace["answer"]["safety"]["blocked"] is True
    assert any(e.startswith("guard_out failed:") for e in trace["errors"])


def test_a_guard_that_raises_in_both_directions_ends_the_refusal_path_with_a_trace():
    deps = deps_with(raising_on("both"))
    trace = run_turn(build_graph(deps), deps, user_text="a puzzle", conversation_id="c1")
    assert [s["node"] for s in trace["steps"]] == ["guard_in", "refusal", "guard_out"]
    assert trace["answer"]["safety"]["blocked"] is True and trace["answer"]["text"] == SAFE_TEXT
    assert any(e.startswith("guard_in failed:") for e in trace["errors"]) and any(e.startswith("guard_out failed:") for e in trace["errors"])
