"""Run the project's A8 shopping graph with its offline fixture tools over JSON Lines."""

from __future__ import annotations

import json
import sys
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch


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


def _agent_response(trace: dict, rag_batches: list) -> dict:
    """Join each traced RAG call to its captured reply, retaining first-seen evidence."""
    tools = []
    retrievals = []
    seen = set()
    rag_index = 0
    for step in trace["steps"]:
        for call in step["tool_calls"]:
            ids = call["result_ids"]
            result = {"status": call["status"], "result_ids": ids, "error": call["error"]}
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
            first_rows = {}
            for row in rows or ():
                if isinstance(row, dict) and isinstance(row.get("doc_id"), str):
                    first_rows.setdefault(row["doc_id"], row)
            gaps = []
            for doc_id in dict.fromkeys(ids):
                evidence = _retrieval(doc_id, first_rows.get(doc_id, {}))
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
        self._rag = dependencies.rag_search
        self._batches: list = []
        self._deps = replace(dependencies, rag_search=self._capture_rag)
        self.reset()

    def _capture_rag(self, request: dict) -> dict:
        # Count failed calls too so a later success cannot be joined to the wrong call.
        self._batches.append(None)
        result = self._rag(request)
        self._batches[-1] = deepcopy(result["results"])
        return result

    def reset(self) -> None:
        self._batches.clear()
        self.conversation = Conversation(self._deps)

    def turn(self, message: str) -> dict:
        self._batches.clear()
        trace = self.conversation.ask(message)
        return _agent_response(trace, self._batches)


class FixtureAgent(EvidenceAgent):
    """Use the same evidence capture with the A8 fixture tools for the B13 smoke run."""

    def __init__(self) -> None:
        super().__init__(Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch()))


def serve(incoming, outgoing) -> None:
    worker = FixtureAgent()
    for line in incoming:
        close = False
        try:
            request = json.loads(line)
            op = request.get("op") if isinstance(request, dict) else None
            response = {"ok": True}
            if op == "turn" and isinstance(request.get("message"), str):
                response["response"] = worker.turn(request["message"])
            elif op == "reset":
                worker.reset()
            elif op == "close":
                close = True
            else:
                response = {"ok": False, "error": "Invalid worker request."}
        except EvidenceError as exc:
            response = {"ok": False, "error": str(exc)}
        except Exception:
            # Do not send exception messages, raw tool output or provider details over IPC.
            response = {"ok": False, "error": "Shopping worker could not complete the request."}
        print(json.dumps(response, ensure_ascii=False), file=outgoing, flush=True)
        if close:
            break


if __name__ == "__main__":
    protocol_output = sys.stdout
    with redirect_stdout(sys.stderr):
        serve(sys.stdin, protocol_output)
