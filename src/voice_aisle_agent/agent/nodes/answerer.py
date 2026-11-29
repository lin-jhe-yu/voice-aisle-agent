"""Answerer: a short recommendation and a comparison table of at most three rows, built only from retrieved data.

Skeleton: a template, no model. Issue B6 writes the answer with a model and keeps the same output shape.

- The text has one line per product, each its own sentence (so a claim on a line is matched to that product by the claim check),
  named by the full title, with the "recommended age" and the price or "no listed price". The cautions of the age policy
  (age not stated, small-parts warning, an age conflict) are recomputed on the kept products with the same pure function the
  retriever uses and written on the line of the product they are about; their flags join `safety.flags`. A sentence says how many
  products were left out for safety (read from the retriever step in `state["steps"]`). The spoken summary never carries a claim.
- `clarification_needed` asks one question; `unsafe` and `out_of_scope` are declined in a fixed sentence.
- The reported price is the live price after a conflict or when the private price is unknown; then the price per
  piece is recomputed from it, and a row whose reported price is outside the budget is left out.
- `repair_answer` removes what the critic cannot verify. The answerer applies it on a revision, and `run_turn`
  applies it when the critic still rejects the draft after the revision budget.
"""
from __future__ import annotations

import math
import re

from voice_aisle_agent.agent.guardrails.age_safety import CLAIM_PATTERNS, WARN, apply_age_policy, assess, effective_min_age, violations
from voice_aisle_agent.agent.nodes.answerer_model import ModelOutcome, ask_model
from voice_aisle_agent.agent.nodes.retriever import _age_plan    # the same flags-to-age rule the retriever used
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
LEFT_OUT_FOR_SAFETY = "{n} product{s} {was} left out for safety reasons (for example the minimum age, a small-parts warning or a high piece count)."
ALL_LEFT_OUT = ("{n} matching product{s} {was} left out for safety reasons (for example the minimum age, a small-parts warning or a high piece count), "
                "so none is safe to list for this child. Try a different kind of toy.")
ALL_LEFT_OUT_SPOKEN = "I left out products that weren't suitable for this child; details are on screen."   # no safety wording when spoken
CONFLICT_NOTE = "The listed age and the age in the product text disagree."


def _word_count(text: str) -> int:
    return len(text.split())


