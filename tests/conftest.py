"""Shared pytest setup.

Stops early, with one clear message, when the tests are run outside the project environment.
Without this check, every test module that imports the package fails at collection with its own
ModuleNotFoundError traceback, which looks like a code problem but is an environment problem.
"""
import importlib.util
import sys

import pytest


def pytest_configure(config):
    if importlib.util.find_spec("voice_aisle_agent") is None:
        pytest.exit(
            "The package 'voice_aisle_agent' is not installed in this Python "
            f"({sys.executable}).\n"
            "You are probably not in the project environment. From the repo folder run:\n"
            "    source .venv/bin/activate\n"
            '    pip install -e ".[dev]"      (only needed once)\n'
            "    python -m pytest",
            returncode=2,
        )
