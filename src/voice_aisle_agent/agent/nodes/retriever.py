"""Retriever: rag.search, then web.search when the plan asks for it, then reconcile private and live data.

One rag.search with the constraints as filters, one web.search about the top private match, and a reconciliation by title
(a missing price is never reported as an agreement). A failed tool is recorded and the turn continues with what is available.

The query is the topic (or, for a bare follow-up such as "which is cheapest", the last user message), plus the brand and the
preferences as words. The brand is a soft word, never a filter: a call that finds nothing is retried once without it and the step
output says brand_dropped. The tool is asked for TOOL_TOP_K results and the answer keeps MAX_PRIVATE, so the age policy can drop
products and still leave a full list. The step output also says which plan fields the results can serve.
"""
from __future__ import annotations

import re

from voice_aisle_agent.agent.guardrails.age_safety import UNDER_3, apply_age_policy
from voice_aisle_agent.agent.runtime import StepResult, timed_tool_call


def _words(text: str) -> set[str]:
    return {w for w in re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).split() if len(w) > 1}


def titles_match(private_title: str, live_title: str) -> bool:
    """A live title matches a private product if it contains every word of the private title."""
    p, l = _words(private_title), _words(live_title)
    return bool(p) and p <= l


def reconcile(private_results: list, live_results: list) -> list:
    """For each private product with a live match: the two prices, and whether they differ."""
    out = []
    for result in private_results:
        product = result["product"]
        for live in live_results:
            if titles_match(product["title"], live["title"]):
                private_price, live_price = product.get("price"), live.get("price")
                conflict = live_price is not None and private_price is not None and abs(live_price - private_price) > 0.005
                if live_price is None:
                    resolution = "live price unknown"                      # nothing was compared
                elif private_price is None:
                    resolution = "private price unknown; live price used"
                elif conflict:
                    resolution = "report the live price, cite both"
                else:
                    resolution = "prices agree"                           # only when both prices exist and match
                out.append({
                    "doc_id": product["doc_id"], "private_price": private_price, "live_price": live_price,
                    "live_url": live["url"], "conflict": bool(conflict), "resolution": resolution,
                })
                break
    return out


UNDER_3_FLAG_AGE = 2.0   # child_under_3 with no stated age: the router's convention for "under 3" (N - 1)
TOOL_TOP_K = 10          # asked of rag.search: some products may be dropped after the search
MAX_PRIVATE = 3          # kept for the answerer (it shows at most three rows)


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _clean(value) -> str | None:
    return value.strip() if _is_text(value) else None


def _clean_list(value) -> list[str]:
    return [item.strip() for item in value if _is_text(item)] if isinstance(value, list) else []


def _last_user_message(messages) -> str | None:
    """The text of the last user message in the history, or None (an odd history never raises)."""
    for message in reversed(messages if isinstance(messages, list) else []):
        if isinstance(message, dict) and message.get("role") == "user" and _is_text(message.get("content")):
            return message["content"].strip()
    return None


def _query(state: dict, constraints: dict, *, with_brand: bool = True) -> str:
    """Topic (own or remembered), else the last user message for a bare follow-up, else the user text; plus brand and preferences."""
    memory = state.get("memory_constraints")
    topic = _clean(constraints.get("topic")) or _clean((memory if isinstance(memory, dict) else {}).get("topic"))
    base = topic
    if base is None and state.get("intent") == "comparison":
        base = _last_user_message(state.get("messages"))         # a bare follow-up: the question it is about
    if base is None:
        base = str(state.get("user_text") or "").strip()
    parts = [base]
    extras = ([_clean(constraints.get("brand"))] if with_brand else []) + _clean_list(constraints.get("preferences"))
    for word in extras:
        if word and word.lower() not in " ".join(parts).lower():
            parts.append(word)
    return " ".join(p for p in parts if p)


