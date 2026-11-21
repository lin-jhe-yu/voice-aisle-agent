# 001 - Search API for web.search
Issue: [A14]   Owner: Lawrence   Date: 2026-11-20   Status: proposed (accepted when this pull request merges; Matteo, who builds B2, confirms)

## Context

`web.search` gives the agent current prices and availability. The assignment asks for a legitimate search API, cache entries that live about 60 to 300 seconds, source URLs, rate limiting, and request logs, and it asks us to respect the API's terms. Our ProofAgent evaluation feeds live search results to the agent and scores what it does with them, so the terms must allow that.

## Options considered

| Option | Free allowance | Caching | Using results to evaluate an AI system |
|---|---|---|---|
| **Serper** (Google results as JSON) | 2,500 queries once at signup, no card; then prepaid packs from $50 for 50,000, credits expire after 6 months | sources advise caching; no ban found | no restriction found |
| Brave Search API | no free plan since February 2026; $5 of credit a month (about 1,000 searches) inside a paid plan, card required | terms forbid storing or caching results beyond transient storage the app needs | terms forbid using results to evaluate, train, fine-tune, or benchmark AI models or services |
| Others (Tavily, Exa, SerpApi, and so on) | not evaluated | not evaluated | not evaluated |

## Decision

1. **Use Serper.** Brave's terms collide with two things we must do: keep a short-lived cache, and evaluate an agent that reads search results.
2. **One account, one key** (`SEARCH_API_KEY`), held by Matteo and used only through the MCP server. Never put it in the repository, an issue, or a chat. Do not create several accounts to multiply the free queries (a summary of Serper's terms says that is not allowed).
3. Cache entries live **180 seconds**. B2 sets the client rate limit and keeps a counter of queries used in the MCP log.
4. Only results from an allow-list of domains are shown as sources. B2 defines it; start with large retailers.
5. Budget (an estimate, not a measurement): development up to 500 queries, evaluation about 100 plus reruns, demo and rehearsals up to 200. If more than 1,500 of the 2,500 are used before the 2026-11-27 gate, stop and decide between a $50 pack and relying on the cache.

## Evidence

Third-party summaries read on 2026-11-20; the primary terms pages were not read.

- Serper pricing and free queries: https://serper.dev/ and https://websearchapi.space/blog/serper-pricing
- Serper terms (commercial use not restricted, one account only), as summarized: https://agentdeals.dev/vendor/serper
- Brave plans and terms (updated 2026-09-01): https://dev.to/cloro/is-the-brave-search-api-free-and-can-i-use-it-with-an-ai-agent-5045 and https://apiserpent.com/blog/free-brave-search-api

## Not verified

- The text of Serper's terms. **Matteo reads https://serper.dev/terms and writes the clauses on caching, storage, and use of results for evaluation into a "Terms" section of this file.** Issue A14 stays open until he has.
- Prices and credit rules may have changed since the sources were written.
- Serper fetches Google's result pages, so a change on Google's side can break it. A third party also reports that a US court dismissed Google's copyright claim against a similar service (SerpApi) in July 2026 while related cases continue. This is not legal advice. Keep cached results for the demo as a fallback.

## Consequences

- Swapping the provider later changes only the code behind `web.search`; the schema in `docs/contracts/web_search.schema.json` stays.
- `.env.example` records the choice in a comment at its end; the `SEARCH_API_PROVIDER` and `SEARCH_API_KEY` lines stay empty there, and the code uses `serper` as the default provider.
