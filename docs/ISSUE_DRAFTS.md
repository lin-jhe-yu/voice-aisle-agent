# Issue Drafts (all phases)

Source of truth for the project board. Issues are created in phases (see the bottom of this file). Deliverable paths follow `docs/CONVENTIONS.md`.
GitHub issues and PRs share one number sequence, so every issue title starts with a stable code such as `[B3]`. Use the code in dependencies, not the GitHub number.

Dates are proposals until the team agrees. Owners are Teammate1-5 until real handles are known.

**Time zone: America/Chicago (Central Time).** From 2026-11-01 Chicago is on CST (UTC-6), so every project date falls in CST. A `Due: YYYY-MM-DD CST` line means **23:59 Central Standard Time (UTC-6) on that day**. Meetings and office hours are also Central. GitHub stores only the date for a milestone due date and may display it one day off in Chicago, so the `Due:` line in each issue is the authoritative deadline.
Roles: T1 data, T2 MCP, T3 agent, T4 voice/UI, T5 evaluation/docs/PM.

Milestones: Phase A due 2026-11-22, Phase B 2026-11-27, Phase C 2026-11-29, Phase D 2026-12-01. Presentation: 2026-12-02.

## Issue body template

```
Due: YYYY-MM-DD CST
Owner: TeammateN
Depends on: <codes or none>
Deliverable: <repo paths from the Deliverable paths table below, including the write-up>

## Context
Why this exists and which rubric item it serves.

## Acceptance criteria
- [ ] Executable check (test or command) that proves it works
- [ ] ...
- [ ] Every path in the Deliverable line exists in the PR

## Definition of Done
PR reviewed and merged, docs updated, issue closed with `Closes #<number>`.
```

## Phase A - Foundation (milestone due 11/22)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| A1 | Repo skeleton: `.gitignore`, README, `.env.example`, folder structure, `CLAUDE.md` | T5 | 11/18 | - | A new teammate can clone and set up the environment from the README |
| A2 | GitHub board, labels, milestones, issue/PR templates | T5 | 11/19 | A1 | Milestones for Phases A-D and all labels exist |
| A3 | Contracts v0 and fixtures | T3 (T1, T2 review) | 11/20 (draft ready for the 11/19 meeting) | - | Contracts and fixtures merged into main; `products_schema.md` includes the flags, age, and piece-count fields; fixtures cover at least 5 sub-categories (for example plush, doll, vehicle, puzzle, board game), one `price_outlier` item, and one item with missing age |
| A4 | Ingestion notebook v1 (Toys slice) | T1 | 11/19 | - | The slice is chosen by a config file listing the 10 sub-categories (3,765 rows), not hard-coded; all rows are kept and flagged with `price_outlier` and `price_missing`; `Uniq Id` is the doc id; a 15-title manual check per sub-category is logged in `docs/`; the number of near-duplicate titles is reported; produces `products.parquet` and a coverage report |
| A5 | Brand, age, and piece-count extraction | T1 | 11/21 | A4 | Whitespace-insensitive age parser handles `4yearsandup`, `4-8years`, `36months-10years`, and unit-only-at-the-end ranges, with months converted to years (EDA baseline: about 78% coverage on the slice); brand is extracted from the title with an "unknown" fallback; piece count is read from the title and About Product; coverage and a 20-row error sample for each extractor are documented (see `docs/reference/age_parser_reference.py`) |
| A6 | Embedding and vector index build script | T1 | 11/22 | A5 | One script builds a single collection from the config slice; the rebuild command is documented; includes 5 test queries |
| A7 | MCP server skeleton with tool discovery (fixtures) | T2 | 11/22 | A3 | A client can list both tools and their schemas |
| A8 | LangGraph skeleton: state and four nodes (fake LLM, fake tools) | T3 | 11/22 | A3, A9 | One test input runs through the whole graph and emits a trace |
| A9 | LLM provider config loader | T3 | 11/20 | - | Provider can be switched using environment variables only |
| A10 | ASR and TTS functions | T4 | 11/22 | - | One audio file transcribed, one text synthesized; reuse from the earlier assignment evaluated |
| A11 | Streamlit skeleton reading a fixed trace | T4 | 11/22 | A3 | Shows transcript, steps, table, citations, audio playback |
| A12 | ProofAgent reuse audit and integration notes | T5 | 11/21 | - | One page explaining how to plug in a custom agent and what can be reused |
| A13 | README and documentation outline | T5 | 11/22 | A1 | CUT: merged into D2 |
| A14 | Decision: search API, default LLM, embedding model, review intensity | All | 11/19 | - | Each decision recorded as one file in `docs/decisions/` (see the Deliverable line); search API terms (caching) noted; defaults reflected in `.env.example` |

## Phase B - Build (milestone due 11/27)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| B1 | Real `rag.search` over the vector index | T2 | 11/24 | A6, A7 | Schema-valid results with `doc_id` for 5 test queries; price and age filters work; tests pass; the `rag.search` section of the MCP README is written |
| B2 | Real `web.search` with cache, rate limit, logging, domain allowlist | T2 | 11/25 | A7, A14 | Repeat call within TTL is served from cache (test); rate limit enforced (test); every call logged with timestamp and source URL; only allowlisted domains returned; the `web.search` section of the MCP README states the API terms and cache TTL |
| B3 | Router node on a real LLM | T3 | 11/24 | A8, A9 | Extracts task, budget, age, category, brand, and a safety flag; passes tests on 10 example utterances |
| B4 | Planner node | T3 | 11/25 | B3 | Chooses private-only vs private+live; words like "current" or "available now" trigger `web.search`; tests pass |
| B5 | Retriever node: hybrid retrieval and private/live reconciliation | T3 + T1 | 11/26 | B1, B2, B4, B8 | Reconciles by title and brand similarity; conflicts are flagged; at least one query shows a private vs live comparison |
| B6 | Answerer/Critic with citations and grounding check | T3 | 11/27 | B5 | Every product claim carries a `doc_id` or URL; critic rejects a seeded ungrounded answer (test) |
| B7 | Rule-based age and small-parts safety guardrail | T3 | 11/27 | B3 | Tests cover under-3 requests, missing age data (about 22% of rows), unsupported claims, and high-age collectibles (minimum age 13+) that must not be recommended for child queries |
| B8 | Metadata filters and price-per-piece normalization | T1 | 11/24 | A5 | Filters by price, age, sub-category, and the `price_outlier` flag (excluded by default); price per piece is computed where piece count exists and its coverage is reported (about 16% of the slice from the title and About Product) |
| B9 | Retrieval evaluation set and recall measurement | T1 | 11/26 | A6 | At least 20 queries with expected `doc_id`s covering all 10 sub-categories; recall@5 reported and described as results on a small (3.8K) catalog |
| B10 | Voice functions wired to the agent interface | T4 | 11/26 | A8, A10 | Audio in -> text -> agent -> audio out; spoken summary is about 15 seconds or less |
| B11 | UI shows a real trace: steps, comparison table, citations, doc IDs, live links, playback | T4 | 11/27 | A11, B6 | One live query renders every required UI element |
| B12 | At least 12 evaluation scenarios including adversarial cases | T5 | 11/26 | A12 | Covers ambiguity, conflicting data, out-of-budget, missing product, wrong tool result, unsupported claim, unsafe request; at least three cases use the odd items in the data (for example lab equipment priced above $1,000 returned for a science-kit request, a wall poster, a high-age collectible) |
| B13 | ProofAgent harness connected to the agent | T5 | 11/27 | A8, A12 | Evaluation config committed; harness runs at least one scenario end to end and outputs a scorecard |
| B14 | Gate: text-only end-to-end | T3 lead, all | 11/27 | B5, B6, B7, B11 | Five scripted text queries run end to end; recorded in `docs/` |
| B15 | Five-minute module demos | T5 organizes, all | - | module issues | CUT: replaced by the B14 gate demo |

## Phase C - Integrate and freeze (milestone due 11/29)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| C1 | Voice end-to-end | T4 + T3 | 11/28 | B10, B14 | Spoken request produces a spoken recommendation and matching on-screen evidence |
| C2 | ProofAgent round 1 and scorecard | T5 | 11/28 | B13, C1 | Scorecard saved in `eval/results/`; failures tagged by stage (ASR, Router, Planner, RAG/MCP, Answerer, TTS) |
| C3 | Fix the top failures from round 1 | T3, T2, T1 | 11/29 | C2 | Each fix linked to a failing scenario; scenarios re-run |
| C4 | Feature freeze: tag a release and verify setup from scratch | T5 + one more | 11/29 | C3 | A clean checkout runs from the README; tag created |

## Phase D - Polish (milestone due 12/1)

| ID | Issue | Owner | Due | Depends on | Acceptance criteria |
|---|---|---|---|---|---|
| D1 | Failure analysis: at least two cases with proposed improvements | T5 | 11/30 | C2, D7 | Each case names the failing stage, root cause, and a concrete fix |
| D2 | Documentation: preprocessing and indexing, LangGraph architecture, MCP schemas, safety, evaluation method, setup | All owners, T5 edits | 11/30 | B14 | All sections the assignment lists are present |
| D3 | `prompts/` folder mapped to nodes and tools | T3 + T5 | 11/30 | B6 | Every prompt listed with its node or tool and version |
| D4 | Slides and 7-minute demo script | T5, all | 11/30 | C2, D7 | Covers architecture, results, evaluation, limitations |
| D5 | Repo cleanup and run/build scripts | T2 | 12/1 | C4 | `.env.example` complete; index and MCP build scripts documented |
| D6 | Two full rehearsals | All | 12/1 | D4 | Two timed runs under 7 minutes |
| D7 | Final ProofAgent run on the frozen release | T5 | 11/30 | C4 | Final scorecard in `eval/results/final/`; every scenario that failed in round 1 is rerun |

## Deliverable paths

Each issue body has a `Deliverable:` line with these paths (rules in `docs/CONVENTIONS.md`). `<date>` means `YYYY-MM-DD`. Data artifacts that are not committed are marked "(not committed)"; the issue then delivers the build command and a finding note. The write-up ships in the same PR as the code.

| ID | Deliverable paths |
|---|---|
| A1 | `README.md`, `.gitignore`, `.env.example`, `CLAUDE.md`, folder structure (done; restructured by the project-structure update) |
| A2 | `.github/ISSUE_TEMPLATE/`, `.github/pull_request_template.md`; project board link in `README.md` |
| A3 | `docs/contracts/products_schema.md`, `product.schema.json`, `rag_search.schema.json`, `web_search.schema.json`, `trace.schema.json`, `agent_state.md`, `voice_interface.md`; `fixtures/products_sample.json`, `rag_search_response.json`, `web_search_response.json`, `agent_trace.json`, `agent_trace_followup.json`; `tests/contracts/test_fixtures_match_contracts.py`; `docs/decisions/006-contracts-v0.md` |
| A4 | `config/slice.yaml`, `src/voice_aisle_agent/data/build_products.py`, `notebooks/01_ingest_toys.ipynb`, `docs/findings/<date>-slice-quality.md` (coverage, 15-title manual check, near-duplicate count); `data/processed/products.parquet` (not committed) |
| A5 | `src/voice_aisle_agent/data/extractors.py`, `tests/unit/test_extractors.py`, `docs/findings/<date>-extraction-quality.md` (coverage and 20-row error samples) |
| A6 | `src/voice_aisle_agent/indexing/build_index.py`, `scripts/build_index.sh`, `tests/unit/test_index_smoke.py`, `docs/findings/<date>-index-build.md` (embedding model, size, build time, 5 test queries); `index/` (not committed) |
| A7 | `src/voice_aisle_agent/mcp_server/server.py`, `src/voice_aisle_agent/mcp_server/README.md` (discovery and tool list), `tests/integration/test_mcp_discovery.py` |
| A8 | `src/voice_aisle_agent/agent/graph.py`, `src/voice_aisle_agent/agent/state.py`, `src/voice_aisle_agent/agent/nodes/`, `tests/integration/test_graph_smoke.py`, `docs/architecture/langgraph.md` (state and flow) |
| A9 | `src/voice_aisle_agent/agent/llm.py`, `.env.example`, `tests/unit/test_llm_config.py`, `tests/unit/test_llm_retry.py`, `tests/unit/test_llm_fake.py`, `tests/unit/test_llm_adapters.py`, `tests/live/test_llm_providers.py`, `docs/findings/2026-11-17-llm-layer.md` |
| A10 | `src/voice_aisle_agent/voice/asr.py`, `src/voice_aisle_agent/voice/tts.py`, `tests/unit/test_voice.py`, `docs/findings/<date>-voice-reuse-audit.md` |
| A11 | `src/voice_aisle_agent/ui/app.py` (reads `fixtures/agent_trace.json`), `scripts/run_ui.sh` |
| A12 | `docs/findings/<date>-proofagent-integration-notes.md` |
| A13 | CUT: merged into D2 |
| A14 | `docs/decisions/001-search-api.md`, `002-default-llm.md`, `003-embedding-model.md`, `004-review-intensity.md`; `.env.example` |
| B1 | `src/voice_aisle_agent/mcp_server/tools/rag_search.py`, `tests/unit/test_rag_search.py`, `rag.search` section of `src/voice_aisle_agent/mcp_server/README.md` |
| B2 | `src/voice_aisle_agent/mcp_server/tools/web_search.py`, `src/voice_aisle_agent/mcp_server/cache.py`, `src/voice_aisle_agent/mcp_server/ratelimit.py`, `tests/unit/test_web_search.py`, `web.search` section of `src/voice_aisle_agent/mcp_server/README.md` |
| B3 | `src/voice_aisle_agent/agent/nodes/router.py`, `prompts/router.md`, `tests/unit/test_router.py` |
| B4 | `src/voice_aisle_agent/agent/nodes/planner.py`, `prompts/planner.md`, `tests/unit/test_planner.py` |
| B5 | `src/voice_aisle_agent/agent/nodes/retriever.py`, `tests/unit/test_retriever.py`, reconciliation section of `docs/architecture/langgraph.md` |
| B6 | `src/voice_aisle_agent/agent/nodes/answerer.py`, `prompts/answerer_critic.md`, `tests/unit/test_answerer.py` |
| B7 | `src/voice_aisle_agent/agent/guardrails/age_safety.py`, `prompts/guardrails.md`, `tests/unit/test_age_safety.py`, `docs/safety.md` (first version) |
| B8 | `src/voice_aisle_agent/data/filters.py`, `tests/unit/test_filters.py` |
| B9 | `eval/retrieval/queries.json`, `eval/retrieval/run_recall.py`, `eval/results/retrieval-recall-<date>.md` |
| B10 | `src/voice_aisle_agent/voice/pipeline.py`, `tests/unit/test_voice_pipeline.py` |
| B11 | `src/voice_aisle_agent/ui/app.py` (real trace), `docs/architecture/ui-screenshot.png` |
| B12 | `eval/scenarios/` (one file per scenario), `docs/eval/scenario-catalog.md` |
| B13 | `eval/adapter.py`, `eval/config/`, `eval/run_proofagent.py`, first scorecard in `eval/results/`, `docs/eval/methodology.md` (first version) |
| B14 | `docs/findings/<date>-text-e2e-gate.md` (five scripted queries with outputs) |
| B15 | CUT: replaced by the B14 gate demo |
| C1 | `src/voice_aisle_agent/voice/`, `src/voice_aisle_agent/ui/`, `docs/findings/<date>-voice-e2e.md` |
| C2 | `eval/results/round1/` (scorecard and `report.md`) |
| C3 | Fix PRs linked to failing scenarios; `docs/findings/<date>-round1-fixes.md` |
| C4 | git tag `v1.0-freeze`; `docs/SETUP.md` verified from a clean checkout |
| D1 | `docs/eval/failure-analysis.md` |
| D2 | `docs/data-preprocessing.md`, `docs/architecture/langgraph.md` (final), `src/voice_aisle_agent/mcp_server/README.md` (final), `docs/safety.md` (final), `docs/eval/methodology.md` (final), `docs/SETUP.md` |
| D3 | `prompts/` (all prompts) and `prompts/README.md` mapping each prompt to its node or tool |
| D4 | `docs/presentation/` (slides and `demo-script.md`) |
| D5 | `scripts/*.sh`, `Makefile` targets, `.env.example` (complete), quick-start section of `README.md` |
| D6 | `docs/findings/<date>-rehearsal-notes.md` |
| D7 | `eval/results/final/` (scorecard and report.md) |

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

Total drafted: 14 (A) + 15 (B) + 4 (C) + 7 (D) = 40 issues. A13 and B15 are cut (merged into D2 and replaced by the B14 gate demo).

## When and how issues are created

- Phase A and B issues exist (created 2026-11-16 and 2026-11-17).
- Phase C and D issues are created on 2026-11-19, so the compressed plan is visible on the board. Nothing is created automatically.
- To create them, tell Claude Code: "Read docs/ISSUE_DRAFTS.md. Create the issues for Phases C and D only, using the same title format (`[C1] ...`), body template (Due, Owner, Depends on, Deliverable, Context, Acceptance criteria), labels (phase label plus module labels from the owner: T1 data, T2 mcp, T3 agent, T4 voice-ui, T5 eval-docs), milestone, and project board column (Backlog) as the Phase A and B issues. Check that no issue with the same code prefix exists. Do not assign anyone."
- Anything new that comes up gets its own issue labeled `backlog-optional` or `decision` and is discussed at the next meeting.
