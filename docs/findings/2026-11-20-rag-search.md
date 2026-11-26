# rag.search on the real index: six test queries
Issue: [B1]   Owner: Teammate2   Date: 2026-11-20   Status: final

## Question
Does `rag.search`, called through the MCP server over stdio, return schema-valid results with `doc_id`s on the real slice, and do the price, age, and sub-category filters hold?

## Method
`make data` (3,765 products; built on 2026-11-20 from the A4 branch of #38, which is now merged into main with the same output), then `OMP_NUM_THREADS=1 make index` (A6, `BAAI/bge-small-en-v1.5`), then `McpToolClient(env={"MCP_BACKEND": "real"})` and six `rag.search` calls. The server validates every response against `rag_search.schema.json` before returning it, so each returned response is schema-valid. Machine: MacBook Air M4, 16 GB, CPU only.

## Result
Server start-up (model load) 4.7 s; first query 161 ms; later queries 8 to 10 ms.

| Query | Filters | Top result (score, price, min age) | Filters held? |
|---|---|---|---|
| jigsaw puzzle 1000 pieces for adults | none | White Mountain Gamepieces 1000-Piece Jigsaw (0.916, $15.99, 12) | n/a; 5 of 5 are 1000-piece puzzles |
| science kit for a 9 year old | max_price 30, child_age 9 | Hey! Play! Kids Science Kit (0.892, $8.99, 6) | yes: all at most $30 and age at most 9 |
| plush stuffed animal for a toddler | child_age 2 | Wild Republic Unicorn Plush (0.894, $8.04, 0) | yes: all age 0 |
| family board game under 20 dollars | max_price 20 | Lowdown Roll & Write Family Dice Game (0.864, $6.99, 7) | yes |
| LEGO fire truck | none | LEGO Hidden Side El Fuego's Stunt Truck (0.873, $31.99, 8) | n/a; the catalog has no LEGO fire truck |
| art supplies for kids | 10 to 25 USD, Arts & Crafts | Alex Desk to Go Kids Art Supplies (0.884, $12.39, 3) | yes: all in range and Arts & Crafts |

Observations:
- Scores are compressed (0.85 to 0.92 for every top-5, including the query with no true match). The answerer and critic must not treat a score as evidence of relevance; a "missing product" check needs the title, not the score. Good B12 scenario: "LEGO fire truck".
- The phrase "under 20 dollars" stays in the query text; the price limit only applies because the router (B3) turns it into `max_price`. If the router misses it, retrieval does not enforce the budget.
- Data points for Diana (A5), not changed here: one 1000-piece puzzle has `min_age_years` 1.0; several plush toys have 0.0 ("0 months and up" in the source). Both are values the source states, not parser errors to fix in rag.search.
- On macOS, `make index` without `OMP_NUM_THREADS=1` segfaults (exit code 139) when embedding starts, and so did the MCP server on its first query: faiss, torch, and scikit-learn each bundle `libomp`. The server now sets `OMP_NUM_THREADS=1` by default. Reported on #59 for the index build.

## Decision or next step
B1 done as specified. Follow-ups: the B9 recall set measures quality; B12 gets the missing-product case.
