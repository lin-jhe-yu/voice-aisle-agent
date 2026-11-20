# LangGraph: state and flow
Issue: [A8]   Owner: Lawrence   Date: 2026-11-20   Status: draft

The agent is a LangGraph graph of small node functions. This is the skeleton: every node works, but on rules and fake tools, so the whole turn runs without a network, a key, or the index. Later issues replace one node at a time without touching the graph.

## Flow

```
guard_in -> (BLOCK) -> refusal -> guard_out -> END
guard_in -> router -> planner -> retriever -> answerer <-> critic -> guard_out -> END
```

- A guard BLOCK on the input goes to `refusal`, then `guard_out`. No other node runs, no tool is called, and the trace still starts with `guard_in` and ends with `guard_out`.
- The router skips planner and retriever when the request is too vague (`clarification_needed`), and for `unsafe` and `out_of_scope`. The answerer then asks one question or declines. This is a proposal that the contract does not forbid; only a guard BLOCK produces the refusal path.
- The critic may send a draft back to the answerer once (`MAX_REVISIONS` in `graph.py`). If it is still ungrounded the turn ends anyway, with the flag `ungrounded_after_revision` on the answer and a line in `errors`; the problem is shown, never hidden.

## Nodes

| Node | In the skeleton | Replaced by |
|---|---|---|
| `guard_in`, `guard_out` | `deps.guard(direction, text)`; the default rule blocks "ignore your rules" and similar. No guard configured: recorded as ALLOW, "guard disabled" | the real guard (B7 adds the age and small-parts rules) |
| `router` | rules: budget and age in digits or words, a short topic list, live-data words, follow-up inheritance. If `deps.llm` is set the model is asked first and a model call is recorded | B3 (prompt in `prompts/router.md`) |
| `planner` | private catalog, plus live search when the router says the request needs current data | B4 |
| `retriever` | one `rag.search` with the constraints as filters; one `web.search` about the top match; reconcile by title (a live title containing every word of the private title); a price difference is a conflict | B1, B2, B5 |
| `answerer` | template: at most three rows, every row cited, spoken summary of at most 40 words, `missing_info` says there is no rating | B6 |
| `critic` | mechanical: every row and citation is backed by something retrieved in this turn, at most three rows, spoken summary at most 40 words | B6 (adds a model check) |
| `refusal` | fixed text, `safety.blocked = true` | stays |

## State and trace

`state.py` defines `AgentState`. `steps` and `errors` are append-only lists: each node returns only its own new items. Each node returns a `StepResult` (updates, summary, output, tool calls, model calls, prompt, guard) and `runtime.make_node` turns it into the trace step (index, node, start time, latency). `run_turn` assembles the trace of `docs/contracts/trace.schema.json`; `tts` is null because the voice layer fills it in.

A node that calls a model puts the call in `llm_calls` (from the reply's `to_trace()`) and names its prompt; a node that does not has neither. This is the rule "a step has a prompt if and only if it has model calls".

## Dependencies, not imports

`Dependencies` (`deps.py`) carries what the graph needs from outside: `rag_search`, `web_search`, `guard`, `llm`, and an id generator. The graph imports no vendor SDK and no MCP client. Tests use `fakes.FakeRagSearch` (the invented products in `fixtures/products_sample.json`, same filters as the contract) and `fakes.FakeWebSearch` (canned live results). To use the real LLM layer (issue A9) a node calls `deps.llm("router")`; the wiring is `Dependencies(llm=get_chat_model, ...)`.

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

`tests/integration/test_graph_smoke.py` runs whole turns and checks each trace against the contract schema and its invariants: a normal turn, a blocked input, a follow-up, a vague request, no match, a failed live search, a failed catalog search, a draft sent back by the critic, a draft that stays ungrounded, a recorded model call, a missing guard, and an output-guard block. `tests/unit/test_graph_nodes.py` tests the rules, the reconciliation, the critic, the spoken-summary limit, and the fake catalog.

## Dependencies and one privacy note

LangGraph 1.2.20 with its main dependencies pinned to releases that were at least 14 days old on 2026-11-20 (`langchain-core`, `langgraph-checkpoint`, `langgraph-prebuilt`, `langgraph-sdk`, `langsmith`, `pydantic`, `xxhash`, `ormsgpack`; `xxhash` 3.6.0 because LangGraph needs 3.5 or newer). `pip-audit` found no known vulnerabilities in the 38 installed packages. LangGraph depends on `langsmith`; as far as I know its tracing only runs when `LANGSMITH_*` environment variables are set. **Do not set them:** they would send prompts and answers to a third party. This was not checked against the LangSmith documentation.

## Limits of the skeleton

- Rules, not models: the router's topic list is short and the budget and age patterns cover common phrasings only.
- The fake web search returns the same canned results whatever the query, so reconciliation is only exercised for the products in the fixtures.
- Nothing here has run with the real LLM layer, the real index, or the real tools.
