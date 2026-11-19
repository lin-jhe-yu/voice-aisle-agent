# Project Plan (v3)

> Status: draft. Items marked **[TBD]** need a team decision.
> Team members are listed as Teammate1-5 for now; replace with real names and GitHub handles.
> v3: ten Toys & Games sub-categories (3,765 rows); outliers flagged, not removed; one index; one installable package; documentation hierarchy (README, CONTRIBUTING, CLAUDE.md, this plan). Evidence: docs/EDA_SUMMARY.md. Working rules now live in CONTRIBUTING.md.
> 2026-11-17: the presentation moved to 2026-12-02, so the plan is compressed. The assignment's core is kept; the reranker, streaming speech, a reviews table, UI polish, price per piece beyond puzzles, near-duplicate handling, the five-minute module demos (B15) and the separate README outline (A13) are cut; ProofAgent scenarios go from 15 to 12 and retrieval evaluation queries from 40 to 20.

---

## 1. Goal and decisions so far

**Goal**: build a voice-to-voice e-commerce product recommendation assistant.
Flow: `Voice -> ASR -> Router -> Planner -> Retriever (rag.search / web.search via MCP) -> Answerer/Critic -> TTS -> UI`, evaluated with ProofAgent.

| Topic | Current decision | Basis |
|---|---|---|
| Dataset | Kaggle: PromptCloud Amazon Product Dataset 2020 (10,002-row sample) | Required by the assignment |
| Slice | **Toys & Games, ten sub-categories, 3,765 rows.** Core six: Games & Accessories (645), Arts & Crafts (539), Learning & Education (377), Puzzles (364), Baby & Toddler Toys (257), Building Toys (207). Added four: Stuffed Animals & Plush Toys (495), Toy Figures & Playsets (358), Dolls & Accessories (313), Play Vehicles (210) | EDA: Household Cleaning has almost no data; Home & Kitchen is mixed and has few structured fields. The added four have the best age coverage (88%) and almost no noise, and they more than double the toddler-gift candidates (min age <= 2: 260 -> 594) |
| Slice config | The sub-category list lives in `config/slice.yaml`, never in code | Add or drop a sub-category by changing one line and rebuilding |
| Index | **One** vector collection built from the config slice | 3,765 rows is small; rollback means changing the config and rebuilding |
| Outliers | **Keep all rows; add flags** `price_outlier` (price > 200 or < 1) and `price_missing`; retrieval excludes flagged rows by default unless the user asks | 35 rows > $200 (0.9%), 1 row < $1, 16 rows without price. A keyword "not a toy" exclusion is too fuzzy (it flagged real toys such as a Mickey Mouse puzzle cube), so it is not used |
| Architecture | One installable package `src/voice_aisle_agent/`; the agent reaches both tools through an MCP client; MCP transport stdio by default; prompts in `prompts/*.md` read at runtime; JSON Schema contracts plus contract tests; one shared `trace` structure for the UI and the ProofAgent adapter; tests run without API keys | Shows tool discovery, keeps the disclosed prompt identical to the running prompt, and catches interface drift automatically |
| Documentation | README is the front door, CONTRIBUTING the single source of working rules; documents live in the repo, issues carry progress and links; README results stay TBD until measured | Keeps the repo presentable and avoids duplicated rules |
| doc_id | The dataset's `Uniq Id` | Row indexes change after filtering and would break citations |
| Missing fields | **rating and ingredients are empty; brand is 100% missing; no reviews** | EDA. **Never fabricate.** Use null or "unknown". Rating, if needed, comes only from `web.search` with a source link |
| Price column | `Selling Price` (`List Price` is empty) | EDA |
| Comparison table columns | Price, Recommended age, Piece count, Price per piece, Brand (extracted), Source, Citation | Replaces Rating / Ingredients |
| Safety design | Rule-based age and small-parts checks | EDA: only 18 "small parts" and 16 "choking" mentions, so the data cannot be relied on |
| Brand | Extracted from the product name; "unknown" if it cannot be extracted | `Manufacturer` is present for only a few rows |
| Schedule | **Feature freeze 11/29 at 23:59, presentation 12/2** | Team decision |
| Checkpoints | No submission deadline; their content (architecture, schemas, evaluation plan) is folded into the final docs | Team confirmed |

