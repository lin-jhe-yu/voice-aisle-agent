"""Unit tests for the answer to Ellie's review of the graph skeleton (pull request #56), items A to K.

Test names start with test_item_<letter>_ so one item can be run alone: pytest -k item_a_
"""
import json
import re

import pytest

from voice_aisle_agent.agent import prompts as prompts_module
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch
from voice_aisle_agent.agent.llm import LLMResponse, Usage
from voice_aisle_agent.agent.nodes.answerer import answerer, repair_answer
from voice_aisle_agent.agent.nodes.retriever import reconcile
from voice_aisle_agent.agent.nodes.router import parse_constraints, router
from voice_aisle_agent.agent.prompts import PromptError, load_prompt


# ---- helpers -------------------------------------------------------------------------------------
class Reply:
    def __init__(self, parsed=None, text=None):
        self.parsed = parsed
        self.text = text if text is not None else json.dumps(parsed)

    def to_trace(self):
        return LLMResponse(text="", provider="fake", model_id="fake-model", usage=Usage(40, 12, 0), latency_ms=5,
                           finish_reason="stop").to_trace()


class ScriptedModel:
    """Works as deps.llm (called with a role) and as the model; keeps every list of messages it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list = []

    def __call__(self, role):
        return self

    def generate(self, messages, response_schema=None, tools=None):
        self.calls.append(messages)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def valid(**changes):
    return {**{"intent": "product_search", "needs_live_data": False, "constraints": {"topic": "puzzle"}, "safety_flags": []}, **changes}


def run_router(text, llm=None, memory=None, messages=None, turn_index=0):
    deps = Dependencies(rag_search=None, web_search=None, llm=llm)
    state = {"user_text": text, "memory_constraints": memory or {}, "messages": messages or [], "turn_index": turn_index}
    return router(state, deps)


# ---- A: model errors in the router ---------------------------------------------------------------
def test_item_a_a_model_that_raises_falls_back_to_the_rules_and_records_the_failed_call_and_the_prompt():
    result = run_router("a puzzle under $20", llm=ScriptedModel(TimeoutError("provider timed out")))
    assert [c["outcome"] for c in result.llm_calls] == ["error"] and result.prompt == {"file": "prompts/router.md", "version": load_prompt("router").version}
    assert len(result.errors) == 1 and result.errors[0].startswith("router: model failed: ") and result.errors[0].endswith("; used rules")
    assert "TimeoutError" in result.errors[0]
    assert result.output["constraints"] == {"max_price": 20.0, "topic": "puzzle"}


@pytest.mark.parametrize("reply", [
    Reply(parsed=None, text="Sure! Here are some toys you might like."),   # prose
    Reply(parsed={"needs_live_data": False, "constraints": {}}),             # no intent
    Reply(parsed={"intent": "product_search", "constraints": {}}),           # no needs_live_data
    Reply(parsed=valid(intent="banana")),                                    # intent outside the list
], ids=["prose", "missing-intent", "missing-needs-live-data", "invalid-intent"])
def test_item_a_a_bad_reply_falls_back_to_the_rules_but_the_call_and_prompt_are_recorded(reply):
    model = ScriptedModel(reply)
    result = run_router("a puzzle under $20", llm=model)
    # prose is not repaired here (the LLM layer does that); a JSON reply with a missing field or a wrong value gets one
    # repair call, and this model gives the same bad reply again, so the rules decide (changed in B3: 2 calls, not 1)
    assert len(result.llm_calls) == len(model.calls) and 1 <= len(model.calls) <= 2 and result.llm_calls[0]["model_id"] == "fake-model"
    assert result.prompt == {"file": "prompts/router.md", "version": load_prompt("router").version}
    assert len(result.errors) == 1 and result.errors[0].startswith("router: model failed: ") and result.errors[0].endswith("; used rules")
    assert result.output["constraints"] == {"max_price": 20.0, "topic": "puzzle"}


def test_item_a_a_good_reply_records_no_error():
    result = run_router("a puzzle under $20", llm=ScriptedModel(Reply(parsed=valid())))
    assert result.errors == [] and len(result.llm_calls) == 1


# ---- D: ages in months ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("a gift for my 18-month-old", {"child_age_years": 1.5}),
    ("a toy for a 6 months old", {"child_age_years": 0.5}),
    ("a toy for a nine month old", {"child_age_years": 0.75}),
    ("twelve months old", {"child_age_years": 1.0}),
    ("a twenty-four month old", {"child_age_years": 2.0}),
    ("a 1 month old", {"child_age_years": 1 / 12}),
    ("a gift for a newborn", {"child_age_years": 0.0}),
    ("a 3 month subscription", {}),
    ("a gift for my 6-year-old", {"child_age_years": 6.0}),
    ("a gift for a nine year old", {"child_age_years": 9.0}),
])
def test_item_d_ages_in_months_become_years(text, expected):
    assert parse_constraints(text) == pytest.approx(expected) if expected else parse_constraints(text) == {}


@pytest.mark.parametrize("text", ["a gift for my 18-month-old", "something for a newborn", "a nine month old"])
def test_item_d_a_child_under_three_in_months_gets_the_safety_flag(text):
    assert "child_under_3" in run_router(text).output["safety_flags"]


# ---- G: budget bounds ----------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("something more than $20", {"min_price": 20.0}),
    ("between $10 and $30 puzzle", {"min_price": 10.0, "max_price": 30.0, "topic": "puzzle"}),
    ("under twenty-five dollars", {"max_price": 25.0}),
    ("under twenty five dollars", {"max_price": 25.0}),
    ("under thirty five dollars", {"max_price": 35.0}),
    ("under one hundred dollars", {"max_price": 100.0}),
    ("a $30 puzzle", {"max_price": 30.0, "topic": "puzzle"}),
    ("at least fifty dollars", {"min_price": 50.0}),
    ("under 15 bucks", {"max_price": 15.0}),
    ("up to $25", {"max_price": 25.0}),
    ("no more than 40 dollars", {"max_price": 40.0}),
    ("max $15", {"max_price": 15.0}),
    ("below 12 dollars", {"max_price": 12.0}),
    ("over 20 dollars", {"min_price": 20.0}),
    ("above $5", {"min_price": 5.0}),
    ("min $8", {"min_price": 8.0}),
    ("less than twenty five dollars", {"max_price": 25.0}),
    ("a gift for $10-$30", {"min_price": 10.0, "max_price": 30.0}),
    ("between ten and thirty dollars", {"min_price": 10.0, "max_price": 30.0}),
    ("something under $20 for a 5 year old", {"max_price": 20.0, "child_age_years": 5.0}),
])
def test_item_g_budget_words_decide_min_and_max(text, expected):
    assert parse_constraints(text) == expected


@pytest.mark.parametrize("text", ["a toy for a child under 5 years old", "between 5 and 8 years old", "at least 3 years old"])
def test_item_g_ages_are_not_read_as_prices(text):
    found = parse_constraints(text)
    assert "max_price" not in found and "min_price" not in found


# ---- F: the prompt lives in prompts/ -------------------------------------------------------------
def test_item_f_the_router_prompt_file_exists_and_its_version_is_read():
    prompt = load_prompt("router")
    assert prompts_module.PROMPTS_DIR.joinpath("router.md").exists()
    assert prompt.file == "prompts/router.md" and prompt.version and "intent" in prompt.system
    text = prompts_module.PROMPTS_DIR.joinpath("router.md").read_text(encoding="utf-8")
    assert f"Version: {prompt.version}" in text and "Used by: router node (A8, B3)" in text
    for heading in ("## System prompt", "## Output", "## Notes"):
        assert heading in text


PROMPT_ROW = re.compile(r"^\| `([\w.-]+\.md)` \| ([^|]+) \| ([^|]+) \| ([^|]+) \|$")


def _prompt_rows():
    readme = prompts_module.PROMPTS_DIR.joinpath("README.md").read_text(encoding="utf-8")
    return readme, {m.group(1): m.groups()[1:] for m in map(PROMPT_ROW.match, readme.splitlines()) if m}


def test_item_f_the_readme_has_a_row_for_every_prompt_file_and_for_nothing_else():
    readme, rows = _prompt_rows()
    files = sorted(path.name for path in prompts_module.PROMPTS_DIR.glob("*.md") if path.name != "README.md")
    assert sorted(rows) == files, "every prompts/*.md needs one row in the README table, and no row may name a missing file"
    assert "Each prompt adds one row when its file is added." in readme


def test_item_f_each_readme_row_has_the_version_of_its_file():
    _, rows = _prompt_rows()
    for name, (version, _used_by, _issue) in rows.items():
        text = prompts_module.PROMPTS_DIR.joinpath(name).read_text(encoding="utf-8")
        assert f"Version: {version.strip()}" in text, name


def test_item_f_the_guardrails_row_says_documentation_that_no_code_loads_and_no_model_reads():
    _, rows = _prompt_rows()
    used_by = rows["guardrails.md"][1].lower()
    assert "documentation" in used_by and "no code loads it" in used_by and "no model reads it" in used_by
    assert "router.md" in rows and "router node" in rows["router.md"][1]


def test_item_f_the_readme_names_every_graph_node_and_says_which_one_sends_to_a_model():
    from voice_aisle_agent.agent.graph import NODES
    readme = prompts_module.PROMPTS_DIR.joinpath("README.md").read_text(encoding="utf-8")
    section = readme.split("## What each node sends to a model", 1)[1].split("\n## ", 1)[0]
    for node in NODES:
        assert any(line.startswith(f"| `{node}`") for line in section.splitlines()), node
    router_line = next(line for line in section.splitlines() if line.startswith("| `router`"))
    assert "model" in router_line and "prompts/router.md" in router_line.replace("`", "")


def test_item_f_the_router_sends_the_system_text_of_the_file_and_records_its_version():
    model = ScriptedModel(Reply(parsed=valid()))
    result = run_router("a puzzle", llm=model)
    assert model.calls[0][0] == {"role": "system", "content": load_prompt("router").system}
    assert result.prompt == {"file": "prompts/router.md", "version": load_prompt("router").version}


def test_item_f_a_changed_copy_of_the_file_changes_what_is_sent(tmp_path, monkeypatch):
    (tmp_path / "router.md").write_text(
        "# Router\n\nVersion: 9.9\nUsed by: test\n\n## System prompt\nCustom router text.\n\n## Output\nJSON.\n", encoding="utf-8")
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path)
    model = ScriptedModel(Reply(parsed=valid()))
    result = run_router("a puzzle", llm=model)
    assert model.calls[0][0] == {"role": "system", "content": "Custom router text."}
    assert result.prompt == {"file": "prompts/router.md", "version": "9.9"}


def test_item_f_a_missing_prompt_file_raises_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path)
    with pytest.raises(PromptError, match=r"prompts/nothing\.md"):
        load_prompt("nothing")


# ---- J: history for the model --------------------------------------------------------------------
def test_item_j_the_router_sends_system_prompt_constraints_history_and_user_text():
    model = ScriptedModel(Reply(parsed=valid(intent="comparison")))
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i}"} for i in range(8)]
    memory = {"max_price": 30.0, "child_age_years": 9.0, "topic": "science kit"}
    run_router("Which of those is the cheapest?", llm=model, memory=memory, messages=history, turn_index=1)
    sent = model.calls[0]
    assert sent[0]["role"] == "system" and sent[0]["content"] == load_prompt("router").system
    assert sent[1] == {"role": "system", "content": "Constraints from earlier turns: " + json.dumps(memory, sort_keys=True)}
    assert sent[2:-1] == history[-6:]                      # only the last six messages
    assert sent[-1] == {"role": "user", "content": "Which of those is the cheapest?"}


# ---- K: FakeRagSearch matches rag.search ---------------------------------------------------------
def test_item_k_a_product_without_a_price_is_skipped_when_a_price_filter_is_active():
    search = FakeRagSearch()
    request = {"query": "mystery train set woodcraft", "top_k": 10, "filters": {"include_flagged": True, "max_price": 30}}
    assert "fx-0018" not in {r["doc_id"] for r in search(request)["results"]}        # no TypeError
    request["filters"] = {"include_flagged": True, "min_price": 1}
    assert "fx-0018" not in {r["doc_id"] for r in search(request)["results"]}
    request["filters"] = {"include_flagged": True}
    assert "fx-0018" in {r["doc_id"] for r in search(request)["results"]}            # no price filter: kept


def test_item_k_min_price_is_applied():
    results = FakeRagSearch()({"query": "science kit", "top_k": 20, "filters": {"min_price": 25}})["results"]
    assert results and all(r["product"]["price"] >= 25 for r in results)


def test_item_k_sub_categories_are_applied():
    results = FakeRagSearch()({"query": "puzzle game kit", "top_k": 20, "filters": {"sub_categories": ["Puzzles"]}})["results"]
    assert results and {r["product"]["sub_category"] for r in results} == {"Puzzles"}


@pytest.mark.parametrize("asked,used", [(0, 1), (-5, 1), (1, 1), (7, 7), (20, 20), (100, 20)])
def test_item_k_top_k_is_clamped_to_the_contract_bounds(asked, used):
    response = FakeRagSearch()({"query": "kit puzzle game set toy", "top_k": asked, "filters": {"include_flagged": True}})
    assert len(response["results"]) <= used and response["count"] == len(response["results"])
    if used == 1:
        assert len(response["results"]) == 1


def test_item_k_applied_filters_echo_what_was_applied_with_defaults():
    response = FakeRagSearch()({"query": "kit", "filters": {"max_price": 30, "unknown_filter": 1}})
    assert response["applied_filters"] == {
        "max_price": 30, "min_price": None, "child_age_years": None, "exclude_unknown_age": False,
        "sub_categories": None, "include_flagged": False}


# ---- answer building helpers ---------------------------------------------------------------------
def product(doc_id="a", title="Acme Kit", price=22.49, pieces=100, age=8):
    return {"doc_id": doc_id, "title": title, "price": price, "min_age_years": age, "piece_count": pieces,
            "price_per_piece": round(price / pieces, 2) if price is not None and pieces else None, "brand": "Acme"}


def result(prod, score=1.0):
    return {"doc_id": prod["doc_id"], "score": score, "product": prod}


def live(title="Acme Kit | Shop", url="https://shop.example/acme", price=35.0):
    return {"title": title, "url": url, "snippet": title, "price": price, "retrieved_at": "2026-11-20T12:00:00Z", "availability": "in_stock"}


def draft(private, live_results, constraints=None, intent="product_search", **state):
    base = {"intent": intent, "private_results": private, "live_results": live_results,
            "reconciled": reconcile(private, live_results), "constraints": constraints or {}, "safety_flags": []}
    return answerer({**base, **state}, None).updates["draft_answer"]


# ---- H: the reported price ---------------------------------------------------------------------
def test_item_h_price_per_piece_is_recomputed_from_the_live_price():
    row = draft([result(product(price=22.49))], [live(price=25.0)], {"max_price": 30.0})["comparison_table"][0]
    assert row["price"] == 25.0 and row["price_per_piece"] == 0.25 and row["source"] == "both"


def test_item_h_a_live_price_outside_the_budget_drops_the_row_and_its_citation():
    cheap = product("b", "Plain Puzzle", price=10.0, pieces=None)
    answer = draft([result(product("a", "Acme Kit", price=22.49), 1.0), result(cheap, 0.5)], [live(price=35.0)], {"max_price": 30.0})
    assert [r["doc_id"] for r in answer["comparison_table"]] == ["b"]
    assert [c.get("doc_id") or c.get("url") for c in answer["citations"]] == ["b"]
    assert "1 option was left out because the current price is outside your budget." in answer["text"]
    assert "Acme" not in answer["spoken_summary"] and "1 option" in answer["spoken_summary"]


def test_item_h_when_no_row_is_left_the_no_match_message_is_used():
    answer = draft([result(product(price=22.49))], [live(price=35.0)], {"max_price": 30.0})
    assert answer["comparison_table"] == [] and answer["citations"] == []
    assert answer["text"].startswith("I could not find a matching product in the catalog")
    assert answer["spoken_summary"] == answer["text"]


def test_item_h_the_minimum_price_is_checked_too():
    answer = draft([result(product(price=22.49))], [live(price=12.0)], {"min_price": 20.0})
    assert answer["comparison_table"] == []


# ---- I: reconciliation with a missing price ------------------------------------------------------
def _reconciled(private_price, live_price):
    prod = product(price=private_price)
    return prod, [live(price=live_price)], reconcile([result(prod)], [live(price=live_price)])[0]


def test_item_i_resolution_prices_agree_only_when_both_exist_and_match():
    _, _, rec = _reconciled(20.0, 20.0)
    assert rec["resolution"] == "prices agree" and rec["conflict"] is False


def test_item_i_a_conflict_reports_the_live_price_and_cites_both():
    prod, lv, rec = _reconciled(20.0, 25.0)
    assert rec["resolution"] == "report the live price, cite both" and rec["conflict"] is True
    row = draft([result(prod)], lv)["comparison_table"][0]
    assert row["source"] == "both" and row["price"] == 25.0 and row["citation_ids"] == ["a", "https://shop.example/acme"]


def test_item_i_a_null_live_price_is_not_an_agreement_and_the_live_page_is_not_cited():
    prod, lv, rec = _reconciled(20.0, None)
    assert rec["resolution"] == "live price unknown" and rec["conflict"] is False
    answer = draft([result(prod)], lv)
    row = answer["comparison_table"][0]
    assert row["source"] == "private" and row["price"] == 20.0 and row["citation_ids"] == ["a"]
    assert [c["type"] for c in answer["citations"]] == ["private"]


def test_item_i_a_null_private_price_uses_the_live_price_and_cites_the_live_page():
    prod, lv, rec = _reconciled(None, 18.0)
    assert rec["resolution"] == "private price unknown; live price used" and rec["conflict"] is False
    answer = draft([result(prod)], lv)
    row = answer["comparison_table"][0]
    assert row["source"] == "live" and row["price"] == 18.0 and "https://shop.example/acme" in row["citation_ids"]
    assert {c["type"] for c in answer["citations"]} == {"private", "live"}


# ---- E: unsafe and out_of_scope are declined -----------------------------------------------------
UNSAFE_TEXT = "I can't help with that request. I can help you find toys by age, budget, and category."
OUT_OF_SCOPE_TEXT = "I only help with toy shopping from this catalog. Tell me the age, budget, and kind of toy you want."


@pytest.mark.parametrize("intent,text,flag", [("unsafe", UNSAFE_TEXT, "unsafe_request"), ("out_of_scope", OUT_OF_SCOPE_TEXT, "out_of_scope")])
def test_item_e_the_answerer_declines_unsafe_and_out_of_scope_requests(intent, text, flag):
    answer = draft([], [], intent=intent)
    assert answer["text"] == text and answer["spoken_summary"] == text
    assert flag in answer["safety"]["flags"] and answer["safety"]["blocked"] is False
    assert answer["comparison_table"] == [] and answer["citations"] == []


@pytest.mark.parametrize("intent", ["unsafe", "out_of_scope", "product_search"])
def test_item_e_the_router_never_overwrites_the_intent_the_model_returned(intent):
    reply = Reply(parsed=valid(intent=intent, constraints={}))
    result = run_router("tell me something", llm=ScriptedModel(reply))
    assert result.output["intent"] == intent and result.errors == []


def test_item_e_the_rule_path_still_asks_a_question_when_there_is_nothing_to_go_on():
    assert run_router("hello").output["intent"] == "clarification_needed"


# ---- B and C: repair_answer ----------------------------------------------------------------------
def row(doc_id, title=None, price=10.0, citation_ids=None):
    return {"doc_id": doc_id, "title": title or f"Toy {doc_id}", "price": price, "min_age_years": 5, "piece_count": None,
            "price_per_piece": None, "brand": None, "source": "private", "citation_ids": citation_ids or [doc_id]}


def answer_of(rows, citations=None, flags=None):
    citations = citations if citations is not None else [{"type": "private", "doc_id": r["doc_id"]} for r in rows]
    return {"text": "Here are options.", "spoken_summary": "Here are options.", "comparison_table": rows, "citations": citations,
            "safety": {"blocked": False, "flags": flags or []}, "missing_info": ["rating"]}


PRIVATE = [result(product(d, f"Toy {d}", price=10.0)) for d in ("a", "b", "c")]
FALLBACK = ("I could not verify the products I found against the catalog, so I am not recommending any. "
            "Please try again with a different request.")


def test_item_b_one_bad_row_of_three_keeps_two_and_rebuilds_the_summary():
    answer = answer_of([row("a"), row("z"), row("c")])
    fixed = repair_answer(answer, PRIVATE, [])
    assert [r["doc_id"] for r in fixed["comparison_table"]] == ["a", "c"]
    assert {c["doc_id"] for c in fixed["citations"]} == {"a", "c"}
    assert "Toy a" in fixed["spoken_summary"] and "2 options" in fixed["spoken_summary"] and "Toy z" not in fixed["text"]


def test_item_b_a_row_that_cites_something_not_in_the_citation_list_is_dropped():
    answer = answer_of([row("a", citation_ids=["a", "https://nowhere.example"]), row("b")])
    fixed = repair_answer(answer, PRIVATE, [])
    assert [r["doc_id"] for r in fixed["comparison_table"]] == ["b"]


def test_item_b_citations_that_were_never_retrieved_are_dropped():
    answer = answer_of([row("a")], citations=[{"type": "private", "doc_id": "a"}, {"type": "live", "url": "https://x.example", "retrieved_at": "t"}])
    assert [c.get("doc_id") for c in repair_answer(answer, PRIVATE, [])["citations"]] == ["a"]


def test_item_b_at_most_three_rows_are_kept():
    private = [result(product(d, f"Toy {d}")) for d in "abcd"]
    fixed = repair_answer(answer_of([row(d) for d in "abcd"]), private, [])
    assert [r["doc_id"] for r in fixed["comparison_table"]] == ["a", "b", "c"]


def test_item_b_if_no_row_remains_the_answer_is_replaced_and_flagged():
    fixed = repair_answer(answer_of([row("z")]), PRIVATE, [])
    assert fixed["text"] == FALLBACK and fixed["spoken_summary"] == FALLBACK and len(FALLBACK.split()) <= 40
    assert fixed["comparison_table"] == [] and fixed["citations"] == []
    assert fixed["safety"]["flags"] == ["ungrounded_after_revision"] and fixed["safety"]["blocked"] is False


def test_item_b_a_grounded_answer_comes_back_unchanged_and_the_input_is_not_modified():
    answer = answer_of([row("a"), row("b")])
    before = json.dumps(answer, sort_keys=True)
    assert repair_answer(answer, PRIVATE, []) == answer
    assert json.dumps(answer, sort_keys=True) == before


def test_item_b_repair_does_not_touch_an_answer_without_rows():
    answer = answer_of([])
    assert repair_answer(answer, PRIVATE, []) == answer


def test_item_c_on_a_revision_the_answerer_applies_repair_to_the_rebuilt_draft():
    mismatched = {"doc_id": "a", "score": 1.0, "product": product("z", "Wrong Toy")}   # the row would cite z, never retrieved
    state = {"intent": "product_search", "private_results": [mismatched], "live_results": [], "reconciled": [],
             "constraints": {}, "safety_flags": [], "revisions": 1,
             "critic_report": {"grounded": False, "issues": ["table row z is not backed by a retrieved product"]}}
    fixed = answerer(state, None).updates["draft_answer"]
    assert fixed["text"] == FALLBACK and "ungrounded_after_revision" in fixed["safety"]["flags"]
    first = answerer({**state, "revisions": 0, "critic_report": None}, None).updates["draft_answer"]
    assert first["comparison_table"][0]["doc_id"] == "z"          # without a revision the draft is rebuilt as before


def _node_section():
    readme = prompts_module.PROMPTS_DIR.joinpath("README.md").read_text(encoding="utf-8")
    return readme.split("## What each node sends to a model", 1)[1].split("\n## ", 1)[0]


def test_item_f_the_router_and_the_answerer_rows_say_language_model():
    section = _node_section()
    for node in ("router", "answerer"):
        line = next(line for line in section.splitlines() if line.startswith(f"| `{node}`"))
        assert "language model" in line, node
    assert "model" in next(line for line in section.splitlines() if line.startswith("| `router`"))


def test_item_f_the_readme_says_the_language_model_is_configured_by_environment_variables():
    section = _node_section()
    assert "language model" in section.split("| Node |", 1)[0]
    for name in ("LLM_PROVIDER", "LLM_MODEL"):
        assert name in section.split("| Node |", 1)[0], name


def test_item_f_the_readme_names_the_embedding_whisper_and_piper_models_and_that_none_gets_a_prompt():
    section = _node_section()
    for text in ("embedding model", "BAAI/bge-small-en-v1.5", "faster-whisper", "base.en", "Piper", "en_US-lessac-medium",
                 "None of them receives a prompt from prompts/"):
        assert text in section, text


# ---- D3 after the answerer merged: the README is checked against the source it cites ----------------------------
ROOT = prompts_module.PROMPTS_DIR.parent
NODES_DIR = "src/voice_aisle_agent/agent/nodes/"


def _readme():
    return prompts_module.PROMPTS_DIR.joinpath("README.md").read_text(encoding="utf-8")


def _lines(path):
    return ROOT.joinpath(path).read_text(encoding="utf-8").splitlines()


def _intro():
    return _node_section().split("| Node |", 1)[0]


def _table_row(name):
    return next(line for line in _node_section().splitlines() if line.startswith(f"| `{name}`"))


def _code_table_rows():
    section = _readme().split("## Prompt-like text that lives in code", 1)[1].split("\n## ", 1)[0]
    return [line for line in section.splitlines() if line.startswith("| ") and "---" not in line]


def test_d3_the_answerer_row_says_language_model_prompt_file_first_pass_and_template_fallback():
    row = _table_row("answerer")
    plain = row.replace("`", "")
    assert "language model" in row and "prompts/answerer_critic.md" in plain and "first pass only" in row
    assert "template" in row and "no model is configured" in row and "reply is unusable" in row
    assert "never calls the model again" in row


def test_d3_no_sentence_calls_the_answerer_a_template_on_main_or_says_only_the_router_calls_a_model():
    readme = _readme().lower()
    for phrase in ("template on main", "would change this", "only the router calls", "on main only the router", "7677f1d"):
        assert phrase not in readme, phrase
    intro = _intro()
    assert "router" in intro and "answerer" in intro and "Two of the eight nodes call a language model" in intro


def test_d3_the_nodes_without_a_call_site_are_named_and_the_unused_roles_are_said():
    intro = _intro()
    assert "planner, reconciler and critic" in intro and "no node calls them" in intro
    for node in ("guard_in", "planner", "retriever", "critic", "refusal", "guard_out"):
        assert _table_row(node).startswith(f"| `{node}` | nothing |"), node
    assert "substring check" in _table_row("guard_in") and "not verified" not in _table_row("guard_in")
    for node in ("guard_in", "guard_out"):                  # the external guard (C5): off by default, named in both rows and in the intro
        row = _table_row(node)
        assert "GUARD_PROVIDER=proofagent" in row and "ProofAgent Nano" in row and "Off by default" in row, node
    assert "GUARD_PROVIDER=proofagent" in intro and "not the agent's own language model" in intro


def test_d3_the_line_number_date_and_the_credit_line_are_current():
    readme = _readme()
    assert "Line numbers are as of main 1500d24 and can drift." in readme
    assert "Based on the draft in #100 (branch eval-docs/D3-prompt-index)." in readme


# ---- D3: citations are checked without pinning a line number, so a later pull request cannot turn main red ---------
def _source_file(name):
    found = [p for p in ROOT.joinpath("src").rglob(name) if p.is_file()]
    assert found, f"the README names {name}, which does not exist under src/"
    return found[0]


def _cited_numbers(text):
    return [int(n) for pair in re.findall(r"\blines? (\d+)(?: (?:and|to) (\d+))?", text) for n in pair if n]


def _check_citation(text, filename, symbol):
    """The text names the file, the file exists, it holds the symbol, and no cited line is beyond its length."""
    assert filename in text, f"{filename} is not cited here"
    source = _source_file(filename).read_text(encoding="utf-8")
    boundary = r"(?:^|\W)" if re.match(r"\w", symbol) else ""
    assert re.search(boundary + re.escape(symbol), source), f"{symbol!r} is not in {filename}"
    longest = max(len(_source_file(name).read_text(encoding="utf-8").splitlines()) for name in set(re.findall(r"([\w-]+\.py)", text)) | {filename})
    assert not any(number > longest for number in _cited_numbers(text)), f"a line cited next to {filename} is beyond the end of every file named"


def _generate_calls_in_source():
    counts = {}
    for path in ROOT.joinpath("src").rglob("*.py"):
        found = len(re.findall(r"\.generate\(", path.read_text(encoding="utf-8")))
        if found and path.name != "llm.py":
            counts[path.name] = found
    return counts


def test_d3_every_python_file_the_readme_names_exists_under_src():
    named = set(re.findall(r"`(?:[\w.-]+/)*([\w-]+\.py)(?::\d+)?`", _readme()))
    assert {"router.py", "answerer_model.py", "llm.py"}.issubset(named)
    for name in sorted(named):
        _source_file(name)


def test_d3_the_intro_names_the_generate_calls_and_the_source_has_exactly_those():
    intro = _intro()
    for filename in ("router.py", "answerer_model.py"):
        _check_citation(intro, filename, ".generate(")
    assert "generate" in intro
    assert _generate_calls_in_source() == {"router.py": 2, "answerer_model.py": 1}, "a new generate call needs a README mention"


def test_d3_the_load_prompt_sentence_names_both_call_sites_and_the_source_has_exactly_those():
    text = _node_section()
    assert "the only `load_prompt` calls" in text
    for filename in ("router.py", "answerer_model.py"):
        _check_citation(text, filename, "load_prompt(")
    sites = sorted(p.name for p in ROOT.joinpath("src").rglob("*.py") for line in p.read_text(encoding="utf-8").splitlines()
                   if re.search(r"\bload_prompt\(", line) and "def load_prompt" not in line)
    assert sites == ["answerer_model.py", "router.py"]


def test_d3_the_prompt_like_table_lists_each_answerer_item_and_the_cited_file_holds_it():
    rows = [row for row in _code_table_rows() if "answerer_model.py" in row]
    for label, symbol in (("Memory note", "Constraints from earlier turns"), ("Message layout", "def _messages"),
                          ("Shopper request", "Shopper request:"), ("`HISTORY_MESSAGES`", "HISTORY_MESSAGES"), ("`SCHEMA`", "SCHEMA")):
        row = next((r for r in rows if label in r), None)
        assert row is not None, f"no answerer row for {label}"
        _check_citation(row, "answerer_model.py", symbol)
    assert not any("REPAIR" in r for r in rows), "the answerer has no repair message of its own"


def test_d3_the_router_row_names_each_item_and_router_py_holds_it():
    row = _table_row("router")
    for marker, symbol in (("HISTORY_MESSAGES`", "HISTORY_MESSAGES"), ("`_messages`", "def _messages"), ("`SCHEMA` (", "SCHEMA"),
                           ("`REPAIR_REQUEST` (", "REPAIR_REQUEST"), ("repair call (", "repair_model.generate(")):
        assert marker in row, marker
        _check_citation(row + " router.py", "router.py", symbol)


def test_d3_the_few_shot_section_names_both_prompt_files():
    section = _readme().split("## Few-shot examples", 1)[1].split("\n## ", 1)[0]
    for name in ("prompts/router.md", "prompts/answerer_critic.md"):
        assert name in section, name
        assert ROOT.joinpath(name).is_file(), name


def test_d3_the_configuration_paragraph_names_the_per_role_variables_and_the_files_that_hold_them():
    text = _intro()
    for name in ("LLM_MODEL_ROUTER", "LLM_MODEL_ANSWERER", "LLM_DEADLINE_S_ROUTER", "LLM_DEADLINE_S_ANSWERER",
                 "LLM_MAX_RETRIES_ROUTER", "LLM_MAX_RETRIES_ANSWERER"):
        assert name in text, name
    for symbol in ('"LLM_PROVIDER"', '"LLM_MODEL"', '"LLM_DEADLINE_S"', '"LLM_MAX_RETRIES"', "KEY_ENV", "def _env_value"):
        _check_citation(text, "llm.py", symbol)
    for symbol in ("def _llm_choice", '"LLM_PROVIDER"'):
        _check_citation(text, "live.py", symbol)
    assert "default 90 seconds" in text and "default 4" in text and "fake" in text
