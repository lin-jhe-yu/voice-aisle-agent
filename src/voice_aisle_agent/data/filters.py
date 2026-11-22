"""Metadata filters over the products table (issue B8): the one copy that rag.search and other callers use.

The rules come from the `filters` object of docs/contracts/rag_search.schema.json and from
docs/contracts/products_schema.md:

- `price_outlier` and `price_missing` products are excluded unless `include_flagged` is true.
- `max_price` / `min_price` keep products whose price is within the bound (inclusive); a price filter drops
  products without a price.
- `child_age_years` keeps products whose `min_age_years` is at most that age. A product with an unknown age
  stays unless `exclude_unknown_age` is true; the age guardrail (B7) handles the rest.
- `sub_categories` keeps products in one of the listed sub-categories; an empty list filters nothing.

The filters run before the vector search, so a filter never empties a top_k that had matches further down
the ranking (see VectorIndex.search, allowed_doc_ids).

Works on product dicts (as `products_io.product_records` gives them) and on the products DataFrame; the two
always agree (tested). Missing values may be None, NaN, or pandas NA; a missing flag counts as not flagged.
"""
from __future__ import annotations

import math
from typing import Iterable, Mapping

import pandas as pd

FILTER_KEYS = frozenset(
    {"max_price", "min_price", "child_age_years", "exclude_unknown_age", "sub_categories", "include_flagged"}
)
DEFAULTS: dict = {"exclude_unknown_age": False, "include_flagged": False}


def applied_filters(filters: Mapping | None) -> dict:
    """The filters with defaults filled in, as rag.search reports them in `applied_filters`.

    Unknown keys are refused, as the contract allows no other properties.
    """
    filters = dict(filters or {})
    unknown = set(filters) - FILTER_KEYS
    if unknown:
        raise ValueError(f"unknown filter(s): {', '.join(sorted(unknown))}")
    return {**DEFAULTS, **filters}


def _missing(value) -> bool:
    if value is None or value is pd.NA:
        return True
    return isinstance(value, float) and math.isnan(value)


def _flag(value) -> bool:
    """A flag column read as a boolean; a missing flag (None, NaN, NA) counts as not flagged, in both paths."""
    return False if _missing(value) else bool(value)


def passes(product: Mapping, filters: Mapping) -> bool:
    """True if one product passes the filters. `filters` should come from `applied_filters`."""
    f = applied_filters(filters)
    if not f["include_flagged"] and (_flag(product.get("price_outlier")) or _flag(product.get("price_missing"))):
        return False
    price = product.get("price")
    if "max_price" in f and (_missing(price) or price > f["max_price"]):
        return False
    if "min_price" in f and (_missing(price) or price < f["min_price"]):
        return False
    age = product.get("min_age_years")
    if _missing(age):
        if f["exclude_unknown_age"]:
            return False
    elif "child_age_years" in f and age > f["child_age_years"]:
        return False
    if f.get("sub_categories") and product.get("sub_category") not in f["sub_categories"]:
        return False
    return True


def filter_products(products: Iterable[Mapping], filters: Mapping | None) -> list[Mapping]:
    f = applied_filters(filters)
    return [p for p in products if passes(p, f)]


def allowed_doc_ids(products: Iterable[Mapping], filters: Mapping | None) -> list[str]:
    """doc_ids of the products that pass, in input order: what VectorIndex.search takes as allowed_doc_ids."""
    return [p["doc_id"] for p in filter_products(products, filters)]


def filter_frame(frame: pd.DataFrame, filters: Mapping | None) -> pd.DataFrame:
    """The rows of the products DataFrame that pass the filters (same rules as `passes`)."""
    f = applied_filters(filters)
    keep = pd.Series(True, index=frame.index)
    if not f["include_flagged"]:
        flagged = (
            frame["price_outlier"].astype("boolean").fillna(False).astype(bool)
            | frame["price_missing"].astype("boolean").fillna(False).astype(bool)
        )
        keep &= ~flagged
    price = pd.to_numeric(frame["price"], errors="coerce")
    if "max_price" in f:
        keep &= price.notna() & (price <= f["max_price"])
    if "min_price" in f:
        keep &= price.notna() & (price >= f["min_price"])
    age = pd.to_numeric(frame["min_age_years"], errors="coerce")
    if f["exclude_unknown_age"]:
        keep &= age.notna()
    if "child_age_years" in f:
        keep &= age.isna() | (age <= f["child_age_years"])
    if f.get("sub_categories"):
        keep &= frame["sub_category"].isin(f["sub_categories"])
    return frame[keep]


def price_per_piece_coverage(frame: pd.DataFrame) -> dict:
    """How many products have a price per piece, overall and per sub-category (B8 asks for the coverage)."""
    has = frame["price_per_piece"].notna()
    by_sub = (
        has.groupby(frame["sub_category"]).agg(["sum", "count"]).sort_values("sum", ascending=False)
        if "sub_category" in frame
        else pd.DataFrame(columns=["sum", "count"])
    )
    return {
        "products": int(len(frame)),
        "with_price_per_piece": int(has.sum()),
        "share": float(has.mean()) if len(frame) else 0.0,
        "by_sub_category": {
            name: {"with_price_per_piece": int(row["sum"]), "products": int(row["count"])}
            for name, row in by_sub.iterrows()
        },
    }
