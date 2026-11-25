"""The answerer with a model (issue B6): the model writes only a highlight per product and a spoken summary.

Code builds the lines, rows, prices, ages, cautions and citations from the retrieved products, so the model cannot add a product, a
price or a citation. Any failure of the model falls back to the template answer. No network, no keys: the fake model returns real
LLMResponse objects and raises the real exceptions of llm.py. Run one group alone with: pytest tests/unit/test_answerer_model.py -k fallback
"""
import json

import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch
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
    assert result.prompt == {"file": "prompts/answerer_critic.md", "version": "0.1"}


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
def test_fallback_a_model_that_raises_gives_the_template_with_an_errors_line_and_no_prompt(error):
    result = run(Model(error), A, B)
    assert result.updates["draft_answer"] == template(A, B)
    assert result.llm_calls == [] and result.prompt is None                          # rule 7: no prompt without a call record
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
    assert len(result.errors) == 1 and result.errors[0].startswith("answerer: model reply unusable") and result.errors[0].endswith("used the template")
    assert len(result.llm_calls) == 1 and result.prompt == {"file": "prompts/answerer_critic.md", "version": "0.1"}   # a reply came back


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


def test_a_spoken_dollar_amount_that_equals_a_table_price_or_the_budget_is_kept():
    assert "$19.99" in spoken_for("The top pick is $19.99.", A, B)
    assert "$24.50" in spoken_for("The other one is $24.50.", A, B)
    assert "$30" in spoken_for("Both are under $30.", A, B, constraints={"max_price": 30})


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
    assert prompt.file == "prompts/answerer_critic.md" and prompt.version == "0.1"
    system = prompt.system
    for rule in ("ONE JSON object", "spoken_summary", "items", "doc_id", "highlight", "at most 40 words", "Use only the products you are given",
                 "Never add a product", "Never write a price", "stock, delivery, or availability", "Never write a safety claim", "Never name another product"):
        assert rule in system, rule


def test_the_readme_has_one_row_for_the_prompt_mapped_to_the_answerer_node():
    rows = [l for l in PROMPTS_README.read_text(encoding="utf-8").splitlines() if l.startswith("| `answerer_critic.md`")]
    assert len(rows) == 1 and "0.1" in rows[0] and "answerer node" in rows[0] and "B6" in rows[0]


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
