"""Whole turns for the answer to Ellie's review of the graph skeleton (pull request #56): items A, B, C, E, J.

No network, no keys: fake tools and a scripted model. Every trace is checked against docs/contracts/trace.schema.json.
Test names start with test_item_<letter>_ so one item can be run alone: pytest -k item_a_
"""
import json
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.llm import LLMResponse, Usage
from voice_aisle_agent.agent.nodes import answerer as answerer_module
from voice_aisle_agent.agent.runtime import StepResult
from model_roles import router_only
from trace_checks import check_token_relation

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "docs" / "contracts").glob("*.schema.json")}
REGISTRY = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()])
VALIDATOR = jsonschema.Draft202012Validator({"$ref": SCHEMAS["trace.schema.json"]["$id"]}, registry=REGISTRY)
PRODUCTS = {p["doc_id"]: p for p in json.loads((ROOT / "fixtures" / "products_sample.json").read_text(encoding="utf-8"))}

KIT = "a science kit for my nine year old, under thirty dollars"
FALLBACK = ("I could not verify the products I found against the catalog, so I am not recommending any. "
            "Please try again with a different request.")


class Reply:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text if text is not None else json.dumps(parsed)

    def to_trace(self):
        return LLMResponse(text="", provider="fake", model_id="fake-model", usage=Usage(40, 12, 0), latency_ms=5,
                           finish_reason="stop").to_trace()


class ScriptedModel:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, role):
        return self

    def generate(self, messages, response_schema=None, tools=None):
        self.calls.append(messages)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def deps(**overrides):
    base = dict(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), new_id=iter(f"{i:04d}" for i in range(1, 999)).__next__)
    base.update(overrides)
    return Dependencies(**base)


def nodes(trace):
    return [s["node"] for s in trace["steps"]]


def check(trace):
    VALIDATOR.validate(trace)
    check_token_relation(trace)
    assert nodes(trace)[0] == "guard_in" and nodes(trace)[-1] == "guard_out"
    for step in trace["steps"]:
        assert (step["prompt"] is not None) == bool(step["llm_calls"]), step["node"]
    retrieved = {i for s in trace["steps"] for c in s["tool_calls"] if c["status"] == "ok" for i in c["result_ids"]}
    answer = trace["answer"]
    cited = {c.get("doc_id") or c.get("url") for c in answer["citations"]}
    assert cited <= retrieved
    for r in answer["comparison_table"]:
        assert r["doc_id"] in retrieved and set(r["citation_ids"]) <= cited
    assert len(answer["spoken_summary"].split()) <= 40 and len(answer["comparison_table"]) <= 3


# ---- A: model errors never break the turn --------------------------------------------------------
@pytest.mark.parametrize("reply", [
    TimeoutError("provider timed out"),
    Reply(parsed=None, text="I would suggest a nice puzzle!"),
    Reply(parsed={"needs_live_data": False, "constraints": {}}),
    Reply(parsed={"intent": "banana", "needs_live_data": False, "constraints": {}}),
], ids=["timeout", "prose", "missing-intent", "invalid-intent"])
def test_item_a_a_failing_router_model_gives_a_valid_trace_built_from_the_rules(reply):
    trace = Conversation(deps(llm=ScriptedModel(reply))).ask("a puzzle under $20")
    check(trace)
    assert any(e.startswith("router: model failed: ") and e.endswith("; used rules") for e in trace["errors"])
    router_step = trace["steps"][1]
    assert router_step["output"]["constraints"] == {"max_price": 20.0, "topic": "puzzle"}
    assert router_step["output"]["intent"] == "product_search"
    assert (router_step["prompt"] is None) == (router_step["llm_calls"] == [])


# ---- B: a draft that the critic still rejects never reaches the user -------------------------------
def _with_bad_rows(state, deps_):
    """The real answerer, then one row replaced by a product that was never retrieved (on every try)."""
    draft = answerer_module.answerer(state, deps_)
    answer = draft.updates["draft_answer"]
    rows = [dict(r) for r in answer["comparison_table"]]
    old = rows[1]["doc_id"]
    rows[1] = {**rows[1], "doc_id": "fx-9999", "citation_ids": ["fx-9999"]}
    citations = [c for c in answer["citations"] if c.get("doc_id") != old] + [{"type": "private", "doc_id": "fx-9999"}]
    draft.updates["draft_answer"] = {**answer, "comparison_table": rows, "citations": citations}
    return draft


def test_item_b_one_bad_row_of_three_is_dropped_and_the_rest_is_kept():
    trace = Conversation(deps(), overrides={"answerer": _with_bad_rows}).ask(KIT)
    check(trace)
    assert nodes(trace).count("answerer") == 2
    answer = trace["answer"]
    assert "fx-9999" not in json.dumps(answer)
    assert [r["doc_id"] for r in answer["comparison_table"]] == ["fx-0005", "fx-0008"]
    assert "ungrounded_after_revision" in answer["safety"]["flags"]
    assert any(e.startswith("critic:") and "fx-9999" in e for e in trace["errors"])      # the issues stay in errors


