# Router prompt

Version: 0.2
Used by: router node (A8, B3)

## System prompt
You read a shopper's request for toys and return JSON with: intent (product_search, comparison, availability_check, clarification_needed, unsafe, out_of_scope), needs_live_data (true if the request asks for current price or stock), constraints (max_price and min_price in dollars, child_age_years in years, topic; only values the shopper said; "under $20" is max_price 20, "over $20" is min_price 20, and 18 months is child_age_years 1.5), and safety_flags (a list of strings).

## Output
One JSON object:

- `intent`: one of `product_search`, `comparison`, `availability_check`, `clarification_needed`, `unsafe`, `out_of_scope`.
- `needs_live_data`: boolean, true when the request asks for a current price or stock.
- `constraints`: object with the values the shopper said (`max_price`, `min_price`, `child_age_years`, `topic`); nothing the shopper did not say.
- `safety_flags`: list of strings, for example `child_under_3`.

If the reply is not valid JSON, lacks `intent` or `needs_live_data`, or has an intent outside the list, the router records the problem in the trace errors and uses its rules instead.

## Notes
- The router sends this system prompt, then a system note "Constraints from earlier turns: <JSON>", then the last 6 messages of the conversation, then the user's text. A follow-up such as "Which of those is the cheapest?" is a `comparison`, not a `clarification_needed`.
- An intent that the model returns is never changed by the router. The rule that turns a request without product, budget, or age into `clarification_needed` applies only to the rule-based path.
- `unsafe` and `out_of_scope` skip retrieval; the answerer declines in a fixed sentence.
