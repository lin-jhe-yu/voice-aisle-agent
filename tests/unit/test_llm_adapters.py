"""Provider adapters, tested offline.

Responses are built from the real SDK classes (so field names are checked against the pinned SDK
versions) and handed to the adapter through a stub client. No network and no keys. A test is
skipped when its SDK is not installed (pip install -e '.[gemini]' and so on).
"""
import pytest

from voice_aisle_agent.agent.llm import (
    AnthropicChatModel,
    GeminiChatModel,
    LLMSettings,
    OpenAIChatModel,
)

MESSAGES = [
    {"role": "system", "content": "You are the router."},
    {"role": "user", "content": "science kit for a 9 year old"},
    {"role": "assistant", "content": "ok"},
    {"role": "user", "content": "under 30 dollars"},
]
TOOLS = [{"name": "rag_search", "description": "Search the catalog", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}]
SCHEMA = {"type": "object", "properties": {"intent": {"type": "string"}}, "required": ["intent"]}


class _Recorder:
    """Stub for client.<namespace>.<method>(**kwargs): records the call and returns a canned response."""

    def __init__(self, response=None, error=None):
        self.response, self.error, self.kwargs = response, error, None

    def __call__(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


def _ns(**attrs):
    return type("NS", (), attrs)()


def _with_options(client):
    """Give a stub OpenAI/Anthropic client .with_options(timeout=...) as the real SDK clients have it."""
    client.timeouts = []
    client.with_options = lambda **options: client.timeouts.append(options["timeout"]) or client
    return client


# ---------------------------------------------------------------- Gemini
@pytest.fixture
def genai_types():
    pytest.importorskip("google.genai")
    from google.genai import types
    return types


def _gemini(response, thinking=None, extra=None):
    recorder = _Recorder(response)
    client = _ns(models=_ns(generate_content=recorder))
    settings = LLMSettings(provider="gemini", model="gemini-test", thinking=thinking, max_output_tokens=256, timeout_s=7, extra=extra or {}, api_key="k")
    return GeminiChatModel(settings, "router", client=client), recorder


def test_gemini_text_reply_maps_usage_and_actual_model_id(genai_types):
    response = genai_types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": [{"text": "hello"}]}, "finish_reason": "STOP"}],
        "usage_metadata": {"prompt_token_count": 11, "candidates_token_count": 4, "thoughts_token_count": 6},
        "model_version": "gemini-test-002",
    })
    model, recorder = _gemini(response, thinking="low")
    reply = model.generate(MESSAGES)
    assert reply.text == "hello" and reply.finish_reason == "STOP"
    assert reply.model_id == "gemini-test-002"  # what Google actually answered with
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.thinking_tokens) == (11, 10, 6)
    config = recorder.kwargs["config"]
    assert config.system_instruction == "You are the router."
    assert config.max_output_tokens == 256 and config.http_options.timeout == 7000
    assert config.http_options.retry_options.attempts == 1  # the SDK must not retry on top of this layer
    assert str(config.thinking_config.thinking_level.value) == "LOW"
    roles = [c.role for c in recorder.kwargs["contents"]]
    assert roles == ["user", "model", "user"]  # system text is not part of the conversation


def test_gemini_structured_output_and_tools_are_requested(genai_types):
    response = genai_types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": [{"text": '{"intent": "product_search"}'}]}, "finish_reason": "STOP"}],
    })
    model, recorder = _gemini(response)
    reply = model.generate(MESSAGES, response_schema=SCHEMA)
    assert reply.parsed == {"intent": "product_search"}
    config = recorder.kwargs["config"]
    assert config.response_mime_type == "application/json" and config.response_json_schema == SCHEMA

    tool_response = genai_types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": [{"function_call": {"name": "rag_search", "args": {"query": "kit"}}}]}, "finish_reason": "STOP"}],
    })
    model, recorder = _gemini(tool_response)
    reply = model.generate(MESSAGES, tools=TOOLS)
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("rag_search", {"query": "kit"})]
    config = recorder.kwargs["config"]
    assert config.tools[0].function_declarations[0].name == "rag_search"
    assert config.automatic_function_calling.disable is True  # our graph runs the tools, not the SDK


def test_gemini_extra_parameters_are_passed_through(genai_types):
    response = genai_types.GenerateContentResponse.model_validate({"candidates": [{"content": {"role": "model", "parts": [{"text": "x"}]}, "finish_reason": "STOP"}]})
    model, recorder = _gemini(response, extra={"seed": 7})
    model.generate(MESSAGES)
    assert recorder.kwargs["config"].seed == 7


def test_gemini_error_codes_are_classified_for_retry(genai_types):
    from google.genai import errors
    from voice_aisle_agent.agent.llm import LLMCallError

    recorder = _Recorder(error=errors.ClientError(429, {"error": {"message": "quota"}}))
    client = _ns(models=_ns(generate_content=recorder))
    sleeps = []
    model = GeminiChatModel(LLMSettings(provider="gemini", model="m", max_retries=1, api_key="k"), "router", client=client, sleep=sleeps.append, rand=lambda: 0.0)
    with pytest.raises(LLMCallError) as info:
        model.generate(MESSAGES)
    assert info.value.status == 429 and info.value.attempts == 2 and sleeps == [1.0]


