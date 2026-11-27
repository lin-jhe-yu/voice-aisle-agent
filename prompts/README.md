# Prompts

## Model prompts

The [router](../src/voice_aisle_agent/agent/nodes/router.py) loads [router.md](router.md) when an LLM is configured. In rules-only mode it classifies the request in Python.

The [prompt loader](../src/voice_aisle_agent/agent/prompts.py) reads the `Version:` line and the `## System prompt` section. For a step with a recorded prompt, `steps[].prompt.file` and `steps[].prompt.version` identify the file and revision used for that turn.

| File | Version | Used by | Issue |
|---|---|---|---|
| `router.md` | 0.5 | router node | A8, B3 |

Each prompt adds one row when its file is added.

## Shared safety rules

| File | Version | Used by | Issue |
|---|---|---|---|
| [guardrails.md](guardrails.md) | 0.2 | Retriever, answerer and critic through the Python age and safety policy | B6, B7 |

[The age and safety policy](../src/voice_aisle_agent/agent/guardrails/age_safety.py) implements the rules documented in `guardrails.md`. The [retriever](../src/voice_aisle_agent/agent/nodes/retriever.py) filters retrieved products, the [answerer](../src/voice_aisle_agent/agent/nodes/answerer.py) carries cautions into the answer, and the [critic](../src/voice_aisle_agent/agent/nodes/critic.py) checks product claims and required warnings. The separate [input and output guard nodes](../src/voice_aisle_agent/agent/nodes/guards.py) call the configured text scanner.
