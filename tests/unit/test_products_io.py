"""Missing values come out of products.parquet as real nulls (no network, no real data needed)."""
import json
from pathlib import Path

import pandas as pd
import pytest

from voice_aisle_agent.data import build_products as bp
from voice_aisle_agent.data import products_io

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = bp.load_config(REPO_ROOT / "config" / "slice.yaml")


def raw_frame():
    columns = ["Uniq Id", "Product Name", "Category", "Selling Price", "About Product", "Product Specification", "Product Url"]
    rows = [
        ["id-1", "Acme 500-Piece Jigsaw Puzzle", "Toys & Games | Puzzles | Jigsaw Puzzles", "$12.99", "Thick pieces", "Manufacturerrecommendedage:36months-10years", "https://www.amazon.com/dp/B000000001"],
        ["id-2", "Acme Wooden Train", "Toys & Games | Play Vehicles | Trains", "from 4 sellers", None, None, "https://www.amazon.com/dp/B000000002"],
    ]
    return pd.DataFrame(rows, columns=columns)


@pytest.fixture
def parquet_path(tmp_path):
    products = bp.build_products(raw_frame(), CONFIG)
    path = tmp_path / "products.parquet"
    products.to_parquet(path, index=False)
    return path


def test_pandas_alone_gives_nan_which_is_why_this_module_exists(parquet_path):
    plain = pd.read_parquet(parquet_path)
    assert plain.loc[1, "price"] != plain.loc[1, "price"]  # NaN is not equal to itself


def test_load_products_gives_none_for_every_missing_value(parquet_path):
    products = products_io.load_products(parquet_path)
    second = products.iloc[1]
    assert second["price"] is None and second["min_age_years"] is None and second["piece_count"] is None
    assert second["brand"] is None and second["rating"] is None and second["ingredients"] is None


def test_records_are_json_safe_python_values(parquet_path):
    records = products_io.product_records(products_io.load_products(parquet_path))
    json.dumps(records, allow_nan=False)  # raises on NaN or numpy types
    first, second = records
    assert first["piece_count"] == 500 and type(first["piece_count"]) is int
    assert first["price"] == 12.99 and type(first["price"]) is float
    assert first["price_outlier"] is False and second["price_missing"] is True
    assert second["features_text"] == ""   # empty string, never null


def test_records_from_a_plain_pandas_frame_also_get_real_nulls(parquet_path):
    records = products_io.product_records(pd.read_parquet(parquet_path))   # NaN and <NA> go in, None comes out
    json.dumps(records, allow_nan=False)
    assert records[1]["price"] is None and records[1]["piece_count"] is None and records[1]["min_age_years"] is None


def test_records_match_the_product_contract_when_it_exists(parquet_path):
    schema_path = REPO_ROOT / "docs" / "contracts" / "product.schema.json"
    jsonschema = pytest.importorskip("jsonschema")
    if not schema_path.exists():
        pytest.skip("docs/contracts/product.schema.json is not on this branch")
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    for record in products_io.product_records(products_io.load_products(parquet_path)):
        jsonschema.validate(record, schema)
