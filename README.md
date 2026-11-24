# voice-aisle-agent

An agentic voice-to-voice shopping assistant. You ask for a toy out loud ("a science kit for a 9-year-old under $30"). A multi-agent workflow finds grounded matches in a private product catalog, optionally checks live web information, and replies with a short spoken answer. The screen shows the comparison table, the citations, and every step the agents took.

> **Status:** work in progress. Feature freeze 2026-11-29, final presentation 2026-12-02.

## Demo

_Demo video and screenshots will be added after the text-only milestone (target 2026-11-27) and the voice end-to-end milestone (2026-11-29)._

## How it works

```mermaid
flowchart LR
  V[Voice in] --> ASR[ASR]
  ASR --> R[Router]
  R --> P[Planner]
  P --> T[Retriever]
  T --> A[Answerer / Critic]
  A --> TTS[TTS]
  TTS --> O[Voice out]
  A --> UI[UI: transcript, steps, table, citations]
  T <-->|MCP client| M[MCP server]
  M --> RS[rag.search: vector index over the product catalog]
  M --> WS[web.search: live web search API]
  PA[ProofAgent] -.->|evaluates the whole pipeline| R
```

1. **ASR** turns the spoken request into text.
2. **Router** classifies the task, extracts constraints (budget, age, category, brand), and flags safety concerns.
3. **Planner** decides whether private retrieval, live web search, or both are needed.
4. **Retriever** searches the product index with vector similarity plus metadata filters, optionally calls live search, and reconciles conflicts. It reaches both tools through an MCP server.
5. **Answerer / Critic** writes a short recommendation, checks that every claim is grounded in retrieved evidence, adds citations, and applies safety checks.
6. **TTS** speaks a summary of about 15 seconds. The UI shows the details.
7. **ProofAgent** evaluates the end-to-end agent for task success, grounding, tool use, safety, and response quality.

**Where the tool log is.** Every tool call the agent makes is also written by the MCP server as one JSON line (request, response, UTC time, latency, source, error) to `$LOG_DIR/mcp_tool_calls.jsonl`, which is `logs/mcp_tool_calls.jsonl` by default. The folder is git-ignored, so the log stays on the machine that ran the server. To read it during the demo, run `tail -n 3 logs/mcp_tool_calls.jsonl | python -m json.tool --json-lines` (or open the file in an editor). The trace shown in the UI keeps only a summary of each call (time, result count, request id, result ids), and the request id ties a trace entry to its line in this log. This is how we meet the rule to log every tool call (request, response, timestamp, source).

## Results

Filled in after evaluation. No estimated numbers are shown here.

| Measure | Result |
|---|---|
| ProofAgent: task success | TBD |
| ProofAgent: grounding / hallucination resistance | TBD |
| ProofAgent: tool-use correctness | TBD |
| ProofAgent: safety and guardrails | TBD |
| ProofAgent: response quality | TBD |
| Retrieval recall@5 (on the 3,765-product catalog) | TBD |
| Number of evaluation scenarios (including adversarial) | TBD |

## Quick start

```
python -m venv .venv && source .venv/bin/activate   # once per terminal session: activate before anything else
make setup   # install the package and the dev tools into the active environment
make data    # download the dataset and build products.parquet   (available after issue A4)
make index   # build the vector index (run make data first)
make mcp     # start the MCP server                             (available after issue A7)
make demo    # start the app                                    (available after issue A11)
make test    # run the tests
```

Copy `.env.example` to `.env` and fill in your own keys. Never commit `.env`. Make targets are wired up as the issues land; check the `Makefile`. Full setup notes will be in `docs/SETUP.md`.

## Repository map

| Path | Contents |
|---|---|
| `src/voice_aisle_agent/` | All product code: `data/`, `indexing/`, `mcp_server/`, `agent/`, `voice/`, `ui/` |
| `prompts/` | Every prompt, one file each, read by the code at runtime |
| `config/` | Settings such as the product slice |
| `tests/` | Unit, contract, and integration tests (no API keys needed) |
| `eval/` | Evaluation scenarios, retrieval queries, ProofAgent adapter, results |
| `fixtures/` | Small fake data used for development and tests |
| `docs/` | Contracts, decisions, findings, architecture, evaluation write-ups |
| `notebooks/` | Exploration only |

The full target structure, with the issue that creates each file, is in [docs/architecture/repo-structure.md](docs/architecture/repo-structure.md).

## How we work

Work is tracked in GitHub issues and a project board. Every issue names its deliverable paths and acceptance criteria; every change goes through a pull request with one reviewer; documents live in the repo and issues carry progress and links. See [CONTRIBUTING.md](CONTRIBUTING.md). The plan is in [docs/PLAN.md](docs/PLAN.md).

## Data and limitations

- **Corpus:** a 10-sub-category slice (3,765 products) of the Amazon Product Dataset 2020 (PromptCloud sample on Kaggle). The data is not stored in this repo; `make data` downloads it.
- **No ratings, brands, or ingredients in the data.** Those columns are empty in the source. We do not invent them: brand is extracted from titles when possible, and ratings or current prices can only come from live web search with a source link.
- **Recommended age is missing for about 22% of products,** and piece counts are rare, so the age safety checks and price-per-piece comparisons cover a subset.
- **Small catalog.** Retrieval results describe this 3,765-product catalog, not production scale.
- Details and evidence: [docs/EDA_SUMMARY.md](docs/EDA_SUMMARY.md).

## Design decisions

| Decision | Why |
|---|---|
| One installable package under `src/` | Modules import each other without path tricks; tests and the evaluation adapter use the same code |
| Agent reaches retrieval through an MCP client | Demonstrates tool discovery and keeps tools swappable and auditable |
| Prompts live in `prompts/*.md` and are read at runtime | The disclosed prompt is always the prompt that runs |
| JSON Schema contracts plus contract tests | Catches interface drift between modules automatically |
| Outliers are flagged, not deleted | Reversible, and the odd items make good adversarial tests |
| LLM provider is set by environment variables | The assignment requires a swappable model |

## AI assistance

We used Claude and Claude Code for planning, code, and documentation. Every change is reviewed by a teammate. The prompts used by the system are in `prompts/`.

## Data source

Amazon Product Dataset 2020 by PromptCloud and DataStock, published on Kaggle. Check its license before redistributing anything derived from it.

## Team

Teammate1 (data and index), Teammate2 (MCP server), Teammate3 (agent), Teammate4 (voice and UI), Teammate5 (evaluation and docs). Names to be added.
