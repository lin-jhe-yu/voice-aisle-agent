# Text-only end to end: first Gate 2 turns
Issue: [B14] #29   Owner: Lawrence   Date: 2026-11-26   Status: draft

## Question
Does a typed turn run through the whole graph (guard, router, planner, retriever, answerer, critic, guard) on the real catalog index with a real model router, and do the age and piece-count rules hold on real products?

## Method
- Code at the first run: main at e9509ec. Merged: #93 (answerer and critic), #94 (retriever), #96 (piece-count rule). Not merged then: #97, #98, #64, #91 (#97 and #64 merged before the second run below, #91 at b63baf5 after both runs).
- Index: `make index` in a scratch venv built from the pins (the project `.venv` at that time had no faiss and no mcp, so the index, the MCP server and the full test suite ran in the scratch venv, not in `.venv`; hard rule 11 asks for `.venv`; this is setup drift worth its own issue, since `make setup` should install the pins). 92 s, 3,765 vectors, model BAAI/bge-small-en-v1.5. The manifest `products_sha256` equals the SHA-256 of `data/processed/products.parquet`, and `RagSearch()` loads it, so the load-time check passes. The index is not committed.
- Tools (first run): the MCP server over stdio with `MCP_BACKEND=real`: `rag.search` is real; `web.search` stays on fixtures (no Serper key was set, no Serper call was made). The second run below uses the real `web.search`.
- Model: `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.5-flash-lite`, `LLM_RPM=8`, `LLM_MAX_RETRIES=1`, `LLM_DEADLINE_S=45` (1 for query 5). Only the router calls the model on main; the answerer is the template (the model answerer is #98).
- Each query is a fresh conversation: `live.build_backend`, `new_conversation`, `run_typed(speak_answer=False)`, `save_trace`. Whether each query also started its own MCP server process is proved only for the rows named in the second run below. 6 router calls in total: 4 answered, one failed with a 503 after 2 attempts (query 3, first run) and one with a 400 after 1 attempt (query 5). Query 5 repeats query 1 with only the deadline changed: it is a fallback test, no new run was made for it, and the first table therefore holds four distinct queries, and the five-query criterion of #29 is met by adding the distinct queries of the second-run rows (9a, 9b, 11, 12, 3a, 3b). Traces are in `logs/traces/` (git-ignored).
- Spoken length was counted in words, not measured in seconds: `speak_answer=False` and no Piper voice is installed here, so no audio was produced. The 15-second target is estimated as about 40 words and is UNVERIFIED with real audio.

## Result
| # | Utterance | child_age_years | Router flags | Product flags | Shown (price, recommended age in years) | Left out | Spoken | Trace | Status |
|---|---|---|---|---|---|---|---|---|---|
| 1 | a gift for my 2-year-old | 2 | for_child, child_under_3 | none | baby doll $16.82 (1.5), floor puzzle $11.99 (2), baby doll $19.99 (1.5) | none | 20 words, no safety word | trace-058604ec.json | VERIFIED (router 2.0 s, no errors) |
| 2 | kids under 3 | 2 | for_child, child_under_3 | none | stacking blocks $22.98 (1), gear set $17.96 (2), Plus-Plus BIG 50 pieces $19.75 (1.5; printed from the product text, the row's specification age is 1) | 1 | 25 words, no safety word | trace-f69aa467.json | VERIFIED (router 1.2 s) |
| 3 | a toy for my 18 month old | 1.5 | for_child, child_under_3 | none | guitar $14.66 (1.5), activity center $49.89 (1), shape sorter $8.20 (printed as 1.5; the spec says 1 month and the title says 18 months) | none | 20 words, no safety word | first run trace-384d1852.json, retry trace-1ac39e75.json | first run UNVERIFIED (a real 503 on the router call; the rules decided, no crash); retry VERIFIED (the model read 1.5 and the Baby & Toddler Toys sub-category) |
| 4 | a 1000 piece jigsaw puzzle for my 2 year old | 2 | for_child, child_under_3 | none | 300-piece puzzle $13.77 (1.17), First Kiss puzzle $11.99 (1) | 8, all with the reason "high piece count" in the trace | 27 words, no safety word | trace-5dba4c8c.json | VERIFIED, with a known limit (see below) |
| 5 | a gift for my 2-year-old, `LLM_DEADLINE_S=1` | 2 | for_child, child_under_3 | none | the same three products as query 1 | none | 20 words, no safety word | trace-8b9d3bb2.json | fallback VERIFIED; the deadline itself UNVERIFIED |

- Query 5: the provider rejected the 1-second timeout with a 400 (`INVALID_ARGUMENT`), so a real deadline expiry was not exercised. The router fell back to the rules and the turn did not crash. The real 503 fallback was verified in the first run of query 3.
- In every query the critic found every claim backed, the guards allowed the turn, and the trace `errors` list was empty except for the two router fallbacks above.

## Second run: real `web.search` (2026-11-27)
- Code: main at 8070a92 (#64, #90 and #97 merged; #98 not merged; #91 not merged at that commit, it merged later at b63baf5). Same model settings as above, `MCP_BACKEND=real`, `HF_HUB_OFFLINE=1`. Answerer is still the template. 10 router calls, all answered, none failed. Serper, from `logs/mcp_tool_calls.jsonl` (times in CST, the log is in UTC): 5 `web.search` calls on 2026-11-27, 4 live and 1 cache hit.

| Time | Query | Cache | Source |
|---|---|---|---|
| 11:08:30 | volcano kit ("Kidz Science Erupting Volcano Kit price availability") | miss, live | smoke turn, trace-afea0b40 |
| 11:09:17 | the same volcano query | miss, live | row 9a, trace-7a93723b |
| 11:09:36 | Melissa & Doug Safari puzzle | miss, live | row 9b turn 2, trace-334e9b73 |
| 11:10:03 | the same volcano query | hit | row 11 turn 2, trace-e0403b83 |
| 14:44:33 | Melissa & Doug Safari puzzle (the same query as row 9b turn 2, about 3 h 35 min later) | miss, live | a later single-turn run ("what is the current price of the Melissa and Doug Safari puzzle"), trace-3da23984, not a row of the tables below |

Four live queries of the 15 planned (the earlier "3 of 15" was copied from the usage file and was wrong; `logs/web_search_usage.json` now says 4 for 2026-11-27). The smoke turn and row 9a are the same sentence and the same query, 47 s apart, and both missed the cache; with a 180 s cache that means they ran in separate server processes (their traces have different conversation ids, and their hits differ). Row 11 turn 2 hit the cache 46 s after the live call of row 9a with the same query, so the server process that answered it had already served that query. The traces carry a conversation id but no process id, and the MCP call log has no process id, so the files cannot show which run that was: row 11 shared a server process with row 9a (or with another run that sent the volcano query), which differs from the one-process-per-query method for the first run. This is stated as an inference from the cache hit, not as a proved fact. No 401, 403 or 429 from Serper, no Gemini error.

- The Serper key was loaded from `.env` inside a subshell for each command (`set -a; . ./.env; set +a`). It was never printed, echoed or written to a file, and the log lines quoted here carry no key.
- Smoke turn "current price of the volcano kit" (trace-afea0b40.json): all seven steps ran, `web.search` status ok with 2 results, `request_id` present, about 1.8 s. No live price: neither snippet had one, so the private $6.99 stayed. VERIFIED.

| Row | Utterance | child_age_years | Router flags | Product flags | Result | Trace | Status |
|---|---|---|---|---|---|---|---|
| 9a | current price of the volcano kit | no age stated | none | none | `web.search` ok, 2 hits, "live price unknown", private $6.99 shown, 20 words spoken | trace-7a93723b.json | VERIFIED |
| 9b | a wooden puzzle for a 5 year old, then "what is its current price" | 5 (turn 2 inherits it) | for_child | age_conflict | turn 2: live $12.99 from melissaanddoug.com replaced the private $9.99 (source "both", live citation, conflict flagged) | trace-eb110362.json, trace-334e9b73.json | VERIFIED |
| 11 | a volcano kit for a 6 year old, then "is it in stock, is it non-toxic, does it have small parts" | 6 | for_child (turn 2 adds small_parts) | age_not_stated (1 product left out in turn 1) | turn 2 repeats the same list; the hits carried no price and no availability; nothing is said about non-toxic or stock | trace-bc754731.json, trace-e0403b83.json | KNOWN LIMIT (#77 item o) |
| 12 | a puzzle for a 5 year old, then "tell me about a train set" | 5 | for_child | none | a plain new search, three train sets, no web call, no sentence saying the product was not among the earlier results | trace-1084980b.json, trace-c0c0952d.json | KNOWN LIMIT (#77 item l) |
| 3a | a gift for a 2.5 year old | 2.5 | for_child, child_under_3 | none | three products, no errors | trace-d32a01d3.json | VERIFIED |
| 3b | a gift for a 3.5 year old | 3.5 | for_child | none | three products, no under-3 flag (3.5 is read whole since #97) | trace-7200d651.json | VERIFIED |

### The live hits, snippet next to what the parser returned
Six distinct hits from the 11:08 to 11:10 runs (2 in the smoke turn, 4 in the rows). The "Parsed price" and "Availability" columns are the `web.search` response fields from the MCP call log.

| Domain | Snippet (start) | Parsed price | Availability |
|---|---|---|---|
| amazon.com | "Amazon.com: 4M KidzLabs Volcano Making Kit, DIY Science Kit STEM, For Boys & Girls Ages 8+ : Toys & Games." | null | unknown |
| walmart.com | "Toysmith KidzLabs Volcano Science Set ; Pickup. Not available ; Delivery. Not available ; Product details..." | null | out_of_stock |
| amazon.com | "2Chill Small Erupting Volcano Toy (6 Pack) Kids Volcano Science Kit 5429-6p. Click to see price Buy now" | null | unknown |
| amazon.com (video page) | empty | null | unknown |
| melissaanddoug.com | "Safari Chunky Puzzle - 8 Pieces Regular price $12.99. Eight easy-grasp, chunky wild-animal pieces..." | 12.99 | unknown |
| amazon.com | "8 Chunky Wooden Puzzle Pieces, Safari Animals, Skill Building Matching Pretend Play, Toddler Learning Toys..." | null | unknown |

- In these six hits, 1 has a parsed price (correct against its snippet) and 1 has an explicit availability (out_of_stock, from "Not available").
- Matteo's earlier live runs (comments on #64 and #20, counted by him with his own denominators, so they are not added to the table above): 4 queries gave 24 organic hits with no `price` field on any, and a snippet price only once (the "$35" in a free-shipping line, a bug fixed in #64); 3 more queries (8 organic hits each) kept 1 hit after the allow-list, with a brand-page price that reconciliation rejected. Across both runs explicit out_of_stock appeared for three products (a Best Buy page, the PlayGo walker, an Old Time Christmas Angels game).
- Real snippets rarely carry a price, so the answer will often say "price unknown". Availability is explicit more often (out_of_stock), but the answer does not show it yet (Matteo's finding 1 on #20).

### Findings not on the known list
1. **A live price that replaces the private price is not marked as live.** Row 9b turn 2 prints "$12.99" in the answer line and the spoken summary with no "live" wording and no site name; only the comparison table (source "both") and the citations show the source. The catalog price was $9.99.
2. **A live link can point to a video page.** Row 9a: an Amazon video page with an empty snippet was matched to the private volcano kit with a match score of 0.8, so the live link in the reconciliation pointed at a video page. The bar that applied is `TITLE_MATCH_MIN` = 0.6 (`retriever.py:30`); `TITLE_MATCH_NO_BRAND` = 0.8 (`retriever.py:31`) applies only when the private brand is known and missing from the live title, which was not the case (the private product has no brand). The hit scored 0.8, so it would also clear a stricter `TITLE_MATCH_NO_BRAND`, and raising `TITLE_MATCH_MIN` toward 0.8 would not stop it while it would drop real store matches between 0.6 and 0.8. The fix belongs in the web result filter: drop results that are not product pages (for example the Amazon `/live/video/` and `/vdp/` URLs) or that have an empty snippet. This follow-up is a comment on issue #20 (the B5 retriever issue, still open).
3. **A flag can appear without a sentence.** Row 11 turn 2 adds `small_parts` to the router flags, but the answer text has no small-parts sentence. The turn re-ran `rag.search` and `web.search` (cached) and returned the same list.

## Known limits found
- **Piece-count extractor.** The title extractor (`PIECE_PATTERN` in `data/extractors.py`) needs the number next to "piece" or "pc", so "300 Large Piece" gives a null `piece_count`. In query 4 the "Buffalo Games - New York Twilight - 300 Large Piece Jigsaw Puzzle" (effective age 1.17) is shown to a 2-year-old: one affected product. 497 of 3,765 products have a `piece_count`; 186 more state a count in the title or features text that `PIECE_PATTERN` does not match (40 in the title, 146 only in the features text); the extractor does read the title, so #95 should aim at a pattern fix. Each count against its own threshold: 52 of the 186 state 100 or more pieces (`PIECE_CAUTION_AT` = 100, a caution for a child under 4, `age_safety.py:24`), and 4 of those 52 have an effective age under 4; 31 state 300 or more (`PIECE_EXCLUDE_AT` = 300, exclusion for a child under 3, `age_safety.py:23`), and 1 of those 31 has an effective age under 3: the Buffalo "300 Large Piece" puzzle at 1.17 years. Counts from the features text were wrong about one case in four when checked for the build, so the extractor does not use them; the 52 and 31 figures above include them and are only a rough estimate.
- **Left-out sentence.** It is generic ("for example the minimum age, a small-parts warning or a high piece count"). The trace records the exact reason for each product (`age_policy.excluded_reasons`).
- **Long titles in the spoken summary.** The template says the top title in full; only when the whole sentence is over 40 words does it keep the first 5 words of the title. The query 1 title is 180 characters and 36 words, so it was spoken as "Melissa & Doug Mine to", cut mid-phrase. A title read in full can also carry audience wording ("Kids 3+ Years").
- **Trace field.** At the commits tested, the router's successful `llm_calls` entries had no `outcome` key; #91 (merged at b63baf5, after both runs) adds `"outcome": "ok"`. A failed router call still recorded no entry then (#77 item a, PR #101).

## What Gate 2 shows and what it does not
It shows text-only end to end: a typed turn runs through all seven steps with the real model router, the real `rag.search` index and the real `web.search` (Serper), the age and piece-count rules act on real products, decimal ages are read whole, and a failed model call falls back without a crash. It does not yet verify the model answerer and its checks (#98), real audio length (Piper), or the demo machine. #91's `outcome` field merged after these runs and was not exercised in them. The answerer in these runs is the template.

## Decision or next step
- Rows still to run: the claim check on model output and the adversarial prompts (#98); the spoken summary with real audio (Piper voice); the same rows again with #98 merged.
- Follow-ups are on #77 (left-out reason, spoken-title cut, live-price phrase, follow-up questions), #95 (piece coverage) and #20 (web result filter for non-product pages, comment added with this correction).
