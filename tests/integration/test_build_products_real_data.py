"""Checks on the real dataset. Skipped when data/raw has no CSV (run `make data` first).

The numbers come from docs/EDA_SUMMARY.md and were reproduced by notebooks/00_eda_amazon_2020.ipynb.
"""
from pathlib import Path

import pandas as pd
import pytest

from voice_aisle_agent.data import build_products as bp

REPO_ROOT = Path(__file__).resolve().parents[2]


def _raw_csv() -> Path | None:
    """The same file the build reads (build_products.find_raw_csv), or None when there is none."""
    try:
        return bp.find_raw_csv(REPO_ROOT / "data" / "raw")
    except FileNotFoundError:
        return None


RAW_CSV = _raw_csv()
pytestmark = pytest.mark.skipif(RAW_CSV is None, reason="no CSV in data/raw (run make data)")


@pytest.fixture(scope="module")
def products():
    config = bp.load_config(REPO_ROOT / "config" / "slice.yaml")
    return bp.build_products(pd.read_csv(RAW_CSV, low_memory=False), config), config


def test_slice_size_and_sub_categories(products):
    table, config = products
    assert len(table) == 3765
    counts = table["sub_category"].value_counts()
    assert counts["Games & Accessories"] == 645 and counts["Play Vehicles"] == 210
    assert set(counts.index) == set(config["slice"]["sub_categories"])


def test_flags_match_the_eda(products):
    table, _ = products
    assert int((table["price"] > 200).sum()) == 35 and int((table["price"] < 1).sum()) == 1
    # 20, not 16: "from 4 sellers", "from 8 sellers", and a block of shipping text no longer count as prices
    assert int(table["price_missing"].sum()) == 20 and int(table["price_outlier"].sum()) == 36


def test_coverage_matches_the_eda(products):
    table, _ = products
    pct = lambda mask: float(mask.mean()) * 100
    assert pct(table["price"].notna()) == pytest.approx(99.5, abs=0.2)
    assert pct(table["min_age_years"].notna()) == pytest.approx(78.3, abs=0.5)
    assert pct(table["features_text"] != "") == pytest.approx(96.0, abs=1.0)
    assert pct(table["piece_count"].notna()) == pytest.approx(13.2, abs=0.3)  # title only; About Product counts were dropped
    assert pct(table["asin"].notna()) == 100.0


def test_known_age_cases(products):
    table, _ = products
    young = table[table["min_age_years"] <= 2]
    assert len(young) == 594
    assert len(table[table["sub_category"].isin(
        ["Games & Accessories", "Arts & Crafts", "Learning & Education", "Puzzles", "Baby & Toddler Toys", "Building Toys"]
    ) & (table["min_age_years"] <= 2)]) == 260


def test_boilerplate_is_gone_and_nulls_stay_null(products):
    table, _ = products
    # The fixed Amazon sentence is gone. A few sellers write similar words themselves, so match the exact sentence only.
    assert not table["features_text"].str.contains("Make sure this fits by entering your model number", case=False).any()
    assert table["rating"].isna().all() and table["ingredients"].isna().all()


def test_common_words_are_not_brands_on_their_own(products):
    table, _ = products
    for word in ["My", "School", "Green", "First", "Creative", "Power", "Tiny", "Late", "Steve", "Just", "Center", "Click", "Ideal", "Paw"]:
        assert int((table["brand"] == word).sum()) == 0, word


def test_brand_spelling_is_consistent(products):
    table, _ = products
    brands = table["brand"].dropna().unique()
    assert all(b == b.strip() for b in brands)
    lowered = [b.casefold() for b in brands]
    assert len(lowered) == len(set(lowered)), "the same brand appears with two capitalizations"


def test_brand_coverage_is_in_the_expected_range(products):
    table, _ = products
    assert 52 <= float(table["brand"].notna().mean()) * 100 <= 57
