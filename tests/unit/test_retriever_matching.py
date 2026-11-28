"""Matching by title and brand in the retriever (issue B5): the brand hint and the private/live reconciliation.

No network, no keys. The titles below are written in the shapes that real results take: long Amazon titles on the private side,
and short live titles with a store name ("Amazon.com: ... : Toys & Games", "... : Target", "... - Walmart.com").
The numbers behind the thresholds are in docs/findings/2026-11-25-brand-and-title-matching.md.
"""
import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeWebSearch
from voice_aisle_agent.agent.nodes.retriever import (
    brand_in,
    live_page_problem,
    rank_by_brand,
    reconcile,
    retriever,
    title_score,
    titles_match,
)

STACKER = "Melissa & Doug Counting Shape Stacker (Wooden Educational Toy with 55 Shapes and Self-Correcting Base)"
PUZZLE_500 = "Ravensburger Forest Animals 500 Piece Jigsaw Puzzle for Adults"


def entry(doc_id, title, brand=None, price=10.0, score=0.9):
    return {"doc_id": doc_id, "score": score, "product": {"doc_id": doc_id, "title": title, "brand": brand, "price": price}}


def live(title, price=12.0, domain="target.com", url=None, snippet=None, availability="unknown"):
    return {"title": title, "url": url or f"https://www.{domain}/p/{abs(hash(title)) % 10000}", "price": price,
            "snippet": title if snippet is None else snippet, "availability": availability, "source_domain": domain,
            "retrieved_at": "2026-11-25T00:00:00Z"}


# ---- brand_in ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said, brand, title", [
    ("Melissa and Doug", "Melissa & Doug", STACKER),           # '&' is read as 'and'
    ("melissa & doug", "Melissa & Doug", STACKER),             # case does not matter
    ("Melissa and Dug", "Melissa & Doug", STACKER),            # a misheard name still matches the brand
    ("Lego", "LEGO", "LEGO Classic Medium Creative Brick Box 10696"),
    ("Leggo", "LEGO", "LEGO Classic Medium Creative Brick Box 10696"),
    ("Lego", None, "Creative LEGO Brick Set by LEGO Education"),   # no extracted brand: the title is searched
    ("Hot Weels", None, "Hot Wheels Spin Storm Playset"),
])
def test_a_brand_matches_its_product(said, brand, title):
    assert brand_in(said, brand, title)


@pytest.mark.parametrize("said, brand, title", [
    ("Gun", "GUND", "GUND Pusheen Plush"),                     # short names must match exactly
    ("Ty", None, "Wooden Toy Train"),                          # "ty" never matches "toy"
    ("Melissa and Doug", "Bigjigs", "Bigjigs Toys Stacking Cubes"),
    ("", "LEGO", "LEGO Classic"),
    (None, "LEGO", "LEGO Classic"),
])
def test_a_brand_does_not_match_another_product(said, brand, title):
    assert not brand_in(said, brand, title)


# ---- rank_by_brand -----------------------------------------------------------------------------------------------
def test_products_of_the_brand_move_to_the_front_in_their_own_order():
    results = [entry("a", "Bigjigs Toys Stacking Cubes", "Bigjigs"), entry("b", STACKER, "Melissa & Doug"),
               entry("c", "Schylling Stack & Play Cars"), entry("d", "Melissa & Doug Rainbow Stacker", "Melissa & Doug")]
    ranked, matched = rank_by_brand(results, "Melissa and Dug")
    assert [e["doc_id"] for e in ranked] == ["b", "d", "a", "c"]
    assert matched == ["b", "d"]


@pytest.mark.parametrize("brand", [None, "", "  ", "Nonexistent Brand"])
def test_without_a_matching_brand_the_order_is_unchanged(brand):
    results = [entry("a", "Bigjigs Toys Stacking Cubes", "Bigjigs"), entry("b", STACKER, "Melissa & Doug")]
    ranked, matched = rank_by_brand(results, brand)
    assert ranked == results and matched == []