# ---------------------------------------------------------------- OpenAI
def _openai(response, thinking=None):
    recorder = _Recorder(response)
    client = _with_options(_ns(chat=_ns(completions=_ns(create=recorder))))
    settings = LLMSettings(provider="openai", model="gpt-test", thinking=thinking, max_output_tokens=300, api_key="k")
    model = OpenAIChatModel(settings, "answerer", client=client)
    model.stub_client = client
    return model, recorder


@pytest.fixture
def openai_chat():
    pytest.importorskip("openai")
    from openai.types.chat import ChatCompletion
    return ChatCompletion


def test_openai_text_reply_and_request_shape(openai_chat):
    response = openai_chat.model_validate({
        "id": "c1", "object": "chat.completion", "created": 1, "model": "gpt-test-2025",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{\"intent\": \"hello\"}"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 9, "total_tokens": 21, "completion_tokens_details": {"reasoning_tokens": 5}},
    })
    model, recorder = _openai(response, thinking="low")
    reply = model.generate(MESSAGES, response_schema=SCHEMA)
    assert reply.parsed == {"intent": "hello"} and reply.model_id == "gpt-test-2025" and reply.finish_reason == "stop"
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.thinking_tokens) == (12, 9, 5)
    request = recorder.kwargs
    assert request["max_completion_tokens"] == 300 and request["reasoning_effort"] == "low"
    assert request["messages"][0] == {"role": "system", "content": "You are the router."}
    assert request["response_format"]["json_schema"]["schema"] == SCHEMA


def test_openai_tool_calls_are_parsed(openai_chat):
    response = openai_chat.model_validate({
        "id": "c2", "object": "chat.completion", "created": 1, "model": "gpt-test",
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "rag_search", "arguments": '{"query": "kit"}'}}]}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    })
    model, recorder = _openai(response)
    reply = model.generate(MESSAGES, tools=TOOLS)
    assert [(c.name, c.arguments, c.id) for c in reply.tool_calls] == [("rag_search", {"query": "kit"}, "call_1")]
    assert recorder.kwargs["tools"][0]["function"]["name"] == "rag_search"


# ---------------------------------------------------------------- Anthropic
def _anthropic(response, thinking=None):
    recorder = _Recorder(response)
    client = _with_options(_ns(messages=_ns(create=recorder)))
    settings = LLMSettings(provider="anthropic", model="claude-test", thinking=thinking, max_output_tokens=400, api_key="k")
    model = AnthropicChatModel(settings, "critic", client=client)
    model.stub_client = client
    return model, recorder


@pytest.fixture
def anthropic_message():
    pytest.importorskip("anthropic")
    from anthropic import types
    return types.Message


def test_anthropic_text_reply_system_is_separate_and_usage_maps(anthropic_message):
    response = anthropic_message.model_validate({
        "id": "m1", "type": "message", "role": "assistant", "model": "claude-test-1", "stop_reason": "end_turn", "stop_sequence": None,
        "content": [{"type": "text", "text": "{\"intent\": \"hello\"}"}],
        "usage": {"input_tokens": 14, "output_tokens": 8, "output_tokens_details": {"thinking_tokens": 3}},
    })
    model, recorder = _anthropic(response, thinking="low")
    reply = model.generate(MESSAGES, response_schema=SCHEMA)
    assert reply.parsed == {"intent": "hello"} and reply.model_id == "claude-test-1" and reply.finish_reason == "end_turn"
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.thinking_tokens) == (14, 8, 3)
    request = recorder.kwargs
    assert request["system"] == "You are the router." and request["max_tokens"] == 400
    assert [m["role"] for m in request["messages"]] == ["user", "assistant", "user"]
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}}


def test_anthropic_thinking_off_and_tool_use(anthropic_message):
    response = anthropic_message.model_validate({
        "id": "m2", "type": "message", "role": "assistant", "model": "claude-test", "stop_reason": "tool_use", "stop_sequence": None,
        "content": [{"type": "text", "text": "searching"}, {"type": "tool_use", "id": "tu_1", "name": "rag_search", "input": {"query": "kit"}}],
        "usage": {"input_tokens": 2, "output_tokens": 2},
    })
    model, recorder = _anthropic(response, thinking="off")
    reply = model.generate(MESSAGES, tools=TOOLS)
    assert reply.text == "searching"
    assert [(c.name, c.arguments, c.id) for c in reply.tool_calls] == [("rag_search", {"query": "kit"}, "tu_1")]
    assert recorder.kwargs["thinking"] == {"type": "disabled"}
    assert recorder.kwargs["tools"][0]["input_schema"] == TOOLS[0]["parameters"]
    assert "output_config" not in recorder.kwargs


def test_missing_sdk_gives_an_install_hint(monkeypatch):
    import builtins
    from voice_aisle_agent.agent.llm import LLMConfigError

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "anthropic":
            raise ImportError("no anthropic")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    model = AnthropicChatModel(LLMSettings(provider="anthropic", model="m", api_key="k"), "critic")
    with pytest.raises(LLMConfigError, match=r"pip install -e '\.\[anthropic\]'"):
        model.generate(MESSAGES)