def _strip_claims(text: str) -> str:
    """The text without any safety claim (non-toxic, BPA-free, no small parts, safe for toddlers, ...): the spoken summary is
    read aloud with no per-product evidence next to it, so it must not carry one, even from a product title."""
    for pattern in CLAIM_PATTERNS:
        text = pattern.sub("", text)
    text = re.sub(r"\s+([,.!?:;])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip()


SPOKEN_NAME_WORDS = 6
_NAME_END = re.compile(r"[,(\[:|]|\s[-\u2013\u2014]\s")      # the first comma, bracket, colon, bar or spaced dash ends the name
# Audience wording a title can carry ("Kids 3+ Years", "Ages 3 and Up", "for kids", "perfect for"): never read aloud.
_AUDIENCE_WORDS = re.compile(
    r"\bages?\s*\d|\b\d+(?:\.\d+)?\s*\+|\b\d+\s*(?:years?|yrs?|months?)\b|\bfor\s+(?:\w+\s+){0,2}?(?:kids?|children|child|toddlers?|babies|infants?|boys|girls)\b"
    r"|\b(?:perfect|great|ideal|suitable|safe)\s+for\b|\b(?:toddlers?|infants?|newborns?)\b", re.IGNORECASE)
_LEADING_BRACKETS = re.compile(r"^\s*(?:\[[^\]]*\]|\([^)]*\))\s*")      # "[Pack of 2] Cups" is "Cups": a leading bracket group is not the name
_ORDINALS = {1: "first", 2: "second", 3: "third"}


def _position_name(position: int) -> str:
    """"the third product": how the voice names a row it has no usable name for (the position in the table, never another row's)."""
    return f"the {_ORDINALS.get(position, f'{position}th')} product"


def _spoken_name(title, position: int = 1) -> str:
    """How the voice names a product: the brand and the text up to the first comma, bracket, colon or dash, at most six words, with no
    audience wording and nothing after it. Amazon titles run to 150 characters or more and are packed with marketing text. A leading bracket
    group is skipped; when no usable name is left the row is named by its position in the table."""
    if not isinstance(title, str):
        return _position_name(position)
    rest = title
    while _LEADING_BRACKETS.match(rest):
        rest = _LEADING_BRACKETS.sub("", rest, count=1)
    head = _NAME_END.split(rest, maxsplit=1)[0]
    name = " ".join(head.split()[:SPOKEN_NAME_WORDS])
    audience = _AUDIENCE_WORDS.search(name)
    if audience:
        name = name[:audience.start()]
    return name.strip(" ,;:-\u2013\u2014") or _position_name(position)


def _spoken(rows: list, budget) -> str:
    n = len(rows)
    top = rows[0]
    price = f"${top['price']:.2f}" if top["price"] is not None else "price not listed"
    base = f"I found {n} option{'s' if n != 1 else ''}"
    base += f" under ${budget:g}." if budget else "."
    text = f"{base} My top pick is {_spoken_name(top['title'])}, {price}. Details and sources are on screen."
    return _strip_claims(text)


# "Which one is cheapest" is answered in code from the prices of the rows the answer shows (after the live-price rule), never by the model.
CHEAPEST_QUESTION = re.compile(r"\b(?:cheapest|lowest[- ]priced?|lowest[- ]cost|least\s+expensive|most\s+affordable)\b", re.IGNORECASE)
CHEAPEST_SCOPE = "Of the products listed here, "
ONE_PRICE = "Only one product here lists a price, so I can't compare prices."
NO_PRICE = "None of the products listed here shows a price, so I can't say which is cheapest."
NO_PRICE_SPOKEN = "None of these shows a price, so I can't say which is cheapest. Details are on screen."
_CHEAPEST_LINE = re.compile(rf"^(?:{re.escape(CHEAPEST_SCOPE)}.+ (?:is the cheapest at|are tied for the cheapest at) \$[\d,]+\.\d{{2}}\.|{re.escape(ONE_PRICE)}|{re.escape(NO_PRICE)})$")


def _known_price(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _join_names(names: list) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _cheapest(rows: list) -> tuple[str, str] | None:
    """(the sentence for the text, the spoken summary) about the cheapest shown product; with no priced row, or none shown, the NO_PRICE wording.

    Only the given rows are compared, with the price each row shows; a price that is not a finite number above zero is unknown. Ties
    name every tied product. The wording never says it is the cheapest overall.
    """
    priced = [r for r in rows if _known_price(r.get("price"))]
    if not priced:
        return NO_PRICE, NO_PRICE_SPOKEN
    if len(priced) < 2:
        return ONE_PRICE, f"{ONE_PRICE} Details are on screen."
    lowest = min(round(r["price"], 2) for r in priced)
    tied = [r for r in priced if round(r["price"], 2) == lowest]
    verb = "is the cheapest at" if len(tied) == 1 else "are tied for the cheapest at"
    sentence = f"{CHEAPEST_SCOPE}{_join_names([r['title'] for r in tied])} {verb} ${lowest:.2f}."
    names = [_spoken_name(r["title"], rows.index(r) + 1) for r in tied]
    if len(set(names)) != len(names):                 # tied rows that sound the same are told apart by their positions
        names = [_position_name(rows.index(r) + 1) for r in tied]
    spoken = f"Of these, {_join_names(names)} {verb} ${lowest:.2f}. Details are on screen."
    return sentence, _strip_claims(spoken)      # a claim word in a title never reaches the voice


def _with_cheapest(answer: dict, asked: bool) -> dict:
    """The answer with the cheapest sentence first (and as the spoken summary) when the question asked for it; any earlier one is replaced."""
    rows = answer.get("comparison_table") or []
    if not asked or not rows:
        return answer
    lines = answer["text"].split("\n")
    if _CHEAPEST_LINE.match(lines[0]):
        lines = lines[1:]
    found = _cheapest(rows)
    return {**answer, "text": "\n".join([found[0], *lines]), "spoken_summary": found[1]}


def _age_text(age: float) -> str:
    """An age as people say it: whole months below a year, whole years from a year up, a half year as "1.5 years".

    Any other age from a year up is a number of months ("13 months"), so no age is ever printed as a long decimal. In the
    catalog the effective ages from one year up are whole years (2,713 products), half years (56) or odd months (18).
    """
    months = round(age * 12)
    if months < 12 or months % 12 not in (0, 6):
        return f"{months} month{'' if months == 1 else 's'}"
    years = months // 12
    if months % 12 == 6:
        return f"{years}.5 years"
    return f"{years} year{'' if years == 1 else 's'}"


def _policy_ages(private_results: list | None) -> dict:
    """{doc_id: the age the policy used} (the higher of the specification age and the age in the text) for the retrieved products."""
    ages = {}
    for r in private_results or []:
        product = r.get("product") if isinstance(r, dict) else None
        if isinstance(product, dict) and product.get("doc_id"):
            ages[product["doc_id"]] = effective_min_age(product)
    return ages


def _table_text(rows: list, notes: dict | None = None, private_results: list | None = None, highlights: dict | None = None) -> str:
    """A header, one line per product (its own sentence), and the ratings sentence. `notes` maps a doc_id to the cautions for it.

    `highlights` maps a doc_id to the model's one-sentence highlight (B6); it goes on the product's line after the price and
    before the cautions, so the claim check matches it to that product.

    The line prints the age the policy used, not the table row's specification age. Without the retrieved products it falls back
    to the row's own value.
    """
    lines = []
    policy_ages = _policy_ages(private_results)
    for r in rows:
        price = f"${r['price']:.2f}" if r["price"] is not None else "no listed price"
        shown = policy_ages[r["doc_id"]] if r.get("doc_id") in policy_ages else r["min_age_years"]
        age = f"recommended age {_age_text(shown)} and up" if shown is not None else "recommended age not stated"
        line = f"- {r['title']}: {age}, {price}."
        highlight = (highlights or {}).get(r.get("doc_id"))
        if highlight:
            line = f"{line} {highlight}"
        note = (notes or {}).get(r.get("doc_id"))
        lines.append(f"{line} {note}" if note else line)
    header = f"Here are {len(rows)} option{'s' if len(rows) != 1 else ''}:"
    return "\n".join([header, *lines, "The data has no customer ratings, so I cannot compare them by rating."])


def _policy_notes(state: dict) -> tuple[dict, dict]:
    """({doc_id: cautions}, {doc_id: warning flags}) for the kept products, recomputed with apply_age_policy.

    Nothing is stored by the retriever: this is the same pure function on the same products, so the two agree. When no child
    flag and no age is set the policy is off and there is nothing to say.
    """
    constraints = state.get("constraints") if isinstance(state.get("constraints"), dict) else {}
    plan = _age_plan(state, constraints)
    if not plan["applied"]:
        return {}, {}
    products = [r["product"] for r in state.get("private_results", []) if isinstance(r, dict) and isinstance(r.get("product"), dict)]
    result = apply_age_policy(products, plan["child_age_years"], plan["for_child"])
    warned = [item for item in result.kept if item.assessment.status == WARN]
    notes = {item.product["doc_id"]: caution for item, caution in zip(warned, result.cautions)}
    flags = {}
    for item in result.kept:
        doc_id = item.product["doc_id"]
        shown = [f for f in item.assessment.flags if f != "child_age_unknown"]
        if shown:
            flags[doc_id] = shown
        if "age_conflict" in shown:
            notes[doc_id] = f"{notes[doc_id]} {CONFLICT_NOTE}" if doc_id in notes else CONFLICT_NOTE
    return notes, flags


def _left_out_for_safety(state: dict) -> int:
    """How many products the age policy left out, read from the retriever step in state["steps"] (0 when it cannot be read)."""
    for step in reversed(state.get("steps") if isinstance(state.get("steps"), list) else []):
        if isinstance(step, dict) and step.get("node") == "retriever":
            output = step.get("output") if isinstance(step.get("output"), dict) else {}
            policy = output.get("age_policy") if isinstance(output.get("age_policy"), dict) else {}
            count = policy.get("excluded_count")
            return count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0
    return 0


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


def age_plan_for(state: dict) -> dict:
    """The age policy settings of this turn (child flags, stated age), the same ones the retriever used."""
    constraints = state.get("constraints") if isinstance(state.get("constraints"), dict) else {}
    return _age_plan(state, constraints)


def safety_problems(answer: dict, private_results: list, age_plan: dict | None = None) -> list[str]:
    """What age_safety.violations finds in the draft: a claim a named product does not make, a row the age policy excludes, a
    warned row without its safety flags. `age_plan` (from age_plan_for) turns the age assessment on; without it only the claims
    are checked. Evidence rows are the retrieved products, so a claim is judged against the product it is about."""
    products = [r["product"] for r in private_results if isinstance(r, dict) and isinstance(r.get("product"), dict)]
    assessments = {}
    if age_plan and age_plan.get("applied"):
        assessments = {p["doc_id"]: assess(p, age_plan["child_age_years"], age_plan["for_child"]) for p in products if p.get("doc_id")}
    return violations(answer, assessments, products)


# ---------------------------------------------------------------------------------------------
# Repair: keep only what can be verified
# ---------------------------------------------------------------------------------------------
def repair_answer(answer: dict, private_results: list, live_results: list, *, max_price=None, notes: dict | None = None,
                  age_plan: dict | None = None) -> dict:
    """The answer without what cannot be verified, and never a draft that still has a safety problem.

    First `_drop_unverified` removes rows and citations that were not retrieved. If the result still has a violation (an
    unsupported claim, an excluded row, missing safety flags) the answer is replaced by the safe text UNVERIFIED with the flag
    ungrounded_after_revision, so nothing the guard could not match to a product reaches the user.
    """
    fixed = _drop_unverified(answer, private_results, live_results, max_price=max_price, notes=notes)
    if not safety_problems(fixed, private_results, age_plan):
        return fixed
    flags = list(fixed["safety"]["flags"])
    if "ungrounded_after_revision" not in flags:
        flags.append("ungrounded_after_revision")
    return {**fixed, **_answer(UNVERIFIED, flags, missing=[]), "safety": {**fixed["safety"], "flags": flags}}


def _drop_unverified(answer: dict, private_results: list, live_results: list, *, max_price=None, notes: dict | None = None) -> dict:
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
    asked = bool(_CHEAPEST_LINE.match(answer.get("text", "").split("\n")[0]))      # the question asked for the cheapest: keep the sentence for the rows that remain
    fixed = {**answer, "comparison_table": kept, "citations": citations, "spoken_summary": _spoken(kept, max_price)}
    if len(kept) != len(rows):
        fixed["text"] = _table_text(kept, notes, private_results)
    return _with_cheapest(fixed, asked)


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


def _has_doc_id(result) -> bool:
    product = result.get("product") if isinstance(result, dict) else None
    return isinstance(product, dict) and isinstance(product.get("doc_id"), str) and bool(product["doc_id"])


def answerer(state: dict, deps) -> StepResult:
    results = state.get("private_results", [])
    unusable = sum(1 for r in results if not _has_doc_id(r))
    if unusable:                                  # a result without a doc_id cannot be cited: it is left out, with a note, and never raises
        state = {**state, "private_results": [r for r in results if _has_doc_id(r)]}
    step = _answerer(state, deps)
    if unusable:
        number = 1 + sum(1 for e in step.errors if e.startswith("answerer_note: "))
        step.errors = [*step.errors, f"answerer_note: {number}. {unusable} retrieved result{'s' if unusable != 1 else ''} without a doc_id "
                                     f"{'were' if unusable != 1 else 'was'} left out (a product without a doc_id cannot be cited)"]
    return step


def _answerer(state: dict, deps) -> StepResult:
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

    llm_calls, prompt, errors = [], None, []
    rows, citations, left_out = _build_rows(state, constraints)
    safety_left_out = _left_out_for_safety(state)
    notes, row_flags = _policy_notes(state)
    if not rows:
        if safety_left_out:
            text = ALL_LEFT_OUT.format(n=safety_left_out, s="" if safety_left_out == 1 else "s", was="was" if safety_left_out == 1 else "were")
            answer = _answer(text, flags, spoken=ALL_LEFT_OUT_SPOKEN)
            summary = "Every matching product was left out for safety: say so, do not recommend"
        else:
            answer = _answer(NO_MATCH, flags)
            summary = "No match: say so, do not guess"
    else:
        model = ask_model(state, rows, deps) if state.get("revisions", 0) < 1 else ModelOutcome()   # a revision never calls the model again
        text = _table_text(rows, notes, state.get("private_results", []), model.highlights)
        if left_out:
            text += f"\n{left_out} option{' was' if left_out == 1 else 's were'} left out because the current price is outside your budget."
        if safety_left_out:
            text += "\n" + LEFT_OUT_FOR_SAFETY.format(n=safety_left_out, s="" if safety_left_out == 1 else "s", was="was" if safety_left_out == 1 else "were")
        shown = list(flags)
        for row in rows:
            for flag in row_flags.get(row["doc_id"], []):
                if flag not in shown:
                    shown.append(flag)
        answer = _answer(text, shown, rows, citations, spoken=model.spoken or _spoken(rows, constraints.get("max_price")), missing=["rating"])
        answer = _with_cheapest(answer, bool(CHEAPEST_QUESTION.search(state.get("user_text") or "")))
        summary = f"Draft recommendation with a {len(rows)}-row comparison table" + (" and a model highlight on each line" if model.highlights else "")
        llm_calls, prompt, errors = model.llm_calls, model.prompt, model.errors
    report = state.get("critic_report")
    if state.get("revisions", 0) >= 1 and report and report.get("issues"):
        answer = repair_answer(answer, state.get("private_results", []), state.get("live_results", []), max_price=constraints.get("max_price"), notes=notes,
                               age_plan=age_plan_for(state))
        summary += " (repaired after the critic's issues)"
    return StepResult(updates={"draft_answer": answer}, summary=summary, output={"draft_chars": len(answer["text"])},
                      llm_calls=llm_calls, prompt=prompt, errors=errors)