**Known risks (document in the README)**:
- This Kaggle sample has no rating column, and the Kaggle page's field list has no rating either.
- The full dataset is hosted on DataStock; access, price, and terms are unverified, so it is **not** the primary path.
- The assignment's example slice (Household Cleaning) is not viable with this data.
- The instructor confirmed the 2020 dataset is required. The 2023 asaniczka dataset has ratings but no product text, so it is not used (see Backlog).
- The slice still contains some items that are not children's toys (lab equipment, wall posters, high-age collectibles). We handle them with flags, manual sampling, the age guardrail, and adversarial evaluation cases, not with a rule-based exclusion.
- Recommended age is missing for about 22% of the slice, and piece counts are rare (16% of products), so price-per-piece and some safety checks apply to a subset.

---

## 2. Roles

| Role | Module | Main outputs |
|---|---|---|
| Teammate1 - Data and index | Data processing | ingestion notebook, `products.parquet`, vector index, retrieval evaluation set |
| Teammate2 - MCP server | Tool layer | `rag.search`, `web.search`, caching, rate limiting, logging, tool schemas |
| Teammate3 - LangGraph agent | Core workflow | state definition, Router / Planner / Retriever / Answerer-Critic, prompts, LLM provider layer |
| Teammate4 - Voice and UI | Interface | ASR, TTS, Streamlit UI |
| Teammate5 - Evaluation and docs (also project manager) | Quality and delivery | ProofAgent, test scenarios, README, `prompts/` folder, slides, board maintenance |

**Notes**:
- Teammate3 is on the critical path and carries the heaviest load. After the index is done, Teammate1 helps with hybrid retrieval in the retriever.
- **ProofAgent and voice code may be reusable from earlier assignments**: "Building a Secure RAG Agent with LangGraph & ProofAgent" and "Build an Offline Speech-to-Speech LLM System". Teammate4 and Teammate5 audit what can be reused in the first sprint.
- Roles can be adjusted by skill and preference at the Thursday meeting.

---

## 3. Schedule (feature freeze 11/29, present 12/2)

**Time zone: America/Chicago (Central Time, CST = UTC-6 for the whole project).** Every date and time in this document is Central. A due date means 23:59 Central that day. Class is Wednesday 1:30-4:30 pm Central. TA office hours are Monday 4:00-5:00 pm and Friday 5:15-6:15 pm Central.

| Phase | Dates | Goal |
|---|---|---|
| **A. Foundation** | Mon 11/16 - Sun 11/22 | repo, contracts and fixtures, `products.parquet` and index, module skeletons (using fake data) |
| **B. Build** | Mon 11/23 - Fri 11/27 | real `rag.search` and `web.search`, text-only end-to-end agent, voice modules wired to a stub agent, UI on a real trace, evaluation scenarios written |
| **C. Integrate and freeze** | Sat 11/28 - Sun 11/29 | voice end-to-end, ProofAgent round 1, bug fixes. **Feature freeze on 11/29 at 23:59** |
| **D. Polish** | Mon 11/30 - Tue 12/1 | final ProofAgent run, failure analysis, documentation, `prompts/`, slides and the 7-minute script finished on 11/30; timed rehearsal, backup recording, repo cleanup, release tag on 12/1. **No new features** |
| **Presentation** | Wed 12/2 | demo |

**Day by day**: Thu 11/19 team meeting; Sun 11/22 Gate 1; Wed 11/25 real `rag.search`, router, planner, filters done; Thu 11/26 Thanksgiving, no meeting; Fri 11/27 Gate 2, text-only end to end; Sat 11/28 voice end to end and ProofAgent round 1; Sun 11/29 fixes and feature freeze at 23:59; Mon 11/30 final ProofAgent run, failure analysis, docs, prompts folder, slides and script finished; Tue 12/1 timed rehearsal, backup recording, repo cleanup, release tag; Wed 12/2 presentation.

**Gates** (if one is missed, cut scope immediately):

| Date | Must be true |
|---|---|
| Sun 11/22 | `products.parquet` and index available; contracts and fixtures merged; module skeletons run on fake data |
| Fri 11/27 | **Text-only end-to-end works** (text in, recommendation with citations out) |
| Sun 11/29 | Voice end-to-end works, ProofAgent round 1 has been run and its top failures fixed, features frozen at 23:59 |

12/2 is a class day, so the presentation takes place in class.

### Phase details

