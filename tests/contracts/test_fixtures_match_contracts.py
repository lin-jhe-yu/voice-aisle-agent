"""Contract tests: fixtures must match the schemas in docs/contracts/, and the trace must be internally consistent.

Uses the project dev dependencies for schema and format validation.
"""
import json
from pathlib import Path

import pytest
from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"

MAX_SPOKEN_WORDS = 40  # about 15 seconds at 150-160 words per minute; confirm with real TTS timings


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


PRODUCTS = load(FIXTURES / "products_sample.json")
RAG = load(FIXTURES / "rag_search_response.json")
WEB = load(FIXTURES / "web_search_response.json")
TRACE = load(FIXTURES / "agent_trace.json")
FOLLOWUP = load(FIXTURES / "agent_trace_followup.json")
BLOCKED = load(FIXTURES / "agent_trace_blocked.json")
TRACES = [TRACE, FOLLOWUP, BLOCKED]
TRACE_IDS = [t["trace_id"] for t in TRACES]


# ---- schema validation -------------------------------------------------------------------

@pytest.mark.parametrize("product", PRODUCTS, ids=[p["doc_id"] for p in PRODUCTS])
def test_each_product_matches_the_product_schema(product, contract_validator):
    contract_validator("product.schema.json").validate(product)


def test_rag_search_request_and_response_match(contract_validator):
    contract_validator("rag_search.schema.json", "request").validate(RAG["request"])
    contract_validator("rag_search.schema.json", "response").validate(RAG["response"])


def test_web_search_request_and_response_match(contract_validator):
    contract_validator("web_search.schema.json", "request").validate(WEB["request"])
    contract_validator("web_search.schema.json", "response").validate(WEB["response"])


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_trace_matches_the_trace_schema(trace, contract_validator):
    contract_validator("trace.schema.json").validate(trace)


def test_invalid_web_fixture_url_is_rejected(contract_validator):
    response = {**WEB["response"], "results": [{**WEB["response"]["results"][0], "url": "not-a-url"}]}
    with pytest.raises(ValidationError) as error:
        contract_validator("web_search.schema.json", "response").validate(response)
    assert list(error.value.path) == ["results", 0, "url"]


def test_invalid_trace_calendar_date_is_rejected(contract_validator):
    with pytest.raises(ValidationError) as error:
        contract_validator("trace.schema.json").validate({**TRACE, "started_at": "2026-02-30T16:05:00Z"})
    assert list(error.value.path) == ["started_at"]


def test_product_uri_accepts_an_absolute_non_web_scheme(contract_validator):
    contract_validator("product.schema.json").validate({**PRODUCTS[0], "product_url": "urn:example:catalog:item"})


# ---- product rules -------------------------------------------------------------------

def test_product_ids_are_unique():
    ids = [p["doc_id"] for p in PRODUCTS]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("product", PRODUCTS, ids=[p["doc_id"] for p in PRODUCTS])
def test_flags_and_derived_fields_follow_the_rules(product):
    price = product["price"]
    assert product["price_missing"] == (price is None)
    expected_outlier = price is not None and (price > 200 or price < 1)
    assert product["price_outlier"] == expected_outlier
    if price is not None and product["piece_count"]:
        assert product["price_per_piece"] == round(price / product["piece_count"], 2)
    else:
        assert product["price_per_piece"] is None


def test_fixtures_cover_the_required_cases():
    assert len({p["sub_category"] for p in PRODUCTS}) >= 5
    assert any(p["price_outlier"] for p in PRODUCTS)
    assert any(p["min_age_years"] is None for p in PRODUCTS)
    assert any(p["price_missing"] for p in PRODUCTS)


# ---- tool response rules -------------------------------------------------------------

def test_rag_results_are_known_products_and_respect_the_filters():
    known = {p["doc_id"]: p for p in PRODUCTS}
    filters = RAG["response"]["applied_filters"]
    assert RAG["response"]["count"] == len(RAG["response"]["results"])
    for result in RAG["response"]["results"]:
        assert result["doc_id"] == result["product"]["doc_id"]
        assert result["product"] == known[result["doc_id"]]
        assert result["product"]["price"] <= filters["max_price"]
        assert result["product"]["min_age_years"] <= filters["child_age_years"]
        assert not result["product"]["price_outlier"] and not result["product"]["price_missing"]


# ---- trace consistency (nothing is cited without evidence) --------------------------------

