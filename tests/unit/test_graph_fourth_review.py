"""Unit tests for the answer to Ellie's fourth review of the graph skeleton (pull request #56).

Test names start with test_fourth_<letter>_: a is the age-versus-price rule (router.py AGE_UNDER), b the errors of the
second guard_out run (see tests/integration/test_graph_fourth_review_turns.py). Run one alone: pytest -k fourth_a_
"""
import pytest

from voice_aisle_agent.agent.nodes.router import parse_constraints

MONEY_PHRASES = [
    # (text, expected price keys). None of them has a child age.
    ("toys under twenty five dollars", {"max_price": 25.0}),
    ("under 3.50 dollars", {"max_price": 3.5}),
    ("gifts under $20", {"max_price": 20.0}),
    ("puzzles under 3 dollars", {"max_price": 3.0}),
    ("under 20 dollars", {"max_price": 20.0}),
    ("under 15 bucks", {"max_price": 15.0}),
    ("under 50 usd", {"max_price": 50.0}),
    # Ellie's phrases, with the leading "for" that the old lookahead could not handle
    ("a toy for under twenty five dollars", {"max_price": 25.0}),
    ("a gift for under 3.50 dollars", {"max_price": 3.5}),
    ("for under 3.5 bucks", {"max_price": 3.5}),
    ("for under 3 dollars", {"max_price": 3.0}),
    ("a toy for under thirty five dollars", {"max_price": 35.0}),
    ("for under twenty-five dollars", {"max_price": 25.0}),
    ("for under one hundred dollars", {"max_price": 100.0}),
    ("for kids under 50 usd", {"max_price": 50.0}),
]


@pytest.mark.parametrize("text, prices", MONEY_PHRASES, ids=[m[0] for m in MONEY_PHRASES])
def test_fourth_a_a_number_with_a_money_word_is_a_price_and_never_an_age(text, prices):
    found = parse_constraints(text)
    assert "child_age_years" not in found, found
    assert {k: v for k, v in found.items() if k in ("min_price", "max_price")} == prices


@pytest.mark.parametrize("text, years", [
    ("kids under 3", 2.0),
    ("a toy for kids under 4", 3.0),
    ("a toy for under 3", 2.0),
    ("toddlers under 2 years", 1.0),
    ("kids under 36 months", 35 / 12),
    ("a gift for children under five", 4.0),
    ("a gift for a thirty-six months old", 3.0),
    ("kids under 3.", 2.0),                          # a full stop after the number is not a decimal point
])
def test_fourth_a_a_whole_number_in_an_age_phrase_is_still_an_age(text, years):
    assert parse_constraints(text)["child_age_years"] == pytest.approx(years)


@pytest.mark.parametrize("text", ["a toy for under 2.5", "children under 3,5"])
def test_fourth_a_a_decimal_without_age_context_or_with_a_comma_is_never_read_as_an_age(text):
    assert "child_age_years" not in parse_constraints(text)


def test_fourth_a_an_age_and_a_budget_in_one_request_are_both_kept():
    found = parse_constraints("kids under 3 and under $20 budget")
    assert found["child_age_years"] == 2.0 and found["max_price"] == 20.0
    found = parse_constraints("a gift for kids under 3, under twenty dollars")
    assert found["child_age_years"] == 2.0 and found["max_price"] == 20.0


# ---- B3: the budget survives next to an age phrase, "under N months", and decimal ages with context --------------
from voice_aisle_agent.agent.deps import Dependencies  # noqa: E402
from voice_aisle_agent.agent.nodes.router import router  # noqa: E402


def _flags(text):
    state = {"user_text": text, "memory_constraints": {}, "messages": [], "turn_index": 0}
    return router(state, Dependencies(rag_search=None, web_search=None)).updates["safety_flags"]


@pytest.mark.parametrize("text", [
    "toys, budget 20 dollars", "toys, budget of $20", "toys, budget is 20", "toys with a $20 budget", "toys, a 20 dollar budget",
    "toys, budget around $20", "a toy, my budget is twenty dollars", "toys, 20 dollars budget", "toys, a $20.00 budget",
])
def test_fifth_a_budget_phrases_set_the_maximum_price(text):
    found = parse_constraints(text)
    assert found["max_price"] == 20.0 and "min_price" not in found, found
    assert "child_age_years" not in found


@pytest.mark.parametrize("text", ["kids under 3, budget 20 dollars", "kids under 3 and a $20 budget", "budget is 20, for kids under 3",
                                  "kids under 3, a 20 dollar budget"])
def test_fifth_a_the_budget_survives_next_to_an_age_phrase(text):
    found = parse_constraints(text)
    assert found["child_age_years"] == 2.0 and found["max_price"] == 20.0, found
    assert "child_under_3" in _flags(text)


def test_fifth_a_an_explicit_price_wins_over_a_budget_word():
    assert parse_constraints("toys under $15, budget 20 dollars")["max_price"] == 15.0


@pytest.mark.parametrize("text, years", [
    ("under 36 months", 35 / 12), ("toys under 12 months", 11 / 12), ("something under twelve months", 11 / 12),
    ("a rattle for babies under 6 months", 5 / 12),
])
def test_fifth_b_under_n_months_is_an_age_without_a_lead_word(text, years):
    assert parse_constraints(text)["child_age_years"] == pytest.approx(years)
    assert "child_under_3" in _flags(text)


@pytest.mark.parametrize("text", [
    "under 12 months warranty", "under 24 months contract", "a guarantee under 12 months", "a subscription for under 6 months",
    "toys with a warranty under 18 months", "under 24 months financing",
])
def test_fifth_b_a_warranty_contract_guarantee_or_subscription_is_not_an_age(text):
    assert "child_age_years" not in parse_constraints(text)


@pytest.mark.parametrize("text, years", [
    ("kids under 2.5", 2.0), ("a toddler under 2.5", 2.0), ("children under 3.5", 3.0), ("a baby under 1.5", 1.0),
])
def test_fifth_c_a_decimal_age_with_age_context_is_rounded_down_to_the_oldest_age_under_it(text, years):
    assert parse_constraints(text)["child_age_years"] == years
    assert ("child_under_3" in _flags(text)) is (years < 3)


@pytest.mark.parametrize("text, price", [("under 3.50 dollars", 3.5), ("under 2.5 dollars", 2.5), ("kids toys under 2.5 dollars", 2.5),
                                         ("for kids under 3.50 dollars", 3.5), ("a toy for under 2.5 bucks", 2.5)])
def test_fifth_c_a_decimal_with_a_money_word_is_a_price_never_an_age(text, price):
    found = parse_constraints(text)
    assert "child_age_years" not in found and found["max_price"] == price


@pytest.mark.parametrize("text", ["a toy for under 2.5", "children under 3,5"])
def test_fifth_c_a_decimal_without_age_context_or_with_a_comma_is_not_an_age(text):
    assert "child_age_years" not in parse_constraints(text)


@pytest.mark.parametrize("text, years, under_3", [
    ("a toy for a 36 months old", 3.0, False), ("my 36 month old", 3.0, False), ("kids under 3", 2.0, True),
    ("kids under 4", 3.0, False),        # known limitation: the range includes toddlers, but the stored age is 3.0
])
def test_fifth_d_the_cases_that_stay_as_they_are(text, years, under_3):
    assert parse_constraints(text)["child_age_years"] == years
    assert ("child_under_3" in _flags(text)) is under_3
