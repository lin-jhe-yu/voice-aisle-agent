# Project Plan and Team Rules (v2 draft for the Thursday meeting)

> Status: draft. Items marked **[TBD]** need a team decision.
> Team members are listed as Teammate1-5 for now; replace with real names and GitHub handles at the meeting.
> v2 changes: checkpoints have no submission deadline; the final target is **feature-complete by 12/2 and presentation on 12/9**; optional items are saved in the Backlog.

---

## 1. Goal and decisions so far

**Goal**: build a voice-to-voice e-commerce product recommendation assistant.
Flow: `Voice -> ASR -> Router -> Planner -> Retriever (rag.search / web.search via MCP) -> Answerer/Critic -> TTS -> UI`, evaluated with ProofAgent.

| Topic | Current decision | Basis |
|---|---|---|
| Dataset | Kaggle: PromptCloud Amazon Product Dataset 2020 (10,002-row sample) | Required by the assignment |
| Slice | **Toys & Games**, six sub-categories: Games & Accessories, Arts & Crafts, Learning & Education, Puzzles, Baby & Toddler Toys, Building Toys (about 2,389 rows) | EDA: Household Cleaning has almost no data; Home & Kitchen is mixed and has few structured fields |
| doc_id | The dataset's `Uniq Id` | Row indexes change after filtering and would break citations |
| Missing fields | **rating and ingredients are empty; brand is 100% missing; no reviews** | EDA. **Never fabricate.** Use null or "unknown" |
| Price column | `Selling Price` (`List Price` is empty) | EDA |
| Comparison table columns | Price, Recommended age, Piece count, Price per piece, Brand (extracted), Source, Citation | Replaces Rating / Ingredients |
| Safety design | Rule-based age and small-parts checks | EDA: only 18 "small parts" and 16 "choking" mentions, so the data cannot be relied on |
| Brand | Extracted from the product name; "unknown" if it cannot be extracted | `Manufacturer` is present for only a few rows |
| Schedule | **Feature freeze 12/2, presentation 12/9** | Team decision |
| Checkpoints | No submission deadline; their content (architecture, schemas, evaluation plan) is folded into the final docs | Team confirmed |

**Known risks (document in the README)**:
- This Kaggle sample has no rating column, and the Kaggle page's field list has no rating either.
- The full dataset is hosted on DataStock; access, price, and terms are unverified, so it is **not** the primary path.
- The assignment's example slice (Household Cleaning) is not viable with this data.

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

## 3. Schedule (done by 12/2, present 12/9)

**Time zone: America/Chicago (Central Time, CST = UTC-6 for the whole project).** Every date and time in this document is Central. A due date means 23:59 Central that day. Class is Wednesday 1:30-4:30 pm Central. TA office hours are Monday 4:00-5:00 pm and Friday 5:15-6:15 pm Central.

| Phase | Dates | Goal |
|---|---|---|
| **A. Foundation** | Mon 11/16 - Sun 11/22 | repo, contracts and fixtures, `products.parquet` and index, module skeletons (using fake data) |
| **B. Build** | Mon 11/23 - Sun 11/29 | real `rag.search` and `web.search`, text-only end-to-end agent, voice modules wired to a stub agent, UI on a real trace, evaluation scenarios written |
| **C. Integrate and freeze** | Mon 11/30 - Wed 12/2 | voice end-to-end, guardrails, ProofAgent run, bug fixes. **Feature freeze on 12/2** |
| **D. Polish** | Thu 12/3 - Tue 12/8 | failure analysis, README, `prompts/`, slides, at least two rehearsals. **No new features** |
| **Presentation** | Wed 12/9 | demo |

**Gates** (if one is missed, cut scope immediately):

| Date | Must be true |
|---|---|
| Sun 11/22 | `products.parquet` and index available; contracts and fixtures merged |
| Sun 11/29 | **Text-only end-to-end works** (text in, recommendation with citations out) |
| Wed 12/2 | Voice end-to-end works, ProofAgent has been run at least once, features frozen |

12/2 is a class day, so any last questions can be asked in class.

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

**B. Build**
- T2: `rag.search` on the real index, `web.search` on the chosen search API, cache, rate limit, logs
- T3: four nodes on the real LLM and tools, with grounding check and rule-based age safety
- T4: voice functions connected to the agent interface; UI shows real step log, comparison table, citations
- T5: at least 15 evaluation scenarios (including adversarial ones)
- T1: retrieval evaluation set; help with hybrid retrieval

**C. Integrate and freeze**
- Everyone: end-to-end debugging
- T5: run ProofAgent and collect the scorecard
- After the freeze: bug fixes only

**D. Polish**
- Analyze at least two failure cases and propose improvements
- README, `.env.example`, index/start scripts, `prompts/`
- 7-minute demo script and rehearsals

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

### 5.1 Git and issues

1. All work has a GitHub issue. No issue, no work.
2. Every issue has **acceptance criteria**, preferably an executable test or command (for example "`pytest tests/test_rag_search.py` passes"), because framework APIs change quickly and code cannot be judged by reading alone.
3. One branch per issue, named `<module>/<issue-number>-<short-name>`, for example `mcp/12-rag-search`.
4. `main` is protected. **No direct pushes**; everything goes through a PR.
5. PR descriptions must include `Closes #<issue>`.
6. Keep PRs small: one PR, one concern.
7. Labels: module (data / mcp / agent / voice-ui / eval-docs), type (feature / bug / decision / contract-change), `blocked`, `backlog-optional`.

### 5.2 Review (lightweight)

