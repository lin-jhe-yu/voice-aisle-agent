"""The fake tools can break the way the real tool and the real MCP client can (B5 PR-1).

`mode` is off by default: every existing fake behavior is unchanged. With a mode set, the fake returns a reply that
breaks the contract in one way, or raises FakeToolError (the stand-in for McpToolError of the MCP client, #62).
"""
import pytest

from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeToolError, FakeWebSearch

REQUEST = {"query": "volcano science kit", "top_k": 3}


def test_the_default_replies_are_unchanged():
    rag = FakeRagSearch()(REQUEST)
    assert set(rag) == {"request_id", "results", "applied_filters", "count", "latency_ms"} and rag["count"] == len(rag["results"]) > 0
    web = FakeWebSearch()({"query": "x"})
    assert set(web) == {"request_id", "provider", "cached", "results", "latency_ms"} and len(web["results"]) == 2


@pytest.mark.parametrize("fake", [FakeRagSearch, FakeWebSearch])
def test_an_unknown_mode_is_refused(fake):
    with pytest.raises(ValueError):
        fake(mode="nope")


def test_rag_empty_results_keep_the_rest_of_the_contract_shape():
    reply = FakeRagSearch(mode="empty")(REQUEST)
    assert reply["results"] == [] and reply["count"] == 0 and "applied_filters" in reply and "request_id" in reply


def test_rag_without_a_results_key_and_with_results_that_are_not_a_list():
    assert "results" not in FakeRagSearch(mode="no_results_key")(REQUEST)
    assert FakeRagSearch(mode="results_null")(REQUEST)["results"] is None
    assert not isinstance(FakeRagSearch(mode="results_not_a_list")(REQUEST)["results"], list)


@pytest.mark.parametrize("fake,request_", [(FakeRagSearch, REQUEST), (FakeWebSearch, {"query": "x"})])
def test_a_raising_fake_raises_the_tool_error_and_counts_the_call(fake, request_):
    tool = fake(mode="raises")
    with pytest.raises(FakeToolError):
        tool(request_)
    assert tool.calls == 1 and issubclass(FakeToolError, RuntimeError)


def test_web_empty_results_and_missing_results():
    assert FakeWebSearch(mode="empty")({"query": "x"})["results"] == []
    assert "results" not in FakeWebSearch(mode="no_results_key")({"query": "x"})
    assert FakeWebSearch(mode="results_null")({"query": "x"})["results"] is None
    assert not isinstance(FakeWebSearch(mode="results_not_a_list")({"query": "x"})["results"], list)


def test_web_null_price_and_null_availability_modes_change_only_those_fields():
    base = FakeWebSearch()({"query": "x"})["results"]
    for mode, nulled in (("null_price", {"price"}), ("null_availability", {"availability"}),
                         ("null_price_and_availability", {"price", "availability"})):
        results = FakeWebSearch(mode=mode)({"query": "x"})["results"]
        assert len(results) == len(base)
        for old, new in zip(base, results):
            assert all(new[k] is None for k in nulled)
            assert {k: v for k, v in new.items() if k not in nulled} == {k: v for k, v in old.items() if k not in nulled}


def test_the_failure_modes_make_the_retriever_report_an_error_not_crash():
    from voice_aisle_agent.agent.deps import Dependencies
    from voice_aisle_agent.agent.nodes.retriever import retriever
    state = {"user_text": "volcano science kit", "constraints": {"topic": "volcano science kit"}, "plan": {"sources": ["rag", "web"]}}
    for mode in ("no_results_key", "results_null", "results_not_a_list", "raises"):
        result = retriever(state, Dependencies(rag_search=FakeRagSearch(mode=mode), web_search=FakeWebSearch(mode=mode)))
        assert result.tool_calls[0]["status"] == "error" and result.updates["private_results"] == []
    for mode in ("empty", "null_price", "null_availability", "null_price_and_availability"):
        result = retriever(state, Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch(mode=mode)))
        assert [t["status"] for t in result.tool_calls] == ["ok", "ok"] and result.errors == []
