"""Tests for the Streamlit page (A11, B11): trace helpers, one replay of each fixture, and the live page."""
import ast
import json
import math
import re
import sys
from html import escape
from pathlib import Path

import pytest

from voice_aisle_agent.ui import app

ROOT = Path(__file__).resolve().parents[2]
TRACE_PATH = ROOT / "fixtures" / "agent_trace.json"
FOLLOWUP_PATH = ROOT / "fixtures" / "agent_trace_followup.json"
BLOCKED_PATH = ROOT / "fixtures" / "agent_trace_blocked.json"
APP_FILE = ROOT / "src" / "voice_aisle_agent" / "ui" / "app.py"


@pytest.fixture
def trace():
    return app.load_trace(TRACE_PATH)


@pytest.fixture
def followup():
    return app.load_trace(FOLLOWUP_PATH)


@pytest.fixture
def blocked():
    return app.load_trace(BLOCKED_PATH)


# --- loading ---------------------------------------------------------------


def test_load_trace_reads_every_fixture(trace, followup, blocked):
    assert trace["trace_id"] and followup["trace_id"] and blocked["trace_id"]


def test_load_trace_reports_missing_fields(tmp_path):
    bad = tmp_path / "trace.json"
    bad.write_text(json.dumps({"trace_id": "t"}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing fields: conversation_id"):
        app.load_trace(bad)


def test_load_trace_reports_missing_file(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        app.load_trace(tmp_path / "nope.json")


def test_load_trace_reports_bad_json(tmp_path):
    bad = tmp_path / "trace.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        app.load_trace(bad)


def test_list_trace_files_puts_default_first():
    files = app.list_trace_files()
    assert files[0].name == "agent_trace.json"
    assert {"agent_trace.json", "agent_trace_followup.json", "agent_trace_blocked.json"} <= {
        f.name for f in files
    }


# --- transcript and steps ----------------------------------------------------


def test_transcript_shows_asr_segments_for_audio(trace):
    view = app.transcript_view(trace)
    assert view["modality"] == "audio"
    assert len(view["segments"]) == len(trace["input"]["asr"]["segments"])
    assert view["segments"][0].startswith("[0.0s - 3.1s]")


def test_transcript_for_typed_input_has_no_segments(followup):
    view = app.transcript_view(followup)
    assert view["modality"] == "text"
    assert view["segments"] == [] and view["language"] is None


def test_step_rows_follow_execution_order(trace):
    rows = app.step_rows(trace)
    assert [r["Node"] for r in rows] == [s["node"] for s in sorted(trace["steps"], key=lambda s: s["index"])]


def test_step_rows_list_tools_prompts_and_guards(trace):
    by_node = {r["Node"]: r for r in app.step_rows(trace)}
    assert by_node["retriever"]["Tools"] == "rag.search, web.search"
    assert by_node["router"]["Prompt"] == "prompts/router.md v0.1"
    assert by_node["guard_in"]["Guard"] == "ALLOW"
    assert by_node["guard_in"]["LLM tokens"] == "-"


def test_step_rows_count_thinking_tokens_once():
    # The trace schema says output_tokens already includes thinking_tokens.
    call = {"provider": "fake", "model_id": "m", "input_tokens": 100, "output_tokens": 40, "thinking_tokens": 25,
            "latency_ms": 5, "attempts": 1, "finish_reason": "stop"}
    step = {"index": 0, "node": "router", "summary": "s", "tool_calls": [], "prompt": None, "guard": None,
            "llm_calls": [call, call], "latency_ms": 10}
    rows = app.step_rows({"steps": [step]})
    assert rows[0]["LLM tokens"] == "280"


# fixtures/agent_turn_model_failed.json is a byte-for-byte copy of the fixture in PR #91 (contract #83): the router's
# model call failed with no response (no token fields), and the critic's reply came back but was not valid JSON
# (token fields, outcome "error"). The replay picker globs *trace*.json and does not match its name; the tests below load it by its path.
MODEL_FAILED_PATH = ROOT / "fixtures" / "agent_turn_model_failed.json"


@pytest.fixture
def model_failed():
    return app.load_trace(MODEL_FAILED_PATH)


def test_step_rows_show_failed_model_calls(model_failed):
    by_node = {r["Node"]: r for r in app.step_rows(model_failed)}
    assert by_node["router"]["LLM tokens"] == "failed"            # no response: no tokens to count
    assert by_node["critic"]["LLM tokens"] == "5440 (failed)"     # a reply came back, then failed
    assert by_node["planner"]["LLM tokens"] == "1548"
    assert by_node["guard_in"]["LLM tokens"] == "-"


def test_llm_tokens_cell_counts_part_failures():
    ok = {"input_tokens": 10, "output_tokens": 5, "outcome": "ok"}
    no_reply = {"outcome": "error", "error_type": "LLMCallError"}
    assert app.llm_tokens_cell([ok, no_reply]) == "15 (1 of 2 failed)"
    assert app.llm_tokens_cell([no_reply, no_reply]) == "failed"
    assert app.llm_tokens_cell([{"input_tokens": 3, "output_tokens": 4}]) == "7"   # a record without outcome is ok


def test_timeline_tags_steps_whose_model_failed(model_failed):
    html = app.timeline_html(model_failed)
    assert html.count("va-llm-failed") == 2


def test_every_trace_helper_accepts_a_failed_model_call(model_failed):
    for helper in (app.transcript_view, app.step_rows, app.comparison_rows, app.citation_rows, app.spoken_view,
                   app.block_reasons, app.product_cards, app.timeline_html, app.header_html, app.total_latency_ms):
        helper(model_failed)
    for step in model_failed["steps"]:
        app.tool_call_rows(step)


def test_tool_call_rows_keep_request_and_result_ids(trace):
    retriever = next(s for s in trace["steps"] if s["node"] == "retriever")
    rows = app.tool_call_rows(retriever)
    assert rows[0]["Tool"] == "rag.search"
    assert json.loads(rows[0]["Arguments"]) == retriever["tool_calls"][0]["arguments"]
    assert rows[0]["Result ids"] == ", ".join(retriever["tool_calls"][0]["result_ids"])


# --- comparison table and citations ----------------------------------------


def test_comparison_columns_match_the_agreed_table(trace):
    rows = app.comparison_rows(trace)
    assert list(rows[0]) == [
        "Product",
        "Price",
        "Listed age",
        "Pieces",
        "Price per piece",
        "Brand",
        "Source",
        "Citations",
    ]


def test_comparison_shows_unknown_instead_of_inventing_values(trace):
    item = dict(trace["answer"]["comparison_table"][0])
    item.update(price=None, min_age_years=None, piece_count=None, price_per_piece=None, brand=None)
    row = app.comparison_rows({"answer": {"comparison_table": [item]}})[0]
    for column in ("Price", "Listed age", "Pieces", "Price per piece", "Brand"):
        assert row[column] == "unknown"


def test_comparison_formats_values_and_keeps_citations(trace):
    row = app.comparison_rows(trace)[0]
    source = trace["answer"]["comparison_table"][0]
    assert row["Price"] == f"${source['price']:,.2f}"
    assert row["Listed age"] == f"{int(source['min_age_years'])}+ years"
    assert row["Citations"] == ", ".join(source["citation_ids"])
    assert all(isinstance(v, str) for r in app.comparison_rows(trace) for v in r.values())


def test_citations_use_doc_id_for_private_and_url_for_live(trace):
    rows = app.citation_rows(trace)
    for row, citation in zip(rows, trace["answer"]["citations"]):
        assert row["type"] == citation["type"]
        assert row["ref"] == (citation["doc_id"] if citation["type"] == "private" else citation["url"])


# --- audio -------------------------------------------------------------------


def test_resolve_audio_without_tts(followup):
    path, reason = app.resolve_audio(followup)
    assert path is None and "text-only" in reason


def test_resolve_audio_missing_file(trace, tmp_path):
    path, reason = app.resolve_audio(trace, root=tmp_path)
    assert path is None and "not found" in reason


def test_resolve_audio_finds_existing_file(trace, tmp_path):
    audio = tmp_path / trace["tts"]["audio_path"]
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"RIFF")  # placeholder bytes; created in a temp folder, never committed
    path, reason = app.resolve_audio(trace, root=tmp_path)
    assert path == audio and reason is None


def test_spoken_view_shows_what_was_actually_spoken(trace):
    view = app.spoken_view(trace)
    assert view["text"] == trace["tts"]["spoken_text"]
    assert view["spoken"] and not view["shortened"]


def test_spoken_view_flags_shortened_speech(trace):
    shortened = dict(trace, tts=dict(trace["tts"], spoken_text="I found three science kits."))
    view = app.spoken_view(shortened)
    assert view["text"] == "I found three science kits."
    assert view["shortened"] and view["summary"] == trace["answer"]["spoken_summary"]


def test_spoken_view_without_tts_uses_the_summary(followup):
    view = app.spoken_view(followup)
    assert view["text"] == followup["answer"]["spoken_summary"]
    assert not view["spoken"] and not view["shortened"]


# --- blocked turn ------------------------------------------------------------


def test_block_reasons_come_from_the_blocking_guard(blocked, trace):
    guard_in = next(s for s in blocked["steps"] if s["node"] == "guard_in")
    assert app.block_reasons(blocked) == guard_in["guard"]["reasons"]
    assert app.block_reasons(trace) == []


def test_timeline_marks_the_refusal_step(blocked):
    html = app.timeline_html(blocked)
    assert html.count('class="va-step"') == 3
    assert "va-dot-refusal" in html
    assert "va-guard-BLOCK" in html


# --- cards, timeline, and HTML safety ----------------------------------------


def test_product_cards_match_the_comparison_table(trace):
    cards = app.product_cards(trace)
    table = trace["answer"]["comparison_table"]
    assert [c["title"] for c in cards] == [item["title"] for item in table]
    assert cards[0]["citations"] == "fx-0005, shop.example.com"


def test_product_cards_say_unknown_for_missing_values(trace):
    item = dict(trace["answer"]["comparison_table"][0])
    item.update(price=None, min_age_years=None, brand=None)
    card = app.product_cards({"answer": {"comparison_table": [item]}})[0]
    assert (card["price"], card["age"], card["brand"]) == ("Price unknown", "Age unknown", "Brand unknown")


def test_timeline_has_one_entry_per_step(trace):
    html = app.timeline_html(trace)
    assert html.count('class="va-step"') == len(trace["steps"])
    assert "rag.search" in html and "web.search" in html


def test_html_pieces_escape_trace_text(trace):
    evil = '<script>alert(1)</script>'
    view = dict(app.transcript_view(trace), text=evil)
    assert "<script>" not in app.bubble_html(view)
    assert "&lt;script&gt;" in app.bubble_html(view)
    card = dict(app.product_cards(trace)[0], title=evil)
    assert "<script>" not in app.product_card_html(card)
    step = dict(trace["steps"][0], summary=evil)
    assert "<script>" not in app.timeline_html({"steps": [step]})
    assert "<script>" not in app.note_html(evil)


def test_source_chips_link_only_web_urls():
    rows = [
        {"type": "live", "ref": "https://shop.example.com/p/kit", "retrieved_at": "2026-11-17T18:05:11Z"},
        {"type": "live", "ref": "javascript:alert(1)", "retrieved_at": ""},
        {"type": "private", "ref": "fx-0005", "retrieved_at": ""},
    ]
    html = app.source_chips_html(rows)
    assert 'href="https://shop.example.com/p/kit"' in html
    assert 'rel="noopener noreferrer"' in html
    assert "href=\"javascript" not in html
    assert html.count("<a ") == 1


# --- page smoke test -----------------------------------------------------------


@pytest.fixture(autouse=True)
def offline_live_backend(monkeypatch, tmp_path):
    """The page starts in live mode: keep it on the fixture tools, rules only, and temp folders."""
    from voice_aisle_agent.ui import live

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(live, "_start_mcp_tools", lambda: (None, None))
    st = pytest.importorskip("streamlit")
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


def _render_page(trace_name):
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(APP_FILE), default_timeout=30).run()
    at.radio[0].set_value(app.MODE_REPLAY).run()
    at.selectbox[0].select(ROOT / "fixtures" / trace_name).run()
    assert not at.exception, at.exception
    return at, "".join(element.proto.body for element in at.get("html"))


# Every trace the picker offers, so a new fixture is covered without editing this list.
@pytest.mark.parametrize("trace_name", [p.name for p in app.list_trace_files()])
def test_page_renders_without_errors(trace_name):
    at, html = _render_page(trace_name)
    trace = app.load_trace(ROOT / "fixtures" / trace_name)
    for section in ("Answer", "Spoken summary", "Recommended products", "Sources", "How I got here"):
        assert f'<div class="va-section">{section}</div>' in html
    assert trace["trace_id"] in html
    assert html.count('class="va-card"') == len(trace["answer"]["comparison_table"])
    if trace["answer"]["comparison_table"]:
        assert '<div class="va-section">Comparison</div>' in html
        assert len(at.dataframe) >= 1  # the comparison table
    if trace["tts"]:
        assert escape(trace["tts"]["spoken_text"]) in html


def test_page_shows_the_blocked_turn(blocked):
    _, html = _render_page(BLOCKED_PATH.name)
    assert "This request was blocked by the safety check." in html
    for reason in app.block_reasons(blocked):
        assert escape(reason) in html
    assert "No products: the request was blocked." in html
    assert '<div class="va-section">Comparison</div>' not in html
    assert "va-dot-refusal" in html


def test_page_replays_a_turn_whose_model_failed(tmp_path, model_failed):
    """Saved traces are offered in replay mode, so a live turn with a failed model call must render too."""
    testing = pytest.importorskip("streamlit.testing.v1")
    saved = tmp_path / "logs" / "traces" / MODEL_FAILED_PATH.name   # LOG_DIR is tmp_path/logs (autouse fixture)
    saved.parent.mkdir(parents=True)
    saved.write_bytes(MODEL_FAILED_PATH.read_bytes())
    at = testing.AppTest.from_file(str(APP_FILE), default_timeout=30).run()
    at.radio[0].set_value(app.MODE_REPLAY).run()
    at.selectbox[0].select(saved).run()
    assert not at.exception, at.exception
    html = "".join(element.proto.body for element in at.get("html"))
    assert html.count("va-llm-failed") == 2
    for error in model_failed["errors"]:
        assert escape(error) in html


PAGE_FUNCTIONS = [app.total_latency_ms, app.transcript_view, app.step_rows, app.comparison_rows, app.citation_rows, app.resolve_audio,
                  app.spoken_view, app.block_reasons, app.product_cards, app.header_html, app.timeline_html, lambda trace: app.history_html([trace])]


@pytest.mark.parametrize("function", PAGE_FUNCTIONS, ids=lambda f: getattr(f, "__name__", "history_html"))
def test_every_page_function_accepts_the_failed_model_call_turn(function, model_failed):
    function(model_failed)


@pytest.mark.parametrize("function", [app.step_rows, app.timeline_html, app.comparison_rows, app.citation_rows, app.product_cards],
                         ids=lambda f: f.__name__)
def test_the_page_functions_accept_a_turn_whose_steps_have_no_model_or_tool_calls(function, model_failed):
    for step in model_failed["steps"]:
        step["llm_calls"], step["tool_calls"] = [], []
    function(model_failed)


def test_the_failed_turn_rows_show_which_calls_failed(model_failed):
    cells = [row["LLM tokens"] for row in app.step_rows(model_failed)]
    assert "failed" in cells and any(cell.endswith("(failed)") for cell in cells)


# --- ages in the table and the cards (issue #112): no raw float, and the same rule as the answer text -----------------
AGE_CASES = [(1 / 12, "1+ month", "Listed age 1+ month"), (1 / 6, "2+ months", "Listed age 2+ months"), (0.5, "6+ months", "Listed age 6+ months"),
             (13 / 12, "13+ months", "Listed age 13+ months"), (1.5, "1.5+ years", "Listed age 1.5+"), (2, "2+ years", "Listed age 2+"), (3, "3+ years", "Listed age 3+"),
             (2.0, "2+ years", "Listed age 2+"), (0.16666666666666666, "2+ months", "Listed age 2+ months")]


@pytest.mark.parametrize("age, cell, card_line", AGE_CASES)
def test_the_table_cell_and_the_card_line_use_whole_months_and_years(trace, age, cell, card_line):
    assert app.format_age(age) == cell
    item = dict(trace["answer"]["comparison_table"][0], min_age_years=age)
    assert app.product_cards({"answer": {"comparison_table": [item]}})[0]["age"] == card_line


def test_an_unknown_age_still_says_unknown(trace):
    assert app.format_age(None) == app.UNKNOWN
    item = dict(trace["answer"]["comparison_table"][0], min_age_years=None)
    assert app.product_cards({"answer": {"comparison_table": [item]}})[0]["age"] == "Age unknown"


def test_a_two_month_product_shows_no_long_decimal_in_the_table_or_the_card(trace):
    """The Gate 2 turn with the Peg Puzzles set: min_age_years 0.16666666666666666 was printed as it was."""
    rows = trace["answer"]["comparison_table"]
    rows[0] = dict(rows[0], min_age_years=0.16666666666666666)
    assert app.comparison_rows(trace)[0]["Listed age"] == "2+ months"
    card = app.product_cards(trace)[0]["age"]
    assert card == "Listed age 2+ months"
    shown = json.dumps(app.comparison_rows(trace)) + json.dumps(app.product_cards(trace)) + app.timeline_html(trace)
    assert not re.search(r"\d\.\d{4,}", shown)


@pytest.mark.parametrize("age", [0, 1 / 12, 1 / 6, 0.5, 13 / 12, 1.5, 2, 3])
def test_the_card_line_is_the_table_cell_with_the_listed_age_label(age):
    """Months read the same on the card and in the table ("Listed age 2+ months", "2+ months"); years drop the unit on the card."""
    number, unit = app.age_parts(age)
    cell, line = app.format_age(age), app.card_age(age)
    assert cell == f"{number}+ {unit}"
    assert line == (f"Listed age {number}+" if unit == "years" else f"Listed age {cell}")


DRIFT_AGES = [0, 1 / 12, 0.25, 0.5, 7 / 12, 1, 1.5, 2, 3, 13 / 12, 7]


@pytest.mark.parametrize("age", DRIFT_AGES)
def test_the_ui_rule_matches_the_answer_texts_rule(age):
    """The UI cannot import agent code, so it carries a copy of answerer._age_text; this test keeps the two from diverging.

    The units are compared exactly (singular and plural). One known difference: for one year the answer says "1 year" and the
    UI, which always prints "N+ years", says "years".
    """
    from voice_aisle_agent.agent.nodes.answerer import _age_text
    number, unit = _age_text(age).split()
    expected_unit = "years" if (number, unit) == ("1", "year") else unit
    assert app.age_parts(age) == (number, expected_unit)


def test_a_single_month_is_singular_in_the_ui_like_in_the_answer_text():
    assert app.age_parts(1 / 12) == ("1", "month")
    assert app.age_parts(2 / 12) == ("2", "months")


def test_the_ui_imports_only_the_standard_library_at_the_top():
    tree = ast.parse(APP_FILE.read_text(encoding="utf-8"))
    modules = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules += [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            modules.append((node.module or "").split(".")[0])
    assert modules, "no top-level imports found"
    assert [m for m in modules if m not in sys.stdlib_module_names] == []


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_an_age_that_is_not_a_finite_number_shows_unknown_and_does_not_break_the_page(trace, value):
    assert app.format_age(value) == app.UNKNOWN
    assert app.card_age(value) == "Age unknown"
    item = dict(trace["answer"]["comparison_table"][0], min_age_years=value)
    one = {"answer": {"comparison_table": [item]}}
    assert app.comparison_rows(one)[0]["Listed age"] == app.UNKNOWN
    assert app.product_cards(one)[0]["age"] == "Age unknown"


def test_the_table_and_the_card_say_listed_age_not_the_recommended_age_of_the_answer(trace):
    assert "Listed age" in app.comparison_rows(trace)[0] and "Recommended age" not in app.comparison_rows(trace)[0]
    assert app.product_cards(trace)[0]["age"].startswith("Listed age ")
    assert "Recommended age" not in json.dumps(app.comparison_rows(trace)) + json.dumps(app.product_cards(trace))


def test_age_zero_stays_zero_months_it_is_not_called_birth(trace):
    """Whether a listed age of 0 is a real zero is not verified, so the page prints it as it is."""
    item = dict(trace["answer"]["comparison_table"][0], min_age_years=0)
    one = {"answer": {"comparison_table": [item]}}
    assert app.comparison_rows(one)[0]["Listed age"] == "0+ months"
    assert app.product_cards(one)[0]["age"] == "Listed age 0+ months"
