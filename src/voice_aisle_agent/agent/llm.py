"""Provider-agnostic chat model layer (issue A9).

Every agent node asks for a model by *role* and gets the same small interface back, so the
provider (Gemini, OpenAI, Anthropic, or a fake for tests) is chosen by environment variables only.

    model = get_chat_model("router")
    reply = model.generate([{"role": "user", "content": "..."}], response_schema=ROUTER_SCHEMA)
    reply.text, reply.parsed, reply.tool_calls, reply.usage, reply.model_id

Design rules:
- Roles: router, planner, reconciler, answerer, critic. Each role can override the model and the
  thinking level (LLM_MODEL_ANSWERER=...), so cheap nodes and strong nodes can differ.
- Uses the official provider SDKs directly (no LiteLLM): a smaller dependency surface for the
  machines that hold the API keys. SDKs are imported lazily, only for the provider in use.
- Every call reports the provider, the model id the provider actually answered with, token usage,
  and latency, so the trace can record them and silent model changes are visible.
- Retries with backoff on rate limits (429), server errors, and timeouts, all inside one time budget per
  generate() call (LLM_DEADLINE_S): the throttle wait, every attempt (its timeout is the smaller of
  LLM_TIMEOUT_S and the time left), every backoff, and the one JSON repair request draw on it, and
  latency_ms covers all of them. A deadline expiry raises LLMCallError with "deadline" in the message
  and status None. Optional client-side requests-per-minute throttle.
- Token fields: output_tokens counts all billed output tokens including thinking tokens;
  thinking_tokens is the part of output_tokens spent on thinking (0 when unknown).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

ROLES = ("router", "planner", "reconciler", "answerer", "critic")
PROVIDERS = ("fake", "gemini", "openai", "anthropic")
KEY_ENV = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}

Message = dict  # {"role": "system" | "user" | "assistant", "content": str}
ToolSpec = dict  # {"name": str, "description": str, "parameters": <JSON Schema object>}


# --------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------
class LLMError(Exception):
    """Base class for errors raised by this module."""


class LLMConfigError(LLMError):
    """Missing or invalid configuration (provider, model, key, number)."""


class LLMCallError(LLMError):
    """A provider call failed for good (not retryable, or retries exhausted)."""

    def __init__(self, message: str, *, status: int | None = None, attempts: int = 1, last_status: int | None = None):
        super().__init__(message)
        self.status = status  # HTTP status of the failure; None for a deadline expiry
        self.attempts = attempts
        self.last_status = last_status  # status of the last provider error seen before a deadline expiry


class StructuredOutputError(LLMError):
    """The model did not return valid JSON even after one repair attempt."""


# --------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class LLMSettings:
    provider: str = "fake"
    model: str = ""
    thinking: str | None = None  # provider-specific level such as "low"; None keeps the provider default
    max_output_tokens: int = 1024
    timeout_s: float = 60.0
    max_retries: int = 4
    deadline_s: float = 90.0  # total time budget for one call including retries; 0 disables it
    requests_per_minute: int = 0  # 0 disables the client-side throttle
    extra: Mapping[str, Any] = field(default_factory=dict)  # provider-specific request parameters
    api_key: str | None = field(default=None, repr=False)  # never printed


def _env_value(env: Mapping[str, str], name: str, role: str | None) -> str | None:
    """Read NAME_ROLE first (when a role is given), then NAME. Empty strings count as unset."""
    if role:
        value = env.get(f"{name}_{role.upper()}")
        if value not in (None, ""):
            return value
    value = env.get(name)
    return value if value not in (None, "") else None


def _number(env: Mapping[str, str], name: str, role: str | None, default, cast):
    raw = _env_value(env, name, role)
    if raw is None:
        return default
    try:
        return cast(raw)
    except ValueError as exc:
        raise LLMConfigError(f"{name} must be a number, got {raw!r}") from exc


def _api_key(env: Mapping[str, str], provider: str, role: str) -> str:
    """The key for one role: <PROVIDER>_API_KEY_<ROLE>, then <PROVIDER>_API_KEY, then LLM_API_KEY.

    A role never reads another role's key. Empty strings count as unset. The error names the
    variables and never contains a value.
    """
    names = [f"{KEY_ENV[provider]}_{role.upper()}", KEY_ENV[provider], "LLM_API_KEY"]
    for name in names:
        value = env.get(name)
        if value not in (None, ""):
            return value
    raise LLMConfigError(f"Set one of {', '.join(names)} for provider {provider!r} and role {role!r}")


def load_settings(role: str, env: Mapping[str, str] | None = None) -> LLMSettings:
    """Build the settings for one role from environment variables (see .env.example)."""
    if role not in ROLES:
        raise LLMConfigError(f"Unknown role {role!r}; use one of {', '.join(ROLES)}")
    env = os.environ if env is None else env

    provider = (_env_value(env, "LLM_PROVIDER", role) or "fake").lower()
    if provider not in PROVIDERS:
        raise LLMConfigError(f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}, got {provider!r}")

    model = _env_value(env, "LLM_MODEL", role) or ""
    if provider != "fake" and not model:
        raise LLMConfigError(f"Set LLM_MODEL (or LLM_MODEL_{role.upper()}) for provider {provider!r}")

    api_key = None
    if provider != "fake":
        api_key = _api_key(env, provider, role)

    extra: dict = {}
    raw_extra = _env_value(env, "LLM_EXTRA_JSON", role)
    if raw_extra:
        try:
            extra = json.loads(raw_extra)
        except json.JSONDecodeError as exc:
            raise LLMConfigError(f"LLM_EXTRA_JSON is not valid JSON: {exc}") from exc
        if not isinstance(extra, dict):
            raise LLMConfigError("LLM_EXTRA_JSON must be a JSON object")

    return LLMSettings(
        provider=provider,
        model=model,
        thinking=_env_value(env, "LLM_THINKING", role),
        max_output_tokens=_number(env, "LLM_MAX_OUTPUT_TOKENS", role, 1024, int),
        timeout_s=_number(env, "LLM_TIMEOUT_S", role, 60.0, float),
        max_retries=_number(env, "LLM_MAX_RETRIES", role, 4, int),
        deadline_s=_number(env, "LLM_DEADLINE_S", role, 90.0, float),
        requests_per_minute=_number(env, "LLM_RPM", role, 0, int),
        extra=extra,
        api_key=api_key,
    )


# --------------------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------------------
@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0  # includes thinking tokens
    thinking_tokens: int = 0


@dataclass
class ToolCall:
    name: str
    arguments: dict
    id: str | None = None


@dataclass
class LLMResponse:
    text: str
    parsed: Any = None  # parsed JSON when response_schema was given
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    provider: str = ""
    model_id: str = ""  # what the provider actually answered with
    latency_ms: int = 0
    finish_reason: str = ""
    attempts: int = 1

    def to_trace(self) -> dict:
        """Compact record for the trace (one per LLM call)."""
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "input_tokens": self.usage.input_tokens,
            "output_tokens": self.usage.output_tokens,
            "thinking_tokens": self.usage.thinking_tokens,
            "latency_ms": self.latency_ms,
            "attempts": self.attempts,
            "finish_reason": self.finish_reason,
            "outcome": "ok",          # a call that failed is recorded by its caller with outcome "error" (trace.schema.json)
        }


def call_entry(reply):
    """The llm_calls entry of a reply that came back (reply.to_trace()), or None when it cannot be built.

    The reply is still good: only a failed generate() is a failed call, so the caller keeps the reply and records no entry for it.
    """
    try:
        return reply.to_trace()
    except Exception:
        return None


def drop_unrecorded(llm_calls: list, prompt, errors: list, role: str):
    """(llm_calls, prompt, errors) without the None entries that call_entry gave, and with one error line saying so.

    A step with a prompt needs a call entry (trace.schema.json), so the prompt goes too when no entry is left.
    """
    if None not in llm_calls:
        return llm_calls, prompt, errors
    kept = [c for c in llm_calls if c is not None]
    line = f"{role}: a model reply came back but its call could not be recorded; the reply was used"
    return kept, (prompt if kept else None), [*errors, line]


def failed_call(model, exc: BaseException, started: float) -> dict:
    """The llm_calls entry for a call that failed, in the contract format of trace.schema.json (#83, #91).

    outcome "error", the error type, http_status (null without an HTTP response) and last_http_status (the last provider status seen before a
    deadline), the REQUESTED provider and model, the latency since `started` (time.perf_counter() before the call), the attempts, and no
    finish_reason. A StructuredOutputError counts two attempts (the request and one repair). Token counts are added only when the exception
    carries usage (a response came back): all three or none. The caller records the prompt name and version with it (rule 7).
    """
    is_call_error = isinstance(exc, LLMCallError)
    call = {
        "provider": str(getattr(model, "provider", "") or "unknown"),
        "model_id": str(getattr(getattr(model, "settings", None), "model", "") or "unknown"),
        "latency_ms": max(0, int((time.perf_counter() - started) * 1000)),
        "attempts": max(1, exc.attempts) if is_call_error else (2 if isinstance(exc, StructuredOutputError) else 1),
        "outcome": "error",
        "error_type": type(exc).__name__,
        "http_status": exc.status if is_call_error else None,
        "last_http_status": exc.last_status if is_call_error else None,
    }
    usage = getattr(exc, "usage", None)
    counts = [getattr(usage, name, None) for name in ("input_tokens", "output_tokens", "thinking_tokens")]
    if all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts):
        call.update(input_tokens=counts[0], output_tokens=counts[1], thinking_tokens=counts[2])
    return call


# --------------------------------------------------------------------------------------
# Call listeners (for logging and token accounting)
# --------------------------------------------------------------------------------------
_listeners: list[Callable[[str, LLMResponse], None]] = []


def add_call_listener(listener: Callable[[str, LLMResponse], None]) -> None:
    """Register a function called as listener(role, response) after every successful call."""
    _listeners.append(listener)


def clear_call_listeners() -> None:
    _listeners.clear()


class UsageTracker:
    """In-memory token accounting. Register with add_call_listener(tracker)."""

    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.by_model: dict[str, int] = {}

    def __call__(self, role: str, response: LLMResponse) -> None:
        self.calls += 1
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        self.by_model[response.model_id] = self.by_model.get(response.model_id, 0) + 1


# --------------------------------------------------------------------------------------
# Retry and throttle
# --------------------------------------------------------------------------------------
_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}
_RETRYABLE_NAME_HINTS = ("timeout", "connection", "connect", "overloaded", "ratelimit", "unavailable")


def classify_error(exc: BaseException) -> tuple[bool, float | None, int | None]:
    """Return (retryable, retry_after_seconds, status) for an exception raised by an SDK."""
    status = None
    for attr in ("status_code", "code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            status = value
            break
    retry_after = None
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is not None:
        try:
            raw = headers.get("retry-after")
            if raw is not None:
                retry_after = float(raw)
        except (TypeError, ValueError):
            retry_after = None
    name = type(exc).__name__.lower()
    retryable = (status in _RETRYABLE_STATUS) or any(hint in name for hint in _RETRYABLE_NAME_HINTS)
    return retryable, retry_after, status


class _Throttle:
    """Keeps calls at least 60 / rpm seconds apart. rpm=0 means no throttling.

    The throttle is shared by every role and every thread (see _shared_throttle), so the read of the next free slot and the
    booking of it happen together under one lock: reserve() says how long the caller must wait and books the slot in the
    same step. The caller sleeps outside the lock, so a waiting call never blocks another role's reserve() or delay().
    delay() and claim() are the same two halves for callers that want them apart.
    """

    def __init__(self, rpm: int, clock: Callable[[], float]):
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self.clock = clock
        self._next_allowed = 0.0
        self._lock = threading.Lock()

    def _delay(self) -> float:
        if not self.interval:
            return 0.0
        return max(0.0, self._next_allowed - self.clock())

    def _claim(self) -> None:
        if self.interval:
            self._next_allowed = max(self.clock(), self._next_allowed) + self.interval

    def delay(self) -> float:
        with self._lock:
            return self._delay()

    def claim(self) -> None:
        with self._lock:
            self._claim()

    def reserve(self, max_wait: float | None = None) -> float | None:
        """Book the next slot and return the seconds to wait before using it; None (nothing booked) when the wait is max_wait or more."""
        with self._lock:
            wait = self._delay()
            if max_wait is not None and wait >= max_wait:
                return None
            self._claim()
            return wait


# One throttle per provider, credential and rate, shared by every model built with them: each role (and each live turn) builds its own
# model, so a throttle inside the model would never space two calls. The key holds a short hash of the credential, never its text.
_throttles: dict[tuple, _Throttle] = {}


def _shared_throttle(settings: LLMSettings, clock: Callable[[], float]) -> _Throttle:
    credential = hashlib.sha256(settings.api_key.encode()).hexdigest()[:12] if settings.api_key else ""
    key = (settings.provider, credential, settings.requests_per_minute, id(clock))        # a model on its own clock never shares with another
    return _throttles.setdefault(key, _Throttle(settings.requests_per_minute, clock))


def reset_throttles() -> None:
    """Forget every shared throttle (tests call this before and after each test)."""
    _throttles.clear()


# --------------------------------------------------------------------------------------
# Base model
# --------------------------------------------------------------------------------------
class ChatModel:
    """Common behavior: throttle, retry with backoff, structured-output repair, listeners."""

    provider = ""

    def __init__(
        self,
        settings: LLMSettings,
        role: str = "answerer",
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rand: Callable[[], float] = random.random,
    ):
        self.settings = settings
        self.role = role
        self._sleep, self._clock, self._rand = sleep, clock, rand
        self._throttle = _shared_throttle(settings, clock)

    # -- to be implemented by providers ------------------------------------------------
    def _call_once(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolSpec] | None,
        schema: dict | None,
        timeout_s: float | None = None,
    ) -> LLMResponse:
        """One provider request. timeout_s is the most this request may take (None: the configured timeout)."""
        raise NotImplementedError

    # -- public API ----------------------------------------------------------------------
    def generate(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] | None = None,
        response_schema: dict | None = None,
    ) -> LLMResponse:
        """One model turn. With response_schema the reply is JSON, parsed into .parsed.

        LLM_DEADLINE_S is one budget for the whole call: the throttle wait, every attempt, every backoff,
        and the JSON repair all draw on what is left of it. latency_ms covers all of that.
        """
        started = self._clock()
        budget = self.settings.deadline_s
        deadline = started + budget if budget and budget > 0 else None
        reply = self._with_retries(messages, tools, response_schema, deadline)
        if response_schema is not None and not reply.tool_calls:
            reply = self._parse_with_repair(reply, messages, tools, response_schema, deadline)
        reply.latency_ms = int((self._clock() - started) * 1000)
        for listener in list(_listeners):
            listener(self.role, reply)
        return reply

    # -- internals -----------------------------------------------------------------------
    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        delay = min(30.0, 1.0 * (2**attempt))
        delay += delay * 0.25 * self._rand()
        if retry_after is not None:
            delay = max(delay, min(retry_after, 60.0))
        return delay

    def _remaining(self, deadline: float | None) -> float | None:
        return None if deadline is None else deadline - self._clock()

    def _deadline_error(self, why: str, attempts: int, last_error: BaseException | None, last_status: int | None):
        text = f"{self.provider} call gave up after {attempts} attempt(s): the {self.settings.deadline_s:g}s deadline {why}."
        if last_error is not None:
            text += f" Last error: {type(last_error).__name__}: {last_error}"
        error = LLMCallError(text, status=None, attempts=attempts, last_status=last_status)
        error.__cause__ = last_error
        return error

    def _with_retries(self, messages, tools, schema, deadline: float | None, max_retries: int | None = None) -> LLMResponse:
        if max_retries is None:
            max_retries = max(0, self.settings.max_retries)
        attempt = 0
        last_error: BaseException | None = None
        last_status: int | None = None
        while True:
            remaining = self._remaining(deadline)
            wait = self._throttle.reserve(remaining)  # reads and books the slot under the throttle's lock; None: no time for it
            if wait is None:
                raise self._deadline_error("leaves no time for the next request", attempt, last_error, last_status)
            if wait > 0:
                self._sleep(wait)
                remaining = self._remaining(deadline)
                if remaining is not None and remaining <= 0:  # the sleep woke up late: no time left to send anything
                    raise self._deadline_error("passed while waiting for the rate limit", attempt, last_error, last_status)
            timeout = self.settings.timeout_s if remaining is None else min(self.settings.timeout_s, remaining)
            try:
                reply = self._call_once(messages, tools, schema, timeout_s=timeout)
            except LLMError:
                raise
            except Exception as exc:  # SDK exceptions differ per provider; classify by status and name
                retryable, retry_after, status = classify_error(exc)
                if not retryable or attempt >= max_retries:
                    raise LLMCallError(
                        f"{self.provider} call failed after {attempt + 1} attempt(s): {type(exc).__name__}: {exc}",
                        status=status,
                        attempts=attempt + 1,
                    ) from exc
                last_error, last_status = exc, status
                delay = self._backoff(attempt, retry_after)
                remaining = self._remaining(deadline)
                if remaining is not None and delay >= remaining:
                    raise self._deadline_error("would be exceeded by another retry", attempt + 1, exc, status)
                self._sleep(delay)
                attempt += 1
                continue
            reply.provider = reply.provider or self.provider
            reply.attempts = attempt + 1
            return reply

    def _parse_with_repair(self, reply, messages, tools, schema, deadline: float | None) -> LLMResponse:
        try:
            reply.parsed = _loads_json(reply.text)
            return reply
        except ValueError:
            pass
        repair = list(messages) + [
            {"role": "assistant", "content": reply.text},
            {"role": "user", "content": "Your last reply was not valid JSON. Reply again with only the JSON object that matches the schema."},
        ]
        # One repair request that shares the caller's deadline: no retries, and no fresh budget.
        second = self._with_retries(repair, tools, schema, deadline, max_retries=0)
        try:
            second.parsed = _loads_json(second.text)
        except ValueError as exc:
            raise StructuredOutputError(f"{self.provider} did not return valid JSON after one repair attempt") from exc
        # Count both attempts' tokens so cost accounting stays honest.
        second.usage = Usage(
            input_tokens=second.usage.input_tokens + reply.usage.input_tokens,
            output_tokens=second.usage.output_tokens + reply.usage.output_tokens,
            thinking_tokens=second.usage.thinking_tokens + reply.usage.thinking_tokens,
        )
        second.attempts += reply.attempts
        return second


def _loads_json(text: str) -> Any:
    """Parse JSON, tolerating a Markdown code fence around it."""
    stripped = (text or "").strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
    try:
        return json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ValueError(str(exc)) from exc


def _split_system(messages: Sequence[Message]) -> tuple[str, list[Message]]:
    """Separate system text from the conversation (Gemini and Anthropic take it as a separate field)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    return system, rest


# --------------------------------------------------------------------------------------
# Fake model (tests and offline development)
# --------------------------------------------------------------------------------------
def example_from_schema(schema: Mapping[str, Any]) -> Any:
    """A minimal value that satisfies the common parts of a JSON Schema (used by the fake model)."""
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), kind[0])
    if kind == "object":
        props = schema.get("properties", {})
        required = schema.get("required", list(props))
        return {k: example_from_schema(props[k]) for k in required if k in props}
    if kind == "array":
        return []
    if kind == "string":
        return ""
    if kind in ("number", "integer"):
        return schema.get("minimum", 0)
    if kind == "boolean":
        return False
    return None


