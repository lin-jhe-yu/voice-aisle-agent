"""Router: intent, constraints, live-data need, and safety flags.

Skeleton: rules only (budget and age in words or digits, a few topic words). If deps.llm is set, the model is
asked first and its answer is used when it is valid JSON; issue B3 replaces the prompt text with prompts/router.md.
"""
from __future__ import annotations

import json
import re

from voice_aisle_agent.agent.runtime import StepResult

PROMPT = {"file": "prompts/router.md", "version": "0.1"}
SYSTEM = (
    "You read a shopper's request for toys and return JSON with: intent (product_search, comparison, "
    "availability_check, clarification_needed, unsafe, out_of_scope), needs_live_data (true if the request "
    "asks for current price or stock), constraints (max_price, child_age_years, topic; only values the "
    "shopper said), and safety_flags."
)
SCHEMA = {
    "type": "object",
    "required": ["intent", "needs_live_data", "constraints"],
    "properties": {
        "intent": {"enum": ["product_search", "comparison", "availability_check", "clarification_needed", "unsafe", "out_of_scope"]},
        "needs_live_data": {"type": "boolean"},
        "constraints": {"type": "object"},
        "safety_flags": {"type": "array", "items": {"type": "string"}},
    },
}
NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "twenty": 20, "twenty five": 25,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
TOPICS = ["science kit", "jigsaw puzzle", "puzzle", "board game", "card game", "plush", "stuffed animal", "doll",
          "building set", "craft kit", "toy car", "action figure", "stacking cups", "train"]
LIVE_WORDS = re.compile(r"\b(current|currently|latest|in stock|available now|availability|right now|today)\b", re.I)
COMPARE_WORDS = re.compile(r"\b(cheapest|compare|which of those|which one|best)\b", re.I)


def _number(token: str) -> float | None:
    token = token.strip().lower()
    if re.fullmatch(r"\d+(\.\d+)?", token):
        return float(token)
    return float(NUMBER_WORDS[token]) if token in NUMBER_WORDS else None


def parse_constraints(text: str) -> dict:
    found: dict = {}
    money = re.search(r"\$\s*(\d+(?:\.\d+)?)", text)
    if money:
        found["max_price"] = float(money.group(1))
    else:
        words = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
        spoken = re.search(rf"\b(?:under|below|less than|up to|at most)\s+(\d+(?:\.\d+)?|{words})\s*(?:dollars?|bucks)?", text, re.I)
        if spoken and _number(spoken.group(1)) is not None:
            found["max_price"] = _number(spoken.group(1))
    words = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
    age = re.search(rf"\b(\d+|{words})[ -]years?[ -]old\b", text, re.I)
    if age and _number(age.group(1)) is not None:
        found["child_age_years"] = _number(age.group(1))
    for topic in TOPICS:
        if re.search(rf"\b{re.escape(topic)}s?\b", text, re.I):   # whole words: "doll" must not match "dollars"
            found["topic"] = topic
            break
    return found


def _from_llm(state, deps):
    model = deps.llm("router")
    reply = model.generate(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": state["user_text"]}],
        response_schema=SCHEMA,
    )
    parsed = reply.parsed if isinstance(reply.parsed, dict) else json.loads(reply.text)
    return parsed, reply.to_trace()


def router(state: dict, deps) -> StepResult:
    text = state["user_text"]
    llm_calls, prompt = [], None
    parsed = None
    if deps.llm is not None:
        parsed, call = _from_llm(state, deps)
        llm_calls, prompt = [call], PROMPT
    if parsed is not None:
        intent = parsed["intent"]
        constraints = dict(parsed.get("constraints") or {})
        needs_live = bool(parsed["needs_live_data"])
        flags = list(parsed.get("safety_flags") or [])
    else:
        constraints = parse_constraints(text)
        needs_live = bool(LIVE_WORDS.search(text))
        intent = "comparison" if COMPARE_WORDS.search(text) and state.get("memory_constraints") else "product_search"
        flags = []
    inherited = None
    memory = state.get("memory_constraints") or {}
    for key in ("max_price", "child_age_years", "topic"):
        if key not in constraints and key in memory:
            constraints[key] = memory[key]
            inherited = state.get("turn_index", 1) - 1
    if "topic" not in constraints and not memory and "max_price" not in constraints and "child_age_years" not in constraints:
        intent = "clarification_needed"
    if constraints.get("child_age_years") is not None and constraints["child_age_years"] < 3 and "child_under_3" not in flags:
        flags.append("child_under_3")
    output = {"intent": intent, "needs_live_data": needs_live, "constraints": constraints, "safety_flags": flags}
    if inherited is not None:
        output["inherited_from_turn"] = inherited
    summary = {
        "clarification_needed": "No product, budget, or age in the request: ask one question",
        "comparison": "Follow-up comparison; constraints inherited from the earlier turn",
    }.get(intent, "Product search" + (" that asks for current data" if needs_live else ""))
    return StepResult(
        updates={"intent": intent, "needs_live_data": needs_live, "constraints": constraints,
                 "inherited_from_turn": inherited, "safety_flags": flags},
        summary=summary, output=output, llm_calls=llm_calls, prompt=prompt,
    )
