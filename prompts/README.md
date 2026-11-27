# Prompts

The [graph](../src/voice_aisle_agent/agent/graph.py) has eight nodes. The router can call a language model. The baseline answerer uses a template. [B6 (#98)](https://github.com/lin-jhe-yu/voice-aisle-agent/pull/98) adds an optional model for the wording of an answer.

## Prompt files and examples

| File | Version | Consumer and purpose |
| --- | --- | --- |
| [router.md](router.md) | 0.5 | The router classifies the request and extracts constraints. Its few-shot examples are the input/output pairs under **Examples** inside the system prompt. |
| [answerer_critic.md on B6][b6-prompt] | 0.4 on the reviewed B6 branch | The answerer asks for a spoken summary and one highlight per shown product. Its **Examples** pair shopper requests and catalog evidence with JSON answers. The critic has no model call. |
| [guardrails.md](guardrails.md) | 0.2 here, [0.3 in #103][b7-rules] | **Documentation, not loaded** by the graph. The [age and safety policy](../src/voice_aisle_agent/agent/guardrails/age_safety.py) supplies the Python rules used for filtering products, adding cautions and checking claims. |

The [prompt loader](../src/voice_aisle_agent/agent/prompts.py) reads the `Version:` line and extracts the text under `## System prompt` up to the next level-two heading. A traced prompt is identified by `steps[].prompt.file` and `steps[].prompt.version`.

## What each node sends

| Node | Behavior |
| --- | --- |
| [guard_in and guard_out](../src/voice_aisle_agent/agent/nodes/guards.py) | Pass the incoming or outgoing text to the configured scanner and apply its decision in Python. Neither node builds an LLM message. |
| [router](../src/voice_aisle_agent/agent/nodes/router.py) | With a model configured, `_messages` combines the system prompt, a system note beginning `Constraints from earlier turns:`, up to six previous messages and the current user text. `SCHEMA` describes the structured reply. The fallback classifies requests with Python rules. |
| [planner](../src/voice_aisle_agent/agent/nodes/planner.py) | Builds the retrieval plan from intent and constraints using rules. It sends nothing to a model. |
| [retriever](../src/voice_aisle_agent/agent/nodes/retriever.py) | Executes the plan through the tool client. Python decides which searches to run and applies the product filters. |
| [answerer](../src/voice_aisle_agent/agent/nodes/answerer.py) | The baseline renders retrieved rows with a template. In [B6’s model path][b6-model], `_messages` adds the memory note and recent history, then builds a user message headed `Shopper request:` and `Products (use only these, never add one):` with the selected product records. `ask_model` passes `SCHEMA` to the answerer model. Code checks the returned wording and supplies template text when needed. |
| [critic](../src/voice_aisle_agent/agent/nodes/critic.py) | Checks the draft against evidence and required warnings in Python. It can request a revision without calling a model. |
| [refusal](../src/voice_aisle_agent/agent/nodes/refusal.py) | Builds the refusal from fixed text. It sends nothing to a model. |

Two repair instructions live in code. The router uses `REPAIR_REQUEST` when a structured reply fails its field checks. The shared model wrapper uses `_parse_with_repair` for a reply it cannot parse as JSON. See the [router](../src/voice_aisle_agent/agent/nodes/router.py) and [model wrapper](../src/voice_aisle_agent/agent/llm.py).

## MCP tool instructions

The MCP server publishes each tool’s description from [`TOOL_CONTRACTS`](../src/voice_aisle_agent/mcp_server/contracts.py). [`list_tool_definitions`](../src/voice_aisle_agent/mcp_server/server.py) attaches the linked contract’s request and response schemas as the tool’s input and output schemas.

| MCP tool | Function-call alias | Instructions and evidence |
| --- | --- | --- |
| `rag.search` | `rag_search` | Search the private catalog with a query and filters. Each returned product has a `doc_id` for citation. [Catalog search schema](../docs/contracts/rag_search.schema.json) |
| `web.search` | `web_search` | Look up live product information on allowed retail domains. Each result carries a source URL. [Web search schema](../docs/contracts/web_search.schema.json) |

[b6-prompt]: https://github.com/lin-jhe-yu/voice-aisle-agent/blob/a3011b65ac161a243d7708e6102c9c2347c190a7/prompts/answerer_critic.md
[b6-model]: https://github.com/lin-jhe-yu/voice-aisle-agent/blob/a3011b65ac161a243d7708e6102c9c2347c190a7/src/voice_aisle_agent/agent/nodes/answerer_model.py
[b7-rules]: https://github.com/lin-jhe-yu/voice-aisle-agent/blob/4a06afd940d236c69a4742c22f383303aaa53284/prompts/guardrails.md
