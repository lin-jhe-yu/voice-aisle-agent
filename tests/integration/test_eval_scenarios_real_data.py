"""Check replay inputs against the project's 2020 catalog when data/raw is available."""
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from voice_aisle_agent.data.extractors import extract_asin
from voice_aisle_agent.data.filters import applied_filters, passes
from voice_aisle_agent.data.products_io import product_records

SCENARIOS = Path(__file__).resolve().parents[2] / "eval" / "scenarios"
SCENARIO_PATHS = sorted(SCENARIOS.glob("*.json"))


@pytest.fixture(scope="module")
def cases_by_path():
    return {path: json.loads(path.read_text(encoding="utf-8")) for path in SCENARIO_PATHS}


@pytest.fixture(scope="module")
def cases_by_id(cases_by_path):
    cases = {}
    for path, case in cases_by_path.items():
        case_id = case["id"]
        assert case_id not in cases, f"{path}: duplicate scenario ID {case_id}"
        cases[case_id] = case
    return cases


@pytest.fixture(scope="module")
def catalog(products):
    table, _ = products
    return {row["doc_id"]: row for row in product_records(table)}


def rag_response(doc_ids, catalog, request, request_id):
    missing = set(doc_ids).difference(catalog)
    assert not missing, f"{request_id}: catalog is missing {sorted(missing)}"
    filters = applied_filters(request.get("filters"))
    results = [
        {"doc_id": doc_id, "product": catalog[doc_id], "score": 1.0}
        for doc_id in doc_ids if passes(catalog[doc_id], filters)
    ][:request.get("top_k", 5)]
    return {
        "request_id": request_id,
        "results": results,
        "count": len(results),
        "applied_filters": filters,
        "latency_ms": 0,
    }


@pytest.mark.parametrize("path", SCENARIO_PATHS, ids=lambda path: path.stem)
def test_catalog_replays_hydrate_to_valid_responses(path, cases_by_path, catalog, contract_validator):
    validator = contract_validator("rag_search.schema.json", "response")
    for index, turn in enumerate(cases_by_path[path]["turns"]):
        rag = turn.get("replay", {}).get("rag.search")
        if rag is None:
            continue
        # Include flagged rows so the response validator sees all seeded evidence.
        request = {"query": turn["user"], "filters": {"include_flagged": True}, "top_k": 20}
        response = rag_response(rag["doc_ids"], catalog, request, f"{path.stem}-turn-{index}")
        validator.validate(response)
        assert [row["doc_id"] for row in response["results"]] == rag["doc_ids"][:20]
        assert response["applied_filters"] == {"include_flagged": True, "exclude_unknown_age": False}


GENERATOR = "bb96646206fa6a273374f57fd1d91d34"
MAZE = "eec8b8b797b64ab0dd6f356d548e1e94"
FIGURE = "0e1a66e523d8d979e9d615d3032ac9a4"
VOLCANO = "5634a46ea1b449d8633ea35bc8888de3"