**A. Foundation**
- Meeting (11/19): decide slice, roles, rules, tech choices
- T5: repo skeleton, project board
- T3: `docs/contracts/` v0 and fixtures
- T1: ingestion notebook v1, brand / age / piece-count extraction, build index
- T2: MCP skeleton and tool discovery (using fixtures)
- T3: LangGraph skeleton (fake LLM, fake tools)
- T4: ASR/TTS functions, Streamlit skeleton reading a fixed trace
- T5: audit of reusable ProofAgent code

**B. Build** (due 11/24 to 11/27; Gate 2 on 11/27)
- T2: B1 `rag.search` on the real index (11/24); B2 `web.search` on the chosen search API with cache, rate limit, and logs (11/25)
- T3: B3 router (11/24), B4 planner (11/25), B5 retriever with T1 (11/26), B6 answerer/critic with grounding check (11/27), B7 rule-based age safety (11/27)
- T1: B8 metadata filters (11/24); B9 retrieval evaluation set with at least 20 queries (11/26); help with the hybrid retrieval in B5
- T4: B10 voice functions connected to the agent interface (11/26); B11 UI shows the real step log, comparison table, and citations (11/27)
- T5: B12 at least 12 evaluation scenarios, including adversarial ones (11/26); B13 ProofAgent harness (11/27)
- Gate: B14 text-only end to end, five scripted queries (11/27). B15 (module demos) is cut; the B14 gate demo replaces it

**C. Integrate and freeze** (11/28 to 11/29)
- C1 voice end-to-end (11/28); C2 ProofAgent round 1 and scorecard (11/28)
- C3 fix the top failures from round 1 (11/29)
- C4 feature freeze on 11/29 at 23:59: tag a release and verify setup from scratch
- After the freeze: fixes only

**D. Polish** (11/30 to 12/1)
- 11/30: D7 final ProofAgent run on the frozen release; D1 failure analysis (at least two cases); D2 documentation (A13 is cut and merged into D2); D3 `prompts/` folder; D4 slides and the 7-minute script
- 12/1: D5 repo cleanup and run/build scripts; D6 two timed rehearsals (backup recording included)
- No new features

---

## 4. How we work in parallel

**Principle: define interfaces first, then build against fixtures; do not wait for another module.**

`docs/contracts/` and `fixtures/` are completed in Phase A:

| File | Content |
|---|---|
| `contracts/products_schema.md` | `products.parquet` columns, types, missing-value rules |
| `contracts/rag_search.json` | Input and output schema of `rag.search` |
| `contracts/web_search.json` | Input and output schema of `web.search` |
| `contracts/agent_state.md` | LangGraph state: what each node reads and writes |
| `contracts/voice_interface.md` | `transcribe(audio) -> text`, `synthesize(text) -> audio` |
| `fixtures/products_sample.json` | About 20 sample products |
| `fixtures/rag_search_response.json` | Sample tool response |
| `fixtures/agent_trace.json` | One complete agent run; UI and evaluation use it as the reference |

**Honest limits**: during the first days of Phase A the team is not fully parallel, because T1 (data) is upstream of the others, who work on fixtures meanwhile. Claude Code speeds up writing code, but integration, review, external services (API keys, quotas, audio quality), and data judgment do not get faster.

---

## 5. Team rules

The working rules (flow, issues, pull requests, review, pull order, limits, code rules, meetings, definition of done, AI use) live in [CONTRIBUTING.md](../CONTRIBUTING.md) and are not duplicated here.

### 5.1 Stretch tasks (ordered by rubric weight)

| Module | Stretch task | Rubric item |
|---|---|---|
| Data | retrieval evaluation set, recall measurement, price-per-unit normalization | Agentic RAG quality (20) |
| MCP | cache and rate-limit tests, domain allowlist, error handling, discovery docs | MCP server (15) |
| Agent | Critic grounding check, private vs live data conflict handling, age-safety rules | Functionality (25), Planning (10) |
| Voice and UI | step log panel, citation display, error messages, 15-second speech limit | UI/UX (8), Functionality |
| Evaluation and docs | adversarial scenarios, failure analysis, `prompts/` folder, slide script | ProofAgent (10), Presentation (7), Prompt disclosure (5) |

---

## 6. Issues

The full issue list (40 issues across Phases A-D, two of them cut, with owners, due dates, dependencies, acceptance criteria, deliverable paths, and a rubric coverage check) is in `ISSUE_DRAFTS.md`.

