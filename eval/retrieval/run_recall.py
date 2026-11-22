"""Measure retrieval quality of the vector index on the labelled queries in eval/retrieval/queries.json (B9).

    OMP_NUM_THREADS=1 python eval/retrieval/run_recall.py                       # the default index/ (bge-small)
    OMP_NUM_THREADS=1 python eval/retrieval/run_recall.py \\
        --index bge-small=index --index minilm=index/minilm \\
        --out eval/results/retrieval-recall-2026-11-22.md                         # compare two indexes

Each --index is LABEL=FOLDER, a folder written by `make index` (the model is read from its manifest).
Build a second index with:
    OMP_NUM_THREADS=1 python -m voice_aisle_agent.indexing.build_index \\
        --model sentence-transformers/all-MiniLM-L6-v2 --index-dir index/minilm

Metrics, per query, on the plain vector search (no metadata filters), averaged over queries:
- recall@5: relevant products in the top 5, divided by all judged-relevant products (standard recall). A query
  with 40 relevant products can score at most 5/40 = 0.125, so this rewards the queries with few relevant items.
- capped recall@5: the same count divided by min(number relevant, 5). It is 1.0 when the top 5 are all relevant
  (or hold every relevant product when there are fewer than 5); for queries with 5 or more relevant products it
  equals precision@5.
- hit@5: 1 if at least one relevant product is in the top 5.
- MRR@10: 1 / rank of the first relevant product in the top 10, or 0.

Relevance comes from queries.json (`expected_doc_ids`), judged by hand from a pool (see that file's
`judging` note); products outside the pool count as not relevant. The catalog has 3,765 products, so these
are results on a small catalog, not a benchmark.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUERIES = REPO_ROOT / "eval" / "retrieval" / "queries.json"
DEFAULT_PRODUCTS = REPO_ROOT / "data" / "processed" / "products.parquet"
K = 5
METRICS = ("recall@5", "capped recall@5", "hit@5", "mrr@10")


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int = K) -> float:
    """Standard recall@k: relevant products in the top k / all relevant products."""
    if not relevant:
        raise ValueError("a query needs at least one relevant doc_id")
    return len(set(ranked[:k]) & relevant) / len(relevant)


def capped_recall_at_k(ranked: Sequence[str], relevant: set[str], k: int = K) -> float:
    """Recall@k with the denominator capped at k (precision@k when there are k or more relevant products)."""
    if not relevant:
        raise ValueError("a query needs at least one relevant doc_id")
    return len(set(ranked[:k]) & relevant) / min(len(relevant), k)


def hit_at_k(ranked: Sequence[str], relevant: set[str], k: int = K) -> float:
    return 1.0 if set(ranked[:k]) & relevant else 0.0


def mrr_at_k(ranked: Sequence[str], relevant: set[str], k: int = 10) -> float:
    for rank, doc_id in enumerate(ranked[:k], 1):
        if doc_id in relevant:
            return 1.0 / rank
    return 0.0


def load_queries(path: str | Path = DEFAULT_QUERIES) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    queries = data["queries"] if isinstance(data, dict) else data
    for q in queries:
        if not q.get("expected_doc_ids"):
            raise ValueError(f"query {q.get('id')} has no expected_doc_ids")
    return queries


def evaluate(search, queries: list[dict]) -> list[dict]:
    """search(query_text, top_k) -> ranked doc_ids. Returns one row of metrics per query."""
    rows = []
    for q in queries:
        ranked = search(q["query"], 10)
        relevant = set(q["expected_doc_ids"])
        rows.append({
            "id": q["id"],
            "sub_category": q["sub_category"],
            "query": q["query"],
            "relevant": len(relevant),
            "recall@5": recall_at_k(ranked, relevant),
            "capped recall@5": capped_recall_at_k(ranked, relevant),
            "hit@5": hit_at_k(ranked, relevant),
            "mrr@10": mrr_at_k(ranked, relevant),
            "top5": list(ranked[:K]),
        })
    return rows


def summarize(rows: list[dict]) -> dict:
    return {m: statistics.fmean(r[m] for r in rows) for m in METRICS}


def by_sub_category(rows: list[dict]) -> dict[str, dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["sub_category"]].append(r)
    return {name: summarize(group) for name, group in sorted(groups.items())}


def vector_search(index_dir: Path, products_path: Path):
    from voice_aisle_agent.indexing.build_index import VectorIndex

    index = VectorIndex.load(index_dir, products_path=products_path)
    return index, (lambda text, k: [h.doc_id for h in index.search(text, top_k=k)])


def report(results: dict[str, list[dict]], manifests: dict[str, dict], queries: list[dict]) -> str:
    labels = list(results)
    lines = [f"# Retrieval recall on the labelled queries ({date.today().isoformat()})", ""]
    lines.append(
        f"{len(queries)} queries, {sum(len(q['expected_doc_ids']) for q in queries)} relevant labels, "
        f"plain vector search over the 3,765-product catalog (no metadata filters). "
        "Small catalog, hand-judged pool: read the numbers as a comparison, not a benchmark."
    )
    lines += ["", "## Overall", "", "| Index | Model | recall@5 | capped recall@5 | hit@5 | MRR@10 |",
              "|---|---|---|---|---|---|"]
    for label in labels:
        s = summarize(results[label])
        lines.append(
            f"| {label} | `{manifests[label]['model']}` | {s['recall@5']:.3f} | {s['capped recall@5']:.3f} "
            f"| {s['hit@5']:.3f} | {s['mrr@10']:.3f} |"
        )
    per = {label: by_sub_category(results[label]) for label in labels}
    cols = [f"{l} {m}" for l in labels for m in ("recall@5", "capped")]
    lines += ["", "## By sub-category", "", "| Sub-category | Queries | " + " | ".join(cols) + " |",
              "|---|---|" + "---|" * len(cols)]
    for name in per[labels[0]]:
        n = sum(1 for r in results[labels[0]] if r["sub_category"] == name)
        cells = [f"{per[l][name][m]:.2f}" for l in labels for m in ("recall@5", "capped recall@5")]
        lines.append(f"| {name} | {n} | " + " | ".join(cells) + " |")
    lines += ["", "## Per query", "", "| Id | Query | Relevant | " + " | ".join(cols) + " |",
              "|---|---|---|" + "---|" * len(cols)]
    for i, q in enumerate(results[labels[0]]):
        cells = [f"{results[l][i][m]:.2f}" for l in labels for m in ("recall@5", "capped recall@5")]
        lines.append(f"| {q['id']} | {q['query']} | {q['relevant']} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--queries", default=str(DEFAULT_QUERIES))
    parser.add_argument("--products", default=str(DEFAULT_PRODUCTS))
    parser.add_argument("--index", action="append", default=[], help="LABEL=FOLDER (repeatable); default bge=index")
    parser.add_argument("--out", default=None, help="write the markdown report here")
    parser.add_argument("--json", dest="json_out", default=None, help="write per-query rows as JSON here")
    args = parser.parse_args(argv)

    queries = load_queries(args.queries)
    specs = args.index or ["default=index"]
    results, manifests = {}, {}
    for spec in specs:
        label, _, folder = spec.partition("=")
        index, search = vector_search(Path(folder or label), Path(args.products))
        results[label] = evaluate(search, queries)
        manifests[label] = index.manifest
        s = summarize(results[label])
        print(
            f"{label} ({index.manifest['model']}): recall@5 {s['recall@5']:.3f}  capped {s['capped recall@5']:.3f}  "
            f"hit@5 {s['hit@5']:.3f}  MRR@10 {s['mrr@10']:.3f}"
        )

    text = report(results, manifests, queries)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
