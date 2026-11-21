"""Smoke tests for the vector index build (issue A6).

They use the deterministic hash embedder and a tiny products table, so they need no model download,
no network, and no API key.
"""
import json

import numpy as np
import pandas as pd
import pytest

from voice_aisle_agent.indexing import build_index as bi

PRODUCTS = [
    ("a1", "Wooden Jigsaw Puzzle Farm Animals", "Chunky wooden puzzle for toddlers", "Puzzles", 9.99),
    ("a2", "Plush Unicorn Stuffed Animal", "Soft plush unicorn, a cuddly gift", "Stuffed Animals & Plush Toys", 14.5),
    ("a3", "Science Experiment Kit", "Twenty chemistry experiments for kids", "Learning & Education", 24.0),
    ("a4", "Family Board Game Night Edition", None, "Games & Accessories", 19.99),
    ("a5", "Fire Truck Building Set", "Build a fire truck with bricks", "Building Toys", None),
]


@pytest.fixture
def products_path(tmp_path):
    frame = pd.DataFrame(PRODUCTS, columns=["doc_id", "title", "features_text", "sub_category", "price"])
    path = tmp_path / "products.parquet"
    frame.to_parquet(path, index=False)
    return path


@pytest.fixture
def built(products_path, tmp_path):
    index_dir = tmp_path / "index"
    manifest = bi.build_index(products_path, index_dir, bi.HashEmbedder())
    return products_path, index_dir, manifest


def test_document_text_uses_title_alone_without_features():
    assert bi.document_text("Puzzle", None) == "Puzzle"
    assert bi.document_text("Puzzle", "  ") == "Puzzle"
    assert bi.document_text(" Puzzle ", "24 pieces") == "Puzzle\n\n24 pieces"


def test_build_writes_one_collection_with_every_row(built):
    _, index_dir, manifest = built
    assert {p.name for p in index_dir.iterdir()} == {bi.INDEX_FILE, bi.IDS_FILE, bi.MANIFEST_FILE}
    assert manifest["count"] == len(PRODUCTS)
    assert manifest["model"] == bi.HASH_MODEL
    assert manifest["title_only_documents"] == 1
    doc_ids = json.loads((index_dir / bi.IDS_FILE).read_text())
    assert doc_ids == [p[0] for p in PRODUCTS]


def test_search_returns_doc_ids_with_scores_in_unit_range(built):
    _, index_dir, _ = built
    index = bi.VectorIndex.load(index_dir, bi.HashEmbedder())
    hits = index.search("plush unicorn", top_k=3)
    assert len(hits) == 3
    assert hits[0].doc_id == "a2"
    assert all(0.0 <= h.score <= 1.0 for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_allowed_doc_ids_restrict_the_search(built):
    _, index_dir, _ = built
    index = bi.VectorIndex.load(index_dir, bi.HashEmbedder())
    hits = index.search("plush unicorn", top_k=5, allowed_doc_ids=["a1", "a3", "missing"])
    assert {h.doc_id for h in hits} == {"a1", "a3"}
    assert index.search("plush unicorn", allowed_doc_ids=["missing"]) == []


def test_top_k_larger_than_the_collection_is_capped(built):
    _, index_dir, _ = built
    index = bi.VectorIndex.load(index_dir, bi.HashEmbedder())
    assert len(index.search("toy", top_k=20)) == len(PRODUCTS)


def test_loading_with_another_model_is_refused(built):
    _, index_dir, _ = built
    with pytest.raises(ValueError, match="rebuild"):
        bi.VectorIndex.load(index_dir, bi.HashEmbedder(dimension=32))


def test_duplicate_doc_ids_are_refused(tmp_path):
    frame = pd.DataFrame(
        [("x", "A", None), ("x", "B", None)], columns=["doc_id", "title", "features_text"]
    )
    path = tmp_path / "products.parquet"
    frame.to_parquet(path, index=False)
    with pytest.raises(ValueError, match="doc_id"):
        bi.build_index(path, tmp_path / "index", bi.HashEmbedder())


def test_run_queries_reports_titles_and_expected_category(built):
    products_path, index_dir, _ = built
    index = bi.VectorIndex.load(index_dir, bi.HashEmbedder())
    report = bi.run_queries(index, products_path, [("wooden jigsaw puzzle", "Puzzles")], top_k=2)
    assert report[0]["hits"][0]["doc_id"] == "a1"
    assert report[0]["in_expected"] >= 1
    assert report[0]["hits"][0]["title"].startswith("Wooden")


def test_hash_embedder_vectors_are_normalized():
    vectors = bi.HashEmbedder().embed(["a b c", "", "puzzle"])
    norms = np.linalg.norm(vectors, axis=1)
    assert np.allclose(norms[[0, 2]], 1.0)
    assert norms[1] == 0.0


def test_default_model_is_bge_small(monkeypatch):
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    assert bi.model_name_from_env() == "BAAI/bge-small-en-v1.5"
    monkeypatch.setenv("EMBEDDING_MODEL", "hash")
    assert bi.model_name_from_env() == "hash"
