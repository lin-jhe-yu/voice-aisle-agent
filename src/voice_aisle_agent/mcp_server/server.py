"""MCP server exposing the two tools of the assistant: rag.search and web.search.

Run it with `python -m voice_aisle_agent.mcp_server` (stdio, the default) or `make mcp`.
The agent starts it as a subprocess through `voice_aisle_agent.mcp_server.client.McpToolClient`.

What the server guarantees for every call:
1. Discovery: `tools/list` returns both tools with the input and output JSON Schemas taken from
   docs/contracts/ (see contracts.py).
2. The request is validated against the contract before the backend runs; an invalid request is an
   error result, not an exception.
3. The response is validated against the contract before it leaves the server; a backend that breaks
   the contract produces an error result instead of bad data.
4. Every call (success or error) is logged with request, response, timestamp, latency, and source
   (calllog.py).

Backends are chosen with MCP_BACKEND: `fixtures` serves the invented products in fixtures/ and needs no
data, index, or key; `real` uses products.parquet and the vector index (B1) and the search API (B2).
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from . import calllog
from .contracts import TOOL_CONTRACTS, canonical_tool_name, tool_schema, validation_errors

SERVER_NAME = "voice-aisle-agent-tools"
SERVER_VERSION = "0.1.0"

logger = logging.getLogger("voice_aisle_agent.mcp_server")


@dataclass(frozen=True)
class Backend:
    source: str                      # recorded in the log, for example "fixtures" or "serper"
    call: Callable[[dict], dict]     # request dict -> response dict (contract shape)


def fixture_backends() -> dict[str, Backend]:
    from .tools import fixture_backends as fx

    return {"rag.search": Backend("fixtures", fx.rag_search), "web.search": Backend("fixtures", fx.web_search)}


def real_backends() -> dict[str, Backend]:
    """rag.search on the real index (B1) and web.search on the search API (B2)."""
    from .tools.rag_search import RagSearch
    from .tools.web_search import WebSearch

    rag = RagSearch()
    web = WebSearch()
    return {"rag.search": Backend(rag.source, rag), "web.search": Backend(web.source, web)}


BACKEND_FACTORIES: dict[str, Callable[[], dict[str, Backend]]] = {
    "fixtures": fixture_backends,
    "real": real_backends,
}


def load_backends(mode: str | None = None) -> dict[str, Backend]:
    mode = (mode or os.environ.get("MCP_BACKEND") or "fixtures").strip().lower()
    if mode not in BACKEND_FACTORIES:
        raise ValueError(f"Unknown MCP_BACKEND {mode!r}; choose one of {sorted(BACKEND_FACTORIES)}")
    return BACKEND_FACTORIES[mode]()


def list_tool_definitions() -> list[types.Tool]:
    """The tools as advertised by discovery (also used by tests and the README)."""
    return [
        types.Tool(
            name=c.name,
            title=c.title,
            description=c.description,
            input_schema=tool_schema(c.name, "request"),
            output_schema=tool_schema(c.name, "response"),
            annotations=types.ToolAnnotations(
                title=c.title,
                read_only_hint=True,
                destructive_hint=False,
                idempotent_hint=True,
                open_world_hint=c.name == "web.search",
            ),
            meta={"voice-aisle-agent/alias": c.alias},
        )
        for c in TOOL_CONTRACTS.values()
    ]


def _error_result(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(text=message)], is_error=True)


def execute_tool(backends: dict[str, Backend], name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
    """Validate, run, validate, log. Synchronous so it can run in a worker thread."""
    name = canonical_tool_name(name)
    request = arguments or {}
    started = time.perf_counter()
    record: dict[str, Any] = {
        "call_id": uuid.uuid4().hex,
        "timestamp": calllog.utc_now(),
        "tool": name,
        "request": request,
    }

    def finish(status: str, *, response: Any = None, error: str | None = None, source: str | None = None):
        record.update(
            status=status,
            source=source,
            latency_ms=int((time.perf_counter() - started) * 1000),
            response=response,
            error=error,
            source_urls=calllog.source_urls(response),
        )
        calllog.write_record(record)
        logger.info("%s %s %s in %d ms", name, status, error or "", record["latency_ms"])

    if name not in TOOL_CONTRACTS:
        finish("error", error=f"unknown tool {name!r}")
        return _error_result(f"Unknown tool {name!r}. Available: {', '.join(TOOL_CONTRACTS)}")
    backend = backends[name]

    problems = validation_errors(name, "request", request)
    if problems:
        message = f"Invalid {name} request: " + "; ".join(problems)
        finish("invalid_request", error=message, source=backend.source)
        return _error_result(message)

    try:
        response = backend.call(request)
    except Exception as exc:  # the backend failed; report it to the agent instead of crashing the server
        message = f"{name} failed: {type(exc).__name__}: {exc}"
        finish("error", error=message, source=backend.source)
        return _error_result(message)

    response["latency_ms"] = int((time.perf_counter() - started) * 1000)
    problems = validation_errors(name, "response", response)
    if problems:
        message = f"{name} backend returned a response that breaks the contract: " + "; ".join(problems)
        finish("invalid_response", response=response, error=message, source=backend.source)
        return _error_result(message)

    finish("ok", response=response, source=backend.source)
    return types.CallToolResult(
        content=[types.TextContent(text=json.dumps(response, ensure_ascii=False))],
        structured_content=response,
    )


def build_server(backends: dict[str, Backend] | None = None) -> Server:
    backends = backends if backends is not None else load_backends()
    tools = list_tool_definitions()

    async def on_list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=tools)

    async def on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        # Backends do blocking I/O (vector search, HTTP); keep the event loop free.
        return await anyio.to_thread.run_sync(execute_tool, backends, params.name, params.arguments)

    return Server(
        SERVER_NAME,
        version=SERVER_VERSION,
        title="Voice Aisle Agent tools",
        instructions=(
            "Two read-only tools. rag.search answers from the private product catalog and returns doc_ids "
            "to cite. web.search returns live results from allow-listed domains with source URLs to cite."
        ),
        on_list_tools=on_list_tools,
        on_call_tool=on_call_tool,
    )


async def serve_stdio(server: Server) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def log_level() -> str:
    """MCP_LOG_LEVEL, or INFO when it is unset or empty (.env.example ships the line empty)."""
    return (os.environ.get("MCP_LOG_LEVEL") or "").strip().upper() or "INFO"


def main() -> None:
    # faiss and torch each ship their own OpenMP runtime; on macOS two runtimes in one process
    # segfault on the first multi-threaded call. One query embedding needs one thread anyway.
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    logging.basicConfig(
        stream=sys.stderr,  # stdout is the protocol channel on stdio
        level=log_level(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    transport = (os.environ.get("MCP_TRANSPORT") or "stdio").lower()
    if transport != "stdio":
        raise SystemExit(f"MCP_TRANSPORT={transport!r} is not supported yet; use stdio")
    server = build_server()
    logger.info("starting %s on stdio, backend=%s", SERVER_NAME, os.environ.get("MCP_BACKEND") or "fixtures")
    anyio.run(serve_stdio, server)


if __name__ == "__main__":
    main()
