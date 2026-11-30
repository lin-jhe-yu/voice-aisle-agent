# ProofAgent evaluation methodology

## C2 Round 1: 15 scenarios, 17 text turns

The [Round 1 report](../../eval/results/round1/report.md) records the evaluation at `c8858cb488893d8720bc8ad15705129b53fee2cf`. Each B12 scenario started a fresh conversation. B12-05 and B12-06 each included a follow-up in the same conversation, bringing the total to 17 turns. The collector used the real MCP backend, the model router and the template answerer. The input guard stopped one turn before routing.

ProofAgent replayed the captured answers for an independent Gemini jury. The [scorecard](../../eval/results/round1/scorecard.md) reports scores for all 15 scenarios. Tool selection matched expectations on 15 of 17 turns. Voice quality and end-to-end latency were outside the scope of this text run. See the [run instructions and grading provenance](../../eval/results/round1/run.md) for the capture and grading steps.

## B13 smoke evaluation

The first smoke evaluates one shopping conversation about a science kit for a nine-year-old with a $30 budget. It measures whether the chosen Gemini judge can complete a short run and how many HTTP attempts it consumes. Record the billing tier when reporting a live run. The shopping graph uses rule-based nodes. Its worker opens one stdio MCP session and calls both `rag.search` and `web.search` against the fixture backend. Catalog products and dated retailer listings are synthetic. The shopping side works offline, so these runs exercise tool use and citations without measuring production retrieval or model-generated answers.

## Run one scenario

Use the repository setup in the README to install the shopping package into `.venv`. From the project root, create the isolated judge environment once (Python 3.11+).

```sh
python3 -m venv .venv-eval
.venv-eval/bin/python -m pip install "pip==26.3"
.venv-eval/bin/python -m pip install --uploaded-prior-to 2026-11-09 -r eval/config/requirements.txt
```

Use a Gemini key from a **separate Google project** for the judge. For a free-tier measurement, select a model available on that tier. Set `PROOFAGENT_JUDGE_MODEL=gemini/<model-id>` to override the model in [smoke.json](../../eval/config/smoke.json). The fixture agent requires no provider key. To enter the judge key privately at a terminal, run:

```sh
make eval EVAL_ARGS="--prompt-key --turns 3 --consensus independent"
```

For a configured evaluation environment, the runner also accepts `PROOFAGENT_JUDGE_API_KEY`. In either case the worker runs in `.venv` and receives no judge credential. By default, each run creates a new `eval/results/smoke-*/` directory. Git ignores these directories. Use the following files to review a run.

| File | What it records |
| --- | --- |
| `run.json` | Completion status, request counts and elapsed time, including when a run fails. |
| `scorecard.json`, `scorecard.md` | The transcript and scores when the Harness returns a report. Tool failures passed to the judge use a fixed error code. |
| `worker.log` | Local diagnostics with the trace ID, tool arguments, returned IDs and error codes. Tool arguments can include the shopper's search terms. The worker reserves the original stdout for protocol replies. |
| `mcp_tool_calls.jsonl` | One audit record per call handled by the MCP server. It includes the timestamp, tool, source, request and response or error. For a successful call, match `response.request_id` here to `tools_called[].result.request_id` in the transcript to inspect exactly which rows the server returned. |

## Read the results

| Field in run.json | Meaning |
| --- | --- |
| `wall_seconds` | Elapsed wall-clock seconds for this run, including the worker, calibration, judging and any retries. |
| `judge_http_requests` | Gemini HTTP request attempts observed by the evaluator, including retries. |
| `judge_http_429s` | Observed Gemini rate-limit responses, including those followed by a successful retry. |
| `agent_errors` | Rejected or failed shopper invocations, including calibration. Any such error keeps a finished run incomplete. |
| `agent_invocations` | Calls to the shopper entry point, including calibration. The fixture agent makes zero provider requests. |
| `evidence_gap_count` | Number of reported missing document observations across tool calls during the run, including calibration. A positive count makes the run incomplete. |
| `calibration_probe_ids` | Distinct configured probes sent to the shopper after a successful reset. A probe remains listed if its turn fails. Late or unrecognized probes and failed resets add no ID. |
| `unexpected_calibration_probes` | Number of calibration questions outside the configured pool. A completed run requires at least one recognized probe and zero unexpected probes. |
| `calibration_available`, `metrics` | Calibration outcome and Harness metric list. Each is null until the runner observes its value. |
| `observed_turns` | Scored conversation turns. `--turns 3` sets a three-turn budget for one Harness evaluation. |
| `status` | Use only a completed run as a finished live measurement. Failed or incomplete runs can still provide partial quota evidence. |

