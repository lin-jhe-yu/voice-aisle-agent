"""Retriever: rag.search, then web.search when the plan asks for it, then reconcile private and live data.

Skeleton: one rag.search with the constraints as filters, one web.search about the top private match, and a
reconciliation by title (a missing price is never reported as an agreement). Issue B5 makes this a real hybrid retrieval. A failed tool is recorded and the turn
continues with what is available.
"""
from __future__ import annotations

import re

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


def retriever(state: dict, deps) -> StepResult:
    constraints = state.get("constraints", {})
    sources = state.get("plan", {}).get("sources", ["rag"])
    tool_calls, errors, private, live = [], [], [], []

    filters = {k: constraints[k] for k in ("max_price", "min_price", "child_age_years") if constraints.get(k) is not None}
    request = {"query": constraints.get("topic") or state["user_text"], "top_k": 3, "filters": filters}
    response, record = timed_tool_call("rag.search", deps.rag_search, request, "doc_id")
    tool_calls.append(record)
    if response is None:
        errors.append(f"rag.search failed: {record['error']}")
    else:
        private = response["results"]

    if "web" in sources and private:
        top = private[0]["product"]["title"]
        web_request = {"query": f"{top} price availability", "max_results": 2}
        web_response, web_record = timed_tool_call("web.search", deps.web_search, web_request, "url")
        tool_calls.append(web_record)
        if web_response is None:
            errors.append(f"web.search failed: {web_record['error']}")
        else:
            live = web_response["results"]

    reconciled = reconcile(private, live)
    conflicts = sum(1 for r in reconciled if r["conflict"])
    summary = f"{len(private)} private matches" + (f"; {len(live)} live results" if "web" in sources else "") \
        + (f"; {conflicts} price conflict(s)" if conflicts else "") + (" (a tool failed)" if errors else "")
    return StepResult(
        updates={"private_results": private, "live_results": live, "reconciled": reconciled},
        summary=summary, output={"reconciled": reconciled}, tool_calls=tool_calls, errors=errors,
    )
