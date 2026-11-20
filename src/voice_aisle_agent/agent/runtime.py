"""Small helpers that turn a node function into a LangGraph node that also writes the trace step."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class StepResult:
    """What a node reports besides its state updates; the runtime writes it into the trace step."""

    updates: dict = field(default_factory=dict)
    summary: str = ""
    output: dict = field(default_factory=dict)
    tool_calls: list = field(default_factory=list)
    llm_calls: list = field(default_factory=list)
    prompt: dict | None = None
    guard: dict | None = None
    errors: list = field(default_factory=list)


def make_node(name: str, fn: Callable[[dict, Any], StepResult], deps: Any) -> Callable[[dict], dict]:
    def node(state: dict) -> dict:
        started_at, t0 = utc_now(), time.perf_counter()
        result = fn(state, deps)
        latency_ms = int((time.perf_counter() - t0) * 1000)
        record = {
            "index": len(state.get("steps", [])),
            "node": name,
            "started_at": started_at,
            "latency_ms": latency_ms,
            "summary": result.summary,
            "output": result.output,
            "tool_calls": result.tool_calls,
            "prompt": result.prompt,
            "llm_calls": result.llm_calls,
            "guard": result.guard,
        }
        return {**result.updates, "steps": [record], "errors": list(result.errors)}

    return node


def timed_tool_call(tool: str, call: Callable[[dict], dict], arguments: dict, id_key: str) -> tuple[dict | None, dict]:
    """Run a tool and return (response or None, tool-call record for the trace). A tool failure never raises."""
    t0 = time.perf_counter()
    try:
        response = call(arguments)
        status, error = "ok", None
    except Exception as exc:  # a failed tool must not break the turn; the node reports it
        response, status, error = None, "error", f"{type(exc).__name__}: {exc}"
    record = {
        "tool": tool,
        "arguments": arguments,
        "status": status,
        "cached": bool((response or {}).get("cached", False)),
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "result_ids": [r[id_key] for r in (response or {}).get("results", [])],
        "error": error,
    }
    return response, record
