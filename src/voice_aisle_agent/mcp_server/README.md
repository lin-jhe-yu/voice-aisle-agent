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
| `MCP_BACKEND` | `fixtures` | Which backends answer: `fixtures` today; B1 and B2 add the real ones |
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

Written in issue B1.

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
| `__main__.py` | `python -m voice_aisle_agent.mcp_server` |

SDK: `mcp==2.3.0` (released 2026-10-02). In the 2.x SDK, `FastMCP` became `MCPServer`. We use the low-level `Server` so that the advertised schemas are exactly the contracts and not schemas generated from Python type hints.
