"""C2 binds tool checks to the exact user script and one fresh conversation per case."""
import copy
import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))
from check_round1_traces import check_directory


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def setup_run(tmp_path):
    cases, traces = tmp_path / "cases", tmp_path / "traces"
    cases.mkdir()
    traces.mkdir()
    question = {"user": "One?", "expect": {"required_tools": ["rag.search"], "forbidden_tools": ["web.search"]}}
    casespec = {"id": "b12-01", "turns": [question, {**question, "user": "Two?"}]}
    write(cases / "b12-01-test.json", casespec)
    trace = {"trace_id": "t0", "conversation_id": "c1", "turn_index": 0, "input": {"text": "One?", "modality": "text"},
             "steps": [{"tool_calls": [{"tool": "rag.search", "status": "ok"}]}],
             "answer": {"safety": {"blocked": False}}}
    write(traces / "z.json", trace)
    second = copy.deepcopy(trace)
    second.update(trace_id="t1", turn_index=1, input={"text": "Two?", "modality": "text"})
    second["steps"] = [{"tool_calls": [{"tool": "web.search", "status": "error"}]}]
    write(traces / "a.json", second)
    return cases, traces


def test_turn_order_and_failed_forbidden_attempt(tmp_path):
    cases, traces = setup_run(tmp_path)
    result = check_directory(cases, traces, Draft202012Validator({}))
    assert result["turns_meeting_tool_name_expectations"] == 1
    assert [r["file"] for r in result["scenarios"]["b12-01"]] == ["z.json", "a.json"]
    row = result["scenarios"]["b12-01"][1]
    assert row["failed_tools"] == row["forbidden_attempts"] == ["web.search"]
    assert row["missing_required"] == ["rag.search"]


@pytest.mark.parametrize("change", [
    {"trace_id": "t0"}, {"turn_index": 0}, {"turn_index": 3}, {"conversation_id": "c2"},
    {"input": {"text": "Changed", "modality": "text"}},
    {"input": {"text": "Two?", "modality": "audio"}},
])
def test_reject_mixed_or_unmatched_runs(tmp_path, change):
    cases, traces = setup_run(tmp_path)
    path = traces / "a.json"
    write(path, {**json.loads(path.read_text()), **change})
    with pytest.raises(ValueError):
        check_directory(cases, traces, Draft202012Validator({}))


def test_missing_case_and_schema_errors(tmp_path):
    cases, traces = setup_run(tmp_path)
    with pytest.raises(ValueError, match="schema"):
        check_directory(cases, traces, Draft202012Validator({"required": ["missing"]}))
    for path in traces.glob("*.json"):
        path.unlink()
    with pytest.raises(ValueError, match="Missing complete conversations"):
        check_directory(cases, traces, Draft202012Validator({}))


def test_collector_isolates_cases_and_keeps_rag_replies_with_their_turn(tmp_path):
    from dataclasses import make_dataclass
    from collect_round1 import collect

    cases, _ = setup_run(tmp_path)
    third = {"id": "b12-02", "turns": [{"user": "Three?", "expect": {"required_tools": [], "forbidden_tools": []}}]}
    write(cases / "b12-02-test.json", third)
    output = tmp_path / "out"
    output.mkdir()
    deps_cls = make_dataclass("Dependencies", ["rag_search", "web_search", "llm"])
    backend_cls = make_dataclass("Backend", ["deps", "live_tools"])
    backend = backend_cls(deps_cls(lambda q: {"results": [q]}, lambda q: {}, object()), True)
    conversations = []

    def new_conversation(backend):
        conversation = {"rag": backend.deps.rag_search, "messages": []}
        conversations.append(conversation)
        return conversation

    def typed(conversation, text, *, speak_answer):
        assert not speak_answer
        if text == "One?":
            conversation["rag"]({"doc_id": "one"})
        conversation["messages"].append(text)
        return {"trace_id": text, "errors": [], "steps": [
            {"node": "router", "summary": "", "llm_calls": [{"provider": "gemini", "outcome": "ok"}]}
        ]}

    modes = collect(backend, sorted(cases.glob("*.json")), output, new_conversation, typed)
    assert [c["messages"] for c in conversations] == [["One?", "Two?"], ["Three?"]]
    assert modes == {"b12-01": ["model", "model"], "b12-02": ["model"]}
    first, second, third = [json.loads(p.read_text()) for p in sorted((output / "evidence").glob("*.json"))]
    assert first["tool_calls"] == [{"tool": "rag.search", "response": {"results": [{"doc_id": "one"}]}}]
    assert second["tool_calls"] == third["tool_calls"] == []


@pytest.mark.parametrize("summary, provider, outcome, expected", [
    ("model reply repaired", "gemini", "ok", "model"),
    ("model reply not used; rules decided", "gemini", "ok", "router_unverified"),
    ("product search", "fake", "ok", "router_unverified"),
    ("product search", "gemini", "error", "router_unverified"),
])
def test_router_provenance(summary, provider, outcome, expected):
    from collect_round1 import routing_mode

    node = {"node": "router", "summary": summary, "llm_calls": [{"provider": provider, "outcome": outcome}]}
    assert routing_mode({"steps": [node], "errors": []}) == expected


def test_guard_can_bypass_router():
    from collect_round1 import routing_mode

    assert routing_mode({"steps": [{"node": "guard_in", "guard": {"action": "BLOCK"}}], "errors": []}) == "guard_block"
    assert routing_mode({"steps": [], "errors": []}) == "router_missing"
