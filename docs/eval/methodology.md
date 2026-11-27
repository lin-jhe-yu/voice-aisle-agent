# ProofAgent smoke evaluation

The first smoke evaluates one shopping conversation about a science kit for a nine-year-old with a $30 budget. It measures whether the chosen Gemini judge can complete a short run and how many HTTP attempts it consumes. Record the billing tier when reporting a live run. The shopping side runs the merged A8 LangGraph with its rule-based nodes and synthetic catalog and retailer fixtures. These fixtures exercise citations, price, age and stock status without network access. A separate live-agent evaluation will be needed to measure production retrieval or agent-model quality.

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

For a configured evaluation environment, the runner also accepts `PROOFAGENT_JUDGE_API_KEY`. In either case the worker runs in `.venv` and receives no judge credential. Each live run creates a new directory under `eval/results/`. Inspect `run.json` even after failure. When the Harness produces a report, it writes JSON and Markdown scorecards. The private `worker.log` in the same directory captures subprocess diagnostics and tool-call metadata. Only protocol replies use the worker’s original stdout. Generated smoke directories are ignored by Git.

## Read the results

| Field in run.json | Meaning |
| --- | --- |
| `wall_seconds` | Elapsed wall-clock seconds for this run, including the worker, calibration, judging and any retries. |
| `judge_http_requests` | Gemini HTTP request attempts observed by the evaluator, including retries. |
| `judge_http_429s` | Observed Gemini rate-limit responses, including those followed by a successful retry. |
| `agent_errors` | Rejected or failed shopper invocations, including calibration. Any such error keeps a finished run incomplete. |
| `agent_invocations` | Calls to the shopping graph, including calibration probes. The fixture agent makes zero provider requests. |
| `evidence_gap_count` | Number of reported missing document observations across tool calls during the run, including calibration. A positive count makes the run incomplete. |
| `observed_turns` | Scored conversation turns. `--turns 3` sets a three-turn budget for one Harness evaluation. |
| `status` | Use only a completed run as a finished live measurement. Failed or incomplete runs can still provide partial quota evidence. |

The independent jury uses one blind round. Calibration and scoring can consume additional model calls beyond the three conversation turns. Catalog rows and dated retailer records are provided as reference knowledge. Prompt text and the dotted MCP tool schemas form the judge context. These three shopping probes exercise one scenario and do not represent the B12 suite.

## Reproduce the offline check

```sh
. .venv/bin/activate && python -m pytest -q tests/unit/test_eval_adapter.py tests/unit/test_eval_agent_worker.py tests/integration/test_proofagent_harness.py
```

The [fixture scorecard](../../eval/results/b13-offline-scorecard.md) records the original A8 fixture observations and three shopping answers (reproducible at `c1e8b68`). Later graph versions can retrieve different rows. The [offline run receipt](../../eval/results/b13-offline-smoke.json) records the real Harness and shopping worker completing three turns with a deterministic judge. It verifies report exports and records actual calls to the fixture tools. No Gemini measurement or quality grade is assigned to that run.

The adapter resets conversation ID, history, turn and inherited constraints between independent conversations, and keeps them within a scored conversation. Each calibration probe runs in isolation. When the worker rejects a single turn, the Harness records the error and the next turn can use the last accepted conversation state. A broken pipe, invalid protocol reply or timeout invalidates the worker and requires a scenario reset. A shutdown failure marks the run failed.

## Retrieval evidence

The [adapter mapping](../contracts/agent_state.md#mapping-for-the-proofagent-adapter-issue-b13) specifies how a private product and its retrieval score reach the judge. For example, if two calls return the same product at scores of 0.82 and 0.74, the judge receives the product snapshot and score 0.82 from the first call. A traced ID whose row is missing appears in that call's `result.evidence_gaps`. The judge still receives the other verified products, and the runner marks the run incomplete. When the worker cannot align the call sequence, it fails the turn to avoid assigning a product to the wrong call.

The smoke command uses fixture tools. For the evidence mapping agreed in [#69](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/69), use the shopping environment and the [MCP client](https://github.com/lin-jhe-yu/voice-aisle-agent/pull/63) with its real catalog backend and index configured. Pass the open client's methods to the same worker. The offline MCP integration test exercises this boundary using the fixture server. The default smoke retains its A8 tool implementations so the backend is explicit when comparing runs.

```python
from eval.agent_worker import EvidenceAgent
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.mcp_server.client import McpToolClient

with McpToolClient() as tools:
    shopper = EvidenceAgent(Dependencies(rag_search=tools.rag_search, web_search=tools.web_search))
    response = shopper.turn("Find a science kit for a nine-year-old under $30.")
```

Keep this client open across turns. Call `shopper.reset()` before each independent conversation. When grading a production conversation, supply reference knowledge from the catalog being evaluated.
