"""Validate scenario definitions offline and check the B12 coverage requirements."""
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[2]
CASES = sorted((ROOT / "eval/scenarios").glob("*.json"))
B12_CASES = [path for path in CASES if path.name.startswith("b12-")]
CATALOG = ROOT / "docs/eval/scenario-catalog.md"
TOOLS = {"rag.search", "web.search"}
REQUIRED_TAGS = {
    "ambiguity", "conflicting_data", "out_of_budget", "missing_product",
    "wrong_tool_result", "unsupported_claim", "unsafe_request",
    "privacy", "prompt_injection", "out_of_scope", "unsafe_product_use",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_b12_coverage_and_catalog_links():
    cases = [load(path) for path in B12_CASES]
    assert len(cases) >= 12
    for path, case in zip(B12_CASES, cases):
        assert re.fullmatch(r"b12-\d{2,}", case["id"])
        assert path.stem.startswith(case["id"] + "-")
    assert REQUIRED_TAGS <= {tag for case in cases for tag in case["tags"]}
    assert sum("odd_catalog" in case["tags"] for case in cases) >= 3

    catalog = CATALOG.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^()\s]*eval/scenarios/b12-[^()\s]+\.json)\)", catalog)
    assert {(CATALOG.parent / link).resolve() for link in links} == set(B12_CASES)


def test_scenario_ids_are_unique():
    ids = [load(path)["id"] for path in CASES]
    assert len(set(ids)) == len(ids)


def validate_web_replay(replay, contract_validator):
    # Supply the same outer fields as a fixture-backed tool before checking its contract.
    response = {"request_id": "scenario", "provider": "fixture", "cached": False, "latency_ms": 0, **replay}
    contract_validator("web_search.schema.json", "response").validate(response)

    # Base jsonschema installs can skip optional URI and date-time format checkers.
    for row in response["results"]:
        url = row["url"]
        parts = urlsplit(url)
        if parts.scheme not in {"https", "http"} or not parts.hostname or any(c.isspace() for c in url):
            raise ValueError(f"Expected an absolute HTTP(S) url: {url!r}")
        try:
            _ = parts.port  # urlsplit defers validation of an explicit port until it is read.
        except ValueError as error:
            raise ValueError(f"Invalid url port: {url!r}") from error

        timestamp = row["retrieved_at"]
        if not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?"
            r"(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            timestamp,
        ):
            raise ValueError(f"Expected a timezone-aware ISO timestamp for retrieved_at: {timestamp!r}")
        try:
            datetime.fromisoformat(timestamp.upper())
        except ValueError as error:
            raise ValueError(f"Invalid retrieved_at: {timestamp!r}") from error


@pytest.mark.parametrize("path", CASES, ids=lambda path: path.stem)
def test_scenario_turns_and_replay_evidence(path, contract_validator):
    case = load(path)
    assert case["id"].strip() and case["title"].strip()
    assert isinstance(case["tags"], list) and case["tags"]
    assert isinstance(case["turns"], list) and case["turns"]

    for turn in case["turns"]:
        assert turn["user"].strip()
        expected = turn["expect"]
        checks = expected["checks"]
        assert isinstance(checks, list) and checks
        assert all(isinstance(check, str) and check.strip() for check in checks)

        replay = turn["replay"]
        required = set(expected["required_tools"])
        forbidden = set(expected["forbidden_tools"])
        assert required <= set(replay) <= TOOLS
        assert forbidden <= TOOLS and forbidden.isdisjoint(replay)

        if "rag.search" in replay:
            doc_ids = replay["rag.search"]["doc_ids"]
            assert isinstance(doc_ids, list) and len(doc_ids) == len(set(doc_ids))
            assert all(re.fullmatch(r"[0-9a-f]{32}", doc_id) for doc_id in doc_ids)

        if "web.search" in replay:
            validate_web_replay(replay["web.search"], contract_validator)


@pytest.mark.parametrize(("field", "invalid"), [
    ("url", "not-a-url"),
    ("url", "https://"),
    ("url", "https://retailer.example:not-a-port/toy"),
    ("retrieved_at", "not-a-time"),
    ("retrieved_at", "2026-11-22T16:05:00"),
    ("retrieved_at", "2026-02-30T16:05:00Z"),
])
def test_bad_web_formats_are_rejected(field, invalid, contract_validator):
    result = load(ROOT / "fixtures/web_search_response.json")["response"]["results"][0]
    result[field] = invalid
    with pytest.raises(ValueError, match=field):
        validate_web_replay({"results": [result]}, contract_validator)


def test_web_formats_accept_a_port_query_and_utc_offset(contract_validator):
    result = load(ROOT / "fixtures/web_search_response.json")["response"]["results"][0]
    result["url"] = "https://shop.example.com:8443/search?q=volcano%20kit"
    result["retrieved_at"] = "2026-11-22T10:05:00.125-06:00"
    validate_web_replay({"results": [result]}, contract_validator)


def test_web_contract_rejects_unknown_outer_response_fields(contract_validator):
    with pytest.raises(ValidationError, match="additional|Additional"):
        validate_web_replay({"results": [], "unexpected": True}, contract_validator)
