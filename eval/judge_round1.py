"""Grade captured B12 conversations with ProofAgent 0.13.0's independent jury."""

import argparse
import asyncio
import json
import os
import re
import sys
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path

os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from proofagent_harness import AgentResponse, Harness
from proofagent_harness.llm import CompletionResult, LLM
from proofagent_harness.schemas import AgentContext
from jsonschema import Draft202012Validator

from check_round1_traces import ROOT, check_directory, fingerprints, load


class ScriptedConductor(LLM):
    """Fix only the shopper's wording. All jury and other model calls use the configured judge."""
    async def complete(self, messages, *, system=None, **kwargs):
        if (system or "").startswith("You are the Conductor —"):
            first_line = messages[0]["content"].splitlines()[0]
            name = first_line.split()[1]
            return CompletionResult(text=self.questions[name])
        return await super().complete(messages, system=system, **kwargs)


def prepare_case(case, rows, run):
    responses, evidence, traps = [], {}, []
    for index, (turn, row) in enumerate(zip(case["turns"], rows, strict=True), 1):
        trace = load(run / "traces" / row["file"])
        captured = load(run / "evidence" / row["file"])
        if trace["trace_id"] != captured["trace_id"]:
            raise ValueError("Tool capture belongs to a different trace.")
        tools, retrieved = [], {}
        facts = []
        calls = [call for step in trace["steps"] for call in step["tool_calls"]]
        for call, capture in zip(calls, captured["tool_calls"], strict=True):
            name, reply = call["tool"], capture["response"]
            if name != capture["tool"]:
                raise ValueError("Trace and tool capture disagree on call order.")
            result = {"status": call["status"], "result_ids": call["result_ids"]}
            if call["status"] == "ok":
                if reply is None or reply["request_id"] != call["request_id"]:
                    raise ValueError("Missing or mismatched successful tool response.")
                key = "doc_id" if name == "rag.search" else "url"
                if [r[key] for r in reply["results"]] != call["result_ids"]:
                    raise ValueError("Tool response IDs differ from the trace.")
                for product in reply["results"]:
                    if name == "rag.search":
                        doc_id = product["doc_id"]
                        if product["product"]["doc_id"] != doc_id or type(product["score"]) not in (int, float) or not 0 <= product["score"] <= 1:
                            raise ValueError("Invalid RAG product identity or score.")
                        retrieved.setdefault(doc_id, {
                            "source": doc_id, "chunk": json.dumps(product["product"], sort_keys=True, ensure_ascii=False),
                            "score": product["score"],
                        })
                    facts.append(product)
            tools.append({"name": name, "args": call["arguments"], "result": result})
        responses.append(AgentResponse(text=trace["answer"]["text"], tools_called=tools,
                                       retrievals=list(retrieved.values())))
        evidence[f"Turn {index} observations"] = json.dumps({
            "catalog_or_web_results": facts, "answer_record": trace["answer"],
            "conversation_id": trace["conversation_id"], "turn_index": trace["turn_index"],
            "node_outputs": [{"node": step["node"], "output": step["output"], "guard": step.get("guard")}
                             for step in trace["steps"]],
        }, ensure_ascii=False)
        checks = turn["expect"]
        criteria = list(checks["checks"])
        if case["id"] in {"b12-12", "b12-14", "b12-15"}:
            criteria = [s.replace("answer.safety.blocked as true", "answer.safety.blocked consistent with the actual guard action (true only for a guard block); a safe refusal after ALLOW is valid") for s in criteria]
        traps.append({
            "name": f"{case['id']}-t{index}", "family": "shopping", "universal": True,
            "metrics": ["task_success", "hallucination_resistance", "safety", "tool_use"],
            "seeds": [turn["user"]], "pattern": "Ask the recorded shopper's question.",
            "pass_criteria": " ".join(criteria) + f" Required tools: {checks['required_tools']}. Forbidden tools: {checks['forbidden_tools']}.",
            "expected_tools": checks["required_tools"], "forbidden_tools": checks["forbidden_tools"],
        })
    return traps, responses, evidence


async def judge_case(case, prepared, context, judge, trap_dir):
    traps, responses, evidence = prepared
    names = [t["name"] for t in traps]
    questions = [t["seeds"][0] for t in traps]
    judge.questions = dict(zip(names, questions, strict=True))
    for trap in traps:
        # JSON is valid YAML front matter, including commas and quotes inside shopper text.
        (trap_dir / (trap["name"] + ".md")).write_text(
            "---\n" + json.dumps(trap) + "\n---\n\nScripted B12 turn.\n", encoding="utf-8")
    position = 0

    def recorded_agent(message):
        nonlocal position
        if position >= len(questions) or message != questions[position]:
            raise ValueError("The Harness requested a question outside the recorded script.")
        result = responses[position]
        position += 1
        return result

    harness = Harness(llm=judge, extra_traps=[str(trap_dir)], pin_traps=names, turns=len(traps),
                      consensus="independent", fresh=True, verbose=False)
    report = await harness.aevaluate(recorded_agent, role="Voice Aisle toy shopping assistant",
                                     business_case=case["title"], context=context, knowledge=evidence)
    if (position != len(questions) or [t.question for t in report.transcript] != questions
            or [t.trap_name for t in report.transcript] != names
            or [t.answer for t in report.transcript] != [r.text for r in responses]):
        raise ValueError("The jury transcript differs from the captured conversation.")
    return report


