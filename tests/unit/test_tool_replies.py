"""A tool reply that breaks the contract never crashes a turn (issue #77 item 13, B5 PR-1).

Every bad reply becomes status "error" in the tool-call record and a matching message in the step's errors. The turn
goes on with no results from that tool; a bad web reply never removes valid private results. Nothing ungrounded
reaches the answer. The real MCP server already turns invalid replies into error results; this is the second wall.
"""
import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.graph import build_graph, run_turn
from voice_aisle_agent.agent.nodes.answerer import NO_MATCH
from voice_aisle_agent.agent.nodes.retriever import retriever
from voice_aisle_agent.agent.runtime import timed_tool_call

GOOD_RAG = FakeRagSearch()({"query": "volcano science kit", "top_k": 3})
GOOD_WEB = FakeWebSearch()({"query": "volcano science kit"})
PRODUCT = GOOD_RAG["results"][0]
WEB_ENTRY = GOOD_WEB["results"][0]


def without(reply, key):
    return {k: v for k, v in reply.items() if k != key}


def returning(reply):
    return lambda request: reply


def raising(error):
    def call(request):
        raise error
    return call


def run(rag=None, web=None, sources=("rag", "web"), topic="volcano science kit"):
    deps = Dependencies(rag_search=rag or FakeRagSearch(), web_search=web or FakeWebSearch())
    state = {"user_text": topic, "constraints": {"topic": topic}, "plan": {"sources": list(sources)}}
    return retriever(state, deps)


# Replies that used to crash the retriever, plus the ones that already worked.
BAD_RAG_REPLIES = {
    "no results key": without(GOOD_RAG, "results"),
    "results null": {**GOOD_RAG, "results": None},
    "results a dict": {**GOOD_RAG, "results": {"a": 1}},
    "results a string": {**GOOD_RAG, "results": "abc"},
    "reply None": None,
    "reply a list": [1, 2],
    "reply a string": "oops",
    "reply an int": 7,
}
BAD_WEB_REPLIES = {
    "no results key": without(GOOD_WEB, "results"),
    "results null": {**GOOD_WEB, "results": None},
    "results a string": {**GOOD_WEB, "results": "abc"},
    "reply None": None,
    "reply a list": [1],
    "reply a string": "oops",
}


@pytest.mark.parametrize("name", BAD_RAG_REPLIES)
def test_a_bad_rag_reply_is_an_error_with_no_results_and_never_raises(name):
    result = run(rag=returning(BAD_RAG_REPLIES[name]), sources=("rag",))
    record = result.tool_calls[0]
    assert record["tool"] == "rag.search" and record["status"] == "error" and record["error"]
    assert result.errors == [f"rag.search failed: {record['error']}"]          # the record and the message cannot disagree
    assert result.updates["private_results"] == [] and result.updates["live_results"] == []
    assert record["result_ids"] == []


@pytest.mark.parametrize("name", BAD_WEB_REPLIES)
def test_a_bad_web_reply_is_an_error_and_never_removes_the_private_results(name):
    result = run(web=returning(BAD_WEB_REPLIES[name]))
    rag_record, web_record = result.tool_calls
    assert rag_record["status"] == "ok" and web_record["status"] == "error" and web_record["error"]
    assert result.errors == [f"web.search failed: {web_record['error']}"]
    assert len(result.updates["private_results"]) == len(GOOD_RAG["results"]) > 0
    assert result.updates["live_results"] == [] and result.updates["reconciled"] == []


def test_a_tool_that_raises_is_still_an_error_with_the_same_message_shape():
    result = run(rag=raising(RuntimeError("boom")), sources=("rag",))
    assert result.tool_calls[0]["status"] == "error" and result.errors == ["rag.search failed: RuntimeError: boom"]
    result = run(web=raising(RuntimeError("boom")))
    assert [t["status"] for t in result.tool_calls] == ["ok", "error"] and len(result.updates["private_results"]) > 0


def test_empty_results_are_not_an_error():
    result = run(rag=returning({**GOOD_RAG, "results": [], "count": 0}), sources=("rag",))
    assert result.tool_calls[0]["status"] == "ok" and result.errors == [] and result.updates["private_results"] == []
    result = run(web=returning({**GOOD_WEB, "results": []}))
    assert [t["status"] for t in result.tool_calls] == ["ok", "ok"] and result.errors == []


def test_a_web_result_with_null_price_and_null_availability_is_kept():
    entry = {**WEB_ENTRY, "price": None, "availability": None}
    result = run(web=returning({**GOOD_WEB, "results": [entry]}))
    assert result.updates["live_results"] == [entry] and result.errors == []
    assert [r["resolution"] for r in result.updates["reconciled"]] == ["live price unknown"]       # nothing was compared


