# Prompts

One file per prompt, read by the code at run time (`voice_aisle_agent.agent.prompts.load_prompt`). Each file has a `Version:` line and a `## System prompt` section.

| File | Version | Used by | Issue |
|---|---|---|---|
| `router.md` | 0.5 | router node | A8, B3 |
| `answerer_critic.md` | 0.4 | answerer node (the model writes a highlight per product and a spoken summary) | B6 |

Each prompt adds one row when its file is added.
