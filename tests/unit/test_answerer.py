"""The answerer node (issue B5, PR-3, first commit): one line per product, cautions, the safety left-out sentence, and the spoken summary.

No network, no keys. Products come from a small custom file with a small-parts product, an unknown-age product, a 13+ product, and
an under-3-safe product (the fixtures have no small-parts row). Run one group alone with: pytest tests/unit/test_answerer.py -k spoken
"""
import json
import re

import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.guardrails.age_safety import CLAIM_PATTERNS, apply_age_policy
from voice_aisle_agent.agent.nodes.answerer import ALL_LEFT_OUT, LEFT_OUT_FOR_SAFETY, NO_MATCH, answerer, repair_answer
from voice_aisle_agent.agent.nodes.retriever import retriever

BASE = FakeRagSearch()({"query": "volcano science kit", "top_k": 1})["results"][0]["product"]


def toy(doc_id, title, age, features="A toy for play.", price=9.99, sub="Stuffed Animals & Plush Toys"):
    return {**BASE, "doc_id": doc_id, "title": title, "min_age_years": age, "features_text": features, "price": price, "sub_category": sub,
            "brand": None, "piece_count": None, "price_per_piece": None, "price_outlier": False, "price_missing": False,
            "category_path": f"Toys & Games | {sub}"}


PRODUCTS = {
    "baby": toy("sp-baby", "Soft Rattle Ball toy", 0.5),
    "two": toy("sp-two", "Chunky Wooden toy Puzzle", 2, price=12.5),
    "small3": toy("sp-small3", "Craft Bead toy Kit", 3, "A toy with small parts."),
    "unknown": toy("sp-unknown", "Mystery Plush toy", None, price=None),
    "conflict": toy("sp-conflict", "Starter Science toy Set", 3, "Ages 6 and up. A toy for play."),
    "long": toy("sp-long", "Zephyr Deluxe Collection Wooden Railway Starter Set With Bridge And Tunnel And Twelve Colorful Cars", 5, price=44.0),
}


def entry(product, score=0.9):
    return {"doc_id": product["doc_id"], "score": score, "product": product}


def state(*products, flags=(), age=None, excluded=None, **extra):
    st = {"intent": "product_search", "user_text": "a toy", "safety_flags": list(flags), "constraints": ({"child_age_years": age} if age is not None else {}),
          "private_results": [entry(p) for p in products], "live_results": [], "reconciled": [], "steps": [], "revisions": 0}
    if excluded is not None:
        st["steps"] = [{"node": "retriever", "output": {"age_policy": {"excluded_count": excluded}}}]
    st.update(extra)
    return st


def answer_for(*products, **kwargs):
    return answerer(state(*products, **kwargs), Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]


def lines(answer):
    return [l for l in answer["text"].split("\n") if l.startswith("- ")]


# ---- one line per product -------------------------------------------------------------------------------
def test_each_product_is_on_its_own_line_named_by_its_full_title():
    answer = answer_for(PRODUCTS["baby"], PRODUCTS["two"], PRODUCTS["long"])
    rows = lines(answer)
    assert len(rows) == 3
    for line, product in zip(rows, ("baby", "two", "long")):
        assert PRODUCTS[product]["title"] in line
        assert sum(PRODUCTS[o]["title"] in line for o in ("baby", "two", "long")) == 1       # one product per line


def test_a_long_title_is_never_shortened_in_the_text():
    answer = answer_for(PRODUCTS["long"])
    assert PRODUCTS["long"]["title"] in answer["text"]


def test_a_line_has_the_recommended_age_label_and_the_price_or_no_listed_price():
    answer = answer_for(PRODUCTS["two"], PRODUCTS["unknown"], PRODUCTS["baby"])
    by_title = {PRODUCTS[k]["title"]: l for k, l in zip(("two", "unknown", "baby"), lines(answer))}
    assert "recommended age 2 years and up" in by_title["Chunky Wooden toy Puzzle"] and "$12.50" in by_title["Chunky Wooden toy Puzzle"]
    assert "recommended age 6 months and up" in by_title["Soft Rattle Ball toy"]
    assert "recommended age not stated" in by_title["Mystery Plush toy"] and "no listed price" in by_title["Mystery Plush toy"]
    assert "ages " not in answer["text"].replace("recommended age", "")                        # the old label is gone