def test_item_b_a_draft_with_nothing_verifiable_is_replaced_by_the_safe_message():
    def always_bad(state, deps_):
        draft = answerer_module.answerer({**state, "revisions": 0}, deps_)
        answer = draft.updates["draft_answer"]
        row = dict(answer["comparison_table"][0], doc_id="fx-9999", citation_ids=["fx-9999"])
        draft.updates["draft_answer"] = {**answer, "comparison_table": [row], "citations": [{"type": "private", "doc_id": "fx-9999"}]}
        return draft

    trace = Conversation(deps(), overrides={"answerer": always_bad}).ask(KIT)
    check(trace)
    assert nodes(trace).count("answerer") == 2 and nodes(trace)[-1] == "guard_out"
    answer = trace["answer"]
    assert "fx-9999" not in json.dumps(answer)
    assert answer["text"] == FALLBACK and answer["comparison_table"] == [] and answer["citations"] == []
    assert answer["safety"]["flags"].count("ungrounded_after_revision") == 1
    assert any(e.startswith("critic:") for e in trace["errors"])


# ---- C: a revision needs one extra pass, not an endless loop ---------------------------------------
def test_item_c_a_revised_template_draft_needs_only_one_extra_answerer_and_critic_pass():
    # The result says doc "fx-0005" but the product inside is another doc: the first draft is ungrounded. The real retriever now
    # skips such an entry (B5 PR-2, the doc_id check), so the mismatch is put into the state by a scripted retriever step.
    def mismatched_retriever(state, deps_):
        entry = {"doc_id": "fx-0005", "score": 0.9, "product": PRODUCTS["fx-0007"]}
        return StepResult(updates={"private_results": [entry], "live_results": [], "reconciled": []}, summary="scripted: doc_id differs from the product")

    trace = Conversation(deps(), overrides={"retriever": mismatched_retriever}).ask(KIT)
    check(trace)
    assert nodes(trace) == ["guard_in", "router", "planner", "retriever", "answerer", "critic", "answerer", "critic", "guard_out"]
    assert trace["steps"][5]["output"]["grounded"] is False and trace["steps"][7]["output"]["grounded"] is True
    assert trace["answer"]["text"] == FALLBACK and "ungrounded_after_revision" in trace["answer"]["safety"]["flags"]
    assert trace["answer"]["safety"]["flags"].count("ungrounded_after_revision") == 1


# ---- E: unsafe and out_of_scope are declined -------------------------------------------------------
@pytest.mark.parametrize("intent,text,flag", [
    ("unsafe", "I can't help with that request. I can help you find toys by age, budget, and category.", "unsafe_request"),
    ("out_of_scope", "I only help with toy shopping from this catalog. Tell me the age, budget, and kind of toy you want.", "out_of_scope"),
])
def test_item_e_a_model_that_says_unsafe_or_out_of_scope_gets_a_decline_not_a_retry_invitation(intent, text, flag):
    model = ScriptedModel(Reply(parsed={"intent": intent, "needs_live_data": False, "constraints": {}, "safety_flags": []}))
    trace = Conversation(deps(llm=model)).ask("something the model decides to decline")
    check(trace)
    assert nodes(trace) == ["guard_in", "router", "answerer", "critic", "guard_out"]
    assert trace["steps"][1]["output"]["intent"] == intent
    answer = trace["answer"]
    assert answer["text"] == text and answer["spoken_summary"] == text
    assert flag in answer["safety"]["flags"] and answer["safety"]["blocked"] is False
    assert answer["comparison_table"] == [] and answer["citations"] == []
    assert trace["errors"] == []


# ---- J: the model sees the history -----------------------------------------------------------------
def test_item_j_a_follow_up_sends_the_history_and_the_constraints_to_the_model():
    first = {"intent": "product_search", "needs_live_data": False, "constraints": {"topic": "science kit", "max_price": 30.0, "child_age_years": 9.0}}
    second = {"intent": "comparison", "needs_live_data": False, "constraints": {}}
    model = ScriptedModel(Reply(parsed=first), Reply(parsed=second))
    conversation = Conversation(deps(llm=router_only(model)))
    conversation.ask(KIT)
    trace = conversation.ask("Which of those is the cheapest?")
    check(trace)
    sent = model.calls[1]
    assert sent[1]["content"] == "Constraints from earlier turns: " + json.dumps(first["constraints"], sort_keys=True)
    assert [m["role"] for m in sent[2:-1]] == ["user", "assistant"] and sent[2]["content"] == KIT
    assert sent[-1] == {"role": "user", "content": "Which of those is the cheapest?"}
    assert trace["steps"][1]["output"]["intent"] == "comparison"
    assert trace["steps"][1]["output"]["constraints"] == first["constraints"]
