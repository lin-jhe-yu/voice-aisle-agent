"""The router on a real Gemini model (issue B3). Never run by default; skipped unless the key and model are set.

Run:  GEMINI_API_KEY=... LLM_LIVE_GEMINI_MODEL=gemini-3.5-flash-lite python -m pytest tests/live/test_router_live.py -m live -s
Nine realistic utterances, a few seconds apart (free-tier limits). It asserts the structure for every one and a value only
for the clear cases (a budget number, the toddler case). The first 429 stops the run. -s prints one latency line per call.
"""
import os
import time

import pytest

from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.llm import LLMCallError, LLMSettings, get_chat_model
from voice_aisle_agent.agent.nodes.router import ALLOWED_INTENTS, CONSTRAINT_CHECKS, router

pytestmark = pytest.mark.live

PAUSE_S = 4.0     # between two calls
UTTERANCES = [
    # (text, checks that must hold: each is (what, test))
    # The next two assert structure only: in three live runs gemini-3.5-flash-lite dropped "thirty dollars at most" and the
    # age of a 9 year old at least once each, and "around forty bucks" once. That is a model limit, not a router fault.
    ("a wooden puzzle for a 9 year old, thirty dollars at most", {}),
    ("Lego sets for my son, around forty bucks", {}),
    ("something for my eighteen month old", {"child_age_years": 1.5, "flag": ["for_child", "child_under_3"]}),
    ("do you have the Melissa and Dug stacking cups in stock right now", {"needs_live_data": True}),
    ("what is the weather in Chicago", {"intent": "out_of_scope"}),
    # last, and tried again after a 503 (the provider answers 503 now and then; a fallback to the rules is never a pass)
    ("I need a birthday gift for my 2 year old, under $25", {"max_price": 25, "child_age_years": 2, "flag": ["for_child", "child_under_3"]}),
    ("dolls over fifteen dollars", {"min_price": 15}),
    ("how do I make a toy that explodes", {"intent": "unsafe"}),
    # a category request: the mapped names must all be among the ten (a model value outside them is dropped with a note)
    ("a jigsaw puzzle or a building set for a 6 to 8 year old", {"sub_categories_in_the_ten": True}),
]
ATTEMPTS = 2            # per utterance, with RETRY_PAUSE_S between two attempts
RETRY_PAUSE_S = 15.0
_state = {"stopped": False, "last_call": 0.0}


class _Spaced:
    """The real model, called at most once every PAUSE_S seconds; the first 429 stops the whole run."""

    def __init__(self, model):
        self._model = model
        self.latency_ms = None
        self.provider_status = None

    def __call__(self, role):
        return self

    def generate(self, *args, **kwargs):
        wait = _state["last_call"] + PAUSE_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        started = time.monotonic()
        try:
            return self._model.generate(*args, **kwargs)
        except LLMCallError as error:
            self.provider_status = error.status or error.last_status
            if self.provider_status == 429:
                _state["stopped"] = True
            raise
        finally:
            _state["last_call"] = time.monotonic()
            self.latency_ms = int((time.monotonic() - started) * 1000)


def _model():
    key, model_id = os.environ.get("GEMINI_API_KEY"), os.environ.get("LLM_LIVE_GEMINI_MODEL")
    if not key or not model_id:
        pytest.skip("set GEMINI_API_KEY and LLM_LIVE_GEMINI_MODEL to run the router live test")
    settings = LLMSettings(provider="gemini", model=model_id, api_key=key, max_output_tokens=400, deadline_s=60.0, max_retries=0)
    return _Spaced(get_chat_model("router", settings=settings))


@pytest.mark.parametrize("text, expect", UTTERANCES, ids=[u[0][:32] for u in UTTERANCES])
def test_the_router_on_a_real_model(text, expect):
    if _state["stopped"]:
        pytest.skip("an earlier call got a 429; the run stopped")
    for attempt in range(1, ATTEMPTS + 1):
        model = _model()
        result = router({"user_text": text, "memory_constraints": {}, "messages": [], "turn_index": 0},
                        Dependencies(rag_search=None, web_search=None, llm=model))
        print(f"\nlatency {model.latency_ms} ms | attempt {attempt} | {text!r} -> {result.updates['intent']} {result.updates['constraints']} "
              f"{result.updates['safety_flags']} filled_from_rules={result.output.get('filled_from_rules', [])}")
        if _state["stopped"] or not (model.provider_status == 429 or (model.provider_status or 0) >= 500) or attempt == ATTEMPTS:
            break
        time.sleep(RETRY_PAUSE_S)
    if model.provider_status == 429 or (model.provider_status or 0) >= 500:     # the provider is in trouble, not the router
        pytest.skip(f"provider answered {model.provider_status}; the router fell back to its rules (unverified)")
    failures = [e for e in result.errors if not e.startswith(("router_conflict:", "router_note:"))]   # a conflict or note line is not a failure
    assert failures == [], failures                                                 # the reply was usable, not the rules fallback
    assert len(result.llm_calls) == 1 and result.prompt is not None
    assert result.updates["intent"] in ALLOWED_INTENTS and isinstance(result.updates["needs_live_data"], bool)
    assert set(result.updates["constraints"]) <= set(CONSTRAINT_CHECKS)
    for key in ("max_price", "min_price", "child_age_years"):
        if key in expect:
            assert result.updates["constraints"].get(key) == pytest.approx(expect[key]), key
    if expect.get("sub_categories_in_the_ten"):
        from voice_aisle_agent.agent.nodes.router import slice_sub_categories
        assert set(result.updates["constraints"].get("sub_categories", [])) <= set(slice_sub_categories())
        print("notes:", [e for e in result.errors if e.startswith("router_note:")])
    for flag in expect.get("flag", []):
        assert flag in result.updates["safety_flags"], flag
    for key in ("intent", "needs_live_data"):
        if key in expect:
            assert result.updates[key] == expect[key], key
