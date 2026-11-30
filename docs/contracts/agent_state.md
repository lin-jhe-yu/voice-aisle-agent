# Agent state
Issue: [A3]   Owner: Teammate3   Date: 2026-11-17   Status: draft

The state shared by the LangGraph nodes (issue A8). One state object lives for one conversation; one run of the graph handles one user turn. The `steps` list is the source of the `trace` (see `trace.schema.json`).

**Multi-turn.** The ProofAgent Harness holds multi-turn conversations with the agent, so the state keeps the conversation history. The Router and Planner must not assume a single-turn request.

## Fields

| Field | Type | Written by | Read by | Meaning |
|---|---|---|---|---|
| `conversation_id` | string | entry point | all | Stable for the whole conversation |
| `turn_index` | integer | entry point | all | 0 for the first user turn |
| `messages` | list of `{role: user or assistant, content}` | entry point, answerer | router, planner, answerer | Conversation history, newest last |
| `user_text` | string | entry point (from ASR or typed) | guard_in, router | The current request after any ASR |
| `input_modality` | `text` or `audio` | entry point | UI, trace | |
| `asr` | object or null | voice layer | trace | Transcript, language, segments with timestamps, latency |
| `guard_in` | `{action, reasons}` | guard_in | router (routes to refusal on BLOCK) | Input scan decision |
| `intent` | enum: `product_search`, `comparison`, `availability_check`, `clarification_needed`, `unsafe`, `out_of_scope` | router | planner | |
| `constraints` | `{max_price, min_price, child_age_years, sub_categories, brand, topic, preferences}` (all optional) | router | planner, retriever | Values come from the user's words; never invented |
| `safety_flags` | list of strings | router | answerer, critic | For example `child_under_3`, `unsafe_request` |
| `plan` | `{sources: [rag and/or web], retrieval_fields, comparison_criteria, reason}` | planner | retriever | Words like "current", "latest", "in stock right now" trigger `web` |
| `private_results` | list of `rag.search` results | retriever | answerer, critic | Each carries its `doc_id` |
| `live_results` | list of `web.search` results | retriever | answerer, critic | Each carries its URL and `retrieved_at` |
| `reconciled` | list of `{doc_id, private_price, live_price, conflict, resolution}` | retriever | answerer | Private and live data matched by title and brand |
| `draft_answer` | `{text, spoken_summary, comparison_table, citations, missing_info}` | answerer | critic | |
| `critic_report` | `{grounded: bool, issues: list}` | critic | answerer (one revision allowed), trace | A claim without a source is an issue |
| `guard_out` | `{action, reasons}` | guard_out | trace, UI | Output scan decision |
| `final_answer` | same shape as `draft_answer` plus `safety` | answerer | UI, TTS, trace | |
| `steps` | list of step records (see the trace schema) | every node appends one | UI, adapter | One record per node run, with tool calls, prompt file and version, latency |
| `errors` | list of strings | any node | trace | Failures that did not stop the run |

## Rules agreed for v0

