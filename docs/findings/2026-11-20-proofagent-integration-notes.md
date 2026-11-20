# Connecting the shopping agent to ProofAgent
Issue: [A12]   Owner: Justin (T5)   Date: 2026-11-20   Status: final

## Question

How can ProofAgent evaluate the same shopping conversation a user sees, including the evidence behind each recommendation?

## Method

Compared the [upstream response type](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/src/proofagent_harness/schemas.py#L271-L292) and [working harness example](https://github.com/ProofAgent-ai/proofagent-harness/blob/7956d3458ae34bdad160d1ab10a9be1428a10084/examples/02_agent_with_tools.py#L339-L376) with our [agent state](../contracts/agent_state.md), [exported trace](../contracts/trace.schema.json) and three [example turns](../../fixtures/). The earlier Secure RAG notebook was unavailable for this audit, so reuse below refers to verified interfaces and patterns.

## Result

For B13, expose a callable `agent(message: str) -> AgentResponse` in `eval/adapter.py`. Start a conversation for each independent scenario. On every call, run one text turn through the shopping graph and keep its conversation ID and history for follow-ups. Build the response from that turn:

| ProofAgent field | Evidence from Voice Aisle |
|---|---|
| `text` | Return `trace["answer"]["text"]`, the full user-facing answer. The graph calls this `final_answer.text` before export. |
| `tools_called` | Walk `steps[].tool_calls[]` in order. Map `tool` to `name` and `arguments` to `args`. In `result`, preserve the recorded status, result IDs and any error. Web URLs stay with their web call. |
| `retrievals` | For each distinct ID returned by `rag.search`, match that turn's MCP response by `doc_id`. Use the ID as `source` and serialize the returned product evidence as a short text `chunk`. Flag missing evidence. |

**Reuse** the stateful callable pattern, harness judge and report exporters. Build an `AgentContext` from the shopping prompts, catalog evidence and MCP tool schemas. Pass it to `Harness(llm=judge).evaluate(agent, role=role, goal=goal, context=context)`. B12 supplies the shopping scenarios and expected outcomes. Keep their pass/fail checks alongside the judge's scores.

## Decision or next step

The [first turn](../../fixtures/agent_trace.json) records two calls and three private IDs. The [follow-up](../../fixtures/agent_trace_followup.json) keeps the same conversation and calls only `rag.search`. The [blocked turn](../../fixtures/agent_trace_blocked.json) returns a refusal with empty tool and retrieval lists. Reproduce the contract checks with `python -m pytest -q tests/contracts`.

Once A8 is available, B13 should run one real scenario in `.venv-eval`, inspect the captured evidence and save the report with `report.to_json(path)` and `report.to_markdown(path)`. The fixture checks above verify the mapping.
