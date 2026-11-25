"""Shared pytest setup.

Stops early, with one clear message, when the tests are run outside the project environment.
Without this check, every test module that imports the package fails at collection with its own
ModuleNotFoundError traceback, which looks like a code problem but is an environment problem.
"""
import importlib.util
import json
import sys
from functools import cache
from pathlib import Path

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

    missing = [
        module for module in ("rfc3986_validator", "rfc3339_validator")
        if importlib.util.find_spec(module) is None
    ]
    if missing:
        pytest.exit(
            f"Missing JSON Schema format validators: {', '.join(missing)}.\n"
            "From the repo folder, reinstall the development dependencies and rerun pytest:\n"
            "    source .venv/bin/activate\n"
            '    python -m pip install -e ".[dev]"\n'
            "    python -m pytest",
            returncode=2,
        )


@pytest.fixture(scope="session")
def contract_validator():
    """Build validators against the local contract registry, including cross-file references."""
    from jsonschema import Draft202012Validator, FormatChecker
    from referencing import Registry, Resource

    contracts = Path(__file__).resolve().parents[1] / "docs" / "contracts"
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in contracts.glob("*.schema.json")}
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )

    formats = FormatChecker(formats=["uri", "date-time"])

    @cache
    def validator(schema_file: str, definition: str | None = None) -> Draft202012Validator:
        ref = schemas[schema_file]["$id"] + (f"#/$defs/{definition}" if definition else "")
        return Draft202012Validator({"$ref": ref}, registry=registry, format_checker=formats)

    return validator
