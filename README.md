# voice-aisle-agent

Agentic voice-to-voice product discovery assistant for a university final project. Speech is transcribed (ASR), routed through a LangGraph multi-agent workflow (Router, Planner, Retriever, Answerer/Critic) that calls an MCP tool server (`rag.search` over a private Amazon Toys & Games slice, and `web.search` for live data), then answered with citations and spoken back (TTS) in a Streamlit UI. The agent is evaluated end-to-end with ProofAgent.

## Repo layout

| Path | Purpose |
|---|---|
| `data/`, `notebooks/`, `index/` | Data processing and vector index (large files not committed) |
| `mcp_server/` | MCP server: `rag.search`, `web.search` |
| `agent/` | LangGraph nodes, state, LLM provider layer |
| `voice/`, `ui/` | ASR, TTS, Streamlit UI |
| `eval/` | ProofAgent scenarios and results |
| `prompts/` | Every prompt, mapped to its node/tool |
| `docs/` | Plan, rules, issue drafts, contracts (`docs/contracts/`) |
| `fixtures/`, `tests/` | Sample data and tests |

## Setup

TBD.

## How to run

TBD.

## Team rules

See [docs/PROJECT_PLAN_AND_RULES.md](docs/PROJECT_PLAN_AND_RULES.md) and [CLAUDE.md](CLAUDE.md).

## AI-use disclosure

The team uses Claude and Claude Code for development. AI assistance is disclosed as the course requires, and important prompts are kept in `prompts/` and the project docs.
