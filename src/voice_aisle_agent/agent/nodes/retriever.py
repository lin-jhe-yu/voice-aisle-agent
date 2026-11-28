"""Retriever: rag.search, then web.search when the plan asks for it, then reconcile private and live data.

One rag.search with the constraints as filters, one web.search about the top private match, and a reconciliation by title and
brand (see the matching section below; a missing price is never reported as an agreement). A failed tool is recorded and the turn continues with what is available.

The query is the topic (or, for a bare follow-up such as "which is cheapest", the last user message), plus the brand and the
preferences as words. The brand is a soft word, never a filter: a call that finds nothing is retried once without it and the step
output says brand_dropped. Of the products returned, those whose brand or title matches the brand hint (approximately, so a
misheard name still counts) move to the front before the list is cut; the step output lists them under brand_hint. The tool is asked for TOOL_TOP_K results and the answer keeps MAX_PRIVATE, so the age policy can drop
products and still leave a full list. The step output also says which plan fields the results can serve.
"""
from __future__ import annotations

import difflib
import re
from urllib.parse import urlparse

from voice_aisle_agent.agent.guardrails.age_safety import UNDER_3, apply_age_policy
from voice_aisle_agent.agent.runtime import StepResult, timed_tool_call


# ---- Matching by title and brand (B5): the brand hint and the private/live reconciliation --------------------------------
#
# Amazon titles are long ("Melissa & Doug Counting Shape Stacker (Wooden Educational Toy with 55 Shapes ...)") and live titles
# are short and carry a store name ("Amazon.com: ...", "... : Target"). So a live result matches a private product when most of
# the live title's words, other than the brand and store words, are in the private title. The brand is checked on its own,
# approximately, because a spoken brand can be misheard ("Melissa and Dug"). Numbers (piece counts, model numbers) must agree.

BRAND_MATCH_RATIO = 0.85      # difflib ratio for an approximate brand; "melissa and dug" vs "melissa and doug" is 0.97
BRAND_FUZZY_MIN_LEN = 5       # shorter brands must match exactly, so "gun" never matches GUND and "ty" never matches "toy"
TITLE_MATCH_MIN = 0.6         # share of the live title's product words found in the private title
TITLE_MATCH_NO_BRAND = 0.8    # the same share when the private product's brand is known but missing from the live title
TITLE_MIN_SHARED = 2          # product words both titles must share (besides the brand)

_STOPWORDS = frozenset("a an and the of for with by in on to from at or as is it this that".split())
# Store, page, and category words in live titles ("Amazon.com: ... : Toys & Games"). They never count on either side: they
# say nothing about which product it is.
_STORE_WORDS = frozenset(
    "amazon com www shop store online official site buy toy toys game games walmart target kohls macys bestbuy best "
    "barnesandnoble barnes noble costco samsclub sams club kmart zulily".split()
)


def _normalize(text) -> str:
    """Lower case, '&' read as 'and', punctuation to spaces, single spaces."""
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower().replace("&", " and ")).split())


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _title_words(text) -> set[str]:
    return {_stem(w) for w in _normalize(text).split() if w not in _STOPWORDS and (len(w) > 1 or w.isdigit())}


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    return len(a) >= BRAND_FUZZY_MIN_LEN and difflib.SequenceMatcher(None, a, b).ratio() >= BRAND_MATCH_RATIO


def brand_in(brand, product_brand, title) -> bool:
    """Whether `brand` is the product's brand or appears in its title, allowing a small spelling difference.

    The title is checked too because about half of the catalog has no extracted brand, and some titles put the brand at the end
    ("Creative LEGO Brick Set by LEGO Education").
    """
    wanted = _normalize(brand)
    if not wanted:
        return False
    if _is_text(product_brand) and _close(wanted, _normalize(product_brand)):
        return True
    words, size = _normalize(title).split(), len(wanted.split())
    return any(_close(wanted, " ".join(words[i:i + size])) for i in range(len(words) - size + 1))


def rank_by_brand(private: list, brand) -> tuple[list, list]:
    """Entries whose product matches the brand hint first, each group in the tool's order; and the matched doc_ids."""
    if not _is_text(brand):
        return private, []
    matched = [e for e in private if brand_in(brand, e["product"].get("brand"), e["product"]["title"])]
    return matched + [e for e in private if e not in matched], [e["product"]["doc_id"] for e in matched]


