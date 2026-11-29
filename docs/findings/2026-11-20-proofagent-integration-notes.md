# Connecting the shopping agent to ProofAgent
Issue: [A12]   Owner: Justin (T5)   Date: 2026-11-20   Status: final

## Question

How can ProofAgent score a shopping conversation using the same answers, tool calls and product evidence the shopper's agent used?

## Method

Read the course notebook *Building a Secure RAG Agent with LangGraph & ProofAgent* and compared its routing and tests with the [agent state](../contracts/agent_state.md), [trace schema](../contracts/trace.schema.json) and pinned [Harness response type](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/schemas.py#L271-L292).

## Result

**Reuse from the notebook.** Nano checks input before the model or retriever runs. A blocked request ends there. Reuse its short-circuit, retrieval evidence capture, tool counts and fresh scenario history. Voice Aisle also checks output and cites catalog products by `doc_id`.

**B13 adapter.** Expose a synchronous `agent(message: str) -> AgentResponse` in `eval/adapter.py`. The evaluator in `.venv-eval` loads Harness and judge credentials. Its proxy starts a worker with `.venv/bin/python`, where the shopping package, LangGraph, MCP and provider dependencies are installed. Pass each process only its required credentials. Serialize turn, reset and close requests over JSON Lines, waiting for each reply. One worker owns the graph, event loop and MCP stdio session across calls from [Harness threads](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/agents/conductor.py#L739-L743). Close the session and worker on exit.

**Update for the B13 pin (2026-11-27).** The [upstream revision inspected for this audit](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/harness.py#L2114-L2120) exposed a calibration reset hook. With Harness 0.13.0, the [B13 runner](../../eval/run_proofagent.py) calls the adapter's `reset()` explicitly before each calibration probe and at the start of the scored conversation. Start each independent scenario with a fresh conversation ID, empty history, cleared constraints and turn zero. Keep the graph and MCP session alive for follow-ups. See the [evaluation methodology](../eval/methodology.md).

| Response field | Build it from this turn |
|---|---|
| `text` | Use the exported `answer.text` (graph state `final_answer.text`). |
| `tools_called` | Walk `steps[].tool_calls[]` in order. Map `tool` to `name` and `arguments` to `args`. Keep status, result IDs (including web URLs) and errors in `result`. Use `rag.search` and `web.search` in the report, context schemas and expected/forbidden tool checks. Underscored aliases belong at the model boundary. |
| `retrievals` | The trace supplies the union of private result IDs. [Contract proposal #69](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/69) pairs them with the actual MCP rows. Capture each `rag.search` response by turn and call ordinal before `private_results` can change. Emit each ID once, in first-seen order, with `source=doc_id`, `chunk` as serialized returned product text and the row's `score`. Flag missing evidence and omit the unsupported entry. |

Pass shopping prompts and dotted tool schemas in `context=AgentContext(system_prompt=..., tools=...)`. Supply catalog reference material separately through `Harness(llm=judge).evaluate(agent, role=role, goal=goal, knowledge=catalog, context=context)`. Keep B12 pass/fail checks beside judge scores. [Harness knowledge handling](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/harness.py#L1212-L1239)

## Decision or next step

Run `. .venv/bin/activate && python -m pytest -q tests/contracts`. Fixtures show [two calls and three private IDs](../../fixtures/agent_trace.json), [one follow-up call in the same conversation](../../fixtures/agent_trace_followup.json) and [a refusal with zero calls](../../fixtures/agent_trace_blocked.json). After A8 lands, B13 should verify reset isolation and evidence capture end to end, then export the first scorecard with `report.to_json(path)` and `report.to_markdown(path)`.
