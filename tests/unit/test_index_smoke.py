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


# --- Follow-ups from the review of #59 (issue #70) -----------------------------------------------------

class RecordingEmbedder(bi.HashEmbedder):
    """Hash embedder that records every text it embeds and uses a query prefix, like the BGE models."""

    name = "recording"

    def __init__(self):
        super().__init__()
        self.query_prefix = "Q: "
        self.seen: list[str] = []

    def embed(self, texts):
        self.seen.extend(texts)
        return super().embed(texts)


def test_documents_are_embedded_without_the_query_prefix(products_path, tmp_path):
    embedder = RecordingEmbedder()
    manifest = bi.build_index(products_path, tmp_path / "index", embedder)
    assert manifest["query_prefix"] == "Q: "
    assert len(embedder.seen) == len(PRODUCTS)
    assert not any(text.startswith("Q: ") for text in embedder.seen)
    assert not any(bi.BGE_QUERY_PREFIX in text for text in embedder.seen)  # the real BGE prefix either


def test_search_puts_the_query_prefix_on_the_query(products_path, tmp_path):
    embedder = RecordingEmbedder()
    bi.build_index(products_path, tmp_path / "index", embedder)
    index = bi.VectorIndex.load(tmp_path / "index", embedder)
    embedder.seen.clear()
    index.search("plush unicorn", top_k=1)
    assert embedder.seen == ["Q: plush unicorn"]


def _fake_sentence_transformers(monkeypatch):
    """A stand-in for the sentence_transformers package: no torch, no download.

    Its encode returns vectors of length 5 unless normalize_embeddings=True, so a missing normalization shows.
    """
    import sys
    import types

    class FakeModel:
        def __init__(self, name, device=None):
            self.name = name

        def get_embedding_dimension(self):
            return 3

        def encode(self, texts, batch_size=32, normalize_embeddings=False, convert_to_numpy=True,
                   show_progress_bar=False):
            vectors = np.array([[3.0, 4.0, 0.0] for _ in texts], dtype=np.float32)
            return vectors / 5.0 if normalize_embeddings else vectors

    module = types.ModuleType("sentence_transformers")
    module.SentenceTransformer = FakeModel
    monkeypatch.setitem(sys.modules, "sentence_transformers", module)


def test_the_real_embedder_returns_unit_vectors(monkeypatch):
    _fake_sentence_transformers(monkeypatch)
    vectors = bi.SentenceTransformerEmbedder("some/model").embed(["a", "b"])
    assert vectors.dtype == np.float32
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)


def test_the_bge_prefix_goes_with_bge_models_only(monkeypatch):
    _fake_sentence_transformers(monkeypatch)
    assert bi.SentenceTransformerEmbedder("BAAI/bge-small-en-v1.5").query_prefix == bi.BGE_QUERY_PREFIX
    assert bi.SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2").query_prefix == ""


def test_load_refuses_a_different_products_file(built, tmp_path):
    _, index_dir, _ = built
    other = tmp_path / "other.parquet"
    frame = pd.DataFrame(PRODUCTS, columns=["doc_id", "title", "features_text", "sub_category", "price"])
    frame.assign(price=frame["price"].fillna(0) + 1).to_parquet(other, index=False)
    with pytest.raises(ValueError, match="different"):
        bi.VectorIndex.load(index_dir, bi.HashEmbedder(), products_path=other)


def test_load_refuses_swapped_doc_ids_with_the_same_count(built):
    _, index_dir, _ = built
    ids_file = index_dir / bi.IDS_FILE
    ids = json.loads(ids_file.read_text())
    ids[0], ids[1] = ids[1], ids[0]
    ids_file.write_text(json.dumps(ids))
    with pytest.raises(ValueError, match="order"):
        bi.VectorIndex.load(index_dir, bi.HashEmbedder())


def test_load_needs_the_products_file_unless_told_to_skip(built, tmp_path):
    products_path, index_dir, _ = built
    moved = tmp_path / "moved.parquet"
    products_path.rename(moved)
    with pytest.raises(FileNotFoundError):
        bi.VectorIndex.load(index_dir, bi.HashEmbedder())
    assert bi.VectorIndex.load(index_dir, bi.HashEmbedder(), products_path=moved).index.ntotal == len(PRODUCTS)
    assert bi.VectorIndex.load(index_dir, bi.HashEmbedder(), verify_products=False).index.ntotal == len(PRODUCTS)
