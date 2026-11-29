"""Tests for the second page, src/voice_aisle_agent/ui/app_v3.py (started with UI_VERSION=v3 through scripts/run_ui.sh).

The page reuses the helpers of ui/app.py. Its top-level imports are standard library only, like app.py: Streamlit and the
agent code are imported inside functions, so the helpers can be tested without Streamlit.
"""
import ast
import sys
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
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_file(str(page_file), default_timeout=30).run()
    at.radio[0].set_value(app.MODE_REPLAY).run()
    at.selectbox[0].select(ROOT / "fixtures" / trace_name).run()
    assert not at.exception, at.exception
    return at, "".join(element.proto.body for element in at.get("html"))


def test_the_v3_page_renders_every_fixture_without_errors(monkeypatch, tmp_path):
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        _, html = _render(APP_V3_FILE, trace_name)
        assert app.load_trace(ROOT / "fixtures" / trace_name)["trace_id"] in html, trace_name


def test_the_v3_skeleton_renders_exactly_like_the_current_page(monkeypatch, tmp_path):
    """Temporary: it holds while app_v3.py only calls app.main(). The commits that change the look replace it."""
    _offline(monkeypatch, tmp_path)
    for trace_name in FIXTURES:
        assert _render(APP_V3_FILE, trace_name)[1] == _render(APP_FILE, trace_name)[1], trace_name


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