class FakeChatModel(ChatModel):
    """Deterministic stand-in. No network, no key, no cost.

    script: a list consumed in order, or a callable(messages, tools, schema) -> str | dict | list[ToolCall].
    A str is returned as text, a dict is returned as JSON text, a list of ToolCall becomes tool calls.
    Without a script it answers "[fake <role>] <last user message>" and, when a schema is given,
    a minimal object that satisfies the schema's required fields.
    Every call is recorded in .calls as (messages, tools, schema).
    """

    provider = "fake"

    def __init__(self, settings: LLMSettings | None = None, role: str = "answerer", script=None, **kwargs):
        super().__init__(settings or LLMSettings(provider="fake"), role, **kwargs)
        self.script = script
        self.calls: list[tuple] = []
        self.timeouts: list[float | None] = []  # the timeout each call was given

    def _call_once(self, messages, tools, schema, timeout_s=None) -> LLMResponse:
        self.calls.append((list(messages), tools, schema))
        self.timeouts.append(timeout_s)
        item = None
        if callable(self.script):
            item = self.script(messages, tools, schema)
        elif isinstance(self.script, list) and self.script:
            item = self.script.pop(0)
        if item is None:
            if schema is not None:
                item = example_from_schema(schema)
            else:
                last_user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
                item = f"[fake {self.role}] {last_user[:80]}"
        text, calls = "", []
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            text = item
        elif isinstance(item, dict):
            text = json.dumps(item)
        elif isinstance(item, list):
            calls = list(item)
        words = sum(len(m["content"].split()) for m in messages)
        return LLMResponse(
            text=text,
            tool_calls=calls,
            usage=Usage(input_tokens=words, output_tokens=len(text.split())),
            provider="fake",
            model_id=self.settings.model or "fake-model",
            finish_reason="stop",
        )


