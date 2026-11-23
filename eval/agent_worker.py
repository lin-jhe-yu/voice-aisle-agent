"""Run the project's A8 shopping graph with its offline fixture tools over JSON Lines."""

from __future__ import annotations

import json
import sys
from contextlib import redirect_stdout

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch


class EvidenceError(ValueError):
    """The graph's retrieval trace cannot be reconciled with this turn's tool calls."""


def _agent_response(trace: dict, rag_batches: list) -> dict:
    """Use the trace for membership/order and the actual fixture response for each chunk."""
    tools = []
    retrievals = {}
    rag_index = 0
    for step in trace["steps"]:
        for call in step["tool_calls"]:
            ids = call["result_ids"]
            tools.append({
                "name": call["tool"],
                "args": call["arguments"],
                "result": {"status": call["status"], "result_ids": ids, "error": call["error"]},
            })
            if call["tool"] != "rag.search":
                continue
            if rag_index >= len(rag_batches):
                raise EvidenceError("A traced RAG call has no corresponding tool response.")
            rows = rag_batches[rag_index]
            rag_index += 1
            if call["status"] == "error" and not ids:
                continue
            if rows is None or [row["doc_id"] for row in rows] != ids:
                raise EvidenceError("The RAG result IDs differ from the captured response.")
            for row in rows:
                doc_id = row["doc_id"]
                if row["product"]["doc_id"] != doc_id:
                    raise EvidenceError("A captured product has the wrong document ID.")
                if doc_id not in retrievals:
                    retrievals[doc_id] = {
                        "source": doc_id,
                        "chunk": json.dumps(row["product"], ensure_ascii=False, sort_keys=True),
                        "score": row["score"],
                    }
    if rag_index != len(rag_batches):
        raise EvidenceError("A captured RAG call is missing from the trace.")
    return {"text": trace["answer"]["text"], "tools_called": tools, "retrievals": list(retrievals.values())}


class FixtureAgent:
    """Own the injected tools and a conversation for the lifetime of this worker."""

    def __init__(self) -> None:
        self._rag = FakeRagSearch()
        self._batches: list = []
        self._deps = Dependencies(rag_search=self._capture_rag, web_search=FakeWebSearch())
        self.reset()

    def _capture_rag(self, request: dict) -> dict:
        # Count failed calls too so a later success cannot be joined to the wrong call.
        self._batches.append(None)
        result = self._rag(request)
        self._batches[-1] = result["results"]
        return result

    def reset(self) -> None:
        self._batches.clear()
        self.conversation = Conversation(self._deps)

    def turn(self, message: str) -> dict:
        self._batches.clear()
        trace = self.conversation.ask(message)
        return _agent_response(trace, self._batches)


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
