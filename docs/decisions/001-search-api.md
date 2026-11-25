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

Third-party summaries read on 2026-11-20. The primary terms page (https://serper.dev/terms) was read the same day; see Terms.

- Serper pricing and free queries: https://serper.dev/ and https://websearchapi.space/blog/serper-pricing
- Serper terms (commercial use not restricted, one account only), as summarized: https://agentdeals.dev/vendor/serper
- Brave plans and terms (updated 2026-09-01): https://dev.to/cloro/is-the-brave-search-api-free-and-can-i-use-it-with-an-ai-agent-5045 and https://apiserpent.com/blog/free-brave-search-api

## Terms

Read by Matteo on 2026-11-20 from https://serper.dev/terms ("Updated on May 29, 2024"); quotes are verbatim.

| Topic | What the terms say | What we do (B2) |
|---|---|---|
| Caching and storage of results | No clause found. The closest: the Usage License forbids to "Mirror the materials on any other server as-is with no-value-added." | 180 s in-memory cache, which writes nothing to disk. **Stored on disk:** the MCP call log (`$LOG_DIR/mcp_tool_calls.jsonl`, local to the machine that runs the server, git-ignored) keeps every full response (titles, snippets, prices, URLs) for tracing and citations; `web_search_usage.json` keeps query counts only. Results are shown with added value (filtering, comparison), never mirrored |
| Using results to evaluate AI systems | No clause found (no AI, training, evaluation, or benchmarking restriction) | ProofAgent runs may use live results; we still prefer the cache and fixtures to save queries |
| Accounts | Forbidden: "Register more than one account at any point in time." | One account, one key, held by Matteo |
| Limits | Forbidden: "Attempt to circumvent any restrictions or limits placed on your Serper API key or account." No numeric rate limit is stated | Our limiter (20 per minute, 1,500-query budget) only lowers usage |
| Attribution | Data License: do not "Misrepresent the ownership or the source", "Obscure, remove or change any copyright, trademark, or other proprietary notices", or "Falsify or delete any author attributions, legal notices, or other labels of the origin or source of material" | Every live result keeps its URL and `source_domain`. The UI shows the citation URL today; showing the domain next to it is planned, not built; titles and snippets are quoted, not rewritten into our claims |
| Showing results to end users | No explicit permission or ban; the Data License's "will not permit your end users ..." implies end users may see the data under the rules above | Results are shown to the user with links |
| Third-party content | "This content will remain the sole responsibility of those who make it available." | Snippets are presented as quotes from the linked page |
| Intellectual property in results (Data License) | "In some cases, public-domain content accessible to Serper may also be subject to intellectual property rights. If this is the case you may not use it unless you are licensed to do so or are otherwise permitted by law." | We show short snippets with a link to the source and never republish pages; the call log is local and not shared |
| Accuracy of Materials | "The materials appearing on the Serper website and Service could include technical, typographical, or photographic errors." Serper does not warrant that materials on its site or returned via the API are accurate, complete or current; the Disclaimer adds that everything is provided "on an 'as is' basis." | Every result carries `retrieved_at` and its URL; the answer cites the source. Planned, not built: the answerer says "listed at" rather than "costs" (today this is only advice in the MCP README); price and availability are null unless the result states them explicitly |
| Other | "Serper is a business-to-business service and does not provide end-user (consumer) services." Terms may change "at any time without notice." UK law | A university project uses the API as a developer; re-read the terms before the demo |

**Conflicts with the plan: none found, so no change is proposed.** The 180 s cache, the local call log, the allow-list, the single shared key, and evaluation runs on live results all fit the terms. One correction to the third-party summary above: the terms call Serper a business-to-business service; we use it as developers, not as a consumer product.

Not found in the terms: retention limits, a required attribution format, or any rule on redistribution of the API data itself. The privacy policy was not read (the terms do not refer to it for data). The API endpoint and field names are not documented on the public pages we could fetch, so B2 follows Serper's public examples and the first live call checks them.

## Not verified

- ~~The text of Serper's terms.~~ Done 2026-11-20: see the Terms section above (A14).
- Prices and credit rules may have changed since the sources were written.
- Serper fetches Google's result pages, so a change on Google's side can break it. A third party also reports that a US court dismissed Google's copyright claim against a similar service (SerpApi) in July 2026 while related cases continue. This is not legal advice. Keep cached results for the demo as a fallback.

## Consequences

- Swapping the provider later changes only the code behind `web.search`; the schema in `docs/contracts/web_search.schema.json` stays.
- `.env.example` records the choice in a comment at its end; the `SEARCH_API_PROVIDER` and `SEARCH_API_KEY` lines stay empty there, and the code uses `serper` as the default provider.
