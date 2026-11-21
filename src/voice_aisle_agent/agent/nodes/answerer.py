"""Answerer: a short recommendation and a comparison table of at most three rows, built only from retrieved data.

Skeleton: a template, no model. Issue B6 writes the answer with a model and keeps the same output shape.

- `clarification_needed` asks one question; `unsafe` and `out_of_scope` are declined in a fixed sentence.
- The reported price is the live price after a conflict or when the private price is unknown; then the price per
  piece is recomputed from it, and a row whose reported price is outside the budget is left out.
- `repair_answer` removes what the critic cannot verify. The answerer applies it on a revision, and `run_turn`
  applies it when the critic still rejects the draft after the revision budget.
"""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult
from voice_aisle_agent.data.extractors import price_per_piece

MAX_SPOKEN_WORDS = 40
MAX_ROWS = 3

CLARIFY = "What kind of toy are you looking for, what is your budget, and how old is the child?"
NO_MATCH = "I could not find a matching product in the catalog. Try a different budget, age, or category."
UNVERIFIED = ("I could not verify the products I found against the catalog, so I am not recommending any. "
              "Please try again with a different request.")
DECLINES = {
    "unsafe": ("I can't help with that request. I can help you find toys by age, budget, and category.", "unsafe_request"),
    "out_of_scope": ("I only help with toy shopping from this catalog. Tell me the age, budget, and kind of toy you want.", "out_of_scope"),
}
AGREE_OR_CONFLICT = ("prices agree", "report the live price, cite both")


def _word_count(text: str) -> int:
    return len(text.split())


def _spoken(rows: list, budget) -> str:
    n = len(rows)
    top = rows[0]
    title = top["title"]
    price = f"${top['price']:.2f}" if top["price"] is not None else "price not listed"
    base = f"I found {n} option{'s' if n != 1 else ''}"
    base += f" under ${budget:g}." if budget else "."
    text = f"{base} My top pick is {title}, {price}. Details and sources are on screen."
    if _word_count(text) > MAX_SPOKEN_WORDS:   # shorten the title rather than cut the sentence
        short = " ".join(title.split()[:5])
        text = f"{base} My top pick is {short}, {price}. Details and sources are on screen."
    return text


def _table_text(rows: list) -> str:
    lines = []
    for r in rows:
        price = f"${r['price']:.2f}" if r["price"] is not None else "no listed price"
        age = f"ages {r['min_age_years']:g} and up" if r["min_age_years"] is not None else "age not stated"
        lines.append(f"{r['title']} ({age}, {price})")
    return f"Here are {len(rows)} options: " + "; ".join(lines) + ". The data has no customer ratings, so I cannot compare them by rating."


def _answer(text: str, flags: list, rows: list | None = None, citations: list | None = None,
            spoken: str | None = None, missing: list | None = None) -> dict:
    return {"text": text, "spoken_summary": spoken or text, "comparison_table": rows or [], "citations": citations or [],
            "safety": {"blocked": False, "flags": flags}, "missing_info": missing or []}


def _outside_budget(price, constraints: dict) -> bool:
    if price is None:
        return False
    low, high = constraints.get("min_price"), constraints.get("max_price")
    return (high is not None and price > high) or (low is not None and price < low)


def _citation_id(citation: dict) -> str:
    return citation.get("doc_id") or citation.get("url")


# ---------------------------------------------------------------------------------------------
# Repair: keep only what can be verified
# ---------------------------------------------------------------------------------------------
def repair_answer(answer: dict, private_results: list, live_results: list, *, max_price=None) -> dict:
    """A copy of the answer without the rows and citations that were not retrieved this turn.

    Drops table rows whose doc_id was not retrieved or that cite something not in the (retrieved) citation list,
    drops citations that were never retrieved, keeps at most three rows, and rebuilds the text and the spoken summary
    from the remaining rows. If no row remains the answer says so, with the flag ungrounded_after_revision.
    An answer that is already fine, or has no rows, is returned unchanged.
    """
    rows = answer.get("comparison_table") or []
    if not rows:
        return answer
    docs = {r["doc_id"] for r in private_results}
    urls = {r["url"] for r in live_results}
    original_citations = answer.get("citations") or []
    citations = [c for c in original_citations if (c["doc_id"] in docs if c["type"] == "private" else c["url"] in urls)]
    cited = {_citation_id(c) for c in citations}
    kept = [r for r in rows if r.get("doc_id") in docs and r.get("citation_ids") and set(r["citation_ids"]) <= cited][:MAX_ROWS]
    too_long = _word_count(answer.get("spoken_summary", "")) > MAX_SPOKEN_WORDS
    if len(kept) == len(rows) and len(citations) == len(original_citations) and not too_long:
        return answer
    flags = list(answer["safety"]["flags"])
    if not kept:
        flags = flags + ["ungrounded_after_revision"] if "ungrounded_after_revision" not in flags else flags
        return {**answer, **_answer(UNVERIFIED, flags, missing=[]), "safety": {**answer["safety"], "flags": flags}}
    fixed = {**answer, "comparison_table": kept, "citations": citations, "spoken_summary": _spoken(kept, max_price)}
    if len(kept) != len(rows):
        fixed["text"] = _table_text(kept)
    return fixed