# ---- entries that miss a field are skipped, with a note ---------------------------------------
RAG_ENTRY_PROBLEMS = {
    "no doc_id": {"score": 0.5, "product": PRODUCT["product"]},
    "no product": {"doc_id": "x", "score": 0.5},
    "no score": {"doc_id": "x", "product": PRODUCT["product"]},
    "an entry that is a string": "x",
    "an entry that is None": None,
    "product a string": {"doc_id": "x", "score": 0.5, "product": "x"},
    "product without a title": {"doc_id": "x", "score": 0.5, "product": {"doc_id": "x"}},
    "doc_id not a string": {"doc_id": 5, "score": 0.5, "product": PRODUCT["product"]},
}


@pytest.mark.parametrize("name", RAG_ENTRY_PROBLEMS)
def test_a_rag_entry_that_misses_a_field_is_skipped_with_a_note_and_the_good_ones_stay(name):
    reply = {**GOOD_RAG, "results": [RAG_ENTRY_PROBLEMS[name], *GOOD_RAG["results"]]}
    result = run(rag=returning(reply), sources=("rag",))
    assert result.updates["private_results"] == GOOD_RAG["results"]
    assert result.tool_calls[0]["status"] == "ok"
    assert set(r["doc_id"] for r in GOOD_RAG["results"]) <= set(result.tool_calls[0]["result_ids"])   # the record lists what the tool returned
    assert len(result.errors) == 1 and result.errors[0].startswith("retriever: skipped rag.search result 1")


WEB_ENTRY_PROBLEMS = {
    "no url": without(WEB_ENTRY, "url"),
    "no title": without(WEB_ENTRY, "title"),
    "no retrieved_at": without(WEB_ENTRY, "retrieved_at"),
    "price a string": {**WEB_ENTRY, "price": "12"},
    "an entry that is a string": "x",
    "url not a string": {**WEB_ENTRY, "url": 5},
}


@pytest.mark.parametrize("name", WEB_ENTRY_PROBLEMS)
def test_a_web_entry_that_misses_a_field_is_skipped_with_a_note(name):
    other = {**WEB_ENTRY, "url": "https://example.test/other", "title": "Another page"}
    reply = {**GOOD_WEB, "results": [WEB_ENTRY_PROBLEMS[name], other]}
    result = run(web=returning(reply))
    assert result.updates["live_results"] == [other]
    assert len(result.errors) == 1 and result.errors[0].startswith("retriever: skipped web.search result 1")
    assert len(result.updates["private_results"]) > 0


# ---- timed_tool_call on its own ----------------------------------------------------------------------
@pytest.mark.parametrize("reply", [None, [], "x", 3, {}, {"results": None}, {"results": {}}, {"results": "x"}])
def test_timed_tool_call_never_raises_and_marks_a_bad_reply_as_an_error(reply):
    response, record = timed_tool_call("rag.search", returning(reply), {"query": "x"}, "doc_id")
    assert response is None and record["status"] == "error" and record["error"] and record["result_ids"] == []


def test_timed_tool_call_reads_ids_without_raising_on_odd_entries():
    reply = {"request_id": "req-1", "results": [{"doc_id": "a"}, {"score": 1}, "x", None, {"doc_id": 7}, {"doc_id": "b"}]}
    response, record = timed_tool_call("rag.search", returning(reply), {"query": "x"}, "doc_id")
    assert response == reply and record["status"] == "ok" and record["result_ids"] == ["a", "b"]


def test_timed_tool_call_keeps_the_cached_flag_and_the_error_of_a_raising_tool():
    response, record = timed_tool_call("web.search", returning({**GOOD_WEB, "cached": True}), {"query": "x"}, "url")
    assert record["cached"] is True and record["status"] == "ok"
    response, record = timed_tool_call("web.search", raising(ValueError("bad")), {"query": "x"}, "url")
    assert response is None and record["status"] == "error" and record["error"] == "ValueError: bad"


# ---- through the whole graph: nothing ungrounded reaches the user -----------------------------------
def turn(rag, web=None, text="a volcano science kit for a 9 year old"):
    deps = Dependencies(rag_search=rag, web_search=web or FakeWebSearch())
    return run_turn(build_graph(deps), deps, user_text=text, conversation_id="c1")


@pytest.mark.parametrize("name", BAD_RAG_REPLIES)
def test_a_bad_rag_reply_gives_a_no_match_answer_and_a_full_trace(name):
    trace = turn(returning(BAD_RAG_REPLIES[name]))
    answer = trace["answer"]
    assert answer["text"] == NO_MATCH and answer["comparison_table"] == [] and answer["citations"] == []
    assert [s["node"] for s in trace["steps"]][0] == "guard_in" and [s["node"] for s in trace["steps"]][-1] == "guard_out"
    assert any(e.startswith("rag.search failed:") for e in trace["errors"])


@pytest.mark.parametrize("name", BAD_WEB_REPLIES)
def test_a_bad_web_reply_still_gives_the_private_answer(name):
    trace = turn(FakeRagSearch(), returning(BAD_WEB_REPLIES[name]), text="a volcano science kit that is in stock right now")
    answer = trace["answer"]
    assert answer["comparison_table"] and all(c["type"] == "private" for c in answer["citations"])
    assert any(e.startswith("web.search failed:") for e in trace["errors"])
