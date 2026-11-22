"""The age and small-parts guardrail (B7). No network; one test reads data/processed/products.parquet if it exists."""
from pathlib import Path

import pytest

from voice_aisle_agent.agent.guardrails import age_safety as ag
from voice_aisle_agent.data import products_io

REPO_ROOT = Path(__file__).resolve().parents[2]
PARQUET = REPO_ROOT / "data" / "processed" / "products.parquet"


def product(title="Acme Toy", min_age=None, features="", doc_id="p-1"):
    return {"doc_id": doc_id, "title": title, "min_age_years": min_age, "features_text": features}


def claim_check(text, products, table=None):
    """unsupported_claims for an answer whose table lists `products` (or the given rows) and whose evidence is `products`."""
    rows = [{"doc_id": p.get("doc_id"), "title": p.get("title")} for p in products] if table is None else table
    return ag.unsupported_claims(text, rows, products)


# ---- effective age, small parts, conflict -------------------------------------------------------

def test_effective_age_is_the_higher_of_the_two_sources():
    assert ag.effective_min_age(product(min_age=3, features="Ages 5 and up")) == 5
    assert ag.effective_min_age(product(min_age=6, features="Ages 3 and up")) == 6


def test_effective_age_uses_the_only_source_or_none():
    assert ag.effective_min_age(product(min_age=4)) == 4
    assert ag.effective_min_age(product(features="Ages 8 and up")) == 8
    assert ag.effective_min_age(product()) is None


def test_nan_specification_age_counts_as_missing():
    assert ag.effective_min_age(product(min_age=float("nan"))) is None


@pytest.mark.parametrize("text", [
    "Warning: small parts.", "CHOKING HAZARD for kids", "Not suitable for children under 3",
    "not for use by children under the age of three", "Not for children under 3 years",
])
def test_small_parts_warning_is_found(text):
    assert ag.has_small_parts_warning(product(features=text))


def test_small_parts_warning_is_absent_in_plain_text():
    assert not ag.has_small_parts_warning(product(title="Plush bear", features="Soft and cuddly. Machine washable."))


def test_age_conflict_text_two_years_above_the_specification():
    assert ag.age_conflict(product(min_age=3, features="Ages 5 and up"))
    assert not ag.age_conflict(product(min_age=3, features="Ages 4 and up"))


def test_age_conflict_baby_specification_against_three_plus_in_text():
    assert ag.age_conflict(product(min_age=0.08, features="Ages 3 and up"))
    assert not ag.age_conflict(product(features="Ages 5 and up"))   # one source only is no conflict


# ---- assess: child age known --------------------------------------------------------------------

def test_two_year_old_with_minimum_age_three_is_excluded():
    result = ag.assess(product(min_age=3), 2)
    assert result.status == "exclude" and "minimum age 3 is above the child's age 2" in result.reasons[0]


def test_two_year_old_with_minimum_age_two_is_ok():
    assert ag.assess(product(min_age=2), 2).status == "ok"


def test_two_year_old_with_unknown_age_is_excluded():
    result = ag.assess(product(), 2)
    assert result.status == "exclude" and "age not stated and the child is under 3" in result.reasons


def test_two_year_old_with_small_parts_warning_is_excluded_even_when_the_age_fits():
    result = ag.assess(product(min_age=1, features="Choking hazard: small parts."), 2)
    assert result.status == "exclude" and "small_parts_warning" in result.flags


def test_five_year_old_with_unknown_age_gets_a_warning_and_a_flag():
    result = ag.assess(product(), 5)
    assert result.status == "warn" and result.flags == ["age_not_stated"]


def test_five_year_old_with_a_small_parts_warning_is_not_excluded():
    assert ag.assess(product(min_age=3, features="Small parts."), 5).status == "ok"


def test_specification_baby_age_with_text_three_plus_is_excluded_for_a_two_year_old_and_flagged():
    result = ag.assess(product(min_age=0.08, features="Ages 3 and up"), 2)
    assert ag.effective_min_age(product(min_age=0.08, features="Ages 3 and up")) == 3
    assert result.status == "exclude" and "age_conflict" in result.flags


# ---- assess: child age unknown ------------------------------------------------------------------

def test_collectible_aged_13_is_excluded_for_a_nine_year_old():
    assert ag.assess(product(min_age=13), 9).status == "exclude"


