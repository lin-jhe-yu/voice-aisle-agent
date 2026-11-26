"""Tests for live turns in the UI (issue B11): ui/live.py and the live mode of the page.

No API keys, no models, no network: the fake tools over fixtures/, no LLM, and the "fake" ASR and
TTS providers. Audio, logs, and saved traces go to a temp folder.
"""
import io
import json
import math
import struct
import sys
import types
import wave
from html import escape
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry, Resource

from voice_aisle_agent.ui import app, live
from voice_aisle_agent.voice import asr, tts
from voice_aisle_agent.voice.pipeline import NoSpeechError

ROOT = Path(__file__).resolve().parents[2]
APP_FILE = ROOT / "src" / "voice_aisle_agent" / "ui" / "app.py"
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "docs" / "contracts").glob("*.schema.json")}
REGISTRY = Registry().with_resources([(s["$id"], Resource.from_contents(s)) for s in SCHEMAS.values()])
TRACE_VALIDATOR = jsonschema.Draft202012Validator({"$ref": SCHEMAS["trace.schema.json"]["$id"]}, registry=REGISTRY)

REAL_START_MCP = live._start_mcp_tools
SCIENCE_KIT = "I need a science kit for my nine year old, under thirty dollars"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.setenv("ASR_PROVIDER", "fake")
    monkeypatch.setenv("TTS_PROVIDER", "fake")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(tts, "REPO_ROOT", tmp_path)   # audio_out/ in the temp folder
    monkeypatch.setattr(live, "_start_mcp_tools", lambda: (None, None))
    asr._engine.cache_clear()
    tts._engine.cache_clear()
    yield tmp_path
    asr._engine.cache_clear()
    tts._engine.cache_clear()


def tone_wav(seconds=1.0, rate=16_000) -> bytes:
    """A 440 Hz tone as 16-bit mono WAV bytes: decodable audio for the fake ASR."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                                 for i in range(int(seconds * rate))))
    return buffer.getvalue()


# --- backend -------------------------------------------------------------------


def test_backend_without_mcp_or_llm_uses_fixture_tools_and_rules():
    backend = live.build_backend({})
    assert backend.tools_label == live.TOOLS_FIXTURES and not backend.live_tools
    assert backend.llm_label == live.LLM_RULES and backend.deps.llm is None
    assert backend.warnings == []


def test_backend_reports_incomplete_llm_settings_without_values():
    backend = live.build_backend({"LLM_PROVIDER": "gemini", "LLM_MODEL": "some-model"})
    assert backend.deps.llm is None and backend.llm_label == live.LLM_RULES
    assert len(backend.warnings) == 1 and "GEMINI_API_KEY" in backend.warnings[0]


def test_backend_uses_the_llm_factory_and_never_shows_the_key():
    from voice_aisle_agent.agent.llm import get_chat_model

    backend = live.build_backend({"LLM_PROVIDER": "gemini", "LLM_MODEL": "some-model", "GEMINI_API_KEY": "sk-secret"})
    assert backend.deps.llm is get_chat_model
    assert backend.llm_label == "LLM: gemini some-model"
    assert "sk-secret" not in backend.llm_label + "".join(backend.warnings)


def _fake_client_module(monkeypatch, enter_error=None):
    calls = []

    class McpToolClient:
        def __enter__(self):
            if enter_error:
                raise enter_error
            calls.append("enter")
            return self

        def __exit__(self, *exc):
            calls.append("exit")

        def rag_search(self, request):
            return {"results": []}

        def web_search(self, request):
            return {"results": []}

    module = types.ModuleType("voice_aisle_agent.mcp_server.client")
    module.McpToolClient = McpToolClient
    monkeypatch.setitem(sys.modules, "voice_aisle_agent.mcp_server.client", module)
    return calls


def test_backend_uses_the_mcp_client_when_it_starts(monkeypatch):
    monkeypatch.setattr(live, "_start_mcp_tools", REAL_START_MCP)   # with a stand-in client module
    calls = _fake_client_module(monkeypatch)
    backend = live.build_backend({"MCP_BACKEND": "serper"})
    assert backend.live_tools and backend.warnings == []
    assert backend.tools_label == "MCP server (stdio), backend: serper"
    assert backend.deps.rag_search.__name__ == "rag_search"
    backend.close()
    assert calls == ["enter", "exit"]


@pytest.mark.parametrize("env", [{}, {"MCP_BACKEND": ""}, {"MCP_BACKEND": " Fixtures "}])
def test_mcp_server_on_its_fixture_backend_is_not_called_real_data(monkeypatch, env):
    """The server's default MCP_BACKEND serves the invented products, so the badge must say so."""
    monkeypatch.setattr(live, "_start_mcp_tools", REAL_START_MCP)
    _fake_client_module(monkeypatch)
    backend = live.build_backend(env)
    assert not backend.live_tools
    assert backend.tools_label == "MCP server (stdio), backend: fixtures (invented products from fixtures/)"
    assert "va-badge-fixture" in app.backend_html(backend.tools_label, backend.llm_label, backend.live_tools)


