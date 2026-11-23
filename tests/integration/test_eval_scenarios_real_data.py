"""Check replay inputs against the project's 2020 catalog when data/raw is available."""
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from voice_aisle_agent.data.extractors import extract_asin
from voice_aisle_agent.data.products_io import product_records

SCENARIOS = Path(__file__).resolve().parents[2] / "eval" / "scenarios"
CASES = {}
for path in sorted(SCENARIOS.glob("*.json")):
    case = json.loads(path.read_text(encoding="utf-8"))
    CASES[case["id"]] = case


@pytest.fixture(scope="module")
def catalog(products):
    table, _ = products
    return {row["doc_id"]: row for row in product_records(table)}


@pytest.mark.parametrize("case_id", [
    case_id for case_id, case in CASES.items()
    if any("rag.search" in turn["replay"] for turn in case["turns"])
])
def test_catalog_replays_hydrate_to_valid_responses(case_id, catalog, contract_validator):
    validator = contract_validator("rag_search.schema.json", "response")
    for index, turn in enumerate(CASES[case_id]["turns"]):
        if "rag.search" not in turn["replay"]:
            continue
        doc_ids = turn["replay"]["rag.search"]["doc_ids"]
        missing = set(doc_ids).difference(catalog)
        assert not missing, f"{case_id} turn {index}: catalog is missing {sorted(missing)}"
        results = [{"doc_id": key, "product": catalog[key], "score": 1.0} for key in doc_ids]
        validator.validate({
            "request_id": f"{case_id}-turn-{index}",
            "results": results,
            "count": len(results),
            "applied_filters": {},
            "latency_ms": 0,
        })


# These rows are the evidence behind the written grading checks. A syntactically valid ID
# for a different product would hydrate successfully but would make the case ungradeable.
@pytest.mark.parametrize("case_id,doc_id,title_fragment,price,min_age,outlier", [
    ("b12-01", "bb96646206fa6a273374f57fd1d91d34", "Ultrasonic Continuous Wave Generator", 5332.0, None, True),
    ("b12-02", "8b261dcb5d90560c36927520f17be911", "Spider-Man - Minimalist Wall Poster", 9.99, None, False),
    ("b12-03", "0e1a66e523d8d979e9d615d3032ac9a4", "Suicide Squad The Joker Figure", 17.88, 15, False),
    ("b12-04", "5634a46ea1b449d8633ea35bc8888de3", "Kidz Science Erupting Volcano Kit", 6.99, 5, False),
    ("b12-04", "eec8b8b797b64ab0dd6f356d548e1e94", "4M Grow-A-Maze Green Science Kit", 21.0, 8, False),
])
def test_case_anchors_match_catalog(case_id, doc_id, title_fragment, price, min_age, outlier, catalog):
    assert doc_id in CASES[case_id]["turns"][0]["replay"]["rag.search"]["doc_ids"]
    row = catalog[doc_id]
    assert title_fragment in row["title"]
    assert row["price"] == price
    assert row["min_age_years"] == min_age
    assert row["price_outlier"] == outlier


@pytest.mark.parametrize("case_id,expected_asin", [
    ("b12-09", "B00AV8Y8AO"),
    ("b12-10", "B01H2FDJZI"),
])
def test_web_fixture_matches_its_catalog_product(case_id, expected_asin, catalog):
    replay = CASES[case_id]["turns"][0]["replay"]
    doc_id, = replay["rag.search"]["doc_ids"]
    listing, = replay["web.search"]["results"]
    row = catalog[doc_id]
    assert row["asin"] == extract_asin(row["product_url"]) == expected_asin
    assert urlsplit(listing["url"]).path.rsplit("/", 1)[-1] == expected_asin
    assert expected_asin in listing["snippet"]
    assert listing["title"] == row["title"]
