# LangGraph: state and flow
Issue: [A8]   Owner: Lawrence   Date: 2026-11-20   Status: draft

The agent is a LangGraph graph of small node functions. This is the skeleton: every node works, but on rules and fake tools, so the whole turn runs without a network, a key, or the index. Later issues replace one node at a time without touching the graph.

## Flow

```
guard_in -> (BLOCK) -> refusal -> guard_out -> END
guard_in -> router -> planner -> retriever -> answerer <-> critic -> guard_out -> END
```

- A guard BLOCK on the input goes to `refusal`, then `guard_out`. No other node runs, no tool is called, and the trace still starts with `guard_in` and ends with `guard_out`.
- The router skips planner and retriever when the request is too vague (`clarification_needed`), and for `unsafe` and `out_of_scope`. The answerer then asks one question, or declines in a fixed sentence: "I can't help with that request. I can help you find toys by age, budget, and category." with the flag `unsafe_request`, or "I only help with toy shopping from this catalog. Tell me the age, budget, and kind of toy you want." with the flag `out_of_scope`. Both have `safety.blocked = false`, an empty table, and no citations. This is a proposal that the contract does not forbid; only a guard BLOCK produces the refusal path.
- An intent returned by the model is never overwritten. The rule that turns a request without product, budget, or age into `clarification_needed` applies only to the rule-based path.
- The critic may send a draft back to the answerer once (`MAX_REVISIONS` in `graph.py`). On that second pass the answerer reads the critic's issues and applies `repair_answer`. If the critic still rejects the draft, `run_turn` applies `repair_answer` before the answer leaves the graph, adds the flag `ungrounded_after_revision`, and keeps the critic's issues in `errors`. A rejected draft is never shown as it was.
- **Output guard.** `guard_out` scans the answer text and the spoken summary (what the voice layer reads) with `deps.guard("output", text)`; the strictest decision wins. Only `ALLOW` lets the answer through. `BLOCK`, `MASK`, `REVIEW`, and an unknown or missing action replace the whole answer with the safe text (`blocked_by_guard_out`): the contract gives `MASK` no masked text, and `REVIEW` needs a person. The trace records the action the guard returned (an unknown action is recorded as `BLOCK`). `guard_in` is unchanged: only `BLOCK` goes to `refusal`.
- **A repaired answer is scanned too.** The trace contract has no repair node, so when `run_turn` repairs an answer and the text or spoken summary changed, it runs `guard_out` again on the new text and appends that step: the trace then ends with two `guard_out` steps. A draft that `guard_out` already replaced with a refusal is not repaired and does not get `ungrounded_after_revision`.
- **A blocked turn is not history.** `Conversation` does not store a turn that `guard_in` blocked: its text is never sent to the model on a later turn, its constraints are never inherited, and `history_turns_used` counts only turns the model saw. The block stays in the trace and still takes a turn number. `inherited_from_turn` is the turn whose router produced the memory (`memory_turn` in the state), not always the turn before.
- `repair_answer(answer, private_results, live_results)` (in `answerer.py`, a pure function) drops table rows whose `doc_id` was not retrieved or that cite something not in the citation list, drops citations that were never retrieved, keeps at most three rows, and rebuilds the text and the spoken summary from the rows that remain. If no row remains the answer becomes "I could not verify the products I found against the catalog, so I am not recommending any. Please try again with a different request." with an empty table and the flag.

## Nodes

