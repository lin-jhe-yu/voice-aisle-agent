# 006 - Contracts v0
Issue: [A3]   Owner: Teammate3   Date: 2026-11-17   Status: proposed (team confirmation at the 2026-11-19 meeting)

## Context

Five people build modules in parallel, so the formats they exchange must be fixed first. The draft contracts are in `docs/contracts/` with fixtures in `fixtures/`; contract tests check that they agree.

## Options considered

For each point below, the alternative is listed after "instead of".

## Decision

1. **Tool names:** keep `rag.search` and `web.search` from the assignment; verify in A7 whether the LLM function-calling layer needs underscore aliases (instead of renaming now).
2. **Products table:** keep the always-null `rating` and `ingredients` columns because the assignment's target schema has them (instead of dropping them).
3. **Unknown age (about 22% of products):** keep by default; the guardrail (B7) removes or warns for children under 3 or small-parts concerns (instead of excluding all or keeping all).
4. **Similarity score:** defined as 0 to 1 and normalized by the implementation (A6, B1) (instead of exposing raw distances).
5. **Guard steps:** `guard_in` and `guard_out` are always in the trace; a disabled guard records ALLOW with the reason `guard disabled` (instead of omitting the step).
6. **Private versus live price conflict:** show the live price, cite both, record the conflict in the trace (instead of showing the catalog price).
7. **Conversation history:** part of the state from the start, with `conversation_id`, `turn_index`, `messages`, and inherited constraints on follow-up turns (instead of single-turn only).
8. **`steps[].output`:** free-form in v0, tightened after B3 to B6 (instead of locking it now).
9. **Model calls in the trace:** every step records its calls in `llm_calls` (provider, actual model id, tokens, latency, attempts), so cost and silent model changes are visible (instead of logging them elsewhere).
10. **Blocked turns:** a guard BLOCK goes to a `refusal` step and then `guard_out`, with `safety.blocked = true` and a fixture for it (instead of leaving blocked turns without a valid trace).
11. **Speech fields:** `tts.audio_path` (relative to the repo root, `audio_out/<trace_id>.wav`, git-ignored), `tts.spoken_text` (what was actually spoken), and `tts = null` when no speech was produced (instead of two different names for the path and no record of shortened text).

Also: the spoken summary is capped at 40 words, which is about 15 seconds at 150 to 160 words per minute; confirm with real TTS timings.

## Consequences

- A7, A8, and A11 can start from these files.
- Contract changes go through a `contract-change` issue (see CONTRIBUTING.md).
- Points 1, 4, and 8 are expected to be revisited once A6, A7, and B3 to B6 land.
