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


def _reply_problem(response) -> str | None:
    """Why a tool reply cannot be used, or None. Both tools answer with an object that has a `results` list."""
    if not isinstance(response, dict):
        return f"reply is not a JSON object ({type(response).__name__})"
    if not isinstance(response.get("results"), list):
        return "reply has no results list"
    request_id = response.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        return "reply has no string request_id"      # both tool contracts require one; without it the call cannot be tied to the server log
    return None


def timed_tool_call(tool: str, call: Callable[[dict], dict], arguments: dict, id_key: str) -> tuple[dict | None, dict]:
    """Run a tool and return (response or None, tool-call record for the trace). A tool failure never raises.

    A reply that is not an object with a `results` list and a string `request_id` counts as a failure too: status "error", no response. Entries
    inside `results` are not checked here (the node skips the ones it cannot use); `result_ids` lists the string ids
    of the entries that have one, so an odd entry never raises. `called_at` is the UTC time the call started, `result_count`
    the number of entries returned (0 on an error), `request_id` the reply's own string (None on an error) (docs/contracts/trace.schema.json).
    """
    called_at, t0 = utc_now(), time.perf_counter()
    try:
        response = call(arguments)
        problem = _reply_problem(response)
        if problem:
            response, status, error = None, "error", problem
        else:
            status, error = "ok", None
    except Exception as exc:  # a failed tool must not break the turn; the node reports it
        response, status, error = None, "error", f"{type(exc).__name__}: {exc}"
    results = response["results"] if response is not None else []     # one place for the error-path rule: no ids, count 0
    record = {
        "tool": tool,
        "arguments": arguments,
        "status": status,
        "cached": bool((response or {}).get("cached", False)),
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "result_ids": [e[id_key] for e in results if isinstance(e, dict) and isinstance(e.get(id_key), str)],
        "error": error,
        "called_at": called_at,
        "result_count": len(results),                    # 0 on an error; counts entries without an id too
        "request_id": response["request_id"] if response is not None else None,           # a string when the call is ok (checked above)
    }
    return response, record
