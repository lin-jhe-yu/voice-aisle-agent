"""prompts/guardrails.md is documentation of age_safety.py, not a prompt: it says so, quotes the real constants and flag names, and no code loads it.

No network, no keys. The doc is checked against the code it describes so the two cannot drift apart silently.
"""
import re
from pathlib import Path

from voice_aisle_agent.agent.guardrails import age_safety

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "prompts" / "guardrails.md").read_text(encoding="utf-8")
SAFETY_DOC = (ROOT / "docs" / "safety.md").read_text(encoding="utf-8")
CODE = (ROOT / "src" / "voice_aisle_agent" / "agent" / "guardrails" / "age_safety.py").read_text(encoding="utf-8")
HEADER = "No code loads this file and no model reads it; the Python code decides."
CONSTANTS = ("UNDER_3", "COLLECTOR_AGE", "CONFLICT_GAP", "PIECE_EXCLUDE_AT", "PIECE_CAUTION_AT", "PIECE_CAUTION_AGE")


def test_the_header_says_the_file_is_documentation_that_no_code_loads_and_no_model_reads():
    assert "Documentation of the rules in `src/voice_aisle_agent/agent/guardrails/age_safety.py`." in DOC and HEADER in DOC


def test_no_code_loads_the_file():
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "guardrails.md" not in text and 'load_prompt("guardrails")' not in text, path


def test_the_version_is_0_3_and_docs_safety_quotes_the_same_version():
    version = re.search(r"^Version: (\S+)", DOC, re.MULTILINE).group(1)
    assert version == "0.3"
    assert f"`prompts/guardrails.md` (version {version})" in SAFETY_DOC


def test_every_constant_is_quoted_with_its_real_value():
    for name in CONSTANTS:
        assert f"`{name}` = {getattr(age_safety, name)}" in DOC, name


def test_every_flag_the_policy_sets_is_named_in_the_doc_and_every_flag_in_the_doc_exists():
    in_code = set(re.findall(r'flag\("([a-z_0-9]+)"\)', CODE))
    assert in_code >= {"age_not_stated", "small_parts_warning", "high_piece_count", "age_conflict", "child_age_unknown"}
    for name in in_code:
        assert f"`{name}`" in DOC, name
    named = set(re.findall(r"`([a-z]+(?:_[a-z0-9]+)+)`", DOC)) - {"safety_blocked"}
    flags_like = {n for n in named if n.startswith(("age_", "small_", "high_", "child_")) and not n.isupper()}
    assert flags_like <= in_code | {"age_safety"}, flags_like - in_code
