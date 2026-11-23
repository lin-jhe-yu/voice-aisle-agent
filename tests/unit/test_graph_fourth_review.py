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


@pytest.mark.parametrize("text", ["kids under 3.5", "a toy for under 2.5", "children under 3,5"])
def test_fourth_a_a_decimal_is_never_read_as_an_age(text):
    assert "child_age_years" not in parse_constraints(text)


def test_fourth_a_an_age_and_a_budget_in_one_request_are_both_kept():
    found = parse_constraints("kids under 3 and under $20 budget")
    assert found["child_age_years"] == 2.0 and found["max_price"] == 20.0
    found = parse_constraints("a gift for kids under 3, under twenty dollars")
    assert found["child_age_years"] == 2.0 and found["max_price"] == 20.0
