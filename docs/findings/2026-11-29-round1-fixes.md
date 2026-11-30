# Round 1 follow-ups: the router deadline, the demo settings and what is still open
Issue: [C3]   Owner: Lawrence   Date: 2026-11-29   Status: final

## Question
After round 1 and the demo-day checks, which failures were measured again on main, which settings keep the demo working, and what is still open?

## Method
- Typed turns on main at 1500d24, one machine, the demo settings (`MCP_BACKEND=real`, `HF_HUB_OFFLINE=1`, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`), on 2026-11-29.
- Real `rag.search`. No Serper (the search key was not loaded) and no `web.search` call in any trace. No voice.
- Scripts and traces are in a scratchpad outside the repository. No trace text is copied here.
- Four requests were used in the setting runs: "I need science kits under thirty dollars", "What about something under ten dollars?" (same conversation), "a wooden puzzle for a 5 year old", "a gift for my two and a half year old" (one new conversation each).

## Result

### A. The router model call is rejected when the throttle wait uses up the deadline
- With `LLM_RPM=8` and `LLM_DEADLINE_S_ROUTER=10`, the router's model call failed with 400 INVALID_ARGUMENT in 7 of 9 attempts across three runs.
- The text of the error: "Manually set deadline 4s is too short. Minimum allowed deadline is 10s."
- Cause, read from `llm.py` (lines 371 to 417 at that commit): the throttle wait is spent from the router deadline, and `min(timeout, remaining)` is sent as the request timeout.
- Reproduced with two calls in one process: the second call waited 6.16 s, was sent with a timeout of 3.84 s, and was rejected after 0.20 s.
- Tracked on issue 123.
- When the router falls back to rules, "a wooden puzzle for a 5 year old" returned a map puzzle, a 3D dinosaur puzzle and "Homonym Puzzles". None is wooden.
- With the model router it returned three wooden puzzles.

### B. Settings measured
Four turns each, the same four requests.

| `LLM_RPM` | `LLM_DEADLINE_S_ROUTER` | Median turn | Router fallbacks |
|---|---|---|---|
| 8 | 40 s | 14.8 s | 0 of 4 |
| 15 | 40 s | 7.9 s | 0 of 4 |
| 15 | 10 s | 7.9 s | 3 of 4 |

- With the launcher set to `LLM_RPM=15` and a router deadline of 40 s: median 8.0 s, 0 of 4 router fallbacks.
- The cause of two early cases is not explained: one router call waited 2.9 s and one waited 7.6 s although no throttle wait was expected.

### C. Gemini unreachable
- The network was cut by pointing the proxy variables at a closed local port. The connection is refused at once. A hung or slow connection was not measured.

| Answerer settings | Router deadline | Whole turn | Result |
|---|---|---|---|
| defaults (90 s deadline, 4 retries) | 40 s | 49.2 s | the template answered |
| `LLM_DEADLINE_S_ANSWERER=20`, `LLM_MAX_RETRIES_ANSWERER=1` | 20 s | 21.0 s | the template answered |

- The two rows are a comparison of two configurations on a refused connection. Two settings changed between them: the router deadline (40 s to 20 s) and the answerer (90 s and 4 retries to 20 s and 1 retry). The effect of each change is not measured.
- The outage latency with the recommended settings (router 40 s, answerer 20 s, 1 retry) was not measured.

- Recommended answerer settings: `LLM_DEADLINE_S_ANSWERER=20` and `LLM_MAX_RETRIES_ANSWERER=1`. They live in the demo launcher outside the repository. Whether they are applied is not recorded in the repository.

### D. The answerer (pull request 98, merged)
- In 8 turns with the demo settings, 7 reached the answerer and all 7 used the model path with a model call. The eighth was blocked by the input guard.
- The spoken summaries had 12 to 24 words.
- For three turns the highlights were compared with the product title and features text. Every word was in the title or the features, except three: "focused" (a paraphrase of "Science of Codes"), "15-inch" (the title has a 15 inch mark) and "pieces" (from "12 Piece").
- One repeatable replacement: the model's spoken summary for "What about something under ten dollars?" was replaced by the template in every run that included it (5 of 5 runs). The recorded reason: stock, shipping, promotion, link or spelled-out price wording.
- The model's text is not stored, so it is not known whether this is a true or a false rejection.
- Spoken length in seconds was not measured (typed turns, no audio).

### E. Constraints carried into a new request
- In one conversation, "a wooden puzzle for a 5 year old" inherited a $10 budget, the sub-category Learning & Education and the preference "under thirty dollars" from the earlier turns. It returned a play money set, a science activity set and a domino game. None is wooden.
- The same request in a new conversation did not inherit them and returned three puzzles.
- The UI has a New conversation button.
- The carry-over is recorded in `docs/findings/2026-11-28-voice-e2e.md` as tracked on issue 77.

### F. Earlier failures
| Failure | Status |
|---|---|
| "9 years of" dropped the child age | open, pull request 113 |
| The same injection, one word apart, passed the guard | open, tracked on issue 77 (item z: an ASR "problem" for "prompt" moved a prompt injection from the input guard to the model path); the input guard is unchanged by pull request 108 |
| The rules-router fallback does not recognise unsafe phrases | open, pull request 108 changes the rules-router fallback (`router.py`) and leaves the input guard (`rule_guard` in `deps.py`) unchanged |
| The spoken summary was cut at 15 s | pull request 98 merged; the seconds were not measured again |
| The age text on the card | pull request 114 merged; issue 119 is open |
| A failed router model call is not recorded in the trace | open, pull request 101 and issue 83; the error text in the trace is cut at 120 characters and the full message is stored nowhere |
| Round 1 cases 07 and 08 | the planner adds `web.search` when the router sets `needs_live_data` or the text has a live word (`planner.py`, lines 81 to 83); both scenario texts are on main at 1500d24 (`eval/scenarios/b12-07-no-match.json` and `eval/scenarios/b12-08-budget-limit.json`) and neither input matches the planner's live-word pattern; the C2 handoff does not contain the router's actual `needs_live_data` value, so a router flag stays an inference and is not confirmed; details are in pull request 117, ready for review |

## Not fixed before the demo
- The router deadline in code (issue 123). It is for after the demo.
- The items on issue 77 and issue 122.
- The failed router call in the trace (pull request 101, if it is reviewed).
- The demo uses a launcher setting, not a code fix.

## Not verified
- The voice path with the model answerer.
- A real network, other machines, a hung or slow connection.
- The cause of the replaced "ten dollars" summary.
- The two unexplained waits in B.
- The router's actual `needs_live_data` value in cases 07 and 08: the C2 handoff does not contain it.
- The two-call reproduction in A: the numbers come from the console output of that run, which was not saved as a record.

## Decision or next step
- The demo uses `LLM_RPM=15` and `LLM_DEADLINE_S_ROUTER=40` from the launcher.
- The code change for the router deadline is issue 123, after the demo.