def test_every_line_is_its_own_sentence_for_the_claim_matching():
    answer = answer_for(PRODUCTS["baby"], PRODUCTS["two"])
    for line in lines(answer):
        assert not any(line in other for other in lines(answer) if other != line)
    assert all(l.rstrip().endswith((".", "!", "?")) for l in lines(answer))


def test_the_header_and_the_ratings_sentence_stay_and_the_budget_sentence_is_unchanged():
    answer = answer_for(PRODUCTS["baby"], PRODUCTS["two"])
    assert answer["text"].split("\n")[0] == "Here are 2 options:"
    assert "The data has no customer ratings, so I cannot compare them by rating." in answer["text"]
    assert answer["missing_info"] == ["rating"]
    over = toy("sp-over", "Pricey Plush toy", 3, price=80.0)
    capped = answerer(state(PRODUCTS["two"], over, constraints={"max_price": 30}), Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]
    assert "1 option was left out because the current price is outside your budget." in capped["text"]


# ---- cautions, recomputed on the kept products -------------------------------------------------------------
def test_a_caution_sits_on_the_line_of_the_product_it_is_about():
    answer = answer_for(PRODUCTS["baby"], PRODUCTS["unknown"], PRODUCTS["small3"], flags=["for_child"])
    by_id = dict(zip(("baby", "unknown", "small3"), lines(answer)))
    assert "Age not stated" in by_id["unknown"] and "check the box" in by_id["unknown"]
    assert "small-parts warning" in by_id["small3"]
    assert "not stated" not in by_id["baby"] and "small-parts" not in by_id["baby"] and "check the box" not in by_id["baby"]


def test_an_age_conflict_is_written_on_its_line():
    answer = answer_for(PRODUCTS["conflict"], flags=["for_child"], age=8)
    assert "disagree" in lines(answer)[0]


def test_the_warning_flags_of_the_shown_rows_are_added_to_the_answer_safety_flags():
    answer = answer_for(PRODUCTS["unknown"], PRODUCTS["small3"], flags=["for_child"])
    flags = answer["safety"]["flags"]
    assert {"for_child", "age_not_stated", "small_parts_warning"} <= set(flags)
    assert "child_age_unknown" not in flags and len(flags) == len(set(flags))


def test_a_request_with_no_child_has_no_cautions_and_no_extra_flags():
    answer = answer_for(PRODUCTS["unknown"], PRODUCTS["small3"], flags=[])
    assert answer["safety"]["flags"] == [] and "check the box" not in answer["text"] and "small-parts" not in answer["text"]


@pytest.mark.parametrize("flags, age", [(["for_child"], 5), (["for_child"], None), (["for_child", "child_under_3"], 2), (["child_under_3"], None)])
def test_the_cautions_in_the_text_are_the_ones_apply_age_policy_gives_for_the_kept_products(flags, age):
    """The retriever keeps the products; the answerer recomputes the cautions with the same function. They agree."""
    products = [PRODUCTS[k] for k in ("baby", "two", "small3", "unknown", "conflict")]
    st = {"user_text": "a toy", "constraints": {"topic": "toy", **({"child_age_years": age} if age is not None else {})}, "intent": "product_search",
          "safety_flags": flags, "messages": [], "plan": {"sources": ["rag"]}}
    path_rag = FakeRagSearch.__new__(FakeRagSearch)
    path_rag.products, path_rag.calls, path_rag.mode = products, 0, None
    result = retriever(st, Dependencies(rag_search=path_rag, web_search=FakeWebSearch()))
    step = {"node": "retriever", "output": result.output}
    full = {**st, **result.updates, "steps": [step], "revisions": 0}
    answer = answerer(full, Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]
    kept = [r["product"] for r in result.updates["private_results"]]
    policy_age = age if age is not None else (2 if "child_under_3" in flags else None)
    again = apply_age_policy(kept, policy_age, True)
    warn_items = [i for i in again.kept if i.assessment.status == "warn"]
    text_lines = dict(zip([r["doc_id"] for r in answer["comparison_table"]], lines(answer)))
    for item, caution in zip(warn_items, again.cautions):
        assert caution in text_lines[item.product["doc_id"]]
    ok_ids = {i.product["doc_id"] for i in again.kept if i.assessment.status == "ok"}
    for doc_id in ok_ids:
        assert "check the box" not in text_lines[doc_id] and "small-parts warning" not in text_lines[doc_id]


