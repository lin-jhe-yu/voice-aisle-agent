"""The producers of the new trace keys (issue #83): timed_tool_call and LLMResponse.to_trace.

Contract validation alone cannot tell a record that is right from one that merely has the keys, so these tests pin the
values: called_at is a UTC time near now, result_count is the real number of entries (0 on an error), request_id is the
response's own string or null, and a successful model call says outcome "ok".
"""
import re
from datetime import datetime, timedelta, timezone

import pytest

from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.llm import FakeChatModel
from voice_aisle_agent.agent.runtime import timed_tool_call

UTC_SECONDS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
GOOD = FakeRagSearch()({"query": "volcano science kit", "top_k": 3})


def returning(reply):
    return lambda request: reply


def raising(error):
    def call(request):
        raise error
    return call


def record_for(call, id_key="doc_id"):
    return timed_tool_call("rag.search", call, {"query": "x"}, id_key)[1]


# ---- called_at ----------------------------------------------------------------------------------------------
def test_called_at_is_a_utc_timestamp_taken_when_the_call_starts():
    before = datetime.now(timezone.utc).replace(microsecond=0)
    record = record_for(returning(GOOD))
    after = datetime.now(timezone.utc)
    assert UTC_SECONDS.match(record["called_at"])
    stamp = datetime.strptime(record["called_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert before <= stamp <= after + timedelta(seconds=1)


@pytest.mark.parametrize("call", [raising(RuntimeError("boom")), returning(None), returning([1]), returning({"results": None})], ids=["raises", "none", "list", "no results"])
def test_called_at_is_set_on_an_error_too(call):
    assert UTC_SECONDS.match(record_for(call)["called_at"])


# ---- result_count ----------------------------------------------------------------------------------------------
def test_result_count_is_the_real_number_of_entries_on_success():
    assert record_for(returning(GOOD))["result_count"] == len(GOOD["results"]) == 3
    assert record_for(returning({**GOOD, "results": [], "count": 0}))["result_count"] == 0                  # empty, but ok
    assert record_for(returning(FakeWebSearch()({"query": "x"})), "url")["result_count"] == 2


def test_result_count_includes_entries_without_an_id_while_result_ids_lists_only_the_ones_that_have_one():
    reply = {**GOOD, "results": [{"doc_id": "a"}, {"score": 1}, "x", {"doc_id": 7}, {"doc_id": "b"}]}
    record = record_for(returning(reply))
    assert record["status"] == "ok" and record["result_count"] == 5 and record["result_ids"] == ["a", "b"]


@pytest.mark.parametrize("call", [raising(RuntimeError("boom")), returning(None), returning([1, 2]), returning("x"), returning({"results": None}),
                                  returning({"results": {"a": 1}}), returning({"request_id": "req-1"})],
                         ids=["raises", "none", "list", "string", "results null", "results dict", "no results key"])
def test_result_count_is_0_on_an_error(call):
    record = record_for(call)
    assert record["status"] == "error" and record["result_count"] == 0 and record["result_ids"] == []


# ---- request_id ------------------------------------------------------------------------------------------------
def test_request_id_is_the_responses_own_string():
    assert record_for(returning(GOOD))["request_id"] == GOOD["request_id"] == "req-rag-0001"
    assert record_for(returning(FakeWebSearch()({"query": "x"})), "url")["request_id"] == "req-web-0001"


@pytest.mark.parametrize("value", [None, 5, 1.5, True, ["req"], {"id": "x"}, ""], ids=repr)
def test_a_reply_whose_request_id_is_not_a_non_empty_string_is_malformed(value):
    response, record = timed_tool_call("rag.search", returning({**GOOD, "request_id": value}), {"query": "x"}, "doc_id")
    assert response is None
    assert record["status"] == "error" and record["result_count"] == 0 and record["result_ids"] == []
    assert record["request_id"] is None and "request_id" in record["error"]


def test_a_reply_with_no_request_id_key_is_malformed():
    response, record = timed_tool_call("rag.search", returning({k: v for k, v in GOOD.items() if k != "request_id"}), {"query": "x"}, "doc_id")
    assert response is None and record["status"] == "error" and "request_id" in record["error"]
    assert record["result_count"] == 0 and record["request_id"] is None


def test_the_case_from_the_review_a_result_without_a_request_id_is_not_a_successful_call():
    response, record = timed_tool_call("rag.search", returning({"results": [{"doc_id": "x"}]}), {"query": "x"}, "doc_id")
    assert response is None and record["status"] == "error" and record["result_count"] == 0 and record["request_id"] is None


def test_an_empty_result_list_with_a_valid_request_id_is_still_a_successful_call():
    record = record_for(returning({**GOOD, "results": [], "count": 0}))
    assert record["status"] == "ok" and record["result_count"] == 0 and record["request_id"] == GOOD["request_id"] and record["error"] is None


def test_request_id_is_null_on_an_error_even_when_the_bad_reply_carried_one():
    record = record_for(returning({"request_id": "req-9", "results": None}))
    assert record["status"] == "error" and record["request_id"] is None
    assert record_for(raising(RuntimeError("boom")))["request_id"] is None


def test_the_record_keeps_every_key_it_had_and_adds_exactly_three():
    record = record_for(returning(GOOD))
    assert set(record) == {"tool", "arguments", "status", "cached", "latency_ms", "result_ids", "error", "called_at", "result_count", "request_id"}


# ---- outcome of a model call -------------------------------------------------------------------------------------
def test_a_successful_model_call_says_outcome_ok_and_keeps_every_other_field():
    record = FakeChatModel(role="router").generate([{"role": "user", "content": "hi"}]).to_trace()
    assert record["outcome"] == "ok"
    assert set(record) == {"provider", "model_id", "input_tokens", "output_tokens", "thinking_tokens", "latency_ms", "attempts",
                           "finish_reason", "outcome"}
