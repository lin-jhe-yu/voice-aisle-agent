"""An external guard behind `deps.guard`: ProofAgent Nano over MCP, next to the local rule_guard (issue C5).

Off by default. `build_guard(env)` returns a guard only when GUARD_PROVIDER=proofagent and a key is set; `ui/live.py` is the only
place that asks for it. The graph and the nodes are not changed: the guard has the signature `deps.guard` already has,
`guard(direction, text) -> {"action", "reasons"}`.

How the two checks combine:
- The local guard runs first, then the external check always runs too (even after a local BLOCK), so both verdicts are recorded.
- Severity runs from ALLOW through MASK and REVIEW to BLOCK, and the stricter verdict wins. A local BLOCK is never overridden.
- The result keeps the existing shape, with the action only ALLOW or BLOCK (guard_in lets only ALLOW through):
  external ALLOW gives ALLOW; ALLOW_MASKED gives ALLOW with a note (the original text goes on and the masked text is never
  used or stored); NEEDS_REVIEW gives BLOCK; BLOCK gives BLOCK; an action nobody knows gives BLOCK.
- An error, a timeout, an HTTP error (a 429 included), a reply that is not JSON, or no key keeps the local result and adds a reason
  line (GUARD_ON_ERROR=local, the default) or blocks (GUARD_ON_ERROR=closed). The adapter never raises, never retries, never sleeps.
- A text longer than 5000 characters is checked in two parts, the head and the tail (a second call only for such a text), and the
  stricter verdict wins. If a stretch in the middle is still not covered, the trace says so, and GUARD_ON_ERROR=closed blocks.

Transport: one stateless JSON-RPC `tools/call` POST to the base address plus /mcp with urllib (the standard library; no new dependency):
`check_user_message` for the input and `check_reply` for the output. The address must be https, and a redirect is never followed (it
would carry the key to another address). The timeout is urllib's: it applies to each socket operation, not to the whole call. The request and reply shapes follow the MCP client in the
ProofAgent agent-guardrails cookbook (MIT); the code here is written for this repo.

The key is never written to a reason, an error line or a log: every text that leaves this module passes through `_clean`.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping

from voice_aisle_agent.agent.deps import rule_guard

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://nano.proofagent.ai"
DEFAULT_TIMEOUT_S = 3.0
MAX_TEXT_CHARS = 5000        # the account allows about 2000 tokens per call; this stays under it for ordinary English
MAX_REASON_CHARS = 200       # what the service says about itself, as far as it goes into the trace
TOOLS = {"input": "check_user_message", "output": "check_reply"}
SEVERITY = {"ALLOW": 0, "MASK": 1, "REVIEW": 2, "BLOCK": 3}
# The service's actions, as a severity: ALLOW_MASKED is MASK (observed only), NEEDS_REVIEW is REVIEW.
EXTERNAL_SEVERITY = {"ALLOW": "ALLOW", "ALLOW_MASKED": "MASK", "NEEDS_REVIEW": "REVIEW", "BLOCK": "BLOCK"}
SENTENCE_END = re.compile(r"[.!?](?=\s)")

Post = Callable[[str, bytes, Mapping[str, str], float], str]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: urllib would repeat the request with the Authorization header, even for another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_post(url: str, data: bytes, headers: Mapping[str, str], timeout: float) -> str:
    """POST and return the body as text. An HTTP error status (a refused redirect included) raises urllib.error.HTTPError.

    `timeout` is urllib's: it limits each socket operation (connect, each read), not the whole call.
    """
    request = urllib.request.Request(url, data=data, method="POST", headers=dict(headers))
    with _OPENER.open(request, timeout=timeout) as response:      # noqa: S310 (the address is the configured service)
        return response.read().decode("utf-8", errors="replace")


def cut_text(text: str, limit: int = MAX_TEXT_CHARS) -> tuple[str, bool]:
    """The text to send and whether it was cut: at the last sentence end before the limit, else at the limit."""
    if limit >= len(text):
        return text, False
    head = text[:limit]
    ends = [m.end() for m in SENTENCE_END.finditer(head)]
    return (head[: ends[-1]] if ends else head), True


def tail_text(text: str, head_len: int, limit: int = MAX_TEXT_CHARS) -> tuple[str, int]:
    """The part of a cut text that the head did not cover, and how many characters in the middle stay unchecked (0 if none).

    When the head and one more `limit` characters reach the end, the tail starts where the head ended. Otherwise the tail is the
    last `limit` characters, started at a sentence beginning when there is one.
    """
    if len(text) - limit <= head_len:
        return text[head_len:], 0
    tail = text[len(text) - limit:]
    start = next((m.end() for m in SENTENCE_END.finditer(tail)), 0)
    tail = tail[start:].lstrip() if start < len(tail) else tail
    return tail, max(0, len(text) - head_len - len(tail))


def _parse_reply(body: str) -> dict:
    """The structuredContent of a JSON or an event-stream reply. Raises ValueError with a short reason."""
    body = (body or "").strip()
    if not body:
        raise ValueError("empty reply")
    if body.startswith("{"):
        payload = json.loads(body)
    else:
        payload = None
        for line in body.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                candidate = json.loads(line[5:].strip())
            except ValueError:
                continue
            # A notification (log, progress) can come before the response: it has no result or error, so keep reading.
            if not isinstance(candidate, dict) or not ("result" in candidate or "error" in candidate):
                continue
            if "id" in candidate and str(candidate["id"]) != "1":          # the request id is 1
                continue
            payload = candidate
            break
        if payload is None:
            raise ValueError("no response in the event stream")
    if not isinstance(payload, dict):
        raise ValueError("reply is not an object")
    if payload.get("error"):
        raise ValueError("service returned a JSON-RPC error")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise ValueError("reply has no result")
    if result.get("isError"):
        raise ValueError("service reported a tool error")
    content = result.get("structuredContent")
    if not isinstance(content, dict):
        raise ValueError("reply has no structuredContent")
    return content


class ExternalGuard:
    """`guard(direction, text)`: the local verdict and the ProofAgent Nano verdict, combined. See the module docstring."""

    def __init__(self, api_key: str, *, url: str = DEFAULT_URL, timeout_s: float = DEFAULT_TIMEOUT_S, on_error: str = "local",
                 local: Callable[[str, str], dict] = rule_guard, post: Post | None = None):
        self._key = api_key
        self._endpoint = (url or DEFAULT_URL).rstrip("/") + "/mcp"
        self._timeout = timeout_s
        self._closed = on_error == "closed"
        self._local = local
        self._post = post or urllib_post

    def __repr__(self) -> str:
        return f"ExternalGuard(endpoint={self._endpoint!r}, timeout={self._timeout}, on_error={'closed' if self._closed else 'local'!r})"

    # -- text that leaves the module ---------------------------------------------------------------------------------
    def _clean(self, text: Any, limit: int | None = None) -> str:
        """Single line, the key removed (also anything shaped like one), cut to `limit`."""
        text = " ".join(str(text).split())
        if self._key:
            text = text.replace(self._key, "[key]")
        text = re.sub(r"pa_nano_[A-Za-z0-9_\-]+", "[key]", text)
        return text[:limit] if limit else text

    # -- the two verdicts --------------------------------------------------------------------------------------------
    def _local_verdict(self, direction: str, text: str) -> tuple[str, list[str]]:
        try:
            decision = self._local(direction, text)
        except Exception as exc:                          # a broken local guard fails closed, and says so
            return "BLOCK", ["local: BLOCK", f"local guard failed ({type(exc).__name__}): treated as BLOCK"]
        action = decision.get("action") if isinstance(decision, dict) else None
        if action not in ("ALLOW", "BLOCK"):
            return "BLOCK", ["local: BLOCK", f"local guard returned {self._clean(repr(action), 40)}: treated as BLOCK"]
        reasons = [r for r in decision.get("reasons", []) if isinstance(r, str)] if isinstance(decision.get("reasons"), list) else []
        return action, [f"local: {action}", *reasons]

    def _log(self, level: int, tool: str, outcome: str, seconds: float, reason: str = "") -> None:
        """One log line per call: tool, endpoint, outcome, time taken and a reason (all passed through _clean, so never the key)."""
        logger.log(level, "external guard call tool=%s endpoint=%s outcome=%s ms=%.0f reason=%s",
                   tool, self._clean(self._endpoint), outcome, seconds * 1000, self._clean(reason, MAX_REASON_CHARS) or "-")

    def _call_service(self, tool: str, sent: str, part: str = "") -> tuple[str | None, list[str]]:
        """One call to the service: (severity or None when it gave no usable answer, reason lines). `part` names head or tail."""
        tag = f" ({part})" if part else ""
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": {"text": sent}}}).encode()
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        started = time.perf_counter()
        try:
            content = _parse_reply(self._post(self._endpoint, body, headers, self._timeout))
        except urllib.error.HTTPError as exc:
            self._log(logging.WARNING, tool, "error", time.perf_counter() - started, f"HTTP error {exc.code}")
            return None, [f"ProofAgent{tag}: HTTP error {exc.code}"]
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            reason = f"timed out after {self._timeout:g} s" if isinstance(exc, TimeoutError) or "timed out" in str(exc) else f"service unreachable ({type(exc).__name__})"
            self._log(logging.WARNING, tool, "error", time.perf_counter() - started, reason)
            return None, [f"ProofAgent{tag}: {reason}"]
        except Exception as exc:                          # bad JSON, a reply of the wrong shape, anything else
            reason = self._clean(exc, MAX_REASON_CHARS) or type(exc).__name__
            self._log(logging.WARNING, tool, "error", time.perf_counter() - started, reason)
            return None, [f"ProofAgent{tag}: {reason}"]
        seconds = time.perf_counter() - started
        action = content.get("action")
        label = f"ProofAgent Nano (MCP {tool}{', ' + part if part else ''}): {self._clean(action, 40)}, {seconds:.1f} s"
        severity = EXTERNAL_SEVERITY.get(action) if isinstance(action, str) else None
        lines = [label]
        if severity is None:
            lines.append(f"ProofAgent: unknown action {self._clean(repr(action), 40)}: treated as BLOCK")
            self._log(logging.WARNING, tool, "unknown_action", seconds, f"action {self._clean(repr(action), 40)}")
            return "BLOCK", lines
        if severity == "MASK":
            lines.append("ProofAgent: masked text observed, original kept")      # the masked text is never used or stored
        reason = content.get("reason")
        if isinstance(reason, str) and reason.strip():
            lines.append(f"ProofAgent: {self._clean(reason, MAX_REASON_CHARS)}")
        self._log(logging.INFO, tool, severity, seconds, reason if isinstance(reason, str) else "")
        return severity, lines

    def _external_verdict(self, direction: str, text: str) -> tuple[str | None, list[str]]:
        """(severity or None when the service gave no usable answer, reason lines).

        A text over MAX_TEXT_CHARS is sent in two parts, the head and the tail (a second call only then); the stricter verdict wins.
        """
        tool = TOOLS[direction]
        sent, was_cut = cut_text(text)
        if not was_cut:
            return self._call_service(tool, sent)
        lines = [f"ProofAgent: text cut to {MAX_TEXT_CHARS} characters for the check"]
        tail, gap = tail_text(text, len(sent))
        results = [self._call_service(tool, sent, "head")]
        if tail.strip():
            results.append(self._call_service(tool, tail, "tail"))
        for _, part_lines in results:
            lines += part_lines
        if gap:
            lines.append(f"ProofAgent: {gap} characters in the middle of the text were not checked")
        answered = [severity for severity, _ in results if severity is not None]
        severity = max(answered, key=SEVERITY.__getitem__) if answered else None
        if self._closed and severity is not None and (gap or len(answered) < len(results)):
            lines.append("ProofAgent: part of the text was not checked; blocked (GUARD_ON_ERROR=closed)")
            severity = "BLOCK"
        return severity, lines

    # -- the guard -----------------------------------------------------------------------------------------------------
    def __call__(self, direction: str, text: str) -> dict:
        local_action, reasons = self._local_verdict(direction, text)
        if direction not in TOOLS:
            return {"action": local_action, "reasons": reasons}
        if not isinstance(text, str) or not text.strip():
            return {"action": local_action, "reasons": [*reasons, "ProofAgent: empty text, no check"]}
        severity, lines = self._external_verdict(direction, text)
        reasons = [*reasons, *lines]
        if severity is None:                              # no usable answer: the local result, or a block when asked
            if self._closed:
                return {"action": "BLOCK", "reasons": [*reasons, "ProofAgent: no answer; blocked (GUARD_ON_ERROR=closed)"]}
            return {"action": local_action, "reasons": [*reasons[:-1], reasons[-1] + "; local guard used"]}
        strictest = max((local_action, severity), key=SEVERITY.__getitem__)
        return {"action": "BLOCK" if SEVERITY[strictest] >= SEVERITY["REVIEW"] else "ALLOW", "reasons": reasons}


def _timeout(value: str | None) -> float:
    try:
        seconds = float((value or "").strip())
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return seconds if seconds > 0 and seconds == seconds and seconds != float("inf") else DEFAULT_TIMEOUT_S


def build_guard(env: Mapping[str, str], *, post: Post | None = None) -> tuple[ExternalGuard | None, str | None]:
    """(guard, warning). Off unless GUARD_PROVIDER=proofagent; with no key it is a warning and no guard."""
    provider = (env.get("GUARD_PROVIDER") or "").strip().lower()
    if provider in ("", "local"):
        return None, None
    if provider != "proofagent":
        return None, f"GUARD_PROVIDER={provider} is not known (use local or proofagent); the local guard is used."
    key = (env.get("PROOFAGENT_NANO_API_KEY") or "").strip()
    if not key:
        return None, "GUARD_PROVIDER=proofagent but PROOFAGENT_NANO_API_KEY is not set; the local guard is used and no check is sent."
    url = (env.get("PROOFAGENT_NANO_URL") or DEFAULT_URL).strip()
    if not url.lower().startswith("https://"):       # the key goes in a header: never over plain http
        return None, "PROOFAGENT_NANO_URL must start with https://; the local guard is used and no check is sent."
    on_error = (env.get("GUARD_ON_ERROR") or "local").strip().lower()
    guard = ExternalGuard(key, url=url, timeout_s=_timeout(env.get("GUARD_TIMEOUT_S")),
                          on_error="closed" if on_error == "closed" else "local", post=post)
    return guard, None
