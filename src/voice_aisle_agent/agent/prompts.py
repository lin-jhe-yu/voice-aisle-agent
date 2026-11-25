"""Read prompts from prompts/<name>.md at run time (hard rule 7: every prompt lives in prompts/ with its node and version).

A prompt file has a "Version: <x>" line and a "## System prompt" section. The trace records the file and the version
that were actually read, so a trace always points to the text that was sent to the model.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path



def default_prompts_dir(env=os.environ) -> Path:
    """The folder with the prompt files: $PROMPTS_DIR if it is set, else the repository's prompts/ folder.

    The repository folder is found from this file's place in a source checkout or an editable install. After a
    plain `pip install .` the package sits in site-packages and that path is wrong, so set PROMPTS_DIR there.
    """
    override = env.get("PROMPTS_DIR")
    return Path(override) if override else Path(__file__).resolve().parents[3] / "prompts"


PROMPTS_DIR = default_prompts_dir()   # tests may point it elsewhere


class PromptError(RuntimeError):
    """A prompt file is missing or does not have the parts the code needs."""


@dataclass(frozen=True)
class Prompt:
    file: str        # as written in the trace, for example "prompts/router.md"
    version: str
    system: str      # the text of the "## System prompt" section


def load_prompt(name: str) -> Prompt:
    path = Path(PROMPTS_DIR) / f"{name}.md"
    file = f"prompts/{name}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PromptError(f"Prompt file {file} not found (looked in {path}). Every prompt must live in prompts/; set PROMPTS_DIR if the package is not run from a source checkout.") from None
    version = re.search(r"^Version:\s*(\S+)\s*$", text, re.MULTILINE)
    if not version:
        raise PromptError(f"{file} has no 'Version: <number>' line.")
    section = re.search(r"^## System prompt[ \t]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section or not section.group(1).strip():
        raise PromptError(f"{file} has no '## System prompt' section.")
    return Prompt(file=file, version=version.group(1), system=section.group(1).strip())
