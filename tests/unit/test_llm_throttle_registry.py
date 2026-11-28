"""One throttle per provider, credential and rate: LLM_RPM spaces calls across roles and turns (review of #98, answerer_model.py:410).

Each role builds its own model object (the call listeners use the role label), so the throttle cannot live in the object.
"""
import pytest

from voice_aisle_agent.agent import llm
from voice_aisle_agent.agent.llm import FakeChatModel, LLMSettings, get_chat_model, reset_throttles

CREDENTIAL = "credential-text-that-must-never-be-stored-0123456789"
CLOCK = lambda: 100.0  # noqa: E731   one clock object shared by the models under test


@pytest.fixture(autouse=True)
def clean_registry():
    reset_throttles()
    yield
    reset_throttles()


def model(role="router", *, provider="fake", rpm=8, api_key=None, clock=CLOCK):
    return FakeChatModel(LLMSettings(provider=provider, requests_per_minute=rpm, api_key=api_key), role, clock=clock)


def test_two_roles_with_the_same_settings_share_one_throttle():
    router, answerer = model("router"), model("answerer")
    assert router is not answerer and router.role == "router" and answerer.role == "answerer"
    assert answerer._throttle.delay() == 0.0
    router._throttle.claim()
    assert router._throttle.delay() == pytest.approx(7.5)             # 60 / 8 requests per minute
    assert answerer._throttle.delay() == pytest.approx(7.5)           # was 0.0 when each model had its own throttle


def test_a_model_built_later_for_the_same_role_waits_for_the_earlier_one():
    model("router")._throttle.claim()
    assert model("router")._throttle.delay() == pytest.approx(7.5)    # the live UI builds a new model for every call


def test_a_different_rate_does_not_share_a_throttle():
    model(rpm=8)._throttle.claim()
    assert model(rpm=15)._throttle.delay() == 0.0


def test_a_different_credential_does_not_share_a_throttle():
    model(api_key="first")._throttle.claim()
    assert model(api_key="second")._throttle.delay() == 0.0
    assert model(api_key="first")._throttle.delay() == pytest.approx(7.5)


def test_a_different_provider_does_not_share_a_throttle():
    model(provider="fake")._throttle.claim()
    assert model(provider="gemini")._throttle.delay() == 0.0


def test_a_model_with_its_own_clock_does_not_share_with_one_on_another_clock():
    model(clock=lambda: 5.0)._throttle.claim()
    assert model(clock=lambda: 9.0)._throttle.delay() == 0.0


def test_no_throttle_is_shared_or_registered_when_the_rate_is_zero():
    assert model(rpm=0)._throttle.delay() == 0.0
    model(rpm=0)._throttle.claim()
    assert model(rpm=0)._throttle.delay() == 0.0


def test_the_registry_never_holds_the_credential_text():
    model(api_key=CREDENTIAL)._throttle.claim()
    assert llm._throttles, "the throttle was not registered"
    assert CREDENTIAL not in repr(llm._throttles) and CREDENTIAL not in repr(list(llm._throttles))
    for key in llm._throttles:
        assert CREDENTIAL not in repr(key) and all(CREDENTIAL not in str(part) for part in key)
    assert CREDENTIAL not in repr(model(api_key=CREDENTIAL)._throttle.__dict__)


def test_the_factory_gives_each_role_its_own_model_and_one_shared_throttle():
    env = {"LLM_PROVIDER": "fake", "LLM_RPM": "8"}
    a, b = get_chat_model("router", env=env), get_chat_model("answerer", env=env)
    assert a is not b and a.role == "router" and b.role == "answerer"
    a._throttle.claim()
    assert b._throttle.delay() > 0.0


def test_reset_throttles_empties_the_registry():
    model()._throttle.claim()
    reset_throttles()
    assert model()._throttle.delay() == 0.0
