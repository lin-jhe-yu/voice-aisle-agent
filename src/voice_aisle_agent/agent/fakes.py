"""Fake tools that follow the tool contracts, for development and tests (no network, no index).

FakeRagSearch searches the invented products in fixtures/products_sample.json with the same filters and the same
top_k bounds as the real rag.search (docs/contracts/rag_search.schema.json); applied_filters echoes what was applied. FakeWebSearch returns the canned live results in
fixtures/web_search_response.json. They are replaced by the MCP tools in issues B1 and B2.

Both take `mode` (default None, the normal behavior): empty results, a reply without `results`, `results` null or not a list,
or a raised FakeToolError; the web fake also nulls the price and/or availability. See tests/unit/test_fake_failure_modes.py.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"


class FakeToolError(RuntimeError):
    """What a tool call raises when the server answers with an error result: the stand-in for McpToolError (the MCP
    client of issue A7). Nodes catch Exception, so either one is recorded as a failed tool call."""


SHARED_MODES = ("empty", "no_results_key", "results_null", "results_not_a_list", "raises")
WEB_ONLY_MODES = ("null_price", "null_availability", "null_price_and_availability")


def _break_reply(reply: dict, mode: str | None) -> dict:
    """The reply with one contract breach, for the failure modes shared by both tools."""
    if mode == "empty":
        return {**reply, "results": [], **({"count": 0} if "count" in reply else {})}
    if mode == "no_results_key":
        return {k: v for k, v in reply.items() if k != "results"}
    if mode == "results_null":
        return {**reply, "results": None}
    if mode == "results_not_a_list":
        return {**reply, "results": {"unexpected": "an object"}}
    return reply


def _tokens(text: str) -> set[str]:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split() if len(w) > 1}


# The filters of docs/contracts/rag_search.schema.json with their defaults, and the bounds of top_k
FILTER_DEFAULTS = {"max_price": None, "min_price": None, "child_age_years": None, "exclude_unknown_age": False,
                   "sub_categories": None, "include_flagged": False}
TOP_K_MIN, TOP_K_MAX, TOP_K_DEFAULT = 1, 20, 5


class FakeRagSearch:
    def __init__(self, products_path: str | Path = FIXTURES / "products_sample.json", mode: str | None = None):
        if mode is not None and mode not in SHARED_MODES:
            raise ValueError(f"unknown mode {mode!r}; use one of {SHARED_MODES}")
        self.products = json.loads(Path(products_path).read_text(encoding="utf-8"))
        self.mode = mode          # None: behave like the real tool; else break the reply in one way (SHARED_MODES)
        self.calls = 0

    def __call__(self, request: dict) -> dict:
        self.calls += 1
        if self.mode == "raises":
            raise FakeToolError("rag.search returned an error")
        filters = {key: (request.get("filters") or {}).get(key, default) for key, default in FILTER_DEFAULTS.items()}
        top_k = max(TOP_K_MIN, min(TOP_K_MAX, int(request.get("top_k", TOP_K_DEFAULT))))
        query = _tokens(request["query"])
        price_filter = filters["max_price"] is not None or filters["min_price"] is not None
        results = []
        for product in self.products:
            if not filters["include_flagged"] and (product["price_outlier"] or product["price_missing"]):
                continue
            price = product["price"]
            if price_filter and price is None:      # no price: it cannot be shown to meet a price filter
                continue
            if filters["max_price"] is not None and price > filters["max_price"]:
                continue
            if filters["min_price"] is not None and price < filters["min_price"]:
                continue
            age = product["min_age_years"]
            if filters["child_age_years"] is not None and age is not None and age > filters["child_age_years"]:
                continue
            if filters["exclude_unknown_age"] and age is None:
                continue
            if filters["sub_categories"] and product["sub_category"] not in filters["sub_categories"]:
                continue
            haystack = _tokens(" ".join([product["title"], product["category_path"], product["features_text"]]))
            score = len(query & haystack) / len(query) if query else 0.0
            if score > 0:
                results.append({"doc_id": product["doc_id"], "score": round(min(score, 1.0), 2), "product": product})
        results.sort(key=lambda r: (-r["score"], r["doc_id"]))
        results = results[:top_k]
        reply = {"request_id": f"req-rag-{self.calls:04d}", "results": results, "applied_filters": filters,
                 "count": len(results), "latency_ms": 1}
        return _break_reply(reply, self.mode)


class FakeWebSearch:
    def __init__(self, path: str | Path = FIXTURES / "web_search_response.json", mode: str | None = None):
        if mode is not None and mode not in SHARED_MODES + WEB_ONLY_MODES:
            raise ValueError(f"unknown mode {mode!r}; use one of {SHARED_MODES + WEB_ONLY_MODES}")
        self.canned = json.loads(Path(path).read_text(encoding="utf-8"))["response"]
        self.mode = mode          # None: the canned reply; else break it in one way, or null the price and availability
        self.calls = 0

    def __call__(self, request: dict) -> dict:
        self.calls += 1
        if self.mode == "raises":
            raise FakeToolError("web.search returned an error")
        reply = {**self.canned, "request_id": f"req-web-{self.calls:04d}"}
        nulled = {"null_price": ("price",), "null_availability": ("availability",),
                  "null_price_and_availability": ("price", "availability")}.get(self.mode, ())
        if nulled:
            reply["results"] = [{**r, **{key: None for key in nulled}} for r in reply["results"]]
        return _break_reply(reply, self.mode)