# ---- title_score and titles_match --------------------------------------------------------------------------------
@pytest.mark.parametrize("live_title, domain", [
    ("Amazon.com: Melissa & Doug Counting Shape Stacker : Toys & Games", "amazon.com"),
    ("Melissa & Doug Counting Shape Stacker : Target", "target.com"),
    ("Counting Shape Stacker by Melissa & Doug - Walmart.com", "walmart.com"),
    ("Melissa & Doug Wooden Counting Shape Stacker Gift", "melissaanddoug.com"),    # one word the private title lacks
])
def test_a_short_live_title_of_the_same_product_matches(live_title, domain):
    assert titles_match(STACKER, live_title, private_brand="Melissa & Doug", live_domain=domain)


def test_another_product_of_the_same_brand_does_not_match():
    # The shared brand words do not count: only "shape" is shared, out of "shape sorting cube".
    assert not titles_match(STACKER, "Melissa & Doug Shape Sorting Cube : Target", private_brand="Melissa & Doug",
                            live_domain="target.com")


def test_different_piece_counts_are_different_products():
    assert title_score(PUZZLE_500, "Ravensburger Forest Animals 1000 Piece Jigsaw Puzzle", private_brand="Ravensburger") == 0.0
    assert titles_match(PUZZLE_500, "Ravensburger Forest Animals 500 Piece Jigsaw Puzzle", private_brand="Ravensburger")


def test_a_live_title_without_the_known_brand_needs_a_closer_match():
    # 2 of 3 words (0.67) is enough with the brand present, not without it (0.8).
    assert titles_match(STACKER, "Melissa & Doug Shape Stacker Toy Kit", private_brand="Melissa & Doug")
    assert not titles_match(STACKER, "Shape Stacker Toy Kit", private_brand="Melissa & Doug")


def test_store_and_category_words_never_count():
    private = "Buffalo Games Cinque Terre Puzzle Games Night Edition"
    assert title_score(private, "Cinque Terre Games Night : Target", live_domain="target.com") == 1.0   # games: not counted
    assert title_score("Wooden Toy Train Set", "Amazon.com: Toy Train : Toys & Games", live_domain="amazon.com") == 0.0


def test_one_shared_word_is_enough_only_for_a_one_word_product():
    assert titles_match("Acme Kit", "Acme Kit | Shop", private_brand="Acme")
    assert not titles_match("Wooden Toy Train Set", "Train : Target", live_domain="target.com")


def test_a_model_number_alone_is_enough():
    lego = "LEGO Classic Medium Creative Brick Box 10696 Building Toys for Creative Play"
    assert titles_match(lego, "LEGO 10696 : Target", private_brand="LEGO", live_domain="target.com")
    assert not titles_match(lego, "LEGO 10698 : Target", private_brand="LEGO", live_domain="target.com")


def test_a_brand_domain_word_still_counts_when_it_names_the_product():
    # lego.com is an allowed domain, and "duplo" is not a store word.
    assert titles_match("LEGO DUPLO My First Number Train 10847", "LEGO DUPLO Number Train | LEGO.com",
                        private_brand="LEGO", live_domain="lego.com")


def test_a_live_title_that_is_only_the_brand_and_store_never_matches():
    assert title_score(STACKER, "Amazon.com: Melissa & Doug : Toys & Games", private_brand="Melissa & Doug",
                       live_domain="amazon.com") == 0.0


def test_the_old_title_cases_still_hold():
    assert titles_match("Acme Volcano Science Kit", "Acme Volcano Science Kit | Example Shop")
    assert not titles_match("Acme Volcano Science Kit", "Acme Crystal Growing Kit")
    assert not titles_match("", "anything")


# ---- reconcile ---------------------------------------------------------------------------------------------------
def test_reconcile_takes_the_best_live_result_and_records_its_score():
    private = [entry("s", STACKER, "Melissa & Doug", price=19.99)]
    lives = [live("Melissa & Doug Shape Stacker Toy Kit", price=25.0), live("Melissa & Doug Counting Shape Stacker : Target", price=17.5)]
    [row] = reconcile(private, lives)
    assert row["live_price"] == 17.5 and row["match_score"] == 1.0 and row["conflict"] is True


