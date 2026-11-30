"""Collect B12's exact scripted text turns through the Gate 2 application backend."""

import argparse
import json
import os
import sys
import subprocess
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from check_round1_traces import ROOT, check_directory, fingerprints, load


def dump(path, data):
    with path.open("x", encoding="utf-8") as output:
        json.dump(data, output, indent=2, ensure_ascii=False, allow_nan=False)
        output.write("\n")


def routing_mode(trace):
    router = next((step for step in trace["steps"] if step["node"] == "router"), None)
    if router is None:
        blocked = any(step["node"] == "guard_in" and (step.get("guard") or {}).get("action") == "BLOCK"
                      for step in trace["steps"])
        return "guard_block" if blocked else "router_missing"
    real_success = any(call["outcome"] == "ok" and call["provider"] in {"gemini", "anthropic", "openai"}
                       for call in router["llm_calls"])
    if not real_success or "rules decided" in router["summary"] or any(
        str(error).startswith("router:") and "used rules" in str(error) for error in trace["errors"]
    ):
        return "router_unverified"
    return "model"


def collect(backend, cases, output, new_conversation, run_typed):
    if not backend.live_tools or backend.deps.llm is None:
        raise ValueError("The application needs a live MCP connection and a configured router.")
    traces = output / "traces"
    evidence = output / "evidence"
    traces.mkdir(mode=0o700)
    evidence.mkdir(mode=0o700)
    routing = {}
    for path in cases:
        case = load(path)
        records = []

        def capture_tool(name, call):
            def capture(arguments):
                record = {"tool": name, "response": None}
                records.append(record)
                response = call(arguments)
                record["response"] = deepcopy(response)
                return response
            return capture

        deps = replace(backend.deps, rag_search=capture_tool("rag.search", backend.deps.rag_search),
                       web_search=capture_tool("web.search", backend.deps.web_search))
        conversation = new_conversation(replace(backend, deps=deps))
        case_modes = []
        for index, turn in enumerate(case["turns"]):
            records.clear()
            trace = run_typed(conversation, turn["user"], speak_answer=False)
            name = f"{path.stem}-t{index + 1:02}.json"
            dump(traces / name, trace)
            dump(evidence / name, {"trace_id": trace["trace_id"], "tool_calls": records})
            case_modes.append(routing_mode(trace))
        routing[case["id"]] = case_modes
    return routing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Allow live agent-router and configured search calls")
    parser.add_argument("--output", type=Path, help="New directory for private traces and raw MCP evidence")
    args = parser.parse_args()
    if not args.live:
        parser.error("Use --live for agent and search requests. To check saved traces offline use check_round1_traces.py.")
    from voice_aisle_agent.ui.live import build_backend, new_conversation, run_typed

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output or ROOT / "logs" / f"c2-text-{stamp}"
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    cases = ROOT / "eval/scenarios"
    case_paths = sorted(cases.glob("b12-*.json"))
    case_ids = [load(path)["id"] for path in case_paths]
    if len(set(case_ids)) != len(case_ids) or not {f"b12-{i:02}" for i in range(1, 16)} <= set(case_ids):
        raise ValueError("The full B12 scenario set is missing or contains duplicate IDs.")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal",
                            "--", "src", "prompts", "eval/scenarios", "docs/contracts"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout
    validator = Draft202012Validator(load(ROOT / "docs/contracts/trace.schema.json"))
    if dirty:
        parser.error("Commit or shelve changes to the agent, prompts, scenarios or contracts before collection.")
    # The MCP process defaults to a fixture backend. Explicitly select its indexed catalog.
    os.environ["MCP_BACKEND"] = "real"
    backend = build_backend(allow_external_guard=False)    # decision 008: the evaluation never sends Round 1 text to an external guard, whatever the shell sets
    try:
        routing = collect(backend, case_paths, output, new_conversation, run_typed)
        receipt = check_directory(cases, output / "traces", validator)
        receipt.update(source_commit=commit, modified_source_inputs=bool(dirty),
                       mcp_backend_requested="real", mcp_transport_connected=backend.live_tools,
                       routing_evidence=routing,
                       evidence_sha256=fingerprints(output / "evidence"))
        receipt["template_answerer_verified"] = not any(
            step["llm_calls"] for path in (output / "traces").glob("*.json")
            for step in load(path)["steps"] if step["node"] in {"answerer", "critic"}
        )
        receipt["all_router_steps_verified"] = all(
            mode in {"model", "guard_block"} for modes in routing.values() for mode in modes
        )
        dump(output / "coverage.json", receipt)
        print(f"Saved the text-run coverage receipt to {output / 'coverage.json'}")
        return 0 if receipt["template_answerer_verified"] and receipt["all_router_steps_verified"] else 1
    finally:
        backend.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        # Provider exceptions may contain request details. Partial local evidence remains on disk.
        print(f"Collection stopped ({type(error).__name__}). Check configuration and saved traces.", file=sys.stderr)
        sys.exit(2)
