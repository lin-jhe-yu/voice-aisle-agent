"""The retriever node (issue B5, PR-2): the query, the rag.search request, the brand retry, the entry checks, and the age policy.

No network, no keys: the fake tools of fakes.py, wrapped so every request is kept, and small scripted clients where a case needs
a reply the fixtures cannot give. Run one group alone with: pytest tests/unit/test_retriever.py -k brand
"""
import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.agent.nodes.retriever import retriever

BASE_PRODUCT = FakeRagSearch()({"query": "volcano science kit", "top_k": 1})["results"][0]


class Spy:
    """Wraps a tool: keeps every request it gets and passes it on."""

    def __init__(self, tool=None):
        self.tool = tool or FakeRagSearch()
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.tool(request)


def run(text="volcano science kit", *, constraints=None, intent="product_search", messages=None, memory=None, rag=None, sources=("rag",), plan=None):
    rag = rag or Spy()
    state = {"user_text": text, "constraints": constraints or {}, "intent": intent, "messages": messages or [],
             "memory_constraints": memory or {}, "plan": plan if plan is not None else {"sources": list(sources)}}
    result = retriever(state, Dependencies(rag_search=rag, web_search=FakeWebSearch()))
    return result, rag


def query_of(**kwargs):
    _, rag = run(**kwargs)
    return rag.requests[0]["query"]


# ---- the query ------------------------------------------------------------------------------------------
def test_the_query_is_the_topic_when_there_is_one():
    assert query_of(text="something for a rainy day", constraints={"topic": "puzzle"}) == "puzzle"


def test_the_query_is_the_user_text_when_there_is_no_topic_and_no_follow_up():
    assert query_of(text="a gift for my 5 year old") == "a gift for my 5 year old"


def test_the_brand_and_the_preferences_are_words_of_the_query():
    q = query_of(constraints={"topic": "stacking cups", "brand": "Melissa and Doug", "preferences": ["wooden", "pink"]})
    assert q == "stacking cups Melissa and Doug wooden pink"


def test_a_brand_or_preference_the_text_already_says_is_not_repeated():
    q = query_of(text="Melissa and Doug stacking cups", constraints={"brand": "Melissa and Doug", "preferences": ["Stacking"]})
    assert q.lower().count("melissa and doug") == 1 and q.lower().count("stacking") == 1


@pytest.mark.parametrize("junk", [None, 5, ["Lego"], "  ", {"a": 1}])
def test_a_junk_brand_adds_nothing(junk):
    assert query_of(constraints={"topic": "puzzle", "brand": junk}) == "puzzle"


@pytest.mark.parametrize("junk", [None, "wooden", [None, 5], [], [" "]])
def test_junk_preferences_add_nothing(junk):
    assert query_of(constraints={"topic": "puzzle", "preferences": junk}) == "puzzle"


FOLLOW_UP_MESSAGES = [{"role": "user", "content": "a wooden puzzle for my 5 year old"}, {"role": "assistant", "content": "Here are two options."}]


def test_a_bare_follow_up_without_a_topic_is_built_from_the_last_user_message():
    q = query_of(text="which is cheapest", intent="comparison", messages=FOLLOW_UP_MESSAGES)
    assert q == "a wooden puzzle for my 5 year old"


def test_a_bare_follow_up_uses_the_last_of_several_user_messages():
    messages = [{"role": "user", "content": "first"}, {"role": "assistant", "content": "a"}, *FOLLOW_UP_MESSAGES]
    assert query_of(text="which is cheapest", intent="comparison", messages=messages) == "a wooden puzzle for my 5 year old"


def test_a_bare_follow_up_with_the_remembered_topic_uses_the_topic_and_adds_the_brand():
    q = query_of(text="which is cheapest", intent="comparison", messages=FOLLOW_UP_MESSAGES, constraints={"topic": "puzzle", "brand": "Brightwood"})
    assert q == "puzzle Brightwood"


def test_the_remembered_topic_counts_when_the_constraints_lost_it():
    q = query_of(text="which is cheapest", intent="comparison", messages=FOLLOW_UP_MESSAGES, memory={"topic": "science kit"})
    assert q == "science kit"


def test_a_follow_up_with_no_history_falls_back_to_the_user_text():
    assert query_of(text="which is cheapest", intent="comparison", messages=[]) == "which is cheapest"


def test_a_product_question_with_history_still_uses_its_own_text_not_the_last_message():
    assert query_of(text="a science kit", intent="product_search", messages=FOLLOW_UP_MESSAGES) == "a science kit"


@pytest.mark.parametrize("messages", [None, "x", [None], [{"role": "assistant", "content": "only me"}], [{"role": "user", "content": 5}], [{"role": "user"}]])
def test_odd_history_never_raises_and_falls_back_to_the_user_text(messages):
    q = query_of(text="which is cheapest", intent="comparison", messages=messages)
    assert q == "which is cheapest"


