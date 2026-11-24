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


# ======================================================================================================
# The age policy in the retriever (B5 PR-2, second commit). Products come from a small custom file, because the
# fixtures have no product with a small-parts warning.
# ======================================================================================================
import json  # noqa: E402

from voice_aisle_agent.agent.conversation import Conversation  # noqa: E402
from voice_aisle_agent.agent.guardrails.age_safety import apply_age_policy  # noqa: E402

TEMPLATE = {**BASE_PRODUCT["product"]}


def toy(doc_id, title, age, features="A toy for play.", price=9.99, sub="Stuffed Animals & Plush Toys"):
    return {**TEMPLATE, "doc_id": doc_id, "title": title, "min_age_years": age, "features_text": features, "price": price, "sub_category": sub,
            "brand": None, "piece_count": None, "price_per_piece": None, "price_outlier": False, "price_missing": False,
            "category_path": f"Toys & Games | {sub}"}


POLICY_PRODUCTS = [
    toy("sp-baby", "Soft Rattle Ball toy", 0.5),                                  # under-3 safe: stated age 0.5, no warning
    toy("sp-two", "Chunky Wooden toy Puzzle", 2),                                 # stated age 2
    toy("sp-small1", "Bead Play toy Set", 1, "A toy with small parts. Choking hazard."),   # small parts, spec age 1: the server keeps it for a 2-year-old
    toy("sp-small3", "Craft Bead toy Kit", 3, "A toy with small parts."),         # small parts, spec age 3
    toy("sp-unknown", "Mystery Plush toy", None),                                 # age not stated
    toy("sp-texty", "Racing toy Cars, Ages 8+", 3),                               # spec age 3, but the title says 8+: effective age 8
    toy("sp-adult", "Collector Display Dragon toy", 14),                          # 13+: a collector product
]
POLICY_IDS = {p["doc_id"] for p in POLICY_PRODUCTS}


@pytest.fixture
def policy_rag(tmp_path):
    path = tmp_path / "policy_products.json"
    path.write_text(json.dumps(POLICY_PRODUCTS), encoding="utf-8")
    return lambda **kwargs: Spy(FakeRagSearch(path, **kwargs))


def policy_run(rag, *, flags=(), age=None, text="a toy", topic="toy", **extra):
    constraints = {"topic": topic, **({"child_age_years": age} if age is not None else {}), **extra}
    state = {"user_text": text, "constraints": constraints, "intent": "product_search", "safety_flags": list(flags),
             "messages": [], "memory_constraints": {}, "plan": {"sources": ["rag"]}}
    result = retriever(state, Dependencies(rag_search=rag, web_search=FakeWebSearch()))
    return result, {r["doc_id"] for r in result.updates["private_results"]}


def test_for_child_with_a_known_age_sends_the_age_and_drops_what_the_policy_excludes(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=["for_child"], age=5)
    assert rag.requests[0]["filters"] == {"child_age_years": 5}                                # no exclude_unknown_age for a child of 5
    assert "sp-adult" not in ids and "sp-texty" not in ids                                       # server: 14 > 5; policy: effective age 8 > 5
    policy = result.output["age_policy"]
    assert policy["applied"] is True and policy["child_age_years"] == 5 and policy["for_child"] is True
    assert policy["excluded_doc_ids"] == ["sp-texty"] and policy["excluded_count"] == 1          # what the policy dropped, not the server
    assert "effective" in " ".join(policy["excluded_reasons"]["sp-texty"]) or "minimum age" in " ".join(policy["excluded_reasons"]["sp-texty"])


def test_a_product_with_an_unknown_age_is_kept_for_a_child_of_5_with_a_warning(policy_rag):
    result, ids = policy_run(policy_rag(), flags=["for_child"], age=5, topic="mystery")
    assert ids == {"sp-unknown"} and result.output["age_policy"]["excluded_count"] == 0
    assert "age_not_stated" in apply_age_policy([r["product"] for r in result.updates["private_results"]], 5, True).flags


def test_a_child_under_3_with_a_known_age_also_excludes_unknown_ages_in_the_request_and_small_parts_in_the_policy(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=["for_child", "child_under_3"], age=2)
    assert rag.requests[0]["filters"] == {"child_age_years": 2, "exclude_unknown_age": True}
    assert ids == {"sp-baby", "sp-two"}                                                          # sp-small1 is dropped by the policy
    assert result.output["age_policy"]["excluded_doc_ids"] == ["sp-small1"]
    assert result.output["age_policy"]["excluded_reasons"]["sp-small1"]


def test_child_under_3_with_no_age_uses_age_2_and_excludes_unknown_ages(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=["child_under_3"])
    assert rag.requests[0]["filters"] == {"child_age_years": 2, "exclude_unknown_age": True}
    assert ids == {"sp-baby", "sp-two"} and "sp-small3" not in ids                                # a product for age 3 is not for an under-3
    policy = result.output["age_policy"]
    assert policy["child_age_years"] == 2 and policy["exclude_unknown_age"] is True and policy["for_child"] is True


def test_for_child_with_no_age_sends_nothing_extra_and_drops_only_the_collector_product(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=["for_child"], topic="dragon")
    assert rag.requests[0]["filters"] == {} and ids == set()                                     # the only match is the 13+ collector product
    policy = result.output["age_policy"]
    assert policy["excluded_doc_ids"] == ["sp-adult"] and policy["child_age_years"] is None and policy["for_child"] is True
    assert policy["exclude_unknown_age"] is False


