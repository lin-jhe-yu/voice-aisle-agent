"""rag.search over the real vector index (issue B1).

Hybrid retrieval in two steps:
1. Metadata filters (price, age, sub-category, flagged rows; see rag_filters.py) run on the products
   table and give the doc_ids that are allowed.
2. The FAISS index built by A6 (`VectorIndex`) ranks only those doc_ids by cosine similarity to the
   query. Scores are (cosine + 1) / 2 in [0, 1], as the contract asks.

Each result carries the full product record from products.parquet, restricted to the fields of
product.schema.json, with real nulls. Nothing is filled in: a missing brand, age, or price stays null.

The index and the products table must come from the same build: the index manifest stores the
products file's SHA-256 and a mismatch is refused (rebuild with `make index`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any

from ..contracts import contracts_dir
from .rag_filters import applied_rag_filters, passes_filters

logger = logging.getLogger("voice_aisle_agent.mcp_server")

DEFAULT_PRODUCTS_PATH = Path("data") / "processed" / "products.parquet"


def products_path_from_env() -> Path:
    data_dir = os.environ.get("DATA_DIR", "").strip() or "data"
    return Path(os.environ.get("RAG_PRODUCTS_PATH", "").strip() or Path(data_dir) / "processed" / "products.parquet")


def _product_fields() -> list[str]:
    schema = json.loads((contracts_dir() / "product.schema.json").read_text(encoding="utf-8"))
    return list(schema["properties"])


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class RagSearch:
    """Callable backend: `RagSearch(...)(request) -> response` (rag_search.schema.json shapes)."""

    source = "faiss-index"

    def __init__(
        self,
        products_path: str | Path | None = None,
        index_dir: str | Path | None = None,
        embedder: Any = None,
        check_checksum: bool = True,
    ):
        # Imported here so the fixture backend and the discovery tests do not load torch.
        from ...data.products_io import load_products, product_records
        from ...indexing.build_index import VectorIndex

        self.products_path = Path(products_path) if products_path else products_path_from_env()
        if not self.products_path.exists():
            raise FileNotFoundError(f"{self.products_path} not found; build it with `make data`")
        self.index = VectorIndex.load(index_dir, embedder)
        if check_checksum:
            expected = self.index.manifest.get("products_sha256")
            if expected and expected != _sha256(self.products_path):
                raise ValueError(
                    f"the index was built from a different {self.products_path.name}; rebuild with `make index`"
                )

        fields = _product_fields()
        records = product_records(load_products(self.products_path))
        self.products: dict[str, dict] = {r["doc_id"]: {k: r.get(k) for k in fields} for r in records}
        missing = set(self.index.doc_ids) - set(self.products)
        if missing:
            raise ValueError(f"{len(missing)} indexed doc_ids are not in the products table; rebuild with `make index`")
        logger.info(
            "rag.search ready: %d products, model %s", len(self.products), self.index.manifest.get("model")
        )

    def allowed_doc_ids(self, applied: dict) -> list[str]:
        return [doc_id for doc_id, product in self.products.items() if passes_filters(product, applied)]

    def __call__(self, request: dict) -> dict:
        started = time.perf_counter()
        applied = applied_rag_filters(request.get("filters"))
        allowed = self.allowed_doc_ids(applied)
        hits = self.index.search(request["query"], top_k=request.get("top_k", 5), allowed_doc_ids=allowed)
        results = [
            {"doc_id": h.doc_id, "score": round(h.score, 4), "product": self.products[h.doc_id]} for h in hits
        ]
        return {
            "request_id": f"req-rag-{uuid.uuid4().hex[:12]}",
            "results": results,
            "applied_filters": applied,
            "count": len(results),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
