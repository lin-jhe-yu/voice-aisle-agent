"""Smoke test: the package installs and every subpackage can be imported."""
import importlib

import pytest

SUBPACKAGES = [
    "voice_aisle_agent",
    "voice_aisle_agent.data",
    "voice_aisle_agent.indexing",
    "voice_aisle_agent.mcp_server",
    "voice_aisle_agent.agent",
    "voice_aisle_agent.agent.nodes",
    "voice_aisle_agent.agent.guardrails",
    "voice_aisle_agent.voice",
    "voice_aisle_agent.ui",
]


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports(name):
    assert importlib.import_module(name) is not None
