"""Unit tests for the answer to Ellie's third review of the graph skeleton (pull request #56).

Test names start with test_third_<letter>_ (see tests/integration/test_graph_third_review_turns.py).
b: the age phrases the router reads. The unit is always years: "36 months" is 3.0, never 36.
d: where the prompt files are found.
"""
import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.nodes.router import parse_constraints, router


def _flags(text):
    state = {"user_text": text, "memory_constraints": {}, "messages": [], "turn_index": 0}
    return router(state, Dependencies(rag_search=None, web_search=None)).updates["safety_flags"]


# ---- b: age phrases -------------------------------------------------------------------------------
@pytest.mark.parametrize("text, years", [
    ("toys for 8 year olds", 8.0),
    ("toys for 8 years olds", 8.0),
    ("a gift for a thirty-six months old", 3.0),
    ("a gift for a thirty six month old", 3.0),
    ("a gift for a forty-eight-month-old", 4.0),
    ("my 18 month old", 1.5),
    ("my 18-month-old", 1.5),
    ("my eighteen months old", 1.5),
    ("for a 2-year-old", 2.0),
    ("for a two year old", 2.0),
    ("a puzzle for a ten year old", 10.0),
    ("a toy for a newborn", 0.0),
])
def test_third_b_the_age_phrases_give_the_age_in_years(text, years):
    assert parse_constraints(text)["child_age_years"] == pytest.approx(years)


@pytest.mark.parametrize("text, years", [
    ("toys for kids under 3", 2.0),            # the oldest age that is still under 3
    ("a puzzle for children under 5", 4.0),
    ("a toy for toddlers under 2 years", 1.0),
    ("a rattle for babies under 1", 0.0),
    ("a toy for kids under 36 months", 35 / 12),
    ("a game for ages under four", 3.0),
    ("a toy for a child below 3", 2.0),
    ("something for kids younger than 3", 2.0),
    ("a toy for under 3", 2.0),
])
def test_third_b_under_n_is_the_oldest_age_that_is_still_under_n(text, years):
    assert parse_constraints(text)["child_age_years"] == pytest.approx(years)


@pytest.mark.parametrize("text, fires", [
    ("toys for kids under 3", True), ("toys for kids under 2", True), ("toys for kids under 1", True),
    ("toys for kids under 36 months", True), ("toys for kids under 4", False), ("toys for kids under 5", False),
])
def test_third_b_under_n_makes_the_under_3_rule_fire_exactly_when_it_should(text, fires):
    assert ("child_under_3" in _flags(text)) is fires


@pytest.mark.parametrize("text", ["toys under 3 dollars", "a toy for under 3 bucks", "toys under $3", "toys under 3 usd"])
def test_third_b_a_price_is_never_an_age(text):
    found = parse_constraints(text)
    assert "child_age_years" not in found and found["max_price"] == 3.0


def test_third_b_a_price_and_an_age_phrase_in_one_request_are_both_kept():
    found = parse_constraints("toys for kids under 3, under $15")
    assert found["child_age_years"] == 2.0 and found["max_price"] == 15.0 and "min_price" not in found


def test_third_b_an_age_in_months_stays_in_months_not_years():
    assert parse_constraints("my 6 month old")["child_age_years"] == pytest.approx(0.5)
    assert parse_constraints("my 60 month old")["child_age_years"] == pytest.approx(5.0)    # no cap on the number
    assert parse_constraints("my sixty months old")["child_age_years"] == pytest.approx(5.0)


# ---- d: the prompt folder is found after a non-editable install, or through PROMPTS_DIR --------------
from pathlib import Path  # noqa: E402

from voice_aisle_agent.agent import prompts as prompts_module  # noqa: E402


def test_third_d_the_prompts_folder_defaults_to_the_repository_one():
    default = prompts_module.default_prompts_dir({})
    assert default == Path(prompts_module.__file__).resolve().parents[3] / "prompts" and (default / "router.md").exists()


@pytest.mark.parametrize("value", ["", None])
def test_third_d_an_empty_prompts_dir_variable_is_ignored(value):
    env = {} if value is None else {"PROMPTS_DIR": value}
    assert prompts_module.default_prompts_dir(env) == prompts_module.default_prompts_dir({})


def test_third_d_the_prompts_dir_variable_overrides_the_default(tmp_path):
    assert prompts_module.default_prompts_dir({"PROMPTS_DIR": str(tmp_path)}) == tmp_path


def test_third_d_a_missing_prompt_tells_the_user_about_the_variable(tmp_path, monkeypatch):
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path)
    with pytest.raises(prompts_module.PromptError, match="PROMPTS_DIR"):
        prompts_module.load_prompt("router")
