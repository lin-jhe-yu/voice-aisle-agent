"""The piece-count rule and the caution sentences (B7, issue #95). No network, no keys.

Caution sentences first (a product with several reasons gets one sentence), then the rule itself. Run one group with:
pytest tests/unit/test_age_safety_piece_count.py -k caution
"""
import pytest

from voice_aisle_agent.agent.guardrails import age_safety as ag


def product(title="Acme Puzzle", min_age=None, features="", doc_id="p-1", pieces=None):
    return {"doc_id": doc_id, "title": title, "min_age_years": min_age, "features_text": features, "piece_count": pieces}


def caution_for(flags, title="Acme Puzzle"):
    return ag._caution(ag.PolicyItem(product(title), ag.Assessment("warn", [], list(flags))))


HIGH = "Acme Puzzle has a high piece count, so it may contain small pieces; check the box before buying."


# ---- caution sentences ----------------------------------------------------------------------------------
def test_caution_for_a_high_piece_count_alone_uses_the_agreed_wording():
    assert caution_for(["high_piece_count"]) == HIGH


def test_caution_for_the_two_old_cases_is_unchanged():
    assert caution_for(["age_not_stated"]) == "Age not stated for Acme Puzzle: check the box before buying."
    assert caution_for(["small_parts_warning"]) == "Acme Puzzle carries a small-parts warning."
    assert caution_for(["age_not_stated", "small_parts_warning"]) == \
        "Age not stated for Acme Puzzle: check the box before buying; it also carries a small-parts warning."


@pytest.mark.parametrize("flags, must_name", [
    (["age_not_stated", "high_piece_count"], ["no stated age", "high piece count"]),
    (["small_parts_warning", "high_piece_count"], ["small-parts warning", "high piece count"]),
    (["age_not_stated", "small_parts_warning", "high_piece_count"], ["no stated age", "small-parts warning", "high piece count"]),
])
def test_caution_with_several_reasons_is_one_sentence_that_names_each_and_the_title_once(flags, must_name):
    text = caution_for(flags)
    assert text.count("Acme Puzzle") == 1
    assert all(part in text for part in must_name)
    assert text.count(";") <= 1 and text.endswith("check the box before buying.") and text.count(". ") == 0
    assert "carries a small-parts warning" not in text or "small_parts_warning" in flags


def test_caution_order_of_the_flags_does_not_change_the_sentence():
    assert caution_for(["high_piece_count", "age_not_stated"]) == caution_for(["age_not_stated", "high_piece_count"])


def test_caution_for_an_unknown_warn_flag_is_neutral_and_never_a_small_parts_claim():
    text = caution_for(["some_new_flag"])
    assert text == "Acme Puzzle has a safety note."
    assert "small" not in text.lower()


def test_caution_ignores_a_flag_that_has_no_sentence_when_a_known_reason_is_present():
    assert caution_for(["age_conflict", "high_piece_count"]) == HIGH


def test_the_caution_sentences_never_match_a_claim_pattern():
    for flags in (["high_piece_count"], ["age_not_stated", "high_piece_count"], ["small_parts_warning", "high_piece_count"],
                  ["age_not_stated", "small_parts_warning", "high_piece_count"], ["some_new_flag"]):
        text = caution_for(flags)
        assert not any(p.search(text) for p in ag.CLAIM_PATTERNS), text
