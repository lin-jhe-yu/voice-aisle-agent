# MCP server: `rag.search` and `web.search`
Issue: [A7]   Owner: Teammate2 (Matteo)   Date: 2026-11-20   Status: draft (B1 and B2 add the tool sections, D2 finalizes)

One MCP server exposes the two tools of the assistant. The agent never calls a vector store or a search API directly: it starts this server as a subprocess and talks to it over stdio through `McpToolClient`.

| Tool | Alias for LLM function calling | What it returns | Citation |
|---|---|---|---|
| `rag.search` | `rag_search` | products from the private Amazon 2020 Toys & Games catalog | `doc_id` (the dataset's `Uniq Id`) |
| `web.search` | `web_search` | live results from allow-listed retail domains | `url` |

## Run it

```bash
source .venv/bin/activate
pip install -e ".[dev]"
make mcp                                   # = python -m voice_aisle_agent.mcp_server (stdio)
MCP_BACKEND=fixtures make mcp              # invented products from fixtures/, no data, index, or key
```

Started by hand, the server waits for an MCP client on stdin. Normally you do not start it yourself; the client does:

```python
from voice_aisle_agent.mcp_server.client import McpToolClient

with McpToolClient() as tools:                        # spawns the server over stdio
    tools.list_tools()                                # discovery: names, aliases, input and output schemas
    tools.rag_search({"query": "puzzle for a 6 year old", "filters": {"max_price": 20, "child_age_years": 6}})
    tools.web_search({"query": "Ravensburger 300 piece puzzle price"})
```

`rag_search` and `web_search` have the signature `request dict -> response dict` that the graph's `Deps` expect (A8). A tool error comes back as `McpToolError`. Any MCP client works as well, for example the MCP Inspector: `npx @modelcontextprotocol/inspector .venv/bin/python -m voice_aisle_agent.mcp_server`.

| Setting | Default | Meaning |
|---|---|---|
| `MCP_BACKEND` | `fixtures` | `fixtures` (invented products, no data or key) or `real` (`rag.search` on the index, `web.search` on Serper) |
| `MCP_TRANSPORT` | `stdio` | Only stdio is implemented (decided in PLAN.md; HTTP is optional) |
| `LOG_DIR` | `logs` | Where `mcp_tool_calls.jsonl` is written |
| `CONTRACTS_DIR` | `docs/contracts` | Where the tool schemas are read from |
| `MCP_LOG_LEVEL` | `INFO` | Level of the server's stderr log |

The client forwards only the variables the server needs (`MCP_*`, `SEARCH_*`, `WEB_SEARCH_*`, `RAG_*`, `HF_*`, `LOG_DIR`, `DATA_DIR`, `INDEX_DIR`, `EMBEDDING_MODEL`, `CONTRACTS_DIR`) and puts the package's `src/` on `PYTHONPATH`, so the subprocess starts even when Python 3.13 skips an editable install whose `.pth` file macOS flagged hidden. LLM keys never reach the tool process.

## Discovery and schemas

`tools/list` returns both tools with:

- `inputSchema`: the `request` definition of `docs/contracts/<tool>.schema.json`
- `outputSchema`: the `response` definition of the same file. For `rag.search` the product contract (`product.schema.json`) is inlined under `$defs/product`, because clients cannot resolve our `https://voice-aisle-agent.example/...` ids
- `annotations`: read-only, not destructive, idempotent; `web.search` is open-world
- `_meta["voice-aisle-agent/alias"]`: the dot-free alias

The schemas are read from the contracts at start-up, never copied by hand (`contracts.py`). A contract change reaches discovery without a code change, and `tests/integration/test_mcp_discovery.py` checks that the advertised schemas equal the contracts.

### Tool names with dots

MCP allows dots in tool names, so the server uses the names from the assignment. Some LLM function-calling APIs only accept `[a-zA-Z0-9_-]` in function names (OpenAI's documented pattern), so `McpToolClient.llm_tool_specs()` gives the model `rag_search` and `web_search`, and both the client and the server map an alias back to the dotted name. The trace keeps the dotted names (agent_state.md, rule 5). Not verified live in this repo: whether Gemini (the default LLM, decision 002) accepts dotted names. The aliases make that question irrelevant.

## What every call goes through

1. The request is validated against the contract. An invalid request (for example `top_k: 99`) is returned as an MCP error result (`isError: true`) with the reason, and the backend is not called.
2. The backend runs in a worker thread.
3. The response is validated against the contract. A backend that breaks the contract produces an error result, not bad data.
4. The call is logged (below), whether it succeeded or failed.

## Logging

Every call appends one JSON line to `$LOG_DIR/mcp_tool_calls.jsonl` (git-ignored):

```json
{"call_id": "4808f137…", "timestamp": "2026-11-20T20:04:46.069Z", "tool": "web.search",
 "request": {"query": "…"}, "status": "ok", "source": "fixtures", "latency_ms": 2,
 "response": {…}, "error": null, "source_urls": ["https://…"]}
```

`status` is one of `ok`, `invalid_request`, `invalid_response`, `error`. `source` names the backend that answered. Operational messages go to stderr; stdout is reserved for the protocol.

## `rag.search`

Issue [B1]. Backend: `tools/rag_search.py` (`RagSearch`), used when `MCP_BACKEND=real`.

**Input** (`rag_search.schema.json#/$defs/request`):

| Field | Type | Default | Meaning |
|---|---|---|---|
| `query` | string, required | | Natural-language need, for example "science kit for a 9 year old" |
| `top_k` | integer 1 to 20 | 5 | Number of results |
| `filters.max_price`, `filters.min_price` | number | none | USD; a price filter drops products without a price |
| `filters.child_age_years` | number | none | Keeps products whose `min_age_years` is at most this age |
| `filters.exclude_unknown_age` | boolean | false | Drops products whose age is unknown (by default they stay, and the age guardrail B7 decides) |
| `filters.sub_categories` | list of the 10 slice names | all | Restricts to these sub-categories |
| `filters.include_flagged` | boolean | false | Includes `price_outlier` (price above 200 or below 1) and `price_missing` products |

**Output** (`#/$defs/response`): `request_id`, `results[]` (`doc_id`, `score` in [0, 1], `product` as in `product.schema.json`), `applied_filters` (the filters with defaults filled in), `count`, `latency_ms`.

**How it searches (hybrid: metadata filters plus vectors)**

1. The shared metadata filters (`data/filters.py`, from B8) run on the products table and give the allowed `doc_id`s.
2. The FAISS index from A6 (`IndexFlatIP`, `BAAI/bge-small-en-v1.5`, normalized vectors, BGE query prefix) ranks only those `doc_id`s. Because the filter is applied before the ranking, a filter never empties a `top_k` that had matches lower down.
3. `score = (cosine + 1) / 2`. Scores are for ordering, not a relevance threshold: top results sit between 0.84 and 0.92 even when the catalog has no true match (for example "LEGO fire truck").
4. Each result carries the product record from `products.parquet`, restricted to the contract fields, with real nulls. Brand, age, price, and piece count are never filled in, and `rating` and `ingredients` are always null.

**Safety checks at start-up:** the products file must exist (`make data`), and `VectorIndex.load` checks that the index manifest's SHA-256 and doc_id order match the products file (otherwise run `make index`). Every indexed `doc_id` must exist in the table.

**Settings:** `DATA_DIR` (products at `$DATA_DIR/processed/products.parquet`, or `RAG_PRODUCTS_PATH`), `INDEX_DIR`, `EMBEDDING_MODEL` (must equal the model in the index manifest).

**Measured on the real slice** (3,765 products, MacBook M4, 2026-11-20; see `docs/findings/2026-11-20-rag-search.md`): about 4.7 s server start (model load), about 160 ms for the first query, about 9 ms for later ones. All 6 test queries returned 5 schema-valid results with `doc_id`s, and every filter held.

**macOS note:** faiss and torch each bundle an OpenMP runtime. Two runtimes in one process segfault on the first multi-threaded call (exit code 139; the client sees "Connection closed"). The server therefore sets `OMP_NUM_THREADS=1` unless you set it yourself.

## `web.search`

Issue [B2]. Backend: `tools/web_search.py` (`WebSearch`), used when `MCP_BACKEND=real`. Provider: Serper (Google results as JSON), chosen in `docs/decisions/001-search-api.md`.

**Input** (`web_search.schema.json#/$defs/request`): `query` (required), `max_results` 1 to 10 (default 5), `domains` (optional list; it can only narrow the allow-list, never widen it).

**Output** (`#/$defs/response`): `request_id`, `provider` (`serper`), `cached`, `results[]` with `title`, `url`, `snippet`, `price` (USD or null), `availability` (`in_stock`, `out_of_stock`, `unknown`), `source_domain`, `retrieved_at`, and `latency_ms`.

**One call, step by step**

1. Effective domains: the allow-list, or the requested `domains` that are on it. If none of the requested domains is allowed, the result is empty and no query is spent.
2. Cache: the same query (case and whitespace normalized) and domains within **180 s** returns `cached: true` with the original `retrieved_at`, so the age of the data stays visible.
3. Limits: the query budget and the rate limit are checked (below). Cache hits use neither.
4. One Serper request: `POST https://google.serper.dev/search` with the key in the `X-API-KEY` header and body `{"q", "num": 10, "gl": "us", "hl": "en"}`. Up to 10 results cost one query, so we fetch 10, filter, then trim to `max_results`. When the caller named domains, `(site:a OR site:b)` is appended so the paid query is not spent on pages the filter would drop.
5. Normalize and filter: hits without an http(s) link are dropped, then every hit outside the allow-list.

**Price and availability are never guessed.** `price` is a USD amount the result itself states: Serper's `price` field, an `attributes.Price`, or a `$12.99` in the snippet, but only when the snippet has exactly one dollar amount and the words around it do not make it something else ("was $49.99", "free shipping over $35", "free standard shipping with $35 orders", "from $19", "save $5", "$5 off"); otherwise null. Other currencies and numbers without a `$` give null. `availability` is `out_of_stock` or `in_stock` only on explicit wording, negations first ("out of stock", "not in stock", "currently not in stock at this store", "no longer available", "sold out", "unavailable"; then "in stock", "available now", "ships today"; "add to cart" is not counted); otherwise `unknown`. Snippets are short, so expect many nulls. The answerer should cite the URL and say "listed at" rather than "costs".

**Domain allow-list** (default; override with `WEB_SEARCH_ALLOWED_DOMAINS`, comma-separated; subdomains match): amazon.com, walmart.com, target.com, kohls.com, macys.com, bestbuy.com, barnesandnoble.com, costco.com, samsclub.com, kmart.com, zulily.com, lego.com, hasbro.com, mattel.com, shop.mattel.com, melissaanddoug.com, fatbraintoys.com, learningresources.com, crayola.com, ravensburger.us. These are large US retailers and toy makers. Blogs, forums, and review farms never become sources.

**Rate limit and budget** (`ratelimit.py`)

| Limit | Default | Setting | When exceeded |
|---|---|---|---|
| Token bucket | 20 upstream calls per minute, bursts up to 20 | `WEB_SEARCH_RATE_PER_MIN` | Error result "rate limit reached; retry in N s" (the server never blocks a voice turn) |
| Query budget | 1,500 queries (decision 001: stop and decide if 1,500 of the 2,500 free queries are used before 2026-11-27) | `WEB_SEARCH_MAX_QUERIES` | Error result "query budget used up"; the agent answers from private data |

The budget counter is persistent: `$LOG_DIR/web_search_usage.json` (`total` and `by_date`). It counts this machine only. Only the key holder runs live searches (decision 001), so it is the team's count.

**Errors** (each is an MCP error result with the reason, logged with status `error`): no `SEARCH_API_KEY`, rate limit or budget reached, Serper HTTP error (only the status code is reported, never the response body), timeout (`WEB_SEARCH_TIMEOUT_S`, default 10 s).

**Logging**: the shared call log records each call with request, response (including `cached`), timestamp, latency, `source: serper`, and `source_urls`. The key travels only in the request header. It is never logged, returned, or put in a URL, and a test checks that.

**Settings:** `SEARCH_API_KEY` (required for live search), `SEARCH_API_PROVIDER` (`serper`, the only one implemented), `WEB_SEARCH_ENDPOINT` (`search` default, or `shopping`), `WEB_SEARCH_CACHE_TTL_S` (180), `WEB_SEARCH_RATE_PER_MIN` (20), `WEB_SEARCH_MAX_QUERIES` (1500), `WEB_SEARCH_TIMEOUT_S` (10), `WEB_SEARCH_ALLOWED_DOMAINS`.

**API terms** (Serper Terms, "Updated on May 29, 2024", read 2026-11-20; the full notes are in decision 001):

- One account only ("Register more than one account at any point in time" is prohibited). One shared key, held by one person.
- Do not circumvent the key's limits: our limiter only lowers usage.
- Data License: do not misrepresent the source of the data, and do not remove attributions or source labels. We always return and display the source URL and domain, and never rewrite titles into our own claims.
- No clause on caching or on using results to evaluate AI systems was found. We still keep the cache short (180 s, in memory only), as decision 001 decided. The cache writes nothing to disk, but the MCP call log (`$LOG_DIR/mcp_tool_calls.jsonl`, local and git-ignored) keeps each full response, as decision 001 records.
- Third-party content in results stays the responsibility of its owners. We show snippets as quotes with links, not as our facts.

**Verified live on 2026-11-20** (one query, "Melissa & Doug wooden jigsaw puzzle price"): Serper's `/search` returns `organic[]` with `title`, `link`, `snippet`, `position`, `date`, `displayedLink`, `rating`, `ratingCount`, matching the normalizer. 9 hits came back and 6 were kept after the allow-list (melissaanddoug.com, amazon.com, target.com; ebay.com, dollargeneral.com, and schoolspecialty.com were dropped). 3 of the 6 had a USD price stated in the snippet, and the repeat call was served from the cache. Serper also returns `rating`/`ratingCount` per hit; the contract has no field for them, so they are not passed on (a possible contract change if the answerer needs live ratings).

## Files

| File | Purpose |
|---|---|
| `server.py` | MCP server (low-level SDK `Server`), discovery, validation, logging, backend selection |
| `client.py` | `McpToolClient`: synchronous stdio client for the agent; `llm_tool_specs()` |
| `contracts.py` | Loads and bundles the tool schemas from `docs/contracts/`; validation helpers |
| `calllog.py` | The JSONL call log |
| `tools/fixture_backends.py` | Fixture backends for both tools (tests, offline development) |
| `tools/rag_search.py` | Real `rag.search`: filters plus FAISS ranking (B1) |
| `tools/web_search.py` | Real `web.search` on Serper: allow-list, normalization (B2) |
| `cache.py` | In-memory TTL cache (180 s) for `web.search` |
| `ratelimit.py` | Token bucket and persistent query budget for `web.search` |
| `__main__.py` | `python -m voice_aisle_agent.mcp_server` |

SDK: `mcp==2.3.0` (released 2026-10-02). In the 2.x SDK, `FastMCP` became `MCPServer`. We use the low-level `Server` so that the advertised schemas are exactly the contracts and not schemas generated from Python type hints.
