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
| `MCP_BACKEND` | `fixtures` | `fixtures` (invented products, no data or key) or `real` (`rag.search` on the index; `web.search` on the search API once B2 lands) |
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

1. The filters (`tools/rag_filters.py`) run on the products table and give the allowed `doc_id`s.
2. The FAISS index from A6 (`IndexFlatIP`, `BAAI/bge-small-en-v1.5`, normalized vectors, BGE query prefix) ranks only those `doc_id`s. Because the filter is applied before the ranking, a filter never empties a `top_k` that had matches lower down.
3. `score = (cosine + 1) / 2`. Scores are for ordering, not a relevance threshold: top results sit between 0.84 and 0.92 even when the catalog has no true match (for example "LEGO fire truck").
4. Each result carries the product record from `products.parquet`, restricted to the contract fields, with real nulls. Brand, age, price, and piece count are never filled in, and `rating` and `ingredients` are always null.

**Safety checks at start-up:** the products file must exist (`make data`), and the index manifest's SHA-256 of the products file must match (otherwise run `make index`). Every indexed `doc_id` must exist in the table.

**Settings:** `DATA_DIR` (products at `$DATA_DIR/processed/products.parquet`, or `RAG_PRODUCTS_PATH`), `INDEX_DIR`, `EMBEDDING_MODEL` (must equal the model in the index manifest).

**Measured on the real slice** (3,765 products, MacBook M4, 2026-11-20; see `docs/findings/2026-11-20-rag-search.md`): about 4.7 s server start (model load), about 160 ms for the first query, about 9 ms for later ones. All 6 test queries returned 5 schema-valid results with `doc_id`s, and every filter held.

**macOS note:** faiss and torch each bundle an OpenMP runtime. Two runtimes in one process segfault on the first multi-threaded call (exit code 139; the client sees "Connection closed"). The server therefore sets `OMP_NUM_THREADS=1` unless you set it yourself.

## `web.search`

Written in issue B2 (search API terms, cache TTL, rate limit, domain allow-list).

## Files

| File | Purpose |
|---|---|
| `server.py` | MCP server (low-level SDK `Server`), discovery, validation, logging, backend selection |
| `client.py` | `McpToolClient`: synchronous stdio client for the agent; `llm_tool_specs()` |
| `contracts.py` | Loads and bundles the tool schemas from `docs/contracts/`; validation helpers |
| `calllog.py` | The JSONL call log |
| `tools/fixture_backends.py` | Fixture backends for both tools (tests, offline development) |
| `tools/rag_search.py` | Real `rag.search`: filters plus FAISS ranking (B1) |
| `tools/rag_filters.py` | The metadata filters, shared by both `rag.search` backends |
| `__main__.py` | `python -m voice_aisle_agent.mcp_server` |

SDK: `mcp==2.3.0` (released 2026-10-02). In the 2.x SDK, `FastMCP` became `MCPServer`. We use the low-level `Server` so that the advertised schemas are exactly the contracts and not schemas generated from Python type hints.
