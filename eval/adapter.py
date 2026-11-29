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
_WORKER_ERROR_CODES = {"evidence_error", "invalid_request", "turn_error", "worker_error"}


class WorkerTurnError(RuntimeError):
    """A failed turn reported by a worker whose protocol is still healthy."""


def _worker_env(root: Path, worker_log: Path | None = None) -> dict[str, str]:
    # The smoke run uses fixture data over MCP and needs no provider credentials.
    env = {name: os.environ[name] for name in _SYSTEM_ENV if name in os.environ}
    env["VIRTUAL_ENV"] = str(root / ".venv")
    env["PATH"] = str(root / ".venv" / "bin") + os.pathsep + env.get("PATH", os.defpath)
    env["PYTHONPATH"] = str(root / "src")
    env["MCP_BACKEND"] = "fixtures"
    env["LOG_DIR"] = str(worker_log.parent if worker_log else root / "logs")
    return env


def _read_replies(stream, replies) -> None:
    try:
        # Only the thread that reads stdout closes it, after draining the pipe.
        with stream:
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
        self.reader: threading.Thread | None = None
        self.failed = False
        self.log_path: Path | None = None

    def configure_log(self, path: Path) -> None:
        with self.lock:
            if self.process is not None:
                raise RuntimeError("Configure the worker log before starting the worker.")
            # Each evaluation has its own new directory. Never reuse a prior run's log.
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            self.log_path = path.resolve()

    def _start(self) -> None:
        # Standalone callers inherit stderr. A configured run appends across process restarts.
        log = self.log_path.open("ab") if self.log_path is not None else contextlib.nullcontext()
        with log as diagnostics:
            process = subprocess.Popen(
                [str(self.root / ".venv/bin/python"), "-u", str(self.root / "eval/agent_worker.py")],
                cwd=self.root, env=_worker_env(self.root, self.log_path), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=diagnostics, text=True,
                encoding="utf-8", bufsize=1,
            )
        self.process = process
        self.replies = queue.Queue()
        self.reader = threading.Thread(
            target=_read_replies, args=(process.stdout, self.replies), daemon=True
        )
        self.reader.start()

    def _stop(self, *, check_exit: bool = False) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()
        try:
            process.wait(timeout=5 if check_exit else 2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            if self.reader is not None:
                self.reader.join(timeout=2)
                self.reader = None
        if check_exit and process.returncode:
            raise RuntimeError(f"Shopping-agent worker exited with status {process.returncode} during close.")

    def request(self, op: str, **params: Any) -> dict:
        with self.lock:
            if op == "close":
                self.log_path = None
            if op in {"reset", "close"} and self.process is not None and self.process.poll() is not None:
                self._stop(check_exit=op == "close")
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
                try:
                    reply = json.loads(line)
                except ValueError:
                    raise RuntimeError("Shopping-agent worker returned invalid JSON.") from None
                if isinstance(reply, dict) and reply.get("ok") is False:
                    code = reply.get("error")
                    if not isinstance(code, str) or code not in _WORKER_ERROR_CODES:
                        code = "worker_error"
                    if op == "turn":
                        raise WorkerTurnError(f"Shopping-agent turn failed ({code}).")
                    raise RuntimeError(f"Shopping-agent worker could not complete {op} ({code}).")
                if not isinstance(reply, dict) or reply.get("ok") is not True:
                    raise RuntimeError("Shopping-agent worker returned an invalid reply.")
                if op == "turn":
                    response = reply.get("response")
                    if not isinstance(response, dict) or not isinstance(response.get("text"), str):
                        raise RuntimeError("Shopping-agent worker returned an invalid turn.")
                    return response
                if op == "close":
                    # The worker acknowledges the request before its MCP session finishes closing.
                    self._stop(check_exit=True)
                self.failed = False
                return {}
            except WorkerTurnError:
                # The worker consumed the request and sent exactly one framed reply.
                # Let the Harness record this failure and continue the same conversation.
                raise
            except queue.Empty:
                self.failed = True
                self._stop()
                raise TimeoutError(f"Shopping-agent worker timed out during {op}.") from None
            except Exception:
                self.failed = True
                self._stop()
                raise


_worker = _Worker(ROOT)


def configure_worker_log(path: Path) -> None:
    """Capture worker diagnostics in a new private file for this evaluation."""
    _worker.configure_log(path)


def agent(message: str) -> AgentResponse:
    from proofagent_harness import AgentResponse

    return AgentResponse(**_worker.request("turn", message=message))


def reset() -> None:
    """Start a new conversation, preserving the worker and its fixture MCP session."""
    _worker.request("reset")


def close() -> None:
    """Release the shopping graph and the worker process."""
    _worker.request("close")


atexit.register(close)
