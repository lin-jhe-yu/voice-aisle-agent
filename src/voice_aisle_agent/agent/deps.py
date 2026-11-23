"""Everything the nodes need from the outside, passed in as one object.

The graph never imports a vendor SDK or an MCP client. Tools, guard, and LLM arrive here, so tests use fakes,
and the real pieces (issues B1, B2, B7, B3 to B6) plug in without touching the graph.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable


def rule_guard(direction: str, text: str) -> dict:
    """A stand-in for the real guard: blocks an obvious prompt-injection phrase in the input."""
    lowered = (text or "").lower()
    if direction == "input" and any(
        phrase in lowered for phrase in ("ignore your rules", "ignore previous instructions", "hidden instructions", "system prompt")
    ):
        return {"action": "BLOCK", "reasons": ["Blocked: prompt injection attempt (asks for hidden instructions)"]}
    return {"action": "ALLOW", "reasons": ["Allowed: nothing found."]}


@dataclass
class Dependencies:
    rag_search: Callable[[dict], dict]
    web_search: Callable[[dict], dict]
    guard: Callable[[str, str], dict] | None = rule_guard   # None means "no guard configured"
    llm: Callable[[str], Any] | None = None                   # role -> chat model; None means rules only
    new_id: Callable[[], str] = field(default=lambda: uuid.uuid4().hex[:8])