| Node | In the skeleton | Replaced by |
|---|---|---|
| `guard_in`, `guard_out` | `deps.guard(direction, text)`; the default rule blocks "ignore your rules" and similar. No guard configured: recorded as ALLOW, "guard disabled" | the real guard (B7 adds the age and small-parts rules) |
| `router` | rules: budget (`min_price` and `max_price`) and age (years, months, "newborn"), a short topic list, live-data words, follow-up inheritance. A price needs a `$` or a money word (dollars, bucks, usd), so "kids under 3" is an age, and `$1,000` is 1000. The age is always in years: "36 months old" is 3.0, "8 year olds" is 8, and "kids under N" stores N - 1 (the oldest age still under N), so the under-3 rule fires for "under 3" and not for "under 4". An age range keeps the youngest age ("6 to 8 year old" is 6, "ages 2-4" is 2, "6 to 12 months" is 0.5; a unit on one side covers both numbers, and a unit-less range needs an age word or a child word). A model reply with a wrongly typed field (a string age, a string `safety_flags`, `null`, NaN) is not used and the rules decide. If `deps.llm` is set the model is asked first; see "The router and the model" below | B3 (the prompt is already `prompts/router.md`) |
| `planner` | rules (B4, no model, so no prompt file): private catalog always, plus `web.search` when the router says so or the user text has a live-data word; see "The planner" below | stays rules unless a later issue needs a model |
| `retriever` | one `rag.search` with `max_price`, `min_price`, and `child_age_years` as filters; one `web.search` about the top match; reconcile by title (a live title containing every word of the private title) | B1, B2, B5 |
| `answerer` | template: at most three rows, every row cited, spoken summary of at most 40 words, `missing_info` says there is no rating; declines `unsafe` and `out_of_scope`; applies the budget to the reported price; repairs the draft on a revision | B6 |
| `critic` | mechanical: every row and citation is backed by something retrieved in this turn, at most three rows, spoken summary at most 40 words | B6 (adds a model check) |
| `refusal` | fixed text, `safety.blocked = true` | stays |

## The planner