_fake_registry: dict[str, ChatModel] = {}


def install_fake(role: str, model: ChatModel) -> None:
    """Make get_chat_model(role) return this fake (for tests that script a role's answers)."""
    _fake_registry[role] = model


def reset_fakes() -> None:
    _fake_registry.clear()


# --------------------------------------------------------------------------------------
# Gemini (google-genai)
# --------------------------------------------------------------------------------------
class GeminiChatModel(ChatModel):
    provider = "gemini"

    def __init__(self, settings: LLMSettings, role: str = "answerer", *, client=None, **kwargs):
        super().__init__(settings, role, **kwargs)
        self._client = client

    def _get_client(self):
        if self._client is None:
            try:
                from google import genai
            except ImportError as exc:
                raise LLMConfigError("Install the Gemini SDK: pip install -e '.[gemini]'") from exc
            self._client = genai.Client(api_key=self.settings.api_key)
        return self._client

    def _build_config(self, system: str, tools, schema, timeout_s: float | None = None):
        from google.genai import types

        s = self.settings
        params: dict[str, Any] = {
            "max_output_tokens": s.max_output_tokens,
            "http_options": types.HttpOptions(
                timeout=max(1, math.ceil((s.timeout_s if timeout_s is None else timeout_s) * 1000)),  # milliseconds, never 0
                # Switch off the SDK's own retries: this layer retries and counts every attempt itself.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        }
        if system:
            params["system_instruction"] = system
        if s.thinking:
            params["thinking_config"] = types.ThinkingConfig(thinking_level=s.thinking.upper())
        if schema is not None:
            params["response_mime_type"] = "application/json"
            params["response_json_schema"] = schema
        if tools:
            params["tools"] = [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t["name"], description=t.get("description", ""), parameters_json_schema=t["parameters"]
                        )
                        for t in tools
                    ]
                )
            ]
            params["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(disable=True)
        params.update(s.extra)
        return types.GenerateContentConfig(**params)

    def _call_once(self, messages, tools, schema, timeout_s=None) -> LLMResponse:
        from google.genai import types

        system, rest = _split_system(messages)
        contents = [
            types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
            for m in rest
        ]
        response = self._get_client().models.generate_content(
            model=self.settings.model, contents=contents, config=self._build_config(system, tools, schema, timeout_s)
        )
        return self._to_response(response)

    def _to_response(self, response) -> LLMResponse:
        text = ""
        try:
            text = response.text or ""
        except Exception:  # a reply made only of function calls has no text
            text = ""
        calls = [
            ToolCall(name=fc.name, arguments=dict(fc.args or {}), id=getattr(fc, "id", None))
            for fc in (response.function_calls or [])
        ]
        meta = response.usage_metadata
        thoughts = (getattr(meta, "thoughts_token_count", 0) or 0) if meta else 0
        usage = Usage(
            input_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=((meta.candidates_token_count or 0) + thoughts) if meta else 0,
            thinking_tokens=thoughts,
        )
        finish = ""
        if response.candidates:
            reason = response.candidates[0].finish_reason
            finish = getattr(reason, "name", str(reason)) if reason is not None else ""
        return LLMResponse(
            text=text, tool_calls=calls, usage=usage, provider=self.provider,
            model_id=response.model_version or self.settings.model, finish_reason=finish,
        )


# --------------------------------------------------------------------------------------
# OpenAI (openai)
# --------------------------------------------------------------------------------------
class OpenAIChatModel(ChatModel):
    provider = "openai"

    def __init__(self, settings: LLMSettings, role: str = "answerer", *, client=None, **kwargs):
        super().__init__(settings, role, **kwargs)
        self._client = client

    def _get_client(self):
        if self._client is None:
            try:
                import openai
            except ImportError as exc:
                raise LLMConfigError("Install the OpenAI SDK: pip install -e '.[openai]'") from exc
            # max_retries=0: this module does the retrying, so every attempt is counted and logged.
            self._client = openai.OpenAI(api_key=self.settings.api_key, timeout=self.settings.timeout_s, max_retries=0)
        return self._client

    def _build_request(self, messages, tools, schema) -> dict:
        s = self.settings
        request: dict[str, Any] = {
            "model": s.model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "max_completion_tokens": s.max_output_tokens,
        }
        if s.thinking:
            request["reasoning_effort"] = s.thinking
        if schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": schema, "strict": False},
            }
        if tools:
            request["tools"] = [
                {"type": "function", "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t["parameters"]}}
                for t in tools
            ]
        request.update(s.extra)
        return request

    def _call_once(self, messages, tools, schema, timeout_s=None) -> LLMResponse:
        client = self._get_client()
        if timeout_s is not None:
            client = client.with_options(timeout=timeout_s)  # at most the time left in this call's budget
        response = client.chat.completions.create(**self._build_request(messages, tools, schema))
        return self._to_response(response)

    def _to_response(self, response) -> LLMResponse:
        choice = response.choices[0]
        calls = []
        for tc in choice.message.tool_calls or []:
            try:
                arguments = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                arguments = {"_raw": tc.function.arguments}
            calls.append(ToolCall(name=tc.function.name, arguments=arguments, id=tc.id))
        usage = response.usage
        details = getattr(usage, "completion_tokens_details", None) if usage else None
        return LLMResponse(
            text=choice.message.content or "",
            tool_calls=calls,
            usage=Usage(
                input_tokens=(usage.prompt_tokens or 0) if usage else 0,
                output_tokens=(usage.completion_tokens or 0) if usage else 0,  # already includes reasoning tokens
                thinking_tokens=(getattr(details, "reasoning_tokens", 0) or 0) if details else 0,
            ),
            provider=self.provider,
            model_id=response.model or self.settings.model,
            finish_reason=choice.finish_reason or "",
        )


# --------------------------------------------------------------------------------------
# Anthropic (anthropic)
# --------------------------------------------------------------------------------------
class AnthropicChatModel(ChatModel):
    provider = "anthropic"

    def __init__(self, settings: LLMSettings, role: str = "answerer", *, client=None, **kwargs):
        super().__init__(settings, role, **kwargs)
        self._client = client

    def _get_client(self):
        if self._client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise LLMConfigError("Install the Anthropic SDK: pip install -e '.[anthropic]'") from exc
            self._client = anthropic.Anthropic(api_key=self.settings.api_key, timeout=self.settings.timeout_s, max_retries=0)
        return self._client

    def _build_request(self, messages, tools, schema) -> dict:
        s = self.settings
        system, rest = _split_system(messages)
        request: dict[str, Any] = {
            "model": s.model,
            "max_tokens": s.max_output_tokens,
            "messages": [{"role": m["role"], "content": m["content"]} for m in rest],
        }
        if system:
            request["system"] = system
        output_config: dict[str, Any] = {}
        if s.thinking == "off":
            request["thinking"] = {"type": "disabled"}
        elif s.thinking:
            request["thinking"] = {"type": "adaptive"}
            output_config["effort"] = s.thinking
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        if output_config:
            request["output_config"] = output_config
        if tools:
            request["tools"] = [
                {"name": t["name"], "description": t.get("description", ""), "input_schema": t["parameters"]} for t in tools
            ]
        request.update(s.extra)
        return request

    def _call_once(self, messages, tools, schema, timeout_s=None) -> LLMResponse:
        client = self._get_client()
        if timeout_s is not None:
            client = client.with_options(timeout=timeout_s)  # at most the time left in this call's budget
        response = client.messages.create(**self._build_request(messages, tools, schema))
        return self._to_response(response)

    def _to_response(self, response) -> LLMResponse:
        text_parts, calls = [], []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(ToolCall(name=block.name, arguments=dict(block.input or {}), id=block.id))
        usage = response.usage
        details = getattr(usage, "output_tokens_details", None)
        return LLMResponse(
            text="".join(text_parts),
            tool_calls=calls,
            usage=Usage(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                thinking_tokens=(getattr(details, "thinking_tokens", 0) or 0) if details else 0,
            ),
            provider=self.provider,
            model_id=response.model or self.settings.model,
            finish_reason=response.stop_reason or "",
        )


# --------------------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------------------
_ADAPTERS = {"gemini": GeminiChatModel, "openai": OpenAIChatModel, "anthropic": AnthropicChatModel}


def get_chat_model(role: str, settings: LLMSettings | None = None, env: Mapping[str, str] | None = None, **kwargs) -> ChatModel:
    """Return the chat model for a role. Settings come from the environment unless given."""
    if role not in ROLES:
        raise LLMConfigError(f"Unknown role {role!r}; use one of {', '.join(ROLES)}")
    settings = settings or load_settings(role, env)
    if settings.provider == "fake":
        return _fake_registry.get(role) or FakeChatModel(settings, role, **kwargs)
    return _ADAPTERS[settings.provider](settings, role, **kwargs)
