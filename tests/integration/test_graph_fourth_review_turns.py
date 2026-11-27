"""Whole turns for the answer to Ellie's fourth review of the graph skeleton (pull request #56): fix b.

The second guard_out run (on a repaired answer, see test_graph_second_review_turns.py) must keep the errors that the
guard step reports, so they reach trace["errors"], where the UI and ProofAgent look. No network, no keys.
Run one alone: pytest -k fourth_b_
"""
import json
from pathlib import Path

import jsonschema
from referencing import Registry, Resource

from voice_aisle_agent.agent import graph as graph_module
from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.nodes import answerer as answerer_module
from voice_aisle_agent.agent.nodes.guards import guard_out as real_guard_out
from trace_checks import check_token_relation

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "docs" / "contracts").glob("*.schema.json")}
REGISTRY = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()])
VALIDATOR = jsonschema.Draft202012Validator({"$ref": SCHEMAS["trace.schema.json"]["$id"]}, registry=REGISTRY)
KIT = "a science kit for my nine year old, under thirty dollars"


def always_ungrounded(state, deps_):
    """An answerer whose draft cites a product that was never retrieved on every pass: the critic gives up, run_turn repairs."""
    draft = answerer_module.answerer({**state, "revisions": 0}, deps_)
    answer = draft.updates["draft_answer"]
    row = dict(answer["comparison_table"][0], doc_id="fx-9999", citation_ids=["fx-9999"])
    draft.updates["draft_answer"] = {**answer, "comparison_table": [row], "citations": [{"type": "private", "doc_id": "fx-9999"}]}
    return draft


def ask(monkeypatch, guard_out):
    monkeypatch.setattr(graph_module, "guard_out", guard_out)
    deps = Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), new_id=iter(f"{i:04d}" for i in range(1, 999)).__next__)
    trace = Conversation(deps, overrides={"answerer": always_ungrounded}).ask(KIT)
    VALIDATOR.validate(trace)
    check_token_relation(trace)
    return trace


def test_fourth_b_the_errors_of_the_second_guard_out_run_reach_the_trace(monkeypatch):
    calls = []

    def guard_out_with_an_error_on_the_repaired_text(state, deps):
        result = real_guard_out(state, deps)
        calls.append(state["draft_answer"]["text"])
        if len(calls) == 1:                                   # run_turn's own run on the repaired answer (the graph's guard_out is not patched)
            result.errors = ["guard_out: the output guard answered slowly (test)"]
        return result

    trace = ask(monkeypatch, guard_out_with_an_error_on_the_repaired_text)
    assert [s["node"] for s in trace["steps"]][-2:] == ["guard_out", "guard_out"]
    assert "guard_out: the output guard answered slowly (test)" in trace["errors"]
    assert trace["errors"][0].startswith("critic:")           # the critic's issues are still there, first


def test_fourth_b_a_second_run_without_errors_adds_none(monkeypatch):
    trace = ask(monkeypatch, real_guard_out)
    assert [e for e in trace["errors"] if not e.startswith("critic:")] == []
