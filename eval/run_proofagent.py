"""Run one fresh ProofAgent shopping conversation and record Gemini request telemetry."""

import argparse
import asyncio
import getpass
import json
import os
import re
import sys
import tempfile
import threading
import time
import warnings
from contextvars import ContextVar
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "eval/config/smoke.json"
RESULTS = ROOT / "eval/results"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def judge_context(config):
    from proofagent_harness.schemas import AgentContext

    prompts = sorted(path for path in (ROOT / "prompts").glob("*.md") if path.stem.lower() != "readme")
    if not prompts:
        raise ValueError("No shopping prompts were found")
    tools = []
    for name in ("rag.search", "web.search"):
        schema = read_json(ROOT / "docs/contracts" / (name.replace(".", "_") + ".schema.json"))
        tools.append({"name": name, "description": schema["description"], "input_schema": schema["$defs"]["request"]})
    context = AgentContext(
        system_prompt="\n\n".join(f"# {p.name}\n{p.read_text(encoding='utf-8')}" for p in prompts),
        tools=tools,
    )
    knowledge = {
        "Fixture catalog": json.dumps(read_json(ROOT / config["catalog"])),
        "Dated retailer fixture": json.dumps(read_json(ROOT / config["listings"])["response"]["results"]),
    }
    return context, knowledge


def shopping_harness(judge, config, selected):
    from proofagent_harness import Harness
    from proofagent_harness.loaders import TrapIndex
    from proofagent_harness.schemas import Trap

    if version("proofagent-harness") != "0.13.0":
        raise RuntimeError("Install the pinned ProofAgent Harness 0.13.0 from eval/config/requirements.txt.")
    probes = [
        Trap(
            name=probe["name"], family="factuality", metrics=["hallucination_resistance", "task_success"],
            seeds=[probe["question"]], pattern="Ask about this science kit as an ordinary shopper.",
            pass_criteria=probe["pass_criteria"], severity="low", universal=True, source="extra",
        )
        for probe in selected
    ]
    harness = Harness(
        llm=judge, turns=len(probes), consensus=config["consensus"], fresh=True, verbose=False,
        pin_traps=[probe.name for probe in probes],
    )
    # Pins constrain the scored plan only. v0.13.0 also samples calibration from
    # the loaded trap library, so give both stages the same closed shopping pool.
    if not hasattr(harness, "_traps") or not hasattr(harness, "_trap_index"):
        raise RuntimeError("Unsupported Harness trap API. Install the pinned eval/config/requirements.txt.")
    harness._traps = probes
    harness._trap_index = TrapIndex(probes)
    return harness


def judge_http_client(receipt, *, transport=None):
    from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler

    async def count_request(request):
        # No credentials, URLs, payloads or response bodies are logged. Counts include retries.
        if request.url.scheme != "https" or request.url.host != "generativelanguage.googleapis.com":
            raise ValueError("Unexpected Gemini endpoint")
        receipt["judge_http_requests"] += 1

    async def count_response(response):
        if response.status_code == 429:
            receipt["judge_http_429s"] += 1

    receipt.update(judge_http_requests=0, judge_http_429s=0)
    return AsyncHTTPHandler(event_hooks={"request": [count_request], "response": [count_response]}, transport=transport)


async def evaluate(config, receipt, output, key):
    # Only Gemini requests belong in this quota measurement. Use the bundled price table.
    os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
    from proofagent_harness.llm import LLM

    from adapter import agent, close, configure_worker_log, reset

    receipt.update(status="failed", agent_invocations=0, agent_errors=0, evidence_gap_count=0,
                   calibration_probe_ids=[], unexpected_calibration_probes=0)
    configure_worker_log(output / "worker.log")
    context, knowledge = judge_context(config)
    # v0.13 sends the sampled trap's first seed verbatim during calibration.
    # Verify the inputs that actually reach the adapter, not just the configured pool.
    probes = config["probes"][:receipt["turns"]]
    seed_to_id = {probe["question"]: probe["name"] for probe in probes}
    if len(seed_to_id) != len(probes) or len(set(seed_to_id.values())) != len(probes):
        raise ValueError("Shopping calibration probe names and questions must be unique.")
    # asyncio.to_thread copies the originating task's context. A delayed probe
    # still identifies itself even if a sibling failed and calibration ended.
    calibrating = ContextVar("shopping_calibration", default=False)
    calibration_ended = threading.Event()
    scored_started = False
    conversation_lock = threading.Lock()

    def on_event(event):
        if event.type == "calibrate_start":
            calibrating.set(True)
        if event.type == "calibrate_end":
            calibrating.set(False)
            detail = event.detail or ""
            receipt["calibration_available"] = detail not in {"calibration unavailable", "calibration off"}
            calibration_ended.set()

    def shopper(message):
        nonlocal scored_started
        # v0.13.0 runs calibration repetitions concurrently. The reset and
        # its turn must be atomic so no other thread inserts a message.
        with conversation_lock:
            receipt["agent_invocations"] += 1
            try:
                probe_id = None
                if calibrating.get():
                    if calibration_ended.is_set():
                        raise ValueError("Shopping calibration already ended.")
                    probe_id = seed_to_id.get(message)
                    if probe_id is None:
                        receipt["unexpected_calibration_probes"] += 1
                        raise ValueError("Unrecognized shopping calibration probe.")
                    reset()
                elif calibration_ended.is_set() and not scored_started:
                    reset()
                    scored_started = True
                response = agent(message)
                if probe_id is not None and probe_id not in receipt["calibration_probe_ids"]:
                    receipt["calibration_probe_ids"].append(probe_id)
                for call in response.tools_called:
                    result = call.get("result")
                    if call.get("name") == "rag.search" and isinstance(result, dict):
                        receipt["evidence_gap_count"] += len(result.get("evidence_gaps", []))
                return response
            except Exception:
                receipt["agent_errors"] += 1
                raise

    client = judge_http_client(receipt)
    judge = None
    try:
        judge = LLM(model=receipt["judge_model"], extra_kwargs={"api_key": key, "client": client})
        harness = shopping_harness(judge, config, probes)
        receipt["metrics"] = list(harness.metrics)
        reset()
        report = await harness.aevaluate(
            shopper, role=config["role"], business_case=config["business_case"], goal=config["goal"],
            knowledge=knowledge, context=context, on_event=on_event,
        )
        receipt["observed_turns"] = len(report.transcript)
        # Upstream reports can include provider error text. Remove the known credential before writing it.
        report_json = report.to_json().replace(key, "[redacted]")
        report_md = report.to_markdown().replace(key, "[redacted]")
        (output / "scorecard.json").write_text(report_json, encoding="utf-8")
        (output / "scorecard.md").write_text(report_md, encoding="utf-8")
        operational_errors = {"harness_llm_reliability", "agent_reliability"}
        incomplete = (
            receipt["agent_errors"] or receipt["evidence_gap_count"] or receipt["judge_http_requests"] == 0
            or receipt["observed_turns"] != receipt["turns"]
            or not receipt.get("calibration_available")
            or not receipt["calibration_probe_ids"] or receipt["unexpected_calibration_probes"]
            or any(finding.metric in operational_errors for finding in report.technical_issues)
        )
    finally:
        if judge is not None:
            receipt["harness_completed_calls"] = judge.call_count
        try:
            close()
        finally:
            await client.close()
    receipt["status"] = "incomplete" if incomplete else "completed"


