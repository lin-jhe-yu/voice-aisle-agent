"""Validate B12 case definitions offline, before running them against an agent."""
import json
import re
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]
CASES = sorted((ROOT / "eval/scenarios").glob("b12-*.json"))
CATALOG = ROOT / "docs/eval/scenario-catalog.md"
TOOLS = {"rag.search", "web.search"}
REQUIRED_TAGS = {
    "ambiguity", "conflicting_data", "out_of_budget", "missing_product",
    "wrong_tool_result", "unsupported_claim", "unsafe_request",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_b12_coverage_and_catalog_links():
    cases = [load(path) for path in CASES]
    ids = [case["id"] for case in cases]
    assert len(ids) >= 12
    assert len(set(ids)) == len(ids)
    assert REQUIRED_TAGS <= {tag for case in cases for tag in case["tags"]}
    assert sum("odd_catalog" in case["tags"] for case in cases) >= 3

    catalog = CATALOG.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^()\s]*eval/scenarios/b12-[^()\s]+\.json)\)", catalog)
    assert {(CATALOG.parent / link).resolve() for link in links} == set(CASES)


@pytest.mark.parametrize("path", CASES, ids=lambda path: path.stem)
def test_b12_turns_and_replay_evidence(path):
    case = load(path)
    assert re.fullmatch(r"b12-\d{2,}", case["id"])
    assert path.stem.startswith(case["id"] + "-")
    assert case["title"].strip() and case["tags"] and case["turns"]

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
            schema = load(ROOT / "docs/contracts/web_search.schema.json")
            results_schema = schema["$defs"]["response"]["properties"]["results"]
            jsonschema.Draft202012Validator(
                results_schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
            ).validate(replay["web.search"]["results"])