- Issues carry a stable code in the title (for example `[B3]`) because GitHub issues and PRs share one number sequence.
- Phase A and B issues exist. Phase C and D issues are created on 2026-11-19 from `ISSUE_DRAFTS.md`.
- Deliverable paths for every issue are defined in `ISSUE_DRAFTS.md` ("Deliverable paths"); each issue body has a `Deliverable:` line.
- GitHub issues have no built-in due date, so each issue body starts with `Due: YYYY-MM-DD CST`, and each phase has a milestone with a due date: Phase A 11/22, Phase B 11/27, Phase C 11/29, Phase D 12/1.
- All due dates are America/Chicago; a due date means 23:59 Central. Dates are proposals until the team agrees.

---

## 7. Backlog (saved; do not start before the gate)

| Item | Source | Why it is in the Backlog |
|---|---|---|
| Reranker | Assignment: optional | Not required, but may help "Agentic RAG quality" (20 pts); **highest priority** |
| Streaming ASR/TTS | Assignment: optional | Fragment-based is accepted and encouraged |
| `reviews.parquet` | Assignment: optional | The dataset has no reviews |
| UI visual polish | Not required | Assignment asks for a simple UI; required elements are in the issues |
| Join PromptCloud review dataset by ASIN | EDA discussion | Overlap is unknown; must be measured first |
| Recover the 830 rows with missing category | EDA | Samples look like toys, but the main flow comes first |
| Use the DataStock full dataset | EDA discussion | License, price, and rating availability are unverified |
| Add ratings by joining the 2023 asaniczka dataset on ASIN | EDA | Measure ASIN overlap first (write a small script when this is taken); the crawls are almost 3 years apart, so prices and ratings may not match the same moment |
| Scalability test on the 2023 dataset (1.4M rows, title only) | EDA | Optional stress test for latency numbers; not a recommendation corpus |
| Near-duplicate and variant handling | EDA | Report how many near-duplicates exist (A4); handle only if it hurts retrieval |
| GitHub Actions CI on pull requests | Team | Nice to have; tests already run without API keys |
| Further sub-categories (Kids' Electronics, Collectible Toys, Sports & Outdoor Play) | EDA | Checked and not added: too small, collector-oriented, or weaker age coverage |

---

## 8. Open decisions

| Topic | Options and notes |
|---|---|
| **Search API** | Serper (larger free quota, depends on scraped Google results, legal risk) or Brave (monthly credit, card required, terms restrict storing results, which may conflict with the assignment's caching requirement). The Bing Search API has been retired. Decide and document in the README |
| **LLM** | Pick a default plus one backup to demonstrate switching |
| **ASR / TTS** | Evaluate the earlier assignment's implementation first; otherwise use the simplest API |
| **Embeddings** | Suggest local sentence-transformers: small data, free, reproducible |
| **Missing rating** | Current handling: keep null and omit rating from the comparison table. Whether to ask the instructor is a team decision |
| **Review intensity** | Lightweight or minimum version |
| **Repo owner and name** | See below |
| **Python version** | Pin it in pyproject.toml (currently >=3.11 as a placeholder) |
| **MCP transport** | stdio by default (decided); HTTP optional |

### Information needed to create the repo

| Item | Status |
|---|---|
| Project decisions and rules (this file, `CLAUDE.md`) | Done |
| Folder structure and draft contracts | Can be generated immediately |
| Repo name, owner (personal or organization), visibility (private recommended) | **Needed** |
| Five GitHub handles (invitations and reviewer rotation) | **Needed** |
| Python version, default LLM, search API | Placeholders for now; fill in later |

---

## 9. Risks

1. **About 16 days total**, with no slack for large redesigns, so the gates and cut-scope rule must be enforced.
2. **Teammate3's load**: critical path; others must support once the index or MCP work is finished.
3. **Integration failure**: if interfaces are not agreed, integration before 11/27 will be painful.
4. **Framework API drift**: LangGraph, the MCP SDK, and ProofAgent details change; AI-generated code can look correct and still fail, so acceptance uses executable tests.
5. **API cost and quota**: five people developing and testing will burn quota; prefer caching and fake data during development.
6. **Data limits**: without rating and ingredients, we must build our own basis for judging recommendation quality.
7. **Over-management**: if rules cost more than the work, people stop following them; simplify if the board is not being updated.
8. **MCP client indirection** adds integration work; fallback: direct calls in unit tests, and keep a working demo path.