def test_collectible_aged_13_is_excluded_when_the_request_is_for_a_child_of_unknown_age():
    result = ag.assess(product(min_age=14), None, for_child=True)
    assert result.status == "exclude" and "13+" in result.reasons[0]


def test_collectible_aged_13_is_ok_when_the_request_is_not_for_a_child():
    result = ag.assess(product(min_age=14), None, for_child=False)
    assert result.status == "ok" and result.flags == ["child_age_unknown"]


def test_child_request_without_age_warns_on_unknown_age_and_on_small_parts():
    assert ag.assess(product(), None, for_child=True).flags == ["age_not_stated"]
    result = ag.assess(product(min_age=3, features="Small parts."), None, for_child=True)
    assert result.status == "warn" and result.flags == ["small_parts_warning"]
    assert ag.assess(product(min_age=3), None, for_child=True).status == "ok"


# ---- apply_age_policy ---------------------------------------------------------------------------

def test_apply_age_policy_keeps_order_and_writes_cautions_only_for_warn_rows():
    items = [
        product("Blocks", min_age=3, doc_id="a"),
        product("Mystery Box", doc_id="b"),               # unknown age: warn for a 5-year-old
        product("Chemistry Kit", min_age=12, doc_id="c"),  # excluded
        product("Puzzle", min_age=4, doc_id="d"),
    ]
    result = ag.apply_age_policy(items, 5)
    assert [i.product["doc_id"] for i in result.kept] == ["a", "b", "d"]
    assert [i.product["doc_id"] for i in result.excluded] == ["c"]
    assert result.cautions == ["Age not stated for Mystery Box: check the box before buying."]
    assert result.flags == ["age_not_stated"]


def test_apply_age_policy_small_parts_caution_sentence():
    result = ag.apply_age_policy([product("Beads", min_age=3, features="Small parts.")], None, for_child=True)
    assert result.cautions == ["Beads carries a small-parts warning."]


# ---- unsupported claims and violations ----------------------------------------------------------

def test_unsupported_claims_are_found():
    kit = product("Colorful Kit", features="Colorful kit.", doc_id="kit")
    claims = claim_check("This kit is non-toxic and safe for toddlers. Also BPA-free.", [kit])
    assert sorted(claims) == ["bpa-free", "non-toxic", "safe for toddlers"]


def test_supported_claims_are_not_reported():
    paint = product("Paint Set", features="Made of non-toxic paint in BPA-free plastic.", doc_id="paint")
    assert claim_check("It is non-toxic and BPA-free.", [paint]) == []
    # changed in the per-product fix: two products that each have ONE of the claims no longer support an
    # unattributed sentence (the old test passed because any evidence text counted); see the h tests below
    other = product("Water Cup", features="BPA-free plastic.", doc_id="cup")
    assert claim_check("It is non-toxic and BPA-free.", [paint, other]) == ["non-toxic"]


def test_each_claim_pattern_is_recognized():
    text = ("phthalate-free, lead-free, hypoallergenic, flame retardant, no small parts, "
            "safe for kids, suitable for newborns")
    assert len(ag.unsupported_claims(text, [], [])) == 7


def _answer(rows, text="Here are two options.", flags=None):
    return {"text": text, "comparison_table": [{"doc_id": d} for d in rows], "safety": {"blocked": False, "flags": flags or []}}


def test_violation_for_an_excluded_row_in_the_table():
    assessments = {"a": ag.Assessment("exclude", ["minimum age 12 is above the child's age 5"], [])}
    found = ag.violations(_answer(["a"]), assessments, [])
    assert len(found) == 1 and "excluded by the age policy" in found[0]


def test_violation_for_an_unsupported_claim():
    found = ag.violations(_answer([], text="It is hypoallergenic."), {}, [product("Plush", features="A soft toy.")])
    assert found == ["unsupported claim: hypoallergenic"]


def test_violation_for_a_warn_row_without_its_flag():
    assessments = {"a": ag.Assessment("warn", ["minimum age not stated"], ["age_not_stated"])}
    assert len(ag.violations(_answer(["a"]), assessments, [])) == 1
    assert ag.violations(_answer(["a"], flags=["age_not_stated"]), assessments, []) == []


