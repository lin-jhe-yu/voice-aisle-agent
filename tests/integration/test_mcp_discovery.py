"""A7: a client can discover both MCP tools and their schemas, over the real stdio transport.

Runs the server as a subprocess with MCP_BACKEND=fixtures: no data, index, network, or key needed.
"""
import json

import jsonschema
import pytest

from voice_aisle_agent.mcp_server.client import McpToolClient, McpToolError
from voice_aisle_agent.mcp_server.contracts import tool_schema
from voice_aisle_agent.mcp_server.server import build_server, fixture_backends

EXPECTED = {"rag.search": "rag_search", "web.search": "web_search"}


@pytest.fixture(scope="module")
def stdio_client(tmp_path_factory):
    log_dir = tmp_path_factory.mktemp("logs")
    with McpToolClient(env={"MCP_BACKEND": "fixtures", "LOG_DIR": str(log_dir)}) as client:
        client.log_dir = log_dir
        yield client


def test_stdio_discovery_lists_both_tools_with_schemas(stdio_client):
    tools = {t["name"]: t for t in stdio_client.list_tools()}
    assert set(tools) == set(EXPECTED)
    for name, alias in EXPECTED.items():
        tool = tools[name]
        assert tool["alias"] == alias
        assert tool["description"]
        assert tool["input_schema"] == tool_schema(name, "request")
        assert tool["output_schema"] == tool_schema(name, "response")
        assert tool["input_schema"]["type"] == "object"
        assert "query" in tool["input_schema"]["required"]


def test_advertised_schemas_are_self_contained():
    """Clients cannot resolve our https://voice-aisle-agent.example ids, so no external $ref may remain."""
    for name in EXPECTED:
        for part in ("request", "response"):
            schema = tool_schema(name, part)
            assert "voice-aisle-agent.example" not in json.dumps(schema)
            jsonschema.Draft202012Validator.check_schema(schema)


def test_rag_output_schema_inlines_the_product_contract():
    schema = tool_schema("rag.search", "response")
    item = schema["properties"]["results"]["items"]["properties"]["product"]
    assert item == {"$ref": "#/$defs/product"}
    assert "doc_id" in schema["$defs"]["product"]["required"]


def test_stdio_calls_return_contract_valid_results(stdio_client):
    rag = stdio_client.rag_search({"query": "jigsaw puzzle", "top_k": 3})
    jsonschema.validate(rag, tool_schema("rag.search", "response"))
    assert rag["results"] and all(r["doc_id"] for r in rag["results"])

    web = stdio_client.web_search({"query": "volcano kit price"})
    jsonschema.validate(web, tool_schema("web.search", "response"))
    assert all(r["url"].startswith("https://") for r in web["results"])


def test_alias_names_are_accepted(stdio_client):
    assert stdio_client.call("rag_search", {"query": "puzzle"})["results"]


def test_invalid_request_is_an_error_result(stdio_client):
    with pytest.raises(McpToolError, match="top_k"):
        stdio_client.rag_search({"query": "puzzle", "top_k": 99})


def test_every_call_is_logged(stdio_client):
    stdio_client.web_search({"query": "logged call"})
    lines = (stdio_client.log_dir / "mcp_tool_calls.jsonl").read_text().splitlines()
    record = json.loads(lines[-1])
    assert record["tool"] == "web.search"
    assert record["request"] == {"query": "logged call"}
    assert record["status"] == "ok" and record["source"] == "fixtures"
    assert record["timestamp"].endswith("Z")
    assert record["source_urls"] and record["response"]["results"]


def test_llm_specs_use_dot_free_names(stdio_client):
    specs = stdio_client.llm_tool_specs()
    names = {s["function"]["name"] for s in specs}
    assert names == set(EXPECTED.values())
    assert all("." not in n for n in names)


def test_in_process_client_sees_the_same_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    with McpToolClient(build_server(fixture_backends())) as client:
        assert {t["name"] for t in client.list_tools()} == set(EXPECTED)
