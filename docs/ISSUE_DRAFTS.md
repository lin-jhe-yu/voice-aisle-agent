# Issue Drafts (all phases)

Source of truth for the project board. Issues are created in phases (see the bottom of this file).
GitHub issues and PRs share one number sequence, so every issue title starts with a stable code such as `[B3]`. Use the code in dependencies, not the GitHub number.

Dates are proposals until the team agrees. Owners are Teammate1-5 until real handles are known.

**Time zone: America/Chicago (Central Time).** From 2026-11-01 Chicago is on CST (UTC-6), so every project date falls in CST. A `Due: YYYY-MM-DD CST` line means **23:59 Central Standard Time (UTC-6) on that day**. Meetings and office hours are also Central. GitHub stores only the date for a milestone due date and may display it one day off in Chicago, so the `Due:` line in each issue is the authoritative deadline.
Roles: T1 data, T2 MCP, T3 agent, T4 voice/UI, T5 evaluation/docs/PM.

Milestones: Phase A due 2026-11-22, Phase B 2026-11-29, Phase C 2026-12-02, Phase D 2026-12-08. Presentation: 2026-12-09.

## Issue body template

```
Due: YYYY-MM-DD CST
Owner: TeammateN
Depends on: <codes or none>

## Context
Why this exists and which rubric item it serves.

## Acceptance criteria
- [ ] Executable check (test or command) that proves it works
- [ ] ...

## Definition of Done
PR reviewed and merged, docs updated, issue closed with `Closes #<number>`.
```

## Phase A - Foundation (milestone due 11/22)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| A1 | Repo skeleton: `.gitignore`, README, `.env.example`, folder structure, `CLAUDE.md` | T5 | 11/18 | - | A new teammate can clone and set up the environment from the README |
| A2 | GitHub board, labels, milestones, issue/PR templates | T5 | 11/19 | A1 | Milestones for Phases A-D and all labels exist |
| A3 | Contracts v0 and fixtures | T3 (T1, T2 review) | 11/20 (draft ready for the 11/19 meeting) | - | Contracts and fixtures merged into main |
| A4 | Ingestion notebook v1 (Toys slice) | T1 | 11/19 | - | Produces `products.parquet` and a coverage report |
| A5 | Brand, age, and piece-count extraction | T1 | 11/21 | A4 | Coverage and an error sample are documented |
| A6 | Embedding and vector index build script | T1 | 11/22 | A5 | Script rebuilds the index; includes 5 test queries |
| A7 | MCP server skeleton with tool discovery (fixtures) | T2 | 11/22 | A3 | A client can list both tools and their schemas |
| A8 | LangGraph skeleton: state and four nodes (fake LLM, fake tools) | T3 | 11/22 | A3, A9 | One test input runs through the whole graph and emits a trace |
| A9 | LLM provider config loader | T3 | 11/20 | - | Provider can be switched using environment variables only |
| A10 | ASR and TTS functions | T4 | 11/22 | - | One audio file transcribed, one text synthesized; reuse from the earlier assignment evaluated |
| A11 | Streamlit skeleton reading a fixed trace | T4 | 11/22 | A3 | Shows transcript, steps, table, citations, audio playback |
| A12 | ProofAgent reuse audit and integration notes | T5 | 11/21 | - | One page explaining how to plug in a custom agent and what can be reused |
| A13 | README and documentation outline | T5 | 11/22 | A1 | Lists every documentation section the assignment requires |
| A14 | Decision: search API, default LLM, embedding model, review intensity | All | 11/19 | - | Decisions recorded in `docs/decisions.md` and `.env.example`; search API terms (caching) noted |

## Phase B - Build (milestone due 11/29)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| B1 | Real `rag.search` over the vector index | T2 | 11/25 | A6, A7 | Schema-valid results with `doc_id` for 5 test queries; price and age filters work; tests pass |
| B2 | Real `web.search` with cache, rate limit, logging, domain allowlist | T2 | 11/26 | A7, A14 | Repeat call within TTL is served from cache (test); rate limit enforced (test); every call logged with timestamp and source URL; only allowlisted domains returned |
| B3 | Router node on a real LLM | T3 | 11/25 | A8, A9 | Extracts task, budget, age, category, brand, and a safety flag; passes tests on 10 example utterances |
| B4 | Planner node | T3 | 11/26 | B3 | Chooses private-only vs private+live; words like "current" or "available now" trigger `web.search`; tests pass |
| B5 | Retriever node: hybrid retrieval and private/live reconciliation | T3 + T1 | 11/27 | B1, B2, B4, B8 | Reconciles by title and brand similarity; conflicts are flagged; at least one query shows a private vs live comparison |
| B6 | Answerer/Critic with citations and grounding check | T3 | 11/28 | B5 | Every product claim carries a `doc_id` or URL; critic rejects a seeded ungrounded answer (test) |
| B7 | Rule-based age and small-parts safety guardrail | T3 | 11/28 | B3 | Tests cover under-3 requests, missing age data, and unsupported claims |
| B8 | Metadata filters and price-per-piece normalization | T1 | 11/25 | A5 | Filters by price, age, and sub-category; price per piece is computed where piece count exists |
| B9 | Retrieval evaluation set and recall measurement | T1 | 11/27 | A6 | At least 30 queries with expected `doc_id`s; recall@5 reported |
| B10 | Voice functions wired to the agent interface | T4 | 11/27 | A8, A10 | Audio in -> text -> agent -> audio out; spoken summary is about 15 seconds or less |
| B11 | UI shows a real trace: steps, comparison table, citations, doc IDs, live links, playback | T4 | 11/28 | A11, B6 | One live query renders every required UI element |
| B12 | At least 15 evaluation scenarios including adversarial cases | T5 | 11/27 | A12 | Covers ambiguity, conflicting data, out-of-budget, missing product, wrong tool result, unsupported claim, unsafe request |
| B13 | ProofAgent harness connected to the agent | T5 | 11/28 | A8, A12 | Evaluation config committed; harness runs at least one scenario end to end and outputs a scorecard |
| B14 | Gate: text-only end-to-end | T3 lead, all | 11/29 | B5, B6, B7, B11 | Five scripted text queries run end to end; recorded in `docs/` |
| B15 | Five-minute module demos | T5 organizes, all | 11/29 | module issues | Each person demos their module once |

## Phase C - Integrate and freeze (milestone due 12/2)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| C1 | Voice end-to-end | T4 + T3 | 11/30 | B10, B14 | Spoken request produces a spoken recommendation and matching on-screen evidence |
| C2 | ProofAgent round 1 and scorecard | T5 | 12/1 | B13, C1 | Scorecard saved in `eval/results/`; failures tagged by stage (ASR, Router, Planner, RAG/MCP, Answerer, TTS) |
| C3 | Fix the top failures from round 1 | T3, T2, T1 | 12/2 | C2 | Each fix linked to a failing scenario; scenarios re-run |
| C4 | Feature freeze: tag a release and verify setup from scratch | T5 + one more | 12/2 | C3 | A clean checkout runs from the README; tag created |

## Phase D - Polish (milestone due 12/8)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| D1 | Failure analysis: at least two cases with proposed improvements | T5 | 12/5 | C2 | Each case names the failing stage, root cause, and a concrete fix |
| D2 | Documentation: preprocessing and indexing, LangGraph architecture, MCP schemas, safety, evaluation method, setup | All owners, T5 edits | 12/6 | B14 | All sections the assignment lists are present |
| D3 | `prompts/` folder mapped to nodes and tools | T3 + T5 | 12/5 | B6 | Every prompt listed with its node or tool and version |
| D4 | Slides and 7-minute demo script | T5, all | 12/6 | C2 | Covers architecture, results, evaluation, limitations |
| D5 | Repo cleanup and run/build scripts | T2 | 12/7 | C4 | `.env.example` complete; index and MCP build scripts documented |
| D6 | Two full rehearsals | All | 12/8 | D4 | Two timed runs under 7 minutes |

## Rubric coverage check

| Rubric item (points) | Issues |
|---|---|
| Functionality (25) | A8, B6, B14, C1, C4 |
| Agentic RAG quality (20) | A4, A5, A6, B1, B5, B8, B9 |
| MCP server (15) | A7, B1, B2 |
| Planning and tool use (10) | B3, B4, B5 |
| ProofAgent evaluation (10) | A12, B12, B13, C2, C3, D1 |
| UI/UX (8) | A11, B11 |
| Presentation (7) | B15, D4, D6 |
| Prompt disclosure (5) | D3 |
| Safety and guardrails (cross-cutting) | B7, B6, B12 |

Total drafted: 14 (A) + 15 (B) + 4 (C) + 6 (D) = 39 issues. If the team finds this heavy, merge B15 into B14, D5 into C4, and D6 into D4.

## When and how issues are created

- Phase A issues are created at repo bootstrap.
- Phase B issues are created on 11/17, before the first team meeting, so people who finish Phase A early can pull Phase B work. They stay unassigned until owners are mapped (Prompt 3).
- Phase C and D issues are created on 11/29 after the text-only gate, because they depend most on earlier results.
- Creation never happens automatically. Run the matching prompt from `CLAUDE_CODE_BOOTSTRAP_PROMPT.md`.
- Anything new that comes up gets its own issue with a `backlog-optional` or `decision` label and is discussed at the next meeting.
