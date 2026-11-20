# 002 - Default LLM
Issue: [A14]   Owner: Lawrence   Date: 2026-11-20   Status: proposed (accepted when this pull request merges)

## Context

Every node asks the LLM layer (A9) for a model by role, and the provider and model come from environment variables. We need one default so results are comparable, and a rule for when to try a stronger model.

## Options considered

| Option | What we know |
|---|---|
| **gemini-3.5-flash-lite** | Live tests on 2026-11-19 (see `docs/findings/2026-11-17-llm-layer.md`): plain reply, structured output, and tool-call round trip all passed; the model id Google returned equals the one we asked for; a short reply took about 1 second |
| gemini-3.8-flash | Structured output and tool call passed; the plain reply failed twice on the free tier (503 "high demand", then 504); the 60 second deadline stopped the retries at 82 seconds |
| OpenAI and Anthropic models | never run (no keys yet), so switching provider is proven only between Gemini models |

## Decision

1. **All five roles use `gemini-3.5-flash-lite`:** `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`. Use exact model ids, never a `-latest` alias, so the model cannot change silently.
2. **Stronger Answerer, decided at the 2026-11-27 gate:** run the same 30 prompts through the router, planner, and answerer with `gemini-3.8-flash` on the paid key. Write the criteria before running (rate of answers whose every claim has a citation, and p95 latency). Switch only the Answerer, with `LLM_MODEL_ANSWERER`, and only if the criteria say so.
3. **Keys:** each person has a free AI Studio key for development, in their own `.env`. One paid-tier Google project (about $20 prepaid, spend cap on, auto-reload off) serves evaluation and the demo; the person who holds it is named in the pull request review. The ProofAgent judge uses a Claude model on a separate Anthropic key, in its own environment (`.venv-eval`) held by the evaluation owner.
4. Per-call time budget: `LLM_DEADLINE_S` (default 90 seconds). Interactive roles should use a shorter `LLM_TIMEOUT_S` once A8 measures real latency.

## Evidence

Our own live runs on 2026-11-19, recorded in the findings note above. No other source was used.

## Not verified

- OpenAI and Anthropic through the layer, and the paid tier's limits and real cost.
- Whether free-tier prompts are used by the provider to improve its products (reported by third parties; check the Gemini API terms before sending anything personal, and never send recordings of teammates).
- Whether `gemini-3.8-flash` is reliable on the paid tier; that is what the gate comparison tests.

## Consequences

Changing the model is an environment change (`LLM_MODEL`, or `LLM_MODEL_<ROLE>` for one role), not a code change.
