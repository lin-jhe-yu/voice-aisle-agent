"""Build the vector index over products.parquet (issue A6), and load and search it.

    python -m voice_aisle_agent.indexing.build_index                  # build index/ from data/processed/products.parquet
    python -m voice_aisle_agent.indexing.build_index --test-queries   # build, then run the five test queries
    python -m voice_aisle_agent.indexing.build_index --query "science kit for a 9 year old" --no-build

Inputs: data/processed/products.parquet (from `make data`).
Outputs, all under INDEX_DIR (default index/, not committed):
    products.faiss   one FAISS IndexFlatIP collection: exact inner-product search over normalized vectors
    doc_ids.json     the doc_id (the dataset's Uniq Id) of each vector, in vector order
    manifest.json    model, dimension, row count, document recipe, query prefix, input checksum, build time

What is embedded: the title, then a blank line, then the features text (About Product, cleaned).
A product with no features text is embedded on its title alone. Every row of the slice is indexed, flagged
rows too: the price_outlier and price_missing filters belong to the caller (rag.search), not to the index.

The embedding model comes from EMBEDDING_MODEL, or BAAI/bge-small-en-v1.5 when that is empty
(docs/decisions/003-embedding-model.md). On macOS, anything that imports faiss and torch in one process (this builder, a direct VectorIndex search, the
MCP server) needs OMP_NUM_THREADS=1: faiss, torch, and scikit-learn each ship their own OpenMP runtime, and two
in one process crash with a segmentation fault. scripts/build_index.sh sets it.
The model name "hash" selects a small deterministic embedder that
needs no download; tests use it, and it is useless for real retrieval.

Scores: vectors are L2-normalized, so the inner product is the cosine similarity in [-1, 1]. `search`
returns (cosine + 1) / 2, a score in [0, 1] as docs/contracts/rag_search.schema.json asks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, Sequence

import faiss
import numpy as np

from voice_aisle_agent.data.products_io import DEFAULT_PATH as DEFAULT_PRODUCTS_PATH
from voice_aisle_agent.data.products_io import load_products

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
HASH_MODEL = "hash"
# BGE v1.5 models expect this prefix on short retrieval queries, not on documents (decision 003).
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
INDEX_FILE = "products.faiss"
IDS_FILE = "doc_ids.json"
MANIFEST_FILE = "manifest.json"
DOCUMENT_RECIPE = "title + blank line + features_text (title alone when features_text is null)"

# Five test queries for the build note and the smoke check. Each names the sub-category a sensible
# top result is expected to come from; this is a sanity check, not the retrieval evaluation (B9).
TEST_QUERIES: list[tuple[str, str]] = [
    ("science experiment kit for a 9 year old", "Learning & Education"),
    ("wooden jigsaw puzzle for a toddler", "Puzzles"),
    ("soft plush unicorn as a gift", "Stuffed Animals & Plush Toys"),
    ("family board game for game night", "Games & Accessories"),
    ("LEGO set with a fire truck", "Building Toys"),
]


class Embedder(Protocol):
    name: str
    dimension: int
    query_prefix: str

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        """Return one L2-normalized float32 row per text."""
        ...


def _normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


class HashEmbedder:
    """Deterministic bag-of-words hashing embedder for tests and offline smoke runs. Not for real retrieval."""

    name = HASH_MODEL
    query_prefix = ""

    def __init__(self, dimension: int = 64):
        self.dimension = dimension

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in text.lower().split():
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                out[row, int.from_bytes(digest[:4], "little") % self.dimension] += 1.0
        return _normalize(out)


class SentenceTransformerEmbedder:
    """A sentence-transformers model on CPU. The model is downloaded from Hugging Face on first use."""

    def __init__(self, name: str, batch_size: int = 64):
        from sentence_transformers import SentenceTransformer  # imported here so tests need no model

        self.name = name
        self.batch_size = batch_size
        self.model = SentenceTransformer(name, device="cpu")
        get_dimension = getattr(self.model, "get_embedding_dimension", None) or self.model.get_sentence_embedding_dimension
        self.dimension = int(get_dimension())
        self.query_prefix = BGE_QUERY_PREFIX if "bge" in name.lower() else ""

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        vectors = self.model.encode(
            list(texts),
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=len(texts) > 500,
        )
        return np.asarray(vectors, dtype=np.float32)  # already L2-normalized by normalize_embeddings=True


def model_name_from_env() -> str:
    return os.environ.get("EMBEDDING_MODEL", "").strip() or DEFAULT_MODEL


def get_embedder(name: str | None = None) -> Embedder:
    name = name or model_name_from_env()
    if name == HASH_MODEL:
        return HashEmbedder()
    return SentenceTransformerEmbedder(name)


def index_dir_from_env() -> Path:
    return Path(os.environ.get("INDEX_DIR", "").strip() or "index")


def document_text(title: str | None, features_text: str | None) -> str:
    title = (title or "").strip()
    features = (features_text or "").strip()
    return f"{title}\n\n{features}" if features else title


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_index(
    products_path: str | Path = DEFAULT_PRODUCTS_PATH,
    index_dir: str | Path | None = None,
    embedder: Embedder | None = None,
) -> dict:
    """Embed every product and write one collection to index_dir. Returns the manifest."""
    products_path = Path(products_path)
    index_dir = Path(index_dir) if index_dir is not None else index_dir_from_env()
    embedder = embedder or get_embedder()

    frame = load_products(products_path)
    if frame["doc_id"].duplicated().any():
        raise ValueError("doc_id is not unique in the products table; citations would be ambiguous")
    texts = [document_text(t, f) for t, f in zip(frame["title"], frame["features_text"])]

    started = time.perf_counter()
    vectors = embedder.embed(texts)
    seconds = time.perf_counter() - started
    if vectors.shape != (len(texts), embedder.dimension):
        raise ValueError(f"embedder returned shape {vectors.shape}, expected {(len(texts), embedder.dimension)}")

    index = faiss.IndexFlatIP(embedder.dimension)
    index.add(vectors)

    index_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_dir / INDEX_FILE))
    (index_dir / IDS_FILE).write_text(json.dumps(list(frame["doc_id"])), encoding="utf-8")
    manifest = {
        "model": embedder.name,
        "dimension": embedder.dimension,
        "count": int(index.ntotal),
        "metric": "inner product on L2-normalized vectors (cosine)",
        "score": "(cosine + 1) / 2, in [0, 1]",
        "document_recipe": DOCUMENT_RECIPE,
        "query_prefix": embedder.query_prefix,
        "title_only_documents": int(sum(1 for f in frame["features_text"] if not (f or "").strip())),
        "products_path": str(products_path),
        "products_sha256": _sha256(products_path),
        "embed_seconds": round(seconds, 1),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (index_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def _verify_products(products_path: Path, manifest: dict, doc_ids: list[str]) -> None:
    """Refuse an index that no longer matches its products file (see VectorIndex.load)."""
    if not products_path.exists():
        raise FileNotFoundError(
            f"{products_path} not found; pass products_path, or verify_products=False to skip the check"
        )
    if _sha256(products_path) != manifest.get("products_sha256"):
        raise ValueError(f"the index was built from a different {products_path.name}; rebuild with make index")
    if list(load_products(products_path)["doc_id"]) != list(doc_ids):
        raise ValueError("doc_ids.json does not list the products' doc_ids in table order; rebuild with make index")


@dataclass
class Hit:
    doc_id: str
    score: float


class VectorIndex:
    """The built collection, loaded for search. rag.search (issue B1) wraps this and adds the product fields."""

    def __init__(self, index: faiss.Index, doc_ids: list[str], manifest: dict, embedder: Embedder):
        if index.ntotal != len(doc_ids):
            raise ValueError("index and doc_ids.json disagree on the number of products; rebuild with make index")
        self.index = index
        self.doc_ids = doc_ids
        self.manifest = manifest
        self.embedder = embedder
        self._position = {doc_id: i for i, doc_id in enumerate(doc_ids)}

    @classmethod
    def load(
        cls,
        index_dir: str | Path | None = None,
        embedder: Embedder | None = None,
        products_path: str | Path | None = None,
        verify_products: bool = True,
    ) -> "VectorIndex":
        """Load the collection built by `build_index`.

        With verify_products (the default), the products file (products_path, or the one recorded in the
        manifest) must be the file the index was built from (same SHA-256), and doc_ids.json must list its
        doc_ids in the same order; otherwise a vector could be cited under another product's doc_id.
        """
        index_dir = Path(index_dir) if index_dir is not None else index_dir_from_env()
        manifest = json.loads((index_dir / MANIFEST_FILE).read_text(encoding="utf-8"))
        embedder = embedder or get_embedder(manifest["model"])
        if embedder.name != manifest["model"] or embedder.dimension != manifest["dimension"]:
            raise ValueError(
                f"index was built with {manifest['model']} ({manifest['dimension']} dims), "
                f"not {embedder.name} ({embedder.dimension} dims); rebuild with make index"
            )
        index = faiss.read_index(str(index_dir / INDEX_FILE))
        doc_ids = json.loads((index_dir / IDS_FILE).read_text(encoding="utf-8"))
        if verify_products:
            _verify_products(Path(products_path or manifest["products_path"]), manifest, doc_ids)
        return cls(index, doc_ids, manifest, embedder)

    def search(self, query: str, top_k: int = 5, allowed_doc_ids: Sequence[str] | None = None) -> list[Hit]:
        """Nearest products to the query, best first.

        allowed_doc_ids restricts the search to those products (the metadata filters run first, on the
        products table, and pass the surviving doc_ids here), so a filter never empties a top_k that had
        matches further down the ranking. Unknown doc_ids are ignored.
        """
        if not query.strip():
            raise ValueError("query is empty")
        if top_k < 1:
            raise ValueError("top_k must be at least 1")
        vector = self.embedder.embed([self.manifest.get("query_prefix", "") + query])
        params = None
        if allowed_doc_ids is not None:
            positions = np.array(
                sorted({self._position[d] for d in allowed_doc_ids if d in self._position}), dtype=np.int64
            )
            if positions.size == 0:
                return []
            params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(positions))
            top_k = min(top_k, int(positions.size))
        top_k = min(top_k, self.index.ntotal)
        scores, positions_found = self.index.search(vector, top_k, params=params)
        hits = []
        for cosine, position in zip(scores[0], positions_found[0]):
            if position < 0:
                continue
            hits.append(Hit(self.doc_ids[position], float(min(1.0, max(0.0, (cosine + 1.0) / 2.0)))))
        return hits


def run_queries(
    vector_index: VectorIndex, products_path: str | Path, queries: Sequence[tuple[str, str | None]], top_k: int = 5
) -> list[dict]:
    """Run queries and attach title, sub-category, and price to each hit, for the build note."""
    frame = load_products(products_path).set_index("doc_id")
    report = []
    for query, expected in queries:
        hits = []
        for hit in vector_index.search(query, top_k=top_k):
            row = frame.loc[hit.doc_id]
            hits.append({
                "doc_id": hit.doc_id,
                "score": round(hit.score, 3),
                "title": row["title"],
                "sub_category": row["sub_category"],
                "price": row["price"],
            })
        in_expected = sum(1 for h in hits if expected and h["sub_category"] == expected)
        report.append({"query": query, "expected_sub_category": expected, "in_expected": in_expected, "hits": hits})
    return report


def _print_report(report: list[dict]) -> None:
    for item in report:
        expected = item["expected_sub_category"]
        suffix = f"  ({item['in_expected']}/{len(item['hits'])} in {expected})" if expected else ""
        print(f"\nQ: {item['query']}{suffix}")
        for rank, hit in enumerate(item["hits"], 1):
            price = "unknown" if hit["price"] is None else f"${hit['price']:.2f}"
            print(f"  {rank}. {hit['score']:.3f}  [{hit['sub_category']}]  {price}  {hit['title'][:90]}  ({hit['doc_id']})")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--products", default=str(DEFAULT_PRODUCTS_PATH), help="products.parquet path")
    parser.add_argument("--index-dir", default=None, help="output folder (default: INDEX_DIR or index/)")
    parser.add_argument("--model", default=None, help="embedding model (default: EMBEDDING_MODEL or bge-small)")
    parser.add_argument("--no-build", action="store_true", help="load the existing index instead of building")
    parser.add_argument("--test-queries", action="store_true", help="run the five test queries after building")
    parser.add_argument("--query", action="append", default=[], help="run this query (repeatable)")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--json", dest="json_out", default=None, help="also write the query report to this file")
    args = parser.parse_args(argv)

    embedder = get_embedder(args.model)
    if not args.no_build:
        manifest = build_index(args.products, args.index_dir, embedder)
        print(
            f"Built {manifest['count']} vectors ({manifest['dimension']} dims) with {manifest['model']} "
            f"in {manifest['embed_seconds']} s; {manifest['title_only_documents']} products embedded on title only."
        )
        print(f"Wrote {args.index_dir or index_dir_from_env()}/{INDEX_FILE}, {IDS_FILE}, {MANIFEST_FILE}")

    queries: list[tuple[str, str | None]] = [(q, None) for q in args.query]
    if args.test_queries:
        queries = list(TEST_QUERIES) + queries
    if queries:
        vector_index = VectorIndex.load(args.index_dir, embedder)
        report = run_queries(vector_index, args.products, queries, args.top_k)
        _print_report(report)
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
