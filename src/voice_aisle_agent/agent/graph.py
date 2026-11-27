"""The agent graph (LangGraph) and the function that runs one turn and returns a trace.

    guard_in -> (BLOCK) -> refusal -> guard_out -> END
    guard_in -> router -> planner -> retriever -> answerer <-> critic -> guard_out -> END

The router can skip retrieval when the request is too vague (clarification_needed). The critic may send the
draft back to the answerer once. See docs/architecture/langgraph.md and docs/contracts/agent_state.md.
"""
from __future__ import annotations

from typing import Callable

from langgraph.graph import END, START, StateGraph

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.nodes.answerer import age_plan_for, answerer, repair_answer
from voice_aisle_agent.agent.nodes.critic import critic
from voice_aisle_agent.agent.nodes.guards import guard_in, guard_out
from voice_aisle_agent.agent.nodes.planner import planner
from voice_aisle_agent.agent.nodes.refusal import refusal
from voice_aisle_agent.agent.nodes.retriever import retriever
from voice_aisle_agent.agent.nodes.router import router
from voice_aisle_agent.agent.runtime import make_node, utc_now
from voice_aisle_agent.agent.state import AgentState

NODES: dict[str, Callable] = {
    "guard_in": guard_in, "router": router, "planner": planner, "retriever": retriever,
    "answerer": answerer, "critic": critic, "refusal": refusal, "guard_out": guard_out,
}
SKIP_RETRIEVAL = {"clarification_needed", "unsafe", "out_of_scope"}
MAX_REVISIONS = 1   # the critic may send a draft back to the answerer this many times


def build_graph(deps: Dependencies, overrides: dict[str, Callable] | None = None):
    """Compile the graph. `overrides` swaps node functions by name (used by tests and by issues B3 to B6)."""
    nodes = {**NODES, **(overrides or {})}
    graph = StateGraph(AgentState)
    for name, fn in nodes.items():
        graph.add_node(name, make_node(name, fn, deps))
    graph.add_edge(START, "guard_in")
    graph.add_conditional_edges("guard_in", lambda s: "refusal" if s["guard_in"]["action"] == "BLOCK" else "router",
                                {"refusal": "refusal", "router": "router"})
    graph.add_conditional_edges("router", lambda s: "answerer" if s["intent"] in SKIP_RETRIEVAL else "planner",
                                {"answerer": "answerer", "planner": "planner"})
    graph.add_edge("planner", "retriever")
    graph.add_edge("retriever", "answerer")
    graph.add_edge("answerer", "critic")
    graph.add_conditional_edges(
        "critic",
        lambda s: "answerer" if (not s["critic_report"]["grounded"] and s["revisions"] <= MAX_REVISIONS) else "guard_out",
        {"answerer": "answerer", "guard_out": "guard_out"},
    )
    graph.add_edge("refusal", "guard_out")
    graph.add_edge("guard_out", END)
    return graph.compile()


def run_turn(graph, deps: Dependencies, *, user_text: str, conversation_id: str, turn_index: int = 0,
             messages: list | None = None, memory_constraints: dict | None = None, memory_turn: int | None = None,
             modality: str = "text", asr: dict | None = None) -> dict:
    """Run one user turn through the graph and return the trace (docs/contracts/trace.schema.json)."""
    messages = messages or []
    initial: AgentState = {
        "trace_id": f"trace-{deps.new_id()}", "conversation_id": conversation_id, "turn_index": turn_index,
        "started_at": utc_now(), "messages": messages, "memory_constraints": memory_constraints or {}, "memory_turn": memory_turn,
        "user_text": user_text, "input_modality": modality, "asr": asr, "revisions": 0, "steps": [], "errors": [],
    }
    final = graph.invoke(initial)
    answer = dict(final["draft_answer"])
    steps = list(final["steps"])
    errors = list(final.get("errors", []))
    report = final.get("critic_report")
    # The revision budget ran out: remove what cannot be verified, and say so. An answer that guard_out already
    # replaced with a refusal is left alone (it is not an ungrounded answer).
    if report and not report["grounded"] and not answer["safety"]["blocked"]:
        repaired = repair_answer(answer, final.get("private_results", []), final.get("live_results", []),
                                 max_price=final.get("constraints", {}).get("max_price"), age_plan=age_plan_for(final))
        flags = repaired["safety"]["flags"]
        repaired["safety"] = {**repaired["safety"], "flags": flags if "ungrounded_after_revision" in flags else flags + ["ungrounded_after_revision"]}
        errors.append("critic: " + "; ".join(report["issues"]))
        if (repaired["text"], repaired["spoken_summary"]) != (answer["text"], answer["spoken_summary"]):
            # The trace contract has no repair node, so the new text gets a second guard_out step at the end.
            scan = make_node("guard_out", guard_out, deps)({**final, "draft_answer": repaired})
            repaired = scan.get("draft_answer", repaired)
            steps += scan["steps"]
            errors += scan["errors"]
        answer = repaired
    return {
        "trace_id": final["trace_id"], "conversation_id": conversation_id, "turn_index": turn_index,
        "started_at": final["started_at"],
        "input": {"modality": modality, "text": user_text, "asr": asr, "history_turns_used": len(messages) // 2},
        "steps": steps, "answer": answer, "tts": None, "errors": errors,
    }