# ---- the request: top_k and filters ----------------------------------------------------------------------
def test_the_tool_is_asked_for_10_and_the_answer_is_trimmed_to_3_in_rank_order():
    result, rag = run("kit", constraints={"topic": "kit"})
    assert rag.requests[0]["top_k"] == 10
    full = FakeRagSearch()({"query": "kit", "top_k": 10})["results"]
    assert len(full) > 3
    assert [r["doc_id"] for r in result.updates["private_results"]] == [r["doc_id"] for r in full[:3]]


def test_fewer_than_3_results_are_all_kept():
    result, _ = run("jigsaw", constraints={"topic": "jigsaw", "max_price": 13})
    assert 0 < len(result.updates["private_results"]) < 3


def test_sub_categories_are_sent_when_the_constraints_have_them():
    _, rag = run(constraints={"topic": "puzzle", "sub_categories": ["Puzzles", "Building Toys"]})
    assert rag.requests[0]["filters"]["sub_categories"] == ["Puzzles", "Building Toys"]


@pytest.mark.parametrize("value", [None, [], "Puzzles", 5, [None], {"a": 1}])
def test_no_sub_categories_filter_is_sent_for_an_empty_or_junk_value(value):
    _, rag = run(constraints={"topic": "puzzle", "sub_categories": value})
    assert "sub_categories" not in rag.requests[0]["filters"]


def test_junk_items_in_sub_categories_are_dropped_and_the_strings_kept():
    _, rag = run(constraints={"topic": "puzzle", "sub_categories": ["Puzzles", None, 5]})
    assert rag.requests[0]["filters"]["sub_categories"] == ["Puzzles"]


def test_the_price_and_age_filters_are_still_sent():
    _, rag = run(constraints={"topic": "kit", "max_price": 30, "min_price": 10, "child_age_years": 9})
    assert rag.requests[0]["filters"] == {"max_price": 30, "min_price": 10, "child_age_years": 9}


def test_sub_categories_filter_the_results_through_the_fake():
    result, _ = run(constraints={"topic": "kit", "sub_categories": ["Learning & Education"]})
    assert result.updates["private_results"] and {r["product"]["sub_category"] for r in result.updates["private_results"]} == {"Learning & Education"}


# ---- the brand is a soft word: a zero-result call is retried once without it ---------------------------------
class Scripted:
    """A rag client that answers by rule: `empty_when` says which requests get no results."""

    def __init__(self, empty_when, always_empty=False, fail_second=False):
        self.empty_when, self.always_empty, self.fail_second, self.requests = empty_when, always_empty, fail_second, []

    def __call__(self, request):
        self.requests.append(request)
        if self.fail_second and len(self.requests) == 2:
            raise RuntimeError("boom")
        reply = FakeRagSearch()({"query": "kit", "top_k": 3})
        if self.always_empty or self.empty_when(request):
            return {**reply, "results": [], "count": 0}
        return reply


def test_a_zero_result_call_with_a_brand_is_retried_once_without_the_brand_and_says_so():
    rag = Scripted(lambda r: "Zorblax" in r["query"])
    result, _ = run(constraints={"topic": "kit", "brand": "Zorblax"}, rag=rag)
    assert [r["query"] for r in rag.requests] == ["kit Zorblax", "kit"]
    assert result.output["brand_dropped"] is True and result.updates["private_results"]
    assert [t["tool"] for t in result.tool_calls] == ["rag.search", "rag.search"] and result.errors == []


def test_a_call_with_a_brand_that_finds_something_is_not_retried():
    rag = Scripted(lambda r: False)
    result, _ = run(constraints={"topic": "kit", "brand": "Brightwood"}, rag=rag)
    assert len(rag.requests) == 1 and result.output["brand_dropped"] is False


def test_the_retry_keeps_every_filter_and_changes_only_the_query():
    rag = Scripted(lambda r: "Zorblax" in r["query"])
    run(constraints={"topic": "kit", "brand": "Zorblax", "max_price": 30, "sub_categories": ["Puzzles"]}, rag=rag)
    first, second = rag.requests
    assert first["filters"] == second["filters"] and first["top_k"] == second["top_k"] == 10 and second["query"] == "kit"


def test_no_brand_means_no_retry_even_when_there_are_no_results():
    rag = Scripted(lambda r: True)
    result, _ = run(constraints={"topic": "kit"}, rag=rag)
    assert len(rag.requests) == 1 and result.output["brand_dropped"] is False and result.updates["private_results"] == []


def test_a_retry_that_also_returns_nothing_is_an_empty_result_not_a_third_call():
    rag = Scripted(lambda r: True)
    result, _ = run(constraints={"topic": "kit", "brand": "Zorblax"}, rag=rag)
    assert len(rag.requests) == 2 and result.updates["private_results"] == [] and result.errors == []
    assert result.output["brand_dropped"] is True


