"""B1: rag.search over a real FAISS index built from the 18 fixture products.

Uses the deterministic hash embedder from A6, so no model download, network, or key is needed.
The products table is fixtures/products_sample.json written as parquet with the contract columns.
"""
import json
from pathlib import Path

import jsonschema
import pandas as pd
import pytest

from voice_aisle_agent.indexing import build_index as bi
from voice_aisle_agent.mcp_server.contracts import tool_schema
from voice_aisle_agent.mcp_server.server import Backend, execute_tool, fixture_backends
from voice_aisle_agent.mcp_server.tools.rag_search import RagSearch

ROOT = Path(__file__).resolve().parents[2]
PRODUCTS = json.loads((ROOT / "fixtures" / "products_sample.json").read_text())
RESPONSE_SCHEMA = tool_schema("rag.search", "response")

# The acceptance criterion: five test queries, each schema-valid with doc_ids.
FIVE_QUERIES = [
    {"query": "jigsaw puzzle", "top_k": 3},
    {"query": "science kit for a 9 year old", "filters": {"max_price": 30, "child_age_years": 9}},
    {"query": "plush bear for a toddler", "filters": {"child_age_years": 3, "sub_categories": ["Stuffed Animals & Plush Toys"]}},
    {"query": "board game for family night", "filters": {"min_price": 10, "max_price": 25}},
    {"query": "toy car rescue vehicles", "top_k": 1},
]


@pytest.fixture(scope="module")
def rag(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rag")
    products_path = folder / "products.parquet"
    pd.DataFrame(PRODUCTS).to_parquet(products_path, index=False)
    bi.build_index(products_path, folder / "index", bi.HashEmbedder())
    return RagSearch(products_path, folder / "index", bi.HashEmbedder())


def by_id(response):
    return {r["doc_id"]: r["product"] for r in response["results"]}


@pytest.mark.parametrize("request_", FIVE_QUERIES, ids=[q["query"] for q in FIVE_QUERIES])
def test_five_queries_return_schema_valid_results_with_doc_ids(rag, request_):
    response = rag(request_)
    jsonschema.validate(response, RESPONSE_SCHEMA)
    assert response["count"] == len(response["results"]) > 0
    assert len(response["results"]) <= request_.get("top_k", 5)
    for result in response["results"]:
        assert result["doc_id"] == result["product"]["doc_id"]
        assert result["doc_id"].startswith("fx-")
        assert 0.0 <= result["score"] <= 1.0
    scores = [r["score"] for r in response["results"]]
    assert scores == sorted(scores, reverse=True)


def test_price_filter(rag):
    response = rag({"query": "kit", "top_k": 20, "filters": {"min_price": 15, "max_price": 25}})
    prices = [p["price"] for p in by_id(response).values()]
    assert prices and all(15 <= price <= 25 for price in prices)
    assert response["applied_filters"]["min_price"] == 15


def test_age_filter_keeps_unknown_age_by_default(rag):
    response = rag({"query": "game", "top_k": 20, "filters": {"child_age_years": 5}})
    products = by_id(response)
    assert all(p["min_age_years"] is None or p["min_age_years"] <= 5 for p in products.values())
    assert "fx-0004" in products  # card game with unknown age stays (the guardrail decides)
    assert "fx-0001" not in products  # 8+ puzzle is too old


def test_exclude_unknown_age(rag):
    response = rag({"query": "game", "top_k": 20, "filters": {"child_age_years": 5, "exclude_unknown_age": True}})
    assert all(p["min_age_years"] is not None for p in by_id(response).values())


def test_flagged_products_excluded_unless_requested(rag):
    default = by_id(rag({"query": "optics laboratory train", "top_k": 20}))
    assert not {"fx-0017", "fx-0018"} & set(default)
    flagged = by_id(rag({"query": "optics laboratory train", "top_k": 20, "filters": {"include_flagged": True}}))
    assert {"fx-0017", "fx-0018"} <= set(flagged)


def test_sub_category_filter(rag):
    response = rag({"query": "kit", "top_k": 20, "filters": {"sub_categories": ["Puzzles"]}})
    assert {p["sub_category"] for p in by_id(response).values()} == {"Puzzles"}


def test_filters_that_match_nothing_return_an_empty_list(rag):
    response = rag({"query": "puzzle", "filters": {"max_price": 1}})
    assert response["results"] == [] and response["count"] == 0
    jsonschema.validate(response, RESPONSE_SCHEMA)


def test_filter_does_not_shrink_top_k_below_available_matches(rag):
    """Filters run before the vector search, so top_k is filled from the allowed products."""
    response = rag({"query": "plush dragon collector", "top_k": 5, "filters": {"sub_categories": ["Puzzles"]}})
    assert response["count"] == 2  # both puzzles, although neither is near the query


def test_nulls_are_never_filled(rag):
    product = by_id(rag({"query": "card game animal match", "top_k": 20}))["fx-0004"]
    assert product["min_age_years"] is None
    assert product["rating"] is None and product["ingredients"] is None


def test_stale_index_is_refused(tmp_path):
    products_path = tmp_path / "products.parquet"
    pd.DataFrame(PRODUCTS).to_parquet(products_path, index=False)
    bi.build_index(products_path, tmp_path / "index", bi.HashEmbedder())
    pd.DataFrame(PRODUCTS[:-1]).to_parquet(products_path, index=False)
    with pytest.raises(ValueError, match="make index"):
        RagSearch(products_path, tmp_path / "index", bi.HashEmbedder())


def test_through_the_server_the_response_passes_contract_validation(rag, tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    backends = fixture_backends()
    backends["rag.search"] = Backend(rag.source, rag)
    result = execute_tool(backends, "rag.search", FIVE_QUERIES[1])
    assert not result.is_error, result.content[0].text
    assert result.structured_content["results"]
    log = json.loads((tmp_path / "mcp_tool_calls.jsonl").read_text().splitlines()[-1])
    assert log["source"] == "faiss-index" and log["status"] == "ok"


def test_applied_filters_report_the_defaults(rag):
    """The response echoes the filters actually applied, defaults included, not the raw request."""
    plain = rag({"query": "puzzle"})
    assert plain["applied_filters"] == {"exclude_unknown_age": False, "include_flagged": False}
    some = rag({"query": "puzzle", "filters": {"max_price": 20}})
    assert some["applied_filters"] == {"max_price": 20, "exclude_unknown_age": False, "include_flagged": False}
    explicit = rag({"query": "puzzle", "filters": {"include_flagged": True}})
    assert explicit["applied_filters"]["include_flagged"] is True
