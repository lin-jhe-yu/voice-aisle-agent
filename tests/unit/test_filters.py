"""Tests for the metadata filters (issue B8). Uses fixtures/products_sample.json and small hand-made rows."""
import json
import math
from pathlib import Path

import pandas as pd
import pytest

from voice_aisle_agent.data import filters as fl

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = json.loads((ROOT / "fixtures" / "products_sample.json").read_text())


def product(**kw):
    base = {"doc_id": "d", "price": 10.0, "min_age_years": 5.0, "sub_category": "Puzzles",
            "price_outlier": False, "price_missing": False, "price_per_piece": None}
    return {**base, **kw}


def test_defaults_are_filled_and_unknown_keys_refused():
    assert fl.applied_filters(None) == {"exclude_unknown_age": False, "include_flagged": False}
    assert fl.applied_filters({"max_price": 20})["max_price"] == 20
    assert fl.applied_filters({"include_flagged": True})["include_flagged"] is True
    with pytest.raises(ValueError, match="max_age"):
        fl.applied_filters({"max_age": 5})


def test_flagged_products_are_excluded_by_default():
    assert not fl.passes(product(price_outlier=True), {})
    assert not fl.passes(product(price=None, price_missing=True), {})
    assert fl.passes(product(price_outlier=True), {"include_flagged": True})


@pytest.mark.parametrize("price,filters,expected", [
    (20.0, {"max_price": 20}, True),        # the bound is inclusive
    (20.01, {"max_price": 20}, False),
    (10.0, {"min_price": 10}, True),
    (9.99, {"min_price": 10}, False),
    (15.0, {"min_price": 10, "max_price": 20}, True),
    (15.0, {"min_price": 20, "max_price": 10}, False),   # an empty range keeps nothing
])
def test_price_bounds(price, filters, expected):
    assert fl.passes(product(price=price), filters) is expected


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NA])
def test_a_price_filter_drops_missing_prices_even_when_flagged_rows_are_included(missing):
    row = product(price=missing, price_missing=True)
    assert fl.passes(row, {"include_flagged": True})
    assert not fl.passes(row, {"include_flagged": True, "max_price": 100})
    assert not fl.passes(row, {"include_flagged": True, "min_price": 0})


@pytest.mark.parametrize("age,filters,expected", [
    (5.0, {"child_age_years": 5}, True),
    (5.5, {"child_age_years": 5}, False),
    (0.25, {"child_age_years": 1}, True),
    (None, {"child_age_years": 2}, True),                           # unknown age stays by default
    (None, {"child_age_years": 2, "exclude_unknown_age": True}, False),
    (float("nan"), {"exclude_unknown_age": True}, False),
    (13.0, {}, True),                                               # no age filter, no age rule
])
def test_age(age, filters, expected):
    assert fl.passes(product(min_age_years=age), filters) is expected


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NA])
def test_a_missing_flag_counts_as_not_flagged_in_both_paths(missing):
    rows = [product(doc_id="a", price_outlier=missing), product(doc_id="b", price_missing=missing),
            product(doc_id="c", price_outlier=True)]
    assert fl.allowed_doc_ids(rows, {}) == ["a", "b"]
    assert list(fl.filter_frame(pd.DataFrame(rows), {})["doc_id"]) == ["a", "b"]


def test_sub_categories():
    assert fl.passes(product(), {"sub_categories": ["Puzzles", "Building Toys"]})
    assert not fl.passes(product(), {"sub_categories": ["Building Toys"]})
    assert fl.passes(product(), {"sub_categories": []})              # an empty list filters nothing


def test_allowed_doc_ids_keep_input_order():
    rows = [product(doc_id="a", price=5), product(doc_id="b", price=50), product(doc_id="c", price=8)]
    assert fl.allowed_doc_ids(rows, {"max_price": 10}) == ["a", "c"]
    assert fl.allowed_doc_ids(rows, {"max_price": 1}) == []


FILTER_CASES = [
    {},
    {"include_flagged": True},
    {"max_price": 20},
    {"min_price": 10, "max_price": 30},
    {"child_age_years": 3},
    {"child_age_years": 3, "exclude_unknown_age": True},
    {"sub_categories": ["Puzzles", "Stuffed Animals & Plush Toys"]},
    {"max_price": 25, "child_age_years": 9, "sub_categories": ["Learning & Education"], "include_flagged": True},
]


@pytest.mark.parametrize("filters", FILTER_CASES)
def test_dicts_and_dataframe_agree_on_the_fixture(filters):
    frame = pd.DataFrame(FIXTURE)
    from_dicts = fl.allowed_doc_ids(FIXTURE, filters)
    from_frame = list(fl.filter_frame(frame, filters)["doc_id"])
    assert from_dicts == from_frame


def test_the_fixture_covers_the_interesting_rows():
    # Guards the agreement test: it means little if the fixture has no flagged or unknown-age rows.
    assert any(p.get("price_outlier") or p.get("price_missing") for p in FIXTURE)
    assert any(p.get("min_age_years") is None for p in FIXTURE)


def test_price_per_piece_coverage():
    frame = pd.DataFrame([
        product(doc_id="a", price_per_piece=0.01, sub_category="Puzzles"),
        product(doc_id="b", price_per_piece=None, sub_category="Puzzles"),
        product(doc_id="c", price_per_piece=None, sub_category="Building Toys"),
        product(doc_id="d", price_per_piece=float("nan"), sub_category="Building Toys"),
    ])
    report = fl.price_per_piece_coverage(frame)
    assert report["products"] == 4 and report["with_price_per_piece"] == 1
    assert math.isclose(report["share"], 0.25)
    assert report["by_sub_category"]["Puzzles"] == {"with_price_per_piece": 1, "products": 2}
    assert report["by_sub_category"]["Building Toys"] == {"with_price_per_piece": 0, "products": 2}