# ---- how many products were left out for safety --------------------------------------------------------------
def test_the_count_comes_from_the_retriever_step_in_the_state_steps():
    answer = answer_for(PRODUCTS["baby"], PRODUCTS["two"], excluded=2, flags=["for_child"], age=2)
    assert "2 products were left out for safety reasons (for example the minimum age, a small-parts warning or a high piece count)." in answer["text"]


def test_one_product_is_singular():
    answer = answer_for(PRODUCTS["baby"], excluded=1, flags=["for_child"], age=2)
    assert "1 product was left out for safety reasons" in answer["text"]


@pytest.mark.parametrize("excluded", [0, None, "2", -1, True, 1.5, [], {}])
def test_zero_or_an_odd_count_gives_no_sentence_and_never_raises(excluded):
    answer = answer_for(PRODUCTS["baby"], excluded=excluded)
    assert "left out for safety" not in answer["text"]


def test_no_retriever_step_gives_no_sentence():
    assert "left out for safety" not in answer_for(PRODUCTS["baby"])["text"]
    st = state(PRODUCTS["baby"], steps=[{"node": "guard_in"}, None, "x", {"node": "retriever", "output": None}])
    assert "left out for safety" not in answerer(st, Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]["text"]


def test_when_every_product_was_left_out_the_answer_says_so_and_never_says_no_product_was_found():
    answer = answer_for(excluded=3, flags=["for_child", "child_under_3"], age=2)
    text = answer["text"]
    assert "3 matching products were left out for safety reasons" in text and "none is safe to list" in text
    assert NO_MATCH not in text and "could not find" not in text.lower() and "no product found" not in text.lower()
    assert answer["comparison_table"] == [] and answer["citations"] == []


def test_with_nothing_left_out_and_nothing_found_the_answer_is_still_no_match():
    assert answer_for(excluded=0)["text"] == NO_MATCH and answer_for()["text"] == NO_MATCH


# ---- the spoken summary has no safety claim ------------------------------------------------------------------------
CLAIM_TITLES = ["Acme Non-Toxic Crayons", "Acme BPA-Free Cups", "Acme Phthalate Free Duck", "Acme Lead-Free Blocks", "Acme Hypoallergenic Bear",
                "Acme Flame Retardant Pajamas Bear", "Acme Doll With No Small Parts", "Acme Plush Safe For Toddlers", "Acme Rattle Suitable For Babies"]


@pytest.mark.parametrize("title", CLAIM_TITLES)
def test_a_claim_in_a_title_never_reaches_the_spoken_summary_but_stays_in_the_text(title):
    product = toy("sp-claim", title, 3, features=title + " " + "A toy for play.")
    answer = answer_for(product)
    assert title in answer["text"]                                         # the claim is in the product's own text, so the line may keep it
    assert not any(p.search(answer["spoken_summary"]) for p in CLAIM_PATTERNS), answer["spoken_summary"]
    assert "Acme" in answer["spoken_summary"] and not re.search(r"\s{2,}|\s[,.!?]|[-]\s", answer["spoken_summary"])


def test_the_spoken_summary_of_a_normal_title_is_unchanged():
    answer = answer_for(PRODUCTS["two"])
    assert answer["spoken_summary"] == "I found 1 option. My top pick is Chunky Wooden toy Puzzle, $12.50. Details and sources are on screen."


def test_no_claim_pattern_matches_any_spoken_summary_of_a_whole_table():
    products = [toy(f"sp-c{i}", t, 3, features=t) for i, t in enumerate(CLAIM_TITLES[:3])]
    spoken = answer_for(*products)["spoken_summary"]
    assert not any(p.search(spoken) for p in CLAIM_PATTERNS)


# ---- the line prints the age the policy used (B5 PR-3 review, point 2) --------------------------------------
def line_for(product, **kwargs):
    return lines(answer_for(product, **kwargs))[0]


def test_the_line_shows_the_higher_age_the_policy_used_and_keeps_the_conflict_note():
    conflict = PRODUCTS["conflict"]                                        # spec age 3, "Ages 6 and up" in the text
    answer = answer_for(conflict, flags=["for_child"], age=8)
    line = lines(answer)[0]
    assert "recommended age 6 years and up" in line and "recommended age 3" not in line
    assert "disagree" in line
    assert answer["comparison_table"][0]["min_age_years"] == 3             # the table row keeps the specification value


def test_the_line_age_matches_the_age_the_exclusion_used():
    conflict = PRODUCTS["conflict"]
    result = apply_age_policy([conflict], 4, True)                         # a 4 year old: 6 is the age that excludes it
    assert result.kept == [] and "6" in result.excluded[0].assessment.reasons[0]
    assert "recommended age 6 years and up" in line_for(conflict)                # and the same value is on the line


