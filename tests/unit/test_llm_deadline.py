"""One deadline per generate(): throttle wait, every attempt, every backoff, and the JSON repair share it.

No network: a scripted fake model runs on a fake clock, so a "30 second call" takes no real time.
"""
import pytest

from voice_aisle_agent.agent.llm import FakeChatModel, LLMCallError, LLMError, LLMResponse, LLMSettings

MSG = [{"role": "user", "content": "hi"}]
SCHEMA = {"type": "object"}


class APITimeoutError(Exception):  # retryable by name, like the SDKs' timeout errors
    pass


class Server503(Exception):
    status_code = 503


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class LateClock(Clock):
    """A clock whose sleeps can wake up late. wakes[i] is the absolute time the i-th sleep ends at
    (None: it sleeps exactly as long as asked)."""

    def __init__(self, wakes):
        super().__init__()
        self.wakes = list(wakes)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        wake = self.wakes.pop(0) if self.wakes else None
        self.now = self.now + seconds if wake is None else wake


class Scripted(FakeChatModel):
    """Each step is (duration_s, outcome): outcome is "503" or the reply text. A step longer than the
    timeout it is given is cut at the timeout and raises a timeout error, as a real SDK client would."""

    def __init__(self, clock, steps, **settings):
        super().__init__(
            LLMSettings(provider="fake", **settings), "router",
            sleep=clock.sleep, clock=clock, rand=lambda: 0.0,
        )
        self.clock, self.steps = clock, list(steps)
        self.starts: list[float] = []
        self.timeouts: list[float | None] = []

    def _call_once(self, messages, tools, schema, timeout_s=None):
        self.starts.append(self.clock.now)
        self.timeouts.append(timeout_s)
        duration, outcome = self.steps.pop(0)
        if timeout_s is not None and duration > timeout_s:
            self.clock.now += timeout_s
            raise APITimeoutError("timed out")
        self.clock.now += duration
        if outcome == "503":
            raise Server503()
        return LLMResponse(text=outcome, provider="fake", model_id="fake-model")


def test_a_throttle_wait_longer_than_the_budget_ends_within_the_budget():  # a
    clock = Clock()
    model = Scripted(clock, [(0.0, "503"), (0.0, "never reached")], requests_per_minute=1, deadline_s=5.0)
    with pytest.raises(LLMCallError, match="deadline") as info:
        model.generate(MSG)
    assert clock.now <= 5.0
    assert len(model.starts) == 1  # the second attempt never started
    assert info.value.status is None and info.value.attempts == 1
    assert info.value.last_status == 503


def test_the_repair_call_gets_only_the_remaining_time():  # b
    clock = Clock()
    model = Scripted(clock, [(20.0, "not json"), (1.0, '{"a": 1}')], deadline_s=30.0, timeout_s=60.0)
    reply = model.generate(MSG, response_schema=SCHEMA)
    assert reply.parsed == {"a": 1}
    assert model.timeouts == [30.0, pytest.approx(10.0)]  # not a fresh 30 s, and not the 60 s config


def test_no_repair_call_is_made_when_the_budget_is_already_spent():  # b
    clock = Clock()
    model = Scripted(clock, [(30.0, "not json"), (1.0, '{"a": 1}')], deadline_s=30.0)
    with pytest.raises(LLMCallError, match="deadline"):
        model.generate(MSG, response_schema=SCHEMA)
    assert len(model.starts) == 1


def test_the_repair_is_one_call_and_is_not_retried():  # b
    clock = Clock()
    model = Scripted(clock, [(1.0, "not json"), (1.0, "503"), (1.0, '{"a": 1}')], deadline_s=90.0)
    with pytest.raises(LLMCallError):
        model.generate(MSG, response_schema=SCHEMA)
    assert len(model.starts) == 2


def test_a_retry_after_a_slow_first_attempt_cannot_exceed_the_total_budget():  # c
    clock = Clock()
    model = Scripted(clock, [(10.0, "503"), (100.0, "late"), (100.0, "late")], deadline_s=25.0, timeout_s=60.0, max_retries=5)
    with pytest.raises(LLMCallError, match="deadline"):
        model.generate(MSG)
    assert clock.now <= 25.0
    assert model.timeouts == [25.0, pytest.approx(14.0)]  # 25 s budget - 10 s attempt - 1 s backoff


def test_latency_covers_the_repair_call():  # d
    clock = Clock()
    model = Scripted(clock, [(20.0, "not json"), (20.0, '{"a": 1}')], deadline_s=90.0)
    reply = model.generate(MSG, response_schema=SCHEMA)
    assert clock.now == 40.0 and reply.latency_ms == 40000


