"""The shared token-relation check catches what the schema cannot."""
import pytest

from trace_checks import check_token_relation


def trace_with(**tokens):
    return {"steps": [{"node": "router", "llm_calls": [{"outcome": "ok", **tokens}]}, {"node": "guard_in", "llm_calls": []}]}


def test_a_call_with_thinking_inside_the_output_passes():
    check_token_relation(trace_with(input_tokens=10, output_tokens=20, thinking_tokens=20))
    check_token_relation(trace_with(input_tokens=10, output_tokens=20, thinking_tokens=0))


def test_a_call_with_more_thinking_than_output_fails():
    with pytest.raises(AssertionError, match="thinking tokens exceed"):
        check_token_relation(trace_with(input_tokens=10, output_tokens=20, thinking_tokens=50))


def test_a_failed_call_without_tokens_passes():
    check_token_relation({"steps": [{"node": "router", "llm_calls": [{"outcome": "error"}]}]})