The independent jury uses one blind round. Calibration and scoring can consume additional model calls beyond the three conversation turns. Catalog rows and dated retailer records are provided as reference knowledge. Prompt text and the dotted MCP tool schemas form the judge context. These three shopping probes exercise one scenario and do not represent the B12 suite.

## Reproduce the offline check

```sh
. .venv/bin/activate && python -m pytest -q tests/unit/test_eval_adapter.py tests/unit/test_eval_agent_worker.py tests/unit/test_eval_runner.py tests/integration/test_proofagent_harness.py
```

The [fixture scorecard](../../eval/results/b13-offline-scorecard.md) records the original A8 fixture observations and three shopping answers (reproducible at `c1e8b68`). Later graph versions can retrieve different rows. The [offline run receipt](../../eval/results/b13-offline-smoke.json) records the real Harness and shopping worker completing three turns with a deterministic judge. It verifies report exports and records actual calls to the fixture tools. No Gemini measurement or quality grade is assigned to that run.

The runner rejects unrecognized calibration questions before they reach the shopper. It resets the worker before each accepted calibration probe and at the start of the scored conversation. A reset gives the shopper a new conversation ID and clears the turn counter, history and constraints. The worker keeps its MCP session across those resets.

When the graph, tool logger or evidence exporter raises an error, the Harness counts that turn. The worker advances the turn index once. If the input guard allowed the message, the worker retains it and the router’s constraints. A fixed failure marker replaces the answer that the Harness never received. If routing fails before it returns constraints, the worker records the allowed message and marker first. It then tries to recover explicit constraints with the rule parser. A parser error preserves the previous constraints and the original turn error. Only a completed router step advances the constraint source turn (`memory_turn`). For example, after a rejected turn specifying age nine and a $30 budget, “Which one is cheapest?” still uses both constraints. Subsequent turns can be scored, and the run is marked `incomplete`. Input blocked by the safety guard still follows the graph's own policy of advancing the turn without retaining the blocked text. A broken pipe, invalid protocol reply or timeout requires a scenario reset. A shutdown failure marks the run failed.

## Retrieval evidence

The [adapter mapping](../contracts/agent_state.md#mapping-for-the-proofagent-adapter-issue-b13) specifies how a private product and its retrieval score reach the judge. For example, if two calls return the same product at scores of 0.82 and 0.74, the judge receives the product snapshot and score 0.82 from the first call. A traced ID whose row is missing appears in that call's `result.evidence_gaps`. The judge still receives the other verified products, and the runner marks the run incomplete. When the worker cannot align the call sequence, it fails the turn to avoid assigning a product to the wrong call.

The judge sees the successful search candidates identified by the [agreed retrieval mapping](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/69). The graph can request ten rows and passes at most three private products to the answerer after validation, age checks and ranking. A grounding score can therefore credit a fact present in a candidate the answerer never saw. Check the answer's cited IDs and the products retained by the graph when investigating a grounding failure or an unexpectedly high score.

For a separate real-catalog check, build the catalog and index in the shopping environment and pass a real-backend MCP client to the same evidence collector. Supply reference knowledge from that catalog when grading its answers. The example exercises the shopping side only.

```python
from eval.agent_worker import EvidenceAgent
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.mcp_server.client import McpToolClient

with McpToolClient(env={"MCP_BACKEND": "real"}) as tools:
    shopper = EvidenceAgent(Dependencies(rag_search=tools.rag_search, web_search=tools.web_search))
    response = shopper.turn("Find a science kit for a nine-year-old under $30.")
```

Keep this client open across turns. Call `shopper.reset()` before each independent conversation.