def test_a_clean_answer_has_no_violations():
    assessments = {"a": ag.Assessment("ok", [], [])}
    evidence = [product("Puzzle", features="A sturdy wooden puzzle.", doc_id="a")]
    assert ag.violations(_answer(["a"], text="A sturdy wooden puzzle."), assessments, evidence) == []


# ---- a claim is checked against the product it is about ------------------------------------------

BLOCKS = {"doc_id": "A", "title": "Wooden Block Set", "features_text": "Sturdy blocks with no small parts."}
BEADS = {"doc_id": "B", "title": "Bead Kit", "features_text": "Hundreds of tiny beads. Small parts."}
PAINT = {"doc_id": "C", "title": "Paint Set", "features_text": "Washable, non-toxic paint."}
CLAY = {"doc_id": "D", "title": "Clay Kit", "features_text": "Soft, non-toxic clay."}
MARKERS = {"doc_id": "E", "title": "Marker Pack", "features_text": "Twelve washable markers."}


def test_a_claim_in_another_products_text_is_flagged():
    # A's text says "no small parts"; the answer says it about B, whose text does not
    assert claim_check("Bead Kit has no small parts.", [BLOCKS, BEADS]) == ["no small parts"]
    answer = {"text": "Bead Kit has no small parts.", "comparison_table": [{"doc_id": "B", "title": "Bead Kit"}],
              "safety": {"flags": []}}
    assert ag.violations(answer, {}, [BLOCKS, BEADS]) == ["unsupported claim: no small parts (not in the retrieved text of B)"]


def test_b_a_claim_in_the_named_products_own_text_is_not_flagged():
    assert claim_check("Wooden Block Set has no small parts.", [BLOCKS, BEADS]) == []


def test_c_a_claim_about_a_product_that_is_not_in_the_evidence_is_flagged():
    ghost = {"doc_id": "X", "title": "Ghost Toy"}
    assert claim_check("Ghost Toy is non-toxic.", [PAINT], table=[ghost]) == ["non-toxic"]
    assert claim_check("Product X is non-toxic.", [PAINT], table=[ghost]) == ["non-toxic"]        # named by doc_id
    assert claim_check("Ghost Toy is non-toxic.", [], table=[ghost]) == ["non-toxic"]            # no evidence at all
    assert claim_check("Ghost Toy is non-toxic.", [PAINT], table=[]) == ["non-toxic"]            # no table row either


@pytest.mark.parametrize("features", [None, "", "   "])
def test_d_a_product_with_no_text_cannot_support_a_claim_and_nothing_crashes(features):
    empty = {"doc_id": "A", "title": "Wooden Block Set", "features_text": features}
    assert claim_check("Wooden Block Set has no small parts.", [empty]) == ["no small parts"]


def test_d_missing_keys_and_none_values_do_not_crash():
    rows = [{"doc_id": "A"}, {"title": "Bead Kit"}, {"doc_id": None, "title": None, "features_text": None}, {}]
    assert ag.unsupported_claims("Bead Kit is non-toxic.", rows, rows) == ["non-toxic"]
    assert ag.unsupported_claims("Bead Kit is non-toxic.", [{"doc_id": "B", "title": None}], [None, {"doc_id": "B"}]) == ["non-toxic"]
    assert ag.unsupported_claims(None, rows, rows) == []
    assert ag.unsupported_claims("It is non-toxic.", None, None) == ["non-toxic"]


def test_e_two_products_each_with_its_own_claim_are_judged_per_product():
    both_right = "Wooden Block Set has no small parts. Paint Set is non-toxic."
    assert claim_check(both_right, [BLOCKS, PAINT]) == []
    one_wrong = "Wooden Block Set has no small parts. Bead Kit is non-toxic."
    assert claim_check(one_wrong, [BLOCKS, BEADS]) == ["non-toxic"]
    swapped = "Wooden Block Set is non-toxic. Paint Set has no small parts."
    assert sorted(claim_check(swapped, [BLOCKS, PAINT])) == ["no small parts", "non-toxic"]


