"""Planner: which sources to use and what to compare. Rules only: it sends nothing to a model, so it has no prompt file.

Why rules: the choice is small and mechanical (private catalog always, live search when the request asks for current
data) and a mistake in it is easy to see in the trace. A model call would add latency and a way to fail for no gain.

The plan has exactly the keys of docs/contracts/agent_state.md: sources, retrieval_fields, comparison_criteria, reason.
It never carries filters: the retriever builds the rag.search filters from the constraints, and the B7 age policy
(exclude_unknown_age, allowed doc ids) is applied there in the B5 integration.

The planner does not trust the router alone: a live-data word in the user's text adds web.search even if the router
said no. It never raises: a wrong-typed input gives the default private-only plan and the reason says so.
"""
from __future__ import annotations

import re

from voice_aisle_agent.agent.runtime import StepResult

# "today" alone is not a live word ("a gift for today"); "price today" and "today's price" are. "available" and "availability" are
# ("unavailable" is not: the word boundary stops it).
LIVE_WORDS = re.compile(
    r"\b(?:current(?:ly)?|latest|available(?:\s+now)?|availability|in[ -]stock|price today|today'?s price|right now)\b", re.I)
PIECE_WORDS = re.compile(r"\b(?:pieces?|piece count|per piece)\b", re.I)
# Piece counts exist where the catalog sells things in pieces: Puzzles (68% of its products) and Building Toys (50%), see
# docs/findings/2026-11-22-price-per-piece-coverage.md. So those two sub-categories, and the words puzzle, jigsaw, lego and
# building (whole words, any case), mean "this request is about pieces". Known false positive: "a gift for a building manager".
PIECE_TOPIC_WORDS = re.compile(r"\b(?:puzzles?|jigsaws?|legos?|building)\b", re.I)
PIECE_SUB_CATEGORIES = {"puzzles", "building toys"}
NO_RETRIEVAL = {"clarification_needed", "unsafe", "out_of_scope"}      # the graph never sends these here; kept in case a caller does
CHILD_FLAGS = {"for_child", "child_under_3"}

# Names from docs/contracts/product.schema.json. min_age_years, title, and features_text are what age_safety.py reads.
BASE_FIELDS = ["doc_id", "title", "price", "sub_category", "brand"]
AGE_FIELDS = ["min_age_years", "features_text"]
PIECE_FIELDS = ["piece_count", "price_per_piece"]
# The comparison table of CLAUDE.md: price, recommended age, piece count, price per piece, brand, source, citation. The two piece
# criteria are added for a request about pieces. There is no rating: the catalog has none (0 of 3,765 products) and web.search
# has no rating field, so the answerer lists "rating" under missing_info and the plan never promises it.
BASE_CRITERIA = ["price", "recommended age", "brand", "source", "citation"]


def _unusable(state: dict) -> list[str]:
    """The names of the state keys that are present but have a wrong type (None counts as wrong)."""
    checks = {
        "user_text": lambda v: isinstance(v, str),
        "intent": lambda v: isinstance(v, str),
        "needs_live_data": lambda v: isinstance(v, bool),
        "constraints": lambda v: isinstance(v, dict),
        "safety_flags": lambda v: isinstance(v, list) and all(isinstance(f, str) for f in v),
    }
    return [key for key, ok in checks.items() if key in state and not ok(state[key])]


def _about_pieces(text: str, constraints: dict) -> bool:
    if PIECE_WORDS.search(text) or PIECE_TOPIC_WORDS.search(text):
        return True
    topic = constraints.get("topic")
    if isinstance(topic, str) and PIECE_TOPIC_WORDS.search(topic):
        return True
    names = constraints.get("sub_categories")
    return isinstance(names, list) and any(isinstance(n, str) and n.strip().casefold() in PIECE_SUB_CATEGORIES for n in names)


def planner(state: dict, deps) -> StepResult:
    bad = _unusable(state)
    if bad:
        plan = {"sources": ["rag"], "retrieval_fields": list(BASE_FIELDS), "comparison_criteria": list(BASE_CRITERIA),
                "reason": f"Input unusable ({', '.join(bad)}); default plan: private catalog only"}
        return StepResult(updates={"plan": plan}, summary=plan["reason"], output=plan)

    text = state.get("user_text", "")
    intent = state.get("intent", "product_search")
    flags = set(state.get("safety_flags", []))
    constraints = state.get("constraints", {})

    if intent in NO_RETRIEVAL:
        plan = {"sources": [], "retrieval_fields": [], "comparison_criteria": [],
                "reason": f"No retrieval for the intent {intent}"}
        return StepResult(updates={"plan": plan}, summary=plan["reason"], output=plan)

    from_text = LIVE_WORDS.search(text)
    from_router = state.get("needs_live_data", False)
    sources = ["rag", "web"] if (from_text or from_router) else ["rag"]
    fields, criteria = list(BASE_FIELDS), list(BASE_CRITERIA)
    child = bool(flags & CHILD_FLAGS)
    if child:
        fields += AGE_FIELDS
        criteria += ["minimum age", "small-parts warning"]
    if _about_pieces(text, constraints):
        fields += PIECE_FIELDS
        criteria += ["piece count", "price per piece"]
    if "web" in sources:
        criteria.append("availability")

    if "web" in sources:
        who = "the request text says " + repr(from_text.group(0)) if from_text else "the router asked for current data"
        reason = f"Private catalog plus live search: {who}"
    else:
        reason = "Private catalog only: no live-data word in the request"
    if child:
        reason += "; a child is involved, so age and small-parts criteria are added"
    plan = {"sources": sources, "retrieval_fields": fields, "comparison_criteria": criteria, "reason": reason}
    return StepResult(updates={"plan": plan}, summary=reason, output=plan)
