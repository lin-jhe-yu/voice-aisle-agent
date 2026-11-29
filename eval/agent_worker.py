"""Serve the shopping graph over JSON Lines with a persistent fixture-backed MCP session."""

from __future__ import annotations

import json
import os
import sys
import traceback
from copy import copy, deepcopy
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from voice_aisle_agent.agent.deps import Dependencies


_TOOL_METADATA = ("called_at", "result_count", "request_id", "latency_ms", "cached")


class EvidenceError(ValueError):
    """The graph's retrieval trace cannot be reconciled with this turn's tool calls."""


def _retrieval(doc_id: str, row: dict) -> dict | None:
    product, score = row.get("product"), row.get("score")
    if not isinstance(product, dict) or product.get("doc_id") != doc_id:
        return None
    if type(score) not in (int, float) or not 0 <= score <= 1:
        return None
    try:
        chunk = json.dumps(product, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return None
    return {"source": doc_id, "chunk": chunk, "score": score}


def _tool_result(call: dict) -> dict:
    """Use the same error code and correlation metadata for the worker log and judge."""
    result = {"status": call["status"], "result_ids": call["result_ids"],
              "error": "tool_error" if call["status"] == "error" else None}
    result.update((field, call[field]) for field in _TOOL_METADATA)
    return result


def _agent_response(trace: dict, rag_batches: list) -> dict:
    """Join each traced RAG call to its captured reply, retaining first-seen evidence."""
    tools = []
    retrievals = []
    seen = set()
    rag_index = 0
    for step in trace["steps"]:
        for call in step["tool_calls"]:
            ids = call["result_ids"]
            result = _tool_result(call)
            tools.append({
                "name": call["tool"],
                "args": call["arguments"],
                "result": result,
            })
            if call["tool"] != "rag.search":
                continue
            if rag_index >= len(rag_batches):
                raise EvidenceError("A traced RAG call has no corresponding tool response.")
            rows = rag_batches[rag_index]
            rag_index += 1
            if call["status"] == "error":
                if ids:
                    raise EvidenceError("A failed RAG call has traced result IDs.")
                continue
            first_usable = {}
            for row in rows or ():
                if not isinstance(row, dict):
                    continue
                row_id = row.get("doc_id")
                if isinstance(row_id, str) and row_id not in first_usable:
                    evidence = _retrieval(row_id, row)
                    if evidence is not None:
                        first_usable[row_id] = evidence
            gaps = []
            for doc_id in dict.fromkeys(ids):
                evidence = first_usable.get(doc_id)
                if evidence is None:
                    gaps.append(doc_id)
                elif doc_id not in seen:
                    retrievals.append(evidence)
                # A later call must not replace an unsupported first observation.
                seen.add(doc_id)
            if gaps:
                result["evidence_gaps"] = gaps
    if rag_index != len(rag_batches):
        raise EvidenceError("A captured RAG call is missing from the trace.")
    return {"text": trace["answer"]["text"], "tools_called": tools, "retrievals": retrievals}


class EvidenceAgent:
    """Capture the responses returned by the tools of a shopping conversation."""

    def __init__(self, dependencies: Dependencies) -> None:
        from voice_aisle_agent.agent.conversation import Conversation

        self._rag = dependencies.rag_search
        self._batches: list = []
        self._allowed = False
        self._constraints: dict | None = None
        self._initial = Conversation(
            replace(dependencies, rag_search=self._capture_rag),
            overrides={"router": self._route},
        )
        self.conversation = copy(self._initial)

    def _route(self, state, deps):
        from voice_aisle_agent.agent.nodes.router import router

        # The graph only enters this node after guard_in has allowed the text.
        self._allowed = True
        result = router(state, deps)
        self._constraints = result.updates["constraints"]
        return result

    def _capture_rag(self, request: dict) -> dict:
        # Count failed calls too so a later success cannot be joined to the wrong call.
        self._batches.append(None)
        result = self._rag(request)
        if isinstance(result, dict) and isinstance(result.get("results"), list):
            self._batches[-1] = deepcopy(result["results"])
        return result

    def reset(self) -> None:
        self._batches.clear()
        self.conversation = copy(self._initial)
        self.conversation.conversation_id = f"conv-{self.conversation.deps.new_id()}"

    def turn(self, message: str) -> dict:
        self._batches.clear()
        conv = self.conversation
        turn_index = conv.turn_index
        history = conv.messages
        self._allowed = False
        self._constraints = None
        try:
            trace = conv.ask(message)
            _log_tool_calls(trace)
            return _agent_response(trace, self._batches)
        except Exception as exc:
            # The Harness counts the turn even when the graph or the evidence exporter fails.
            # Do not copy raw text unless this turn actually passed guard_in.
            conv.turn_index = turn_index + 1
            if self._allowed:
                reason = "evidence error" if isinstance(exc, EvidenceError) else "turn error"
                conv.messages = [*history, {"role": "user", "content": message},
                                 {"role": "assistant", "content": f"[No answer delivered: {reason}.]"}]
                if self._constraints is not None:
                    conv.memory_constraints = dict(self._constraints)
                    conv.memory_turn = turn_index
                else:
                    # Only a completed router step establishes a new memory_turn.
                    from voice_aisle_agent.agent.nodes.router import parse_constraints

                    try:
                        conv.memory_constraints = {**conv.memory_constraints, **parse_constraints(message)}
                    except Exception:
                        # Recovery is best effort. Retain prior constraints and re-raise the turn's original error.
                        pass
            raise


def _log_tool_calls(trace: dict) -> None:
    # Keep correlation and timing even when evidence validation rejects the turn.
    # Keep requests and result IDs here. Full response rows belong in the MCP audit.
    for step in trace["steps"]:
        for call in step["tool_calls"]:
            record = {
                "event": "tool_call", "trace_id": trace["trace_id"], "tool": call["tool"],
                "arguments": call["arguments"], **_tool_result(call),
            }
            print(json.dumps(record), file=sys.stderr, flush=True)


def _failure(op: str, code: str, exc: Exception) -> dict:
    # Traceback frames locate the failure without serializing arguments or exception text.
    frames = [f"{Path(frame.f_code.co_filename).name}:{line}:{frame.f_code.co_name}"
              for frame, line in traceback.walk_tb(exc.__traceback__)]
    print(json.dumps({
        "event": "worker_error", "op": op, "error": code,
        "exception_type": type(exc).__name__, "frames": frames,
    }), file=sys.stderr, flush=True)
    return {"ok": False, "error": code}


def serve(incoming, outgoing) -> None:
    from voice_aisle_agent.agent.deps import Dependencies
    from voice_aisle_agent.mcp_server.client import McpToolClient

    # The smoke adapter selects fixture data before it starts this stdio worker.
    with McpToolClient() as client:
        worker = EvidenceAgent(Dependencies(rag_search=client.rag_search, web_search=client.web_search))
        _serve_requests(worker, incoming, outgoing)


def _serve_requests(worker: EvidenceAgent, incoming, outgoing) -> None:
    for line in incoming:
        op = "parse"
        try:
            request = json.loads(line)
            op = request.get("op") if isinstance(request, dict) else None
            response = {"ok": True}
            if op == "turn" and isinstance(request.get("message"), str):
                response["response"] = worker.turn(request["message"])
            elif op == "reset":
                worker.reset()
            elif op != "close":
                # Unknown op values can themselves contain arbitrary user input.
                op = "request"
                raise ValueError("Invalid worker request.")
        except EvidenceError as exc:
            response = _failure("turn", "evidence_error", exc)
        except Exception as exc:
            code = {"parse": "invalid_request", "request": "invalid_request",
                    "turn": "turn_error"}.get(op, "worker_error")
            response = _failure(op, code, exc)
        print(json.dumps(response, ensure_ascii=False), file=outgoing, flush=True)
        if op == "close":
            break


if __name__ == "__main__":
    # Protect the JSON Lines stream before importing the agent or any provider.
    # Native libraries and subprocesses can write straight to descriptor 1.
    with os.fdopen(os.dup(1), "w", encoding="utf-8") as protocol_output:
        os.dup2(2, 1)
        try:
            serve(sys.stdin, protocol_output)
        except Exception as exc:
            _failure("worker", "worker_error", exc)
            sys.exit(1)
