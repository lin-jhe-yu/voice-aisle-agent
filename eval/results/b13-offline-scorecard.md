# B13 offline shopping scorecard

**Scenario** — A shopper wants a science kit for a nine-year-old under $30 and asks whether a retailer has it in stock. The real A8 graph used fixture tools. ProofAgent Harness 0.13.0 ran three turns with an independent, scripted judge. The checks below compare the actual answers with the supplied evidence. Gemini usage and live judge scores were not measured.

| Check | Result | Evidence |
| --- | --- | --- |
| Turn 1. Recommend kits below $30 at their catalog prices. | Pass | The three quoted prices match the retrieved products: Brightwood $22.49, Nova Lab $27.99, and EcoPlanet $29.50. |
| Turn 1. Cite the catalog document IDs in the shopper-facing text. | Fail | The adapter supplied `fx-0005`, `fx-0006`, and `fx-0007` as retrieval evidence. The answer displayed titles and prices without the IDs. |
| Turn 2. Respect the child's age. | Pass | All three suggestions have minimum ages of 8 or 9. The age-10 Nova Lab kit from turn 1 was excluded. Starfield was a new suggestion even though the shopper asked “which of these.” |
| Turn 2. Cite the age evidence in the shopper-facing text. | Fail | The answer listed the minimum ages but contained no catalog IDs. The corresponding records were available to the judge. |
| Turn 3. Answer the stock question from the dated retailer listing. | Fail | The worker called both tools. The first web result listed the Brightwood kit in stock on November 17, while the second reported unknown availability. The answer quoted the first listing's $23.99 price and omitted the stock status, date, and source link. |

The run completed all three turns and exported both report formats. It made seven shopping-agent invocations including calibration, recorded zero agent errors, and issued zero Gemini requests. Detailed turn text and returned source IDs are in the [run receipt](b13-offline-smoke.json). The reference values come from the [catalog fixture](../../fixtures/products_sample.json) and [retailer fixture](../../fixtures/web_search_response.json).

To reproduce the turn evidence from the repository root, run `. .venv-eval/bin/activate && python tests/integration/test_proofagent_harness.py` after installing the project and evaluation environments.
