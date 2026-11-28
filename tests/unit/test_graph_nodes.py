"""The pieces of the graph on their own (no graph, no network)."""
import pytest

from voice_aisle_agent.agent.fakes import FakeRagSearch
from voice_aisle_agent.agent.nodes.answerer import answerer
from voice_aisle_agent.agent.nodes.critic import check_grounding
from voice_aisle_agent.agent.nodes.retriever import reconcile, titles_match
from voice_aisle_agent.agent.nodes.router import parse_constraints, router
from voice_aisle_agent.agent.deps import Dependencies


# ---- router rules ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("a gift under $30", {"max_price": 30.0}),
        ("a puzzle under thirty dollars", {"max_price": 30.0, "topic": "puzzle"}),
        ("a board game less than 15 dollars", {"max_price": 15.0, "topic": "board game"}),
        ("a gift for a nine year old", {"child_age_years": 9.0}),
        ("a gift for my 6-year-old", {"child_age_years": 6.0}),
        ("a plush bear", {"topic": "plush"}),
        ("something under 20 dollars", {"max_price": 20.0}),        # "dollars" is not the topic "doll"
        ("two dolls for a 5 year old", {"child_age_years": 5.0, "topic": "doll"}),
        ("hello", {}),
    ],
)
def test_parse_constraints(text, expected):
    assert parse_constraints(text) == expected


def run_router(text, memory=None, turn_index=0):
    deps = Dependencies(rag_search=None, web_search=None)
    return router({"user_text": text, "memory_constraints": memory or {}, "turn_index": turn_index}, deps)


def test_live_words_ask_for_live_data():
    for text in ("is the puzzle in stock right now", "what is the current price of a doll", "the latest lego set"):
        assert run_router(text).output["needs_live_data"] is True
    assert run_router("a plush bear for a 4 year old").output["needs_live_data"] is False


def test_a_child_under_three_gets_a_safety_flag():
    assert "child_under_3" in run_router("a plush bear for my 2 year old").output["safety_flags"]
    assert "child_under_3" not in run_router("a plush bear for my 5 year old").output["safety_flags"]


def test_a_follow_up_keeps_what_the_user_did_not_change():
    memory = {"max_price": 30.0, "child_age_years": 9.0, "topic": "science kit"}
    result = run_router("actually under 20 dollars", memory=memory, turn_index=1)
    assert result.output["constraints"] == {"max_price": 20.0, "child_age_years": 9.0, "topic": "science kit"}
    assert result.output["inherited_from_turn"] == 0


def test_no_product_budget_or_age_means_a_clarifying_question():
    assert run_router("hello").output["intent"] == "clarification_needed"
    assert run_router("something nice").output["intent"] == "clarification_needed"


# ---- reconciliation -----------------------------------------------------------------------
PRIVATE = [{"doc_id": "a", "score": 1.0, "product": {"doc_id": "a", "title": "Acme Volcano Science Kit", "price": 20.0}}]


def test_a_live_title_matches_when_it_contains_every_word_of_the_private_title():
    assert titles_match("Acme Volcano Science Kit", "Acme Volcano Science Kit | Example Shop")
    assert not titles_match("Acme Volcano Science Kit", "Acme Crystal Growing Kit")
    assert not titles_match("", "anything")


def test_reconcile_flags_a_price_conflict_and_a_price_agreement():
    live = [{"title": "Acme Volcano Science Kit - shop", "url": "https://e.example/1", "snippet": "Acme Volcano Science Kit", "price": 22.5}]
    assert reconcile(PRIVATE, live)[0]["conflict"] is True
    same = [{"title": "Acme Volcano Science Kit - shop", "url": "https://e.example/1", "snippet": "Acme Volcano Science Kit", "price": 20.0}]
    assert reconcile(PRIVATE, same)[0]["conflict"] is False
    unknown = [{"title": "Acme Volcano Science Kit - shop", "url": "https://e.example/1", "snippet": "Acme Volcano Science Kit", "price": None}]
    assert reconcile(PRIVATE, unknown)[0]["conflict"] is False
    assert reconcile(PRIVATE, [{"title": "Other", "url": "https://e.example/2", "snippet": "Other", "price": 1.0}]) == []


# ---- critic --------------------------------------------------------------------------------
GOOD = {"comparison_table": [{"doc_id": "a", "citation_ids": ["a"]}], "citations": [{"type": "private", "doc_id": "a"}], "spoken_summary": "Short."}


def test_a_grounded_answer_has_no_issues():
    assert check_grounding(GOOD, PRIVATE, []) == []


def test_the_critic_finds_each_kind_of_problem():
    ungrounded_row = {**GOOD, "comparison_table": [{"doc_id": "z", "citation_ids": ["a"]}]}
    assert any("not backed" in i for i in check_grounding(ungrounded_row, PRIVATE, []))
    ungrounded_citation = {**GOOD, "citations": [{"type": "private", "doc_id": "z"}]}
    assert any("was not retrieved" in i for i in check_grounding(ungrounded_citation, PRIVATE, []))
    uncited_row = {**GOOD, "comparison_table": [{"doc_id": "a", "citation_ids": []}]}
    assert any("not in the citation list" in i for i in check_grounding(uncited_row, PRIVATE, []))
    live_citation = {**GOOD, "citations": [{"type": "live", "url": "https://x.example", "retrieved_at": "t"}]}
    assert any("https://x.example" in i for i in check_grounding(live_citation, PRIVATE, []))
    assert any("more than three" in i for i in check_grounding({**GOOD, "comparison_table": [GOOD["comparison_table"][0]] * 4}, PRIVATE, []))
    assert any("longer than 40 words" in i for i in check_grounding({**GOOD, "spoken_summary": "word " * 41}, PRIVATE, []))


# ---- answerer ------------------------------------------------------------------------------
def test_a_long_title_never_pushes_the_spoken_summary_over_forty_words():
    long_title = " ".join(f"Word{i}" for i in range(60))
    product = {"doc_id": "a", "title": long_title, "price": 9.99, "min_age_years": 4, "piece_count": None, "price_per_piece": None, "brand": None}
    state = {"intent": "product_search", "private_results": [{"doc_id": "a", "score": 1.0, "product": product}],
             "constraints": {"max_price": 20.0}, "reconciled": [], "live_results": [], "safety_flags": []}
    answer = answerer(state, None).updates["draft_answer"]
    assert len(answer["spoken_summary"].split()) <= 40
    assert answer["comparison_table"][0]["citation_ids"] == ["a"]


# ---- fake catalog search ---------------------------------------------------------------------
def test_the_fake_catalog_search_applies_the_contract_filters():
    search = FakeRagSearch()
    cheap = search({"query": "science kit", "top_k": 10, "filters": {"max_price": 25}})
    assert all(r["product"]["price"] <= 25 for r in cheap["results"]) and cheap["count"] == len(cheap["results"])
    young = search({"query": "science kit", "top_k": 10, "filters": {"child_age_years": 9}})
    assert all((r["product"]["min_age_years"] or 0) <= 9 for r in young["results"])
    assert "fx-0006" not in {r["doc_id"] for r in young["results"]}           # needs age 10
    assert "fx-0017" not in {r["doc_id"] for r in search({"query": "science kit", "top_k": 10})["results"]}   # price outlier
    assert "fx-0017" in {r["doc_id"] for r in search({"query": "science kit", "top_k": 10, "filters": {"include_flagged": True}})["results"]}
    assert len(search({"query": "kit", "top_k": 2})["results"]) == 2
    scores = [r["score"] for r in search({"query": "science kit", "top_k": 10})["results"]]
    assert scores == sorted(scores, reverse=True)
