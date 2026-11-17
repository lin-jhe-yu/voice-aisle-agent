# Repository Conventions

Where things go, how they are named, and how findings and decisions are written down. People's working rules are in CONTRIBUTING.md.

## 1. Repository map

A file-by-file view of the finished repository, with the creating issue for each file, is in docs/architecture/repo-structure.md.

| Path | What goes here | Owner | Committed? |
|---|---|---|---|
| `src/voice_aisle_agent/data/` | Building `products.parquet`, extractors (age, brand, piece count), filters | data | yes |
| `src/voice_aisle_agent/indexing/` | Embeddings and the vector index builder | data | yes |
| `src/voice_aisle_agent/mcp_server/` | MCP server, `tools/`, cache, rate limit, `README.md` with tool schemas | mcp | yes |
| `src/voice_aisle_agent/agent/` | LangGraph graph, state, `nodes/`, `guardrails/`, `llm.py` | agent | yes |
| `src/voice_aisle_agent/voice/` | ASR, TTS, voice pipeline | voice-ui | yes |
| `src/voice_aisle_agent/ui/` | Streamlit app | voice-ui | yes |
| `prompts/` | One file per prompt, read by the code at runtime | agent, eval-docs | yes |
| `config/` | Settings, for example `slice.yaml` | data | yes |
| `tests/unit/`, `tests/contracts/`, `tests/integration/` | Tests; contract tests check fixtures and tool output against `docs/contracts/` | each owner | yes |
| `eval/scenarios/`, `eval/retrieval/`, `eval/config/`, `eval/results/` | Scenarios, retrieval queries, ProofAgent configuration, scorecards; `eval/adapter.py` wraps the agent for ProofAgent | eval-docs | yes (results are small) |
| `fixtures/` | Small fake data for development and tests | shared | yes |
| `notebooks/` | Exploration only, named `NN_topic.ipynb`. Outputs are stripped, except reference notebooks that are evidence for a document (`00_eda_amazon_2020.ipynb`, `01_ingest_toys.ipynb`) | data | yes |
| `scripts/` | Shell wrappers (`build_index.sh`, `run_mcp.sh`, `run_ui.sh`) | each owner | yes |
| `docs/contracts/` | Schemas modules agree on; change only through a `contract-change` issue | shared | yes |
| `docs/decisions/` | One file per decision | all | yes |
| `docs/findings/` | Short notes on results worth keeping | all | yes |
| `docs/architecture/` | Diagrams and the LangGraph flow | agent | yes |
| `docs/eval/` | Scenario catalog, methodology, failure analysis | eval-docs | yes |
| `docs/reference/` | Reference scripts that are not part of the product | data | yes |
| `docs/task-cards/` | Reusable task cards for Claude Code and the card template | all | yes |
| `docs/presentation/` | Slides and demo script | eval-docs | yes |
| `docs/` (top level) | `PLAN.md`, `ISSUE_DRAFTS.md`, `EDA_SUMMARY.md`, `CONVENTIONS.md`, `SETUP.md` | eval-docs | yes |
| `data/raw/`, `data/processed/`, `index/`, `logs/` | Downloaded data, `products.parquet`, the vector index, logs | - | **no** (rebuilt by commands) |

Never commit: secrets, `.env`, raw or processed data, the index, audio files, logs.

## 2. Naming

- Python modules: `snake_case.py`. Tests: `tests/<kind>/test_<module>.py`.
- Notebooks: `NN_topic.ipynb` with a two-digit number in running order.
- Documents: `kebab-case.md`. Findings include a date: `2026-11-21-slice-quality.md`.
- Decisions are numbered: `docs/decisions/001-search-api.md`.
- Prompts: one file per node or tool: `prompts/router.md`.
- Branches: `<module>/<issue-code>-<short-name>`, for example `mcp/B1-rag-search`.

## 3. Documents

Every Markdown document under `docs/` starts with a header block:

```
# Title
Issue: [A4]   Owner: TeammateN   Date: 2026-11-19   Status: draft | final
```

### Finding note (`docs/findings/`)

For anything worth keeping that is not a decision: a quality check, an error sample, a recall result, a test run.

```
# Title
Issue: [A5]   Owner: TeammateN   Date: YYYY-MM-DD   Status: final

## Question
## Method
What we ran (command, file, parameters).
## Result
Numbers or examples; tables go here.
## Decision or next step
```

### Decision note (`docs/decisions/`)

```
# 001 - Title
Issue: [A14]   Owner: all   Date: YYYY-MM-DD   Status: accepted | superseded by 00X

## Context
## Options considered
## Decision
## Consequences
```

Prompt files start with a header: node or tool, version, owner, last updated, and which issue changed it.

## 4. Code and notebooks

- Comments, docstrings, and log messages are in English.
- Secrets and settings come from environment variables; keep `.env.example` current.
- Shared code lives in the package, not in notebooks. Notebooks explore and call package code.
- Strip notebook outputs before committing. Exception: reference notebooks that are evidence for a document (`00_eda_amazon_2020.ipynb` and `01_ingest_toys.ipynb`) keep their outputs so readers can see where numbers come from. Such a notebook has one owner, is re-executed when the data or the code changes, and its outputs must not contain absolute paths or secrets (copy the CSV into `data/raw/` before running it).
- Every module with logic has at least one test; tests run without API keys.
- `src/voice_aisle_agent/mcp_server/README.md` is required by the assignment: tool names, JSON schemas, how to run, logging, caching, rate limits.
- Data artifacts (`products.parquet`, the index) are not committed. The issue that creates them delivers the build command and a finding note with coverage numbers.

## 5. The Deliverable line

Each issue body has `Deliverable:` after `Depends on:`. It lists the paths the closing PR must contain, including the write-up. The per-issue map is in `ISSUE_DRAFTS.md` ("Deliverable paths").

1. The closing PR contains every listed path, or its description says why one moved.
2. If a deliverable is a data artifact that is not committed, the PR contains the build command and a finding note.
3. Files outside every deliverable list are mentioned in the PR description so the map can be updated.
4. A decision issue delivers a file in `docs/decisions/`.
5. Reviewers check that the listed paths exist.

## 6. From notes to final documents

Write short notes while building; assemble the final documents from them. Do not write the final documents from scratch at the end.

| Final document | Built from |
|---|---|
| `docs/data-preprocessing.md` | findings from A4, A5, A6, plus `EDA_SUMMARY.md` |
| `docs/architecture/langgraph.md` | the A8 state and nodes, extended as B3 to B6 land |
| `src/voice_aisle_agent/mcp_server/README.md` | A7, B1, B2 |
| `docs/safety.md` | B7 rules and guardrail prompt, plus the unsafe-request scenarios from B12 |
| `docs/eval/methodology.md` | B9, B12, B13 |
| `docs/eval/failure-analysis.md` | C2 failure tags plus C3 fix notes |
| `prompts/README.md` | one row added by each node issue |
| `docs/SETUP.md` | A1, A6, A9, D5; verified from a clean checkout in C4 |
| README limitations and results | `EDA_SUMMARY.md` plus the measured evaluation results |