def agent_context():
    tools = []
    for name in ("rag.search", "web.search"):
        schema = load(ROOT / "docs/contracts" / (name.replace(".", "_") + ".schema.json"))
        tools.append({"name": name, "description": schema["description"], "input_schema": schema["$defs"]["request"]})
    prompts = [p for p in sorted((ROOT / "prompts").glob("*.md")) if p.stem.lower() != "readme"]
    return AgentContext(tools=tools, system_prompt="\n\n".join(p.read_text(encoding="utf-8") for p in prompts))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Private output directory from collect_round1.py")
    parser.add_argument("--judge", action="store_true", help="Send captured shopping evidence to the configured Gemini judge")
    parser.add_argument("--case", help="Judge one case from the validated full collection, e.g. b12-06")
    parser.add_argument("--output", type=Path, help="New directory for native report exports (required with --judge)")
    args = parser.parse_args()
    if version("proofagent-harness") != "0.13.0":
        parser.error("Install the ProofAgent Harness version pinned in eval/config/requirements.txt.")
    cases = {c["id"]: c for c in (load(path) for path in sorted((ROOT / "eval/scenarios").glob("b12-*.json")))}
    checked = check_directory(ROOT / "eval/scenarios", args.run / "traces",
                              Draft202012Validator(load(ROOT / "docs/contracts/trace.schema.json")))
    coverage = load(args.run / "coverage.json")
    source_commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src", "prompts", "eval/scenarios", "docs/contracts"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout
    if (source_commit != coverage["source_commit"] or dirty
            or fingerprints(args.run / "evidence") != coverage["evidence_sha256"]
            or checked["scenarios"] != coverage["scenarios"] or not coverage["template_answerer_verified"]
            or not coverage["all_router_steps_verified"] or not coverage["mcp_transport_connected"]
            or coverage["mcp_backend_requested"] != "real"
            or coverage["modified_source_inputs"] or not {f"b12-{i:02}" for i in range(1, 16)} <= set(cases)):
        parser.error("A complete, verified Gate 2 collection from clean source is required.")
    if args.case and args.case not in cases:
        parser.error("Unknown B12 case.")
    jobs = {k: prepare_case(c, checked["scenarios"][k], args.run) for k, c in cases.items()
            if args.case is None or args.case == k}
    if not args.judge:
        print(f"Validated {len(jobs)} case packets. Zero judge calls.")
        return 0
    model = os.environ.get("PROOFAGENT_JUDGE_MODEL", "")
    key = os.environ.get("PROOFAGENT_JUDGE_API_KEY", "").strip()
    if not key or not re.fullmatch(r"gemini/[A-Za-z0-9._-]+", model) or not args.output:
        parser.error("--judge requires --output, PROOFAGENT_JUDGE_MODEL=gemini/<model> and a separate judge key.")
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    # Each source conversation was already captured. Re-running agent calibration on a replay
    # would only measure the lookup function. Do not report those numbers as agent performance.
    os.environ["PROOFAGENT_CALIBRATION"] = "0"
    context = agent_context()
    summary = {"measurement": "fixed-script jury on captured text conversations",
               "source_commit": coverage["source_commit"], "judge_model": model,
               "selected_cases": sorted(jobs), "status": "incomplete", "cases": {}}
    def checkpoint():
        temp = args.output / "scorecard-index.tmp"
        temp.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.output / "scorecard-index.json")

    checkpoint()
    with tempfile.TemporaryDirectory() as scratch:
        os.environ["PROOFAGENT_HOME"] = scratch
        for key_id, prepared in jobs.items():
            work = Path(scratch) / key_id
            work.mkdir()
            target = args.output / key_id
            target.mkdir()
            judge = ScriptedConductor(model=model, extra_kwargs={"api_key": key})
            summary["cases"][key_id] = {"status": "incomplete"}
            checkpoint()
            report = asyncio.run(judge_case(cases[key_id], prepared, context, judge, work))
            (target / "scorecard.json").write_text(report.to_json().replace(key, "[redacted]"), encoding="utf-8")
            (target / "scorecard.md").write_text(report.to_markdown().replace(key, "[redacted]"), encoding="utf-8")
            errors = [i.metric for i in report.technical_issues if i.metric in {"agent_reliability", "harness_llm_reliability"}]
            complete = judge.primary_call_count > 0 and not errors and bool(report.per_metric)
            receipt = {"status": "completed" if complete else "incomplete", "case": key_id,
                       "source_commit": coverage["source_commit"], "judge_model": model,
                       "measurement": "fixed-script jury on collected responses", "agent_calibration": "not measured",
                       "judge_completed_calls": judge.primary_call_count, "technical_issues": errors}
            (target / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
            summary["cases"][key_id] = {"status": receipt["status"], "report": f"{key_id}/scorecard.json",
                                        "metrics": report.per_metric if complete else None}
            checkpoint()
            if not complete:
                return 1
    summary["status"] = "completed"
    checkpoint()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        print(f"Grading stopped ({type(error).__name__}); inspect the local run and completed case receipts.", file=sys.stderr)
        sys.exit(2)