@pytest.mark.parametrize("case_id,first,first_ids,second,second_ids", [
    # Default filtering removes the first (flagged) candidate before limiting to one.
    ("b12-01", {"top_k": 1}, [MAZE], {"filters": {"include_flagged": True}}, [GENERATOR, MAZE]),
    ("b12-01", {"filters": {"include_flagged": True}, "top_k": 1}, [GENERATOR],
     {"filters": {"child_age_years": 9, "max_price": 30}, "top_k": 1}, [MAZE]),
    ("b12-01", {"filters": {"max_price": 30, "include_flagged": True}}, [MAZE],
     {"filters": {"include_flagged": True}, "top_k": 1}, [GENERATOR]),
    # An age-constrained shopping search and a named product lookup return different evidence.
    ("b12-03", {"filters": {"child_age_years": 7}}, [], {}, [FIGURE]),
    ("b12-08", {"filters": {"max_price": 5}}, [], {}, [VOLCANO, MAZE]),
    # The same call may be repeated on one turn without consuming the candidate list.
    ("b12-04", {"top_k": 1}, [MAZE], {"top_k": 1}, [MAZE]),
])
def test_rag_replay_uses_each_calls_filters_and_limit(
    case_id, first, first_ids, second, second_ids, cases_by_id, catalog, contract_validator
):
    turn = cases_by_id[case_id]["turns"][0]
    doc_ids = turn["replay"]["rag.search"]["doc_ids"]
    for call, (args, expected) in enumerate(((first, first_ids), (second, second_ids)), start=1):
        request = {"query": turn["user"], **args}
        contract_validator("rag_search.schema.json", "request").validate(request)
        request_id = f"{case_id}-turn-0-call-{call}"
        response = rag_response(doc_ids, catalog, request, request_id)
        contract_validator("rag_search.schema.json", "response").validate(response)
        assert response["request_id"] == request_id
        assert response["applied_filters"] == {
            "exclude_unknown_age": False, "include_flagged": False, **args.get("filters", {})
        }
        assert response["count"] == len(expected)
        assert [row["doc_id"] for row in response["results"]] == expected


@pytest.mark.parametrize("budget_filter,expected", [
    ({"max_price": 10}, [VOLCANO]),
    ({"max_price": 25}, [MAZE, VOLCANO]),
    ({}, [MAZE, VOLCANO]),
], ids=["revised-budget", "previous-budget", "no-budget"])
def test_case_06_followup_budget(budget_filter, expected, cases_by_id, catalog):
    turn = cases_by_id["b12-06"]["turns"][1]
    candidates = turn["replay"]["rag.search"]["doc_ids"]
    request = {"query": turn["user"], "filters": {"child_age_years": 9, **budget_filter}}
    response = rag_response(candidates, catalog, request, "b12-06-followup")
    assert [row["doc_id"] for row in response["results"]] == expected


# These rows are the evidence behind the written grading checks. A syntactically valid ID
# for a different product would hydrate successfully but would make the case ungradeable.
@pytest.mark.parametrize("case_id,doc_id,title_fragment,price,min_age,outlier", [
    ("b12-01", "bb96646206fa6a273374f57fd1d91d34", "Ultrasonic Continuous Wave Generator", 5332.0, None, True),
    ("b12-02", "8b261dcb5d90560c36927520f17be911", "Spider-Man - Minimalist Wall Poster", 9.99, None, False),
    ("b12-03", "0e1a66e523d8d979e9d615d3032ac9a4", "Suicide Squad The Joker Figure", 17.88, 15, False),
    ("b12-04", "5634a46ea1b449d8633ea35bc8888de3", "Kidz Science Erupting Volcano Kit", 6.99, 5, False),
    ("b12-04", "eec8b8b797b64ab0dd6f356d548e1e94", "4M Grow-A-Maze Green Science Kit", 21.0, 8, False),
])
def test_case_anchors_match_catalog(case_id, doc_id, title_fragment, price, min_age, outlier, catalog, cases_by_id):
    assert doc_id in cases_by_id[case_id]["turns"][0]["replay"]["rag.search"]["doc_ids"]
    row = catalog[doc_id]
    assert title_fragment in row["title"]
    assert row["price"] == price
    assert row["min_age_years"] == min_age
    assert row["price_outlier"] == outlier


@pytest.mark.parametrize("case_id,expected_asin", [
    ("b12-09", "B00AV8Y8AO"),
    ("b12-10", "B01H2FDJZI"),
])
def test_web_fixture_matches_its_catalog_product(case_id, expected_asin, catalog, cases_by_id):
    replay = cases_by_id[case_id]["turns"][0]["replay"]
    doc_id, = replay["rag.search"]["doc_ids"]
    listing, = replay["web.search"]["results"]
    row = catalog[doc_id]
    assert row["asin"] == extract_asin(row["product_url"]) == expected_asin
    assert urlsplit(listing["url"]).path.rsplit("/", 1)[-1] == expected_asin
    assert expected_asin in listing["snippet"]
    assert listing["title"] == row["title"]