def test_backend_falls_back_to_fixtures_when_mcp_fails(monkeypatch):
    monkeypatch.setattr(live, "_start_mcp_tools", REAL_START_MCP)
    _fake_client_module(monkeypatch, enter_error=FileNotFoundError("index/ is empty"))
    backend = live.build_backend({})
    assert not backend.live_tools and backend.tools_label == live.TOOLS_FIXTURES
    assert len(backend.warnings) == 1 and "index/ is empty" in backend.warnings[0]


# --- turns ---------------------------------------------------------------------


def test_typed_turn_is_a_valid_trace_with_speech(offline):
    trace = live.run_typed(live.new_conversation(live.build_backend({})), SCIENCE_KIT)
    TRACE_VALIDATOR.validate(trace)
    assert trace["input"]["modality"] == "text" and trace["answer"]["comparison_table"]
    assert trace["tts"] and (offline / trace["tts"]["audio_path"]).is_file()


def test_typed_turn_can_skip_speech():
    trace = live.run_typed(live.new_conversation(live.build_backend({})), SCIENCE_KIT, speak_answer=False)
    assert trace["tts"] is None


def test_spoken_turn_runs_the_voice_pipeline_and_cleans_up(monkeypatch, tmp_path):
    monkeypatch.setattr(asr, "FAKE_TRANSCRIPT", SCIENCE_KIT)
    seen = []
    real = live.voice_turn
    monkeypatch.setattr(live, "voice_turn", lambda agent, path: seen.append(Path(path)) or real(agent, path))
    trace = live.run_spoken(live.new_conversation(live.build_backend({})), tone_wav(), "question.m4a")
    TRACE_VALIDATOR.validate(trace)
    assert trace["input"]["modality"] == "audio" and trace["input"]["text"] == SCIENCE_KIT
    assert trace["tts"] is not None
    assert seen[0].suffix == ".m4a" and not seen[0].exists()   # the temp clip is gone


def test_silent_recording_uses_no_turn(monkeypatch):
    monkeypatch.setattr(asr, "FAKE_TRANSCRIPT", "   ")
    conversation = live.new_conversation(live.build_backend({}))
    with pytest.raises(NoSpeechError):
        live.run_spoken(conversation, tone_wav())
    assert conversation.turn_index == 0


@pytest.mark.parametrize("name, suffix", [(None, ".wav"), ("", ".wav"), ("a.WAV", ".wav"), ("b.mp3", ".mp3"), ("c.m4a", ".m4a")])
def test_audio_suffix(name, suffix):
    assert live.audio_suffix(name) == suffix


def test_audio_suffix_rejects_other_formats():
    with pytest.raises(ValueError, match="Unsupported audio format"):
        live.audio_suffix("notes.txt")


def test_save_trace_writes_under_log_dir(offline):
    trace = {"trace_id": "trace-abc", "steps": []}
    path = live.save_trace(trace)
    assert path == offline / "logs" / "traces" / "trace-abc.json"
    assert json.loads(path.read_text(encoding="utf-8")) == trace


def test_trace_dir_relative_log_dir_is_under_the_repo():
    assert live.trace_dir({"LOG_DIR": "logs"}) == live.REPO_ROOT / "logs" / "traces"


# --- page helpers ----------------------------------------------------------------


class _Clip:
    def __init__(self, name):
        self.name = name


def test_chat_parts():
    assert app.chat_parts(None) == ("", None)
    assert app.chat_parts("hello") == ("hello", None)
    recorded, attached = _Clip("rec.wav"), _Clip("q.mp3")
    assert app.chat_parts(types.SimpleNamespace(text="hi", audio=recorded, files=[attached])) == ("hi", recorded)
    assert app.chat_parts(types.SimpleNamespace(text="hi", audio=None, files=[attached])) == ("hi", attached)
    assert app.chat_parts(types.SimpleNamespace(text="hi", audio=None, files=[])) == ("hi", None)