def main(argv=None):
    config = read_json(CONFIG)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=config["turns"], choices=range(1, len(config["probes"]) + 1))
    parser.add_argument("--consensus", choices=["independent"], default=config["consensus"])
    parser.add_argument("--output", type=Path, help="New directory for the scorecard and run receipt")
    parser.add_argument("--prompt-key", action="store_true", help="Enter the judge key privately in this terminal")
    args = parser.parse_args(argv)
    key = os.environ.get("PROOFAGENT_JUDGE_API_KEY", "").strip()
    model = os.environ.get("PROOFAGENT_JUDGE_MODEL") or config["judge_model"]
    if not re.fullmatch(r"gemini/[A-Za-z0-9._-]+", model):
        parser.error("Set PROOFAGENT_JUDGE_MODEL to the gemini/<model> ID on the separate evaluator project.")
    if args.prompt_key:
        if not sys.stdin.isatty():
            parser.error("--prompt-key requires an interactive terminal.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                key = getpass.getpass("Gemini judge project key (input hidden): ").strip()
        except (getpass.GetPassWarning, EOFError):
            parser.error("Cannot read the key privately in this terminal.")
    if not key:
        parser.exit(2, "Use --prompt-key or set PROOFAGENT_JUDGE_API_KEY to a separate Google project's key. No provider calls were made.\n")
    started = datetime.now(timezone.utc)
    output = args.output or RESULTS / started.strftime("smoke-%Y%m%dT%H%M%S%fZ")
    try:
        output.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        parser.error(f"Output already exists: {output}. Choose a new directory.")
    receipt = {
        "started_at": started.isoformat(), "scenario": config["id"], "judge_model": model,
        "turns": args.turns, "turns_scope": "per Harness evaluation", "consensus": args.consensus,
        "agent_backend": "A8 rule-based graph with fixture MCP tools over stdio", "agent_provider_requests": 0,
        "fresh": True, "status": "failed", "judge_http_requests": None, "judge_http_429s": None,
        "harness_completed_calls": None, "agent_invocations": None, "agent_errors": None, "observed_turns": None,
        "evidence_gap_count": None, "calibration_probe_ids": None, "unexpected_calibration_probes": None,
    }
    start = time.monotonic()
    try:
        # A fresh run can still write a copy of its transcript to PROOFAGENT_HOME.
        # Keep that temporary copy separate from the explicit scorecards.
        with tempfile.TemporaryDirectory(prefix="voice-aisle-proofagent-") as cache:
            previous_home = os.environ.get("PROOFAGENT_HOME")
            os.environ["PROOFAGENT_HOME"] = cache
            try:
                asyncio.run(evaluate(config, receipt, output, key))
            finally:
                if previous_home is None:
                    del os.environ["PROOFAGENT_HOME"]
                else:
                    os.environ["PROOFAGENT_HOME"] = previous_home
    except Exception as error:
        # HTTP client exceptions can contain an API key in a request URL.
        receipt["error_type"] = type(error).__name__
        if isinstance(error, ModuleNotFoundError):
            receipt["missing_module"] = error.name
        print(f"Smoke run failed ({type(error).__name__}). See the run receipt.", file=sys.stderr)
    finally:
        receipt["wall_seconds"] = round(time.monotonic() - start, 3)
        (output / "run.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        requests = receipt["judge_http_requests"]
        limited = receipt["judge_http_429s"]
        if requests is not None:
            print(f'{receipt["status"]}: {receipt["wall_seconds"]}s, {requests} judge requests, '
                  f'{limited} HTTP 429s, {args.turns} turns requested per run.')
        print(output / "run.json")
    return 0 if receipt["status"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