def test_latency_covers_the_failed_attempt_and_the_backoff():  # d
    clock = Clock()
    model = Scripted(clock, [(10.0, "503"), (10.0, "ok")], deadline_s=90.0)
    reply = model.generate(MSG)
    assert clock.now == 21.0 and reply.latency_ms == 21000 and reply.attempts == 2


def test_latency_covers_the_throttle_wait():  # d
    clock = Clock()
    model = Scripted(clock, [(1.0, "ok"), (1.0, "ok")], requests_per_minute=30, deadline_s=90.0)
    model.generate(MSG)
    second = model.generate(MSG)
    # The first call ended at t=1 and 60 s / 30 rpm spaces calls 2 s apart: 1 s of waiting plus the 1 s call.
    assert second.latency_ms == 2000


def test_every_attempt_gets_at_most_the_remaining_time():  # e
    clock = Clock()
    model = Scripted(clock, [(10.0, "503")] * 4 + [(10.0, "ok")], deadline_s=100.0, timeout_s=60.0, max_retries=5)
    reply = model.generate(MSG)
    assert reply.attempts == 5
    for start, timeout in zip(model.starts, model.timeouts):
        assert timeout <= 100.0 - start + 1e-9
    assert model.timeouts[0] == 60.0  # the configured timeout applies while it is the smaller one
    assert model.timeouts[-1] == 45.0  # the fifth attempt starts at t=55, so only 45 s are left


def test_without_a_deadline_the_configured_timeout_is_used():
    clock = Clock()
    model = Scripted(clock, [(5.0, "ok")], deadline_s=0.0, timeout_s=7.0)
    model.generate(MSG)
    assert model.timeouts == [7.0]


def test_a_deadline_error_is_the_error_callers_already_handle():
    clock = Clock()
    model = Scripted(clock, [(30.0, "503")], deadline_s=20.0, timeout_s=60.0)
    with pytest.raises(LLMCallError) as info:  # a node catching LLMCallError (or LLMError) takes its fallback
        model.generate(MSG)
    assert isinstance(info.value, LLMError) and "deadline" in str(info.value) and info.value.status is None


# ---------------------------------------------------------------- the time left after the throttle sleep (issue #75)
# rpm=6 spaces calls 10 s apart. The first attempt fails at t=0, the 1 s backoff ends at t=1, and the
# throttle then asks for 9 s more: 11 s are left of the 12 s deadline when that sleep starts.
def _after_a_failed_first_attempt(wakes, steps=None, **settings):
    clock = LateClock(wakes)
    model = Scripted(clock, steps or [(0.0, "503"), (0.0, "never reached")],
                     requests_per_minute=6, deadline_s=12.0, max_retries=1, **settings)
    return clock, model


def test_a_throttle_sleep_that_overshoots_the_deadline_raises_the_deadline_error():  # a
    clock, model = _after_a_failed_first_attempt([None, 13.0])  # the second sleep ends 1 s after the deadline
    with pytest.raises(LLMCallError, match="deadline") as info:
        model.generate(MSG)
    assert info.value.status is None and info.value.last_status == 503
    assert len(model.starts) == 1 and all(t > 0 for t in model.timeouts)  # no second request, no bad timeout


def test_a_throttle_sleep_that_ends_exactly_at_the_deadline_also_raises():  # c
    clock, model = _after_a_failed_first_attempt([None, 12.0])  # remaining is exactly 0
    with pytest.raises(LLMCallError, match="deadline") as info:
        model.generate(MSG)
    assert info.value.status is None and info.value.last_status == 503
    assert len(model.starts) == 1


def test_a_late_throttle_sleep_before_the_repair_call_does_not_send_a_negative_timeout():  # b
    clock = LateClock([13.0])
    model = Scripted(clock, [(0.0, "not json"), (0.0, '{"a": 1}')], requests_per_minute=6, deadline_s=12.0)
    with pytest.raises(LLMCallError, match="deadline"):
        model.generate(MSG, response_schema=SCHEMA)
    assert len(model.starts) == 1  # the repair request was never sent


@pytest.mark.parametrize("wakes,steps,schema", [
    ([], [(5.0, "ok")], None),                                                        # plain attempt
    ([], [(10.0, "503"), (10.0, "503"), (10.0, "ok")], None),                         # backoff paths
    ([], [(20.0, "not json"), (1.0, '{"a": 1}')], SCHEMA),                            # repair path
    ([None, 11.0], [(0.0, "503"), (0.0, "ok")], None),                           # a throttle sleep, on time
])
def test_every_timeout_the_model_receives_is_positive(wakes, steps, schema):  # b
    clock = LateClock(wakes)
    model = Scripted(clock, steps, requests_per_minute=6, deadline_s=60.0, max_retries=3)
    model.generate(MSG, response_schema=schema)
    assert model.timeouts and all(t is not None and t > 0 for t in model.timeouts)