def test_a_missing_spec_age_with_an_age_in_the_text_prints_the_text_age_and_no_not_stated_caution():
    product = toy("sp-textage", "Garden Plush toy", None, features="Ages 5 and up. A toy for play.")
    answer = answer_for(product, flags=["for_child"])
    line = lines(answer)[0]
    assert "recommended age 5 years and up" in line
    assert "not stated" not in answer["text"] and "not listed" not in line.lower()


def test_when_both_ages_are_missing_the_line_says_not_stated():
    assert "recommended age not stated" in line_for(PRODUCTS["unknown"])


def test_a_repaired_answer_keeps_the_same_line_age():
    conflict, two = PRODUCTS["conflict"], PRODUCTS["two"]
    st = state(conflict, two, flags=["for_child"], age=8)
    answer = answerer(st, Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]
    answer["comparison_table"][1]["doc_id"] = "not-retrieved"              # one row is not from this turn: the repair drops it and rebuilds the text
    answer["comparison_table"][1]["citation_ids"] = ["not-retrieved"]
    repaired = repair_answer(answer, st["private_results"], [], age_plan={"applied": True, "child_age_years": 8, "for_child": True})
    assert len(repaired["comparison_table"]) == 1
    assert "recommended age 6 years and up" in repaired["text"] and "recommended age 3" not in repaired["text"]


# ---- how an age is written (B5 PR-3 review, point 1) ---------------------------------------------------------
@pytest.mark.parametrize("age, written", [
    (0.0833, "1 month"), (0.25, "3 months"), (0.5, "6 months"), (0.583, "7 months"), (0.416667, "5 months"),
    (1, "1 year"), (1.0, "1 year"), (1.5, "1.5 years"), (2.5, "2.5 years"), (1.0833, "13 months"), (3, "3 years"), (7, "7 years"),
])
def test_an_age_is_written_in_months_below_a_year_and_never_as_a_long_decimal(age, written):
    line = line_for(toy("sp-age", "Garden Plush toy", age))
    assert f"recommended age {written} and up" in line
    assert not re.search(r"\d\.\d{2,}", line.split(" and up")[0]), line                 # the age part only, the price has two decimals


def test_an_age_of_zero_and_a_missing_age():
    assert "recommended age 0 months and up" in line_for(toy("sp-zero", "Newborn Plush toy", 0))
    assert "recommended age not stated" in line_for(toy("sp-none", "Garden Plush toy", None))


def test_the_knex_turbo_jet_case_says_7_years_and_keeps_the_conflict_note():
    jet = toy("sp-jet", "K'NEX Turbo Jet Building Set, Ages 7+", 0.583333, features="A building set.", sub="Building Toys")
    line = lines(answer_for(jet, flags=["for_child"], age=9))[0]
    assert "recommended age 7 years and up" in line and "0.58" not in line and "7 months" not in line
    assert "disagree" in line


# ---- the reasons in the left-out sentence, and the spoken summary when everything was left out ----------------
def test_the_left_out_sentence_names_all_three_kinds_of_reason_and_matches_no_claim_pattern():
    for template in (LEFT_OUT_FOR_SAFETY, ALL_LEFT_OUT):
        text = template.format(n=2, s="s", was="were")
        assert "the minimum age" in text and "a small-parts warning" in text and "a high piece count" in text
        assert "for example" in text                                          # the list is examples, not the complete list
        assert not any(p.search(text) for p in CLAIM_PATTERNS), text


ALL_EXCLUDED_SPOKEN = "I left out products that weren't suitable for this child; details are on screen."


def test_when_every_match_was_left_out_the_spoken_summary_is_short_and_has_no_safety_wording():
    answer = answer_for(excluded=3, flags=["for_child", "child_under_3"], age=2)
    spoken = answer["spoken_summary"]
    assert spoken == ALL_EXCLUDED_SPOKEN
    assert spoken != answer["text"] and "small" not in spoken.lower() and "safe" not in spoken.lower() and "non-toxic" not in spoken.lower()
    assert not any(p.search(spoken) for p in CLAIM_PATTERNS), spoken
    assert "3 matching products" in answer["text"]                              # the full sentence stays in the text


def test_the_no_match_spoken_summary_is_unchanged():
    assert answer_for(excluded=0)["spoken_summary"] == NO_MATCH
