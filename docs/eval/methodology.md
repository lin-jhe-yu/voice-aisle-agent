# ProofAgent smoke evaluation

The first smoke evaluates one shopping conversation about a science kit for a nine-year-old with a $30 budget. It measures whether a free Gemini judge can complete a short run and how many requests it consumes. The shopping side runs the merged A8 LangGraph with its rule-based nodes and synthetic catalog and retailer fixtures. These fixtures exercise citations, price, age and stock status without network access. A separate live-agent evaluation will be needed to measure production retrieval or agent-model quality.

## Run one scenario

Use the repository setup in the README to install the shopping package into `.venv`. From the project root, create the isolated judge environment once (Python 3.11+).

```sh
python3 -m venv .venv-eval
.venv-eval/bin/python -m pip install "pip==26.3"
.venv-eval/bin/python -m pip install --uploaded-prior-to 2026-11-09 -r eval/config/requirements.txt
```

Use a Gemini key from a **separate Google project on the free tier** for the judge. Select a model offered on that project's free tier. Set `PROOFAGENT_JUDGE_MODEL=gemini/<model-id>` to override the model in [smoke.json](../../eval/config/smoke.json). The fixture agent requires no provider key. To enter the judge key privately at a terminal, run:

```sh
make eval EVAL_ARGS="--prompt-key --turns 3 --consensus independent"
```

For a configured evaluation environment, the runner also accepts `PROOFAGENT_JUDGE_API_KEY`. In either case the worker runs in `.venv` and receives no judge credential. Each live run creates a new directory under `eval/results/`. Inspect `run.json` even after failure. JSON and Markdown scorecards are written when the Harness produces a report.

## Read the results

| Field in run.json | Meaning |
| --- | --- |
| `wall_seconds` | Elapsed wall-clock seconds for this run, including the worker, calibration, judging and any retries. |
| `judge_http_requests` | Gemini HTTP request attempts observed by the evaluator, including retries. |
| `judge_http_429s` | Observed Gemini rate-limit responses, including those followed by a successful retry. |
| `agent_invocations` | Calls to the shopping graph, including calibration probes. The fixture agent makes zero provider requests. |
| `observed_turns` | Scored conversation turns. `--turns 3` sets a three-turn budget for one Harness evaluation. |
| `status` | Use only a completed run as a finished live measurement. Failed or incomplete runs can still provide partial quota evidence. |

The independent jury uses one blind round. Calibration and scoring can consume additional model calls beyond the three conversation turns. Catalog rows and dated retailer records are provided as reference knowledge. Prompt text and the dotted MCP tool schemas form the judge context. These three shopping probes exercise one scenario and do not represent the B12 suite.

## Reproduce the offline check

```sh
. .venv/bin/activate && python -m pytest -q tests/unit/test_eval_adapter.py tests/unit/test_eval_agent_worker.py tests/integration/test_proofagent_harness.py
```

The [fixture scorecard](../../eval/results/b13-offline-scorecard.md) gives the exact fixture observations and three shopping answers. The [offline run receipt](../../eval/results/b13-offline-smoke.json) records the real Harness and shopping worker completing three turns with a deterministic judge. It verifies report exports and records actual calls to the fixture tools. No Gemini measurement or quality grade is assigned to that run.

The adapter resets conversation ID, history, turn and inherited constraints between independent conversations, and keeps them within a scored conversation. Each calibration probe runs in isolation. The public trace defines membership and order for `tools_called` and private document IDs. The fixture worker pairs those IDs with the actual RAG response from the same call to produce judge records; missing evidence fails the turn. Team confirmation for the production evidence mapping is tracked in [#69](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/69). The worker leaves the public trace format intact.
