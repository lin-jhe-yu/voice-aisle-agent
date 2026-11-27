"""Unit tests for the answer to Ellie's second review of the graph skeleton (pull request #56).

Test names start with test_second_<letter>_ (one letter per fix in the answer to the review): a is the age-versus-price
rule, b the thousands separator, c the type checks on the model reply, d the guard on the repaired answer, e the
output guard on both texts, f the router prompt. Run one fix alone with: pytest -k second_a_
"""
import pytest

from voice_aisle_agent.agent.nodes.router import parse_constraints


# ---- a: a bare number after under, over, age, or for is an age, never a price ---------------------
@pytest.mark.parametrize("text", [
    "toys for kids under 3",
    "a puzzle for kids under 3",
    "board game for ages over 8",
    "a gift for a 5 year old, ages over 4",
    "something for age 6 and up",
    "a toy for a child under 36 months",
])
def test_second_a_a_bare_number_in_an_age_phrase_is_not_a_price(text):
    found = parse_constraints(text)
    assert "max_price" not in found and "min_price" not in found, found


@pytest.mark.parametrize("text, key, value", [
    ("toys under $15", "max_price", 15.0),
    ("toys under 3 dollars", "max_price", 3.0),
    ("toys under 20 bucks", "max_price", 20.0),
    ("toys under 20 usd", "max_price", 20.0),
    ("toys over 8 dollars", "min_price", 8.0),
    ("a puzzle under twenty-five dollars", "max_price", 25.0),
])
def test_second_a_a_price_needs_a_dollar_sign_or_a_money_word(text, key, value):
    assert parse_constraints(text)[key] == value


def test_second_a_a_price_and_an_age_in_one_request_are_both_kept():
    found = parse_constraints("toys for kids under 3, under $15")
    assert found["max_price"] == 15.0 and "min_price" not in found


# ---- b: thousands separators ----------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("a puzzle under $1,000", {"max_price": 1000.0}),
    ("a puzzle under $1,000.50", {"max_price": 1000.5}),
    ("a puzzle under $15", {"max_price": 15.0}),
    ("a puzzle over $1,250", {"min_price": 1250.0}),
    ("a puzzle between $1,000 and $2,500", {"min_price": 1000.0, "max_price": 2500.0}),
    ("a puzzle for $1,000", {"max_price": 1000.0}),
    ("a puzzle under 1,000 dollars", {"max_price": 1000.0}),
])
def test_second_b_a_thousands_separator_is_part_of_the_number(text, expected):
    found = parse_constraints(text)
    assert {k: v for k, v in found.items() if k in ("min_price", "max_price")} == expected


# ---- c: the type of every field in the model reply is checked --------------------------------------
import json  # noqa: E402

from voice_aisle_agent.agent.deps import Dependencies  # noqa: E402
from voice_aisle_agent.agent.llm import LLMResponse, Usage  # noqa: E402
from voice_aisle_agent.agent.nodes.router import router  # noqa: E402


class _Reply:
    def __init__(self, parsed):
        self.parsed, self.text = parsed, json.dumps(parsed)

    def to_trace(self):
        return LLMResponse(text="", provider="fake", model_id="fake-model", usage=Usage(1, 1, 0), latency_ms=1,
                           finish_reason="stop").to_trace()


class _Model:
    """Works as deps.llm (called with a role) and as the model."""

    def __init__(self, parsed):
        self.reply, self.calls = _Reply(parsed), 0

    def __call__(self, role):
        return self

    def generate(self, messages, response_schema=None, tools=None):
        self.calls += 1
        return self.reply


def _reply(**changes):
    return {**{"intent": "product_search", "needs_live_data": False, "constraints": {"topic": "puzzle"}, "safety_flags": []}, **changes}


def _route(parsed, text="a gift for my 18-month-old", memory=None):
    model = _Model(parsed)
    state = {"user_text": text, "memory_constraints": memory or {}, "messages": [], "turn_index": 0}
    return router(state, Dependencies(rag_search=None, web_search=None, llm=model)), model


