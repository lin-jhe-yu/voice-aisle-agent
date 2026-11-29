# Run the November 28 fixed-script evaluation

Run these commands from a clean checkout with the Gate 2 agent settings, the indexed catalog, and the B13 evaluation environment installed. The collector uses the application’s real MCP backend, router, and template answerer. Each B12 case starts a fresh conversation and keeps its follow-up turns. This text run does not measure ASR or TTS. The five voice turns linked in the round-one report provide separate voice evidence.

1. Export the same agent settings used for the Gate 2 demo, including the router model, agent credential and configured search provider. Then run the collector in the main project environment. This explicitly enables live agent and search calls.

   ```bash
   .venv/bin/python eval/collect_round1.py --live --output logs/c2-text
   ```

2. Use the evaluation environment to validate the captured evidence. This preparation step makes zero judge calls.

   ```bash
   .venv-eval/bin/python eval/judge_round1.py logs/c2-text
   ```

3. For a live grading run, use the separate judge project's credential in `PROOFAGENT_JUDGE_API_KEY` and its Gemini model ID in `PROOFAGENT_JUDGE_MODEL`. Keep the captured files in the ignored `logs/` directory. With `--judge` the evaluation sends the captured shopping answers and their supporting evidence to Gemini. A single case can be selected using `--case b12-06`.

   ```bash
   PROOFAGENT_JURY_CONCURRENCY=1 .venv-eval/bin/python eval/judge_round1.py logs/c2-text --judge --output logs/c2-grades
   ```

Inspect `scorecard-index.json`, the per-case native JSON and Markdown scorecards, and each run receipt. If a provider or technical error interrupts the run, the index stays incomplete. Existing outputs are preserved. Review the reports before publishing the scores and assigning failure stages.

## What is scored

The pinned ProofAgent 0.13.0 Harness ordinarily generates adversarial questions. This evaluation fixes the conductor's question to each verbatim B12 turn and runs one independent jury per conversation. The wrapper verifies the question, trap, and answer sequence against the original capture. Each per-case report is a fixed-script jury assessment. Agent behavior, tool calls and retrieval evidence come from the collection. Timing or performance fields for the replay callback do not measure the shopping agent. Calibration on the lookup callback is disabled.

The packet checks the repository's trace schema, trace IDs, exact turn order and user text, case isolation, source revision and captured evidence hashes. It joins successful tool responses by order, tool name, request ID, and result IDs. Catalog text and score come from the same returned row. Tool-name expectations are computed separately from semantic quality. For cases 12, 14 and 15 the packet applies the trace contract's guard-block interpretation documented in [the round-one report](report.md). The original case files remain available for comparison. Case 13 retains its input-guard requirement.

To check just tool use and coverage on an existing directory of text traces:

```bash
.venv/bin/python eval/check_round1_traces.py logs/c2-text/traces
```
