"""build_products on a small synthetic CSV (no real data needed)."""
import json
from pathlib import Path

import pandas as pd
import pytest

from voice_aisle_agent.data import build_products as bp

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = bp.load_config(REPO_ROOT / "config" / "slice.yaml")
SPEC_AGE = "ASIN:B000000001|Manufacturerrecommendedage:36months-10years"


def raw_frame(rows):
    columns = ["Uniq Id", "Product Name", "Category", "Selling Price", "About Product", "Product Specification", "Product Url"]
    return pd.DataFrame(rows, columns=columns)


def good_rows():
    boiler = "Make sure this fits by entering your model number. | "
    return [
        ["id-1", "Acme 500-Piece Jigsaw Puzzle", "Toys & Games | Puzzles | Jigsaw Puzzles", "$12.99", boiler + "Thick pieces", SPEC_AGE, "https://www.amazon.com/dp/B000000001"],
        ["id-2", "Acme Science Kit", "Toys & Games | Learning & Education | Science Kits & Toys", "$872.00", "Lab kit", None, "https://www.amazon.com/dp/B000000002"],
        ["id-3", "Acme Wooden Train", "Toys & Games | Play Vehicles | Trains", None, None, "Manufacturerrecommendedage:2yearsandup", "https://www.amazon.com/dp/B000000003"],
        ["id-4", "Acme Costume", "Toys & Games | Dress Up & Pretend Play | Costumes", "$20.00", "Not in the slice", None, "https://www.amazon.com/dp/B000000004"],
        ["id-5", "Acme Kitchen Pan", "Home & Kitchen | Cookware | Pans", "$15.00", "Other top category", None, "https://www.amazon.com/dp/B000000005"],
        ["id-6", "No Category Item", None, "$5.00", "x", None, "https://www.amazon.com/dp/B000000006"],
    ]


def test_slice_keeps_only_configured_sub_categories():
    products = bp.build_products(raw_frame(good_rows()), CONFIG)
    assert list(products["doc_id"]) == ["id-1", "id-2", "id-3"]
    assert set(products["sub_category"]) == {"Puzzles", "Learning & Education", "Play Vehicles"}


def test_columns_follow_the_contract_and_nulls_stay_null():
    products = bp.build_products(raw_frame(good_rows()), CONFIG)
    assert list(products.columns) == bp.CONTRACT_COLUMNS
    assert products["rating"].isna().all() and products["ingredients"].isna().all()


def test_values_flags_and_cleaning():
    p = bp.build_products(raw_frame(good_rows()), CONFIG).set_index("doc_id")
    assert p.loc["id-1", "price"] == 12.99 and p.loc["id-1", "min_age_years"] == 3.0
    assert p.loc["id-1", "piece_count"] == 500 and p.loc["id-1", "price_per_piece"] == 0.03
    assert p.loc["id-1", "features_text"] == "Thick pieces"           # boilerplate removed
    assert p.loc["id-1", "asin"] == "B000000001"
    assert bool(p.loc["id-2", "price_outlier"]) and not bool(p.loc["id-2", "price_missing"])
    assert pd.isna(p.loc["id-2", "min_age_years"])
    assert bool(p.loc["id-3", "price_missing"]) and not bool(p.loc["id-3", "price_outlier"])
    assert p.loc["id-3", "features_text"] == ""                       # no About Product: empty string, never null
    assert p.loc["id-3", "min_age_years"] == 2.0


def test_text_that_is_not_a_price_is_a_missing_price():
    rows = good_rows() + [[
        "id-7", "Acme Plush Bear", "Toys & Games | Stuffed Animals & Plush Toys | Stuffed Animals",
        "from 4 sellers", None, None, "https://www.amazon.com/dp/B000000007",
    ]]
    p = bp.build_products(raw_frame(rows), CONFIG).set_index("doc_id")
    assert pd.isna(p.loc["id-7", "price"])
    assert bool(p.loc["id-7", "price_missing"]) and not bool(p.loc["id-7", "price_outlier"])


def test_piece_count_comes_from_the_title_only():
    rows = [[
        "id-8", "Acme Craft Kit", "Toys & Games | Arts & Crafts | Craft Kits", "$9.00",
        "Includes 12 pieces of track | add the 300 piece puzzle to round out the set", None, "https://www.amazon.com/dp/B000000008",
    ]]
    p = bp.build_products(raw_frame(rows), CONFIG)
    assert p["piece_count"].isna().all() and p["price_per_piece"].isna().all()


def test_every_row_is_kept_even_with_flags():
    products = bp.build_products(raw_frame(good_rows()), CONFIG)
    assert len(products) == 3 and products["price_outlier"].sum() == 1 and products["price_missing"].sum() == 1


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda p: p.__setitem__("doc_id", ["a", "a", "b"]), "not unique"),
        (lambda p: p.__setitem__("rating", [4.5, None, None]), "rating and ingredients"),
        (lambda p: p.__setitem__("min_age_years", [3.0, 30.0, None]), "0 to 18"),
        (lambda p: p.__setitem__("price_missing", [True, True, True]), "price_missing"),
        (lambda p: p.__setitem__("asin", ["bad", None, None]), "asin"),
        (lambda p: p.__setitem__("sub_category", ["Puzzles", "Costumes", "Puzzles"]), "sub_category"),
    ],
)
def test_validation_rejects_broken_tables(mutate, message):
    products = bp.build_products(raw_frame(good_rows()), CONFIG)
    mutate(products)
    with pytest.raises(ValueError, match=message):
        bp.validate_products(products, CONFIG)


def test_quality_report_and_review_sample():
    products = bp.build_products(raw_frame(good_rows()), CONFIG)
    report = bp.quality_report(products, CONFIG)
    assert report["rows"] == 3 and report["flags"] == {"price_outlier": 1, "price_missing": 1}
    assert report["coverage_percent"]["asin"] == 100.0
    assert set(report["always_null_columns"]) == {"rating", "ingredients"}
    sample = bp.review_sample(products, per_sub_category=15, seed=7)
    assert len(sample) == 3 and list(sample.columns)[-1] == "problem"      # fewer rows than 15: all are listed


def test_run_writes_the_three_outputs(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "slice.yaml").write_text((REPO_ROOT / "config" / "slice.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "data" / "raw").mkdir(parents=True)
    raw_frame(good_rows()).to_csv(tmp_path / "data" / "raw" / "sample.csv", index=False)
    report = bp.run(tmp_path)
    out = tmp_path / "data" / "processed"
    assert pd.read_parquet(out / "products.parquet").shape == (3, len(bp.CONTRACT_COLUMNS))
    assert json.loads((out / "quality_report.json").read_text())["rows"] == 3
    assert (out / "manual_review_sample.csv").exists() and report["input_file"] == "sample.csv"


def test_missing_csv_gives_a_helpful_error(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "slice.yaml").write_text((REPO_ROOT / "config" / "slice.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="--download"):
        bp.run(tmp_path)


def test_output_columns_match_the_product_contract_when_it_exists():
    schema_path = REPO_ROOT / "docs" / "contracts" / "product.schema.json"
    if not schema_path.exists():
        pytest.skip("docs/contracts/product.schema.json is not on this branch yet (pull request A3)")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert set(bp.CONTRACT_COLUMNS) == set(schema["properties"])
    assert set(CONFIG["slice"]["sub_categories"]) == set(schema["properties"]["sub_category"]["enum"])