# ---------------------------------------------------------------- per-call timeout (the time left in the deadline)
def test_openai_and_anthropic_pass_the_per_call_timeout_through_with_options():
    pytest.importorskip("openai")
    pytest.importorskip("anthropic")
    from anthropic.types import Message as AnthropicMessage
    from openai.types.chat import ChatCompletion

    openai_model, _ = _openai(ChatCompletion.model_validate({
        "id": "c", "object": "chat.completion", "created": 0, "model": "gpt-test",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }))
    openai_model.generate(MESSAGES)
    assert openai_model.stub_client.timeouts == [60.0]  # min(LLM_TIMEOUT_S, time left in the 90 s deadline)

    anthropic_model, _ = _anthropic(AnthropicMessage.model_validate({
        "id": "m", "type": "message", "role": "assistant", "model": "claude-test", "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 1, "output_tokens": 1},
    }))
    anthropic_model.generate(MESSAGES)
    assert anthropic_model.stub_client.timeouts == [60.0]


def test_gemini_puts_the_per_call_timeout_in_the_http_options(genai_types):
    model, _ = _gemini(None)
    config = model._build_config("", None, None, timeout_s=3.5)
    assert config.http_options.timeout == 3500


# ---------------------------------------------------------------- a timeout of zero or less is never sent (issue #75)
def test_gemini_never_turns_a_tiny_timeout_into_zero_milliseconds(genai_types):
    model, _ = _gemini(None)
    assert model._build_config("", None, None, timeout_s=0.0004).http_options.timeout == 1  # rounded up, never 0
    assert model._build_config("", None, None, timeout_s=10.0).http_options.timeout == 10000
    assert model._build_config("", None, None, timeout_s=3.5).http_options.timeout == 3500
    assert model._build_config("", None, None).http_options.timeout == 7000  # the configured timeout


class _LateClock:
    """Fake clock and sleep: every sleep wakes up 5 s late."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds + 5.0


def _late_model(cls, settings, client):
    from voice_aisle_agent.agent.llm import LLMCallError

    clock = _LateClock()
    model = cls(settings, "router", client=client, sleep=clock.sleep, clock=clock)
    first = model.generate(MESSAGES)  # t=0, claims the slot; rpm=6 spaces calls 10 s apart
    assert first.text
    clock.now = 1.0
    return model, clock, LLMCallError


def test_no_adapter_receives_a_timeout_of_zero_or_less_after_a_late_throttle_sleep(genai_types):
    pytest.importorskip("openai")
    pytest.importorskip("anthropic")
    from anthropic.types import Message as AnthropicMessage
    from openai.types.chat import ChatCompletion

    common = dict(requests_per_minute=6, deadline_s=10.0, max_retries=0, api_key="k")
    openai_response = ChatCompletion.model_validate({
        "id": "c", "object": "chat.completion", "created": 0, "model": "gpt-test",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    })
    anthropic_response = AnthropicMessage.model_validate({
        "id": "m", "type": "message", "role": "assistant", "model": "claude-test", "stop_reason": "end_turn",
        "content": [{"type": "text", "text": "hi"}], "usage": {"input_tokens": 1, "output_tokens": 1},
    })
    gemini_response = genai_types.GenerateContentResponse.model_validate({
        "candidates": [{"content": {"role": "model", "parts": [{"text": "hi"}]}, "finish_reason": "STOP"}],
        "usage_metadata": {"prompt_token_count": 1, "candidates_token_count": 1},
        "model_version": "gemini-test",
    })

    recorder = _Recorder(openai_response)
    client = _with_options(_ns(chat=_ns(completions=_ns(create=recorder))))
    model, _, error = _late_model(OpenAIChatModel, LLMSettings(provider="openai", model="gpt-test", **common), client)
    with pytest.raises(error, match="deadline"):
        model.generate(MESSAGES)
    assert client.timeouts and all(t > 0 for t in client.timeouts) and len(client.timeouts) == 1

    recorder = _Recorder(anthropic_response)
    client = _with_options(_ns(messages=_ns(create=recorder)))
    model, _, error = _late_model(AnthropicChatModel, LLMSettings(provider="anthropic", model="claude-test", **common), client)
    with pytest.raises(error, match="deadline"):
        model.generate(MESSAGES)
    assert client.timeouts and all(t > 0 for t in client.timeouts) and len(client.timeouts) == 1

    seen = []

    class Recording(_Recorder):
        def __call__(self, **kwargs):
            seen.append(kwargs["config"].http_options.timeout)
            return super().__call__(**kwargs)

    client = _ns(models=_ns(generate_content=Recording(gemini_response)))
    model, _, error = _late_model(GeminiChatModel, LLMSettings(provider="gemini", model="gemini-test", **common), client)
    with pytest.raises(error, match="deadline"):
        model.generate(MESSAGES)
    assert len(seen) == 1 and all(ms >= 1 for ms in seen)  # only the first call reached the stub
