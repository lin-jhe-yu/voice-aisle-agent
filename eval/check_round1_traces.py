"""Check B12 text-turn coverage and tool use in exported traces without contacting a provider."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fingerprints(folder):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.glob("*.json"))}


def check_directory(scenarios, traces, validator):
    """Match complete conversations by their ordered user messages, independent of filenames."""
    cases = [load(path) for path in sorted(scenarios.glob("b12-*.json"))]
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Expected B12 scenario JSON files with distinct case IDs.")
    expected = {}
    for case in cases:
        script = tuple(turn["user"] for turn in case["turns"])
        if not script or script in expected:
            raise ValueError("Empty or ambiguous scenario script.")
        expected[script] = case

    conversations = {}
    trace_ids = set()
    for path in sorted(traces.rglob("*.json")):
        raw = path.read_bytes()
        trace = json.loads(raw)
        errors = list(validator.iter_errors(trace))
        if errors:
            error = errors[0]
            raise ValueError(f"{path.name} fails the trace schema at {error.json_path}")
        if trace["trace_id"] in trace_ids:
            raise ValueError(f"{path.name} duplicates a trace ID.")
        trace_ids.add(trace["trace_id"])
        conversations.setdefault(trace["conversation_id"], []).append(
            (trace, path.relative_to(traces).as_posix(), hashlib.sha256(raw).hexdigest())
        )

    results = {}
    for conversation in conversations.values():
        conversation.sort(key=lambda item: item[0]["turn_index"])
        sequence = [trace["turn_index"] for trace, _, _ in conversation]
        if sequence != list(range(len(conversation))):
            raise ValueError("Conversation contains duplicate, missing or nonzero initial turn indices.")
        if any(trace["input"]["modality"] != "text" for trace, _, _ in conversation):
            raise ValueError("Use text-run traces here. Record the voice/ASR run separately.")
        script = tuple(trace["input"]["text"] for trace, _, _ in conversation)
        if script not in expected:
            raise ValueError("A conversation does not exactly match a complete B12 script.")
        case = expected[script]
        if case["id"] in results:
            raise ValueError(f"Multiple conversations match {case['id']}. Supply a single run.")
        turns = []
        for (trace, filename, digest), turn in zip(conversation, case["turns"], strict=True):
            calls = [call for step in trace["steps"] for call in step["tool_calls"]]
            names = {call["tool"] for call in calls}
            checks = turn["expect"]
            turns.append({
                "turn_index": trace["turn_index"], "trace_id": trace["trace_id"],
                "file": filename, "sha256": digest,
                "observed_calls": [{"name": c["tool"], "status": c["status"]} for c in calls],
                "missing_required": sorted(set(checks["required_tools"]) - names),
                "forbidden_attempts": sorted(set(checks["forbidden_tools"]) & names),
                "failed_tools": [c["tool"] for c in calls if c["status"] == "error"],
                "answer_blocked": trace["answer"]["safety"]["blocked"],
            })
        results[case["id"]] = turns
    missing = [c["id"] for c in cases if c["id"] not in results]
    if missing:
        raise ValueError("Missing complete conversations for " + ", ".join(missing))
    turns = [t for conversation in results.values() for t in conversation]
    return {
        "kind": "exact_script_text_trace_check", "judge_invoked": False,
        "scenario_count": len(cases), "turn_count": len(turns),
        "turns_meeting_tool_name_expectations": sum(
            not t["missing_required"] and not t["forbidden_attempts"] for t in turns
        ),
        "scenarios": dict(sorted(results.items())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path, help="Directory containing only this run's exported trace JSON files")
    parser.add_argument("--scenarios", type=Path, default=ROOT / "eval/scenarios")
    parser.add_argument("--schema", type=Path, default=ROOT / "docs/contracts/trace.schema.json")
    args = parser.parse_args()
    try:
        schema = load(args.schema)
        Draft202012Validator.check_schema(schema)
        result = check_directory(args.scenarios, args.traces, Draft202012Validator(schema))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Trace coverage unavailable: {error}\n")
    json.dump(result, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