def test_f_the_rows_the_real_callers_pass_work():
    import json
    sample = json.loads((REPO_ROOT / "fixtures" / "products_sample.json").read_text(encoding="utf-8"))
    table = [{"doc_id": p["doc_id"], "title": p["title"], "price": p.get("price"), "min_age_years": p.get("min_age_years"),
              "piece_count": p.get("piece_count"), "price_per_piece": p.get("price_per_piece"), "brand": p.get("brand"),
              "source": "private", "citation_ids": [p["doc_id"]]} for p in sample[:3]]
    assert any(p.get("price") is None or p.get("brand") is None or p.get("min_age_years") is None for p in sample)   # None values occur
    first = sample[0]
    for claim, phrase in (("non-toxic", "is non-toxic"), ("no small parts", "has no small parts")):
        in_text = claim in f"{first['title']} {first['features_text'] or ''}".lower()
        found = ag.unsupported_claims(f"{first['title']} {phrase}.", table, sample)
        assert found == ([] if in_text else [claim])
    answer = {"text": "Here are three options.", "comparison_table": table, "safety": {"flags": []}}
    assert ag.violations(answer, {}, sample) == []


def test_g_a_sentence_without_a_product_follows_the_nearest_sentence_that_names_one():
    text = "Bead Kit is popular. Wooden Block Set is sturdy. It has no small parts."
    assert claim_check(text, [BLOCKS, BEADS]) == []                       # it = Wooden Block Set (A's text has it)
    text = "Wooden Block Set is sturdy. Bead Kit is popular. It has no small parts."
    assert claim_check(text, [BLOCKS, BEADS]) == ["no small parts"]       # it = Bead Kit (B's text does not)
    text = "Wooden Block Set and Bead Kit are popular. They have no small parts."
    assert claim_check(text, [BLOCKS, BEADS]) == ["no small parts"]       # the nearest sentence names both


def test_h_a_plural_word_means_every_product_in_the_table():
    assert claim_check("Both are non-toxic.", [PAINT, CLAY]) == []
    assert claim_check("Both are non-toxic.", [PAINT, MARKERS]) == ["non-toxic"]
    for word in ("Both", "All", "Each", "These", "Every"):
        assert claim_check(f"{word} is non-toxic.", [PAINT, MARKERS]) == ["non-toxic"], word
        assert claim_check(f"{word} is non-toxic.", [PAINT, CLAY]) == [], word
    # a plural word wins over a name in the same sentence: the claim is about the whole table
    assert claim_check("Paint Set is great and both are non-toxic.", [PAINT, MARKERS]) == ["non-toxic"]
    # a plural word is a whole word
    assert claim_check("Bothersome Paint Set is non-toxic.", [PAINT, MARKERS]) == []


def test_i_a_sentence_naming_two_products_needs_the_claim_in_both_texts():
    assert claim_check("Wooden Block Set and Bead Kit have no small parts.", [BLOCKS, BEADS]) == ["no small parts"]
    assert claim_check("Paint Set and Clay Kit are non-toxic.", [PAINT, CLAY, MARKERS]) == []
    assert claim_check("Paint Set and Marker Pack are non-toxic.", [PAINT, CLAY, MARKERS]) == ["non-toxic"]


def test_j_a_claim_before_any_product_is_named_is_judged_against_every_table_product():
    assert claim_check("Everything here is non-toxic. Paint Set is lovely.", [PAINT, CLAY]) == []
    assert claim_check("It is non-toxic. Paint Set is lovely.", [PAINT, MARKERS]) == ["non-toxic"]


def test_a_product_is_named_by_title_in_any_case_or_by_doc_id():
    assert claim_check("the WOODEN block SET has no small parts.", [BLOCKS, BEADS]) == []
    assert claim_check("Product B has no small parts.", [BLOCKS, BEADS]) == ["no small parts"]
    assert claim_check("Product A has no small parts.", [BLOCKS, BEADS]) == []
    assert claim_check("Bead Kit (doc B) has no small parts.", [BLOCKS, BEADS]) == ["no small parts"]


def test_a_period_inside_a_title_does_not_end_the_sentence():
    potato = {"doc_id": "P", "title": "Mr. Potato Head", "features_text": "Non-toxic plastic parts."}
    assert claim_check("Mr. Potato Head is non-toxic.", [potato, BEADS]) == []
    assert claim_check("Mr. Potato Head is non-toxic.", [BEADS, potato]) == []


