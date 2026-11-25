"""The model part of the answerer (issue B6): one highlight per product and a spoken summary, nothing else.

The model never writes a product, a price, an age, a caution or a citation. It gets the retrieved products and returns
{spoken_summary, items: [{doc_id, highlight}]}. Code puts each highlight on the line of its product (the line, the rows and the
citations are built from the retrieved data as before), drops an item whose doc_id is not one of the shown rows, and falls back to
the template answer when the model fails or returns something unusable. Nothing here raises: a failed or odd reply becomes an
errors line, never a crashed turn. The model is called once per turn; a revision after the critic never calls it again.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from voice_aisle_agent.agent.guardrails.age_safety import CLAIM_PATTERNS, effective_min_age
from voice_aisle_agent.agent.llm import LLMCallError
from voice_aisle_agent.agent.prompts import load_prompt

PROMPT = "answerer_critic"
HISTORY_MESSAGES = 6          # how many earlier messages the model sees (the same as the router)
MAX_SPOKEN_WORDS = 40         # about 15 seconds of speech (docs/contracts/voice_interface.md)
MAX_HIGHLIGHT_CHARS = 160
MAX_FEATURE_CHARS = 400       # how much of a product's text the model gets

# Declared key by key: with a bare {"type": "object"} Gemini's structured output returns an empty object.
SCHEMA = {
    "type": "object",
    "required": ["spoken_summary", "items"],
    "properties": {
        "spoken_summary": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object", "required": ["doc_id", "highlight"],
            "properties": {"doc_id": {"type": "string"}, "highlight": {"type": "string"}}}},
    },
}

SAFETY_WORDS = re.compile(r"\b(?:safe|safety|choking|hazards?|small\s+parts?|toxic|bpa|phthalates?|hypoallergenic|flame)\b", re.IGNORECASE)
DOLLARS = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)|(\d[\d,]*(?:\.\d+)?)\s*(?:dollars?|bucks?|usd)\b", re.IGNORECASE)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])")


@dataclass
class ModelOutcome:
    highlights: dict = field(default_factory=dict)     # doc_id -> a clean one-sentence highlight
    spoken: str | None = None                           # the model's spoken summary when it is usable, else None (use the template's)
    llm_calls: list = field(default_factory=list)
    prompt: dict | None = None
    errors: list = field(default_factory=list)


def _short(exc: Exception) -> str:
    """One line for the trace errors; a failed provider call keeps its status and, for a deadline, the last provider status."""
    line = " ".join(f"{type(exc).__name__}: {exc}".split())[:120]
    if isinstance(exc, LLMCallError):
        line += f" (status={exc.status}, last_status={exc.last_status})"
    return line


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def clean_highlight(text) -> str | None:
    """One short sentence on one line, or None when there is nothing usable."""
    if not isinstance(text, str):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    sentence = SENTENCE_BREAK.split(re.sub(r"^[-*•\s]+", "", lines[0]), maxsplit=1)[0]
    sentence = " ".join(sentence.split())
    if len(sentence) > MAX_HIGHLIGHT_CHARS:
        sentence = sentence[:MAX_HIGHLIGHT_CHARS].rsplit(" ", 1)[0]
    sentence = sentence.rstrip(" ,;:-")
    if not sentence:
        return None
    return sentence if sentence.endswith((".", "!", "?")) else sentence + "."


def _amounts(text: str) -> list[float]:
    found = []
    for match in DOLLARS.finditer(text):
        try:
            found.append(float((match.group(1) or match.group(2)).replace(",", "")))
        except ValueError:
            found.append(float("nan"))
    return found


def spoken_ok(spoken, rows: list, constraints: dict) -> bool:
    """A model spoken summary is used only when it is short, claim-free, and every dollar amount in it is a table price or the budget."""
    if not isinstance(spoken, str) or not spoken.strip():
        return False
    if len(spoken.split()) > MAX_SPOKEN_WORDS:
        return False
    if any(pattern.search(spoken) for pattern in CLAIM_PATTERNS) or SAFETY_WORDS.search(spoken):
        return False
    allowed = [r["price"] for r in rows if _is_number(r.get("price"))]
    allowed += [constraints[k] for k in ("max_price", "min_price") if _is_number(constraints.get(k))]
    return all(any(round(found, 2) == round(price, 2) for price in allowed) for found in _amounts(spoken))


def _messages(state: dict, system_text: str, rows: list) -> list:
    memory = state.get("memory_constraints") or {}
    history = [{"role": m["role"], "content": m["content"]} for m in (state.get("messages") or [])[-HISTORY_MESSAGES:]]
    by_id = {r["doc_id"]: r["product"] for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict)}
    products = []
    for row in rows:
        product = by_id.get(row["doc_id"], {})
        products.append({"doc_id": row["doc_id"], "title": row["title"], "brand": row.get("brand"), "price": row.get("price"),
                         "minimum_age_years": effective_min_age(product) if product else row.get("min_age_years"),
                         "piece_count": row.get("piece_count"),
                         "text": (product.get("features_text") or "")[:MAX_FEATURE_CHARS]})
    request = f"Shopper request: {state['user_text']}\nProducts (use only these, never add one):\n{json.dumps(products, ensure_ascii=False, indent=1)}"
    return [
        {"role": "system", "content": system_text},
        {"role": "system", "content": "Constraints from earlier turns: " + json.dumps(memory, sort_keys=True)},
        *history,
        {"role": "user", "content": request},
    ]


def _unusable(why: str, call: dict, prompt: dict) -> ModelOutcome:
    return ModelOutcome(llm_calls=[call], prompt=prompt, errors=[f"answerer: model reply unusable ({why}); used the template"])


def ask_model(state: dict, rows: list, deps) -> ModelOutcome:
    """The highlights and the spoken summary from the model, or an empty outcome that makes the answerer use the template."""
    if getattr(deps, "llm", None) is None or not rows:
        return ModelOutcome()
    prompt = load_prompt(PROMPT)                     # a missing prompt file is a repository error and is raised
    trace_prompt = {"file": prompt.file, "version": prompt.version}
    try:
        model = deps.llm("answerer")
        if model is None:                             # no model configured for this role: the template runs, nothing to report
            return ModelOutcome()
        reply = model.generate(_messages(state, prompt.system, rows), response_schema=SCHEMA)
        call = reply.to_trace()
    except Exception as exc:                          # timeout, rate limit, deadline, provider error, bad JSON: no call is recorded
        return ModelOutcome(errors=[f"answerer: model failed: {_short(exc)}; used the template"])
    parsed = getattr(reply, "parsed", None)
    if not isinstance(parsed, dict):
        return _unusable("not a JSON object", call, trace_prompt)
    if not isinstance(parsed.get("spoken_summary"), str):
        return _unusable("no spoken_summary text", call, trace_prompt)
    items = parsed.get("items")
    if not isinstance(items, list) or not items:
        return _unusable("no items", call, trace_prompt)
    shown = {r["doc_id"] for r in rows}
    highlights = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("doc_id"), str) or item["doc_id"] not in shown or item["doc_id"] in highlights:
            continue
        highlight = clean_highlight(item.get("highlight"))
        if highlight:
            highlights[item["doc_id"]] = highlight
    if not highlights:
        return _unusable("no usable item", call, trace_prompt)
    spoken = parsed["spoken_summary"].strip()
    return ModelOutcome(highlights=highlights, spoken=spoken if spoken_ok(spoken, rows, state.get("constraints") or {}) else None,
                        llm_calls=[call], prompt=trace_prompt)