def test_a_live_result_is_matched_to_one_product_only():
    private = [entry("a", "Melissa & Doug Counting Shape Stacker Wooden Toy", "Melissa & Doug"),
               entry("b", "Melissa & Doug Counting Shape Stacker Wooden Toy Deluxe", "Melissa & Doug")]
    rows = reconcile(private, [live("Melissa & Doug Counting Shape Stacker : Target")])
    assert [r["doc_id"] for r in rows] == ["a"]


def test_a_null_live_price_is_unknown_not_an_agreement():
    [row] = reconcile([entry("s", STACKER, "Melissa & Doug", price=19.99)], [live("Melissa & Doug Counting Shape Stacker", price=None)])
    assert row["resolution"] == "live price unknown" and row["conflict"] is False


def test_no_match_gives_no_row():
    assert reconcile([entry("s", STACKER, "Melissa & Doug")], [live("Hot Wheels Spin Storm Playset : Target")]) == []


# ---- the retriever node: the brand hint ---------------------------------------------------------------------------
class Scripted:
    def __init__(self, results):
        self.results, self.requests = results, []

    def __call__(self, request):
        self.requests.append(request)
        return {"request_id": "req-1", "results": self.results, "applied_filters": {}, "count": len(self.results), "latency_ms": 1}


def run(brand, results):
    rag = Scripted(results)
    state = {"user_text": "stacking cups", "constraints": {"topic": "stacking cups", "brand": brand}, "intent": "product_search",
             "messages": [], "memory_constraints": {}, "plan": {"sources": ["rag"]}}
    return retriever(state, Dependencies(rag_search=rag, web_search=FakeWebSearch())), rag


RESULTS = [entry("a", "Bigjigs Toys Stacking Cubes", "Bigjigs"), entry("b", "Schylling Stack & Play Cars"),
           entry("c", "Stacktopus Kids Game"), entry("d", "Melissa & Doug Rainbow Stacker", "Melissa & Doug")]


def test_a_misheard_brand_still_brings_its_product_into_the_three_kept():
    result, rag = run("Melissa and Dug", RESULTS)
    assert [r["doc_id"] for r in result.updates["private_results"]] == ["d", "a", "b"]
    assert result.output["brand_hint"] == {"brand": "Melissa and Dug", "matched_doc_ids": ["d"]}
    assert len(rag.requests) == 1                           # results came back, so no retry without the brand


def test_without_a_brand_the_tool_order_is_kept():
    result, _ = run(None, RESULTS)
    assert [r["doc_id"] for r in result.updates["private_results"]] == ["a", "b", "c"]
    assert result.output["brand_hint"] == {"brand": None, "matched_doc_ids": []}


# ---- live results that are not one product's page (Gate 2 finding 2, #20) ----------------------------------------
@pytest.mark.parametrize("url", [
    "https://www.amazon.com/4M-KidzLabs-Volcano-Making-Kit/dp/B000NO9YDW",
    "https://us.amazon.com/PlayGo-RollN-Chime-Push-Along/dp/B00NHQF2PC",
    "https://www.walmart.com/ip/Old-Time-Christmas-Angels-Card-Game-Other-9780880799836/239668291",
    "https://www.target.com/p/melissa-doug-counting-shape-stacker/-/A-12345",
    "https://www.melissaanddoug.com/products/safari-chunky-puzzle",
    "https://www.melissaanddoug.com/collections/puzzles/products/safari-chunky-puzzle",
    "https://www.lego.com/en-us/product/medium-creative-brick-box-10696",
    "https://www.bestbuy.com/site/lego-classic-medium-creative-brick-box/6100453.p",
])
def test_a_product_page_with_a_snippet_can_be_matched(url):
    assert live_page_problem({"url": url, "snippet": "a snippet"}) is None


