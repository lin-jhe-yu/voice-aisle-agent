# 008 - An external guard (ProofAgent Nano) next to the local guard
Issue: [C5] (no issue number yet)   Owner: Lawrence   Date: 2026-11-29   Status: proposed (accepted when its pull request merges; Ellie reviews)

## Context

The graph has a guard at the input (`guard_in`) and at the output (`guard_out`). Both call `deps.guard(direction, text)`. The default is `rule_guard`, a lowercase check for four phrases that applies to the input only. The ProofAgent Nano service checks text for prompt injection, system-prompt requests, personal data and similar risks, and a free key exists for the team. The agent-guardrails cookbook of ProofAgent (MIT license) shows two ways to call it: `POST /v1/scan`, or MCP tools at `/mcp`. The graph is synchronous, the guard is injected through `Dependencies`, and the freeze is 2026-11-29, so the change must be small, off by default, and must not touch `graph.py`, `nodes/guards.py`, `docs/contracts/` or the trace schema.

## Options considered

| Option | For | Against |
|---|---|---|
| Replace `rule_guard` with the service | One check | A service outage or a missing key would remove the only local check; a local BLOCK could be overridden |
| **Run `rule_guard`, then always the service, and combine** | Both verdicts are recorded; a local BLOCK is never overridden; the service adds what four phrases cannot see | Up to three calls per turn; shopper text leaves the machine |
| API (`/v1/scan`) instead of MCP | One familiar POST | The team wants the service reached through MCP, the same protocol as the product tools |
| Join the output texts into one call, or skip fixed refusal text | Fewer calls | Needs an edit in `nodes/guards.py`, which this change must not touch |

## Decision

- **Transport: MCP, stateless JSON-RPC.** One `tools/call` POST to the base address plus `/mcp` with urllib (standard library, no new dependency): `check_user_message` for the input, `check_reply` for the output. Base `https://nano.proofagent.ai`, override `PROOFAGENT_NANO_URL`. Headers: an `Authorization: Bearer` header with the key and `Accept: application/json, text/event-stream`. A JSON body or an event-stream body (read from its `data:` line) is accepted. One attempt, no retries, never a sleep on `Retry-After`: a 429 is an error. The request and reply shapes were read from the cookbook's MCP client; no code was copied or adapted.
- **Combining.** `rule_guard` first, then always the service, even after a local BLOCK. Severity runs from ALLOW through MASK and REVIEW to BLOCK; the stricter wins; a local BLOCK is never overridden. The adapter keeps the shape `{action, reasons}` with the action only `ALLOW` or `BLOCK`, because `guard_in` lets only `ALLOW` through. Service `ALLOW` is `ALLOW`; `ALLOW_MASKED` is `ALLOW` with the reason "ProofAgent: masked text observed, original kept" (the masked text is never sent on, stored or shown); `NEEDS_REVIEW` is `BLOCK`; `BLOCK` is `BLOCK`; an unknown action is `BLOCK`.
- **Errors.** An error, a timeout, an HTTP error, a reply that is not valid, or a missing key keeps the local result and adds "ProofAgent:", the reason, and "; local guard used". `GUARD_ON_ERROR=local` is the default; `closed` blocks. The adapter never raises. The budget is `GUARD_TIMEOUT_S`, default 3 seconds per call.
- **Calls and size.** The guard is called once per text, as today: once for the input and twice for the output (the answer text and the spoken summary), so up to three calls per turn. Nothing is skipped and nothing is joined. A text longer than 5000 characters is cut at a sentence end (else at 5000), the first part is sent, and the trace says so. The service's own reason is cut to 200 characters in the trace. The account limit is about 2000 tokens per call, 1000 calls a month and 60 calls a minute (from the account's usage endpoint on 2026-11-29, not from the documentation).
- **Where it is wired.** Only `ui/live.py`, only when `GUARD_PROVIDER=proofagent` and `PROOFAGENT_NANO_API_KEY` is set. Without a key the page warns and keeps the local guard. The evaluation worker, `eval/` and the tests never enable it (a test checks this, and that a key variable alone does nothing). The key never appears in the trace, a log line, a reason or an error text.
- **What the step log shows.** Both verdicts, in the reasons of the `guard_in` and `guard_out` steps. The step summary text ("Input scan: allowed") is built in `nodes/guards.py`, which this change does not edit, so it does not name the external verdict.

## Consequences

- With the service on, a turn takes about 1.5 s more (three sequential calls at 0.5 s each, measured with a fake service; the real latency is not verified), and the shopper's request and the answer are sent to a third party. It is off by default and meant for a demo where that is acceptable.
- A masked brand or a person's name in an answer is only observed. If masked text should replace the original, the contract needs a field for it (a `contract-change` issue).
- The free tier allows about 330 turns a month at three calls a turn.
- Not checked by this change: the results of `rag.search` and `web.search`, and the voice path. The live behaviour of the service, its real latency, and whether product names are masked are not verified; `tests/live/test_external_guard_live.py` is an opt-in check.
