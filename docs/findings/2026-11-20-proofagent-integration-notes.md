# Connecting the shopping agent to ProofAgent
Issue: [A12]   Owner: Justin (T5)   Date: 2026-11-20   Status: final

## Question

How can ProofAgent evaluate the same shopping conversation a user sees, including the evidence behind each recommendation?

## Method

Inspected the LangGraph routing, retrieval tool and scenario runner in the course notebook *Building a Secure RAG Agent with LangGraph & ProofAgent* without executing it. Compared them with our [agent state](../contracts/agent_state.md), [trace schema](../contracts/trace.schema.json) and the [upstream Harness response type](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/schemas.py#L271-L292).

## Result

**Reuse from the course notebook.** ProofAgent Nano checks the input before the model or retrieval tool runs. The blocked branch ends immediately. When retrieval runs, it records the evidence by document chunk. Reuse that routing and evidence-capture pattern. Voice Aisle also requires an output guard and uses product `doc_id` values. The notebook counts tool calls and starts each scenario with empty history.

**Add for B13.** ProofAgent Harness evaluates the conversation. Expose `agent(message: str) -> AgentResponse` in `eval/adapter.py`. Run one graph turn per call, retaining conversation ID and history across follow-ups. Reset them between independent scenarios. The response uses these fields from the exported turn.

| ProofAgent field | Evidence from Voice Aisle |
|---|---|
| `text` | Return `trace["answer"]["text"]`, the full user-facing answer. The graph calls this `final_answer.text` before export. |
| `tools_called` | Walk `steps[].tool_calls[]` in order. Map `tool` to `name` and `arguments` to `args`. In `result`, preserve the recorded status, result IDs and any error. Web URLs stay with their web call. |
| `retrievals` | For each distinct ID returned by `rag.search`, match that turn's MCP response by `doc_id`. Use the ID as `source` and serialize the returned product evidence as a short text `chunk`. Flag missing evidence. |

Using the [Harness example](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/examples/02_agent_with_tools.py#L339-L376), build an `AgentContext` from shopping prompts, catalog evidence and MCP tool schemas, then call `Harness(llm=judge).evaluate(agent, role=role, goal=goal, context=context)`. Keep B12's scenario checks alongside the judge's scores.

## Decision or next step

The [first turn](../../fixtures/agent_trace.json) records two calls and three private IDs. The [follow-up](../../fixtures/agent_trace_followup.json) keeps the same conversation and calls only `rag.search`. The [blocked turn](../../fixtures/agent_trace_blocked.json) returns a refusal with empty tool and retrieval lists. Reproduce the contract checks with `python -m pytest -q tests/contracts`.

After A8 lands, run one real scenario in `.venv-eval` for B13 and export the scorecard with `report.to_json(path)` and `report.to_markdown(path)`.
