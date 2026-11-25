"""Tests for the retrieval metrics and report in eval/retrieval/run_recall.py (B9). No model, no network."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("run_recall", ROOT / "eval" / "retrieval" / "run_recall.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


def test_standard_recall_divides_by_all_relevant_products():
    ranked = ["a", "x", "b", "y", "c"]
    assert rr.recall_at_k(ranked, {"a", "b", "c"}) == 1.0              # every relevant product is in the top 5
    assert rr.recall_at_k(ranked, {"a", "b", "c", "d", "e", "f", "g"}) == 3 / 7   # more than five positives
    assert rr.recall_at_k(["a", "b", "c", "d"], set("abcd") | {f"r{i}" for i in range(54)}) == 4 / 58
    assert rr.recall_at_k(ranked, {"z"}) == 0.0
    with pytest.raises(ValueError):
        rr.recall_at_k(ranked, set())


def test_capped_recall_caps_the_denominator_at_k():
    ranked = ["a", "x", "b", "y", "c"]
    assert rr.capped_recall_at_k(ranked, {"a", "b", "c"}) == 1.0
    assert rr.capped_recall_at_k(ranked, {"a", "b", "c", "d", "e", "f", "g"}) == 3 / 5
    assert rr.capped_recall_at_k(["a", "b", "c", "d"], set("abcd") | {f"r{i}" for i in range(54)}) == 4 / 5
    with pytest.raises(ValueError):
        rr.capped_recall_at_k(ranked, set())


def test_hit_and_mrr():
    ranked = ["x", "y", "a"] + [f"n{i}" for i in range(10)]
    assert rr.hit_at_k(ranked, {"a"}) == 1.0
    assert rr.hit_at_k(ranked, {"n5"}) == 0.0                           # rank 9 is outside the top 5
    assert rr.mrr_at_k(ranked, {"a"}) == pytest.approx(1 / 3)
    assert rr.mrr_at_k(ranked, {"n9"}) == 0.0                           # rank 13 is outside the top 10


def test_evaluate_and_report_with_a_fake_search():
    queries = [
        {"id": "q1", "sub_category": "Puzzles", "query": "puzzle", "expected_doc_ids": ["p1", "p2"]},
        {"id": "q2", "sub_category": "Games", "query": "game", "expected_doc_ids": ["g1"]},
    ]
    rows = rr.evaluate(lambda text, k: {"puzzle": ["p1", "x", "p2"], "game": ["x", "y"]}[text], queries)
    assert [r["recall@5"] for r in rows] == [1.0, 0.0]
    assert [r["capped recall@5"] for r in rows] == [1.0, 0.0]
    assert rr.summarize(rows)["hit@5"] == 0.5
    text = rr.report({"fake": rows}, {"fake": {"model": "hash"}}, queries)
    assert "| fake | `hash` | 0.500 | 0.500 | 0.500 | 0.500 |" in text
    assert "| Puzzles | 1 | 1.00 | 1.00 |" in text


def test_the_committed_queries_meet_the_b9_bar():
    queries = rr.load_queries(ROOT / "eval" / "retrieval" / "queries.json")
    assert len(queries) >= 20
    assert len({q["sub_category"] for q in queries}) == 10
    assert len({q["id"] for q in queries}) == len(queries)
    for q in queries:
        assert q["expected_doc_ids"] and len(set(q["expected_doc_ids"])) == len(q["expected_doc_ids"])
        assert all(len(d) == 32 for d in q["expected_doc_ids"])          # Uniq Id, not a row index


def test_load_queries_refuses_a_query_without_labels(tmp_path):
    path = tmp_path / "q.json"
    path.write_text(json.dumps({"queries": [{"id": "q1", "query": "x", "sub_category": "s", "expected_doc_ids": []}]}))
    with pytest.raises(ValueError):
        rr.load_queries(path)