1. **Guards are always present.** The trace always starts with `guard_in` and ends with `guard_out`. When no guard is configured, record the step with action `ALLOW` and the reason `guard disabled`, so the UI and the evaluation never handle a missing step.
2. **Conflicts between private and live data:** show the live value in the table, cite both sources, and record the conflict in the retriever step's `output.reconciled` (private value, live value, resolution).
3. **Unknown age:** kept by default; removed or flagged by the age guardrail for children under 3 or a small-parts concern (`safety_flags`).
4. **Conversation history is required.** A follow-up turn inherits budget, child age, and topic from earlier turns unless the user changes them; the router records this as `inherited_from_turn`.
5. **Tool names** are `rag.search` and `web.search`. If the LLM function-calling layer rejects dots, use the aliases `rag_search` and `web_search` and keep the dotted names in the trace; verify in issue A7.
6. **`steps[].output` is intentionally loose in v0** and gets tightened per node after issues B3 to B6.
7. **Every model call is recorded.** Each step lists its model calls in `llm_calls` (provider, the actual model id, input and output tokens, thinking tokens, latency, attempts, finish reason), taken from `LLMResponse.to_trace()` of the LLM layer (issue A9), with `outcome` `"ok"`. A call that failed is recorded too, as a failed call record (the contract allows it; both model roles record one: the router, and the answerer in #98): `outcome` `"error"`, `error_type` (the exception class name), `http_status` and `last_http_status` (integers, or null when there was no HTTP response; they come from `LLMCallError.status` and `last_status`), the requested `model_id`, `latency_ms` and `attempts`, and no `finish_reason`. The three token fields are present only if a response came back (for example a `StructuredOutputError` after the provider answered twice), all three or none, so the token total is under-counted only when no response came back. The error fields are forbidden on an ok call, so consumers can rely on `outcome` alone. A step that makes no model call has an empty list; a step that has a `prompt` must have at least one call, ok or failed (issue #83).
8. **A blocked turn is a refusal, not a missing trace.** When `guard_in` returns BLOCK, the graph goes to a `refusal` step and then to `guard_out`, so the trace still starts with `guard_in` and ends with `guard_out`. The refusal step skips the router, planner, retriever, answerer, and critic, makes no tool call, and may use a fixed text (no model call). The answer then has `safety.blocked = true`, the refusal in `text` and a short `spoken_summary`, an empty `comparison_table` and `citations`. See `fixtures/agent_trace_blocked.json`. A turn can also end with a cautious answer and `safety.blocked = false` (for example the age guardrail adds a warning); only a guard BLOCK produces the refusal path.
9. **Speech fields.** `tts` is null when no speech was produced for the turn (typed input in tests and evaluation runs, or a speech failure listed in `errors`). When it is not null, `tts.audio_path` is relative to the repo root under `audio_out/` (git-ignored) and named `<trace_id>.wav`, and `tts.spoken_text` is the text that was actually spoken, which is shorter than `answer.spoken_summary` if the speech layer had to shorten it.

## Graph shape (proposal)

```
guard_in -> (BLOCK) -> refusal -> guard_out -> END
guard_in -> router -> planner -> retriever -> answerer <-> critic -> guard_out -> END
```

The critic may send the draft back to the answerer once. `clarification_needed` skips retrieval and asks one question.

## Mapping for the ProofAgent adapter (issue B13)

- `tools_called` comes from `steps[].tool_calls[]` (tool name, arguments, status). Each item also has `called_at` (UTC), `result_count` (0 on an error) and `request_id` (the tool's own id, null on an error); the full request and response of every call are in the MCP server log (`logs/mcp_tool_calls.jsonl`), not in the trace.
- `retrievals` takes its membership and order from the current turn's successful `rag.search` calls. Walk their `result_ids` in trace order. For each distinct ID, use its first occurrence and the product row returned by that same call. Set `source` to the ID, `chunk` to the JSON-serialized returned `product`, and `score` to that row's retrieval score. Web URLs stay with their `web.search` calls.
- Capture RAG responses at the tool boundary before returning them to the graph. Pair the trace and the captured responses by RAG call order within the same turn, including a slot for failed calls. Clear the captures before each turn and on scenario reset. A blocked turn with no retrieval yields an empty evidence list.
- If a traced ID lacks a matching usable row, omit that evidence, list the ID under the evaluation tool result's `evidence_gaps`, and mark the run incomplete. Keep the verified records. If the worker cannot pair the calls themselves, reject the turn. The public trace carries IDs only; a later catalog lookup cannot establish what the agent saw.
- The answer text is `final_answer.text`.

## Open questions for review

- Does the Router also decide when to ask a clarifying question, or does the Planner?
- How many characters of history do we keep before summarizing?
- Is one critic revision enough, or do we allow two?
