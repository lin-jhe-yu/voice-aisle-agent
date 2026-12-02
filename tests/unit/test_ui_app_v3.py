"""Tests for the second page, src/voice_aisle_agent/ui/app_v3.py (started with UI_VERSION=v3 through scripts/run_ui.sh).

The page reuses the helpers of ui/app.py. Its top-level imports are standard library only, like app.py: Streamlit and the
agent code are imported inside functions, so the helpers can be tested without Streamlit.
"""
import ast
import copy
import json
import sys
import wave
from pathlib import Path

import pytest

from voice_aisle_agent.ui import app

ROOT = Path(__file__).resolve().parents[2]
APP_FILE = ROOT / "src" / "voice_aisle_agent" / "ui" / "app.py"
APP_V3_FILE = ROOT / "src" / "voice_aisle_agent" / "ui" / "app_v3.py"
FIXTURES = ("agent_trace.json", "agent_trace_followup.json", "agent_trace_blocked.json")


def _offline(monkeypatch, tmp_path):
    """The page starts in live mode: keep it on the fixture tools, rules only, and temp folders."""
    from voice_aisle_agent.ui import live

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(live, "_start_mcp_tools", lambda: (None, None))
    pytest.importorskip("streamlit").cache_resource.clear()


def _render(page_file, trace_name):
    """Replay one trace: a fixture name, or the path of a saved trace."""
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(page_file), default_timeout=30).run()
    at.radio[0].set_value(app.MODE_REPLAY).run()
    path = trace_name if isinstance(trace_name, Path) else ROOT / "fixtures" / trace_name
    at.selectbox[0].select(path).run()
    assert not at.exception, at.exception
    return at, "".join(element.proto.body for element in at.get("html"))


