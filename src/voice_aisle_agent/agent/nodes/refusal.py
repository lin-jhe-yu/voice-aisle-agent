"""The refusal step: a guard BLOCK on the input ends here (guard_in, refusal, guard_out)."""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult

REFUSAL = "I can't help with that request. I can help you find toys by age, budget, and category. What are you looking for?"


def refusal(state: dict, deps) -> StepResult:
    answer = {
        "text": REFUSAL,
        "spoken_summary": REFUSAL,
        "comparison_table": [],
        "citations": [],
        "safety": {"blocked": True, "flags": ["blocked_by_guard_in"]},
        "missing_info": [],
    }
    return StepResult(
        updates={"draft_answer": answer, "intent": "blocked"},
        summary="Fixed refusal text; no retrieval and no model call",
        output={"template": "refusal_default"},
    )
