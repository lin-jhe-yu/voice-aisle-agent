"""Test the evaluator/agent process boundary without provider or Harness dependencies."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from eval import adapter


@pytest.fixture
def worker(tmp_path):
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    script = tmp_path / "eval/agent_worker.py"
    script.parent.mkdir()
    script.write_text(
        """import json, os, sys
history = []
for line in sys.stdin:
    req = json.loads(line)
    reply = {"ok": True}
    if req["op"] == "turn":
        if req["message"] == "simulate crash":
            sys.exit(1)
        history.append(req["message"])
        if req["message"] == "reject evidence":
            print(json.dumps({"ok": False, "error": "evidence_error"}), flush=True)
            continue
        text = json.dumps(history)
        if req["message"] == "worker settings":
            text = json.dumps([os.environ["MCP_BACKEND"], os.environ["LOG_DIR"]])
        reply["response"] = {"text": text, "tools_called": [], "retrievals": []}
    elif req["op"] == "reset":
        history = []
    print(json.dumps(reply), flush=True)
    if req["op"] == "close":
        if "simulate cleanup failure" in history:
            sys.exit(1)
        break
""",
        encoding="utf-8",
    )
    client = adapter._Worker(tmp_path)
    yield client
    client.request("close")


def test_harness_reset_and_physical_worker_lifetime(worker, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(adapter, "_worker", worker)
    monkeypatch.setitem(sys.modules, "proofagent_harness", SimpleNamespace(AgentResponse=SimpleNamespace))
    assert json.loads(adapter.agent("probe").text) == ["probe"]
    process = worker.process
    adapter.reset()
    assert json.loads(adapter.agent("puzzles").text) == ["puzzles"]
    assert json.loads(adapter.agent("under $20").text) == ["puzzles", "under $20"]
    assert worker.process is process
    reader = worker.reader
    adapter.close()
    assert process.poll() == 0
    assert not reader.is_alive()
    assert process.stdout.closed
    adapter.close()


def test_parallel_requests_do_not_consume_another_turns_reply(worker):
    messages = ["board games", "puzzles", "kits", "figures"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda msg: worker.request("turn", message=msg), messages))
    assert [json.loads(reply["text"])[-1] for reply in replies] == messages


def test_rejected_turn_preserves_worker_and_prior_history(worker):
    first = worker.request("turn", message="science kit under $30")
    process = worker.process
    with pytest.raises(RuntimeError, match="evidence_error"):
        worker.request("turn", message="reject evidence")
    followup = worker.request("turn", message="which is cheaper?")
    assert worker.process is process
    assert json.loads(followup["text"]) == [*json.loads(first["text"]), "reject evidence", "which is cheaper?"]


def test_reset_replaces_worker_that_died_between_requests(worker):
    worker.request("turn", message="old scenario")
    old = worker.process
    old.kill()
    old.wait(timeout=5)
    worker.request("reset")
    assert worker.process is not old
    assert json.loads(worker.request("turn", message="new scenario")["text"]) == ["new scenario"]


def test_crash_requires_explicit_reset(worker):
    with pytest.raises(RuntimeError, match="exited"):
        worker.request("turn", message="simulate crash")
    with pytest.raises(RuntimeError, match="Reset"):
        worker.request("turn", message="follow up")
    worker.request("reset")
    assert worker.request("turn", message="new scenario")["text"] == '["new scenario"]'


def test_close_reports_cleanup_failure_after_acknowledgement(worker):
    worker.request("turn", message="simulate cleanup failure")
    process = worker.process
    with pytest.raises(RuntimeError, match="exited with status 1 during close"):
        worker.request("close")
    assert process.returncode == 1 and process.stdout.closed
    assert worker.request("close") == {}


def test_worker_does_not_inherit_judge_or_unrelated_keys(monkeypatch, tmp_path):
    for name in ["GEMINI_API_KEY", "PROOFAGENT_JUDGE_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY",
                 "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GITHUB_TOKEN"]:
        monkeypatch.setenv(name, "judge-only")
    monkeypatch.setenv("PROOFAGENT_AGENT_API_KEY", "worker-secret")
    monkeypatch.setenv("SEARCH_API_KEY", "search-secret")
    env = adapter._worker_env(tmp_path)
    assert {"judge-only", "worker-secret", "search-secret"}.isdisjoint(env.values())
    assert env["PATH"].split(os.pathsep)[0] == str(tmp_path / ".venv/bin")
    assert str(tmp_path / "src") in env["PYTHONPATH"].split(os.pathsep)


def test_mcp_uses_fixtures_and_audits_to_the_current_run(worker, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_BACKEND", "real")
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "unrelated"))
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    worker.configure_log(run_dir / "worker.log")
    response = worker.request("turn", message="worker settings")
    assert json.loads(response["text"]) == ["fixtures", str(run_dir)]

    worker.request("close")
    response = worker.request("turn", message="worker settings")
    assert json.loads(response["text"]) == ["fixtures", str(tmp_path / "logs")]
