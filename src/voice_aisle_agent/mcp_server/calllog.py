"""Audit log of every MCP tool call: one JSON line per call in $LOG_DIR/mcp_tool_calls.jsonl.

Each record keeps the request, the response (or the error), the UTC timestamp, the latency, the
backend that answered (`source`), and for web.search the source URLs. Logs are git-ignored.
Never write to stdout here: on the stdio transport stdout is the protocol channel.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("voice_aisle_agent.mcp_server")

LOG_FILE_NAME = "mcp_tool_calls.jsonl"
_lock = threading.Lock()


def log_path() -> Path:
    return Path(os.environ.get("LOG_DIR") or "logs") / LOG_FILE_NAME


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def source_urls(response: Any) -> list[str]:
    """URLs cited by a web.search response (empty for other tools or on errors)."""
    if not isinstance(response, dict):
        return []
    return [r["url"] for r in response.get("results", []) if isinstance(r, dict) and "url" in r]


def write_record(record: dict[str, Any]) -> None:
    """Append one record. A logging failure is reported on stderr and never breaks the tool call."""
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _lock, path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:  # pragma: no cover - disk problems only
        logger.error("could not write the tool-call log %s: %s", path, exc)


def read_records(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or log_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
