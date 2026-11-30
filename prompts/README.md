# Prompts

One file per prompt, read by the code at run time (`voice_aisle_agent.agent.prompts.load_prompt`), except `guardrails.md`, which is documentation. Each prompt file has a `Version:` line and a `## System prompt` section. Each prompt adds one row when its file is added.

Based on the draft in #100 (branch eval-docs/D3-prompt-index). Every line number below was read on main at 1500d24; a later change can move them.

| File | Version | Used by | Issue |
|---|---|---|---|
| `router.md` | 0.5 | router node | A8, B3 |
| `answerer_critic.md` | 0.4 | answerer node (the model writes a highlight per product and a spoken summary) | B6 |
| `guardrails.md` | 0.3 | documentation of `age_safety.py`; no code loads it and no model reads it | B7 |

## What each node sends to a model

Line numbers are as of main 1500d24 and can drift. The graph has eight nodes (`NODES` in `src/voice_aisle_agent/agent/graph.py`, line 26): `guard_in`, `router`, `planner`, `retriever`, `answerer`, `critic`, `refusal`, `guard_out`. Two of the eight nodes call a language model: the router and the answerer. With `GUARD_PROVIDER=proofagent`, `guard_in` and `guard_out` also send their text to ProofAgent Nano, an external guard service that is not the agent's own language model; the router and the answerer are still the only nodes that call the agent's own language model. The `generate` calls in `src` are `router.py` lines 417 and 434 and `answerer_model.py` line 433 (and the layer's own JSON repair in `llm.py`, below). `llm.py` line 37 lists five roles (router, planner, reconciler, answerer, critic); the planner, reconciler and critic have no call site, so no node calls them.

The language model is configured through environment variables, read in `src/voice_aisle_agent/agent/llm.py`. `LLM_PROVIDER` (line 127; unset means `fake`, which means no model) and `LLM_MODEL` (line 131) apply to every role, and one role can have its own value by adding the role name in capitals: `LLM_MODEL_ROUTER`, `LLM_MODEL_ANSWERER`. The same rule (`_env_value`, line 87) covers `LLM_DEADLINE_S` (line 156; default 90 seconds for the whole call, including the throttle wait, the attempts, the backoff and the one JSON repair), so `LLM_DEADLINE_S_ROUTER` and `LLM_DEADLINE_S_ANSWERER` exist, and `LLM_MAX_RETRIES` (line 155; default 4), so `LLM_MAX_RETRIES_ROUTER` and `LLM_MAX_RETRIES_ANSWERER` exist. The key comes from `GEMINI_API_KEY`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` (`KEY_ENV`, line 39), or `LLM_API_KEY`. Whether the page uses a model at all is decided in `src/voice_aisle_agent/ui/live.py`: `_llm_choice` (line 78) returns no model when `LLM_PROVIDER` is `fake` or unset (line 82), or when any role's settings fail to load; the nodes then use their rules or the template. The default decided in `docs/decisions/002-default-llm.md` (line 18) is Gemini, `gemini-3.5-flash-lite`; that the demo runs with it is not verified from a repo file.

| Node | Sends to a model | What it does |
|---|---|---|
| `guard_in` | nothing | Calls `deps.guard("input", text)`. The default guard is `rule_guard` (`agent/deps.py`): a lowercase substring check for four phrases ("ignore your rules", "ignore previous instructions", "hidden instructions", "system prompt"). It imports no model client and no web client. `ui/live.py` builds `Dependencies` without a `guard`, so the page uses it, unless `GUARD_PROVIDER=proofagent` and a key are set: then it passes `ExternalGuard` (`agent/external_guard.py`), which runs `rule_guard` and then always sends the user text to ProofAgent Nano over MCP (`check_user_message`), and records both verdicts in the reasons. The stricter verdict wins; the shopper's text leaves the machine. Off by default. |
| `router` | **yes**, a language model: `prompts/router.md` | The system prompt, a system note "Constraints from earlier turns: " plus the remembered constraints as JSON, up to six earlier messages (`HISTORY_MESSAGES`, line 40), and the user text (`_messages`, line 282). The reply is checked against `SCHEMA` (line 24). A reply with a missing or wrong field gets one repair call (line 434) with `REPAIR_REQUEST` (line 376). Without a language model, or after a failure, Python rules decide. |
| `planner` | nothing | Rules only: the plan has sources, retrieval fields, comparison criteria and a reason (docstring of `nodes/planner.py`). |
| `retriever` | nothing | Calls `rag.search` (lines 365 and 372) and, when the plan asks for it, `web.search` (line 386) through the tool functions in `Dependencies`; Python builds the requests and reconciles private and live data. |
| `answerer` | **yes**, a language model: `prompts/answerer_critic.md` (first pass only) | `answerer.py` line 415 calls `ask_model` (`answerer_model.py`, line 410) only when `revisions` is below 1, so a revision never calls the model again. It sends the system prompt, a system note "Constraints from earlier turns: " plus the remembered constraints as JSON (line 378), up to six earlier messages (`HISTORY_MESSAGES`, line 24) and one user message "Shopper request: …" with the retrieved products as JSON (`_messages`, line 364). The reply is checked against `SCHEMA` (line 30), and then code checks every highlight and the spoken summary. The template answer runs instead when no model is configured (lines 412 and 418), when the model factory fails (line 416), when the call fails (line 435) or when the reply is unusable (`_unusable`, line 384, and line 466). The docstring of `nodes/answerer.py` (line 3) still says "Skeleton: a template, no model"; it is out of date. |
| `critic` | nothing | Mechanical checks of grounding and of the age and safety rules (docstring of `nodes/critic.py`); a rejected draft goes back to the answerer once (`MAX_REVISIONS`, `graph.py` line 31). |
| `refusal` | nothing | Builds the refusal after a guard BLOCK on the input (docstring of `nodes/refusal.py`). |
| `guard_out` | nothing | Scans the answer text and the spoken summary with `deps.guard("output", text)` (`scan_output` in `nodes/guards.py`). `rule_guard` allows every output (its check applies to the input direction only). With `GUARD_PROVIDER=proofagent`, each of the two texts is also sent to ProofAgent Nano over MCP (`check_reply`), so a turn makes up to five external calls (one input, two output, and two more when a repaired answer is scanned again); a MASK verdict is only noted, and a BLOCK replaces the answer as before. Off by default. |

Retrieval uses an embedding model (default BAAI/bge-small-en-v1.5, `indexing/build_index.py:45`; `rag.search` passes the index's embedder at `mcp_server/tools/rag_search.py:53`). Speech uses faster-whisper for input (`voice/asr.py:30`, default `base.en`) and Piper for output (`voice/tts.py:44`, default voice `en_US-lessac-medium`). None of them receives a prompt from prompts/: the only `load_prompt` calls are `router.py:413` and `answerer_model.py:421`.

## Prompt-like text that lives in code

These strings are sent to the model but are not in `prompts/`. Where a model call fails or is skipped, they are not sent.

| What | Where | Sent to a model |
|---|---|---|
| Memory note (a system message) | `src/voice_aisle_agent/agent/nodes/router.py`, line 287 | yes, with every router call that has a model |
| Message layout: system prompt, memory note, up to six history messages, user text | `router.py`, lines 282 to 290 (`_messages`) | yes |
| `REPAIR_REQUEST` | `router.py`, line 376 | yes, only in the repair call (line 434) |
| `SCHEMA` (the structured reply) | `router.py`, line 24 | passed as `response_schema` with the call |
| Memory note (a system message) | `src/voice_aisle_agent/agent/nodes/answerer_model.py`, line 378 | yes, with every answerer call that has a model |
| Message layout: system prompt, memory note, up to six history messages, then one user message | `answerer_model.py`, line 364 (`_messages`) | yes |
| Shopper request (the user message): "Shopper request: " plus the user text, then "Products (use only these, never add one):" and the products as JSON (doc_id, title, brand, price, minimum age, piece count, up to 400 characters of text) | `answerer_model.py`, line 375 | yes |
| `HISTORY_MESSAGES` (six earlier messages) | `answerer_model.py`, line 24 | yes |
| `SCHEMA` (the structured reply: `spoken_summary` and `items`, each with `doc_id` and `highlight`) | `answerer_model.py`, line 30 | passed as `response_schema` with the call |
| JSON repair message ("Your last reply was not valid JSON. …") | `src/voice_aisle_agent/agent/llm.py`, line 450 (`_parse_with_repair`, line 442) | yes, only when a reply cannot be parsed as JSON |

The answerer has no repair message of its own: a reply that is not valid JSON gets the layer's repair request above, and a reply that is JSON but unusable gets the template. `_split_system` (`llm.py`, line 481) separates the system messages for the provider. Whether a provider class adds instruction text of its own: not verified.

## Few-shot examples

Two prompt files hold example pairs (an input and its output). Counts and lines were read on main at 1500d24; the files can grow, and no test pins them.

- `prompts/router.md`: eight example pairs. Input lines: 23, 26, 29, 32, 35, 38, 41 and 44, each followed by its output. The heading is "Examples (the output has the same four fields every time):" at line 21.
- `prompts/answerer_critic.md`: three example pairs. Input lines: 25, 29 and 33, each followed by a Products line and an output. The heading is "Examples (the output has the same two fields every time):" at line 23.

## MCP tool descriptions and schemas

- Descriptions: `TOOL_CONTRACTS` in `src/voice_aisle_agent/mcp_server/contracts.py`, line 38. The `rag.search` entry has its description at line 44 and the `web.search` entry at line 55. The aliases `rag_search` and `web_search` (lines 41 and 52) are for function-calling layers that reject dots.
- Schemas: `docs/contracts/rag_search.schema.json` and `docs/contracts/web_search.schema.json` (named at lines 42 and 53).

## Tool selection

Tool selection is code, not a model: `retriever.py` calls `rag.search` and `web.search` by name (lines 365 to 386), and the router and answerer calls pass `response_schema` only (`router.py` line 417, `answerer_model.py` line 433), so no tool is handed to a model. The LLM layer itself supports tool calls (`tools` parameter, `llm.py` line 363, and `tool_calls` on a response, line 184); nothing in `src` passes `tools` to it.

## How a traced prompt is identified

A step that used a prompt file records it as `steps[].prompt.file` and `steps[].prompt.version` (`router.py` line 421 and `answerer_model.py` line 426 build it; `agent/runtime.py` line 41 puts it on the step; `docs/contracts/trace.schema.json` defines `prompt`, line 258).