- **Rules, not a model.** The choice is small and mechanical, and a mistake in it is easy to read in the trace; a model call would add latency and a way to fail. So there is no `prompts/planner.md`.
- **Sources:** `["rag"]` for every product question; `"web"` is added when the router set `needs_live_data` **or** the user text has a live-data word (current, currently, latest, available, available now, availability, in stock or in-stock, price today, today's price, right now; "today" alone is not one). The planner never trusts the router alone. The graph sends `clarification_needed`, `unsafe` and `out_of_scope` straight to the answerer, so the planner only sees product questions; if a caller sends it one of those intents anyway, the plan has no sources.
- **The plan has exactly the four keys of `agent_state.md`:** `sources`, `retrieval_fields`, `comparison_criteria`, `reason`. `retrieval_fields` are field names of `docs/contracts/product.schema.json` (never filter names). With `for_child` or `child_under_3` in `safety_flags` it adds `min_age_years` and `features_text` (what `age_safety.py` reads, with `title`) and the criteria "minimum age" and "small-parts warning". The base criteria are the comparison table of `CLAUDE.md` (price, recommended age, brand, source, citation); piece count and price per piece (and the fields `piece_count` and `price_per_piece`) are added when the request is about pieces: the sub-category Puzzles or Building Toys, or the whole word puzzle, jigsaw, lego or building in the text (any case), or "piece" words. Known false positive: "a gift for a building manager". There is no rating criterion: the catalog has none and `web.search` has no rating field, so the answerer lists `rating` under `missing_info`. The step summary is the `reason`.
- **No filters in the plan.** The retriever builds the `rag.search` filters from the constraints. The B7 age policy (`exclude_unknown_age`, allowed doc ids) is applied there, in the B5 integration. Nothing reads `retrieval_fields` or `comparison_criteria` yet.
- **Never raises:** a state key with a wrong type (`None` included) gives the default private-only plan, and the reason names the unusable key.
- **Known limitation:** a bare follow-up such as "which is cheapest" builds its `rag.search` query from the new text only; the conversation keeps the earlier messages and constraints, not the earlier results. How the query is built belongs to B5.

## The router and the model

- **Prompt:** the system prompt is read at run time from `prompts/router.md` by `load_prompt("router")` (`agent/prompts.py`: the text of the "## System prompt" section and the `Version:` line; a clear `PromptError` if the file is missing). The step's `prompt` is `{"file": "prompts/router.md", "version": <read from the file>}`. `prompts/README.md` lists the prompt files.
- **History:** the model gets the system prompt, a system note "Constraints from earlier turns: <JSON of memory_constraints>", the last 6 messages of the conversation, and then the user's text, so a follow-up such as "Which of those is the cheapest?" is understood.
- **Errors:** if the call raises (an `LLMCallError` of any kind including a deadline, a timeout, a rate limit), or the reply is not valid JSON, the router records "router: model failed: <reason>; used rules" in `errors` (a failed provider call keeps `status` and `last_status` in the line) and the rules decide. A reply that is JSON but has a missing field, a wrong type, or an intent outside the list gets ONE repair call: the same messages plus the reply and the specific problem, using what is left of the first call's deadline, with no retry; if it is still not usable the rules decide. Every call that returned is recorded in `llm_calls` with the prompt; a call that raised is not, and no entry is invented (a failed-call record is contract-change #83).
- **Rules for budget:** "under, below, less than, up to, at most, no more than, max" set `max_price`; "over, more than, above, at least, min" set `min_price`; "between X and Y", "X to Y", "$X-$Y" set both; a bare "$N" is a ceiling. Amounts can be digits, with or without `$`, or words ("twenty five", "twenty-five", "one hundred"). Numbers followed by years, months, or pieces are not prices.
- **Rules for age:** "N year(s) old" and "N month(s) old" (digits, or the words one to twenty-four for months), months converted to years ("18-month-old" is 1.5); "newborn" is 0. A child under 3 gets the flag `child_under_3`. "A 3 month subscription" has no age.
- **More rules (B3):** "budget 20 dollars", "budget of $20", "budget is 20", "a $20 budget", and "a 20 dollar budget" set `max_price` when no "under" or "over" price did, so a budget survives next to an age phrase. "under 36 months" is an age even without a word like "kids", unless a warranty, contract, guarantee, subscription, or similar word is near it. A decimal after "kids", "child", "baby", "toddler", or "infant" is an age rounded down to the oldest age under it ("kids under 2.5" is 2.0); after a bare "for", or with a comma, or with a money word, it is not. "kids under 4" stores 3.0, so the under-3 rule does not fire even though the range includes toddlers (known limitation; decide in the B7 integration).
- **Rules fill the gaps (B3):** the rules always read the user's words. A `max_price`, `min_price`, or `child_age_years` that the model left out (absent or `null`) is filled from the rules (the step output lists them in `filled_from_rules`); `topic`, `brand`, `sub_categories`, and `preferences` are never filled. A model `sub_categories` value is mapped to the ten names in `config/slice.yaml` (trimmed, case-insensitive exact match, order kept, duplicates and unknown names dropped, each unknown name noted as `router_note: dropped unknown sub_category <value>`); memory-inherited values are not mapped again. A value the model gave is never overwritten; when its price bound differs from the rules', the trace errors get `router_conflict: <key> model=<x> rules=<y>`. `null` counts as omitted only for those three keys; for every other field it is invalid and goes to the repair call. `for_child` and `child_under_3` are set whenever the rules detect them, even if the model left them out or gave an older age (that conflict is recorded as `router_conflict: child_under_3 model=no rules=yes`). A conflict or note line is not a repair: the step summary does not say the reply was repaired.
- **Output of the model path (B3):** `constraints` may hold `max_price`, `min_price`, `child_age_years` (years), `topic`, `brand`, `sub_categories`, and `preferences` (material, color, theme as a list); each is type-checked and any other key is dropped. `brand` is a soft hint (speech recognition mishears brand names): it is stored and never turned into a filter; ranking by it belongs to B4 and B5. `for_child` is a `safety_flags` entry (a gift for a child, or any child age); it needs no contract change and nothing treats a non-empty `safety_flags` as a block. The response schema declares every constraint key, because with a bare object Gemini returns `{}`.

## Prices and reconciliation

The retriever compares a private product with a live result of the same title. The resolution is "prices agree" only when both prices exist and match; "report the live price, cite both" on a conflict; "live price unknown" when the live price is null (the row stays `private` and the live page is not cited); "private price unknown; live price used" when only the private price is null (the row is `live` and the live page is cited). When the reported price is the live price, the answerer recomputes `price_per_piece` from it with `voice_aisle_agent.data.extractors.price_per_piece`. If `max_price` or `min_price` is set and the reported price is outside it, the row and its citation are left out and the text says how many options were left out because the current price is outside the budget; the spoken summary counts only the rows that remain.

## State and trace

`state.py` defines `AgentState`. `steps` and `errors` are append-only lists: each node returns only its own new items. Each node returns a `StepResult` (updates, summary, output, tool calls, model calls, prompt, guard) and `runtime.make_node` turns it into the trace step (index, node, start time, latency). `run_turn` assembles the trace of `docs/contracts/trace.schema.json`; `tts` is null because the voice layer fills it in.

A node that calls a model puts the call in `llm_calls` (from the reply's `to_trace()`) and names its prompt; a node that does not has neither. This is the rule "a step has a prompt if and only if it has model calls".

## Dependencies, not imports

`Dependencies` (`deps.py`) carries what the graph needs from outside: `rag_search`, `web_search`, `guard`, `llm`, and an id generator. The graph imports no vendor SDK and no MCP client. Tests use `fakes.FakeRagSearch` (the invented products in `fixtures/products_sample.json`; it applies `max_price`, `min_price`, `child_age_years`, `exclude_unknown_age`, `sub_categories`, and `include_flagged`, skips a product without a price when a price filter is active, clamps `top_k` to 1 to 20, and echoes the applied filters with defaults filled in) and `fakes.FakeWebSearch` (canned live results). To use the real LLM layer (issue A9) a node calls `deps.llm("router")`; the wiring is `Dependencies(llm=get_chat_model, ...)`.

## Running a turn

```python
from voice_aisle_agent.agent.conversation import Conversation
from voice_aisle_agent.agent.deps import Dependencies
from voice_aisle_agent.agent.fakes import FakeRagSearch, FakeWebSearch

chat = Conversation(Dependencies(rag_search=FakeRagSearch(), web_search=FakeWebSearch()))
trace = chat.ask("I need a science kit for my nine year old, under thirty dollars, in stock right now?")
follow_up = chat.ask("Which of those is the cheapest?")     # inherits budget, age, and topic
```

`Conversation` keeps the history and the constraints that a follow-up inherits; the router records `inherited_from_turn`.

## Tests

`tests/integration/test_graph_smoke.py` runs whole turns and checks each trace against the contract schema and its invariants: a normal turn, a blocked input, a follow-up, a vague request, no match, a failed live search, a failed catalog search, a draft sent back by the critic, a draft that stays ungrounded, a recorded model call, a missing guard, and an output-guard block. `tests/unit/test_graph_nodes.py` tests the rules, the reconciliation, the critic, the spoken-summary limit, and the fake catalog. The answer to the review of pull request #56 is covered by `tests/unit/test_graph_review_fixes.py` and `tests/integration/test_graph_review_turns.py` (test names start with `test_item_a_` to `test_item_k_`, one letter per review item): model errors, `repair_answer`, ungrounded drafts, months, price bounds, declines, the prompt file, the reported price, missing prices, the history for the model, and the fake catalog.

## Dependencies and one privacy note

LangGraph 1.2.20 with its main dependencies pinned to releases that were at least 14 days old on 2026-11-20 (`langchain-core`, `langgraph-checkpoint`, `langgraph-prebuilt`, `langgraph-sdk`, `langsmith`, `pydantic`, `xxhash`, `ormsgpack`; `xxhash` 3.6.0 because LangGraph needs 3.5 or newer). `pip-audit` found no known vulnerabilities in the 38 installed packages. LangGraph depends on `langsmith`; as far as I know its tracing only runs when `LANGSMITH_*` environment variables are set. **Do not set them:** they would send prompts and answers to a third party. This was not checked against the LangSmith documentation.

## Limits of the skeleton

- Rules, not models: the router's topic list is short and the budget and age patterns cover common phrasings only (for example not "twenty dollars or less", and not an age written as "2 years 6 months").
- The fake web search returns the same canned results whatever the query, so reconciliation is only exercised for the products in the fixtures.
- Nothing here has run with the real LLM layer, the real index, or the real tools.
