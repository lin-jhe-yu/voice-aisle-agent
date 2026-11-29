"""The answerer with a model (issue B6): the model writes only a highlight per product and a spoken summary.

Code builds the lines, rows, prices, ages, cautions and citations from the retrieved products, so the model cannot add a product, a
price or a citation. Any failure of the model falls back to the template answer. No network, no keys: the fake model returns real
LLMResponse objects and raises the real exceptions of llm.py. Run one group alone with: pytest tests/unit/test_answerer_model.py -k fallback
"""
import json

import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch
from voice_aisle_agent.agent.guardrails.age_safety import CLAIM_PATTERNS
from voice_aisle_agent.agent.llm import LLMCallError, LLMResponse, StructuredOutputError, Usage
from voice_aisle_agent.agent.nodes.answerer import answerer
from voice_aisle_agent.agent.nodes.answerer_model import SCHEMA

BASE = FakeRagSearch()({"query": "volcano science kit", "top_k": 1})["results"][0]["product"]


def toy(doc_id, title, age=4, features="Colorful wooden blocks for stacking.", price=19.99, pieces=None):
    return {**BASE, "doc_id": doc_id, "title": title, "min_age_years": age, "features_text": features, "price": price, "piece_count": pieces,
            "price_per_piece": None, "brand": None, "price_outlier": False, "price_missing": False, "sub_category": "Building Toys",
            "category_path": "Toys & Games | Building Toys"}


A = toy("m-1", "Maple Blocks Set")
B = toy("m-2", "Pine Puzzle Box", features="A wooden puzzle box.", price=24.5)
C = toy("m-3", "Cedar Stacking Cups", age=1, price=9.0)


