"""The shared throttle is safe across threads (review of #98 at 9f5967d: two threads could both claim the same slot).

A fake clock and a fake sleep keep this deterministic: a barrier inside the clock makes both threads read the throttle
before either books a slot, which is the interleaving the review described. No network, no key.
"""
import threading

import pytest

from voice_aisle_agent.agent.llm import FakeChatModel, LLMSettings, reset_throttles

MSG = [{"role": "user", "content": "hi"}]
INTERVAL = 7.5  # 60 / 8 requests per minute


@pytest.fixture(autouse=True)
def clean_registry():
    reset_throttles()
    yield
    reset_throttles()


def run_in_threads(targets):
    threads = [threading.Thread(target=target) for target in targets]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive(), "a thread is stuck"


def test_two_threads_that_read_the_throttle_together_do_not_both_get_the_same_slot():
    barrier = threading.Barrier(2)
    seen = threading.local()

    def clock():
        if not getattr(seen, "waited", False):  # each thread's first clock read is the throttle's read
            seen.waited = True
            try:
                barrier.wait(0.3)  # lets both threads read before either books; with a lock only one can get here
            except threading.BrokenBarrierError:
                pass
        return 100.0

    sleeps: list[float] = []
    settings = LLMSettings(provider="fake", requests_per_minute=8)
    router = FakeChatModel(settings, "router", sleep=sleeps.append, clock=clock, rand=lambda: 0.0)
    answerer = FakeChatModel(settings, "answerer", sleep=sleeps.append, clock=clock, rand=lambda: 0.0)
    assert router._throttle is answerer._throttle  # the same clock object: one shared throttle

    run_in_threads([lambda: router._with_retries(MSG, None, None, None), lambda: answerer._with_retries(MSG, None, None, None)])

    assert sleeps == [pytest.approx(INTERVAL)]  # one call goes at once, the other waits one interval


def test_many_threads_get_distinct_slots_one_interval_apart():
    sleeps: list[float] = []
    clock = lambda: 100.0  # noqa: E731
    settings = LLMSettings(provider="fake", requests_per_minute=8)
    models = [FakeChatModel(settings, f"role{i}", sleep=sleeps.append, clock=clock, rand=lambda: 0.0) for i in range(6)]
    run_in_threads([lambda m=m: m._with_retries(MSG, None, None, None) for m in models])
    assert sorted(sleeps) == [pytest.approx(INTERVAL * k) for k in range(1, 6)]  # waits of 1..5 intervals, none repeated


def test_a_thread_that_is_sleeping_for_the_rate_limit_does_not_block_other_roles():
    in_sleep, release = threading.Event(), threading.Event()

    def blocking_sleep(seconds):
        in_sleep.set()
        assert release.wait(5)

    clock = lambda: 100.0  # noqa: E731
    settings = LLMSettings(provider="fake", requests_per_minute=8)
    first = FakeChatModel(settings, "router", sleep=lambda s: None, clock=clock, rand=lambda: 0.0)
    second = FakeChatModel(settings, "answerer", sleep=blocking_sleep, clock=clock, rand=lambda: 0.0)
    first._with_retries(MSG, None, None, None)  # takes the first slot
    sleeper = threading.Thread(target=lambda: second._with_retries(MSG, None, None, None))
    sleeper.start()
    assert in_sleep.wait(5)  # the second call booked the next slot and is now asleep

    probe = []
    reader = threading.Thread(target=lambda: probe.append(first._throttle.delay()))
    reader.start()
    reader.join(2)
    blocked = reader.is_alive()  # read before the sleeper is released
    release.set()
    sleeper.join(5)
    reader.join(5)
    assert not blocked, "the sleep is holding the throttle's lock"
    assert probe[0] == pytest.approx(INTERVAL * 2)  # both slots are booked
