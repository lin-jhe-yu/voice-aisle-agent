"""Metadata filters of rag.search, shared by the real backend (B1) and the fixture backend (A7).

The filters run on the products table before the vector search, and only the surviving doc_ids are
searched, so a filter never empties a top_k that had matches further down the ranking.
Rules come from docs/contracts/rag_search.schema.json and products_schema.md:
- price_outlier and price_missing products are excluded unless include_flagged is true;
- a price filter drops products without a price;
- child_age_years keeps products whose min_age_years <= the age; unknown age stays unless
  exclude_unknown_age is true (the age guardrail, B7, handles the rest).
"""
from __future__ import annotations


def applied_rag_filters(filters: dict | None) -> dict:
    """The request filters with defaults filled in (the `applied_filters` field of the response)."""
    applied = {"exclude_unknown_age": False, "include_flagged": False}
    applied.update(filters or {})
    return applied


def passes_filters(product: dict, f: dict) -> bool:
    """Metadata filters of rag.search, shared by the fixture and the real backend."""
    if not f["include_flagged"] and (product.get("price_outlier") or product.get("price_missing")):
        return False
    price = product.get("price")
    if "max_price" in f and (price is None or price > f["max_price"]):
        return False
    if "min_price" in f and (price is None or price < f["min_price"]):
        return False
    age = product.get("min_age_years")
    if age is None:
        if f["exclude_unknown_age"]:
            return False
    elif "child_age_years" in f and age > f["child_age_years"]:
        return False
    if f.get("sub_categories") and product.get("sub_category") not in f["sub_categories"]:
        return False
    return True
