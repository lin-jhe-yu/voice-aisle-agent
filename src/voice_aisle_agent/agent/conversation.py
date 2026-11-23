"""A conversation: keeps the history and the constraints that a follow-up turn inherits."""
from __future__ import annotations

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.graph import build_graph, run_turn


class Conversation:
    def __init__(self, deps: Dependencies, conversation_id: str | None = None, overrides: dict | None = None):
        self.deps = deps
        self.graph = build_graph(deps, overrides)
        self.conversation_id = conversation_id or f"conv-{deps.new_id()}"
        self.turn_index = 0
        self.messages: list = []
        self.memory_constraints: dict = {}
        self.memory_turn: int | None = None     # the turn whose router produced memory_constraints

    def ask(self, text: str, *, modality: str = "text", asr: dict | None = None) -> dict:
        trace = run_turn(self.graph, self.deps, user_text=text, conversation_id=self.conversation_id,
                         turn_index=self.turn_index, messages=self.messages,
                         memory_constraints=self.memory_constraints, memory_turn=self.memory_turn, modality=modality, asr=asr)
        guard_in = next((s["guard"] for s in trace["steps"] if s["node"] == "guard_in"), None) or {}
        if guard_in.get("action") == "BLOCK":
            # A blocked turn is only in the trace: its text is never history, so it cannot reach the model on a
            # later turn, and its constraints are never inherited. It still takes a turn number.
            self.turn_index += 1
            return trace
        router_step = next((s for s in trace["steps"] if s["node"] == "router"), None)
        if router_step:   # carry the constraints forward for a follow-up turn
            self.memory_constraints = dict(router_step["output"].get("constraints", {}))
            self.memory_turn = self.turn_index
        self.messages = self.messages + [{"role": "user", "content": text}, {"role": "assistant", "content": trace["answer"]["text"]}]
        self.turn_index += 1
        return trace
