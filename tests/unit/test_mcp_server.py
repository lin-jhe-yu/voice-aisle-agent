"""Unit tests for the MCP server core: validation, error results, and the call log."""
import json

import pytest

from voice_aisle_agent.mcp_server import calllog
from voice_aisle_agent.mcp_server.server import Backend, execute_tool, fixture_backends, load_backends
from voice_aisle_agent.mcp_server.tools import fixture_backends as fx
from voice_aisle_agent.mcp_server.tools.rag_filters import applied_rag_filters


@pytest.fixture(autouse=True)
def log_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    return tmp_path


def test_ok_call_returns_structured_content_and_logs():
    result = execute_tool(fixture_backends(), "rag.search", {"query": "puzzle"})
    assert not result.is_error
    assert json.loads(result.content[0].text) == result.structured_content
    [record] = calllog.read_records()
    assert record["status"] == "ok" and record["tool"] == "rag.search"


def test_backend_breaking_the_contract_is_caught():
    bad = {"rag.search": Backend("broken", lambda req: {"results": "nope"}), "web.search": None}
    result = execute_tool(bad, "rag.search", {"query": "puzzle"})
    assert result.is_error and "breaks the contract" in result.content[0].text
    assert calllog.read_records()[-1]["status"] == "invalid_response"


def test_backend_exception_becomes_error_result():
    def boom(request):
        raise TimeoutError("upstream timed out")

    result = execute_tool({"web.search": Backend("x", boom)}, "web.search", {"query": "a"})
    assert result.is_error and "TimeoutError" in result.content[0].text
    assert calllog.read_records()[-1]["error"].endswith("upstream timed out")


def test_unknown_tool_is_rejected():
    result = execute_tool(fixture_backends(), "shell.exec", {"cmd": "ls"})
    assert result.is_error and "Unknown tool" in result.content[0].text


def test_unknown_backend_mode_is_rejected():
    with pytest.raises(ValueError, match="MCP_BACKEND"):
        load_backends("nonsense")


def test_fixture_filters_exclude_flagged_and_respect_price_and_age():
    filters = applied_rag_filters({"max_price": 15, "child_age_years": 5})
    response = fx.rag_search({"query": "toy", "top_k": 20, "filters": {"max_price": 15, "child_age_years": 5}})
    assert response["applied_filters"] == filters
    for r in response["results"]:
        p = r["product"]
        assert p["price"] is not None and p["price"] <= 15
        assert p["min_age_years"] is None or p["min_age_years"] <= 5
        assert not p["price_outlier"] and not p["price_missing"]
