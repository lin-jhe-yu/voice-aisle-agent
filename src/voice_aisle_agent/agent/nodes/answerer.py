"""Answerer: a short recommendation and a comparison table of at most three rows, built only from retrieved data.

Skeleton: a template, no model. Issue B6 writes the answer with a model and keeps the same output shape.
On a revision (the critic rejected the draft) rows that are not backed by retrieved data are dropped.
"""
from __future__ import annotations

from voice_aisle_agent.agent.runtime import StepResult

MAX_SPOKEN_WORDS = 40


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


def answerer(state: dict, deps) -> StepResult:
    intent = state.get("intent")
    flags = list(state.get("safety_flags", []))
    retrieved_docs = {r["doc_id"] for r in state.get("private_results", [])}
    live_by_url = {r["url"]: r for r in state.get("live_results", [])}
    reconciled = {r["doc_id"]: r for r in state.get("reconciled", [])}

    if intent == "clarification_needed":
        text = "What kind of toy are you looking for, what is your budget, and how old is the child?"
        answer = {"text": text, "spoken_summary": text, "comparison_table": [], "citations": [],
                  "safety": {"blocked": False, "flags": flags}, "missing_info": ["product type", "budget", "child age"]}
        return StepResult(updates={"draft_answer": answer}, summary="Ask one clarifying question", output={"draft_chars": len(text)})

    results = sorted(state.get("private_results", []), key=lambda r: -r["score"])
    if state.get("revisions", 0) >= 1:
        results = [r for r in results if r["doc_id"] in retrieved_docs]
    rows, citations = [], []
    for result in results[:3]:
        product = result["product"]
        match = reconciled.get(product["doc_id"])
        price = match["live_price"] if match and match["conflict"] and match["live_price"] is not None else product.get("price")
        citation_ids = [product["doc_id"]]
        citations.append({"type": "private", "doc_id": product["doc_id"]})
        source = "private"
        if match and match["live_url"] in live_by_url:
            citation_ids.append(match["live_url"])
            citations.append({"type": "live", "url": match["live_url"], "retrieved_at": live_by_url[match["live_url"]]["retrieved_at"]})
            source = "both"
        rows.append({
            "doc_id": product["doc_id"], "title": product["title"], "price": price,
            "min_age_years": product.get("min_age_years"), "piece_count": product.get("piece_count"),
            "price_per_piece": product.get("price_per_piece"), "brand": product.get("brand"),
            "source": source, "citation_ids": citation_ids,
        })
    # a live source cited by two rows is listed once
    seen, unique = set(), []
    for c in citations:
        k = c.get("doc_id") or c.get("url")
        if k not in seen:
            seen.add(k); unique.append(c)
    if not rows:
        text = "I could not find a matching product in the catalog. Try a different budget, age, or category."
        answer = {"text": text, "spoken_summary": text, "comparison_table": [], "citations": [],
                  "safety": {"blocked": False, "flags": flags}, "missing_info": []}
        return StepResult(updates={"draft_answer": answer}, summary="No match: say so, do not guess", output={"draft_chars": len(text)})

    lines = []
    for r in rows:
        price = f"${r['price']:.2f}" if r["price"] is not None else "no listed price"
        age = f"ages {r['min_age_years']:g} and up" if r["min_age_years"] is not None else "age not stated"
        lines.append(f"{r['title']} ({age}, {price})")
    text = f"Here are {len(rows)} options: " + "; ".join(lines) + ". The data has no customer ratings, so I cannot compare them by rating."
    answer = {
        "text": text, "spoken_summary": _spoken(rows, state.get("constraints", {}).get("max_price")),
        "comparison_table": rows, "citations": unique,
        "safety": {"blocked": False, "flags": flags}, "missing_info": ["rating"],
    }
    return StepResult(updates={"draft_answer": answer}, summary=f"Draft recommendation with a {len(rows)}-row comparison table",
                      output={"draft_chars": len(text)})