def test_a_new_line_ends_a_sentence():
    text = "- Paint Set: non-toxic\n- Marker Pack: non-toxic"
    assert claim_check(text, [PAINT, MARKERS]) == ["non-toxic"]


def test_no_table_means_no_product_to_check_against():
    assert claim_check("It is non-toxic.", [PAINT], table=[]) == ["non-toxic"]


def test_a_table_row_without_an_evidence_row_makes_a_shared_claim_unsupported():
    table = [{"doc_id": "C", "title": "Paint Set"}, {"doc_id": "Z", "title": "Mystery Toy"}]
    assert claim_check("Both are non-toxic.", [PAINT], table=table) == ["non-toxic"]


# ---- real data (skipped when the table has not been built) ---------------------------------------

@pytest.mark.skipif(not PARQUET.exists(), reason="data/processed/products.parquet is missing; run make data")
@pytest.mark.parametrize("child_age", [2, 5, 9])
def test_real_products_kept_for_a_child_are_old_enough(child_age):
    records = products_io.product_records(products_io.load_products(PARQUET))
    result = ag.apply_age_policy(records, child_age)
    assert result.kept, "the policy kept nothing"
    for item in result.kept:
        effective = ag.effective_min_age(item.product)
        assert effective is None or effective <= child_age
        if child_age < ag.UNDER_3:
            assert effective is not None and not ag.has_small_parts_warning(item.product)


# ---- negated small-parts phrases ("no small parts" is not a warning) ----------------------------

@pytest.mark.parametrize("text", [
    "No small parts", "non-toxic finish, no small parts", "Made without small parts",
    "Free of small parts", "free from any small parts", "No  small   parts at all",
    "No small parts or choking hazard",
])
def test_a_negated_small_parts_phrase_is_not_a_warning(text):
    assert not ag.has_small_parts_warning(product(features=text))


@pytest.mark.parametrize("text", [
    "small parts", "Contains small parts", "Not for children under 3, small parts",
    "No small parts in the box, but small parts in the accessory pack",
    "Without glue. Small parts: 12 beads",
])
def test_a_small_parts_phrase_that_is_not_negated_is_still_a_warning(text):
    assert ag.has_small_parts_warning(product(features=text))


def test_a_negated_phrase_never_lifts_the_minimum_age_rule():
    negated = "Wooden blocks, no small parts."
    assert ag.assess(product(min_age=3, features=negated), 2).status == "exclude"      # age 3+ for a 2-year-old
    assert ag.assess(product(min_age=None, features=negated), 2).status == "exclude"   # age unknown for a child under 3
    warned = ag.assess(product(min_age=None, features=negated), None, for_child=True)
    assert warned.status == "warn" and warned.flags == ["age_not_stated"]              # the age gap is still reported


def test_a_negated_phrase_does_not_mark_a_product_safe():
    result = ag.assess(product(min_age=3, features="no small parts"), 5)
    assert result.status == "ok" and result.flags == []     # nothing is flagged, but nothing is claimed either
    assert ag.assess(product(min_age=3, features="no small parts"), 2).reasons                # still excluded, with a reason


def test_no_small_parts_stays_a_claim_that_needs_evidence_text():
    assert any(p.search("No small parts") for p in ag.CLAIM_PATTERNS)
    plain = product("Block Set", features="A wooden block set.")
    stated = product("Block Set", features="Sturdy blocks, no small parts.")
    assert claim_check("It has no small parts.", [plain]) == ["no small parts"]
    assert claim_check("It has no small parts.", [stated]) == []


TEGU = {"60fcd8fa4ffe467915a4b384681143cb", "3cc33fc18724422a31f88cf1ba8535a9", "bf97af19abbafe0c4eed966713c22fa5"}


@pytest.mark.skipif(not PARQUET.exists(), reason="data/processed/products.parquet is missing; run make data")
def test_real_data_only_the_three_tegu_negations_stop_matching():
    records = products_io.product_records(products_io.load_products(PARQUET))

    def text(record):
        return f"{record['title'] or ''} {record['features_text'] or ''}"

    before = {r["doc_id"] for r in records if ag.SMALL_PARTS_PATTERN.search(text(r))}   # the raw pattern, no negation
    after = {r["doc_id"] for r in records if ag.has_small_parts_warning(r)}
    assert len(before) == 13 and len(after) == 10
    assert before - after == TEGU and after < before
