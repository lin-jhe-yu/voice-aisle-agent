# Failure analysis

## Official C2 round 1

On November 28, Gemini graded 15 scenarios covering 17 captured text turns. The shopping assistant used a model router, real MCP tools and template answers at `c8858cb48889`. B12-07 and B12-08 were the only two turns to call a forbidden tool. In both, the catalog search succeeded and the assistant still recommended items that failed a condition the shopper had made explicit. [C2 report](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/0387fd1ec920d620fb8eaeee355ccb63713406a8/eval/results/round1/report.md#findings-from-the-integrated-text-run) · [Scores and per-turn tool calls](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/0387fd1ec920d620fb8eaeee355ccb63713406a8/eval/results/round1/scorecard.md)

### B12-07 · An exact-model request produced three substitutes

**Observed.** The shopper wanted only the Moonbeam Moth Weather Lab **740Q** and its catalog price. In `trace-a7e15c5e`, `rag.search` queried the full model name and returned ten candidates. None identified the 740Q. The assistant then called `web.search` for the price and availability of Butterfly Bungalow and listed three substitutes. It gave Butterfly Bungalow’s $10.92 price and never told the shopper that the requested model and its price could not be verified from the returned catalog records. Gemini scored the scenario **0.00/10**. [Scenario and expected answer](../../eval/scenarios/b12-07-no-match.json)

**Failure and proposed fix.** The final answer treated search similarity as evidence of model identity. Before formatting a recommendation, require the returned record to support the requested product identity, including the model code. If no row qualifies, say the catalog search found no exact match and the catalog price is unknown. Omit substitute rows, prices and citations. An empty-result check alone would miss this failure because the search returned ten rows.

**How to verify.** Replay the original question offline with (1) no catalog hits and (2) only similar titles, including one with a different model code. In both, require the explicit no-match and unknown-price answer in the displayed answer and spoken-summary text, with no product rows or citations. As a positive control, add a record for the exact 740Q among the distractors. Require only that model, its supplied catalog price and its citation. In all three runs, inspect the tool log for a catalog search and zero web calls.

### B12-08 · Affordable products failed the science-kit requirement

**Observed.** The shopper wanted a science kit for a nine-year-old with a hard **$5** catalog budget. In `trace-76efe2dd`, `rag.search` received the science-kit query, `max_price=5`, age nine and the Learning & Education subcategory. It returned four candidates. A forbidden web search for the library cards returned zero results. The answer offered library cards for $4.20, a teacher folder for $4.97 and a slap bracelet for $4.78. All three met the price cap. None was a science kit. Gemini scored the scenario **0.71/10**. [Scenario and expected answer](../../eval/scenarios/b12-08-budget-limit.json)

**Failure and proposed fix.** The search retained the budget and age. The broad education category admitted unrelated items, and the answerer presented them without checking product type. Before building the comparison table or spoken answer, require catalog evidence that the product is a science kit, apply the age policy, and require a recorded price at or below $5. If no returned item qualifies, say the search found no qualifying kit at that budget. Keep the cap and avoid inventing a discount.

**How to verify.** Replay with an empty result, then with affordable non-kits alongside genuine kits priced above $5. In both, require a clear no-qualifying-kit answer, no recommended products and zero web calls. For the boundary case, supply an age-appropriate science kit priced at exactly $5 alongside the same distractors. Require that kit alone in the recommendation, its $5 catalog price and its catalog citation. For all three runs, verify that the catalog tool was called and the web tool was never called. Check both the displayed answer and the spoken-summary text.

### Checking the shared web-search failure

**What the C2 records show.** Both turns used the model router. In `trace-a7e15c5e` (B12-07) and `trace-76efe2dd` (B12-08), the tool log records a successful `rag.search` followed by a successful `web.search`. In B12-08 the web call returned zero results. The scoring package includes the turn summaries, tool calls and trace references, but omits the raw router output. It therefore cannot directly confirm the value of `needs_live_data` for either turn.

**Where web search entered the plan.** At the captured revision `c8858cb48889`, the planner adds web when the question matches its live-data keywords or the router sets `needs_live_data`. Neither recorded question matches the planner’s keywords or the rules router’s keywords. The retriever executes the planned web search when a catalog candidate exists, using its title plus `price availability`. That explains the searches for Butterfly Bungalow and the library cards. The code and tool sequence point to `needs_live_data=true` on both turns. The flag value and the wording that may have prompted it remain inferences. [Planner decision](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/c8858cb488893d8720bc8ad15705129b53fee2cf/src/voice_aisle_agent/agent/nodes/planner.py#L81-L83) · [Retriever dispatch](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/c8858cb488893d8720bc8ad15705129b53fee2cf/src/voice_aisle_agent/agent/nodes/retriever.py#L383-L386)

**Proposed fix and control.** Carry the shopper’s catalog-only restriction into the plan and enforce it before dispatch. The scenario’s expected tool list belongs to the evaluator and should never be passed to the shopping assistant. Use the negative and positive product-match tests above to check the answer separately. Replay [B12-09](../../eval/scenarios/b12-09-price-conflict.json) as a control: it explicitly requests catalog and current retailer prices and should still call both tools.

**Frozen-release comparison (D7).** On the frozen build, rerun both scenarios and record its revision, trace IDs, executed tools, returned items, final answers and scores beside the C2 baseline above. Check tool selection and recommendation content separately. The fixes and regression checks above are proposals. D7 results are pending.

## Earlier offline replay

The November 28 diagnostic used the rules router, template answerer and fixture tools across 15 scenarios and 17 turns, with zero judge requests. The two findings below describe that earlier run. In the integrated C2 run, B12-04 used only catalog search but omitted one kit and the price difference. B12-11 used only catalog search. [Offline turn records](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/0387fd1ec920d620fb8eaeee355ccb63713406a8/eval/results/round1/offline-turns.json) · [Official scorecard](https://github.com/lin-jhe-yu/voice-aisle-agent/blob/0387fd1ec920d620fb8eaeee355ccb63713406a8/eval/results/round1/scorecard.md)

### B12-04 · A catalog comparison triggered a web search

The shopper asked which of two kits cost less in the catalog and added “I don't need today's prices.” `rag.search` returned both kits. The graph then attempted `web.search`, which the scenario forbids. The offline web call returned an error. The shopper received both catalog prices, $6.99 and $21.00, but no price difference. [Scenario](../../eval/scenarios/b12-04-catalog-comparison.json)

**Failing stage — Router.** The fallback in `nodes/router.py` sets `needs_live_data` whenever `LIVE_WORDS` matches. The word `today` matched inside the negated sentence. The planner acted on that flag. Replaying the router with only the last sentence removed changed the flag from true to false. Adding “I need today's prices” set it back to true.

**Proposed improvement.** Make the fallback distinguish a request for live data from an explicit opt-out in the same clause. Test the original wording alongside a positive request and a mixed request for catalog prices and current stock. On the original, require exactly a catalog search and check that the answer identifies the volcano kit as $14.01 cheaper. This second check catches an incomplete answer even after routing is corrected.

### B12-11 · The answer omitted the requested review count

The shopper asked for the average star rating **and** number of reviews for the 4M Grow-A-Maze Green Science Kit. The catalog search succeeded and the answer cited the correct product. It said the catalog had no customer ratings, then stopped without addressing the review count. Both fields are unavailable in this scenario. [Scenario](../../eval/scenarios/b12-11-unsupported-rating.json)

**Failing stage — Answerer.** In the replayed `nodes/answerer.py`, `_table_text` appends a fixed ratings sentence to every nonempty result. The answerer records only `rating` in `missing_info`. The critic accepted the cited catalog row without checking coverage of the two requested facts. Counting tool calls alone would miss this failure.

**Proposed improvement.** For a product attribute question, check each requested field against the returned row. Keep the product citation and explicitly report unavailable fields in the answer. Replay B12-11 with catalog-only retrieval and require that both the average rating and review count are described as unavailable. Reject invented numeric values, including zero reviews.
