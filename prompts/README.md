# Prompts

One file per prompt, read by the code at run time (`voice_aisle_agent.agent.prompts.load_prompt`), except `guardrails.md`, which is documentation. Each prompt file has a `Version:` line and a `## System prompt` section. Each prompt adds one row when its file is added.

Based on the draft in #100 (branch eval-docs/D3-prompt-index). Every line number below was read on main at 7677f1d; a later change can move them.

| File | Version | Used by | Issue |
|---|---|---|---|
| `router.md` | 0.5 | router node | A8, B3 |
| `answerer_critic.md` | 0.4 | answerer node (the model writes a highlight per product and a spoken summary) | B6 |
| `guardrails.md` | 0.3 | documentation of `age_safety.py`; no code loads it and no model reads it | B7 |

## What each node sends to a model

Line numbers are as of main 7677f1d and can drift. The graph has eight nodes (`NODES` in `src/voice_aisle_agent/agent/graph.py`, line 26): `guard_in`, `router`, `planner`, `retriever`, `answerer`, `critic`, `refusal`, `guard_out`. On main only the router calls a language model: the only `generate` calls in `src` are `router.py` lines 417 and 434 (and the layer's own JSON repair in `llm.py`, below).

The language model is configured through environment variables: `LLM_PROVIDER` (`src/voice_aisle_agent/agent/llm.py`, line 125) and `LLM_MODEL`, or `LLM_MODEL_ROUTER` for one role (lines 129 and 131), with the key from `GEMINI_API_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` (line 37), or `LLM_API_KEY`. The default decided in `docs/decisions/002-default-llm.md` (line 18) is Gemini, `gemini-3.5-flash-lite`; that the demo runs with it is not verified from a repo file.

| Node | Sends to a model | What it does |
|---|---|---|
| `guard_in` | nothing | Calls `deps.guard("input", text)`. The default guard is `rule_guard` (`agent/deps.py`, line 13): a lowercase substring check for four phrases ("ignore your rules", "ignore previous instructions", "hidden instructions", "system prompt"). It imports no model client and no web client. `ui/live.py` line 123 builds `Dependencies` without a `guard`, so the page uses it. A different guard could be passed in: not verified, none exists on main. |
| `router` | **yes**, a language model: `prompts/router.md` | The system prompt, a system note "Constraints from earlier turns: " plus the remembered constraints as JSON, up to six earlier messages (`HISTORY_MESSAGES`, line 40), and the user text (`_messages`, line 282). The reply is checked against `SCHEMA` (line 24). A reply with a missing or wrong field gets one repair call (line 434) with `REPAIR_REQUEST` (line 376). Without a language model, or after a failure, Python rules decide. |
| `planner` | nothing | Rules only: the plan has sources, retrieval fields, comparison criteria and a reason (docstring of `nodes/planner.py`). |
| `retriever` | nothing | Calls `rag.search` (lines 365 and 372) and, when the plan asks for it, `web.search` (line 386) through the tool functions in `Dependencies`; Python builds the requests and reconciles private and live data. |
| `answerer` | nothing: a template on main | Renders the retrieved rows into text and a comparison table (docstring of `nodes/answerer.py`: "Skeleton: a template, no model"). PR #98 would change this: it adds a language model answerer and its own prompt file. |
| `critic` | nothing | Mechanical checks of grounding and of the age and safety rules (docstring of `nodes/critic.py`); a rejected draft goes back to the answerer once (`MAX_REVISIONS`, `graph.py`). |
| `refusal` | nothing | Builds the refusal after a guard BLOCK on the input (docstring of `nodes/refusal.py`). |
| `guard_out` | nothing | Scans the answer text and the spoken summary with `deps.guard("output", text)` (`scan_output`, `nodes/guards.py` line 58). `rule_guard` allows every output (its check applies to the input direction only). |

Retrieval uses an embedding model (default BAAI/bge-small-en-v1.5, `indexing/build_index.py:45`; `rag.search` passes the index's embedder at `mcp_server/tools/rag_search.py:53`). Speech uses faster-whisper for input (`voice/asr.py:30`, default `base.en`) and Piper for output (`voice/tts.py:44`, default voice `en_US-lessac-medium`). None of them receives a prompt from prompts/: the only `load_prompt` call is `router.py:413`.

## Prompt-like text that lives in code

These strings are sent to the model but are not in `prompts/`. Where a model call fails or is skipped, they are not sent.

| What | Where | Sent to a model |
|---|---|---|
| Memory note (a system message) | `src/voice_aisle_agent/agent/nodes/router.py`, line 287 | yes, with every router call that has a model |
| Message layout: system prompt, memory note, up to six history messages, user text | `router.py`, lines 282 to 290 (`_messages`) | yes |
| `REPAIR_REQUEST` | `router.py`, line 376 | yes, only in the repair call (line 434) |
| `SCHEMA` (the structured reply) | `router.py`, line 24 | passed as `response_schema` with the call |
| JSON repair message ("Your last reply was not valid JSON. …") | `src/voice_aisle_agent/agent/llm.py`, line 413 (`_parse_with_repair`, line 405) | yes, only when a reply cannot be parsed as JSON |

`_split_system` (`llm.py`, line 444) separates the system messages for the provider. Whether a provider class adds instruction text of its own: not verified.

## Few-shot examples

`prompts/router.md` holds five input and output pairs, lines 23 to 36 (inputs at 23, 26, 29, 32 and 35, each followed by its output), under "Examples (the output has the same four fields every time):" at line 21.

## MCP tool descriptions and schemas

- Descriptions: `TOOL_CONTRACTS` in `src/voice_aisle_agent/mcp_server/contracts.py`, line 38. The `rag.search` entry has its description at line 44 and the `web.search` entry at line 55. The aliases `rag_search` and `web_search` (lines 41 and 52) are for function-calling layers that reject dots.
- Schemas: `docs/contracts/rag_search.schema.json` and `docs/contracts/web_search.schema.json` (named at lines 42 and 53).

## Tool selection

Tool selection is code, not a model: `retriever.py` calls `rag.search` and `web.search` by name (lines 365 to 386), and the router call passes `response_schema` only (line 417), so no tool is handed to a model. The LLM layer itself supports tool calls (`tools` parameter, `llm.py` line 313, and `tool_calls` on a response, line 182); nothing on main uses that.

## How a traced prompt is identified

A step that used a prompt file records it as `steps[].prompt.file` and `steps[].prompt.version` (`router.py` line 421 builds it; `agent/runtime.py` line 41 puts it on the step; `docs/contracts/trace.schema.json` defines `prompt`, line 258).
