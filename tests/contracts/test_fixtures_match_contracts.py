"""Contract tests: fixtures must match the schemas in docs/contracts/, and the trace must be internally consistent.

Uses the project dev dependencies for schema and format validation.
"""
import json
from pathlib import Path

import jsonschema
import pytest
from jsonschema import ValidationError
from referencing import Registry, Resource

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
FAILED_TURN = load(FIXTURES / "agent_turn_model_failed.json")      # no "trace" in the name: the UI picker globs *trace*.json
TRACES = [TRACE, FOLLOWUP, BLOCKED, FAILED_TURN]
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
            if "thinking_tokens" in call:        # a failed call that got no response has no token counts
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


# ---- a failed model call and the tool-call record (issue #83) ------------------------------------------------
CONTRACTS = ROOT / "docs" / "contracts"
SCHEMAS = {p.name: load(p) for p in CONTRACTS.glob("*.schema.json")}
REGISTRY = Registry().with_resources([(schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()])


def item_validator(pointer: str) -> jsonschema.Draft202012Validator:
    """Validator for one item of the trace schema, for example the entries of steps[].llm_calls."""
    return jsonschema.Draft202012Validator({"$ref": SCHEMAS["trace.schema.json"]["$id"] + pointer}, registry=REGISTRY)


LLM_CALL_ITEM = item_validator("#/properties/steps/items/properties/llm_calls/items")
TOOL_CALL_ITEM = item_validator("#/properties/steps/items/properties/tool_calls/items")

OK_CALL = {"provider": "example", "model_id": "example-small-model-001", "input_tokens": 100, "output_tokens": 20, "thinking_tokens": 0,
           "latency_ms": 900, "attempts": 1, "finish_reason": "STOP", "outcome": "ok"}
ERROR_CALL = {"provider": "example", "model_id": "example-small-model-001", "latency_ms": 21000, "attempts": 4, "outcome": "error",
              "error_type": "LLMCallError", "http_status": 503, "last_http_status": None}
TOKENS = {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 0}
TOOL_CALL = {"tool": "rag.search", "arguments": {"query": "puzzle"}, "status": "ok", "cached": False, "latency_ms": 40,
             "result_ids": ["fx-0001"], "error": None, "called_at": "2026-11-17T18:05:12Z", "result_count": 1, "request_id": "req-rag-0001"}


def accepts(validator_, value) -> bool:
    return validator_.is_valid(value)


def test_the_failed_turn_fixture_has_failed_calls_with_and_without_tokens():
    calls = [c for step in FAILED_TURN["steps"] for c in step["llm_calls"] if c["outcome"] == "error"]
    assert len(calls) >= 2
    assert any("input_tokens" in c for c in calls) and any("input_tokens" not in c for c in calls)
    assert all(c["error_type"] and "http_status" in c and "last_http_status" in c for c in calls)
    for step in FAILED_TURN["steps"]:                         # rule 7: a step with a prompt has at least one call, failed or not
        assert (step["prompt"] is not None) == bool(step["llm_calls"])


def test_the_failed_turn_fixture_loads_only_explicitly_and_is_not_picked_up_by_the_trace_glob():
    assert "agent_turn_model_failed.json" not in {p.name for p in FIXTURES.glob("*trace*.json")}
    assert (FIXTURES / "agent_turn_model_failed.json").exists()


def test_every_trace_fixture_has_its_own_trace_id():
    ids = [t["trace_id"] for t in TRACES]
    assert len(ids) == len(set(ids)), ids
    assert FAILED_TURN["trace_id"] == "trace-0004"
    assert FAILED_TURN["tts"]["audio_path"] == f"audio_out/{FAILED_TURN['trace_id']}.wav"


def test_the_failed_turn_fixture_is_its_own_conversation_so_grouping_by_conversation_id_sees_one_first_turn():
    others = {t["conversation_id"] for t in (TRACE, FOLLOWUP, BLOCKED)}
    assert FAILED_TURN["conversation_id"] not in others
    assert FAILED_TURN["turn_index"] == 0 and FAILED_TURN["input"]["history_turns_used"] == 0


def test_the_structured_output_failure_in_the_fixture_shows_two_provider_answers():
    """Rule 7: a StructuredOutputError with tokens happens after the provider answered twice (the one JSON repair)."""
    calls = [c for step in FAILED_TURN["steps"] for c in step["llm_calls"] if c.get("error_type") == "StructuredOutputError"]
    assert len(calls) == 1 and calls[0]["attempts"] == 2
    assert all(k in calls[0] for k in TOKENS)
    assert calls[0]["latency_ms"] >= 1000 and calls[0]["output_tokens"] >= 2 * 300          # both responses are counted, not one


def test_an_ok_model_call_needs_outcome_ok_and_all_the_token_fields():
    assert accepts(LLM_CALL_ITEM, OK_CALL)
    for key in ("outcome", "input_tokens", "output_tokens", "thinking_tokens", "finish_reason", "model_id", "provider", "latency_ms", "attempts"):
        assert not accepts(LLM_CALL_ITEM, {k: v for k, v in OK_CALL.items() if k != key}), f"{key} must be required on an ok call"


@pytest.mark.parametrize("field,value", [("error_type", "LLMCallError"), ("http_status", 503), ("http_status", None), ("last_http_status", 429),
                                         ("last_http_status", None)])
def test_error_fields_are_rejected_on_an_ok_call(field, value):
    assert not accepts(LLM_CALL_ITEM, {**OK_CALL, field: value})


def test_a_failed_call_validates_with_the_error_fields_and_no_tokens_and_no_finish_reason():
    assert accepts(LLM_CALL_ITEM, ERROR_CALL)
    assert accepts(LLM_CALL_ITEM, {**ERROR_CALL, "http_status": None, "last_http_status": 503})       # a deadline expiry
    assert accepts(LLM_CALL_ITEM, {**ERROR_CALL, "error_type": "StructuredOutputError", "http_status": None, **TOKENS})   # tokens, still no finish_reason


@pytest.mark.parametrize("extra", [{}, TOKENS], ids=["without tokens", "with tokens"])
def test_a_failed_call_never_has_a_finish_reason(extra):
    failed = {**ERROR_CALL, "error_type": "StructuredOutputError", "http_status": None, **extra}
    assert accepts(LLM_CALL_ITEM, failed)
    for reason in ("STOP", "length", "", None):
        assert not accepts(LLM_CALL_ITEM, {**failed, "finish_reason": reason}), reason


def test_no_failed_call_in_the_failed_turn_fixture_has_a_finish_reason():
    calls = [c for step in FAILED_TURN["steps"] for c in step["llm_calls"] if c["outcome"] == "error"]
    assert calls and not any("finish_reason" in c for c in calls)


@pytest.mark.parametrize("key", ["error_type", "http_status", "last_http_status", "outcome"])
def test_a_failed_call_needs_its_error_fields(key):
    assert not accepts(LLM_CALL_ITEM, {k: v for k, v in ERROR_CALL.items() if k != key})


@pytest.mark.parametrize("tokens", [{"input_tokens": 100}, {"output_tokens": 20}, {"input_tokens": 100, "output_tokens": 20},
                                    {"thinking_tokens": 0, "output_tokens": 20}])
def test_the_token_fields_of_a_failed_call_are_all_or_none(tokens):
    assert not accepts(LLM_CALL_ITEM, {**ERROR_CALL, **tokens})
    assert accepts(LLM_CALL_ITEM, {**ERROR_CALL, **TOKENS})


@pytest.mark.parametrize("bad", [{"outcome": "failed"}, {"outcome": None}, {"http_status": "503"}, {"last_http_status": 1.5}, {"error_type": ""},
                                 {"error_type": None}, {"model_id": ""}, {"attempts": 0}])
def test_a_malformed_failed_call_is_rejected(bad):
    assert not accepts(LLM_CALL_ITEM, {**ERROR_CALL, **bad})


def test_the_model_id_of_a_failed_call_is_the_requested_model_and_is_never_empty():
    assert accepts(LLM_CALL_ITEM, ERROR_CALL) and not accepts(LLM_CALL_ITEM, {**ERROR_CALL, "model_id": ""})
    description = SCHEMAS["trace.schema.json"]["properties"]["steps"]["items"]["properties"]["llm_calls"]["items"]["properties"]["model_id"]["description"]
    assert "for a failed call, the model requested" in description


def test_a_tool_call_needs_called_at_result_count_and_request_id():
    assert accepts(TOOL_CALL_ITEM, TOOL_CALL)
    for key in ("called_at", "result_count", "request_id"):
        assert not accepts(TOOL_CALL_ITEM, {k: v for k, v in TOOL_CALL.items() if k != key}), f"{key} must be required"
    old_style = {k: v for k, v in TOOL_CALL.items() if k not in ("called_at", "result_count", "request_id")}
    assert not accepts(TOOL_CALL_ITEM, old_style)


@pytest.mark.parametrize("count", [1, 2, 10])
def test_a_failed_tool_call_has_a_result_count_of_zero(count):
    failed = {**TOOL_CALL, "status": "error", "error": "timeout", "result_ids": [], "request_id": None}
    assert accepts(TOOL_CALL_ITEM, {**failed, "result_count": 0})
    assert not accepts(TOOL_CALL_ITEM, {**failed, "result_count": count})


def test_request_id_is_required_but_can_be_null():
    assert accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "request_id": None, "status": "error", "error": "boom", "result_ids": [], "result_count": 0})
    for bad in (5, ["req"], {"id": 1}, True):
        assert not accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "request_id": bad})


