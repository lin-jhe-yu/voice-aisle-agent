"""Synchronous MCP client for the agent: starts the tool server over stdio and calls its tools.

The LangGraph nodes take tools as plain functions `request dict -> response dict` (agent/deps.py), so
this client exposes exactly that:

    with McpToolClient() as tools:
        tools.list_tools()                         # discovery: names, aliases, schemas
        tools.rag_search({"query": "puzzle for a 6 year old", "filters": {"max_price": 20}})
        tools.web_search({"query": "Ravensburger 300 piece puzzle price"})

The async MCP session lives in a background event loop (an anyio blocking portal), so the agent code
stays synchronous. A tool error result is raised as `McpToolError`, so the retriever's error handling
records it in the trace.

The server subprocess receives only the environment variables it needs (see SERVER_ENV_*), never the
LLM keys.
"""
from __future__ import annotations

import os
import sys
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from anyio.from_thread import BlockingPortal, start_blocking_portal
from mcp import Client, StdioServerParameters

from .contracts import REPO_ROOT, TOOL_CONTRACTS, canonical_tool_name

SERVER_ENV_PREFIXES = ("MCP_", "SEARCH_", "WEB_SEARCH_", "RAG_", "HF_", "OMP_", "KMP_")
SERVER_ENV_NAMES = (
    "LOG_DIR", "DATA_DIR", "INDEX_DIR", "EMBEDDING_MODEL", "CONTRACTS_DIR",
    "TRANSFORMERS_OFFLINE", "SENTENCE_TRANSFORMERS_HOME", "VIRTUAL_ENV",
)


class McpToolError(RuntimeError):
    """The server answered a tool call with an error result."""


def server_environment(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items()
        if k in SERVER_ENV_NAMES or k.startswith(SERVER_ENV_PREFIXES)
    }
    env.update(extra or {})
    # Make the package importable in the subprocess even when the editable install's .pth file is
    # skipped (Python 3.13 ignores .pth files that macOS has flagged hidden).
    src_root = str(Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src_root, os.environ.get("PYTHONPATH")) if p)
    return env


def stdio_parameters(env: dict[str, str] | None = None) -> StdioServerParameters:
    """How to launch the server: the current Python running `-m voice_aisle_agent.mcp_server`."""
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "voice_aisle_agent.mcp_server"],
        env=server_environment(env),
        cwd=str(REPO_ROOT),
    )


def _tool_info(tool: Any) -> dict[str, Any]:
    meta = tool.meta or {}
    return {
        "name": tool.name,
        "alias": meta.get("voice-aisle-agent/alias"),
        "title": tool.title,
        "description": tool.description,
        "input_schema": tool.input_schema,
        "output_schema": tool.output_schema,
    }


class McpToolClient(AbstractContextManager):
    """Blocking facade over an MCP `Client` session. Use it as a context manager."""

    def __init__(self, server: Any = None, *, env: dict[str, str] | None = None, timeout_s: float = 60.0):
        # `server` may be an in-process lowlevel Server (tests) or StdioServerParameters; default: stdio.
        self._server = server if server is not None else stdio_parameters(env)
        self._timeout_s = timeout_s
        self._portal_cm = None
        self._portal: BlockingPortal | None = None
        self._client_cm = None
        self._client: Client | None = None

    # -- lifecycle -------------------------------------------------------------------------------
    def __enter__(self) -> "McpToolClient":
        self._portal_cm = start_blocking_portal()
        self._portal = self._portal_cm.__enter__()
        try:
            self._client_cm = self._portal.wrap_async_context_manager(
                Client(self._server, read_timeout_seconds=self._timeout_s)
            )
            self._client = self._client_cm.__enter__()
        except BaseException:
            self._portal_cm.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self._client_cm is not None:
                self._client_cm.__exit__(*exc)
        finally:
            self._client = self._client_cm = None
            if self._portal_cm is not None:
                self._portal_cm.__exit__(None, None, None)
            self._portal = self._portal_cm = None

    def _require(self) -> tuple[BlockingPortal, Client]:
        if self._portal is None or self._client is None:
            raise RuntimeError("McpToolClient is not open; use it in a `with` block")
        return self._portal, self._client

    # -- discovery -------------------------------------------------------------------------------
    def list_tools(self) -> list[dict[str, Any]]:
        portal, client = self._require()
        result = portal.call(client.list_tools)
        return [_tool_info(t) for t in result.tools]

    def llm_tool_specs(self) -> list[dict[str, Any]]:
        """Function-calling specs (OpenAI-style) with dot-free aliases, built from discovery.

        Some providers reject dots in function names, so the LLM sees `rag_search`/`web_search`;
        `call()` maps the alias back to the MCP name.
        """
        return [
            {
                "type": "function",
                "function": {
                    "name": t["alias"] or t["name"],
                    "description": t["description"],
                    "parameters": t["input_schema"],
                },
            }
            for t in self.list_tools()
        ]

    # -- calls ------------------------------------------------------------------------------------
    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a tool by MCP name or alias; return the structured response or raise McpToolError."""
        portal, client = self._require()
        name = canonical_tool_name(name)
        try:
            result = portal.call(client.call_tool, name, arguments)
        except Exception as exc:  # transport failure, for example the server process died
            raise McpToolError(f"{name} could not be called: {type(exc).__name__}: {exc}") from exc
        if result.is_error:
            text = " ".join(getattr(c, "text", "") for c in result.content)
            raise McpToolError(text or f"{name} returned an error")
        if not isinstance(result.structured_content, dict):
            raise McpToolError(f"{name} returned no structured content")
        return result.structured_content

    def rag_search(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.call("rag.search", request)

    def web_search(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.call("web.search", request)


__all__ = ["McpToolClient", "McpToolError", "stdio_parameters", "TOOL_CONTRACTS"]
