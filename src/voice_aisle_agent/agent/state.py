"""State shared by the graph nodes (see docs/contracts/agent_state.md and docs/architecture/langgraph.md).

One state object lives for one user turn. The `steps` and `errors` lists are append-only: every node returns
only its own new items and LangGraph concatenates them. `steps` becomes the `steps` of the trace.
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    # identity of this turn
    trace_id: str
    conversation_id: str
    turn_index: int
    started_at: str
    # input
    messages: list                  # history before this turn: [{"role": "user" or "assistant", "content": str}]
    memory_constraints: dict        # constraints carried over from earlier turns (set by Conversation)
    memory_turn: int | None         # the turn that produced memory_constraints (None: assume the turn before this one)
    user_text: str
    input_modality: str             # "text" or "audio"
    asr: dict | None
    # nodes
    guard_in: dict                  # {"action": ALLOW, MASK, REVIEW, or BLOCK, "reasons": [...]}
    intent: str
    needs_live_data: bool
    constraints: dict
    inherited_from_turn: int | None
    safety_flags: list
    plan: dict
    private_results: list           # rag.search results: {"doc_id", "score", "product"}
    live_results: list              # web.search results
    reconciled: list
    draft_answer: dict
    critic_report: dict
    revisions: int
    guard_out: dict
    # trace material
    steps: Annotated[list, operator.add]
    errors: Annotated[list, operator.add]


JsonDict = dict[str, Any]
