"""Live checks against the real providers. Skipped unless the key is set, and never run by default.

Run one provider:   GEMINI_API_KEY=... LLM_LIVE_GEMINI_MODEL=<model id> python -m pytest tests/live -m live
Each call costs a fraction of a cent. These tests exist to prove the layer really switches providers.
"""
import os

import pytest

from voice_aisle_agent.agent.llm import LLMCallError, LLMSettings, get_chat_model

pytestmark = pytest.mark.live

CASES = [
    ("gemini", "GEMINI_API_KEY", "LLM_LIVE_GEMINI_MODEL"),
    ("openai", "OPENAI_API_KEY", "LLM_LIVE_OPENAI_MODEL"),
    ("anthropic", "ANTHROPIC_API_KEY", "LLM_LIVE_ANTHROPIC_MODEL"),
]
SCHEMA = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
TOOLS = [{"name": "rag_search", "description": "Search the product catalog", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}]


def _model(provider, key_env, model_env, **overrides):
    key, model_id = os.environ.get(key_env), os.environ.get(model_env)
    if not key or not model_id:
        pytest.skip(f"set {key_env} and {model_env} to run the {provider} live test")
    settings = LLMSettings(provider=provider, model=model_id, api_key=key, max_output_tokens=300, deadline_s=60.0, **overrides)
    return _Guarded(get_chat_model("router", settings=settings))


class _Guarded:
    """Skip, instead of failing, when the provider itself is in trouble: 429 or any 5xx after all retries.

    Other errors (400, 401, 403, 404, bad output) still fail, because those point at our request.
    """

    def __init__(self, model):
        self._model = model

    def generate(self, *args, **kwargs):
        try:
            return self._model.generate(*args, **kwargs)
        except LLMCallError as error:
            status = error.status or error.last_status  # a deadline expiry has no status of its own
            if status == 429 or (status or 0) >= 500:
                pytest.skip(f"provider unavailable ({status}) after {error.attempts} attempts: {error}")
            raise


@pytest.mark.parametrize("provider,key_env,model_env", CASES)
def test_plain_reply_reports_usage_and_the_model_id(provider, key_env, model_env):
    reply = _model(provider, key_env, model_env).generate([{"role": "user", "content": "Reply with the single word: pong"}])
    assert reply.text.strip() and reply.model_id
    assert reply.usage.input_tokens > 0 and reply.usage.output_tokens > 0 and reply.latency_ms > 0


@pytest.mark.parametrize("provider,key_env,model_env", CASES)
def test_structured_output_follows_the_schema(provider, key_env, model_env):
    reply = _model(provider, key_env, model_env).generate(
        [{"role": "user", "content": "Answer with a JSON object whose 'answer' is the word pong."}], response_schema=SCHEMA
    )
    assert isinstance(reply.parsed, dict) and "answer" in reply.parsed


@pytest.mark.parametrize("provider,key_env,model_env", CASES)
def test_tool_selection_on_the_first_turn(provider, key_env, model_env):
    """The model picks the tool and its arguments. The tool result is not sent back, so the second turn
    (a final answer built from the result) is not covered here."""
    reply = _model(provider, key_env, model_env).generate(
        [{"role": "user", "content": "Use the tool to look for a 500-piece jigsaw puzzle."}], tools=TOOLS
    )
    assert reply.tool_calls and reply.tool_calls[0].name == "rag_search"
    assert "query" in reply.tool_calls[0].arguments