@pytest.mark.parametrize("url, reason", [
    ("https://www.amazon.com/live/video/abc123", "a video page"),
    ("https://www.amazon.com/vdp/0a1b2c", "a video page"),
    ("https://www.walmart.com/c/brand/cardinal-industries-collection", "a brand or category page"),
    ("https://www.target.com/c/puzzles-games-toys/-/N-5xt9e", "a brand or category page"),
    ("https://www.walmart.com/browse/toys/puzzles/4171_4186", "a brand or category page"),
    ("https://www.amazon.com/b?node=166359011", "a brand or category page"),
    ("https://www.melissaanddoug.com/collections/puzzles", "a brand or category page"),
    ("https://www.amazon.com/s?k=lego+classic", "a search page"),
    ("https://www.walmart.com/search?q=lego", "a search page"),
    ("https://www.lego.com/", "a home page"),
])
def test_a_page_that_is_not_one_product_is_named(url, reason):
    assert live_page_problem({"url": url, "snippet": "a snippet"}) == reason


@pytest.mark.parametrize("snippet", ["", "   ", None])
def test_an_empty_snippet_is_not_a_product_page(snippet):
    assert live_page_problem({"url": "https://www.amazon.com/x/dp/B000000001", "snippet": snippet}) == "empty snippet"


def test_a_video_page_is_never_matched_even_with_the_same_title():
    # Gate 2 row 9a: an Amazon video page with an empty snippet matched the volcano kit at 0.8.
    kit = entry("v", "Toysmith KidzLabs Volcano Science Kit", None, price=6.99)
    video = live("Toysmith KidzLabs Volcano Science Kit", price=None, domain="amazon.com",
                 url="https://www.amazon.com/live/video/0123456789abcdef", snippet="")
    store = live("Toysmith KidzLabs Volcano Science Kit", price=7.49, domain="walmart.com",
                 url="https://www.walmart.com/ip/Toysmith-Volcano-Kit/123456")
    assert reconcile([kit], [video]) == []
    [row] = reconcile([kit], [video, store])
    assert row["live_url"] == store["url"] and row["live_price"] == 7.49


def test_a_brand_page_price_is_never_reconciled():
    # #20 (Matteo's run): a Walmart brand page carried "$24.99" for another product of the brand.
    stacker = entry("s", STACKER, "Melissa & Doug", price=19.99)
    brand_page = live("Melissa & Doug Counting Shape Stacker", price=24.99, domain="walmart.com",
                      url="https://www.walmart.com/c/brand/melissa-doug")
    assert reconcile([stacker], [brand_page]) == []


# ---- availability in the reconciliation (Matteo's finding 1 on #20) ----------------------------------------------
@pytest.mark.parametrize("given, kept", [("out_of_stock", "out_of_stock"), ("in_stock", "in_stock"),
                                         ("unknown", "unknown"), (None, "unknown"), ("limited", "unknown")])
def test_reconcile_carries_only_an_explicit_availability(given, kept):
    [row] = reconcile([entry("s", STACKER, "Melissa & Doug", price=19.99)],
                      [live("Melissa & Doug Counting Shape Stacker : Target", price=None, availability=given)])
    assert row["availability"] == kept and row["live_domain"] == "target.com"


def test_the_node_lists_the_live_results_it_skipped():
    class Web:
        def __call__(self, request):
            return {"request_id": "w-1", "query": request["query"], "latency_ms": 1, "results": [
                live("Melissa & Doug Rainbow Stacker", domain="amazon.com", url="https://www.amazon.com/vdp/abc", snippet=""),
                live("Melissa & Doug Rainbow Stacker", domain="walmart.com", url="https://www.walmart.com/c/brand/melissa-doug"),
            ]}
    rag = Scripted(RESULTS)
    state = {"user_text": "is the stacker in stock", "constraints": {"topic": "stacking cups"}, "intent": "product_search",
             "messages": [], "memory_constraints": {}, "plan": {"sources": ["rag", "web"]}}
    result = retriever(state, Dependencies(rag_search=rag, web_search=Web()))
    assert result.output["live_skipped"] == [
        {"url": "https://www.amazon.com/vdp/abc", "reason": "empty snippet"},
        {"url": "https://www.walmart.com/c/brand/melissa-doug", "reason": "a brand or category page"},
    ]
    assert result.updates["reconciled"] == []
    assert len(result.updates["live_results"]) == 2          # kept in live_results, only never matched