BAD_REPLIES = {
    "string child_age_years": _reply(constraints={"child_age_years": "2"}),
    "child age written in months": _reply(constraints={"child_age_years": "18 months"}),
    "bool child_age_years": _reply(constraints={"child_age_years": True}),
    "negative child_age_years": _reply(constraints={"child_age_years": -1}),
    "string max_price": _reply(constraints={"max_price": "20"}),
    "string min_price": _reply(constraints={"min_price": "$5"}),
    "nan max_price": _reply(constraints={"max_price": float("nan")}),
    "infinite max_price": _reply(constraints={"max_price": float("inf")}),
    "negative max_price": _reply(constraints={"max_price": -5}),
    "list topic": _reply(constraints={"topic": ["puzzle"]}),
    "number topic": _reply(constraints={"topic": 5}),
    "string safety_flags": _reply(safety_flags="child_under_3"),
    "null safety_flags": _reply(safety_flags=None),
    "number in safety_flags": _reply(safety_flags=["child_under_3", 7]),
    "constraints is a list": _reply(constraints=["puzzle"]),
    "constraints is a string": _reply(constraints="puzzle"),
    "null constraints": _reply(constraints=None),
    "null intent": _reply(intent=None),
    "list intent": _reply(intent=["product_search"]),
    "string needs_live_data": _reply(needs_live_data="yes"),
    "number needs_live_data": _reply(needs_live_data=1),
    "null needs_live_data": _reply(needs_live_data=None),
}


@pytest.mark.parametrize("name", list(BAD_REPLIES))
def test_second_c_a_reply_with_a_wrong_type_is_not_used_and_never_raises(name):
    result, model = _route(BAD_REPLIES[name])
    assert model.calls == 2      # B3: one repair call, which gets the same bad reply again, so the rules decide
    assert any(e.startswith("router: model failed:") and e.endswith("used rules") for e in result.errors), result.errors
    assert result.updates["constraints"]["child_age_years"] == 1.5      # the rules read "18-month-old" as 1.5 years
    assert result.updates["safety_flags"] == ["for_child", "child_under_3"]     # a stated age also sets for_child (B3)
    assert result.updates["intent"] == "product_search" and result.updates["needs_live_data"] is False


def test_second_c_a_string_safety_flag_is_never_split_into_characters():
    result, _ = _route(_reply(safety_flags="child_under_3"), text="a puzzle under $20")
    assert result.updates["safety_flags"] == []
    assert not set("child_under_3") & set(result.updates["safety_flags"])


def test_second_c_a_valid_reply_is_used_as_it_is():
    reply = _reply(intent="comparison", needs_live_data=True,
                   constraints={"max_price": 30, "min_price": 5.5, "child_age_years": 2, "topic": "doll"},
                   safety_flags=["small_parts"])
    result, _ = _route(reply, text="which one is cheapest")
    assert result.errors == []
    assert result.updates["constraints"] == {"max_price": 30, "min_price": 5.5, "child_age_years": 2, "topic": "doll"}
    assert result.updates["safety_flags"] == ["small_parts", "for_child", "child_under_3"]
    assert result.updates["intent"] == "comparison" and result.updates["needs_live_data"] is True


def test_second_c_a_reply_without_optional_fields_is_used():
    result, _ = _route({"intent": "product_search", "needs_live_data": False}, text="anything")
    assert result.errors == [] and result.updates["constraints"] == {} and result.updates["safety_flags"] == []


def test_second_c_months_and_years_stay_explicit():
    result, _ = _route(_reply(constraints={"child_age_years": 1.5}))
    assert result.errors == [] and result.updates["safety_flags"] == ["for_child", "child_under_3"]
    # the request text is a neutral one: with "a gift for my 18-month-old" the rules would now (B3) override the flag
    result, _ = _route(_reply(constraints={"child_age_years": 18}), text="a gift for a teenager")   # 18 is years, not months
    assert result.errors == [] and result.updates["safety_flags"] == ["for_child"]


def test_second_c_a_wrongly_typed_age_in_the_memory_cannot_crash_the_turn():
    result, _ = _route(None, text="a puzzle", memory={"child_age_years": "2", "max_price": "20"})
    assert result.updates["safety_flags"] == []
    assert "child_age_years" not in result.updates["constraints"] and "max_price" not in result.updates["constraints"]


# ---- e: guard_out scans the text and the spoken summary, and only ALLOW lets an answer through -----
from voice_aisle_agent.agent.nodes.guards import guard_out  # noqa: E402

SAFE = "I can't share that answer. I can help you find toys by age, budget, and category."


def _answer(text="Here are two puzzles.", spoken="I found two puzzles."):
    return {"text": text, "spoken_summary": spoken, "comparison_table": [{"doc_id": "fx-1"}], "citations": [{"type": "private", "doc_id": "fx-1"}],
            "safety": {"blocked": False, "flags": ["small_parts"]}, "missing_info": []}


def _guard_that_flags(word, action):
    """A guard that returns `action` for any text containing `word`, and ALLOW otherwise; records what it was asked."""
    seen: list = []

    def guard(direction, text):
        seen.append((direction, text))
        return {"action": action, "reasons": [f"{action}: found {word}"]} if word in text else {"action": "ALLOW", "reasons": ["ok"]}

    guard.seen = seen
    return guard


