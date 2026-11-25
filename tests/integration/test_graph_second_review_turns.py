"""Whole turns for the answer to Ellie's second review of the graph skeleton (pull request #56): fix d.

The answer that run_turn repairs after the critic gave up must pass the output guard like any other answer. The
trace contract has no repair node, so the repaired answer is scanned by a second guard_out step at the end of the
trace. No network, no keys: fake tools and a rule guard. Every trace is checked against the trace schema.
Run one test alone with: pytest -k second_d_
"""
import json
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.nodes import answerer as answerer_module
from trace_checks import check_token_relation

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "docs" / "contracts").glob("*.schema.json")}
REGISTRY = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()])
VALIDATOR = jsonschema.Draft202012Validator({"$ref": SCHEMAS["trace.schema.json"]["$id"]}, registry=REGISTRY)

KIT = "a science kit for my nine year old, under thirty dollars"
FALLBACK = ("I could not verify the products I found against the catalog, so I am not recommending any. "
            "Please try again with a different request.")
SAFE = "I can't share that answer. I can help you find toys by age, budget, and category."


def deps(guard):
    return Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), guard=guard,
                        new_id=iter(f"{i:04d}" for i in range(1, 999)).__next__)


def always_ungrounded(state, deps_):
    """An answerer whose draft cites a product that was never retrieved, on every pass: the critic gives up."""
    draft = answerer_module.answerer({**state, "revisions": 0}, deps_)
    answer = draft.updates["draft_answer"]
    row = dict(answer["comparison_table"][0], doc_id="fx-9999", citation_ids=["fx-9999"])
    draft.updates["draft_answer"] = {**answer, "comparison_table": [row], "citations": [{"type": "private", "doc_id": "fx-9999"}]}
    return draft


def guard_with(rule):
    """A guard for the output direction: rule(text) returns an action, or None to allow."""
    def guard(direction, text):
        action = rule(text) if direction == "output" else None
        return {"action": action, "reasons": [f"{action}: test rule"]} if action else {"action": "ALLOW", "reasons": ["ok"]}

    return guard


def ask(guard):
    trace = Conversation(deps(guard), overrides={"answerer": always_ungrounded}).ask(KIT)
    VALIDATOR.validate(trace)
    check_token_relation(trace)
    return trace


def nodes(trace):
    return [s["node"] for s in trace["steps"]]


def test_second_d_a_clean_repaired_answer_passes_the_guard_and_the_trace_shows_the_scan():
    trace = ask(guard_with(lambda text: None))
    assert trace["answer"]["text"] == FALLBACK and trace["answer"]["safety"]["blocked"] is False
    assert nodes(trace)[-3:] == ["critic", "guard_out", "guard_out"]
    assert trace["steps"][-1]["guard"]["action"] == "ALLOW" and trace["steps"][-1]["index"] == len(trace["steps"]) - 1
    assert "ungrounded_after_revision" in trace["answer"]["safety"]["flags"]


@pytest.mark.parametrize("action", ["BLOCK", "MASK", "REVIEW"])
def test_second_d_a_repaired_answer_the_guard_flags_is_replaced_by_the_safe_text(action):
    # the guard lets the original draft through and objects only to the rebuilt text
    trace = ask(guard_with(lambda text: action if "could not verify" in text else None))
    answer = trace["answer"]
    assert answer["text"] == SAFE and answer["spoken_summary"] == SAFE
    assert answer["comparison_table"] == [] and answer["citations"] == []
    assert answer["safety"]["blocked"] is True and "blocked_by_guard_out" in answer["safety"]["flags"]
    assert nodes(trace)[-2:] == ["guard_out", "guard_out"]
    assert trace["steps"][-2]["guard"]["action"] == "ALLOW" and trace["steps"][-1]["guard"]["action"] == action
    assert FALLBACK not in json.dumps(answer)


def test_second_d_a_draft_the_guard_already_blocked_is_not_repaired_or_flagged_as_ungrounded():
    # the guard objects to every text except the repaired fallback, so the first guard_out blocks the draft
    trace = ask(guard_with(lambda text: None if "could not verify" in text else "BLOCK"))
    answer = trace["answer"]
    assert answer["text"] == SAFE and answer["safety"]["blocked"] is True
    assert answer["safety"]["flags"].count("blocked_by_guard_out") == 1
    assert "ungrounded_after_revision" not in answer["safety"]["flags"]
    assert not any(e.startswith("critic:") for e in trace["errors"])
    assert nodes(trace)[-1] == "guard_out" and nodes(trace).count("guard_out") == 1


def test_second_d_an_answer_the_critic_accepted_gets_only_one_guard_scan():
    trace = Conversation(deps(guard_with(lambda text: None))).ask(KIT)
    VALIDATOR.validate(trace)
    check_token_relation(trace)
    assert nodes(trace).count("guard_out") == 1 and nodes(trace)[-1] == "guard_out"