class Model:
    """Works as deps.llm(role) and as the model. `replies` is used in order (the last one repeats): a dict (the parsed JSON), a str
    (text the provider returned, parsed None), None (an empty reply), an LLMResponse, or an exception to raise."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.roles = []

    def __call__(self, role):
        self.roles.append(role)
        return self

    def generate(self, messages, *, tools=None, response_schema=None):
        self.calls.append({"messages": messages, "schema": response_schema})
        item = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, LLMResponse):
            return item
        parsed = item if isinstance(item, dict) or isinstance(item, (list, int)) and not isinstance(item, bool) else None
        text = json.dumps(item) if parsed is not None else (item or "")
        return LLMResponse(text=text, parsed=parsed, provider="fake", model_id="fake-model", usage=Usage(300, 40, 0), latency_ms=7, finish_reason="stop")


def good(*pairs, spoken="I found two options. My top pick is the Maple Blocks Set. Details are on screen."):
    return {"spoken_summary": spoken, "items": [{"doc_id": d, "highlight": h} for d, h in pairs]}


def state(*products, **extra):
    st = {"intent": "product_search", "user_text": "blocks for my 4 year old", "safety_flags": [], "constraints": {},
          "private_results": [{"doc_id": p["doc_id"], "score": 0.9 - i / 10, "product": p} for i, p in enumerate(products)],
          "live_results": [], "reconciled": [], "steps": [], "revisions": 0, "messages": [], "memory_constraints": {}}
    st.update(extra)
    return st


def run(model, *products, **extra):
    deps = Dependencies(rag_search=None, web_search=None, llm=model)
    return answerer(state(*products, **extra), deps)


def template(*products, **extra):
    return answerer(state(*products, **extra), Dependencies(rag_search=None, web_search=None)).updates["draft_answer"]


def line_of(answer, title):
    return next(l for l in answer["text"].split("\n") if l.startswith(f"- {title}:"))


# ---- no model: the template runs unchanged ------------------------------------------------------------------------
def test_without_a_model_the_template_runs_and_records_no_model_call_and_no_prompt():
    result = answerer(state(A, B), Dependencies(rag_search=None, web_search=None))
    assert result.llm_calls == [] and result.prompt is None and result.errors == []
    assert "Maple Blocks Set: recommended age 4 years and up, $19.99." in result.updates["draft_answer"]["text"]


# ---- a good reply -------------------------------------------------------------------------------------------------
def test_a_good_reply_puts_each_highlight_on_its_products_line_and_keeps_every_code_built_field():
    model = Model(good(("m-1", "Sturdy wooden blocks in bright colors."), ("m-2", "A wooden box puzzle for little hands.")))
    result = run(model, A, B)
    answer, plain = result.updates["draft_answer"], template(A, B)
    assert "Sturdy wooden blocks in bright colors." in line_of(answer, "Maple Blocks Set")
    assert "A wooden box puzzle for little hands." in line_of(answer, "Pine Puzzle Box")
    assert line_of(answer, "Maple Blocks Set").startswith("- Maple Blocks Set: recommended age 4 years and up, $19.99. Sturdy")
    for key in ("comparison_table", "citations", "safety", "missing_info"):
        assert answer[key] == plain[key]
    assert result.errors == []


def test_a_good_reply_is_one_llm_call_with_the_prompt_recorded():
    result = run(Model(good(("m-1", "Sturdy wooden blocks."))), A, B)
    assert len(result.llm_calls) == 1 and result.llm_calls[0]["provider"] == "fake" and result.llm_calls[0]["input_tokens"] == 300
    assert result.prompt == {"file": "prompts/answerer_critic.md", "version": "0.4"}


def test_the_model_is_asked_for_the_answerer_role_with_the_schema_and_gets_the_history_and_the_products():
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"turn {i}"} for i in range(10)]
    model = Model(good(("m-1", "Sturdy wooden blocks.")))
    run(model, A, B, messages=history, memory_constraints={"max_price": 30})
    assert model.roles == ["answerer"] and model.calls[0]["schema"] == SCHEMA
    messages = model.calls[0]["messages"]
    assert messages[0]["role"] == "system" and "Constraints from earlier turns" in messages[1]["content"] and '"max_price": 30' in messages[1]["content"]
    sent = [m["content"] for m in messages[2:-1]]
    assert sent == [f"turn {i}" for i in range(4, 10)]                              # the last six history messages
    last = messages[-1]
    assert last["role"] == "user" and "blocks for my 4 year old" in last["content"]
    assert "m-1" in last["content"] and "Maple Blocks Set" in last["content"] and "Pine Puzzle Box" in last["content"]


def test_the_schema_declares_its_keys_one_by_one():
    assert SCHEMA["required"] == ["spoken_summary", "items"]
    assert set(SCHEMA["properties"]) == {"spoken_summary", "items"}
    assert set(SCHEMA["properties"]["items"]["items"]["properties"]) == {"doc_id", "highlight"}


# ---- the model cannot add a product, a price or a citation --------------------------------------------------------
def test_a_doc_id_that_was_not_retrieved_is_dropped_and_adds_nothing():
    result = run(Model(good(("m-1", "Sturdy wooden blocks."), ("zz-9", "A ghost product.")), ), A, B)
    answer = result.updates["draft_answer"]
    assert "ghost" not in answer["text"].lower() and [r["doc_id"] for r in answer["comparison_table"]] == ["m-1", "m-2"]
    assert [c["doc_id"] for c in answer["citations"]] == ["m-1", "m-2"]


def test_when_no_valid_doc_id_remains_the_answer_is_the_template():
    result = run(Model(good(("zz-9", "A ghost product."), ("zz-8", "Another ghost."))), A, B)
    assert result.updates["draft_answer"] == template(A, B)
    assert any("no usable item" in e for e in result.errors)


def test_the_first_highlight_for_a_product_wins_and_a_second_is_dropped():
    answer = run(Model(good(("m-1", "First highlight."), ("m-1", "Second highlight."))), A, B).updates["draft_answer"]
    assert "First highlight." in answer["text"] and "Second highlight." not in answer["text"]


def test_the_model_cannot_change_a_price_an_age_or_the_row_order():
    answer = run(Model(good(("m-2", "Nice box."), ("m-1", "Nice blocks."))), A, B).updates["draft_answer"]
    assert [r["doc_id"] for r in answer["comparison_table"]] == ["m-1", "m-2"] and answer["comparison_table"][0]["price"] == 19.99


# ---- fallback: nothing the model does crashes the turn -------------------------------------------------------------
RAISES = [
    pytest.param(LLMCallError("provider unavailable", status=503, attempts=4), id="503"),
    pytest.param(LLMCallError("too many requests", status=429, attempts=4), id="429"),
    pytest.param(LLMCallError("the 90s deadline ran out", status=None, attempts=3, last_status=503), id="deadline"),
    pytest.param(StructuredOutputError("not valid JSON after one repair"), id="structured"),
    pytest.param(RuntimeError("boom"), id="runtime"),
    pytest.param(TimeoutError("timed out"), id="timeout"),
]


@pytest.mark.parametrize("error", RAISES)
def test_fallback_a_model_that_raises_gives_the_template_with_an_errors_line_and_a_failed_call_record(error):
    result = run(Model(error), A, B)
    assert result.updates["draft_answer"] == template(A, B)
    assert [c["outcome"] for c in result.llm_calls] == ["error"] and result.prompt is not None      # rule 7: a prompt goes with a call record
    assert len(result.errors) == 1 and result.errors[0].startswith("answerer: model failed: ") and type(error).__name__ in result.errors[0]
    assert result.errors[0].endswith("used the template")


def test_fallback_a_deadline_error_keeps_status_none_and_last_status_in_the_errors_line():
    result = run(Model(LLMCallError("deadline", status=None, attempts=3, last_status=503)), A, B)
    assert "status=None" in result.errors[0] and "last_status=503" in result.errors[0]


def test_fallback_a_model_factory_that_raises_gives_the_template():
    def broken(role):
        raise RuntimeError("no key")
    result = answerer(state(A, B), Dependencies(rag_search=None, web_search=None, llm=broken))
    assert result.updates["draft_answer"] == template(A, B) and result.errors and result.llm_calls == []


BAD_REPLIES = [
    pytest.param("Sure! Here are two great options for your child.", id="prose"),
    pytest.param('{"spoken_summary": "I found", "items": [{"doc_id": "m-1", "highl', id="incomplete json"),
    pytest.param(None, id="empty reply"),
    pytest.param("", id="empty text"),
    pytest.param({}, id="empty object"),
    pytest.param([], id="parsed list"),
    pytest.param(7, id="parsed number"),
    pytest.param({"items": [{"doc_id": "m-1", "highlight": "Fine."}]}, id="no spoken_summary"),
    pytest.param({"spoken_summary": "I found options."}, id="no items"),
    pytest.param({"spoken_summary": None, "items": [{"doc_id": "m-1", "highlight": "Fine."}]}, id="spoken null"),
    pytest.param({"spoken_summary": 5, "items": [{"doc_id": "m-1", "highlight": "Fine."}]}, id="spoken number"),
    pytest.param({"spoken_summary": "I found options.", "items": None}, id="items null"),
    pytest.param({"spoken_summary": "I found options.", "items": "m-1"}, id="items string"),
    pytest.param({"spoken_summary": "I found options.", "items": {"m-1": "Fine."}}, id="items dict"),
    pytest.param({"spoken_summary": "I found options.", "items": []}, id="items empty"),
    pytest.param({"spoken_summary": "I found options.", "items": ["m-1", 3, None]}, id="items not objects"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": 5, "highlight": "Fine."}]}, id="doc_id number"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": None, "highlight": "Fine."}]}, id="doc_id null"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": "m-1"}]}, id="no highlight"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": "m-1", "highlight": None}]}, id="highlight null"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": "m-1", "highlight": 12}]}, id="highlight number"),
    pytest.param({"spoken_summary": "I found options.", "items": [{"doc_id": "m-1", "highlight": "   "}]}, id="highlight blank"),
]


@pytest.mark.parametrize("reply", BAD_REPLIES)
def test_fallback_an_unusable_reply_gives_the_template_and_records_the_call_that_came_back(reply):
    result = run(Model(reply), A, B)
    assert result.updates["draft_answer"] == template(A, B)
    summary = [e for e in result.errors if not e.startswith("answerer_note:")]          # the notes about single items come after it
    assert len(summary) == 1 and summary[0].startswith("answerer: model reply unusable") and summary[0].endswith("used the template")
    assert result.errors[0] == summary[0]
    assert len(result.llm_calls) == 1 and result.prompt == {"file": "prompts/answerer_critic.md", "version": "0.4"}   # a reply came back


def test_one_bad_item_among_good_ones_is_dropped_and_the_good_ones_stay():
    reply = good(("m-1", "Sturdy wooden blocks."), ("m-2", None))
    reply["items"].append("junk")
    answer = run(Model(reply), A, B).updates["draft_answer"]
    assert "Sturdy wooden blocks." in answer["text"] and line_of(answer, "Pine Puzzle Box") == line_of(template(A, B), "Pine Puzzle Box")


def test_a_highlight_is_one_clean_sentence_on_one_line():
    messy = "  Sturdy blocks.\n\n- Another product line!  Second sentence here.  "
    answer = run(Model(good(("m-1", messy))), A, B).updates["draft_answer"]
    line = line_of(answer, "Maple Blocks Set")
    assert "\n" not in line and line.count("Sturdy blocks.") == 1 and "Another product" not in answer["text"] and "Second sentence" not in answer["text"]
    assert all(l.rstrip().endswith((".", "!", "?")) for l in answer["text"].split("\n") if l.startswith("- "))


def test_a_highlight_without_a_full_stop_gets_one_and_a_very_long_one_is_cut_to_a_sentence_length():
    answer = run(Model(good(("m-1", "Sturdy wooden blocks"), ("m-2", "Word " * 200))), A, B).updates["draft_answer"]
    assert "Sturdy wooden blocks." in line_of(answer, "Maple Blocks Set")
    assert len(line_of(answer, "Pine Puzzle Box")) < 320


# ---- no second model call on a revision -----------------------------------------------------------------------------
def test_a_revision_never_calls_the_model_again():
    model = Model(good(("m-1", "Sturdy wooden blocks.")))
    result = run(model, A, B, revisions=1, critic_report={"grounded": False, "issues": ["table row x is not backed by a retrieved product"]})
    assert model.calls == [] and result.llm_calls == [] and result.prompt is None
    assert "(repaired after the critic's issues)" in result.summary


def test_a_clarification_and_a_decline_never_call_the_model():
    for intent in ("clarification_needed", "unsafe", "out_of_scope"):
        model = Model(good(("m-1", "x.")))
        result = run(model, A, intent=intent)
        assert model.calls == [] and result.llm_calls == []


def test_no_products_means_no_model_call():
    model = Model(good(("m-1", "x.")))
    result = run(model)
    assert model.calls == [] and result.llm_calls == []


# ---- the spoken summary --------------------------------------------------------------------------------------------
def spoken_for(spoken, *products, **extra):
    return run(Model(good(("m-1", "Sturdy wooden blocks."), spoken=spoken)), *products, **extra).updates["draft_answer"]["spoken_summary"]


def test_a_valid_model_spoken_summary_is_used():
    assert spoken_for("I found two good options. The Maple Blocks Set looks like a nice fit. Details are on screen.", A, B).startswith("I found two good options")


def test_a_spoken_summary_over_40_words_is_replaced_by_the_template_one():
    long = " ".join(["word"] * 41)
    assert spoken_for(long, A, B) == template(A, B)["spoken_summary"]
    ok = " ".join(["word"] * 40)
    assert spoken_for(ok, A, B) == ok


@pytest.mark.parametrize("spoken", [
    "The Maple Blocks Set is non-toxic and safe for toddlers.", "It has no small parts, so it is great.", "These are BPA-free.",
    "A safe pick for kids.", "Be careful, there is a choking hazard.",
])
def test_a_spoken_summary_with_a_safety_claim_is_replaced_by_the_template_one(spoken):
    assert spoken_for(spoken, A, B) == template(A, B)["spoken_summary"]


@pytest.mark.parametrize("spoken", ["The top pick costs $5.00.", "It is only 12 dollars.", "About $20, a bargain.", "Two options from $19.50."])
def test_a_spoken_dollar_amount_that_is_not_a_price_in_the_table_is_replaced_by_the_template_one(spoken):
    assert spoken_for(spoken, A, B) == template(A, B)["spoken_summary"]


def test_a_spoken_dollar_amount_that_equals_the_price_of_the_row_named_next_to_it_is_kept_and_a_bare_budget_is_not():
    assert "$19.99" in spoken_for("The Maple Blocks Set is $19.99.", A, B)
    assert "$24.50" in spoken_for("The Pine Puzzle Box is $24.50.", A, B)
    assert spoken_for("Both are under $30.", A, B, constraints={"max_price": 30}) == template(A, B, constraints={"max_price": 30})["spoken_summary"]


def test_an_empty_or_blank_spoken_summary_is_replaced_by_the_template_one():
    assert spoken_for("   ", A, B) == template(A, B)["spoken_summary"]


# ---- the prompt (prompts/answerer_critic.md) -------------------------------------------------------------------------
import re  # noqa: E402
from pathlib import Path  # noqa: E402

import jsonschema  # noqa: E402

from voice_aisle_agent.agent.nodes.answerer_model import SAFETY_WORDS, clean_highlight, spoken_ok  # noqa: E402
from voice_aisle_agent.agent.prompts import load_prompt  # noqa: E402

PROMPTS_README = Path(__file__).resolve().parents[2] / "prompts" / "README.md"
STOCK_WORDS = re.compile(r"\b(?:in stock|out of stock|sold out|available|availability|unavailable|ships?|shipping|delivery|delivered)\b", re.IGNORECASE)


def prompt_examples():
    text = load_prompt("answerer_critic").system
    examples = re.findall(r"Input: (.*?)\nProducts: (.*?)\nOutput: (.*?)(?:\n\n|\Z)", text, re.DOTALL)
    return [(request, json.loads(products), json.loads(output)) for request, products, output in examples]


def test_the_prompt_loads_with_its_version_and_has_the_key_rules():
    prompt = load_prompt("answerer_critic")
    assert prompt.file == "prompts/answerer_critic.md" and prompt.version == "0.4"
    system = prompt.system
    for rule in ("ONE JSON object", "spoken_summary", "items", "doc_id", "highlight", "at most 40 words", "Use only the products you are given",
                 "Never add a product", "Never write a price", "stock, delivery, or availability", "Never write a safety claim", "Never name another product",
                 "audience or suitability statement", "shipping, delivery, sale or promotion",
                 "Do not state sizes, counts or other numbers unless they appear in the product text"):
        assert rule in system, rule


def test_the_readme_has_one_row_for_the_prompt_mapped_to_the_answerer_node():
    rows = [l for l in PROMPTS_README.read_text(encoding="utf-8").splitlines() if l.startswith("| `answerer_critic.md`")]
    assert len(rows) == 1 and "0.4" in rows[0] and "answerer node" in rows[0] and "B6" in rows[0]


def test_the_prompt_has_two_or_three_examples():
    assert 2 <= len(prompt_examples()) <= 3


@pytest.mark.parametrize("example", prompt_examples(), ids=lambda e: e[0][:30])
def test_each_example_output_matches_the_schema_and_obeys_the_rules(example):
    request, products, output = example
    jsonschema.validate(output, SCHEMA)
    assert set(output) == {"spoken_summary", "items"}
    ids = {p["doc_id"] for p in products}
    assert [i["doc_id"] for i in output["items"]] == [p["doc_id"] for p in products] and {i["doc_id"] for i in output["items"]} <= ids
    rows = [{"doc_id": p["doc_id"], "title": p["title"], "price": p["price"]} for p in products]
    assert spoken_ok(output["spoken_summary"], rows, {}) and "$" not in output["spoken_summary"]
    titles = {p["title"] for p in products}
    for item in output["items"]:
        highlight = item["highlight"]
        assert clean_highlight(highlight) == highlight and len(highlight.split()) < 20
        assert not SAFETY_WORDS.search(highlight) and not STOCK_WORDS.search(highlight) and "$" not in highlight
        assert not any(title in highlight for title in titles)


def test_a_role_with_no_model_means_the_template_with_no_error_and_no_call():
    result = answerer(state(A, B), Dependencies(rag_search=None, web_search=None, llm=lambda role: None))
    assert result.updates["draft_answer"] == template(A, B) and result.errors == [] and result.llm_calls == [] and result.prompt is None


# ---- checks on the model's words (B6 commit 3) -------------------------------------------------------------------------
from voice_aisle_agent.agent.conversation import Conversation  # noqa: E402
from voice_aisle_agent.agent.fakes import FakeWebSearch  # noqa: E402
from voice_aisle_agent.agent.nodes import answerer_model  # noqa: E402
from voice_aisle_agent.agent.nodes.answerer import UNVERIFIED  # noqa: E402
import tempfile  # noqa: E402

NONTOXIC = toy("t-1", "Maple Blocks Set", features="Wooden blocks. Non-toxic paint.")
PLAIN = toy("t-2", "Pine Blocks Box", features="A box of blocks.", price=24.5)


def drops(result):
    return [e for e in result.errors if e.startswith("answerer_note: ") and "dropped a highlight" in e]


def live_state(availability, live_price=19.99, resolution="prices agree", conflict=False):
    live = {"url": "https://shop.example.com/p/maple", "title": "Maple Blocks Set", "snippet": "x", "price": live_price, "availability": availability,
            "source_domain": "shop.example.com", "retrieved_at": "2026-11-25T18:00:00Z"}
    match = {"doc_id": "t-1", "live_url": live["url"], "live_price": live_price, "resolution": resolution, "conflict": conflict, "private_price": 19.99}
    return {"live_results": [live], "reconciled": [match]}


def line(result, title):
    return line_of(result.updates["draft_answer"], title)


def test_a_safety_claim_is_dropped_on_every_product_even_when_its_own_text_makes_it():
    result = run(Model(good(("t-1", "Wooden blocks with non-toxic paint."), ("t-2", "A non-toxic box of blocks."))), NONTOXIC, PLAIN)
    assert "non-toxic" not in result.updates["draft_answer"]["text"].lower() and len(drops(result)) == 2      # the model states no safety claim at all
    assert result.updates["draft_answer"] == template(NONTOXIC, PLAIN)


def test_a_claim_the_product_text_does_not_make_is_dropped_even_for_the_only_product():
    result = run(Model(good(("t-2", "Safe for toddlers and BPA-free."))), PLAIN)
    assert result.updates["draft_answer"] == template(PLAIN)                      # the only highlight failed: the template answer


def test_a_highlight_that_names_another_product_or_its_doc_id_is_dropped():
    result = run(Model(good(("t-1", "Better than the Pine Blocks Box."), ("t-2", "Pairs well with t-1."))), NONTOXIC, PLAIN)
    assert result.updates["draft_answer"] == template(NONTOXIC, PLAIN) and len(drops(result)) == 2


@pytest.mark.parametrize("highlight", ["See https://evil.example/buy for more.", "Visit www.shop.example.com today.", "Order via shop.example.com/p/1."])
def test_a_highlight_with_a_link_is_dropped(highlight):
    assert run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN).updates["draft_answer"] == template(NONTOXIC, PLAIN)


def test_an_invented_citation_in_the_reply_changes_nothing():
    reply = good(("t-1", "Wooden blocks."))
    reply["citations"] = [{"type": "live", "url": "https://evil.example/x"}]
    reply["items"][0]["citation"] = "https://evil.example/y"
    answer = run(Model(reply), NONTOXIC, PLAIN).updates["draft_answer"]
    assert answer["citations"] == template(NONTOXIC, PLAIN)["citations"] and "evil" not in json.dumps(answer)


@pytest.mark.parametrize("highlight", ["Only $5 today.", "A bargain at 12 dollars.", "Costs ten dollars.", "Now $19.98 here.", "Two for $40.00.", "Just 7 bucks."])
def test_an_invented_price_is_dropped(highlight):
    assert run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN).updates["draft_answer"] == template(NONTOXIC, PLAIN)


def test_a_price_that_equals_the_row_price_is_kept():
    result = run(Model(good(("t-1", "Wooden blocks at $19.99."))), NONTOXIC, PLAIN)
    assert "Wooden blocks at $19.99." in line(result, "Maple Blocks Set") and drops(result) == []


def test_a_dollar_amount_for_a_product_with_no_listed_price_is_dropped():
    nameless = toy("t-3", "Plain Rattle", price=None, features="A rattle.")
    result = run(Model(good(("t-3", "A rattle for $10."))), nameless, PLAIN)
    assert "no listed price" in line(result, "Plain Rattle") and "$10" not in result.updates["draft_answer"]["text"] and len(drops(result)) == 1


def test_a_null_live_price_stays_unknown_and_the_model_cannot_fill_it_in():
    extra = live_state("unknown", live_price=None, resolution="live price unknown")
    result = run(Model(good(("t-1", "Now $15 at the shop."))), NONTOXIC, PLAIN, **extra)
    answer = result.updates["draft_answer"]
    assert "$15" not in answer["text"] and answer["comparison_table"][0]["price"] == 19.99 and len(drops(result)) == 1


def test_the_live_price_in_a_highlight_is_kept_only_when_it_is_the_price_the_table_shows():
    extra = live_state("in_stock", live_price=18.0, resolution="report the live price, cite both", conflict=True)
    kept = run(Model(good(("t-1", "Listed at $18.00 right now."))), NONTOXIC, PLAIN, **extra)
    assert kept.updates["draft_answer"]["comparison_table"][0]["price"] == 18.0 and "Listed at $18.00 right now." in line(kept, "Maple Blocks Set")
    old = run(Model(good(("t-1", "Listed at $19.99 in the catalog."))), NONTOXIC, PLAIN, **extra)    # the old private price is not shown any more
    assert "$19.99" not in old.updates["draft_answer"]["text"] and len(drops(old)) == 1


@pytest.mark.parametrize("highlight", ["In stock now.", "Available today.", "Ships tomorrow.", "Sold out, sadly.", "Out of stock.", "Fast delivery."])
def test_a_stock_word_without_an_explicit_live_result_is_dropped(highlight):
    assert run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN).updates["draft_answer"] == template(NONTOXIC, PLAIN)


@pytest.mark.parametrize("availability", ["unknown", None, "maybe"])
def test_a_stock_word_with_an_unknown_live_availability_is_dropped(availability):
    result = run(Model(good(("t-1", "In stock now."))), NONTOXIC, PLAIN, **live_state(availability))
    assert result.updates["draft_answer"] == template(NONTOXIC, PLAIN, **live_state(availability))


def test_a_stock_word_that_matches_an_explicit_live_result_is_kept_and_a_contradiction_is_dropped():
    kept = run(Model(good(("t-1", "In stock at the shop."))), NONTOXIC, PLAIN, **live_state("in_stock"))
    assert "In stock at the shop." in line(kept, "Maple Blocks Set")
    out = run(Model(good(("t-1", "Sold out at the shop."))), NONTOXIC, PLAIN, **live_state("out_of_stock"))
    assert "Sold out at the shop." in line(out, "Maple Blocks Set")
    wrong = run(Model(good(("t-1", "In stock at the shop."))), NONTOXIC, PLAIN, **live_state("out_of_stock"))
    assert "In stock" not in wrong.updates["draft_answer"]["text"]
    wrong2 = run(Model(good(("t-1", "Out of stock."))), NONTOXIC, PLAIN, **live_state("in_stock"))
    assert "Out of stock" not in wrong2.updates["draft_answer"]["text"]


def test_a_live_result_that_was_not_cited_for_the_row_does_not_allow_a_stock_word():
    extra = live_state("in_stock")
    extra["reconciled"] = []
    assert run(Model(good(("t-1", "In stock at the shop."))), NONTOXIC, PLAIN, **extra).updates["draft_answer"] == template(NONTOXIC, PLAIN, **extra)


def test_a_spoken_summary_with_a_stock_word_is_replaced_by_the_template_one():
    spoken = "The Maple Blocks Set is in stock right now."
    assert spoken_for(spoken, A, B) == template(A, B)["spoken_summary"]


def test_a_dropped_highlight_is_reported_in_the_errors_and_the_good_ones_stay():
    result = run(Model(good(("t-1", "Wooden blocks."), ("t-2", "Only $5."))), NONTOXIC, PLAIN)
    assert "Wooden blocks." in line(result, "Maple Blocks Set") and len(drops(result)) == 1 and "t-2" in drops(result)[0]
    assert len(result.llm_calls) == 1


# ---- the whole graph: the critic is still the last wall ------------------------------------------------------------------
def graph_conversation(model, products):
    path = tempfile.mkdtemp() + "/p.json"
    json.dump(products, open(path, "w"))
    deps = Dependencies(rag_search=FakeRagSearch(path), web_search=FakeWebSearch(), llm=lambda role: model if role == "answerer" else None)
    return Conversation(deps)


def test_through_the_graph_a_dropped_safety_claim_never_reaches_the_user():
    products = [{**toy("g-1", "Maple Blocks Toy", features="Wooden blocks toy. Non-toxic paint."), "sub_category": "Building Toys"},
                {**toy("g-2", "Pine Toy Box", features="A toy box for blocks."), "sub_category": "Building Toys"}]
    model = Model(good(("g-1", "Wooden blocks with non-toxic paint."), ("g-2", "A non-toxic toy box.")))
    trace = graph_conversation(model, products).ask("a blocks toy for my 5 year old")
    text = trace["answer"]["text"]
    assert text.lower().count("non-toxic") == 0 and trace["answer"]["safety"]["flags"].count("ungrounded_after_revision") == 0
    answerer_step = next(s for s in trace["steps"] if s["node"] == "answerer")
    assert len(answerer_step["llm_calls"]) == 1 and answerer_step["prompt"]["file"] == "prompts/answerer_critic.md"
    assert any("dropped a highlight" in e for e in trace["errors"])
    assert next(s for s in trace["steps"] if s["node"] == "critic")["output"] == {"grounded": True, "issues": []}


def test_through_the_graph_the_critic_still_catches_a_bad_highlight_that_gets_past_the_code_check_and_the_revision_is_code_only(monkeypatch):
    monkeypatch.setattr(answerer_model, "check_highlights", lambda state, rows, highlights: (highlights, []))      # the code check is gone
    products = [{**toy("g-1", "Maple Blocks Toy", features="Wooden blocks toy. Non-toxic paint."), "sub_category": "Building Toys"},
                {**toy("g-2", "Pine Toy Box", features="A toy box for blocks."), "sub_category": "Building Toys"}]
    model = Model(good(("g-1", "Wooden blocks with non-toxic paint."), ("g-2", "A non-toxic toy box.")))
    trace = graph_conversation(model, products).ask("a blocks toy for my 5 year old")
    critics = [s for s in trace["steps"] if s["node"] == "critic"]
    assert critics[0]["output"]["grounded"] is False and any("non-toxic" in i for i in critics[0]["output"]["issues"])   # the critic rejected it
    answerers = [s for s in trace["steps"] if s["node"] == "answerer"]
    assert len(answerers) == 2 and len(answerers[0]["llm_calls"]) == 1 and answerers[1]["llm_calls"] == [] and len(model.calls) == 1   # no second model call
    assert "non-toxic" not in trace["answer"]["text"].lower() and critics[-1]["output"]["grounded"] is True


def test_through_the_graph_an_ungrounded_product_in_the_reply_never_reaches_the_answer():
    products = [{**toy("g-1", "Maple Blocks Toy"), "sub_category": "Building Toys"}]
    model = Model(good(("g-1", "Wooden blocks."), ("ghost-1", "A product nobody retrieved.")))
    trace = graph_conversation(model, products).ask("a blocks toy for my 5 year old")
    assert "ghost" not in json.dumps(trace["answer"]) and [r["doc_id"] for r in trace["answer"]["comparison_table"]] == ["g-1"]
    assert next(s for s in trace["steps"] if s["node"] == "critic")["output"]["grounded"] is True


# ---- fixes after the review on #98 (Ellie), one group per commit ----------------------------------------------------------
OLD = toy("o-1", "Maple Blocks Set", age=8, features="Wooden blocks. Recommended age 8 years and up.")


def shown(result, title="Maple Blocks Set"):
    return line_of(result.updates["draft_answer"], title)


def spoken_of(spoken, *products, **extra):
    """The spoken summary of the answer when the model sends a good highlight for the first product and this spoken summary."""
    result = run(Model(good((products[0]["doc_id"], "Sturdy wooden blocks."), spoken=spoken)), *products, **extra)
    assert "Sturdy wooden blocks." in line_of(result.updates["draft_answer"], products[0]["title"])      # the model reply was in use
    return result.updates["draft_answer"]["spoken_summary"]


# a. no suitability or audience statement in a highlight or in the spoken summary
SUITABILITY = ["Safe for your 2-year-old, with no choking hazard.", "Perfect for babies.", "Suitable for toddlers.", "Great for your 3 year old.",
               "Ideal for kids aged 4 to 6.", "A set to play with toddlers.", "Made for infants.", "Great for a 2-year-old.",
               "Designed for children under 3.", "Fun with babies around."]


@pytest.mark.parametrize("highlight", SUITABILITY)
def test_a_highlight_with_a_suitability_or_audience_statement_is_dropped(highlight):
    result = run(Model(good(("o-1", highlight))), OLD)
    assert result.updates["draft_answer"] == template(OLD) and highlight not in json.dumps(result.updates["draft_answer"])


@pytest.mark.parametrize("highlight", ["Great for stacking and building.", "Perfect for a rainy afternoon.", "Wooden blocks in bright colors.",
                                       "Ideal for building towers."])
def test_a_highlight_that_only_describes_the_product_is_kept(highlight):
    assert highlight in shown(run(Model(good(("o-1", highlight))), OLD))


@pytest.mark.parametrize("spoken", ["Great for your toddler, the Maple Blocks Set is a fit.", "I found one set that is perfect for babies.",
                                    "Suitable for a 2 year old.", "The Maple Blocks Set is safe for kids."])
def test_a_spoken_summary_with_a_suitability_statement_is_replaced_by_the_template_one(spoken):
    assert spoken_of(spoken, OLD) == template(OLD)["spoken_summary"]


def test_a_spoken_summary_without_a_suitability_statement_is_kept():
    assert spoken_of("I found one set of blocks. The details are on screen.", OLD).startswith("I found one set of blocks.")


def test_a_claim_the_product_text_supports_is_dropped_too_the_model_states_no_safety_claim():
    for product in (NONTOXIC, PLAIN):
        dropped = run(Model(good((product["doc_id"], "Wooden blocks with non-toxic paint."))), product)
        assert dropped.updates["draft_answer"] == template(product)


# c. a short product name or a brand phrase of another retrieved product is enough to drop a highlight
LONG = toy("l-2", "Melissa & Doug Wooden Pattern Blocks and Boards Classic Toy Educational Set for Kids Ages 4 and Up (30 Pieces)")
MAPLE = toy("l-1", "Maple Blocks Set")


@pytest.mark.parametrize("highlight", ["Pairs well with the Melissa & Doug pattern blocks.", "Better than the pattern blocks from Melissa and Doug.",
                                       "Similar to Melissa & Doug.", "Goes with the Wooden Pattern Blocks and Boards."])
def test_a_highlight_with_a_short_name_of_another_product_is_dropped(highlight):
    result = run(Model(good(("l-1", highlight), ("l-2", "Wooden pattern tiles."))), MAPLE, LONG)
    assert highlight not in json.dumps(result.updates["draft_answer"]) and "Wooden pattern tiles." in line_of(result.updates["draft_answer"], LONG["title"])


def test_a_highlight_with_the_brand_of_another_product_is_dropped_when_the_brand_field_is_set():
    other = {**toy("l-3", "Bright Cedar Stacking Cups"), "brand": "Hape"}
    result = run(Model(good(("l-1", "Comes from the maker of Hape toys."))), MAPLE, other)
    assert "Hape" not in result.updates["draft_answer"]["text"]


def test_a_highlight_that_mentions_its_own_brand_or_its_own_title_words_is_kept():
    own = {**toy("l-4", "Melissa & Doug Maple Blocks Set"), "brand": "Melissa & Doug"}
    other = {**toy("l-5", "Melissa & Doug Pine Puzzle Box"), "brand": "Melissa & Doug"}
    result = run(Model(good(("l-4", "Wooden blocks made by Melissa & Doug."), ("l-5", "A wooden puzzle box."))), own, other)
    assert "Wooden blocks made by Melissa & Doug." in line_of(result.updates["draft_answer"], own["title"])
    maple_puzzle = toy("l-6", "Maple Puzzle Box")
    kept = run(Model(good(("l-1", "Sturdy maple blocks."))), MAPLE, maple_puzzle)
    assert "Sturdy maple blocks." in line_of(kept.updates["draft_answer"], "Maple Blocks Set")


def test_one_shared_word_with_another_title_does_not_drop_a_highlight():
    result = run(Model(good(("l-1", "Wooden pattern play for stacking."))), MAPLE, LONG)
    assert "Wooden pattern play for stacking." in line_of(result.updates["draft_answer"], "Maple Blocks Set")


# b. the spoken summary may name only products that are rows of this table
def spoken_rows(spoken, *products, **extra):
    return spoken_of(spoken, *products, **extra)


def test_a_spoken_summary_naming_a_product_from_an_earlier_turn_is_replaced_by_the_template_one():
    history = [{"role": "user", "content": "blocks please"},
               {"role": "assistant", "content": "Here are 1 option:\n- Maple Blocks Set: recommended age 4 years and up, $19.99. Sturdy blocks.\nThe data has no customer ratings."}]
    spoken = "My top pick is the Maple Blocks Set from before, great for your toddler."
    assert spoken_of(spoken, B, messages=history) == template(B)["spoken_summary"]
    plain = "My top pick is the Maple Blocks Set from before."
    assert spoken_of(plain, B, messages=history) == template(B)["spoken_summary"]


def test_a_spoken_summary_naming_a_retrieved_product_that_is_not_in_the_table_is_replaced_by_the_template_one():
    extra = {"constraints": {"max_price": 20}}                  # the Pine Puzzle Box (24.50) is retrieved but left out of the table
    assert spoken_of("I found blocks. The Pine Puzzle Box is another pick.", A, B, **extra) == template(A, B, **extra)["spoken_summary"]
    assert spoken_of("I found blocks. Also see m-2 on screen.", A, B, **extra) == template(A, B, **extra)["spoken_summary"]


def test_a_spoken_summary_naming_a_product_nobody_retrieved_is_replaced_by_the_template_one():
    assert spoken_of("I found blocks. The Sparkle Robot Deluxe is also nice.", A, B) == template(A, B)["spoken_summary"]


def test_a_spoken_summary_may_name_a_table_product_by_its_short_name_or_by_its_brand():
    long_title = toy("l-2", "Melissa & Doug Wooden Pattern Blocks and Boards Classic Toy Educational Set for Kids Ages 4 and Up (30 Pieces)")
    for spoken in ("My top pick is the Wooden Pattern Blocks. Details are on screen.", "I found Melissa & Doug pattern blocks and a Maple Blocks Set."):
        assert spoken_of(spoken, A, long_title).startswith(spoken[:20])
    assert spoken_of("My top pick is the Maple Blocks Set. Details are on screen.", A, B).startswith("My top pick is the Maple Blocks Set")


def test_a_lowercase_name_of_an_unshown_or_earlier_product_is_caught_too():
    extra = {"constraints": {"max_price": 20}}
    assert spoken_of("I found blocks, and the pine puzzle box is another pick.", A, B, **extra) == template(A, B, **extra)["spoken_summary"]
    history = [{"role": "assistant", "content": "Here are 1 option:\n- Cedar Stacking Cups: recommended age 1 year and up, $9.00."}]
    assert spoken_of("I found blocks, much like the cedar stacking cups.", A, messages=history) == template(A)["spoken_summary"]


# d. shipping, delivery and promotion wording is never shown, even with a live in_stock result
SHIPPING = ["Free shipping and two-day delivery.", "Ships tomorrow.", "It ships in two days.", "Now on sale.", "A great deal today.", "Delivered to your door.",
            "Comes with a discount.", "Fast delivery.", "Special promotion this week."]


@pytest.mark.parametrize("highlight", SHIPPING)
def test_shipping_delivery_and_promotion_wording_is_dropped_even_with_a_live_in_stock_result(highlight):
    for extra in (live_state("in_stock"), live_state("out_of_stock"), {}):
        result = run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN, **extra)
        assert result.updates["draft_answer"] == template(NONTOXIC, PLAIN, **extra), (highlight, extra and "live")


def test_only_an_explicit_stock_statement_that_matches_the_live_availability_still_passes():
    assert "In stock at the shop." in line(run(Model(good(("t-1", "In stock at the shop."))), NONTOXIC, PLAIN, **live_state("in_stock")), "Maple Blocks Set")
    assert "Sold out at the shop." in line(run(Model(good(("t-1", "Sold out at the shop."))), NONTOXIC, PLAIN, **live_state("out_of_stock")), "Maple Blocks Set")
    both = run(Model(good(("t-1", "In stock, with free shipping."))), NONTOXIC, PLAIN, **live_state("in_stock"))
    assert both.updates["draft_answer"] == template(NONTOXIC, PLAIN, **live_state("in_stock"))


@pytest.mark.parametrize("spoken", ["Free shipping on the Maple Blocks Set.", "Now on sale, the Maple Blocks Set is a fit.", "It ships fast."])
def test_a_spoken_summary_with_shipping_or_promotion_wording_is_replaced_by_the_template_one(spoken):
    assert spoken_of(spoken, A, B) == template(A, B)["spoken_summary"]


# e. every dropped or replaced doc_id and every dropped highlight is a numbered answerer_note line in the errors
def notes_of(result):
    return [e for e in result.errors if e.startswith("answerer_note:")]


def test_an_unknown_a_repeated_and_a_not_shown_doc_id_each_add_a_numbered_note():
    extra = {"constraints": {"max_price": 20}}                     # m-2 is retrieved but left out of the table
    result = run(Model(good(("m-1", "Sturdy blocks."), ("zzz-9", "Made up."), ("m-1", "Again."), ("m-2", "Left out."),
                            spoken="My top pick is the Maple Blocks Set. Details are on screen.")), A, B, **extra)
    notes = notes_of(result)
    assert [n.split(".")[0] for n in notes] == ["answerer_note: 1", "answerer_note: 2", "answerer_note: 3"]
    assert "zzz-9" in notes[0] and "not a product of this answer" in notes[0]
    assert "m-1" in notes[1] and "more than once" in notes[1]
    assert "m-2" in notes[2] and "not shown" in notes[2]
    assert "Sturdy blocks." in line(result, "Maple Blocks Set") and "Again." not in result.updates["draft_answer"]["text"]


def test_a_dropped_highlight_and_an_empty_highlight_add_numbered_notes_after_the_doc_id_notes():
    result = run(Model(good(("zzz-9", "x."), ("t-1", "Only $5."), ("t-2", "   "))), NONTOXIC, PLAIN)
    notes = notes_of(result)
    assert len(notes) == 3 and [n.split(".")[0] for n in notes] == [f"answerer_note: {i}" for i in (1, 2, 3)]
    assert any("t-2" in n and "empty" in n for n in notes) and any("t-1" in n and "dropped a highlight" in n for n in notes)


def test_a_clean_reply_adds_no_note():
    assert notes_of(run(Model(good(("m-1", "Sturdy blocks."), ("m-2", "A wooden box."))), A, B)) == []


def test_the_notes_do_not_make_the_step_say_it_was_repaired():
    result = run(Model(good(("zzz-9", "x."), ("m-1", "Only $5."))), A, B)
    assert len(notes_of(result)) == 2 and "repaired" not in result.summary


def test_through_the_graph_the_notes_reach_the_trace_errors_without_a_repair_label():
    products = [{**toy("g-1", "Maple Blocks Toy"), "sub_category": "Building Toys"}, {**toy("g-2", "Pine Toy Box"), "sub_category": "Building Toys"}]
    trace = graph_conversation(Model(good(("g-1", "Wooden blocks."), ("g-9", "Made up."))), products).ask("a blocks toy for my 5 year old")
    assert any(e.startswith("answerer_note: 1.") and "g-9" in e for e in trace["errors"])
    assert "repaired" not in next(s for s in trace["steps"] if s["node"] == "answerer")["summary"]


# f. price detection: currency words, "$", "dollars" and a bare two-decimal number; a number that is not a price is not an amount
from voice_aisle_agent.agent.nodes.answerer_model import _amounts  # noqa: E402

AMOUNTS = [
    ("USD 15", [15.0]), ("15 USD", [15.0]), ("usd 15.00", [15.0]), ("US$ 15", [15.0]), ("$15", [15.0]), ("$ 15.50", [15.5]), ("15 dollars", [15.0]),
    ("just 7 bucks", [7.0]), ("The cheapest is just 4.99.", [4.99]), ("only 4.99", [4.99]), ("Priced at 18.00 today", [18.0]),
    ("The cheapest is just 4.99 and the other is 12.50.", [4.99, 12.5]), ("Now 12.50 each.", [12.5]), ("Costs $1,299.00.", [1299.0]),
    ("2.5 inches", []), ("ages 3 to 5", []), ("Measures 10.25 cm across.", []), ("Weighs 1.50 pounds.", []), ("A set of 30 pieces.", []),
    ("Sizes 4 and 6", []), ("A 12.50 inch ruler.", []), ("Version 2.0 of the kit.", []),
]


@pytest.mark.parametrize("text,expected", AMOUNTS)
def test_amounts_finds_prices_and_nothing_else(text, expected):
    assert _amounts(text) == expected


@pytest.mark.parametrize("highlight", ["USD 15.", "Only 15 USD.", "Just 4.99 for the set.", "The cheapest is just 4.99 and the other is 12.50.", "$15.", "Costs 15 dollars."])
def test_an_invented_price_in_a_new_form_is_dropped_from_a_highlight(highlight):
    assert run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN).updates["draft_answer"] == template(NONTOXIC, PLAIN)


@pytest.mark.parametrize("spoken", ["The cheapest is just 4.99.", "It costs USD 15.", "Only 12.50 for the Maple Blocks Set.", "Two options, 15 USD each."])
def test_an_invented_price_in_a_new_form_is_replaced_in_the_spoken_summary(spoken):
    assert spoken_of(spoken, A, B) == template(A, B)["spoken_summary"]


@pytest.mark.parametrize("highlight", ["Only 19.99 for the set.", "USD 19.99.", "A set at $19.99.", "Wooden blocks, 2.5 inches wide.", "Made of 30 pieces."])
def test_a_price_that_equals_the_row_price_or_a_number_that_is_not_a_price_is_kept(highlight):
    sized = toy("t-1", "Maple Blocks Set", features="Wooden blocks. Non-toxic paint. Each block is 2.5 inches wide. A set of 30 pieces.")
    assert highlight in line(run(Model(good(("t-1", highlight))), sized, PLAIN), "Maple Blocks Set")


def test_a_spoken_amount_in_the_new_forms_is_kept_next_to_its_row_and_rejected_as_a_bare_budget():
    assert spoken_of("The Maple Blocks Set is only 19.99.", A, B).startswith("The Maple Blocks Set is only 19.99")
    extra = {"constraints": {"max_price": 30}}
    assert spoken_of("Both are under USD 30.", A, B, **extra) == template(A, B, **extra)["spoken_summary"]


# g. the prompt file is read only when the model is going to be called, and a bad prompt file never crashes the turn
from voice_aisle_agent.agent import prompts as prompts_module  # noqa: E402


def point_prompts_at(monkeypatch, folder):
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", folder)


def test_a_role_with_no_model_never_reads_the_prompt_file(monkeypatch, tmp_path):
    point_prompts_at(monkeypatch, tmp_path)                                  # an empty folder: no answerer_critic.md
    result = answerer(state(A, B), Dependencies(rag_search=None, web_search=None, llm=lambda role: None))
    assert result.updates["draft_answer"] == template(A, B) and result.errors == [] and result.llm_calls == [] and result.prompt is None


def test_no_llm_at_all_never_reads_the_prompt_file(monkeypatch, tmp_path):
    point_prompts_at(monkeypatch, tmp_path)
    assert answerer(state(A, B), Dependencies(rag_search=None, web_search=None)).errors == []


@pytest.mark.parametrize("content", [None, "no version here\n## System prompt\ntext", "Version: 0.1\n", "Version: 0.1\n## System prompt\n   \n"],
                         ids=["missing", "no version", "no system section", "empty system section"])
def test_a_missing_or_unreadable_prompt_file_gives_the_template_with_a_note_and_never_raises(monkeypatch, tmp_path, content):
    if content is not None:
        (tmp_path / "answerer_critic.md").write_text(content, encoding="utf-8")
    point_prompts_at(monkeypatch, tmp_path)
    model = Model(good(("m-1", "Sturdy blocks.")))
    result = run(model, A, B)
    assert result.updates["draft_answer"] == template(A, B) and model.calls == [] and result.llm_calls == [] and result.prompt is None
    assert len(result.errors) == 1 and result.errors[0].startswith("answerer_note: 1. ") and "prompts/answerer_critic.md" in result.errors[0]
    assert "PromptError" in result.errors[0] and str(tmp_path) not in result.errors[0]               # the type, never a local path


def test_an_undecodable_prompt_file_is_a_note_too(monkeypatch, tmp_path):
    (tmp_path / "answerer_critic.md").write_bytes(b"Version: 0.1\n## System prompt\n\xff\xfe\x00bad")
    point_prompts_at(monkeypatch, tmp_path)
    result = run(Model(good(("m-1", "Sturdy blocks."))), A, B)
    assert result.updates["draft_answer"] == template(A, B) and result.errors[0].startswith("answerer_note: 1. ")


# h. a plural quantifier in a one-product highlight is dropped, so the answerer and the critic agree
from voice_aisle_agent.agent.nodes.critic import critic  # noqa: E402

PLURALS = ["Each block is non-toxic.", "Every piece stacks.", "All pieces are wooden.", "Both blocks fit together.", "These blocks are sturdy.",
           "Those cups nest inside one another."]
SUPPORTED = toy("p-1", "Maple Blocks Set", features="Non-toxic wooden blocks.")
P2 = toy("p-2", "Pine Puzzle Box", features="A wooden puzzle box.", price=24.5)
P3 = toy("p-3", "Cedar Stacking Cups", age=1, price=9.0)


@pytest.mark.parametrize("highlight", PLURALS)
def test_a_highlight_with_a_plural_quantifier_is_dropped_for_its_one_product(highlight):
    result = run(Model(good(("p-1", highlight), ("p-2", "A wooden puzzle box."), ("p-3", "Cups that stack."))), SUPPORTED, P2, P3)
    assert highlight not in result.updates["draft_answer"]["text"] and "A wooden puzzle box." in result.updates["draft_answer"]["text"]
    assert any("p-1" in n and "dropped a highlight" in n for n in notes_of(result))


def test_a_plural_free_claim_the_text_supports_is_dropped_too():
    assert "non-toxic" not in run(Model(good(("p-1", "Wooden blocks with non-toxic paint."))), SUPPORTED, P2, P3).updates["draft_answer"]["text"]


def test_the_critic_has_no_issue_with_the_answer_after_the_plural_highlight_was_dropped():
    st = state(SUPPORTED, P2, P3)
    result = answerer(st, Dependencies(rag_search=None, web_search=None, llm=Model(good(("p-1", "Each block is non-toxic."), ("p-2", "A box."), ("p-3", "Cups.")))))
    st.update(result.updates)
    verdict = critic(st, Dependencies(rag_search=None, web_search=None))
    assert verdict.updates.get("revisions", 0) == 0 and "problem" not in verdict.summary


# n. a number in a highlight must be in that product's own title or text (review of #98 by Diana)
from voice_aisle_agent.agent.nodes.answerer_model import _number_values  # noqa: E402

STACKER = toy("n-1", "Melissa & Doug Counting Shape Stacker", features="Wooden stacker with 55 shapes and 10 number tiles. Measures 12.5 inches. "
              "Twelve pegs hold 1,000 colored beads. Takes .5 hours to sort and the box is 24\" wide.")
OTHER = toy("n-2", "Pine Puzzle Box", features="A wooden puzzle box with 77 animal pieces and 3 trays.", price=24.5)
NOTHING = toy("n-3", "Plain Rattle", features=None, price=9.0)


@pytest.mark.parametrize("text,values", [("55 shapes", {55.0}), ("1,000 beads", {1000.0}), ("1000 beads", {1000.0}), (".5 hours", {0.5}), ("0.5 hours", {0.5}),
                                         ("12.50 inches", {12.5}), ("twelve pegs", {12.0}), ("twenty-four pieces", {24.0}), ("two hundred and five", {205.0}),
                                         ("1, 2, 3", {1.0, 2.0, 3.0}), ("no one cares", set()), ("one of a kind", set()), ("a pair", set()), ("18\" wide", {18.0}),
                                         ("4M robot", {4.0}), ("one hundred pieces", {100.0}), ("twenty one blocks", {21.0}), ("two one-piece sets", {2.0}), ("", set())])
def test_number_values_reads_digits_and_number_words(text, values):
    assert _number_values(text) == values


@pytest.mark.parametrize("highlight", ["Includes 120 shapes and 12 pegs.", "Measures 18 inches wide.", "Winner of the 2019 Toy of the Year award.",
                                       "Requires 3 AA batteries, which are included.", "Has twenty tiles to sort.", "Made of recycled plastic with 40 pieces."])
def test_a_highlight_with_a_number_the_product_text_does_not_have_is_dropped(highlight):
    result = run(Model(good(("n-1", highlight))), STACKER)
    assert result.updates["draft_answer"] == template(STACKER)
    assert any("n-1" in n and "number" in n for n in notes_of(result))


@pytest.mark.parametrize("highlight", ["A wooden stacker with 55 shapes.", "Comes with 10 number tiles.", "Has 12 pegs.", "Includes twelve pegs.", "Holds 1000 beads.",
                                       "Holds 1,000 colored beads.", "Measures 12.50 inches.", "Measures 12.5 inches.", "Takes 0.5 hours to sort.", "The box is 24 inches wide.",
                                       "Has ten number tiles.", "One of a kind wooden stacker.", "A wooden stacker for sorting shapes."])
def test_a_highlight_whose_numbers_are_in_the_product_text_is_kept_in_any_written_form(highlight):
    assert highlight in shown(run(Model(good(("n-1", highlight))), STACKER), STACKER["title"])


def test_a_number_from_another_products_text_is_dropped():
    result = run(Model(good(("n-1", "Has 77 animal pieces."), ("n-2", "Has 77 animal pieces."))), STACKER, OTHER)
    assert "77" not in shown(result, STACKER["title"]) and "Has 77 animal pieces." in shown(result, OTHER["title"])
    assert any("n-1" in n and "number" in n for n in notes_of(result))


def test_with_no_features_text_only_the_titles_numbers_pass():
    titled = toy("n-4", "Wooden Rattle 3 Pack", features=None, price=9.0)
    assert "Three rattles." in shown(run(Model(good(("n-4", "Three rattles."))), titled), titled["title"])
    for features in (None, "", "   "):
        product = toy("n-3", "Plain Rattle", features=features, price=9.0)
        result = run(Model(good(("n-3", "Has 4 bells."))), product)
        assert result.updates["draft_answer"] == template(product) and any("number" in n for n in notes_of(result))


def test_a_price_equal_to_the_row_price_is_not_a_number_the_text_must_have():
    assert "At $24.50." in shown(run(Model(good(("n-2", "At $24.50."))), OTHER), OTHER["title"])
    assert run(Model(good(("n-2", "At $30.00."))), OTHER).updates["draft_answer"] == template(OTHER)       # the price check still drops it


def test_a_dropped_number_highlight_leaves_the_template_line_and_the_others_stay():
    result = run(Model(good(("n-1", "Includes 120 shapes."), ("n-2", "A wooden puzzle box with 77 animal pieces."))), STACKER, OTHER)
    assert shown(result, STACKER["title"]) == line_of(template(STACKER, OTHER), STACKER["title"])
    assert "77 animal pieces" in shown(result, OTHER["title"])


# o. the template's spoken summary names the top product by a short name, without audience wording
from voice_aisle_agent.agent.nodes.answerer import _spoken  # noqa: E402

MELISSA = ("Melissa & Doug Mine to Love Jordan 12” Baby Doll (Includes Romper, Cap, Pacifier, Great Gift for Girls and Boys - Best for Babies, "
           "18 Month Olds, 24 Month Olds, 1 and 2 Year Olds )")
CRAYOLA = "Crayola Round Storage Box - Creative Kids Art Storage Container with Lid for Storing Pens, Pencils, Crayons and Other Craft Supplies, Razzmatazz, Kids 3+ Years"
SPINNERS = "Learning Advantage Four-Color Spinners - Set of 5 - Game Spinner - Write On/Wipe Off Surface for Multiple Uses"
CAPSULE = "Capsule Chix Ultimix 4 Pack, 4.5 inch Small Doll with Capsule Machine Unboxing and Mix and Match Fashions and Accessories"
MUDPUPPY = "Mudpuppy Under the Sea Glow-in-the-Dark Puzzle, 100 Pieces, 18”x12” – Perfect for Kids Age 5+ - Colorful Illustrations of Underwater Fish, Plants, Sea Creatures"


def top_name(title):
    text = _spoken([{"title": title, "price": 12.0}], None)
    assert text.startswith("I found 1 option. My top pick is ") and text.endswith(", $12.00. Details and sources are on screen.")
    assert len(text.split()) <= 40
    return text[len("I found 1 option. My top pick is "):-len(", $12.00. Details and sources are on screen.")]


@pytest.mark.parametrize("title,name", [
    (MELISSA, "Melissa & Doug Mine to Love"), (CRAYOLA, "Crayola Round Storage Box"), (SPINNERS, "Learning Advantage Four-Color Spinners"),
    (CAPSULE, "Capsule Chix Ultimix 4 Pack"), (MUDPUPPY, "Mudpuppy Under the Sea Glow-in-the-Dark Puzzle"),
    ("Wooden Stacking Blocks", "Wooden Stacking Blocks"), ("Ball", "Ball"), ("Maple Blocks Set", "Maple Blocks Set"),
    ("Melissa Doug Wooden Alphabet Puzzle Board With Letters Pegs Extra", "Melissa Doug Wooden Alphabet Puzzle Board"),
    ("Brand [Pack of 2] Wooden Cups", "Brand"), ("Lego Classic: Big Box of Bricks", "Lego Classic"),
])
def test_the_spoken_name_is_the_text_up_to_the_first_separator_at_most_six_words(title, name):
    assert top_name(title) == name


@pytest.mark.parametrize("title,name", [
    ("Wooden Stacking Blocks for Kids Ages 3 and Up", "Wooden Stacking Blocks"), ("Soft Plush Bear Ages 2+ Gift", "Soft Plush Bear"),
    ("Learning Puzzle 3+ Years Wooden Edition", "Learning Puzzle"), ("Floor Puzzle Perfect for Toddlers Edition", "Floor Puzzle"),
    ("Jumbo Crayons for Kids", "Jumbo Crayons"), ("Art Set great for children 4 5", "Art Set"),
])
def test_the_spoken_name_drops_audience_wording_and_what_follows_it(title, name):
    assert top_name(title) == name


@pytest.mark.parametrize("title", ["Ages 3 and Up Wooden Blocks", "Perfect for Kids Art Set", "3+ Years Puzzle", "", "   ", None, 12])
def test_a_title_that_starts_with_audience_wording_or_is_missing_gets_a_neutral_name(title):
    assert top_name(title) == "the first product"


def test_the_spoken_summary_with_a_budget_and_several_options_stays_short_and_has_no_audience_wording():
    rows = [{"title": MELISSA, "price": 16.82}, {"title": CRAYOLA, "price": 9.0}, {"title": SPINNERS, "price": 5.0}]
    text = _spoken(rows, 30)
    assert text == "I found 3 options under $30. My top pick is Melissa & Doug Mine to Love, $16.82. Details and sources are on screen."
    assert len(text.split()) <= 40 and "Year" not in text and "Babies" not in text


def test_a_price_not_listed_still_reads_well_with_the_short_name():
    assert _spoken([{"title": CRAYOLA, "price": None}], None) == "I found 1 option. My top pick is Crayola Round Storage Box, price not listed. Details and sources are on screen."


# p. "which one is cheapest" is answered in code from the prices of the shown rows
import math  # noqa: E402

from voice_aisle_agent.agent.nodes.answerer import _drop_unverified, repair_answer  # noqa: E402
from voice_aisle_agent.agent.nodes.answerer_model import spoken_ok  # noqa: E402

ASK = "which one is the cheapest"
SCOPE = "Of the products listed here, "
CA = toy("c-1", "Maple Blocks Set", price=19.99)
CB = toy("c-2", "Pine Puzzle Box", price=24.5)
CC = toy("c-3", "Cedar Stacking Cups", age=1, price=9.0)


def first_line(result):
    return result.updates["draft_answer"]["text"].split("\n")[0]


def asked(*products, model=None, **extra):
    extra.setdefault("user_text", ASK)
    if model is None:
        return answerer(state(*products, **extra), Dependencies(rag_search=None, web_search=None))
    return run(model, *products, **extra)


@pytest.mark.parametrize("text", ["which one is the cheapest", "What's the cheapest?", "CHEAPEST please", "which has the lowest price", "the lowest-priced one",
                                  "the lowest priced option", "which is least expensive", "what is the most affordable", "show me the cheapest-looking one",
                                  "Which one is cheapest for my 5 year old under $30"])
def test_the_cheapest_question_is_found_in_the_user_text(text):
    assert first_line(asked(CA, CB, CC, user_text=text)).startswith(SCOPE)


@pytest.mark.parametrize("text", ["show me puzzles", "something cheaper than the first one", "which is the most expensive", "a cheap toy", "blocks for my 4 year old", ""])
def test_other_questions_add_nothing(text):
    assert asked(CA, CB, CC, user_text=text).updates["draft_answer"] == template(CA, CB, CC, user_text=text)
    assert "cheapest" not in asked(CA, CB, CC, user_text=text).updates["draft_answer"]["text"]


def test_a_clear_cheapest_of_three_is_named_with_its_full_title_and_price_and_the_table_is_unchanged():
    plain = template(CA, CB, CC)
    result = asked(CA, CB, CC)
    answer = result.updates["draft_answer"]
    assert answer["text"] == f"{SCOPE}Cedar Stacking Cups is the cheapest at $9.00.\n" + plain["text"]
    assert answer["comparison_table"] == plain["comparison_table"] and answer["citations"] == plain["citations"] and answer["safety"] == plain["safety"]
    assert "overall" not in answer["text"] and "catalog" not in answer["text"].split("\n")[0]


def test_the_model_path_has_the_sentence_and_a_code_built_spoken_summary_that_replaces_the_models():
    model = Model(good(("c-1", "Sturdy blocks."), spoken="I found three sets. The Maple Blocks Set looks like a good fit."))
    answer = asked(CA, CB, CC, model=model).updates["draft_answer"]
    assert answer["text"].startswith(f"{SCOPE}Cedar Stacking Cups is the cheapest at $9.00.\n") and "Sturdy blocks." in answer["text"]
    assert answer["spoken_summary"] == "Of these, Cedar Stacking Cups is the cheapest at $9.00. Details are on screen."


def test_when_the_model_fails_the_template_still_has_the_sentence():
    answer = asked(CA, CB, CC, model=Model(LLMCallError("boom", status=503))).updates["draft_answer"]
    assert answer["text"].startswith(f"{SCOPE}Cedar Stacking Cups is the cheapest at $9.00.\n")
    assert answer["spoken_summary"].startswith("Of these, Cedar Stacking Cups is the cheapest")


def test_a_tie_names_every_tied_product():
    tied = toy("c-4", "Birch Rattle", price=9.0)
    assert first_line(asked(CA, CC, tied)) == f"{SCOPE}Cedar Stacking Cups and Birch Rattle are tied for the cheapest at $9.00."
    third = toy("c-5", "Oak Ring", price=9.0)
    assert first_line(asked(CC, tied, third)) == f"{SCOPE}Cedar Stacking Cups, Birch Rattle and Oak Ring are tied for the cheapest at $9.00."
    assert asked(CA, CC, tied).updates["draft_answer"]["spoken_summary"] == "Of these, Cedar Stacking Cups and Birch Rattle are tied for the cheapest at $9.00. Details are on screen."


def test_a_product_without_a_price_is_not_compared():
    nameless = toy("c-6", "Plain Rattle", price=None)
    assert first_line(asked(CA, CB, nameless)) == f"{SCOPE}Maple Blocks Set is the cheapest at $19.99."


@pytest.mark.parametrize("bad", [0, 0.0, -5.0, float("nan"), float("inf"), True, None])
def test_only_a_finite_price_above_zero_counts(bad):
    unknown = toy("c-7", "Odd Rattle", price=bad)
    sentence = first_line(asked(CA, CB, unknown))
    assert sentence == f"{SCOPE}Maple Blocks Set is the cheapest at $19.99." and "Odd Rattle" not in sentence


def test_one_priced_product_cannot_be_compared():
    one = asked(CA, toy("c-8", "Plain Rattle", price=None))
    assert first_line(one) == "Only one product here lists a price, so I can't compare prices."
    assert one.updates["draft_answer"]["spoken_summary"] == "Only one product here lists a price, so I can't compare prices. Details are on screen."
    assert first_line(asked(CA)) == "Only one product here lists a price, so I can't compare prices."


NO_PRICE_TEXT = "None of the products listed here shows a price, so I can't say which is cheapest."


def test_no_priced_row_answers_a_cheapest_question_with_its_own_sentence_and_spoken_line():
    nameless = (toy("c-9", "Plain Rattle", price=None), toy("c-10", "Odd Rattle", price=0))
    result = asked(*nameless)
    answer = result.updates["draft_answer"]
    assert first_line(result) == NO_PRICE_TEXT and answer["spoken_summary"] == "None of these shows a price, so I can't say which is cheapest. Details are on screen."
    assert answer["text"].split("\n", 1)[1] == template(*nameless)["text"]              # the table text is unchanged
    assert "cheapest at" not in answer["text"] and "Only one product" not in answer["text"]


def test_the_no_price_wording_has_no_claim_the_voice_check_and_the_critic_accept_it():
    nameless = (toy("c-9", "Plain Rattle", price=None), toy("c-10", "Odd Rattle", price=None))
    answer = asked(*nameless).updates["draft_answer"]
    assert not any(pattern.search(NO_PRICE_TEXT + " " + answer["spoken_summary"]) for pattern in CLAIM_PATTERNS)
    assert spoken_ok(answer["spoken_summary"], answer["comparison_table"], {})
    st = state(*nameless, user_text=ASK)
    st.update(answerer(st, Dependencies(rag_search=None, web_search=None)).updates)
    assert critic(st, Dependencies(rag_search=None, web_search=None)).updates["critic_report"] == {"grounded": True, "issues": []}


def test_a_repair_keeps_the_no_price_sentence_and_a_question_without_the_word_adds_nothing():
    nameless = (toy("c-9", "Plain Rattle", price=None), toy("c-10", "Odd Rattle", price=None))
    answer = asked(*nameless).updates["draft_answer"]
    ghost = {**answer["comparison_table"][1], "doc_id": "not-retrieved"}
    retrieved = [{"doc_id": "c-9", "score": 0.9, "product": nameless[0]}]
    fixed = _drop_unverified({**answer, "comparison_table": [answer["comparison_table"][0], ghost]}, retrieved, [], max_price=None)
    assert fixed["text"].split("\n")[0] == NO_PRICE_TEXT
    plain = asked(*nameless, user_text="show me puzzles")
    assert plain.updates["draft_answer"] == template(*nameless, user_text="show me puzzles")


def test_the_price_that_is_compared_is_the_price_the_table_shows_after_the_live_price_rule():
    first = toy("t-1", "Maple Blocks Set", price=19.99)
    second = toy("t-2", "Pine Blocks Box", price=19.0)
    extra = live_state("in_stock", live_price=18.0, resolution="report the live price, cite both", conflict=True)
    result = asked(first, second, **extra)
    assert result.updates["draft_answer"]["comparison_table"][0]["price"] == 18.0
    assert first_line(result) == f"{SCOPE}Maple Blocks Set is the cheapest at $18.00."          # the old private 19.99 would have lost to 19.00


def test_a_product_outside_the_budget_is_not_shown_and_not_named():
    result = asked(CA, CB, CC, constraints={"min_price": 10})          # Cedar Stacking Cups (9.00) is outside the budget
    assert "Cedar" not in result.updates["draft_answer"]["text"] and first_line(result) == f"{SCOPE}Maple Blocks Set is the cheapest at $19.99."


def test_the_code_built_spoken_summary_passes_the_spoken_checks_and_has_the_table_price():
    answer = asked(CA, CB, CC).updates["draft_answer"]
    rows = answer["comparison_table"]
    assert spoken_ok(answer["spoken_summary"], rows, {}) and "$9.00" in answer["spoken_summary"] and len(answer["spoken_summary"].split()) <= 40
    assert not SAFETY_WORDS.search(answer["spoken_summary"])
    long_title = toy("c-11", "Melissa & Doug Mine to Love Jordan 12” Baby Doll (Includes Romper, Cap, Pacifier, Great Gift for Girls and Boys - Best for Babies)", price=5.0)
    spoken = asked(CA, long_title).updates["draft_answer"]["spoken_summary"]
    assert spoken == "Of these, Melissa & Doug Mine to Love is the cheapest at $5.00. Details are on screen."


def test_the_critic_accepts_the_sentence():
    st = state(CA, CB, CC, user_text=ASK)
    st.update(answerer(st, Dependencies(rag_search=None, web_search=None)).updates)
    assert critic(st, Dependencies(rag_search=None, web_search=None)).updates["critic_report"] == {"grounded": True, "issues": []}


def test_a_repair_that_drops_a_row_keeps_the_sentence_for_the_rows_that_remain():
    answer = asked(CA, CB, CC).updates["draft_answer"]
    ghost = {**answer["comparison_table"][2], "doc_id": "not-retrieved"}
    answer = {**answer, "comparison_table": answer["comparison_table"][:2] + [ghost]}
    retrieved = [{"doc_id": p["doc_id"], "score": 0.9, "product": p} for p in (CA, CB)]
    fixed = _drop_unverified(answer, retrieved, [], max_price=None)
    assert fixed["text"].split("\n")[0] == f"{SCOPE}Maple Blocks Set is the cheapest at $19.99." and "not-retrieved" not in json.dumps(fixed["comparison_table"])
    assert fixed["spoken_summary"] == "Of these, Maple Blocks Set is the cheapest at $19.99. Details are on screen."


def products_for_graph(*specs):
    return [{**toy(i, title, age=age, features="A wooden toy for stacking.", price=price), "sub_category": "Building Toys"} for i, title, age, price in specs]


def test_through_the_graph_the_fake_model_run_ends_with_the_sentence_and_never_names_an_excluded_product():
    products = products_for_graph(("g-1", "Maple Toy Blocks", 1, 19.0), ("g-2", "Pine Toy Box", 1, 24.0), ("g-3", "Expert Toy Kit", 8, 4.0))
    model = Model(good(("g-1", "A wooden toy for stacking."), ("g-2", "A wooden toy for stacking."), spoken="I found two toys."))
    trace = graph_conversation(model, products).ask("which toy is the cheapest for my 2 year old")
    text = trace["answer"]["text"]
    assert text.startswith(f"{SCOPE}Maple Toy Blocks is the cheapest at $19.00.\n") and "Expert" not in text
    assert trace["answer"]["spoken_summary"] == "Of these, Maple Toy Blocks is the cheapest at $19.00. Details are on screen."
    assert next(s for s in trace["steps"] if s["node"] == "critic")["output"]["grounded"] is True


def test_through_the_graph_when_every_product_is_left_out_there_is_no_sentence():
    products = products_for_graph(("g-4", "Expert Toy Kit", 8, 4.0), ("g-5", "Expert Toy Set", 9, 5.0))
    trace = graph_conversation(Model(good(("g-4", "x."))), products).ask("which toy is the cheapest for my 2 year old")
    assert "cheapest" not in trace["answer"]["text"] and trace["answer"]["comparison_table"] == []


def test_a_claim_word_in_the_title_never_reaches_the_spoken_cheapest_sentence():
    claimed = toy("c-12", "BPA-free Maple Blocks Set", price=5.0, features="BPA-free wooden blocks.")
    spoken = asked(CA, claimed).updates["draft_answer"]["spoken_summary"]
    assert "BPA" not in spoken and spoken.endswith("is the cheapest at $5.00. Details are on screen.")


# i. phrase lists: shipping and safety PHRASES are dropped, ordinary toy words stay (review of #98, lines 65, 40, 278, 269)
PIRATE = toy("p-1", "Harbor Pirate Playset", features="A pirate playset with two ships and six figures. A delivery truck with a working lift. A pretend bake sale set.", price=30.0)
FLAME = toy("f-1", "Flame Racer Toy Car", features="A red toy car with flame decals.", price=9.99)


@pytest.mark.parametrize("highlight", ["A pirate playset with two ships and six figures.", "A delivery truck with a working lift.", "A pretend bake sale set.",
                                       "Players take turns to deal the cards.", "A shipping container that opens on one side."])
def test_ordinary_toy_words_are_kept_in_a_highlight(highlight):
    product = toy("p-2", "Harbor Play Set", features=f"{highlight} Wooden pieces.", price=30.0)
    result = run(Model(good(("p-2", highlight))), product, PLAIN)
    assert highlight in line(result, "Harbor Play Set") and drops(result) == []


@pytest.mark.parametrize("highlight", ["Free shipping on this one.", "It ships free.", "It ships in two days.", "Ships tomorrow.", "Free delivery over a minimum.", "Two-day delivery.",
                                       "Fast delivery.", "Delivered to your door.", "Now on sale.", "20% off today.", "Comes with a discount.", "A limited time offer.",
                                       "A great deal today.", "Special promotion this week.", "Pre-order now."])
def test_a_shipping_or_promotion_phrase_is_still_dropped(highlight):
    assert run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN).updates["draft_answer"] == template(NONTOXIC, PLAIN)


def test_a_toy_word_in_the_spoken_summary_is_kept_but_a_shipping_phrase_is_not():
    model_words = "I found two options. My top pick is the Flame Racer Toy Car. Details are on screen."
    assert spoken_of(model_words, FLAME, PLAIN) == model_words                    # the model's own words are used, not the template's
    assert spoken_of("The Flame Racer Toy Car ships free. Details are on screen.", FLAME, PLAIN) == template(FLAME, PLAIN)["spoken_summary"]


@pytest.mark.parametrize("highlight", ["A wooden rattle made without BPA or lead, free of small parts and choking hazards.", "Made without BPA.", "Non-toxic paint.",
                                       "Free of small parts.", "A choking hazard warning applies.", "Flame retardant fabric.", "Lead free paint.", "Safe for toddlers.",
                                       "Phthalate free plastic."])
def test_a_safety_phrase_in_a_highlight_is_dropped_even_when_the_product_text_has_it(highlight):
    rattle = toy("r-1", "Wooden Rattle", features=f"A wooden rattle. {highlight}", price=8.0)
    result = run(Model(good(("r-1", highlight))), rattle, PLAIN)
    assert result.updates["draft_answer"] == template(rattle, PLAIN) and len(drops(result)) == 1


def test_a_safety_phrase_in_the_spoken_summary_is_still_replaced():
    assert spoken_of("The Maple Blocks Set has non-toxic paint.", A, B) == template(A, B)["spoken_summary"]
    assert spoken_of("The Maple Blocks Set is free of small parts.", A, B) == template(A, B)["spoken_summary"]


@pytest.mark.parametrize("highlight", ["Not in stock right now.", "Out of stock at the shop.", "Currently unavailable.", "Not available at the moment."])
def test_a_correct_out_of_stock_statement_is_kept_when_the_live_result_says_out_of_stock(highlight):
    result = run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN, **live_state("out_of_stock"))
    assert highlight in line(result, "Maple Blocks Set") and drops(result) == []


@pytest.mark.parametrize("availability", ["in_stock", "unknown", None])
def test_a_not_in_stock_statement_is_dropped_when_the_live_result_is_not_out_of_stock(availability):
    result = run(Model(good(("t-1", "Not in stock right now."))), NONTOXIC, PLAIN, **live_state(availability))
    assert result.updates["draft_answer"] == template(NONTOXIC, PLAIN, **live_state(availability))


def test_an_in_stock_statement_is_still_dropped_when_the_live_result_says_out_of_stock():
    for highlight in ("In stock now.", "Available today."):
        assert "stock" not in run(Model(good(("t-1", highlight))), NONTOXIC, PLAIN, **live_state("out_of_stock")).updates["draft_answer"]["text"].split("Maple Blocks Set:")[1].split("\n")[0]


# j. spoken-summary checks: a price next to its own product, counts and ages (review of #98, lines 210, 204, 394)
def spoken_note(result):
    return [n for n in notes_of(result) if "spoken summary" in n]


@pytest.mark.parametrize("spoken", ["My top pick is the Maple Blocks Set at $24.50.", "My top pick is the Maple Blocks Set at $30.00.",
                                    "My top pick is the Maple Blocks Set. It costs $19.99.", "I found options under $30.", "The Pine Puzzle Box is a pick at $19.99."])
def test_a_price_in_the_spoken_summary_must_be_the_price_of_the_row_named_in_the_same_sentence(spoken):
    assert spoken_of(spoken, A, B, constraints={"max_price": 30.0}) == template(A, B, constraints={"max_price": 30.0})["spoken_summary"]


@pytest.mark.parametrize("spoken", ["My top pick is the Maple Blocks Set at $19.99.", "The Pine Puzzle Box is $24.50, and the Maple Blocks Set is $19.99.",
                                    "I found two options. The Maple Blocks Set is a pick at $19.99. Details are on screen."])
def test_a_price_equal_to_the_price_of_the_row_named_in_the_same_sentence_is_kept(spoken):
    assert spoken_of(spoken, A, B, constraints={"max_price": 30.0}) == spoken


STACK = toy("s-1", "Stack Master Set", features="A set of 120 pieces for stacking. Measures 24 inches wide.", price=21.0)


@pytest.mark.parametrize("spoken", ["I found five options, including a 500-piece set that is a great pick for a nine-year-old.", "I found three options. Details are on screen.",
                                    "The Stack Master Set has fifty pieces.", "The Stack Master Set comes with 30 blocks."])
def test_a_count_or_number_in_the_spoken_summary_must_be_the_number_of_rows_or_in_a_shown_product_text(spoken):
    assert spoken_of(spoken, STACK, B) == template(STACK, B)["spoken_summary"]


@pytest.mark.parametrize("spoken", ["I found two options. Details are on screen.", "The Stack Master Set has 120 pieces.", "The Stack Master Set is 24 inches wide.",
                                    "I found 2 options, and the Stack Master Set is first."])
def test_a_count_equal_to_the_rows_or_stated_in_a_shown_product_text_is_kept(spoken):
    assert spoken_of(spoken, STACK, B) == spoken


@pytest.mark.parametrize("spoken", ["The Stack Master Set is a good pick for a nine year old.", "A pick for a nine-year-old.", "The Stack Master Set suits 9 year olds.",
                                    "The Stack Master Set is for ages seven and up.", "A set for a six month old.", "The Stack Master Set suits a two year old."])
def test_an_age_in_words_or_digits_in_the_spoken_summary_is_rejected(spoken):
    assert spoken_of(spoken, STACK, B) == template(STACK, B)["spoken_summary"]


def test_a_rejected_spoken_summary_adds_a_numbered_note_with_the_reason_after_the_highlight_notes():
    result = run(Model(good(("m-1", "Sturdy wooden blocks."), ("zzz-9", "Made up."), spoken="My top pick is the Maple Blocks Set at $24.50.")), A, B)
    notes = notes_of(result)
    assert [n.split(".")[0] for n in notes] == ["answerer_note: 1", "answerer_note: 2"]
    assert "zzz-9" in notes[0] and "spoken summary" in notes[1] and "$24.50" in notes[1] and "template" in notes[1]
    assert result.updates["draft_answer"]["spoken_summary"] == template(A, B)["spoken_summary"]


def test_a_used_spoken_summary_adds_no_note_and_the_reason_names_what_failed():
    assert spoken_note(run(Model(good(("m-1", "Sturdy wooden blocks."), spoken="I found two options. Details are on screen.")), A, B)) == []
    result = run(Model(good(("m-1", "Sturdy wooden blocks."), spoken="A pick for a nine year old.")), A, B)
    assert len(spoken_note(result)) == 1 and "age" in spoken_note(result)[0]
    result = run(Model(good(("m-1", "Sturdy wooden blocks."), spoken="I found nine options.")), A, B)
    assert "number" in spoken_note(result)[0] and "nine" in spoken_note(result)[0].lower() or "9" in spoken_note(result)[0]


def test_through_the_graph_a_spoken_note_reaches_the_trace_errors_without_a_repair_label():
    products = [{**toy("g-1", "Maple Blocks Toy"), "sub_category": "Building Toys"}, {**toy("g-2", "Pine Toy Box"), "sub_category": "Building Toys"}]
    reply = good(("g-1", "Wooden blocks."), spoken="I found nine options, a pick for a nine year old.")
    trace = graph_conversation(Model(reply), products).ask("a blocks toy for my 5 year old")
    assert any(e.startswith("answerer_note: 1.") and "spoken summary" in e for e in trace["errors"])
    assert "repaired" not in next(s for s in trace["steps"] if s["node"] == "answerer")["summary"]


# k. a failed model call is recorded in the contract format (review of #98, line 358; hard rules 6 and 7; contract #83 / #91)
import types  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

import jsonschema  # noqa: E402,F811
from referencing import Registry, Resource  # noqa: E402

_CONTRACTS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (_Path(__file__).resolve().parents[2] / "docs" / "contracts").glob("*.schema.json")}
_REGISTRY = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in _CONTRACTS.values()])
TRACE_SCHEMA_VALIDATOR = jsonschema.Draft202012Validator({"$ref": _CONTRACTS["trace.schema.json"]["$id"]}, registry=_REGISTRY)
CALL_VALIDATOR = jsonschema.Draft202012Validator(
    {"$ref": _CONTRACTS["trace.schema.json"]["$id"] + "#/properties/steps/items/properties/llm_calls/items"}, registry=_REGISTRY)


class NamedModel(Model):
    """A fake model that names its provider and the model it was asked for, as the real LLM classes do."""
    provider = "fake"
    settings = types.SimpleNamespace(model="fake-model-1")


def with_usage(error, usage):
    error.usage = usage
    return error


FAILURES = {
    "a 503": (LLMCallError("503 unavailable", status=503, attempts=4, last_status=None), "LLMCallError", 503, None, 4, False),
    "a 429": (LLMCallError("429 rate limit", status=429, attempts=2, last_status=None), "LLMCallError", 429, None, 2, False),
    "a deadline": (LLMCallError("the 45s deadline passed", status=None, attempts=2, last_status=503), "LLMCallError", None, 503, 2, False),
    "bad JSON": (StructuredOutputError("not valid JSON after one repair attempt"), "StructuredOutputError", None, None, 2, False),
    "bad JSON with usage": (with_usage(StructuredOutputError("not valid JSON"), Usage(120, 30, 0)), "StructuredOutputError", None, None, 2, True),
    "a timeout": (TimeoutError("timed out"), "TimeoutError", None, None, 1, False),
}


@pytest.mark.parametrize("name", FAILURES)
def test_a_failed_model_call_is_recorded_in_the_contract_format_with_the_prompt(name):
    error, error_type, http, last_http, attempts, has_usage = FAILURES[name]
    result = run(NamedModel(error), A, B)
    assert result.updates["draft_answer"] == template(A, B) and any("model failed" in e for e in result.errors)      # the template answer, as before
    assert result.prompt == {"file": "prompts/answerer_critic.md", "version": "0.4"} and len(result.llm_calls) == 1
    call = result.llm_calls[0]
    CALL_VALIDATOR.validate(call)
    assert call["outcome"] == "error" and call["error_type"] == error_type and call["http_status"] == http and call["last_http_status"] == last_http
    assert call["provider"] == "fake" and call["model_id"] == "fake-model-1" and call["attempts"] == attempts      # the REQUESTED model
    assert isinstance(call["latency_ms"], int) and call["latency_ms"] >= 0 and "finish_reason" not in call
    assert ("input_tokens" in call) == has_usage and (not has_usage or (call["input_tokens"], call["output_tokens"], call["thinking_tokens"]) == (120, 30, 0))
    assert ("output_tokens" in call) == has_usage and ("thinking_tokens" in call) == has_usage


@pytest.mark.parametrize("name", ["a 503", "a deadline", "bad JSON with usage"])
def test_through_the_graph_a_failed_answerer_call_gives_a_trace_that_satisfies_the_schema(name):
    products = [{**toy("g-1", "Maple Blocks Toy"), "sub_category": "Building Toys"}, {**toy("g-2", "Pine Toy Box"), "sub_category": "Building Toys"}]
    trace = graph_conversation(NamedModel(FAILURES[name][0]), products).ask("a blocks toy for my 5 year old")
    TRACE_SCHEMA_VALIDATOR.validate(trace)
    step = next(s for s in trace["steps"] if s["node"] == "answerer")
    assert step["prompt"] == {"file": "prompts/answerer_critic.md", "version": "0.4"}                # a step with a prompt has a call entry
    assert [c["outcome"] for c in step["llm_calls"]] == ["error"] and any("model failed" in e for e in trace["errors"])
    assert trace["answer"]["text"] and trace["answer"]["safety"]["blocked"] is False


def test_the_answerer_uses_the_failed_call_of_the_llm_layer_not_a_copy():
    from voice_aisle_agent.agent import llm
    assert answerer_model.failed_call is llm.failed_call      # one function builds every failed-call record (review of pull request 101, llm.py line 205)


def test_a_failure_while_building_the_request_is_not_reported_as_a_model_failure_and_makes_no_call_record():
    model = NamedModel(good(("m-1", "x.")))
    row = {"doc_id": "m-1", "title": "Maple Blocks Set", "brand": None, "price": 19.99, "price_per_piece": None, "source": "private"}
    outcome = ask_model_for_test({"constraints": {}}, [row], Dependencies(rag_search=None, web_search=None, llm=model))     # no user_text: the request cannot be built
    assert model.calls == [] and outcome.llm_calls == [] and outcome.prompt is None
    assert len(outcome.errors) == 1 and "model failed" not in outcome.errors[0] and "request" in outcome.errors[0] and "template" in outcome.errors[0]


class BrokenTraceResponse(LLMResponse):
    """A reply that came back from the provider but whose call entry cannot be built."""

    def to_trace(self):
        raise AttributeError("no usage on this reply")


def test_a_reply_whose_call_entry_cannot_be_built_is_used_and_is_not_recorded_as_a_failed_call():
    row = {"doc_id": "m-1", "title": "Maple Blocks Set", "brand": None, "price": 19.99, "price_per_piece": None, "source": "private"}
    st = {"constraints": {}, "user_text": "blocks for my 4 year old"}
    parsed = good(("m-1", "A sturdy set of blocks."))
    reply = dict(text=json.dumps(parsed), parsed=parsed, provider="fake", model_id="fake-model", usage=Usage(300, 40, 0), latency_ms=7, finish_reason="stop")
    normal = ask_model_for_test(st, [row], Dependencies(rag_search=None, web_search=None, llm=NamedModel(LLMResponse(**reply))))
    broken = ask_model_for_test(st, [row], Dependencies(rag_search=None, web_search=None, llm=NamedModel(BrokenTraceResponse(**reply))))
    assert normal.highlights == {"m-1": "A sturdy set of blocks."} and len(normal.llm_calls) == 1
    assert broken.highlights == normal.highlights and broken.spoken == normal.spoken                 # the valid reply is not thrown away
    assert broken.llm_calls == [] and broken.prompt is None                                          # no call entry, so no prompt either
    assert any("could not be recorded" in e for e in broken.errors) and not any("model failed" in e for e in broken.errors)


def ask_model_for_test(st, rows, deps):
    from voice_aisle_agent.agent.nodes.answerer_model import ask_model
    return ask_model(st, rows, deps)


# l. the cheapest name, colon titles and a missing doc_id (review of #98, answerer.py line 121, answerer_model.py line 310)
from voice_aisle_agent.agent.nodes.answerer import _cheapest, _spoken_name  # noqa: E402


def priced(title, price):
    return {"doc_id": title[:6], "title": title, "price": price}


def test_a_leading_bracket_group_is_skipped_in_the_spoken_name():
    assert _spoken_name("[Pack of 2] Stacking Cups") == "Stacking Cups"
    assert _spoken_name("(Set of 3) [Bonus] Wooden Rattle, soft grip") == "Wooden Rattle"


def test_a_name_that_is_empty_falls_back_to_the_row_position_not_to_the_first_product():
    assert _spoken_name("[Pack of 2]", 3) == "the third product"
    assert _spoken_name("Ages 3 and Up", 2) == "the second product"
    assert _spoken_name(None, 1) == "the first product" and _spoken_name("", 4) == "the 4th product"


def test_the_cheapest_sentence_names_the_row_that_is_cheapest_even_when_its_title_starts_with_a_bracket():
    rows = [priced("Alpha Stacking Cups for Toddlers", 9.99), priced("Beta Bath Toys Set", 7.5), priced("[Pack of 2] Stacking Cups", 5.99)]
    text, spoken = _cheapest(rows)
    assert text == "Of the products listed here, [Pack of 2] Stacking Cups is the cheapest at $5.99."
    assert spoken == "Of these, Stacking Cups is the cheapest at $5.99. Details are on screen."
    audience = [priced("Alpha Stacking Cups for Toddlers", 9.99), priced("Beta Bath Toys Set", 7.5), priced("[Pack of 2] Toddler Stacking Cups", 5.99)]
    assert _cheapest(audience)[1] == "Of these, the third product is the cheapest at $5.99. Details are on screen."      # audience wording is never spoken
    nameless = [priced("Alpha Stacking Cups for Toddlers", 9.99), priced("Beta Bath Toys Set", 7.5), priced("[Pack of 2]", 5.99)]
    assert _cheapest(nameless)[1] == "Of these, the third product is the cheapest at $5.99. Details are on screen."


def test_tied_rows_with_the_same_spoken_name_are_named_by_their_positions():
    rows = [priced("Alpha Cups", 9.99), priced("[Pack of 2] Cups", 5.99), priced("[Pack of 3] Cups", 5.99)]
    assert _cheapest(rows)[1] == "Of these, the second product and the third product are tied for the cheapest at $5.99. Details are on screen."
    distinct = [priced("Alpha Cups", 9.99), priced("Beta Bowls", 5.99), priced("Gamma Plates", 5.99)]
    assert _cheapest(distinct)[1] == "Of these, Beta Bowls and Gamma Plates are tied for the cheapest at $5.99. Details are on screen."


def test_a_title_with_a_colon_from_an_earlier_turn_can_be_named_again_when_it_is_shown_again():
    colon = toy("c-1", "LEGO Classic: Creative Bricks", price=15.0)
    history = [{"role": "assistant", "content": "Here are 1 option:\n- LEGO Classic: Creative Bricks: recommended age 4 years and up, $15.00."}]
    spoken = "I found two options. My top pick is the Maple Blocks Set, and LEGO Classic is another."
    assert spoken_of(spoken, A, colon, messages=history) == spoken
    unlisted = "I found one option. My top pick is the Maple Blocks Set, much like LEGO Classic."          # not shown this time: still unlisted
    assert spoken_of(unlisted, A, messages=history) == template(A)["spoken_summary"]


NO_ID = {"score": 0.1, "product": {"title": "No Id Toy", "features_text": "A toy without an id.", "price": 5.0}}


@pytest.mark.parametrize("llm", [None, Model(good(("m-1", "Sturdy wooden blocks."))), Model(RuntimeError("boom"))], ids=["no model", "model", "failing model"])
def test_a_retrieved_result_without_a_doc_id_never_raises_and_is_left_out_with_a_note(llm):
    st = state(A, B)
    st["private_results"].append(NO_ID)
    result = answerer(st, Dependencies(rag_search=None, web_search=None, llm=llm))
    assert "No Id Toy" not in result.updates["draft_answer"]["text"] and [r["doc_id"] for r in result.updates["draft_answer"]["comparison_table"]] == ["m-1", "m-2"]
    assert any(n.startswith("answerer_note: ") and "without a doc_id" in n for n in result.errors)


def test_a_result_without_a_doc_id_does_not_break_the_name_check_of_the_voice():
    from voice_aisle_agent.agent.nodes.answerer_model import ask_model
    st = state(A, B)
    st["private_results"].append(NO_ID)
    row = {"doc_id": "m-1", "title": "Maple Blocks Set", "brand": None, "price": 19.99, "price_per_piece": None, "source": "private"}
    outcome = ask_model(st, [row], Dependencies(rag_search=None, web_search=None, llm=Model(good(("m-1", "Sturdy wooden blocks.")))))
    assert outcome.highlights == {"m-1": "Sturdy wooden blocks."}


# ---- review of #98 (answerer_model.py:140): a left-out product that shares the brand ---------------------------------------
from voice_aisle_agent.agent.nodes.answerer_model import names_unlisted_product, spoken_problem  # noqa: E402

SHOWN_MD = [{"doc_id": "d1", "title": "Melissa & Doug Wooden Puzzle", "brand": "Melissa & Doug"}]
LEFT_OUT_MD = [{"doc_id": "d9", "title": "Melissa & Doug Pound-A-Peg Bench", "brand": "Melissa & Doug"}]


def test_a_summary_that_names_a_shown_product_is_not_rejected_because_a_left_out_product_shares_its_brand():
    assert not names_unlisted_product("My top pick is the Melissa & Doug wooden puzzle. Details are on screen.", SHOWN_MD, LEFT_OUT_MD)
    assert not names_unlisted_product("Melissa & Doug makes the top pick. Details are on screen.", SHOWN_MD, LEFT_OUT_MD)


def test_a_summary_that_names_the_left_out_product_by_its_own_words_is_still_rejected_even_with_a_shared_brand():
    assert names_unlisted_product("The Melissa & Doug Pound-A-Peg Bench is a good fit.", SHOWN_MD, LEFT_OUT_MD)
    assert names_unlisted_product("The pound a peg bench is a good fit.", SHOWN_MD, LEFT_OUT_MD)


def test_a_left_out_product_of_another_brand_is_still_rejected_when_named_by_brand_or_title():
    other = [{"doc_id": "d8", "title": "Hape Pound and Tap Bench", "brand": "Hape"}]
    assert names_unlisted_product("The Hape bench is a good fit.", SHOWN_MD, other)
    assert names_unlisted_product("My top pick is the Hape Pound and Tap Bench.", SHOWN_MD, other)
    assert not names_unlisted_product("My top pick is the Melissa & Doug wooden puzzle.", SHOWN_MD, other)


def test_a_valid_summary_passes_the_whole_spoken_check_when_a_same_brand_product_was_left_out():
    spoken = "I found one option. My top pick is the Melissa & Doug wooden puzzle. Details are on screen."
    assert spoken_problem(spoken, [{**SHOWN_MD[0], "price": 12.0, "price_per_piece": None}], {}, LEFT_OUT_MD) is None


# ---- review of #98 (answerer_model.py:142): a left-out product named by the shared brand plus one word --------------------
SHOWN_PUZZLE = [{"doc_id": "d1", "title": "Melissa & Doug Wooden Puzzle - Farm Animals", "brand": "Melissa & Doug"}]
LEFT_OUT_TRAIN = [{"doc_id": "d2", "title": "Melissa & Doug Wooden Train Set with 3 Cars", "brand": "Melissa & Doug"}]
BRAND_PLUS_WORD_CASES = [
    ("There is also the Melissa & Doug train set.", True),                  # the brand and "train", a word only the left-out product has
    ("My top pick is the Melissa & Doug wooden puzzle.", False),
    ("Melissa & Doug makes the top pick.", False),
    ("There is also a wooden train set.", True),                            # the same product by its own words, with no brand
    ("There is also a Melissa & Doug set.", False),                         # the brand and only words a shown row or the stop list has
    ("My top pick is the wooden puzzle with farm animals.", False),
]


@pytest.mark.parametrize("spoken,rejected", BRAND_PLUS_WORD_CASES)
def test_a_spoken_summary_that_names_a_left_out_product_by_the_shared_brand_plus_one_of_its_words_is_rejected(spoken, rejected):
    assert names_unlisted_product(spoken, SHOWN_PUZZLE, LEFT_OUT_TRAIN) is rejected


def test_the_brand_plus_word_rule_needs_the_whole_brand_and_a_word_no_shown_row_has():
    assert not names_unlisted_product("There is also the Melissa train set.", SHOWN_PUZZLE, LEFT_OUT_TRAIN)            # half the brand
    assert not names_unlisted_product("A Doug set is also fine.", SHOWN_PUZZLE, LEFT_OUT_TRAIN)                       # the other half, and no own word
    assert not names_unlisted_product("The Melissa & Doug wooden puzzle with farm animals is a good fit.", SHOWN_PUZZLE, LEFT_OUT_TRAIN)
