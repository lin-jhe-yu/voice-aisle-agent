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