def _filters(constraints: dict, age_plan: dict) -> dict:
    filters = {k: constraints[k] for k in ("max_price", "min_price") if constraints.get(k) is not None}
    if age_plan["child_age_years"] is not None:
        filters["child_age_years"] = age_plan["child_age_years"]      # the stated age, or 2 for the child_under_3 flag alone
    if age_plan["exclude_unknown_age"]:
        filters["exclude_unknown_age"] = True
    sub_categories = _clean_list(constraints.get("sub_categories"))
    if sub_categories:
        filters["sub_categories"] = sub_categories            # already mapped to the ten names by the router
    return filters


def _age_plan(state: dict, constraints: dict) -> dict:
    """What the age policy needs from the flags and the constraints (docs/safety.md, B7).

    A child flag or a stated age turns the policy on. A known age is used as it is. A `child_under_3` flag with no age uses
    UNDER_3_FLAG_AGE. A child under 3 also asks the tool to leave out products with an unknown age. `for_child` with no age sends
    nothing extra; the policy then only drops collector products (13+) and warns about unknown age and small parts.
    """
    flags = state.get("safety_flags")
    flags = {f for f in flags if isinstance(f, str)} if isinstance(flags, list) else set()
    age = constraints.get("child_age_years")
    age = float(age) if isinstance(age, (int, float)) and not isinstance(age, bool) else None
    under_3_flag = "child_under_3" in flags
    for_child = bool(flags & {"for_child", "child_under_3"}) or age is not None
    if age is None and under_3_flag:
        age = UNDER_3_FLAG_AGE
    return {"applied": for_child, "child_age_years": age, "for_child": for_child,
            "exclude_unknown_age": age is not None and age < UNDER_3}


def _apply_age_policy(private: list, plan: dict) -> tuple[list, dict]:
    """The entries the policy keeps (in order), and the part of the step output that says what it dropped."""
    report = {**plan, "excluded_doc_ids": [], "excluded_count": 0, "excluded_reasons": {}}
    if not plan["applied"] or not private:
        return private, report
    result = apply_age_policy([entry["product"] for entry in private], plan["child_age_years"], plan["for_child"])
    excluded = {item.product["doc_id"]: item.assessment.reasons for item in result.excluded}
    kept = [entry for entry in private if entry["product"]["doc_id"] not in excluded]
    report.update(excluded_doc_ids=[e["product"]["doc_id"] for e in private if e["product"]["doc_id"] in excluded],
                  excluded_count=len(excluded), excluded_reasons=excluded)
    return kept, report


# Which product field serves each comparison criterion of the plan. "source" is always served (the retriever names the source).
CRITERION_FIELD = {"price": "price", "recommended age": "min_age_years", "minimum age": "min_age_years", "brand": "brand",
                   "citation": "doc_id", "piece count": "piece_count", "price per piece": "price_per_piece",
                   "small-parts warning": "features_text"}


def _coverage(plan, private: list, live: list) -> dict:
    """Which of the plan's retrieval_fields and comparison_criteria these results can serve. Nothing is stripped."""
    plan = plan if isinstance(plan, dict) else {}
    fields, criteria = _clean_list(plan.get("retrieval_fields")), _clean_list(plan.get("comparison_criteria"))
    products = [r["product"] for r in private]

    def has(field: str) -> bool:
        return any(p.get(field) is not None for p in products)

    def served(criterion: str) -> bool:
        if criterion == "source":
            return True
        if criterion == "availability":                         # only when a live result says it explicitly
            return any(r.get("availability") in ("in_stock", "out_of_stock") for r in live)
        field = CRITERION_FIELD.get(criterion)
        return field is not None and has(field)

    return {"fields": {"requested": fields, "missing": [f for f in fields if not has(f)]},
            "criteria": {"requested": criteria, "served": [c for c in criteria if served(c)], "not_served": [c for c in criteria if not served(c)]}}