| Rule | Detail |
|---|---|
| Who reviews | One reviewer per PR. **Teammate N's PR is reviewed by Teammate N-1**; Teammate1's by Teammate5 |
| What to check | (1) matches the contract (2) no secrets (3) it runs (4) comments are in English |
| What not to check | naming preferences, style nitpicks |
| Response time | Within 24 hours; after that the author may merge and notify the team |
| No review needed | documentation typos, fixture updates |
| Review required | any change to `docs/contracts/`; open a `contract-change` issue and notify everyone |
| Emergency | In the last 24 hours before 12/2, merge first and review afterwards |

If the team finds this too heavy, fall back to the minimum: contract changes must be reviewed, plus a 5-minute demo per person before 11/29. **[TBD]**

### 5.3 Flow control and "what to do when you finish"

- **Board columns**: Backlog -> Ready -> In progress -> In review -> Done.
- **WIP limit**: at most 2 items In progress per person.
- **Blocked**: add the `blocked` label and say who or what you are waiting for.
- When you finish your issue, take work in this order:
  1. Review other people's PRs
  2. Unblock `blocked` issues you can help with
  3. Take the highest-priority issue in Ready (any module; critical path first)
  4. Do stretch tasks for your own module (see 5.4)
  5. Add tests, docs, and prompt disclosure
- **Do not invent new features.** Open an issue and put it in the Backlog; the meeting decides.
- **Backlog items must not be started before the 11/29 gate is passed.**

### 5.4 Stretch tasks (ordered by rubric weight)

| Module | Stretch task | Rubric item |
|---|---|---|
| Data | retrieval evaluation set, recall measurement, price-per-unit normalization | Agentic RAG quality (20) |
| MCP | cache and rate-limit tests, domain allowlist, error handling, discovery docs | MCP server (15) |
| Agent | Critic grounding check, private vs live data conflict handling, age-safety rules | Functionality (25), Planning (10) |
| Voice and UI | step log panel, citation display, error messages, 15-second speech limit | UI/UX (8), Functionality |
| Evaluation and docs | adversarial scenarios, failure analysis, `prompts/` folder, slide script | ProofAgent (10), Presentation (7), Prompt disclosure (5) |

### 5.5 Meeting cadence

| When | What |
|---|---|
| Thursday 15:00 Central meeting (15-30 min) | Board review: what is Done, what is `blocked`, next Ready list |
| Monday 15-minute sync | Check gate progress; cut scope if needed |
| Every Tuesday | One-line status comment on your own issue (async) |
| Before 11/29 | Each person gives a 5-minute demo of their module |
| 12/5 - 12/8 | At least two full rehearsals |

Meeting dates: 11/19, 11/23, 11/26, 11/30, 12/3, plus a rehearsal on 12/8. Note: **11/26 is US Thanksgiving**; confirm that day or move it to 11/25 after class or 11/27 **[TBD]**.

### 5.6 Code rules

1. **All code comments, docstrings, identifiers, log messages, and notebook markdown are in English.**
2. **Never put API keys or tokens in code or in the repo.** Use `.env` (git-ignored) and commit only `.env.example`.
3. **Do not hard-code one LLM provider.** Provider and model come from environment variables (for example `LLM_PROVIDER`, `LLM_MODEL`). Keep tool/function calling enabled.
4. **Never fabricate data, scores, or citations.** Use null or "unknown" for missing values and document it.
5. Log every tool call (request, response, timestamp, source URL) and every important prompt.
6. Store every prompt in `prompts/` and note which LangGraph node and version it belongs to.
7. Factual product recommendations must carry citations (`doc_id` for private data, URL for live data).
8. Pin the Python version and package versions in `requirements.txt`.
9. Strip notebook outputs before committing (`nbstripout`), or agree that one notebook has one owner.
10. Large files (raw CSV, vector index) stay out of Git; store them on shared drive and document how to download or rebuild them in the README.

### 5.7 Definition of Done

Acceptance criteria pass, there is a test or reproducible run command, the PR is reviewed, related docs are updated, and the PR is merged and the issue closed.

### 5.8 AI use

- The team uses Claude and Claude Code. **Disclose AI assistance as the course requires** and keep the important prompts.
- Everyone must understand and be able to explain the code they submit.
- All Claude Code sessions share the `CLAUDE.md` at the repo root; update it whenever a rule changes.

---

## 6. Issues

The full issue list (39 issues across Phases A-D, with owners, due dates, dependencies, acceptance criteria, and a rubric coverage check) is in `ISSUE_DRAFTS.md`.

- Issues carry a stable code in the title (for example `[B3]`) because GitHub issues and PRs share one number sequence.
- Phase A issues were created at repo bootstrap, Phase B on 11/17, Phases C and D on 11/29. Nothing is created automatically; use the prompts in `CLAUDE_CODE_BOOTSTRAP_PROMPT.md`.
- GitHub issues have no built-in due date, so each issue body starts with `Due: YYYY-MM-DD CST`, and each phase has a milestone with a due date: Phase A 11/22, Phase B 11/29, Phase C 12/2, Phase D 12/8.
- Due dates are proposals until the team agrees. All due dates are America/Chicago; a due date means 23:59 Central.
- Phase B issues are created on 11/17 (before the first meeting) so early finishers can pull work; Phase C and D on 11/29.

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
| Extend to more toy sub-categories | EDA | Scope control |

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
3. **Integration failure**: if interfaces are not agreed, integration before 11/29 will be painful.
4. **Framework API drift**: LangGraph, the MCP SDK, and ProofAgent details change; AI-generated code can look correct and still fail, so acceptance uses executable tests.
5. **API cost and quota**: five people developing and testing will burn quota; prefer caching and fake data during development.
6. **Data limits**: without rating and ingredients, we must build our own basis for judging recommendation quality.
7. **Over-management**: if rules cost more than the work, people stop following them; simplify if the board is not being updated.