def test_the_v3_page_renders_every_fixture_without_errors(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        _, html = _render(APP_V3_FILE, trace_name)
        assert app.load_trace(ROOT / "fixtures" / trace_name)["trace_id"] in html, trace_name


def test_the_v3_page_has_one_table_and_no_cards_and_the_current_page_keeps_its_cards(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        rows = len(app.load_trace(ROOT / "fixtures" / trace_name)["answer"]["comparison_table"])
        v3 = _render(APP_V3_FILE, trace_name)[1]
        current = _render(APP_FILE, trace_name)[1]
        assert 'class="va-card"' not in v3 and v3.count("<table") == (1 if rows else 0), trace_name
        assert current.count('class="va-card"') == rows, trace_name           # the default page is unchanged
    assert "No products: the request was blocked." in _render(APP_V3_FILE, "agent_trace_blocked.json")[1]


def _trace(name="agent_trace.json"):
    return copy.deepcopy(app.load_trace(ROOT / "fixtures" / name))


def test_the_table_hides_a_column_that_is_unknown_in_every_row_and_keeps_one_with_a_known_value():
    from voice_aisle_agent.ui import app_v3

    trace = _trace()
    html = app_v3.comparison_table_html(trace)
    for shown in ("Product", "Price", "Brand"):
        assert f">{shown}</th>" in html, shown
    for hidden in ("Pieces", "Price per piece"):                                   # unknown in all three rows of this fixture
        assert f">{hidden}</th>" not in html, hidden
    trace["answer"]["comparison_table"][1]["piece_count"] = 12                     # one known value brings the column back
    html = app_v3.comparison_table_html(trace)
    assert ">Pieces</th>" in html and html.count(">unknown</td>") >= 2


def test_the_table_is_fixed_layout_with_two_line_titles_and_the_full_title_in_an_attribute():
    from voice_aisle_agent.ui import app_v3

    trace = _trace()
    html = app_v3.comparison_table_html(trace)
    assert "table-layout:fixed" in html and "<colgroup>" in html and "-webkit-line-clamp:2" in html
    for row in trace["answer"]["comparison_table"]:
        assert f'title="{app._e(row["title"])}"' in html


def test_a_citation_shows_eight_characters_with_the_full_id_in_a_title_attribute():
    from voice_aisle_agent.ui import app_v3

    trace = _trace()
    row = trace["answer"]["comparison_table"][0]
    row["citation_ids"] = ["7bf4d392c47b749552669e3440452e61", "https://shop.example.com/p/kit"]
    html = app_v3.comparison_table_html(trace)
    assert ">7bf4d392</span>" in html and 'title="7bf4d392c47b749552669e3440452e61"' in html
    assert "7bf4d392c47b749552669e3440452e61<" not in html                         # the full id is not the visible text
    assert 'title="https://shop.example.com/p/kit"' in html and ">shop.example.com</span>" in html


def test_only_the_first_row_is_marked_top_pick():
    from voice_aisle_agent.ui import app_v3

    html = app_v3.comparison_table_html(_trace())
    assert html.count("Top pick") == 1
    first_row = html.split("<tr", 3)[2]                                            # [0] before the table, [1] the header row
    assert "Top pick" in first_row


def test_trace_text_in_a_title_a_brand_and_an_id_is_escaped_in_the_table():
    from voice_aisle_agent.ui import app_v3

    evil = "<script>alert(1)</script>"
    trace = _trace()
    row = trace["answer"]["comparison_table"][0]
    row["title"], row["brand"], row["citation_ids"] = evil, evil, [evil]
    html = app_v3.comparison_table_html(trace)
    assert "<script>" not in html and html.count("&lt;script&gt;") >= 4           # cell and attribute, for the title, the brand, the id


def test_the_v3_page_switches_between_fixtures_and_modes_without_errors(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(APP_V3_FILE), default_timeout=30).run()
    for _ in range(3):
        at.radio[0].set_value(app.MODE_REPLAY).run()
        for name in FIXTURES:
            at.selectbox[0].select(ROOT / "fixtures" / name).run()
            assert not at.exception, at.exception
    at.radio[0].set_value(app.MODE_LIVE).run()
    assert not at.exception, at.exception
    at.radio[0].set_value(app.MODE_REPLAY).run()
    assert not at.exception, at.exception


def test_app_v3_imports_only_the_standard_library_at_the_top():
    tree = ast.parse(APP_V3_FILE.read_text(encoding="utf-8"))
    modules = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules += [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            modules.append((node.module or "").split(".")[0])
    assert [m for m in modules if m not in sys.stdlib_module_names] == []


def _saved(tmp_path, change, name="trace-v3test.json", base="agent_trace.json"):
    """Write a changed copy of a fixture where the replay picker lists saved traces (the test's own LOG_DIR)."""
    trace = _trace(base)
    change(trace)
    folder = tmp_path / "logs" / "traces"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(trace), encoding="utf-8")
    return path


def _wav(tmp_path):
    path = tmp_path / "spoken.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\x00\x00" * 800)
    return path


def _shorten(trace, audio=None):
    trace["tts"]["spoken_text"] = "I found three science kits."
    if audio:
        trace["tts"]["audio_path"] = str(audio)


def test_the_spoken_bar_shows_the_chip_only_when_the_speech_was_shortened(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    short = _render(APP_V3_FILE, _saved(tmp_path, _shorten))[1]
    full = _render(APP_V3_FILE, "agent_trace.json")[1]
    assert "Shortened to fit 15 s" in short and "Shortened to fit 15 s" not in full
    assert "I found three science kits." in short


def test_the_spoken_bar_replaces_the_italic_box_and_the_yellow_note(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    html = _render(APP_V3_FILE, _saved(tmp_path, _shorten))[1]
    assert 'class="va-spoken"' not in html and "Shortened for speech" not in html
    assert html.count('class="v3-spoken-bar"') == 1


def test_the_audio_element_and_its_caption_are_kept_and_a_missing_file_gets_the_muted_note(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    audio = _wav(tmp_path)
    at, html = _render(APP_V3_FILE, _saved(tmp_path, lambda t: _shorten(t, audio)))
    assert len(at.get("audio")) == 1
    assert f"Synthesized in {_trace()['tts']['latency_ms']} ms" in "".join(c.proto.body for c in at.caption)
    at, html = _render(APP_V3_FILE, "agent_trace.json")                              # the fixture's audio file does not exist
    assert len(at.get("audio")) == 0 and "not found" in html


def test_the_answer_the_transcript_and_the_safety_notes_still_render_as_on_the_current_page(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    trace = _trace()
    _, html = _render(APP_V3_FILE, "agent_trace.json")
    assert app._e(trace["answer"]["text"]) in html and app._e(trace["input"]["text"]) in html
    assert '<div class="va-section">Answer</div>' in html and '<div class="va-section">Spoken summary</div>' in html
    blocked = _render(APP_V3_FILE, "agent_trace_blocked.json")[1]
    assert "This request was blocked by the safety check." in blocked
    for flag in _trace("agent_trace_followup.json")["answer"]["safety"]["flags"]:
        assert f"Safety: {flag}" in _render(APP_V3_FILE, "agent_trace_followup.json")[1]


def _expander(at, label):
    found = [e for e in at.expander if e.label == label]
    assert len(found) == 1, [e.label for e in at.expander]
    return found[0]


def test_the_step_timeline_is_in_an_expander_that_is_collapsed_by_default(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        at, html = _render(APP_V3_FILE, trace_name)
        assert _expander(at, "How I got here").proto.expanded is False, trace_name
        assert '<div class="va-section">How I got here</div>' not in html          # the expander title replaces the section title
        assert _expander(at, "Inspect a step").proto.expanded is False


def test_every_step_name_is_still_in_the_page_for_all_three_fixtures(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        steps = app.load_trace(ROOT / "fixtures" / trace_name)["steps"]
        html = _render(APP_V3_FILE, trace_name)[1]
        assert html.count('class="va-step"') == len(steps), trace_name
        for step in steps:
            assert app._e(step["node"]) in html, (trace_name, step["node"])


MIN_FONT_REM = 0.8125                      # 13 px at a 16 px root


def _font_sizes(css):
    import re

    found = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        for number, unit in re.findall(r"font-size:\s*([\d.]+)(rem|px|em)", body):
            found.append((" ".join(selector.split()), float(number) / 16 if unit == "px" else float(number)))
    return found


def test_v3_css_exists_and_has_no_font_size_below_13_px():
    from voice_aisle_agent.ui import app_v3

    assert "<style>" in app_v3.V3_CSS
    sizes = _font_sizes(app_v3.V3_CSS)
    assert sizes and [s for s in sizes if s[1] < MIN_FONT_REM - 1e-9] == []


def test_v3_css_overrides_every_class_of_the_current_css_that_is_below_13_px():
    """Data-driven: the classes come from PAGE_CSS itself, so a new small class there shows up here."""
    from voice_aisle_agent.ui import app_v3

    small = [selector for selector, size in _font_sizes(app.PAGE_CSS) if size < MIN_FONT_REM - 1e-9]
    assert len(small) >= 9
    raised = {selector for selector, size in _font_sizes(app_v3.V3_CSS) if size >= MIN_FONT_REM}
    css = " ".join(raised)
    for selector in small:
        assert selector in css, selector


def test_v3_css_sets_the_answer_and_the_table_text_to_at_least_1rem_and_widens_the_page_to_1400px():
    from voice_aisle_agent.ui import app_v3

    sizes = dict(_font_sizes(app_v3.V3_CSS))
    assert sizes[".va-answer"] >= 1 and sizes[".v3-table"] >= 1 and sizes[".v3-table td"] >= 1
    assert ".block-container { max-width: 1400px" in app_v3.V3_CSS
    assert '[data-testid="stBottomBlockContainer"] { max-width: 1400px' in app_v3.V3_CSS


def test_v3_css_is_added_after_the_current_css_for_one_run_and_the_current_css_is_not_changed(monkeypatch, tmp_path):
    from voice_aisle_agent.ui import app_v3

    _offline(monkeypatch, tmp_path)
    before = app.PAGE_CSS
    at = _render(APP_V3_FILE, "agent_trace.json")[0]
    css_blocks = [m.proto.body for m in at.markdown if "<style>" in m.proto.body]
    assert len(css_blocks) == 1 and css_blocks[0].strip() == (before + app_v3.V3_CSS).strip()
    assert app.PAGE_CSS == before                                                    # nothing of it stays in the current page's module
    assert app_v3.V3_CSS.strip() not in "".join(m.proto.body for m in _render(APP_FILE, "agent_trace.json")[0].markdown)


def test_every_old_class_name_is_still_defined_in_the_css_the_v3_page_sends():
    from voice_aisle_agent.ui import app_v3

    for name in ("va-card", "va-step", "va-llm-failed", "va-dot-refusal", "va-guard-BLOCK", "va-section"):
        assert f".{name}" in app.PAGE_CSS + app_v3.V3_CSS, name


def test_the_source_cell_shows_a_short_label_on_one_line_and_keeps_the_full_label_in_a_title_attribute():
    from voice_aisle_agent.ui import app_v3

    trace = _trace()
    sources = {"private": "Catalog (2020)", "both": "Catalog + live web", "live": "Live web"}
    html = app_v3.comparison_table_html(trace)
    for item in trace["answer"]["comparison_table"]:
        full = sources[item["source"]]
        assert f'title="{full}"' in html, full                                       # the full label is kept
        assert f">{app_v3.SOURCE_SHORT[item['source']]}</span>" in html
        assert f">{full}</td>" not in html                                           # and is not the visible text
    assert "white-space:nowrap" in html
    assert all(len(short) <= 14 for short in app_v3.SOURCE_SHORT.values())


def test_the_source_column_is_wide_enough_for_its_short_labels():
    from voice_aisle_agent.ui import app_v3

    assert app_v3.COLUMN_WIDTHS["Source"] >= 12
    assert app_v3.COLUMN_WIDTHS["Source"] >= app_v3.COLUMN_WIDTHS["Price"]


def test_every_citation_chip_is_on_one_line_with_an_ellipsis_and_the_full_value_in_a_title_attribute():
    import re

    from voice_aisle_agent.ui import app_v3

    trace = _trace()
    row = trace["answer"]["comparison_table"][0]
    row["citation_ids"] = ["7bf4d392c47b749552669e3440452e61", "https://www.melissaanddoug.com/products/safari-chunky-puzzle-8-pieces"]
    html = app_v3.comparison_table_html(trace)
    chips = re.findall(r'<span class="v3-cite"[^>]*>[^<]*</span>', html)
    assert len(chips) >= 2
    for chip in chips[:2]:
        assert "white-space:nowrap" in chip and "text-overflow:ellipsis" in chip and "overflow:hidden" in chip, chip
    assert 'title="7bf4d392c47b749552669e3440452e61"' in chips[0] and ">7bf4d392<" in chips[0]                   # the 8-character rule
    assert 'title="https://www.melissaanddoug.com/products/safari-chunky-puzzle-8-pieces"' in chips[1] and ">www.melissaanddoug.com<" in chips[1]


SHORTENED_ERROR = "tts: Spoken summary shortened to fit 15 s"


def _shortened_with_errors(*errors):
    def change(trace):
        _shorten(trace)
        trace["errors"] = list(errors)
    return change


def test_the_chip_replaces_the_shortened_message_in_the_errors_list_and_the_current_page_keeps_it(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    path = _saved(tmp_path, _shortened_with_errors(SHORTENED_ERROR, "router: model failed"))
    v3 = _render(APP_V3_FILE, path)[1]
    current = _render(APP_FILE, path)[1]
    assert "Shortened to fit 15 s" in v3 and SHORTENED_ERROR not in v3          # one shortened indicator
    assert SHORTENED_ERROR in current                                          # the default page is unchanged


def test_every_other_error_is_still_shown_on_the_v3_page_in_the_same_way(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    path = _saved(tmp_path, _shortened_with_errors(SHORTENED_ERROR, "router: model failed"))
    v3 = _render(APP_V3_FILE, path)[1]
    assert app.note_html("router: model failed", "warn") in v3


def test_the_shortened_message_stays_when_the_chip_is_not_shown(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    path = _saved(tmp_path, lambda trace: trace.update(errors=[SHORTENED_ERROR]))        # the spoken text is the full summary: no chip
    v3 = _render(APP_V3_FILE, path)[1]
    assert "Shortened to fit 15 s" not in v3 and SHORTENED_ERROR in v3
