"""The guard in tests/live that turns provider outages into skips (no network, no keys)."""
import importlib.util
from pathlib import Path

import pytest

from voice_aisle_agent.agent.llm import LLMCallError

LIVE_FILE = Path(__file__).resolve().parents[1] / "live" / "test_llm_providers.py"


def _guarded_class():
    spec = importlib.util.spec_from_file_location("live_llm_providers", LIVE_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._Guarded


class _Failing:
    def __init__(self, status, last_status=None):
        self.status, self.last_status = status, last_status

    def generate(self, *args, **kwargs):
        raise LLMCallError("boom", status=self.status, attempts=3, last_status=self.last_status)


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_provider_outages_become_skips(status):
    with pytest.raises(pytest.skip.Exception):
        _guarded_class()(_Failing(status)).generate([])


@pytest.mark.parametrize("status", [400, 401, 403, 404, None])
def test_other_errors_still_fail(status):
    # A skip is an exception too (and would show up as a skipped test, hiding the mistake), so catch both
    # and check which one it was.
    with pytest.raises((LLMCallError, pytest.skip.Exception)) as info:
        _guarded_class()(_Failing(status)).generate([])
    assert info.type is LLMCallError


def test_a_good_reply_passes_through():
    class Good:
        def generate(self, *args, **kwargs):
            return "reply"

    assert _guarded_class()(Good()).generate([]) == "reply"


# A deadline expiry has status None; last_status keeps the last HTTP status the provider returned.
@pytest.mark.parametrize("last_status", [429, 503])
def test_a_deadline_after_provider_outage_errors_becomes_a_skip(last_status):
    with pytest.raises(pytest.skip.Exception):
        _guarded_class()(_Failing(None, last_status)).generate([])


def test_a_deadline_with_no_http_status_at_all_still_fails():
    with pytest.raises((LLMCallError, pytest.skip.Exception)) as info:
        _guarded_class()(_Failing(None, None)).generate([])
    assert info.type is LLMCallError


def test_a_client_error_is_not_turned_into_a_skip_by_an_earlier_outage_status():
    # status wins when it is set: a 400 is our request's fault even if an earlier attempt saw a 503.
    with pytest.raises((LLMCallError, pytest.skip.Exception)) as info:
        _guarded_class()(_Failing(400, 503)).generate([])
    assert info.type is LLMCallError