@pytest.mark.parametrize("bad", [None, "", 5, ["req"]], ids=repr)
def test_a_successful_tool_call_needs_a_non_empty_string_request_id(bad):
    assert accepts(TOOL_CALL_ITEM, TOOL_CALL)
    assert not accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "request_id": bad})
    assert not accepts(TOOL_CALL_ITEM, {k: v for k, v in TOOL_CALL.items() if k != "request_id"})


def test_an_empty_result_list_with_a_valid_request_id_is_a_valid_successful_record():
    assert accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "result_ids": [], "result_count": 0})


@pytest.mark.parametrize("called_at", ["2026-11-17 18:05:12", "2026-11-17T18:05:12", "2026-11-17T18:05:12+01:00", "yesterday", "", None, 1763402712])
def test_called_at_must_be_a_utc_timestamp(called_at):
    assert not accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "called_at": called_at})


@pytest.mark.parametrize("count", [-1, 1.5, "1", None])
def test_result_count_is_a_non_negative_integer(count):
    assert not accepts(TOOL_CALL_ITEM, {**TOOL_CALL, "result_count": count})


@pytest.mark.parametrize("trace", TRACES, ids=TRACE_IDS)
def test_tool_call_records_are_consistent(trace):
    for step in trace["steps"]:
        for call in step["tool_calls"]:
            assert call["result_count"] >= len(call["result_ids"]), "the count includes entries without an id"
            assert call["called_at"] >= step["started_at"], "a call cannot start before its step"
            if call["status"] == "error":
                assert call["result_count"] == 0 and call["request_id"] is None and call["error"]
            else:
                assert isinstance(call["request_id"], str) and call["request_id"], "both tools answer with a request_id"


def test_rule_7_says_the_producers_of_failed_call_records_follow_in_77():
    text = (CONTRACTS / "agent_state.md").read_text(encoding="utf-8")
    rule = next(line for line in text.splitlines() if line.startswith("7. **Every model call is recorded.**"))
    assert "#77" in rule and "router records none yet" in rule


def test_the_rule_7_text_mentions_the_failed_call_record():
    text = (CONTRACTS / "agent_state.md").read_text(encoding="utf-8")
    rule = next(line for line in text.splitlines() if line.startswith("7. **Every model call is recorded.**"))
    assert "failed call record" in rule and "outcome" in rule and "http_status" in rule