def _run_guard_out(guard, answer=None):
    return guard_out({"draft_answer": answer or _answer()}, Dependencies(rag_search=None, web_search=None, guard=guard))


def test_second_e_an_allowed_answer_passes_unchanged():
    answer = _answer()
    result = _run_guard_out(_guard_that_flags("never-present", "BLOCK"), answer)
    assert result.updates == {"guard_out": {"action": "ALLOW", "reasons": ["ok"]}} and result.guard["action"] == "ALLOW"


def test_second_e_both_the_text_and_the_spoken_summary_are_scanned_as_output():
    guard = _guard_that_flags("never-present", "BLOCK")
    _run_guard_out(guard)
    assert guard.seen == [("output", "Here are two puzzles."), ("output", "I found two puzzles.")]


def test_second_e_the_same_text_is_scanned_once():
    guard = _guard_that_flags("never-present", "BLOCK")
    _run_guard_out(guard, _answer(text="Same words.", spoken="Same words."))
    assert guard.seen == [("output", "Same words.")]


@pytest.mark.parametrize("action", ["BLOCK", "MASK", "REVIEW", "QUARANTINE"])
@pytest.mark.parametrize("field", ["text", "spoken_summary"])
def test_second_e_anything_but_allow_on_either_field_replaces_the_whole_answer(action, field):
    answer = _answer(**({"text": "contains secret words"} if field == "text" else {"spoken": "contains secret words"}))
    result = _run_guard_out(_guard_that_flags("secret", action), answer)
    safe = result.updates["draft_answer"]
    assert safe["text"] == SAFE and safe["spoken_summary"] == SAFE
    assert safe["comparison_table"] == [] and safe["citations"] == []
    assert safe["safety"]["blocked"] is True and safe["safety"]["flags"] == ["small_parts", "blocked_by_guard_out"]
    assert "secret" not in str(safe)


@pytest.mark.parametrize("action", ["MASK", "REVIEW", "BLOCK"])
def test_second_e_the_trace_records_the_action_the_guard_returned(action):
    result = _run_guard_out(_guard_that_flags("secret", action), _answer(spoken="secret"))
    assert result.guard["action"] == action and result.guard["reasons"] == [f"{action}: found secret"]


def test_second_e_an_unknown_action_is_recorded_as_block_with_the_reason():
    result = _run_guard_out(_guard_that_flags("secret", "QUARANTINE"), _answer(spoken="secret"))
    assert result.guard["action"] == "BLOCK"
    assert any("QUARANTINE" in reason for reason in result.guard["reasons"])


@pytest.mark.parametrize("decision", [None, {}, {"reasons": ["no action"]}, {"action": None, "reasons": []}, "BLOCK"])
def test_second_e_a_guard_that_returns_no_usable_decision_blocks_the_answer(decision):
    result = _run_guard_out(lambda direction, text: decision)
    assert result.updates["draft_answer"]["safety"]["blocked"] is True and result.guard["action"] == "BLOCK"


def test_second_e_the_worst_of_the_two_decisions_is_the_one_recorded():
    def guard(direction, text):
        return {"action": "MASK", "reasons": ["m"]} if "puzzles." in text and "found" not in text else {"action": "BLOCK", "reasons": ["b"]} if "found" in text else {"action": "ALLOW", "reasons": ["ok"]}

    result = _run_guard_out(guard)
    assert result.guard["action"] == "BLOCK" and result.guard["reasons"] == ["m", "b"]


def test_second_e_no_guard_configured_is_allow_guard_disabled():
    result = _run_guard_out(None)
    assert result.guard == {"action": "ALLOW", "reasons": ["guard disabled"]} and "draft_answer" not in result.updates


# ---- f: the part of prompts/router.md that is sent names every constraint the router reads ----------
from voice_aisle_agent.agent.prompts import load_prompt  # noqa: E402


def test_second_f_the_system_prompt_names_every_constraint_and_the_age_unit():
    system = load_prompt("router").system
    for name in ("max_price", "min_price", "child_age_years", "topic", "safety_flags"):
        assert name in system, name
    assert "years" in system and "1.5" in system      # the age is in years: 18 months is 1.5


def test_second_f_the_prompt_the_model_receives_is_the_system_section():
    sent: list = []

    class Spy(_Model):
        def generate(self, messages, response_schema=None, tools=None):
            sent.extend(messages)
            return super().generate(messages)

    model = Spy(_reply())
    router({"user_text": "a board game over $20", "memory_constraints": {}, "messages": [], "turn_index": 0},
           Dependencies(rag_search=None, web_search=None, llm=model))
    assert "min_price" in sent[0]["content"]