def test_a_retry_that_fails_is_an_error_result_as_before():
    rag = Scripted(lambda r: "Zorblax" in r["query"], fail_second=True)
    result, _ = run(constraints={"topic": "kit", "brand": "Zorblax"}, rag=rag)
    assert [t["status"] for t in result.tool_calls] == ["ok", "error"]
    assert result.errors == ["rag.search failed: RuntimeError: boom"] and result.updates["private_results"] == []


def test_a_first_call_that_fails_is_not_retried():
    rag = FakeRagSearch(mode="raises")
    result, _ = run(constraints={"topic": "kit", "brand": "Zorblax"}, rag=rag)
    assert rag.calls == 1 and result.tool_calls[0]["status"] == "error" and result.output["brand_dropped"] is False


# ---- an entry whose doc_id differs from its product's doc_id is skipped (Diana's review of #89) ----------------
def test_an_entry_whose_doc_id_differs_from_the_product_is_skipped_with_a_numbered_note():
    reply = FakeRagSearch()({"query": "kit", "top_k": 4})
    bad = {**reply["results"][0], "doc_id": "fx-9999"}
    mixed = {**reply, "results": [bad, *reply["results"][1:]]}
    result, _ = run(constraints={"topic": "kit"}, rag=lambda request: mixed)
    ids = [r["doc_id"] for r in result.updates["private_results"]]
    assert "fx-9999" not in ids and reply["results"][0]["doc_id"] not in ids and ids == [r["doc_id"] for r in reply["results"][1:4]]
    assert result.errors == ["retriever: skipped rag.search result 1: doc_id does not match the product's doc_id"]


def test_the_matching_entries_raise_no_note():
    result, _ = run(constraints={"topic": "kit"})
    assert result.errors == []


# ---- plan-field coverage in the step output; the products are never stripped -----------------------------------
PLAN = {"sources": ["rag"], "retrieval_fields": ["doc_id", "title", "price", "brand", "min_age_years", "features_text", "piece_count", "price_per_piece", "rating"],
        "comparison_criteria": ["price", "recommended age", "brand", "source", "citation", "piece count", "price per piece", "small-parts warning",
                                "availability", "something new"]}


def test_the_step_output_says_which_plan_fields_and_criteria_the_results_can_serve():
    result, _ = run(constraints={"topic": "jigsaw"}, plan=PLAN)
    coverage = result.output["plan_coverage"]
    assert coverage["fields"]["requested"] == PLAN["retrieval_fields"]
    assert "rating" in coverage["fields"]["missing"] and "title" not in coverage["fields"]["missing"]       # rating is null for every product
    served, not_served = coverage["criteria"]["served"], coverage["criteria"]["not_served"]
    assert {"price", "recommended age", "brand", "source", "citation"} <= set(served)
    assert "availability" in not_served and "something new" in not_served                                   # no live result, and an unknown name
    assert set(served) | set(not_served) == set(PLAN["comparison_criteria"]) and not set(served) & set(not_served)


def test_a_field_that_is_null_in_every_result_is_reported_missing():
    result, _ = run(constraints={"topic": "kit"}, plan={"sources": ["rag"], "retrieval_fields": ["brand", "piece_count"]})
    products = [r["product"] for r in result.updates["private_results"]]
    expected_missing = [f for f in ("brand", "piece_count") if all(p.get(f) is None for p in products)]
    assert result.output["plan_coverage"]["fields"]["missing"] == expected_missing


def test_availability_is_served_only_when_a_live_result_says_it_explicitly():
    result, _ = run(constraints={"topic": "volcano science kit"}, sources=("rag", "web"),
                    plan={"sources": ["rag", "web"], "comparison_criteria": ["availability"]})
    live = result.updates["live_results"]
    explicit = any(r.get("availability") in ("in_stock", "out_of_stock") for r in live)
    assert ("availability" in result.output["plan_coverage"]["criteria"]["served"]) is explicit


def test_a_missing_or_junk_plan_gives_an_empty_coverage_and_never_raises():
    for plan in ({}, {"retrieval_fields": None, "comparison_criteria": "price"}, {"retrieval_fields": [None, 5], "comparison_criteria": [None]}):
        result, _ = run(constraints={"topic": "kit"}, plan=plan)
        coverage = result.output["plan_coverage"]
        assert coverage["fields"]["requested"] == [] and coverage["criteria"]["requested"] == []


def test_the_products_are_kept_whole_for_the_guard_and_the_answerer():
    result, _ = run(constraints={"topic": "kit"}, plan={"sources": ["rag"], "retrieval_fields": ["title"]})
    raw = {r["doc_id"]: r["product"] for r in FakeRagSearch()({"query": "kit", "top_k": 10})["results"]}
    for entry in result.updates["private_results"]:
        assert entry["product"] == raw[entry["doc_id"]] and {"title", "features_text", "min_age_years"} <= set(entry["product"])
