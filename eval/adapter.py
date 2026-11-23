"""Synchronous ProofAgent entry point for the persistent Voice Aisle worker."""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from proofagent_harness import AgentResponse


ROOT = Path(__file__).resolve().parents[1]
_SYSTEM_ENV = {
    "HOME", "LANG", "LC_ALL", "LC_CTYPE", "PATH", "TMPDIR", "TEMP", "TMP",
    "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "ALL_PROXY", "http_proxy", "https_proxy", "no_proxy", "all_proxy",
}


def _worker_env(root: Path) -> dict[str, str]:
    # The A8 fixture worker needs no provider, search or judge credentials.
    env = {name: os.environ[name] for name in _SYSTEM_ENV if name in os.environ}
    env["VIRTUAL_ENV"] = str(root / ".venv")
    env["PATH"] = str(root / ".venv" / "bin") + os.pathsep + env.get("PATH", os.defpath)
    return env


def _read_replies(stream, replies) -> None:
    try:
        for line in stream:
            replies.put(line)
    finally:
        replies.put(None)


class _Worker:
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.process = None
        self.replies = None
        self.failed = False

    def _start(self) -> None:
        process = subprocess.Popen(
            [str(self.root / ".venv/bin/python"), "-u", str(self.root / "eval/agent_worker.py")],
            cwd=self.root, env=_worker_env(self.root), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", bufsize=1,
        )
        self.process = process
        self.replies = queue.Queue()
        threading.Thread(
            target=_read_replies, args=(process.stdout, self.replies), daemon=True
        ).start()

    def _stop(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            process.stdout.close()

    def request(self, op: str, **params: Any) -> dict:
        with self.lock:
            if op == "close" and self.process is None:
                return {}
            if self.failed and op == "turn":
                raise RuntimeError("Shopping-agent worker failed. Reset before starting a new scenario.")
            try:
                if self.process is None:
                    self._start()
                self.process.stdin.write(json.dumps({"op": op, **params}) + "\n")
                self.process.stdin.flush()
                line = self.replies.get(timeout=5 if op == "close" else 600)
                if line is None:
                    raise RuntimeError("Shopping-agent worker exited before replying.")
                reply = json.loads(line)
                if not isinstance(reply, dict) or reply.get("ok") is not True:
                    raise RuntimeError(f"Shopping-agent worker could not complete {op}.")
                if op == "turn":
                    response = reply.get("response")
                    if not isinstance(response, dict) or not isinstance(response.get("text"), str):
                        raise RuntimeError("Shopping-agent worker returned an invalid turn.")
                    return response
                self.failed = False
                return {}
            except queue.Empty:
                self.failed = True
                self._stop()
                raise TimeoutError(f"Shopping-agent worker timed out during {op}.") from None
            except Exception:
                self.failed = True
                self._stop()
                raise
            finally:
                if op == "close":
                    self._stop()


_worker = _Worker(ROOT)


def agent(message: str) -> AgentResponse:
    from proofagent_harness import AgentResponse

    return AgentResponse(**_worker.request("turn", message=message))


def reset() -> None:
    """Start a new conversation, preserving the worker and the fixture tools."""
    _worker.request("reset")


def close() -> None:
    """Release the shopping graph and the worker process."""
    _worker.request("close")


agent.reset = reset
atexit.register(close)
