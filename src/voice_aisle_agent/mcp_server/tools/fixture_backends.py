"""Fixture backends for both tools, used when MCP_BACKEND=fixtures (tests, demos without data or keys).

They read only the invented products in fixtures/ and never touch the network. rag.search applies the
same filters as the real tool and ranks by word overlap, so the agent can be developed against
realistic behaviour; web.search replays fixtures/web_search_response.json.
"""
from __future__ import annotations

import json
import re
import uuid
from functools import lru_cache
from pathlib import Path

from ..contracts import REPO_ROOT

FIXTURES = REPO_ROOT / "fixtures"
_WORD = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=1)
def _products() -> list[dict]:
    return json.loads((FIXTURES / "products_sample.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _web_fixture() -> dict:
    return json.loads((FIXTURES / "web_search_response.json").read_text(encoding="utf-8"))


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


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


def rag_search(request: dict) -> dict:
    filters = applied_rag_filters(request.get("filters"))
    query = _words(request["query"])
    scored = []
    for product in _products():
        if not passes_filters(product, filters):
            continue
        text = _words(product["title"] + " " + product.get("features_text", ""))
        overlap = len(query & text) / len(query) if query else 0.0
        scored.append((round(overlap, 4), product))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["doc_id"]))
    results = [
        {"doc_id": p["doc_id"], "score": score, "product": p}
        for score, p in scored[: request.get("top_k", 5)]
    ]
    return {
        "request_id": f"req-rag-{uuid.uuid4().hex[:12]}",
        "results": results,
        "applied_filters": filters,
        "count": len(results),
        "latency_ms": 0,
    }


def web_search(request: dict) -> dict:
    results = _web_fixture()["response"]["results"]
    domains = request.get("domains")
    if domains:
        results = [r for r in results if r["source_domain"] in domains]
    return {
        "request_id": f"req-web-{uuid.uuid4().hex[:12]}",
        "provider": "fixtures",
        "cached": False,
        "results": results[: request.get("max_results", 5)],
        "latency_ms": 0,
    }
