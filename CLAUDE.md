# CLAUDE.md

Repository: `voice-aisle-agent`.

Guidance for Claude Code (and humans) working here. Keep this file up to date: if a decision changes, update it in the same PR. Working rules for people are in CONTRIBUTING.md. Where files go and how they are named is in docs/CONVENTIONS.md. This file keeps what an AI assistant must not get wrong.

## Project

Agentic voice-to-voice shopping assistant for a university final project.
Flow: Voice -> ASR -> LangGraph agents (Router -> Planner -> Retriever -> Answerer/Critic) -> TTS -> Streamlit UI. Private retrieval and live web search are two tools of one MCP server (`rag.search`, `web.search`). The whole agent is evaluated with ProofAgent. The assignment text is the source of truth for requirements.

## Decisions already made

- Dataset: Kaggle PromptCloud Amazon Product Dataset 2020 (the instructor confirmed it is required). Do not use the 2023 asaniczka dataset as the recommendation corpus.
- Slice: Toys & Games, ten sub-categories, 3,765 rows. Core six: Games & Accessories, Arts & Crafts, Learning & Education, Puzzles, Baby & Toddler Toys, Building Toys. Added four: Stuffed Animals & Plush Toys, Toy Figures & Playsets, Dolls & Accessories, Play Vehicles. The list lives in `config/slice.yaml`, never in code.
- One vector collection built from that slice.
- Keep every row. Add flags `price_outlier` (price > 200 or < 1) and `price_missing`; retrieval excludes flagged rows by default unless the user asks. No keyword-based "not a toy" exclusion.
- `doc_id` for citations is the dataset's `Uniq Id`, never a dataframe row index.
- The data has no rating, no reviews, and empty brand and ingredients columns. Never fabricate them. Use null or "unknown". Brand is extracted from the title (best effort). A rating or current price can only come from `web.search` with a source link.
- Recommended age is inside the Product Specification text with whitespace stripped (`Manufacturerrecommendedage:36months-10years`). Parse it whitespace-insensitively and convert months to years (about 78% of the slice has it). ASIN is extractable from `Product Url` (`/dp/<ASIN>`); the `Asin` column is empty. See docs/EDA_SUMMARY.md and docs/reference/age_parser_reference.py.
- Price column is `Selling Price` (`List Price` is empty).
- Comparison table: price, recommended age, piece count, price per piece, brand, source, citation.
- Safety is rule-based on recommended age and small parts; the data has almost no safety warnings.
- Architecture: one installable package `src/voice_aisle_agent/`; the agent reaches both tools through an MCP client; MCP transport is stdio by default (the agent starts the server as a subprocess), HTTP optional; prompts live in `prompts/*.md` and are read at runtime; JSON Schema contracts in `docs/contracts/` are checked by tests in `tests/contracts/`; one shared `trace` structure feeds the UI step panel and the ProofAgent adapter (`eval/adapter.py`).
- ProofAgent evaluation uses a synchronous multi-turn Harness adapter in `.venv-eval`. It delegates each turn to a persistent shopping-agent worker in the project `.venv`. Reset the conversation between independent scenarios, keep the MCP session alive, and use the dotted MCP tool names in evaluation. See the [A12 integration notes](docs/findings/2026-11-20-proofagent-integration-notes.md) and the [proposed retrieval evidence mapping](https://github.com/lin-jhe-yu/voice-aisle-agent/issues/69).
- Time zone America/Chicago (CST, UTC-6). A `Due:` date means 23:59 Central that day.
- Schedule: feature freeze 2026-11-29 at 23:59, slides finished 2026-11-30, presentation 2026-12-02; gates 2026-11-22 (data, index, contracts, skeletons), 2026-11-27 (text-only end to end), 2026-11-29 (voice end to end, ProofAgent round 1, fixes, freeze). Optional items (reranker, streaming ASR/TTS, `reviews.parquet`, UI polish) are cut or wait until every `must` issue is in review.
- Reuse code from earlier course assignments (secure RAG agent with LangGraph and ProofAgent; offline speech-to-speech) where it fits the contracts.

## Hard rules

1. Everything in this repo is in English: code comments, docstrings, identifiers, log messages, docs, issue and PR text.
2. Never commit secrets, `.env`, raw or processed data, the index, audio, or logs. Read settings from environment variables. Keep `.env.example` current and never print keys.
3. Do not hard-code one LLM provider (`LLM_PROVIDER`, `LLM_MODEL`). Keep tool calling enabled.
4. Never invent data, citations, scores, or tool results.
5. Factual product claims carry a citation: `doc_id` for private data, a URL for live data.
6. Log every tool call (request, response, timestamp, source) and every important prompt.
7. Every prompt lives in `prompts/` with its node and version.
8. Respect `docs/contracts/`. If a contract looks wrong, open a `contract-change` issue instead of editing it silently.
9. Tests must run without API keys, using `fixtures/` and a fake LLM.
10. Pin dependencies as described in CONTRIBUTING.md section 12. Discuss new dependencies in the issue first.
11. Run tests in the project environment in the same command (`. .venv/bin/activate && python -m pytest`) and never commit or push after a failed test run.

## How to work

1. Start from a GitHub issue. Read its `Deliverable:` line and acceptance criteria first. No issue: ask for one.
2. Put outputs at exactly the paths in `Deliverable:`. If you add a file that is in no deliverable list, say so in the PR description.
3. Never push to `main`. Branch `<module>/<code>-<short-name>`; PR with `Closes #<number>`.
4. Ship the write-up (finding, decision, README section) in the same PR as the code. Findings go in `docs/findings/`, decisions in `docs/decisions/`, using the templates in docs/CONVENTIONS.md.
5. Only edit files in your own module unless the issue says otherwise.
6. When your issue is done, follow the pull order in CONTRIBUTING.md.
7. Do not invent features. Put new ideas in an issue labeled `backlog-optional`.
8. When asked to run a task card, follow docs/task-cards/README.md: read-only checks first, show a plan, wait for 'go', never merge, and report in the format the card asks for.

## Commands

`make setup`, `make data`, `make index`, `make demo`, `make test`, `make eval`. Targets are wired up as issues land; check the `Makefile` for what works today.

## Open questions (remove when resolved)

- Search API choice and its terms (caching limits)
- Default LLM, ASR, TTS, and embedding model
