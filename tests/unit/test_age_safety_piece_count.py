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


# ---- the rule: thresholds, ages, odd values ------------------------------------------------------------------
def assessed(pieces, age, **kw):
    return ag.assess(product(min_age=kw.pop("min_age", 1), pieces=pieces, **kw), age, kw.pop("for_child", False))


@pytest.mark.parametrize("pieces, status, flag", [(99, "ok", False), (100, "warn", True), (299, "warn", True), (300, "exclude", False)])
def test_the_piece_thresholds_for_a_two_year_old(pieces, status, flag):
    result = assessed(pieces, 2, min_age=0)
    assert result.status == status and ("high_piece_count" in result.flags) is flag
    assert ("high piece count" in result.reasons) is (pieces >= 100)


@pytest.mark.parametrize("age, status", [(0, "exclude"), (2.9, "exclude"), (3, "warn"), (3.9, "warn"), (4, "ok")])
def test_the_ages_for_a_300_piece_product(age, status):
    result = assessed(300, age, min_age=0)
    assert result.status == status
    assert ("high_piece_count" in result.flags) is (status == "warn")


@pytest.mark.parametrize("age, status", [(0, "warn"), (3, "warn"), (3.9, "warn"), (4, "ok"), (6, "ok")])
def test_the_ages_for_a_100_piece_product(age, status):
    assert assessed(100, age, min_age=0).status == status                    # min age 0: only the piece rule can change the status


def test_no_piece_rule_when_the_child_age_is_unknown():
    for for_child in (True, False):
        result = ag.assess(product(min_age=1, pieces=5000), None, for_child)
        assert "high_piece_count" not in result.flags and "high piece count" not in result.reasons
        assert result.status in ("ok",)


@pytest.mark.parametrize("value", [None, 0, -5, True, False, "300", "5000", "many", float("inf"), float("nan"), [300], {"n": 300}])
def test_a_missing_or_odd_piece_count_never_raises_and_never_fires(value):
    result = assessed(value, 2)
    assert result.status == "ok" and "high_piece_count" not in result.flags and "high piece count" not in result.reasons


def test_a_float_and_a_numpy_integer_piece_count_are_numbers():
    import numpy as np
    assert assessed(300.0, 2).status == "exclude"
    assert assessed(np.int64(300), 2).status == "exclude"
    assert assessed(np.int64(150), 3).status == "warn"


def test_a_product_that_is_age_excluded_and_high_piece_is_excluded_once_with_each_reason_once():
    heavy = product("Big Puzzle", min_age=8, pieces=1000, doc_id="big")
    result = ag.apply_age_policy([heavy, product("Small Ball", min_age=1, doc_id="ball")], 2)
    assert [i.product["doc_id"] for i in result.excluded] == ["big"] and [i.product["doc_id"] for i in result.kept] == ["ball"]
    reasons = result.excluded[0].assessment.reasons
    assert len(reasons) == len(set(reasons)) and "high piece count" in reasons and any("minimum age 8" in r for r in reasons)


def test_a_kept_high_piece_product_gets_the_caution_and_the_flag():
    result = ag.apply_age_policy([product("Acme Puzzle", min_age=3, pieces=150)], 3)
    assert result.cautions == [HIGH] and result.flags == ["high_piece_count"]


def test_an_unknown_age_high_piece_product_gets_one_combined_caution_at_age_three():
    result = ag.apply_age_policy([product("Acme Puzzle", min_age=None, pieces=150)], 3)
    assert len(result.cautions) == 1 and result.cautions[0].count("Acme Puzzle") == 1
    assert "no stated age" in result.cautions[0] and "high piece count" in result.cautions[0]
    assert sorted(result.flags) == ["age_not_stated", "high_piece_count"]


def test_a_two_year_old_with_an_unknown_age_product_still_excludes_it_and_the_piece_rule_adds_nothing_else():
    result = ag.apply_age_policy([product("Acme Puzzle", min_age=None, pieces=150)], 2)
    assert result.kept == [] and len(result.excluded) == 1


def test_an_answer_that_carries_the_caution_has_no_violation():
    item = ag.apply_age_policy([product("Acme Puzzle", min_age=3, pieces=150, doc_id="a")], 3)
    assessments = {"a": item.kept[0].assessment}
    answer = {"text": f"- Acme Puzzle: recommended age 3 years and up, $9.99. {item.cautions[0]}", "comparison_table": [{"doc_id": "a", "title": "Acme Puzzle"}],
              "safety": {"blocked": False, "flags": item.flags}}
    assert ag.violations(answer, assessments, [product("Acme Puzzle", min_age=3, pieces=150, doc_id="a")]) == []
    assert not any(p.search(answer["text"]) for p in ag.CLAIM_PATTERNS)