def _tool_result_ids(trace: dict, tool: str) -> set[str]:
    return {
        rid
        for step in trace["steps"]
        for call in step["tool_calls"]
        if call["tool"] == tool and call["status"] == "ok"
        for rid in call["result_ids"]
    }


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_spoken_summary_is_short_enough(trace):
    assert len(trace["answer"]["spoken_summary"].split()) <= MAX_SPOKEN_WORDS


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_every_citation_points_to_something_that_was_retrieved(trace):
    private_ids = _tool_result_ids(trace, "rag.search")
    live_urls = _tool_result_ids(trace, "web.search")
    for citation in trace["answer"]["citations"]:
        if citation["type"] == "private":
            assert citation["doc_id"] in private_ids
        else:
            assert citation["url"] in live_urls


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_every_table_row_is_cited_and_its_citations_exist(trace):
    cited = {c.get("doc_id") or c.get("url") for c in trace["answer"]["citations"]}
    for row in trace["answer"]["comparison_table"]:
        assert set(row["citation_ids"]) <= cited
        if row["doc_id"] is not None:
            assert row["doc_id"] in _tool_result_ids(trace, "rag.search")


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_steps_are_in_order_and_the_rating_gap_is_reported(trace):
    assert [s["index"] for s in trace["steps"]] == list(range(len(trace["steps"])))
    if trace["answer"]["comparison_table"]:  # a comparison cannot rank by rating: the data has none
        assert "rating" in trace["answer"]["missing_info"]


# ---- decisions agreed for v0 (see docs/decisions/006-contracts-v0.md) ----------------------

@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_guard_steps_are_always_first_and_last(trace):
    nodes = [step["node"] for step in trace["steps"]]
    assert nodes[0] == "guard_in" and nodes[-1] == "guard_out"
    for step in trace["steps"]:
        if step["node"] in ("guard_in", "guard_out"):
            assert step["guard"] is not None


def test_a_private_versus_live_price_conflict_shows_the_live_price_and_cites_both():
    retriever = next(s for s in TRACE["steps"] if s["node"] == "retriever")
    reconciled = {r["doc_id"]: r for r in retriever["output"]["reconciled"]}
    assert any(r["conflict"] for r in reconciled.values())  # the fixture must show a conflict
    for row in TRACE["answer"]["comparison_table"]:
        if row["source"] == "both":
            item = reconciled[row["doc_id"]]
            if item["conflict"]:
                assert row["price"] == item["live_price"]
                assert len(row["citation_ids"]) >= 2


def test_the_follow_up_turn_keeps_the_conversation_and_inherits_constraints():
    assert FOLLOWUP["conversation_id"] == TRACE["conversation_id"]
    assert FOLLOWUP["turn_index"] == TRACE["turn_index"] + 1
    assert FOLLOWUP["input"]["history_turns_used"] >= 1
    first = next(s for s in TRACE["steps"] if s["node"] == "router")["output"]["constraints"]
    second_out = next(s for s in FOLLOWUP["steps"] if s["node"] == "router")["output"]
    assert second_out["constraints"] == first
    assert second_out["inherited_from_turn"] == TRACE["turn_index"]


# ---- model calls are recorded (see docs/decisions/006-contracts-v0.md, point 9) ------------

@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_a_step_with_a_prompt_records_model_calls_and_others_do_not(trace):
    for step in trace["steps"]:
        has_prompt = step["prompt"] is not None
        assert has_prompt == bool(step["llm_calls"]), f"{step['node']}: prompt and llm_calls disagree"


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_model_call_records_are_consistent(trace):
    for step in trace["steps"]:
        for call in step["llm_calls"]:
            assert call["thinking_tokens"] <= call["output_tokens"]
            assert call["model_id"]
            assert call["latency_ms"] <= step["latency_ms"], "a call cannot take longer than its step"


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_guard_and_tool_only_steps_make_no_model_calls_here(trace):
    for step in trace["steps"]:
        if step["node"] in ("guard_in", "guard_out"):
            assert step["llm_calls"] == []


# ---- blocked turns and speech fields (see docs/decisions/006-contracts-v0.md, points 10 and 11) --------

def _nodes(trace):
    return [step["node"] for step in trace["steps"]]


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_a_blocked_turn_is_a_refusal_and_nothing_else(trace):
    if trace["answer"]["safety"]["blocked"]:
        assert _nodes(trace) == ["guard_in", "refusal", "guard_out"]
        assert trace["steps"][0]["guard"]["action"] == "BLOCK"
        assert all(not step["tool_calls"] for step in trace["steps"])
        assert trace["answer"]["comparison_table"] == [] and trace["answer"]["citations"] == []
        assert trace["answer"]["text"]
    else:
        assert "refusal" not in _nodes(trace)
        assert trace["steps"][0]["guard"]["action"] != "BLOCK"


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_speech_fields_follow_the_rules(trace):
    tts = trace["tts"]
    if tts is None:
        return
    assert tts["audio_path"] == f"audio_out/{trace['trace_id']}.wav"
    spoken = tts["spoken_text"].split()
    assert 0 < len(spoken) <= len(trace["answer"]["spoken_summary"].split())  # never longer than the summary


def test_a_typed_turn_without_speech_has_a_null_tts():
    assert FOLLOWUP["input"]["modality"] == "text" and FOLLOWUP["tts"] is None


def test_the_blocked_fixture_is_a_new_conversation_with_no_history():
    assert BLOCKED["conversation_id"] != TRACE["conversation_id"]
    assert BLOCKED["input"]["history_turns_used"] == 0
