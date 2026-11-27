"""Client-side rate limit and query budget for web.search (issue B2).

Two limits protect the one shared Serper key (decision 001):
1. A token bucket: at most `per_minute` upstream calls per rolling minute, with bursts up to `burst`.
   Exceeding it raises RateLimitExceeded (the agent gets an error result and can retry later); the
   server does not block, so a voice turn never hangs on the limiter.
2. A query budget: a persistent counter of upstream calls in $LOG_DIR/web_search_usage.json. When
   `max_queries` is reached, calls are refused until someone raises the budget on purpose.

Cache hits consume neither.
"""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path


class RateLimitExceeded(RuntimeError):
    """Too many upstream calls in the current window, or the query budget is used up."""


class TokenBucket:
    def __init__(self, per_minute: float, burst: int | None = None, clock: Callable[[], float] = time.monotonic):
        if per_minute <= 0:
            raise ValueError("per_minute must be positive")
        self.rate_per_s = per_minute / 60.0
        self.capacity = float(burst if burst is not None else max(1, int(per_minute)))
        self._tokens = self.capacity
        self._clock = clock
        self._last = clock()
        self._lock = threading.Lock()

    def try_acquire(self) -> float:
        """Take one token. Returns 0 on success, otherwise the seconds until a token is free."""
        with self._lock:
            now = self._clock()
            self._tokens = min(self.capacity, self._tokens + (now - self._last) * self.rate_per_s)
            self._last = now
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0.0
            return (1.0 - self._tokens) / self.rate_per_s

    def acquire(self) -> None:
        wait_s = self.try_acquire()
        if wait_s > 0:
            raise RateLimitExceeded(f"web.search rate limit reached; retry in {wait_s:.1f} s")


class QueryBudget:
    """Persistent count of upstream queries, refused beyond `max_queries` (None = no limit)."""

    def __init__(self, path: Path, max_queries: int | None):
        self.path = Path(path)
        self.max_queries = max_queries
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"total": 0, "by_date": {}}

    @property
    def used(self) -> int:
        with self._lock:
            return int(self._read().get("total", 0))

    def check(self) -> None:
        if self.max_queries is not None and self.used >= self.max_queries:
            raise RateLimitExceeded(
                f"web.search query budget used up ({self.used} of {self.max_queries}, "
                "WEB_SEARCH_MAX_QUERIES); answers fall back to private data"
            )

    def record(self) -> int:
        """Count one upstream query; returns the new total."""
        with self._lock:
            usage = self._read()
            today = datetime.now(timezone.utc).date().isoformat()
            usage["total"] = int(usage.get("total", 0)) + 1
            usage.setdefault("by_date", {})[today] = int(usage["by_date"].get(today, 0)) + 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(usage, indent=2), encoding="utf-8")
            return usage["total"]
