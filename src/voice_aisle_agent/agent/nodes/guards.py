"""guard_in and guard_out. Always present in the trace; a missing guard is recorded as ALLOW, "guard disabled"."""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult

DISABLED = {"action": "ALLOW", "reasons": ["guard disabled"]}


def _scan(deps, direction: str, text: str) -> dict:
    return dict(DISABLED) if deps.guard is None else deps.guard(direction, text)


def _input_decision(deps, text: str) -> tuple[dict, list]:
    """The input decision and the errors. Only the exact upper-case "ALLOW" passes; everything else is a BLOCK.

    No case folding and no trimming: "allow", "MASK", "REVIEW", None, a non-string, a reply that is not an object, and
    an exception from the guard all block (a guard that raises fails closed). A real BLOCK keeps its own reasons.
    """
    try:
        decision = _scan(deps, "input", text)
    except Exception as exc:                       # a scanner that breaks must not let the input through, nor crash the turn
        message = f"{type(exc).__name__}: {exc}"
        return {"action": "BLOCK", "reasons": [f"Guard failed: treated as BLOCK ({message})"]}, [f"guard_in failed: {message}"]
    action = decision.get("action") if isinstance(decision, dict) else None
    reasons = [r for r in decision.get("reasons", []) if isinstance(r, str)] if isinstance(decision, dict) and isinstance(decision.get("reasons"), list) else []
    if action == "ALLOW":
        return {"action": "ALLOW", "reasons": reasons}, []
    if action == "BLOCK":
        return {"action": "BLOCK", "reasons": reasons}, []
    shown = repr(action) if isinstance(decision, dict) else f"a reply of type {type(decision).__name__}"
    return {"action": "BLOCK", "reasons": reasons + [f"Guard returned {shown}: only the exact value ALLOW passes, treated as BLOCK"]}, []


def guard_in(state: dict, deps) -> StepResult:
    decision, errors = _input_decision(deps, state["user_text"])
    blocked = decision["action"] == "BLOCK"
    return StepResult(
        updates={"guard_in": decision},
        summary="Input scan: blocked" if blocked else "Input scan: allowed",
        guard=decision, errors=errors,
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


def scan_output(deps, answer: dict) -> tuple[dict, list]:
    """Scan the answer text and the spoken summary (what the TTS reads); the decision is the strictest of the two.

    Returns (decision, errors). A guard that raises fails closed: that text counts as a BLOCK and the error is recorded.
    """
    texts = list(dict.fromkeys(answer.get(key, "") for key in ("text", "spoken_summary")))
    decisions, errors = [], []
    for text in texts:
        try:
            decisions.append(_usable(_scan(deps, "output", text)))
        except Exception as exc:                   # a scanner that breaks must not let the answer through, nor crash the turn
            message = f"{type(exc).__name__}: {exc}"
            decisions.append({"action": "BLOCK", "reasons": [f"Guard failed: treated as BLOCK ({message})"]})
            if f"guard_out failed: {message}" not in errors:      # the same failure on both texts is one line
                errors.append(f"guard_out failed: {message}")
    strictest = max(decisions, key=lambda d: KNOWN_ACTIONS.index(d["action"]))
    relevant = decisions if strictest["action"] == "ALLOW" else [d for d in decisions if d["action"] != "ALLOW"]   # no "ok" next to a block
    return {"action": strictest["action"], "reasons": list(dict.fromkeys(r for d in relevant for r in d["reasons"]))}, errors


def guard_out(state: dict, deps) -> StepResult:
    """Only ALLOW lets the answer through. MASK and REVIEW also replace it with the safe text: the contract gives a
    MASK decision no masked text, and a REVIEW needs a person, so neither can be sent as it is."""
    answer = state["draft_answer"]
    decision, errors = scan_output(deps, answer)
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
    return StepResult(updates=updates, summary=summary, guard=decision, errors=errors)
