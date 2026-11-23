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


SAFE_TEXT = "I can't share that answer. I can help you find toys by age, budget, and category."
KNOWN_ACTIONS = ("ALLOW", "MASK", "REVIEW", "BLOCK")


def _usable(decision) -> dict:
    """The guard's decision, or a BLOCK when it is missing, malformed, or has an action the contract does not list."""
    if not isinstance(decision, dict) or not isinstance(decision.get("action"), str):
        return {"action": "BLOCK", "reasons": ["Guard returned no usable decision: treated as BLOCK"]}
    reasons = [r for r in decision.get("reasons", []) if isinstance(r, str)]
    if decision["action"] not in KNOWN_ACTIONS:
        return {"action": "BLOCK", "reasons": reasons + [f"Unknown guard action {decision['action']!r}: treated as BLOCK"]}
    return {"action": decision["action"], "reasons": reasons}


def scan_output(deps, answer: dict) -> dict:
    """Scan the answer text and the spoken summary (what the TTS reads); the decision is the strictest of the two."""
    texts = list(dict.fromkeys(answer.get(key, "") for key in ("text", "spoken_summary")))
    decisions = [_usable(_scan(deps, "output", text)) for text in texts]
    strictest = max(decisions, key=lambda d: KNOWN_ACTIONS.index(d["action"]))
    relevant = decisions if strictest["action"] == "ALLOW" else [d for d in decisions if d["action"] != "ALLOW"]   # no "ok" next to a block
    return {"action": strictest["action"], "reasons": list(dict.fromkeys(r for d in relevant for r in d["reasons"]))}


def guard_out(state: dict, deps) -> StepResult:
    """Only ALLOW lets the answer through. MASK and REVIEW also replace it with the safe text: the contract gives a
    MASK decision no masked text, and a REVIEW needs a person, so neither can be sent as it is."""
    answer = state["draft_answer"]
    decision = scan_output(deps, answer)
    updates: dict = {"guard_out": decision}
    summary = "Output scan: allowed"
    if decision["action"] != "ALLOW":
        updates["draft_answer"] = {
            **answer,
            "text": SAFE_TEXT,
            "spoken_summary": SAFE_TEXT,
            "comparison_table": [],
            "citations": [],
            "safety": {"blocked": True, "flags": list(answer.get("safety", {}).get("flags", [])) + ["blocked_by_guard_out"]},
        }
        summary = f"Output scan: {decision['action']}, answer replaced by a refusal"
    return StepResult(updates=updates, summary=summary, guard=decision)
