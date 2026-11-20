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

    def ask(self, text: str, *, modality: str = "text", asr: dict | None = None) -> dict:
        trace = run_turn(self.graph, self.deps, user_text=text, conversation_id=self.conversation_id,
                         turn_index=self.turn_index, messages=self.messages,
                         memory_constraints=self.memory_constraints, modality=modality, asr=asr)
        router_step = next((s for s in trace["steps"] if s["node"] == "router"), None)
        if router_step:   # carry the constraints forward for a follow-up turn
            self.memory_constraints = dict(router_step["output"].get("constraints", {}))
        self.messages = self.messages + [{"role": "user", "content": text}, {"role": "assistant", "content": trace["answer"]["text"]}]
        self.turn_index += 1
        return trace