@pytest.mark.parametrize("topic, expected", [("mystery", {"sp-unknown"}), ("racing", {"sp-texty"}), ("craft", {"sp-small3"})])
def test_for_child_with_no_age_warns_about_unknown_age_text_age_and_small_parts_but_keeps_them(policy_rag, topic, expected):
    result, ids = policy_run(policy_rag(), flags=["for_child"], topic=topic)
    assert ids == expected and result.output["age_policy"]["excluded_count"] == 0


def test_neither_child_flag_changes_nothing(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=[])
    assert rag.requests[0]["filters"] == {} and ids <= POLICY_IDS and len(ids) == 3
    policy = result.output["age_policy"]
    assert policy["applied"] is False and policy["excluded_doc_ids"] == [] and policy["excluded_count"] == 0


def test_other_safety_flags_alone_do_not_turn_the_policy_on(policy_rag):
    result, _ = policy_run(policy_rag(), flags=["small_parts", "unsafe_request"])
    assert result.output["age_policy"]["applied"] is False


@pytest.mark.parametrize("flags", [None, "for_child", [None, 5], {"for_child": True}])
def test_odd_safety_flags_never_raise_and_count_as_no_flags(policy_rag, flags):
    state = {"user_text": "a toy", "constraints": {"topic": "toy"}, "intent": "product_search", "safety_flags": flags, "plan": {"sources": ["rag"]}}
    result = retriever(state, Dependencies(rag_search=policy_rag(), web_search=FakeWebSearch()))
    assert result.output["age_policy"]["applied"] is False


def test_a_known_age_without_a_flag_still_gets_the_policy(policy_rag):
    """The router sets for_child whenever an age is stated; a state without the flag but with an age is treated as a child."""
    result, ids = policy_run(policy_rag(), flags=[], age=5)
    assert result.output["age_policy"]["applied"] is True and "sp-texty" not in ids


def test_excluded_products_are_dropped_before_the_trim_so_the_list_is_still_full(policy_rag):
    rag = policy_rag()
    result, ids = policy_run(rag, flags=["for_child"], age=5)
    assert len(result.updates["private_results"]) == 3                                           # 6 came back, 1 dropped, 3 kept


def test_the_web_search_is_about_the_top_product_that_survived(policy_rag):
    rag = policy_rag()
    state = {"user_text": "a toy", "constraints": {"topic": "toy"}, "intent": "product_search", "safety_flags": ["for_child"],
             "plan": {"sources": ["rag", "web"]}}
    web = Spy(FakeWebSearch())
    result = retriever(state, Dependencies(rag_search=rag, web_search=web))
    assert result.updates["private_results"] and "Collector Display Dragon" not in web.requests[0]["query"]


# ---- through the graph: an excluded product never reaches the answer ---------------------------------------------
def test_an_excluded_product_never_reaches_the_answer_table(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps(POLICY_PRODUCTS), encoding="utf-8")
    deps = Dependencies(rag_search=FakeRagSearch(path), web_search=FakeWebSearch())
    trace = Conversation(deps).ask("a toy for my 2 year old")
    rows = [r["doc_id"] for r in trace["answer"]["comparison_table"]]
    assert rows and set(rows) <= {"sp-baby", "sp-two"}
    retriever_step = next(s for s in trace["steps"] if s["node"] == "retriever")
    assert retriever_step["output"]["age_policy"]["excluded_doc_ids"] == ["sp-small1"]


def test_the_answerer_can_read_how_many_products_were_left_out_from_the_state_steps(tmp_path):
    """No new state key and no contract change: the retriever step is in state["steps"], and its output carries the count."""
    path = tmp_path / "p.json"
    path.write_text(json.dumps(POLICY_PRODUCTS), encoding="utf-8")
    seen = {}

    def probe(state, deps_):
        step = next(s for s in state["steps"] if s["node"] == "retriever")
        seen["excluded_count"] = step["output"]["age_policy"]["excluded_count"]
        from voice_aisle_agent.agent.nodes.answerer import answerer
        return answerer(state, deps_)

    deps = Dependencies(rag_search=FakeRagSearch(path), web_search=FakeWebSearch())
    Conversation(deps, overrides={"answerer": probe}).ask("a toy for my 2 year old")
    assert seen == {"excluded_count": 1}


# ---- the answerer's recomputation agrees with the retriever (cautions are not stored) ------------------------------
@pytest.mark.parametrize("flags, age", [(["for_child"], 5), (["for_child"], None), (["for_child", "child_under_3"], 2), (["child_under_3"], None)])
def test_recomputing_the_policy_on_the_kept_products_changes_nothing_and_gives_the_same_cautions(policy_rag, flags, age):
    result, ids = policy_run(policy_rag(), flags=flags, age=age)
    kept = [r["product"] for r in result.updates["private_results"]]
    policy_age = age if age is not None else (2 if "child_under_3" in flags else None)
    again = apply_age_policy(kept, policy_age, True)
    assert [i.product["doc_id"] for i in again.kept] == [p["doc_id"] for p in kept] and again.excluded == []
    # the cautions of the full list, restricted to the kept products, equal the recomputed ones
    full = apply_age_policy(POLICY_PRODUCTS, policy_age, True)
    kept_ids = {p["doc_id"] for p in kept}
    from_full = [c for item, c in zip([i for i in full.kept if i.assessment.status == "warn"], full.cautions) if item.product["doc_id"] in kept_ids]
    assert again.cautions == from_full


def test_a_warning_flag_survives_for_the_answerer_to_recompute(policy_rag):
    result, ids = policy_run(policy_rag(), flags=["for_child"])
    kept = [r["product"] for r in result.updates["private_results"]]
    flags = set(apply_age_policy(kept, None, True).flags)
    assert "age_not_stated" in flags or "small_parts_warning" in flags
