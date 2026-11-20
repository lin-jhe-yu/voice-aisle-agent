"""guard_in and guard_out. Always present in the trace; a missing guard is recorded as ALLOW, "guard disabled"."""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult

DISABLED = {"action": "ALLOW", "reasons": ["guard disabled"]}


def _scan(deps, direction: str, text: str) -> dict:
    return dict(DISABLED) if deps.guard is None else deps.guard(direction, text)


def guard_in(state: dict, deps) -> StepResult:
    decision = _scan(deps, "input", state["user_text"])
    blocked = decision["action"] == "BLOCK"
    return StepResult(
        updates={"guard_in": decision},
        summary="Input scan: blocked" if blocked else "Input scan: allowed",
        guard=decision,
    )


def guard_out(state: dict, deps) -> StepResult:
    answer = state["draft_answer"]
    decision = _scan(deps, "output", answer.get("text", ""))
    updates: dict = {"guard_out": decision}
    summary = "Output scan: allowed"
    if decision["action"] == "BLOCK":
        updates["draft_answer"] = {
            **answer,
            "text": "I can't share that answer. I can help you find toys by age, budget, and category.",
            "spoken_summary": "I can't share that answer. I can help you find toys by age, budget, and category.",
            "comparison_table": [],
            "citations": [],
            "safety": {"blocked": True, "flags": list(answer.get("safety", {}).get("flags", [])) + ["blocked_by_guard_out"]},
        }
        summary = "Output scan: blocked, answer replaced by a refusal"
    return StepResult(updates=updates, summary=summary, guard=decision)
