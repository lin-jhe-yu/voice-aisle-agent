"""Live checks against the real providers. Skipped unless the key is set, and never run by default.

Run one provider:   GEMINI_API_KEY=... LLM_LIVE_GEMINI_MODEL=<model id> python -m pytest tests/live -m live
Each call costs a fraction of a cent. These tests exist to prove the layer really switches providers.
"""
import os

import pytest

from voice_aisle_agent.agent.llm import LLMSettings, get_chat_model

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
    settings = LLMSettings(provider=provider, model=model_id, api_key=key, max_output_tokens=300, **overrides)
    return get_chat_model("router", settings=settings)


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
def test_tool_call_round_trip(provider, key_env, model_env):
    reply = _model(provider, key_env, model_env).generate(
        [{"role": "user", "content": "Use the tool to look for a 500-piece jigsaw puzzle."}], tools=TOOLS
    )
    assert reply.tool_calls and reply.tool_calls[0].name == "rag_search"
    assert "query" in reply.tool_calls[0].arguments