def title_score(private_title, live_title, *, private_brand=None, live_domain=None) -> float:
    """How well a live title matches a private product, from 0 to 1. 0 when it cannot be the same product.

    The score is the share of the live title's product words (not brand, store, or domain words) that the private title has.
    At least two product words must be shared (one if the private title has only one), or the live title's only product word
    must be a model number of three digits or more ("LEGO 10696").
    Two titles whose numbers are all different ("500 piece" and "1000 piece") score 0.
    """
    private_words, live_words = _title_words(private_title), _title_words(live_title)
    brand_words = _title_words(private_brand) if _is_text(private_brand) else set()
    domain_words = _title_words(re.sub(r"\.", " ", str(live_domain or "")))
    noise = _STORE_WORDS | (domain_words - private_words)      # a domain that is also a product word ("lego") still counts
    p, l = private_words - brand_words - _STORE_WORDS, live_words - brand_words - noise
    if not p or not l:
        return 0.0
    p_numbers, l_numbers = {w for w in p if w.isdigit()}, {w for w in l if w.isdigit()}
    if p_numbers and l_numbers and not p_numbers & l_numbers:
        return 0.0
    shared = p & l
    model_number = len(l) == 1 and len(shared) == 1 and next(iter(shared)).isdigit() and len(next(iter(shared))) >= 3
    if len(shared) < min(TITLE_MIN_SHARED, len(p)) and not model_number:   # one word in common is not a match ("LEGO 10696" is),
        return 0.0                                                          # unless the product has only one ("Acme Kit")
    return round(len(shared) / len(l), 3)


def titles_match(private_title, live_title, *, private_brand=None, live_domain=None) -> bool:
    """A live title matches a private product when `title_score` reaches the threshold (higher if the known brand is absent)."""
    score = title_score(private_title, live_title, private_brand=private_brand, live_domain=live_domain)
    brand_seen = not _is_text(private_brand) or brand_in(private_brand, None, live_title)
    return score >= (TITLE_MATCH_MIN if brand_seen else TITLE_MATCH_NO_BRAND)


# Live results that cannot be one product's page are never matched (Gate 2, #20): a video page with an empty snippet scored 0.8
# against the volcano kit, and a Walmart brand page carried another product's price. They stay in live_results; reconcile only
# skips them and lists them, with the reason, in the step output.
_NON_PRODUCT_PATHS = (
    ("/live/video/", "a video page"), ("/vdp/", "a video page"), ("/video/", "a video page"), ("/videos/", "a video page"),
    ("/c/", "a brand or category page"), ("/cp/", "a brand or category page"), ("/browse/", "a brand or category page"),
    ("/brand/", "a brand or category page"), ("/brands/", "a brand or category page"), ("/category/", "a brand or category page"),
    ("/b/", "a brand or category page"), ("/stores/", "a brand or category page"),
    ("/search", "a search page"), ("/s/", "a search page"),
)


def live_page_problem(live: dict) -> str | None:
    """Why a live result cannot be one product's page, or None. Checked on the URL path and the snippet only."""
    if not _is_text(live.get("snippet")):
        return "empty snippet"
    parsed = urlparse(str(live.get("url") or ""))
    path = (parsed.path or "/").lower()
    if not path.endswith("/"):
        path += "/"
    for marker, reason in _NON_PRODUCT_PATHS:
        if marker in path:
            return reason
    if "/collections/" in path and "/products/" not in path:            # a shop's collection page, not /collections/x/products/y
        return "a brand or category page"
    if path == "/" or (parsed.path in ("", "/s") and parsed.query):   # a home page, or Amazon's /s?k= search
        return "a search page" if parsed.query else "a home page"
    return None


def _best_live(product: dict, live_results: list, used: set) -> tuple[dict | None, float]:
    """The unused live result that matches this product best, and its score."""
    best, best_score = None, 0.0
    for number, live in enumerate(live_results):
        if number in used or live_page_problem(live):
            continue
        kwargs = {"private_brand": product.get("brand"), "live_domain": live.get("source_domain")}
        if titles_match(product["title"], live["title"], **kwargs):
            score = title_score(product["title"], live["title"], **kwargs)
            if score > best_score:
                best, best_score = (number, live), score
    return best, best_score


EXPLICIT_AVAILABILITY = ("in_stock", "out_of_stock")   # anything else is reported as "unknown" (Lawrence's note on #64)


def reconcile(private_results: list, live_results: list) -> list:
    """For each private product with a live match: the two prices, whether they differ, and the live availability.

    Each live result is matched to at most one product: the best-scoring one, products taken in the retriever's order.
    A live result that is not a product page (`live_page_problem`) is never matched. `availability` is the live result's
    own value when it is explicit (in_stock or out_of_stock), otherwise "unknown"; `live_domain` names the site.
    """
    out, used = [], set()
    for result in private_results:
        product = result["product"]
        best, score = _best_live(product, live_results, used)
        if best is None:
            continue
        number, live = best
        used.add(number)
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
            "live_url": live["url"], "conflict": bool(conflict), "resolution": resolution, "match_score": score,
            "availability": live.get("availability") if live.get("availability") in EXPLICIT_AVAILABILITY else "unknown",
            "live_domain": live.get("source_domain"),
        })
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
    tool_calls, errors, private, live, brand_matched = [], [], [], [], []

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
        private, brand_matched = rank_by_brand(private, brand)          # the brand hint: its products first, before the cut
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
                "brand_hint": {"brand": brand, "matched_doc_ids": brand_matched},
                "age_policy": age_report, "plan_coverage": _coverage(state.get("plan"), private, live),
                "live_skipped": [{"url": r.get("url"), "reason": live_page_problem(r)} for r in live if live_page_problem(r)]},
    )
