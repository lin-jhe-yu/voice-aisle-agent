"""Live turns for the UI (issue B11): build the agent's backend, run a typed or spoken turn, save the trace.

The page (ui/app.py) calls only these functions, so they are tested without Streamlit:

    backend = build_backend()                       # tools + LLM, once per app process
    conversation = new_conversation(backend)        # one per browser session
    trace = run_typed(conversation, "a puzzle for a 6 year old", speak_answer=True)
    trace = run_spoken(conversation, audio_bytes, "question.wav")
    save_trace(trace)                               # logs/traces/<trace_id>.json

Backend choice, shown on the page so a demo never passes fixture data off as the real catalog:
- Tools: the MCP client (`voice_aisle_agent.mcp_server.client.McpToolClient`, stdio) when it is
  installed and the server starts; otherwise the fixture tools of agent/fakes.py, which search the
  invented products in fixtures/. A failed start is reported, not hidden. The MCP server answers from
  the backend named by MCP_BACKEND (default `fixtures`, the same invented products), so the label
  names that backend and counts it as real data only when it is not `fixtures`.
- LLM: `get_chat_model` when LLM_PROVIDER names a real provider and every role's settings load;
  otherwise None, and the nodes run their rules. A settings problem is reported, never a key.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.external_guard import build_guard
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch
from voice_aisle_agent.voice.pipeline import speak, voice_turn

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a")   # the formats of docs/contracts/voice_interface.md

TOOLS_MCP = "MCP server (stdio), backend: {backend}"
TOOLS_FIXTURES = "Fixture tools: invented products from fixtures/, canned web results"
MCP_FIXTURE_BACKEND = "fixtures"   # the MCP server's default MCP_BACKEND (mcp_server/server.py)
LLM_RULES = "No LLM: rule-based nodes"


@dataclass
class Backend:
    """What the agent runs on, and the labels and warnings the page shows about it."""

    deps: Dependencies
    tools_label: str
    llm_label: str
    live_tools: bool   # True when the tools answer from real data, not from fixtures/
    warnings: list[str] = field(default_factory=list)
    close: Callable[[], None] = lambda: None


# ---------------------------------------------------------------------------
# Backend
# ---------------------------------------------------------------------------


def _start_mcp_tools() -> tuple[Any | None, str | None]:
    """Start the MCP client. Returns (client, None), or (None, reason) when it is missing or fails."""
    try:
        from voice_aisle_agent.mcp_server.client import McpToolClient
    except ImportError:
        return None, None   # the client is not in this checkout yet: fixture tools, without a warning
    client = McpToolClient()
    try:
        client.__enter__()
    except Exception as exc:  # no index, missing dependency, server crash: the page says so and uses fixtures
        logger.warning("MCP tool server did not start: %s", exc, exc_info=True)
        return None, f"The MCP tool server did not start ({type(exc).__name__}: {exc}); using fixture tools."
    return client, None


def _llm_choice(env: Mapping[str, str]) -> tuple[Callable[[str], Any] | None, str, str | None]:
    """Returns (llm factory or None, label, warning or None)."""
    from voice_aisle_agent.agent.llm import ROLES, LLMConfigError, get_chat_model, load_settings

    provider = (env.get("LLM_PROVIDER") or "fake").lower()
    if provider == "fake":
        return None, LLM_RULES, None
    try:
        models = sorted({f"{s.provider} {s.model}" for s in (load_settings(role, env) for role in ROLES)})
    except LLMConfigError as exc:
        # The message names environment variables, never their values.
        return None, LLM_RULES, f"LLM settings are incomplete ({exc}); the nodes use their rules."
    return get_chat_model, "LLM: " + ", ".join(models), None


def mcp_backend(env: Mapping[str, str]) -> str:
    """The backend the MCP server answers from; the client forwards MCP_* variables to the server."""
    return (env.get("MCP_BACKEND") or MCP_FIXTURE_BACKEND).strip().lower()


def build_backend(env: Mapping[str, str] | None = None, *, use_mcp: bool = True, allow_external_guard: bool = True) -> Backend:
    """Choose the tools and the LLM for live turns. Never raises for a missing piece; it falls back and warns.

    `allow_external_guard=False` never builds the external guard, whatever the environment says (the evaluation passes it).
    """
    env = os.environ if env is None else env
    warnings: list[str] = []

    client, problem = _start_mcp_tools() if use_mcp else (None, None)
    if problem:
        warnings.append(problem)
    if client is not None:
        rag_search, web_search = client.rag_search, client.web_search
        backend_name = mcp_backend(env)
        tools_label = TOOLS_MCP.format(backend=backend_name)
        if backend_name == MCP_FIXTURE_BACKEND:
            tools_label += " (invented products from fixtures/)"
        live_tools = backend_name != MCP_FIXTURE_BACKEND
        close = lambda: client.__exit__(None, None, None)  # noqa: E731
    else:
        rag_search, web_search = FakeRagSearch(), FakeWebSearch()
        tools_label, live_tools = TOOLS_FIXTURES, False
        close = lambda: None  # noqa: E731

    llm, llm_label, llm_problem = _llm_choice(env)
    if llm_problem:
        warnings.append(llm_problem)

    # Only here, and only when GUARD_PROVIDER=proofagent: the external guard next to the local one. The default stays rule_guard.
    guard, guard_warning = build_guard(env) if allow_external_guard else (None, None)
    if guard_warning:
        warnings.append(guard_warning)
    guard_args = {} if guard is None else {"guard": guard}

    backend = Backend(deps=Dependencies(rag_search=rag_search, web_search=web_search, llm=llm, **guard_args),
                      tools_label=tools_label, llm_label=llm_label, live_tools=live_tools,
                      warnings=warnings, close=close)
    logger.info("ui backend: tools=%s llm=%s warnings=%d", tools_label, llm_label, len(warnings))
    return backend


def new_conversation(backend: Backend) -> Conversation:
    """A fresh conversation (empty history) on the shared backend."""
    return Conversation(backend.deps)


# ---------------------------------------------------------------------------
# Turns
# ---------------------------------------------------------------------------


def run_typed(conversation: Conversation, text: str, *, speak_answer: bool = True) -> dict[str, Any]:
    """One typed turn. With `speak_answer`, the spoken summary is also synthesized so the page can play it."""
    trace = conversation.ask(text.strip())
    return speak(trace) if speak_answer else trace


def audio_suffix(filename: str | None) -> str:
    """The file extension to keep for an uploaded or recorded clip; the recorder sends WAV without a name."""
    suffix = Path(filename or "").suffix.lower()
    if suffix and suffix not in AUDIO_SUFFIXES:
        raise ValueError(f"Unsupported audio format {suffix!r}; use one of {', '.join(AUDIO_SUFFIXES)}.")
    return suffix or ".wav"


def run_spoken(conversation: Conversation, audio: bytes, filename: str | None = None) -> dict[str, Any]:
    """One spoken turn from recorded or uploaded audio bytes.

    The clip is written to a temporary file for the speech recognizer and deleted right after. Raises
    AudioInputError (bad audio, no words) before the agent runs, so no turn is used up.
    """
    suffix = audio_suffix(filename)
    with tempfile.TemporaryDirectory(prefix="voice-aisle-") as folder:
        path = Path(folder) / f"question{suffix}"
        path.write_bytes(audio)
        return voice_turn(conversation, str(path))


def trace_dir(env: Mapping[str, str] | None = None) -> Path:
    """Where live traces are saved: $LOG_DIR/traces (default logs/traces; logs/ is git-ignored)."""
    env = os.environ if env is None else env
    folder = Path(env.get("LOG_DIR") or "logs") / "traces"
    return folder if folder.is_absolute() else REPO_ROOT / folder


def save_trace(trace: dict[str, Any], folder: Path | None = None) -> Path:
    """Write the trace as JSON so the turn can be replayed and inspected later. Returns the path."""
    folder = folder or trace_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{trace['trace_id']}.json"
    path.write_text(json.dumps(trace, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
