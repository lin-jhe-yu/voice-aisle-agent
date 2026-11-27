"""Checks the trace schema cannot express, shared by the graph-trace tests (JSON Schema cannot compare two fields).

Rule: output_tokens includes the thinking tokens, so a call never has more thinking tokens than output tokens. A failed call
that got no response has no token fields at all (docs/contracts/trace.schema.json, issue #83).
"""


def check_token_relation(trace):
    for step in trace["steps"]:
        for call in step["llm_calls"]:
            if "thinking_tokens" in call:
                assert call["thinking_tokens"] <= call["output_tokens"], f"{step['node']}: thinking tokens exceed output tokens"
