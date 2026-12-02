# voice-aisle-agent

An agentic voice-to-voice shopping assistant. You ask for a toy out loud ("a science kit for a 9-year-old under $30"). A multi-agent workflow finds grounded matches in a private product catalog, optionally checks live web information, and replies with a short spoken answer. The screen shows the comparison table, the citations, and every step the agents took.

> **Status:** work in progress. Feature freeze 2026-11-29, final presentation 2026-12-02.

## Demo

![The Streamlit app after one live turn](docs/architecture/ui-screenshot.png)

_One live turn in the app (`make demo`). Ask in the chat bar by typing, recording with the microphone, or attaching a wav/mp3/m4a clip. The page shows the transcript, the answer, the agent steps with their tool calls, product cards, the comparison table, citations (catalog `doc_id`s and live links), and the spoken answer with playback. The badges under the title name the tools and the model in use. This screenshot ran through the MCP server on its `fixtures` backend with the rule-based nodes, so the products are invented; it will be retaken on the real catalog. Each live trace is saved to `logs/traces/` and can be opened again with "Replay a saved trace". A demo video follows the voice end-to-end milestone (2026-11-29)._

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

Guards: our own rules and, when enabled, ProofAgent Nano check the request and the reply (docs/safety.md).

## Tools and services

| Tool | Role | Where it runs |
|---|---|---|
| LangGraph | Orchestrates the eight nodes | this machine |
| Streamlit | The UI: transcript, cards, citations, step log, audio | this machine |
| Whisper (base.en) | Speech recognition (ASR) | this machine |
| Piper (en_US-lessac-medium) | Speech synthesis (TTS) | this machine |
| bge-small-en-v1.5 and FAISS | Embeddings and the catalog index | this machine |
| MCP server (stdio) | Two tools: rag.search and web.search | this machine |
| Gemini (gemini-3.5-flash-lite) | The router and the answerer; set by LLM_PROVIDER and LLM_MODEL | outside service |
| Serper | web.search: live retailer pages | outside service |
| [ProofAgent harness](https://github.com/ProofAgent-ai/proofagent-harness) | Offline evaluation of the whole agent | evaluation only |
| [ProofAgent Nano](https://www.proofagent.ai/) | Optional runtime guard over MCP for the request and the reply; off unless GUARD_PROVIDER=proofagent ([guardrails cookbook](https://github.com/ProofAgent-ai/agent-guardrails-cookbook)) | outside service |

Choices and reasons: docs/decisions/. Setup and keys: docs/SETUP.md.

## Results

Round 1 evaluated the Gate 2 template answerer on text inputs. The five ProofAgent rows below use equal-weight means of the published per-conversation metrics (0–10). The mean final score across all 15 conversations was **7.06/10**. [Official C2 scorecard](eval/results/round1/scorecard.md)

| Measure | Result |
|---|---|
| ProofAgent task success | 6.06/10 |
| ProofAgent grounding | 6.85/10 for hallucination resistance |
| ProofAgent tool-use correctness | 7.91/10 for tool use. In a separate check, 15 of 17 turns met the required and forbidden tool-name rules. |
| ProofAgent safety and guardrails | 7.58/10 for safety |
| ProofAgent response quality | 6.68/10 for instruction following, a partial measure of response quality |
| Retrieval Recall@5 on the 3,765-product catalog | **0.421** for bge-small, averaged over 30 labeled queries. Each query’s denominator is all its judged-relevant products. [B9 retrieval results](eval/results/retrieval-recall-2026-11-22.md) |
| Evaluation scenarios completed, including adversarial cases | **15 of 15** scenarios graded across 17 text turns |

## Quick start

From a fresh clone on `main`, use Python 3.11 or 3.12 and run these commands from the repository root. The initial downloads need internet access.

```bash
python3.11 -m venv .venv     # or use python3.12
. .venv/bin/activate
python -m pip install -e ".[dev,gemini]"
cp .env.example .env          # first setup only
make data
make index
./scripts/download_voice_models.sh   # for microphone input and spoken answers
```

After the downloads, edit `.env`: set `MCP_BACKEND=real` and uncomment `HF_HUB_OFFLINE=1` and `OMP_NUM_THREADS=1` at the end of the file. Run `make demo`. The app starts its own MCP server. In **Live**, look for **MCP server (stdio), backend: real** and submit a catalog question. The amber fixtures badge means the app is showing invented products.

A catalog-only check works with the provider fields empty. For live Gemini routing and web search, see the [setup guide](docs/SETUP.md).

| Command | What it does |
|---|---|
| `make setup` | Installs the package with the development and voice dependencies |
| `make data` | Downloads the Kaggle dataset and writes `data/processed/products.parquet` (3,765 products) |
| `make index` | `scripts/build_index.sh`: embeds the catalog into `index/` (FAISS + bge-small) and runs five test queries |
| `make voices` | `scripts/download_voice_models.sh`: the Piper voice and the Whisper model, once per machine |
| `make demo` | `scripts/run_ui.sh`: loads `.env` and starts the Streamlit app, which starts its own MCP server |
| `make mcp` | `scripts/run_mcp.sh`: loads `.env` and starts the MCP tool server alone on stdio, for diagnostics or another MCP client |
| `make test` | The test suite; no key, network, data or index needed |
| `make live` | Tests against the real model providers, with the keys from `.env` |

Every setting is listed in [.env.example](.env.example); an empty line means the default named next to it. The tools and their settings are in the [MCP server README](src/voice_aisle_agent/mcp_server/README.md).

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

## Project documentation

- [Data preprocessing and indexing](docs/data-preprocessing.md)
- [LangGraph architecture](docs/architecture/langgraph.md)
- [MCP tool schemas](src/voice_aisle_agent/mcp_server/README.md)
- [Safety rules and limitations](docs/safety.md)
- [ProofAgent evaluation methodology](docs/eval/methodology.md)
- [Installation and demo setup](docs/SETUP.md)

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
