"""Read products.parquet and hand it to the rest of the system with real nulls.

A parquet file read with pandas returns missing values as NaN (floats) or <NA> (integers). The contract in
docs/contracts/products_schema.md says null, and JSON has no NaN, so code that returns products (for example
rag.search) must convert them. Use these two functions instead of doing it by hand.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_PATH = Path("data") / "processed" / "products.parquet"


def load_products(path: str | Path = DEFAULT_PATH) -> pd.DataFrame:
    """The products table with object columns, Python values, and None wherever a value is missing."""
    frame = pd.read_parquet(path)
    return frame.astype(object).where(frame.notna(), None)


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if value is pd.NA:
        return None
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):  # numpy scalar -> Python scalar
        value = value.item()
    return value


def product_records(frame: pd.DataFrame) -> list[dict]:
    """One dict per product, JSON-safe: missing values are None, numbers are plain int and float."""
    return [{key: _clean(value) for key, value in row.items()} for row in frame.to_dict("records")]