def test_backend_html_marks_fixture_tools():
    assert "va-badge-fixture" in app.backend_html(live.TOOLS_FIXTURES, live.LLM_RULES, False)
    assert "va-badge-live" in app.backend_html(live.TOOLS_MCP, "LLM: x", True)


def test_history_html_escapes_user_and_model_text():
    trace = {"trace_id": "t1", "turn_index": 0, "input": {"modality": "text", "text": "<b>hi</b>"},
             "answer": {"text": "<script>x</script>"}}
    html = app.history_html([trace])
    assert "<script>" not in html and "<b>" not in html
    assert escape("<script>x</script>") in html


def test_saved_traces_are_listed_newest_first(tmp_path):
    old, new = tmp_path / "a.json", tmp_path / "b.json"
    old.write_text("{}")
    new.write_text("{}")
    import os
    os.utime(old, (1, 1))
    assert app.list_saved_traces(tmp_path) == [new, old]
    assert app.list_saved_traces(tmp_path / "missing") == []
    assert app.trace_label(new) == "saved: b.json"


# --- live page -------------------------------------------------------------------


@pytest.fixture
def page():
    testing = pytest.importorskip("streamlit.testing.v1")
    st = pytest.importorskip("streamlit")
    st.cache_resource.clear()
    at = testing.AppTest.from_file(str(APP_FILE), default_timeout=60).run()
    assert not at.exception, at.exception
    yield at
    st.cache_resource.clear()


def _html(at):
    return "".join(element.proto.body for element in at.get("html"))


def test_live_page_starts_empty_and_names_its_backend(page):
    html = _html(page)
    assert "va-badge-fixture" in html and escape(live.TOOLS_FIXTURES) in html
    assert "Ask a question in the bar at the bottom" in html
    assert '<div class="va-section">Answer</div>' not in html


@pytest.fixture
def repo_audio(monkeypatch):
    """AppTest runs app.py as a fresh script, so it plays audio from the real repo root: write the
    spoken answer there (audio_out/ is git-ignored) and delete it afterwards."""
    monkeypatch.setattr(tts, "REPO_ROOT", ROOT)
    written = []
    yield written
    for path in written:
        (ROOT / path).unlink(missing_ok=True)


def test_live_typed_turn_renders_every_element(page, offline, repo_audio):
    page.chat_input[0].set_value(SCIENCE_KIT).run()
    assert not page.exception, page.exception
    html = _html(page)
    saved = list((offline / "logs" / "traces").glob("*.json"))
    assert len(saved) == 1
    trace = json.loads(saved[0].read_text(encoding="utf-8"))
    TRACE_VALIDATOR.validate(trace)
    repo_audio.append(trace["tts"]["audio_path"])

    assert escape(SCIENCE_KIT) in html and trace["trace_id"] in html                    # transcript, header
    for section in ("Answer", "Spoken summary", "Recommended products", "Comparison", "Sources", "How I got here"):
        assert f'<div class="va-section">{section}</div>' in html
    for step in trace["steps"]:                                                           # agent steps
        assert f'<span class="va-step-node">{step["node"]}</span>' in html
    assert html.count('class="va-card"') == len(trace["answer"]["comparison_table"])
    assert len(page.dataframe) >= 1                                                       # comparison table
    for citation in trace["answer"]["citations"]:                                         # doc_ids / links
        assert escape(citation.get("doc_id") or citation.get("url")) in html or citation["type"] == "live"
    assert escape(trace["tts"]["spoken_text"]) in html
    assert len(page.get("audio")) == 1                                                    # playback


def test_follow_up_turn_keeps_history_and_reset_clears_it(page):
    page.chat_input[0].set_value(SCIENCE_KIT).run()
    page.chat_input[0].set_value("which one is cheapest?").run()
    assert not page.exception, page.exception
    assert page.expander[0].label == "Earlier in this conversation (1)"
    assert page.session_state["turns"][-1]["input"]["history_turns_used"] == 1

    page.button[0].click().run()
    assert page.session_state["turns"] == []
    assert "Ask a question in the bar at the bottom" in _html(page)


def test_agent_failure_shows_an_error_and_keeps_the_page(page, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("tool server went away")

    monkeypatch.setattr(live, "run_typed", boom)
    page.chat_input[0].set_value(SCIENCE_KIT).run()
    assert not page.exception, page.exception
    assert "tool server went away" in page.error[0].value
    assert page.session_state["turns"] == []
