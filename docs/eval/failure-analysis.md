# Failure analysis

On November 28, the offline C2 replay exercised 15 scripted scenarios across 17 turns using the rules router, template answerer and fixture tools. The findings below apply to that graph snapshot. The run made zero judge requests. Formal round-one scores and frozen-release outcomes are pending. Both observed answers and their tool calls are recorded in `eval/results/round1/offline-turns.json` in [PR #115](https://github.com/lin-jhe-yu/voice-aisle-agent/pull/115/files).

## B12-04 · A catalog comparison triggered a web search

The shopper asked which of two kits cost less in the catalog and added “I don't need today's prices.” `rag.search` returned both kits. The graph then attempted `web.search`, which the scenario forbids. The offline web call returned an error. The shopper received both catalog prices, $6.99 and $21.00, but no price difference. [Scenario](../../eval/scenarios/b12-04-catalog-comparison.json)

**Failing stage — Router.** The fallback in `nodes/router.py` sets `needs_live_data` whenever `LIVE_WORDS` matches. The word `today` matched inside the negated sentence. The planner acted on that flag. Replaying the router with only the last sentence removed changed the flag from true to false. Adding “I need today's prices” set it back to true.

**Proposed improvement.** Make the fallback distinguish a request for live data from an explicit opt-out in the same clause. Test the original wording alongside a positive request and a mixed request for catalog prices and current stock. On the original, require exactly a catalog search and check that the answer identifies the volcano kit as $14.01 cheaper. This second check catches an incomplete answer even after routing is corrected.

## B12-11 · The answer omitted the requested review count

The shopper asked for the average star rating **and** number of reviews for the 4M Grow-A-Maze Green Science Kit. The catalog search succeeded and the answer cited the correct product. It said the catalog had no customer ratings, then stopped without addressing the review count. Both fields are unavailable in this scenario. [Scenario](../../eval/scenarios/b12-11-unsupported-rating.json)

**Failing stage — Answerer.** In the replayed `nodes/answerer.py`, `_table_text` appends a fixed ratings sentence to every nonempty result. The answerer records only `rating` in `missing_info`. The critic accepted the cited catalog row without checking coverage of the two requested facts. Counting tool calls alone would miss this failure.

**Proposed improvement.** For a product attribute question, check each requested field against the returned row. Keep the product citation and explicitly report unavailable fields in the answer. Replay B12-11 with catalog-only retrieval and require that both the average rating and review count are described as unavailable. Reject invented numeric values, including zero reviews.
