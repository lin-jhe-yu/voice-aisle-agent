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
    def __init__(self, status):
        self.status = status

    def generate(self, *args, **kwargs):
        raise LLMCallError("boom", status=self.status, attempts=3)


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
