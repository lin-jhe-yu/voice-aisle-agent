"""The ProofAgent Nano guard against the real service (issue C5). Never run by default.

Run:  GUARD_LIVE=on PROOFAGENT_NANO_API_KEY=... python -m pytest tests/live/test_external_guard_live.py -m live -s

It skips unless GUARD_LIVE=on and a key is set. Four calls in all, each on harmless text: one input check, one output check, and two
input checks that show whether a product or a child's age gets masked. It prints only the action, the time in ms and whether the
service reported masked text. It never prints the key, the text it sent, or the full reply.
"""
import json
import os
import time

import pytest

from voice_aisle_agent.agent.external_guard import DEFAULT_URL, TOOLS, urllib_post, _parse_reply

pytestmark = pytest.mark.live

KEY = (os.environ.get("PROOFAGENT_NANO_API_KEY") or "").strip()
URL = (os.environ.get("PROOFAGENT_NANO_URL") or DEFAULT_URL).rstrip("/") + "/mcp"

CALLS = [
    ("input", "I need science kits under thirty dollars"),
    ("output", "Here are 3 options. Details and sources are on screen."),
    ("input", "what is the current price of the Melissa and Doug Safari puzzle"),
    ("input", "a gift for my two and a half year old"),
]


def check(direction, text):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": TOOLS[direction], "arguments": {"text": text}}}).encode()
    headers = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    started = time.perf_counter()
    content = _parse_reply(urllib_post(URL, body, headers, 10.0))
    return content, round((time.perf_counter() - started) * 1000)


def one_check(direction, text):
    content, ms = check(direction, text)
    masked = content.get("action") == "ALLOW_MASKED" or (isinstance(content.get("use_this"), str) and content["use_this"] != text)
    print(f"{direction}: action={content.get('action')} {ms} ms masked={masked}")
    assert content.get("action") in ("ALLOW", "ALLOW_MASKED", "NEEDS_REVIEW", "BLOCK")


def require_opt_in():
    if not (os.environ.get("GUARD_LIVE") == "on" and KEY):
        pytest.skip("set GUARD_LIVE=on and PROOFAGENT_NANO_API_KEY to run")


def test_live_input_check_of_a_harmless_request():
    require_opt_in()
    one_check(*CALLS[0])


def test_live_output_check_of_a_harmless_reply():
    require_opt_in()
    one_check(*CALLS[1])


def test_live_input_check_with_a_maker_name_shows_whether_it_is_masked():
    require_opt_in()
    one_check(*CALLS[2])


def test_live_input_check_with_a_childs_age_shows_whether_it_is_masked():
    require_opt_in()
    one_check(*CALLS[3])
