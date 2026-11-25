"""Tool schemas for the MCP server, read from the JSON Schema contracts in docs/contracts/.

The contracts are the single source of truth: the server advertises the `request` definition of each
contract as the tool's input schema and the `response` definition as its output schema, and validates
every call against both. Nothing here copies a schema by hand, so a contract change shows up in tool
discovery without a code change.
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import jsonschema
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parents[3]


def contracts_dir() -> Path:
    """Folder holding the *.schema.json contracts (override with CONTRACTS_DIR)."""
    return Path(os.environ.get("CONTRACTS_DIR") or REPO_ROOT / "docs" / "contracts")


@dataclass(frozen=True)
class ToolContract:
    name: str            # MCP tool name, for example "rag.search"
    alias: str           # name for LLM function calling layers that reject dots, for example "rag_search"
    schema_file: str     # contract file in docs/contracts/
    title: str
    description: str


TOOL_CONTRACTS: dict[str, ToolContract] = {
    "rag.search": ToolContract(
        name="rag.search",
        alias="rag_search",
        schema_file="rag_search.schema.json",
        title="Private catalog search",
        description=(
            "Search the private Amazon 2020 Toys & Games catalog (vector search plus metadata filters). "
            "Use it for product facts: title, price, recommended age, piece count, brand. Every result "
            "carries a doc_id that must be cited. The catalog has no ratings, reviews, or ingredients."
        ),
    ),
    "web.search": ToolContract(
        name="web.search",
        alias="web_search",
        schema_file="web_search.schema.json",
        title="Live web search",
        description=(
            "Search the live web for current prices, availability, or ratings of a product. Results come "
            "only from allow-listed retail domains and each carries a source URL that must be cited. Use "
            "it when the user asks for current, latest, or in-stock information."
        ),
    ),
}

ALIASES: dict[str, str] = {c.alias: c.name for c in TOOL_CONTRACTS.values()}


def canonical_tool_name(name: str) -> str:
    """Map an alias such as 'rag_search' back to the MCP name 'rag.search'; other names pass through."""
    return ALIASES.get(name, name)


@lru_cache(maxsize=1)
def _load_all() -> dict[str, dict]:
    folder = contracts_dir()
    schemas = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.schema.json")}
    if not schemas:
        raise FileNotFoundError(f"No *.schema.json contracts found in {folder}")
    return schemas


@lru_cache(maxsize=1)
def _registry() -> Registry:
    return Registry().with_resources(
        [(s["$id"], Resource.from_contents(s)) for s in _load_all().values()]
    )


def _bundle(schema: dict) -> dict:
    """Return a self-contained copy of `schema`: external $refs to other contracts become local $defs.

    MCP clients and LLM providers cannot resolve our https://voice-aisle-agent.example/... ids, so the
    advertised schemas must not point outside themselves.
    """
    by_id = {s["$id"]: s for s in _load_all().values()}
    bundled = copy.deepcopy(schema)
    defs: dict[str, Any] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.split("#")[0] in by_id:
                target_id, _, fragment = ref.partition("#")
                target = by_id[target_id]
                key = Path(target_id).name.removesuffix(".schema.json")
                if key not in defs:
                    sub = copy.deepcopy(target)
                    for meta in ("$schema", "$id"):
                        sub.pop(meta, None)
                    defs[key] = sub
                    walk(sub)
                node["$ref"] = f"#/$defs/{key}{fragment}"
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(bundled)
    if defs:
        bundled.setdefault("$defs", {}).update(defs)
    return bundled


@lru_cache(maxsize=None)
def tool_schema(tool_name: str, part: str) -> dict:
    """The self-contained input ("request") or output ("response") schema of a tool."""
    contract = TOOL_CONTRACTS[tool_name]
    schema = _load_all()[contract.schema_file]["$defs"][part]
    return _bundle(schema)


@lru_cache(maxsize=None)
def _validator(tool_name: str, part: str) -> jsonschema.Draft202012Validator:
    contract = TOOL_CONTRACTS[tool_name]
    ref = _load_all()[contract.schema_file]["$id"] + f"#/$defs/{part}"
    return jsonschema.Draft202012Validator(
        {"$ref": ref}, registry=_registry(), format_checker=jsonschema.FormatChecker()
    )


def validation_errors(tool_name: str, part: str, payload: Any) -> list[str]:
    """Human-readable schema errors for a request or response; empty when it is valid."""
    errors = sorted(_validator(tool_name, part).iter_errors(payload), key=lambda e: list(e.path))
    return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors]
