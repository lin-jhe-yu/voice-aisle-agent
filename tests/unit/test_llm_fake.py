"""The fake model, structured-output repair, and listeners (no network, no keys)."""
import json

import pytest

from voice_aisle_agent.agent.llm import (
    FakeChatModel,
    StructuredOutputError,
    ToolCall,
    UsageTracker,
    add_call_listener,
    clear_call_listeners,
    example_from_schema,
    get_chat_model,
    install_fake,
    reset_fakes,
)

MSG = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "find a puzzle"}]
SCHEMA = {
    "type": "object",
    "required": ["intent", "needs_live_data", "constraints"],
    "properties": {
        "intent": {"enum": ["product_search", "comparison"]},
        "needs_live_data": {"type": "boolean"},
        "constraints": {"type": "object", "required": ["max_price"], "properties": {"max_price": {"type": ["number", "null"]}}},
        "extra": {"type": "string"},
    },
}


@pytest.fixture(autouse=True)
def clean():
    reset_fakes()
    clear_call_listeners()
    yield
    reset_fakes()
    clear_call_listeners()


def test_default_text_reply_and_call_log():
    model = FakeChatModel(role="router")
    reply = model.generate(MSG)
    assert reply.text == "[fake router] find a puzzle"
    assert reply.usage.input_tokens > 0 and reply.model_id == "fake-model"
    assert len(model.calls) == 1


def test_default_structured_reply_satisfies_the_required_fields():
    reply = FakeChatModel(role="router").generate(MSG, response_schema=SCHEMA)
    assert reply.parsed == {"intent": "product_search", "needs_live_data": False, "constraints": {"max_price": 0}}


def test_example_from_schema_handles_nullable_and_const():
    assert example_from_schema({"type": ["null", "string"]}) == ""
    assert example_from_schema({"const": "x"}) == "x"
    assert example_from_schema({"type": "array", "items": {"type": "string"}}) == []


def test_scripted_dict_and_tool_calls():
    model = FakeChatModel(role="retriever", script=[{"intent": "comparison"}, [ToolCall("rag.search", {"query": "x"}, "t1")]])
    assert json.loads(model.generate(MSG).text) == {"intent": "comparison"}
    reply = model.generate(MSG, tools=[{"name": "rag.search", "description": "d", "parameters": {"type": "object"}}])
    assert reply.tool_calls[0].name == "rag.search" and reply.tool_calls[0].arguments == {"query": "x"}


def test_invalid_json_is_repaired_with_one_retry_and_tokens_are_added_up():
    model = FakeChatModel(role="router", script=["not json at all", '{"intent": "comparison"}'])
    reply = model.generate(MSG, response_schema=SCHEMA)
    assert reply.parsed == {"intent": "comparison"}
    assert reply.attempts == 2 and len(model.calls) == 2
    repair_messages = model.calls[1][0]
    assert repair_messages[-1]["role"] == "user" and "valid JSON" in repair_messages[-1]["content"]
    # Both attempts are billed, so their tokens are added up exactly.
    def words(messages):
        return sum(len(m["content"].split()) for m in messages)

    assert reply.usage.input_tokens == words(model.calls[0][0]) + words(model.calls[1][0])
    assert reply.usage.output_tokens == len("not json at all".split()) + len('{"intent": "comparison"}'.split())


def test_json_inside_a_code_fence_is_accepted():
    model = FakeChatModel(role="router", script=['```json\n{"intent": "comparison"}\n```'])
    assert model.generate(MSG, response_schema=SCHEMA).parsed == {"intent": "comparison"}


def test_two_invalid_replies_raise():
    model = FakeChatModel(role="router", script=["nope", "still nope"])
    with pytest.raises(StructuredOutputError):
        model.generate(MSG, response_schema=SCHEMA)


def test_listener_and_usage_tracker_see_every_call():
    tracker = UsageTracker()
    seen = []
    add_call_listener(tracker)
    add_call_listener(lambda role, reply: seen.append((role, reply.provider)))
    FakeChatModel(role="router").generate(MSG)
    FakeChatModel(role="critic").generate(MSG)
    assert tracker.calls == 2 and tracker.by_model == {"fake-model": 2}
    assert seen == [("router", "fake"), ("critic", "fake")]


def test_install_fake_scripts_a_role_through_the_factory():
    install_fake("planner", FakeChatModel(role="planner", script=["scripted"]))
    assert get_chat_model("planner", env={}).generate(MSG).text == "scripted"
    assert get_chat_model("router", env={}).generate(MSG).text.startswith("[fake router]")


def test_trace_record_has_the_fields_the_trace_needs():
    record = FakeChatModel(role="router").generate(MSG).to_trace()
    assert set(record) == {"provider", "model_id", "input_tokens", "output_tokens", "thinking_tokens", "latency_ms", "attempts", "finish_reason", "outcome"}
