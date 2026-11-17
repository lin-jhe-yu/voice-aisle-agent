# Target Repository Structure

Issue: -   Owner: Teammate5   Date: 2026-11-17   Status: draft

What the repository will contain when the project is done, and which issue creates each file. Paths marked `exists` are already in the repo today. Issue codes (for example `B3`) are defined in `docs/ISSUE_DRAFTS.md`; the naming and placement rules are in `docs/CONVENTIONS.md`.

Legend: `exists` already in the repo, `A4` created by issue A4, `(not committed)` built by a command and ignored by git, `<date>` a `YYYY-MM-DD` date in the file name, `reference` a supporting file that is not an issue deliverable.

Owners by module: data and indexing = Teammate1, MCP server = Teammate2, agent = Teammate3, voice and UI = Teammate4, evaluation and docs = Teammate5.

```
voice-aisle-agent/
├── README.md                                  exists   front door; A13 fills the sections, results stay TBD until measured
├── CONTRIBUTING.md                            exists   how we work (single source of working rules)
├── CLAUDE.md                                  exists   short rules for Claude Code
├── Makefile                                   exists   make setup | data | index | mcp | demo | test | eval (wired by A4, A6, A7, A11, B13, D5)
├── pyproject.toml                             exists   package and dev dependencies; dependencies are added as issues need them
├── .env.example                               exists   placeholders only; updated by A9, A14, D5
├── .gitignore                                 exists
├── .github/                                   exists   issue templates, PR template, CODEOWNERS
│
├── config/
│   └── slice.yaml                             A4       the 10 sub-categories and the price-flag thresholds
│
├── src/voice_aisle_agent/                     all product code, one installable package
│   ├── __init__.py                            exists
│   ├── data/
│   │   ├── build_products.py                  A4       raw CSV -> products.parquet, with flags
│   │   ├── extractors.py                      A5       age, brand, piece count, ASIN
│   │   └── filters.py                         B8       price, age, sub-category, outlier filters; price per piece
│   ├── indexing/
│   │   └── build_index.py                     A6       embeddings and the vector index
│   ├── mcp_server/
│   │   ├── server.py                          A7       MCP server and tool discovery
│   │   ├── README.md                          A7       tool list; B1, B2 add tool sections; D2 finalizes
│   │   ├── tools/
│   │   │   ├── rag_search.py                  B1       private catalog search
│   │   │   └── web_search.py                  B2       live web search
│   │   ├── cache.py                           B2       TTL cache for web.search
│   │   └── ratelimit.py                       B2
│   ├── agent/
│   │   ├── graph.py                           A8       the LangGraph graph
│   │   ├── state.py                           A8       shared state and trace
│   │   ├── llm.py                             A9       provider-agnostic LLM loader (environment variables)
│   │   ├── nodes/
│   │   │   ├── router.py                      A8, B3   intent, constraints, safety flag
│   │   │   ├── planner.py                     A8, B4   private vs live sources
│   │   │   ├── retriever.py                   A8, B5   hybrid retrieval and reconciliation
│   │   │   └── answerer.py                    A8, B6   answer, citations, grounding check
│   │   └── guardrails/
│   │       └── age_safety.py                  B7       rule-based age and small-parts checks
│   ├── voice/
│   │   ├── asr.py                             A10
│   │   ├── tts.py                             A10
│   │   └── pipeline.py                        B10, C1  record -> transcribe -> agent -> synthesize
│   └── ui/
│       └── app.py                             A11, B11 Streamlit app: transcript, steps, table, citations, audio
│
├── prompts/                                   every prompt, read by the code at runtime
│   ├── router.md                              B3
│   ├── planner.md                             B4
│   ├── answerer_critic.md                     B6
│   ├── guardrails.md                          B7
│   └── README.md                              D3       maps each prompt to its node or tool
│
├── tests/                                     all tests run without API keys
│   ├── unit/
│   │   ├── test_package_imports.py            exists
│   │   ├── test_extractors.py                 A5
│   │   ├── test_index_smoke.py                A6
│   │   ├── test_llm_config.py                 A9
│   │   ├── test_voice.py                      A10
│   │   ├── test_rag_search.py                 B1
│   │   ├── test_web_search.py                 B2
│   │   ├── test_router.py                     B3
│   │   ├── test_planner.py                    B4
│   │   ├── test_retriever.py                  B5
│   │   ├── test_answerer.py                   B6
│   │   ├── test_age_safety.py                 B7
│   │   ├── test_filters.py                    B8
│   │   └── test_voice_pipeline.py             B10
│   ├── contracts/
│   │   └── test_fixtures_match_contracts.py   A3       fixtures and tool output match docs/contracts
│   └── integration/
│       ├── test_mcp_discovery.py              A7
│       └── test_graph_smoke.py                A8
│
├── eval/
│   ├── adapter.py                             B13      wraps the agent for ProofAgent
│   ├── run_proofagent.py                      B13
│   ├── config/                                B13      ProofAgent configuration
│   ├── scenarios/                             B12      one file per scenario, including adversarial ones
│   ├── retrieval/
│   │   ├── queries.json                       B9       queries with expected doc ids
│   │   └── run_recall.py                      B9
│   └── results/
│       ├── retrieval-recall-<date>.md         B9
│       └── round1/                            C2       first ProofAgent scorecard and report.md
│
├── fixtures/                                  small fake data for development and tests
│   ├── products_sample.json                   A3
│   ├── rag_search_response.json               A3
│   ├── web_search_response.json               A3
│   └── agent_trace.json                       A3       one complete agent run; the UI and the evaluation use it
│
├── notebooks/
│   ├── 00_eda_amazon_2020.ipynb               reference   reproduces docs/EDA_SUMMARY.md; exploration only, keeps its outputs, not an issue deliverable
│   └── 01_ingest_toys.ipynb                   A4          reference notebook for A4; keeps its outputs
│
├── scripts/
│   ├── build_index.sh                         A6
│   ├── run_ui.sh                              A11
│   └── (other run and build scripts)          D5
│
├── docs/
│   ├── PLAN.md                                exists   plan, schedule, gates, risks, backlog
│   ├── ISSUE_DRAFTS.md                        exists   all issues, due dates, deliverable paths
│   ├── EDA_SUMMARY.md                         exists   dataset findings and the slice decision
│   ├── CONVENTIONS.md                         exists   where files go, naming, templates
│   ├── SETUP.md                               D2       verified from a clean checkout in C4
│   ├── data-preprocessing.md                  D2       assembled from the A4, A5, A6 findings
│   ├── safety.md                              B7       first version; D2 finalizes
│   ├── contracts/
│   │   ├── products_schema.md                 A3
│   │   ├── rag_search.schema.json             A3
│   │   ├── web_search.schema.json             A3
│   │   ├── trace.schema.json                  A3
│   │   ├── agent_state.md                     A3
│   │   └── voice_interface.md                 A3
│   ├── decisions/
│   │   ├── 001-search-api.md                  A14
│   │   ├── 002-default-llm.md                 A14
│   │   ├── 003-embedding-model.md             A14
│   │   └── 004-review-intensity.md            A14
│   ├── findings/                              short result notes (dated)
│   │   ├── <date>-slice-quality.md            A4
│   │   ├── <date>-extraction-quality.md       A5
│   │   ├── <date>-index-build.md              A6
│   │   ├── <date>-voice-reuse-audit.md        A10
│   │   ├── <date>-proofagent-integration-notes.md   A12
│   │   ├── <date>-text-e2e-gate.md            B14
│   │   ├── <date>-module-demos.md             B15
│   │   ├── <date>-voice-e2e.md                C1
│   │   ├── <date>-round1-fixes.md             C3
│   │   └── <date>-rehearsal-notes.md          D6
│   ├── architecture/
│   │   ├── repo-structure.md                  exists   this file
│   │   ├── langgraph.md                       A8       state and flow; B5 adds reconciliation; D2 finalizes
│   │   └── ui-screenshot.png                  B11
│   ├── eval/
│   │   ├── scenario-catalog.md                B12
│   │   ├── methodology.md                     B13      first version; D2 finalizes
│   │   └── failure-analysis.md                D1       at least two failure cases with fixes
│   ├── presentation/
│   │   ├── (slides)                           D4
│   │   └── demo-script.md                     D4
│   └── reference/
│       └── age_parser_reference.py            exists   tested starting point for A5
│
├── data/                                      (not committed)
│   ├── raw/                                   downloaded CSV
│   └── processed/products.parquet             A4       built by make data
├── index/                                     (not committed)   A6 builds the vector index here
└── logs/                                      (not committed)   tool-call and run logs

```

How the pieces connect

* `make data` runs `data/build_products.py` with `config/slice.yaml` and writes `data/processed/products.parquet`.
* `make index` runs `indexing/build_index.py` and writes `index/`.
* The agent in `agent/` calls `rag.search` and `web.search` through an MCP client; the server code is in `mcp_server/`. Every tool call and prompt is logged to `logs/`.
* The UI in `ui/` and the ProofAgent adapter in `eval/adapter.py` both read the same trace structure defined by `docs/contracts/trace.schema.json`.
* Tests in `tests/` use `fixtures/` and a fake LLM, so they run without keys or data.
* Final documents in `docs/` are assembled from the short notes in `docs/findings/` and `docs/decisions/` (see `docs/CONVENTIONS.md`, section 6).