def _private_problem(entry) -> str | None:
    """Why a rag.search entry cannot be used (the answerer reads doc_id, score, and the product's doc_id and title)."""
    if not isinstance(entry, dict):
        return "not an object"
    if not _is_text(entry.get("doc_id")):
        return "no doc_id"
    if not isinstance(entry.get("score"), (int, float)) or isinstance(entry["score"], bool):
        return "no score"
    product = entry.get("product")
    if not isinstance(product, dict):
        return "no product"
    if not _is_text(product.get("title")) or not _is_text(product.get("doc_id")):
        return "the product has no title or doc_id"
    if entry["doc_id"] != product["doc_id"]:       # the answerer cites the product's id; a mismatch would drop it without a trace
        return "doc_id does not match the product's doc_id"
    return None


def _live_problem(entry) -> str | None:
    """Why a web.search entry cannot be used. A null price or availability is fine; a price that is not a number is not."""
    if not isinstance(entry, dict):
        return "not an object"
    for key in ("title", "url", "retrieved_at"):
        if not _is_text(entry.get(key)):
            return f"no {key}"
    price = entry.get("price")
    if price is not None and (not isinstance(price, (int, float)) or isinstance(price, bool)):
        return "price is not a number"
    return None


def _usable(tool: str, entries: list, problem) -> tuple[list, list]:
    """The entries that pass `problem`, and one note per entry that was skipped (numbered from 1)."""
    kept, notes = [], []
    for number, entry in enumerate(entries, start=1):
        why = problem(entry)
        if why:
            notes.append(f"retriever: skipped {tool} result {number}: {why}")
        else:
            kept.append(entry)
    return kept, notes


def retriever(state: dict, deps) -> StepResult:
    constraints = state.get("constraints", {})
    sources = state.get("plan", {}).get("sources", ["rag"])
    tool_calls, errors, private, live = [], [], [], []

    brand = _clean(constraints.get("brand"))
    query = _query(state, constraints)
    age_plan = _age_plan(state, constraints)
    request = {"query": query, "top_k": TOOL_TOP_K, "filters": _filters(constraints, age_plan)}
    age_report = {**age_plan, "excluded_doc_ids": [], "excluded_count": 0, "excluded_reasons": {}}
    response, record = timed_tool_call("rag.search", deps.rag_search, request, "doc_id")
    tool_calls.append(record)
    brand_dropped = False
    retry_query = _query(state, constraints, with_brand=False)
    if response is not None and brand and not response["results"] and retry_query != query:
        brand_dropped = True                                       # the brand is a soft word: ask again without it, once
        request = {**request, "query": retry_query}
        response, record = timed_tool_call("rag.search", deps.rag_search, request, "doc_id")
        tool_calls.append(record)
    if response is None:
        errors.append(f"rag.search failed: {record['error']}")
    else:
        private, notes = _usable("rag.search", response["results"], _private_problem)
        errors.extend(notes)
        private, age_report = _apply_age_policy(private, age_plan)      # excluded products never reach the answerer
        private = private[:MAX_PRIVATE]

    if "web" in sources and private:
        top = private[0]["product"]["title"]
        web_request = {"query": f"{top} price availability", "max_results": 2}
        web_response, web_record = timed_tool_call("web.search", deps.web_search, web_request, "url")
        tool_calls.append(web_record)
        if web_response is None:
            errors.append(f"web.search failed: {web_record['error']}")
        else:
            live, notes = _usable("web.search", web_response["results"], _live_problem)
            errors.extend(notes)

    reconciled = reconcile(private, live)
    conflicts = sum(1 for r in reconciled if r["conflict"])
    summary = f"{len(private)} private matches" + (f"; {len(live)} live results" if "web" in sources else "") \
        + (f"; {conflicts} price conflict(s)" if conflicts else "") + (" (a tool failed or a result was skipped)" if errors else "")
    return StepResult(
        updates={"private_results": private, "live_results": live, "reconciled": reconciled},
        summary=summary, tool_calls=tool_calls, errors=errors,
        output={"reconciled": reconciled, "query": request["query"], "top_k": TOOL_TOP_K, "brand_dropped": brand_dropped,
                "age_policy": age_report, "plan_coverage": _coverage(state.get("plan"), private, live)},
    )