# ---------------------------------------------------------------------------------------------
# The node
# ---------------------------------------------------------------------------------------------
def _build_rows(state: dict, constraints: dict):
    """Rows and citations for the best matches, and how many were left out because the reported price is outside the budget."""
    live_by_url = {r["url"]: r for r in state.get("live_results", [])}
    reconciled = {r["doc_id"]: r for r in state.get("reconciled", [])}
    rows, citations, left_out = [], [], 0
    for result in sorted(state.get("private_results", []), key=lambda r: -r["score"]):
        if len(rows) == MAX_ROWS:
            break
        product = result["product"]
        match = reconciled.get(product["doc_id"])
        live_cited = bool(match) and match["live_url"] in live_by_url
        resolution = match["resolution"] if match else None
        price, source = product.get("price"), "private"
        per_piece = product.get("price_per_piece")
        if live_cited and resolution in AGREE_OR_CONFLICT:
            source = "both"
            if match["conflict"] and match["live_price"] is not None:
                price = match["live_price"]
        elif live_cited and resolution == "private price unknown; live price used":
            source, price = "live", match["live_price"]
        if price != product.get("price"):          # the reported price is the live price: recompute what depends on it
            per_piece = price_per_piece(price, product.get("piece_count"))
        if _outside_budget(price, constraints):
            left_out += 1
            continue
        citation_ids = [product["doc_id"]]
        row_citations = [{"type": "private", "doc_id": product["doc_id"]}]
        if live_cited and source in ("both", "live"):
            citation_ids.append(match["live_url"])
            row_citations.append({"type": "live", "url": match["live_url"], "retrieved_at": live_by_url[match["live_url"]]["retrieved_at"]})
        rows.append({
            "doc_id": product["doc_id"], "title": product["title"], "price": price,
            "min_age_years": product.get("min_age_years"), "piece_count": product.get("piece_count"),
            "price_per_piece": per_piece, "brand": product.get("brand"),
            "source": source, "citation_ids": citation_ids,
        })
        citations.extend(row_citations)
    seen, unique = set(), []                     # a live source cited by two rows is listed once
    for c in citations:
        if _citation_id(c) not in seen:
            seen.add(_citation_id(c))
            unique.append(c)
    return rows, unique, left_out


def answerer(state: dict, deps) -> StepResult:
    intent = state.get("intent")
    flags = list(state.get("safety_flags", []))
    constraints = state.get("constraints", {})

    if intent == "clarification_needed":
        answer = _answer(CLARIFY, flags, missing=["product type", "budget", "child age"])
        return StepResult(updates={"draft_answer": answer}, summary="Ask one clarifying question", output={"draft_chars": len(CLARIFY)})
    if intent in DECLINES:
        text, flag = DECLINES[intent]
        answer = _answer(text, flags + ([flag] if flag not in flags else []))
        return StepResult(updates={"draft_answer": answer}, summary="Decline: no retrieval, no recommendation", output={"draft_chars": len(text)})

    rows, citations, left_out = _build_rows(state, constraints)
    if not rows:
        answer = _answer(NO_MATCH, flags)
        summary = "No match: say so, do not guess"
    else:
        text = _table_text(rows)
        if left_out:
            text += f" {left_out} option{' was' if left_out == 1 else 's were'} left out because the current price is outside your budget."
        answer = _answer(text, flags, rows, citations, spoken=_spoken(rows, constraints.get("max_price")), missing=["rating"])
        summary = f"Draft recommendation with a {len(rows)}-row comparison table"
    report = state.get("critic_report")
    if state.get("revisions", 0) >= 1 and report and report.get("issues"):
        answer = repair_answer(answer, state.get("private_results", []), state.get("live_results", []), max_price=constraints.get("max_price"))
        summary += " (repaired after the critic's issues)"
    return StepResult(updates={"draft_answer": answer}, summary=summary, output={"draft_chars": len(answer["text"])})
