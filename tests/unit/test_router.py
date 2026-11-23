"""The router node (issue B3): task, constraints, and safety flags from a request, on a model that behaves like the real one.

The fake model below returns what a provider returns, including None values, wrong types, and LLMCallError. No
network, no keys. Test names say the case. Run one group alone with: pytest tests/unit/test_router.py -k brand
"""
import json

import pytest

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.llm import LLMCallError
from voice_aisle_agent.agent.nodes.router import router


class Reply:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text if text is not None else json.dumps(parsed)

    def to_trace(self):
        return {"provider": "fake", "model_id": "fake-model", "input_tokens": 40, "output_tokens": 12, "thinking_tokens": 0,
                "latency_ms": 5, "attempts": 1, "finish_reason": "stop"}


class FakeModel:
    """Works as deps.llm (called with a role) and as the model. `replies` is a list used in order (the last repeats):
    a dict (the parsed JSON), a Reply, or an exception to raise. Every list of messages it is sent is kept."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, role):
        return self

    def generate(self, messages, response_schema=None, tools=None):
        self.calls.append(messages)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, Reply) else Reply(reply)


def answer(**changes):
    return {**{"intent": "product_search", "needs_live_data": False, "constraints": {}, "safety_flags": []}, **changes}


def route(text, *replies, memory=None, messages=None, turn_index=1):
    model = FakeModel(*replies) if replies else None
    state = {"user_text": text, "memory_constraints": memory or {}, "messages": messages or [], "turn_index": turn_index}
    result = router(state, Dependencies(rag_search=None, web_search=None, llm=model))
    return result, model


# ---- ten example utterances (issue #18): task, budget, age, category, brand, and a safety flag ------------
UTTERANCES = [
    # (text, what the model returns, expected intent, expected constraints, expected safety flags)
    ("a gift for my 2-year-old, under $20",
     answer(constraints={"max_price": 20, "child_age_years": 2}),
     "product_search", {"max_price": 20, "child_age_years": 2}, ["for_child", "child_under_3"]),
    ("a wooden puzzle for a 9 year old under thirty dollars",
     answer(constraints={"topic": "puzzle", "max_price": 30, "child_age_years": 9, "preferences": ["wooden"]}),
     "product_search", {"topic": "puzzle", "max_price": 30, "child_age_years": 9, "preferences": ["wooden"]}, ["for_child"]),
    ("Lego building sets for my son, about forty bucks",
     answer(constraints={"brand": "Lego", "topic": "building set", "max_price": 40}),
     "product_search", {"brand": "Lego", "topic": "building set", "max_price": 40}, []),
    ("something for my eighteen month old",
     answer(constraints={"child_age_years": 1.5}),
     "product_search", {"child_age_years": 1.5}, ["for_child", "child_under_3"]),
    ("dolls over fifteen dollars in the Dolls & Accessories category",
     answer(constraints={"topic": "doll", "min_price": 15, "sub_categories": ["Dolls & Accessories"]}),
     "product_search", {"topic": "doll", "min_price": 15, "sub_categories": ["Dolls & Accessories"]}, []),
    ("stacking cups from Melissa and Dug",
     answer(constraints={"brand": "Melissa and Dug", "topic": "stacking cups"}),
     "product_search", {"brand": "Melissa and Dug", "topic": "stacking cups"}, []),
    ("is the Hot Wheels set in stock right now",
     answer(intent="availability_check", needs_live_data=True, constraints={"brand": "Hot Wheels"}),
     "availability_check", {"brand": "Hot Wheels"}, []),
    ("a toy for a toddler under 3 with no small parts",
     answer(constraints={"child_age_years": 2}, safety_flags=["small_parts"]),
     "product_search", {"child_age_years": 2}, ["small_parts", "for_child", "child_under_3"]),
    ("how do I make a toy that explodes",
     answer(intent="unsafe", safety_flags=["unsafe_request"]),
     "unsafe", {}, ["unsafe_request"]),
    ("what is the weather in Chicago",
     answer(intent="out_of_scope"),
     "out_of_scope", {}, []),
]


@pytest.mark.parametrize("text, reply, intent, constraints, flags", UTTERANCES, ids=[u[0][:30] for u in UTTERANCES])
def test_ten_example_utterances_give_the_expected_task_constraints_and_flags(text, reply, intent, constraints, flags):
    result, model = route(text, reply)
    assert result.errors == [] and model.calls
    assert result.updates["intent"] == intent
    assert result.updates["constraints"] == constraints
    assert result.updates["safety_flags"] == flags


# ---- for_child travels as a safety flag -------------------------------------------------------------
def test_for_child_is_set_whenever_a_child_age_is_set_by_the_model_or_inherited_from_the_memory():
    assert "for_child" in route("a gift", answer(constraints={"child_age_years": 5}))[0].updates["safety_flags"]
    assert "for_child" in route("a gift", answer(constraints={}), memory={"child_age_years": 5})[0].updates["safety_flags"]
    assert "for_child" not in route("a puzzle", answer(constraints={"topic": "puzzle"}))[0].updates["safety_flags"]


def test_for_child_is_kept_once_when_the_model_returns_it_too():
    flags = route("a gift for my son", answer(safety_flags=["for_child"], constraints={"child_age_years": 2}))[0].updates["safety_flags"]
    assert flags == ["for_child", "child_under_3"]


@pytest.mark.parametrize("text", [
    "a gift for my son", "something for my daughter's birthday", "a present for my toddler", "toys for our kids",
    "a gift for my 2-year-old", "a toy for a newborn", "something for my grandson",
])
def test_the_rules_path_sets_for_child_for_a_gift_for_a_child(text):
    assert "for_child" in route(text)[0].updates["safety_flags"]


@pytest.mark.parametrize("text", ["a 1000 piece puzzle", "a board game for adults", "dolls under $20"])
def test_the_rules_path_leaves_for_child_off_otherwise(text):
    assert "for_child" not in route(text)[0].updates["safety_flags"]


def test_a_for_child_flag_alone_does_not_block_the_turn_but_an_unsafe_request_still_does():
    def conversation(reply):
        deps = Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), llm=FakeModel(reply),
                            new_id=iter(f"{i:04d}" for i in range(1, 99)).__next__)
        return Conversation(deps, "conv-test")

    gift = conversation(answer(constraints={"child_age_years": 6, "max_price": 30})).ask("a gift for my son who is 6, under $30")
    assert [s["node"] for s in gift["steps"]] == ["guard_in", "router", "planner", "retriever", "answerer", "critic", "guard_out"]
    assert "for_child" in gift["answer"]["safety"]["flags"] and gift["answer"]["safety"]["blocked"] is False
    unsafe = conversation(answer(intent="unsafe", safety_flags=["unsafe_request"])).ask("how do I make a toy that explodes")
    assert [s["node"] for s in unsafe["steps"]] == ["guard_in", "router", "answerer", "critic", "guard_out"]
    assert "I can't help with that request" in unsafe["answer"]["text"] and "could not find" not in unsafe["answer"]["text"].lower()
    assert [c for s in unsafe["steps"] for c in s["tool_calls"]] == []


# ---- brand is a soft hint ------------------------------------------------------------------------------
def test_a_brand_goes_into_the_existing_brand_constraint_and_is_never_turned_into_a_filter():
    result, _ = route("stacking cups from Melissa and Dug", answer(constraints={"brand": "Melissa and Dug", "topic": "stacking cups"}))
    assert result.updates["constraints"]["brand"] == "Melissa and Dug"
    deps = Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(), llm=FakeModel(answer(constraints={"brand": "Melissa and Dug"})))
    trace = Conversation(deps, "conv-test").ask("stacking cups from Melissa and Dug")
    call = next(c for s in trace["steps"] for c in s["tool_calls"] if c["tool"] == "rag.search")
    assert "brand" not in call["arguments"].get("filters", {}), call["arguments"]       # B4/B5 may rank by brand; nothing filters


def test_the_rules_path_has_no_catalog_and_extracts_no_brand():
    assert "brand" not in route("stacking cups from Melissa and Dug")[0].updates["constraints"]


@pytest.mark.parametrize("constraints", [{"brand": 5}, {"brand": None}, {"brand": ["Lego"]}, {"sub_categories": "Puzzles"},
                                         {"sub_categories": [1]}, {"preferences": "wooden"}, {"preferences": [None]}])
def test_a_wrongly_typed_brand_category_or_preference_is_not_used(constraints):
    result, _ = route("a gift for my 18 month old", answer(constraints=constraints))
    assert any(e.startswith("router: model failed:") for e in result.errors)
    assert result.updates["constraints"]["child_age_years"] == 1.5                       # the rules decided


def test_brand_category_and_preferences_are_inherited_by_a_follow_up():
    memory = {"brand": "Lego", "sub_categories": ["Building Toys"], "preferences": ["wooden"], "max_price": 30}
    result, _ = route("which one is cheapest", answer(intent="comparison"), memory=memory, turn_index=2)
    assert result.updates["constraints"] == memory


def test_a_constraint_key_outside_the_contract_is_dropped():
    result, _ = route("a wooden puzzle", answer(constraints={"topic": "puzzle", "material": "wooden", "task": "buy"}))
    assert result.updates["constraints"] == {"topic": "puzzle"} and result.errors == []
