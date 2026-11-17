# CLAUDE.md

Repository: `voice-aisle-agent`

Guidance for Claude Code (and humans) working in this repository.
Keep this file up to date: if a decision changes, update it in the same PR.

## Project

Agentic voice-to-voice shopping assistant for a university final project.
Flow: Voice -> ASR (Whisper) -> LangGraph agents (Router -> Planner ->
Retriever -> Answerer/Critic) -> TTS -> Streamlit UI.
Private retrieval over a subset of the Amazon Product Dataset 2020
(Kaggle, PromptCloud sample). Live lookup and private retrieval are exposed
through one MCP server with two tools: `rag.search` and `web.search`.
The agent is evaluated end-to-end with ProofAgent.
The assignment text is the source of truth for requirements.

## Decisions already made

- Data slice: Toys & Games, six sub-categories (Games & Accessories,
  Arts & Crafts, Learning & Education, Puzzles, Baby & Toddler Toys,
  Building Toys), about 2,389 rows.
- `doc_id` for citations is the dataset's `Uniq Id`. Never use a dataframe
  row index.
- The dataset has NO rating column, NO reviews, and empty brand and
  ingredients columns. Never fabricate these values. Use null or "unknown"
  and say so in the response when it matters.
- Brand is extracted from the product name (best effort).
- Comparison table uses: price, recommended age, piece count, price per
  piece, brand, source, citation.
- Safety is rule-based: recommended age and small-parts checks. The data
  contains almost no safety warnings, so do not rely on it for safety.
- Time zone: America/Chicago (CST, UTC-6). All due dates mean 23:59 Central on
  that day.
- Price column is `Selling Price` (`List Price` is entirely empty).
- Schedule: feature freeze on 2026-12-02,
  presentation on 2026-12-09. Gate: text-only end-to-end by 2026-11-29.
- Optional items are saved in the Backlog and must not be started before the
  2026-11-29 gate: reranker, streaming ASR/TTS, `reviews.parquet`, UI polish.
- Reuse code from earlier course assignments (secure RAG agent with LangGraph
  and ProofAgent; offline speech-to-speech) where it fits the contracts.

## Repository layout and ownership

| Path | Owner | Notes |
|---|---|---|
| `data/`, `notebooks/`, `index/` | data | Large files are not committed |
| `mcp_server/` | mcp | `rag.search`, `web.search`, cache, rate limit, logs |
| `agent/` | agent | LangGraph nodes, state, LLM provider layer |
| `voice/`, `ui/` | voice-ui | ASR, TTS, Streamlit |
| `eval/` | eval-docs | ProofAgent scenarios and results |
| `prompts/` | eval-docs | Every prompt, mapped to its node/tool |
| `docs/contracts/`, `fixtures/` | shared | Change only through a `contract-change` issue |

Only edit files in your own module unless the issue says otherwise.

## Hard rules

1. All code comments, docstrings, identifiers, log messages, and notebook
   markdown are in English.
2. Never commit secrets. Use `.env` (git-ignored); keep `.env.example`
   current. Never print keys in logs.
3. Do not hard-code one LLM provider. Provider and model come from
   environment variables (for example `LLM_PROVIDER`, `LLM_MODEL`).
   Keep tool/function calling enabled.
4. Never invent data, citations, scores, or tool results.
5. Factual product claims must carry a citation: `doc_id` for private
   data, a URL for live data.
6. Log every tool call (request, response, timestamp, source) and every
   important prompt.
7. Every prompt lives in `prompts/` with its LangGraph node and version.
8. Respect the contracts in `docs/contracts/`. If you think a contract is
   wrong, open a `contract-change` issue instead of changing it silently.
9. Pin dependencies in `requirements.txt`. Do not add large dependencies
   without discussing it in the issue.
10. Do not commit raw CSV files or vector indexes.

## Workflow

1. Work only from an existing GitHub issue. Read its acceptance criteria
   first. If there is no issue, ask for one.
2. Branch name: `<module>/<issue-number>-<short-name>`.
3. Never push to `main`. Open a PR with `Closes #<issue>` in the body.
4. Keep PRs small and focused on one issue.
5. Before opening a PR, check: acceptance criteria met, tests or a
   reproducible run command included, no secrets, comments in English,
   contracts respected, docs updated.
6. Review rule: each PR gets one reviewer. The reviewer checks contract
   compliance, secrets, that it runs, and English comments. Reply within
   24 hours.

## When you finish your issue

Pull the next work in this order:
1. Review other people's open PRs.
2. Unblock issues labeled `blocked` if you can help.
3. Take the highest-priority issue in `Ready` (any module; critical path first).
4. Do stretch tasks for your own module.
5. Add tests, docs, and prompt disclosure.

Do not invent new features. Put new ideas in the Backlog as issues.

## Commands

TBD. Fill in when the environment is set up: install, build index,
run MCP server, run the agent, run the UI, run tests, run ProofAgent.

## Open questions (remove when resolved)

- Search API choice and its terms (caching limits)
- ProofAgent integration method
- LLM, ASR, TTS defaults
