"""Retry, backoff, and throttle behavior (no network: a scripted fake raises the errors)."""
import pytest

from voice_aisle_agent.agent.llm import FakeChatModel, LLMCallError, LLMSettings, classify_error


class _Err(Exception):
    def __init__(self, status=None, retry_after=None, name=None):
        super().__init__(f"error {status}")
        self.status_code = status
        if retry_after is not None:
            self.response = type("R", (), {"headers": {"retry-after": str(retry_after)}})()
        if name:
            self.__class__ = type(name, (_Err,), {})


def make(script, **settings):
    sleeps: list[float] = []
    model = FakeChatModel(
        LLMSettings(provider="fake", **settings), "router", script=script,
        sleep=sleeps.append, rand=lambda: 0.0,
    )
    return model, sleeps


MSG = [{"role": "user", "content": "hi"}]


def test_rate_limit_is_retried_then_succeeds():
    model, sleeps = make([_Err(429), _Err(429), "ok"])
    reply = model.generate(MSG)
    assert reply.text == "ok" and reply.attempts == 3
    assert sleeps == [1.0, 2.0]  # exponential backoff, jitter pinned to zero


def test_gives_up_after_max_retries_with_a_clear_error():
    model, sleeps = make([_Err(503)] * 10, max_retries=2)
    with pytest.raises(LLMCallError) as info:
        model.generate(MSG)
    assert info.value.attempts == 3 and info.value.status == 503
    assert len(sleeps) == 2


def test_client_errors_are_not_retried():
    model, sleeps = make([_Err(400), "never reached"])
    with pytest.raises(LLMCallError) as info:
        model.generate(MSG)
    assert info.value.status == 400 and info.value.attempts == 1 and sleeps == []


def test_retry_after_header_is_respected():
    model, sleeps = make([_Err(429, retry_after=20), "ok"])
    model.generate(MSG)
    assert sleeps == [20.0]


def test_timeouts_and_overload_are_retryable_by_name():
    assert classify_error(_Err(name="APITimeoutError"))[0]
    assert classify_error(_Err(name="OverloadedError"))[0]
    assert classify_error(_Err(529))[0]
    assert not classify_error(_Err(401))[0]
    assert not classify_error(ValueError("bad"))[0]


def test_zero_retries_means_one_attempt():
    model, _ = make([_Err(429), "ok"], max_retries=0)
    with pytest.raises(LLMCallError):
        model.generate(MSG)


def test_throttle_spaces_calls_by_the_requests_per_minute_limit():
    now = {"t": 100.0}
    sleeps: list[float] = []

    def sleep(seconds):
        sleeps.append(seconds)
        now["t"] += seconds

    model = FakeChatModel(
        LLMSettings(provider="fake", requests_per_minute=30), "router",
        sleep=sleep, clock=lambda: now["t"], rand=lambda: 0.0,
    )
    for _ in range(3):
        model.generate(MSG)
    assert sleeps == [pytest.approx(2.0), pytest.approx(2.0)]  # 60 / 30 rpm = 2 s between calls


def test_the_deadline_stops_retries_that_would_run_past_the_time_budget():
    now = {"t": 0.0}
    sleeps: list[float] = []

    def sleep(seconds):
        sleeps.append(seconds)
        now["t"] += seconds

    class Slow503(FakeChatModel):
        """Every attempt takes 10 seconds and then fails with a 503."""

        def _call_once(self, messages, tools, schema, timeout_s=None):
            now["t"] += 10.0
            raise _Err(503)

    model = Slow503(
        LLMSettings(provider="fake", max_retries=10, deadline_s=25.0), "router",
        sleep=sleep, clock=lambda: now["t"], rand=lambda: 0.0,
    )
    with pytest.raises(LLMCallError, match="deadline") as info:
        model.generate(MSG)
    assert info.value.status is None and info.value.last_status == 503  # a deadline expiry has no HTTP status
    # 10 s attempt, 1 s wait, 10 s attempt, 2 s wait, 10 s attempt = 33 s. The third failure sees that
    # another 4 s wait would pass the 25 s budget and stops. The deadline stops new retries; it does not
    # interrupt an attempt in flight (the per-attempt timeout does that).
    assert info.value.attempts == 3


def test_deadline_zero_means_no_time_limit():
    now = {"t": 0.0}

    class Slow503(FakeChatModel):
        def _call_once(self, messages, tools, schema, timeout_s=None):
            now["t"] += 1000.0
            raise _Err(503)

    model = Slow503(
        LLMSettings(provider="fake", max_retries=2, deadline_s=0.0), "router",
        sleep=lambda s: None, clock=lambda: now["t"], rand=lambda: 0.0,
    )
    with pytest.raises(LLMCallError) as info:
        model.generate(MSG)
    assert info.value.attempts == 3 and "deadline" not in str(info.value)
