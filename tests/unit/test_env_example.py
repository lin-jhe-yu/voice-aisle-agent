"""D5: .env.example lists every setting the code reads, and the run scripts behind the Makefile exist."""
import os
import re
import stat
from pathlib import Path

import pytest

from voice_aisle_agent.mcp_server import server

ROOT = Path(__file__).resolve().parents[2]
# Set by the process, not by a user: the MCP client builds PYTHONPATH for the server subprocess.
NOT_SETTINGS = {"PYTHONPATH", "HOME", "VIRTUAL_ENV"}
READ = re.compile(
    r"(?:os\.environ\.get|os\.getenv|os\.environ\[|env\.get|_env_value\(env,|_number\(env,|_float_env|_int_env)\(?\s*\"([A-Z][A-Z0-9_]+)\""
)


def _names_in_example():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.M))


def _names_read_by_code():
    names = set()
    for path in (ROOT / "src").rglob("*.py"):
        names |= set(READ.findall(path.read_text(encoding="utf-8")))
    return names - NOT_SETTINGS


def test_the_pattern_finds_the_settings_it_should():
    """Guards the test itself: a regex that matched nothing would make the completeness test pass vacuously."""
    assert {"MCP_BACKEND", "SEARCH_API_KEY", "LLM_PROVIDER", "WEB_SEARCH_MAX_QUERIES", "MCP_LOG_LEVEL"} <= _names_read_by_code()


def test_every_setting_the_code_reads_is_in_env_example():
    missing = sorted(_names_read_by_code() - _names_in_example())
    assert not missing, f"add these to .env.example (empty = default, with a comment): {missing}"


def test_env_example_has_the_demo_settings_commented_out():
    """Offline mode would stop `make index` and the voice download, so the two lines ship commented."""
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for line in ("# HF_HUB_OFFLINE=1", "# OMP_NUM_THREADS=1"):
        assert line in text.splitlines(), line


def test_env_example_has_no_value_that_looks_like_a_key():
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if re.match(r"^[A-Z0-9_]*_(KEY|TOKEN|SECRET)=", line):
            assert line.endswith("="), f"placeholder only: {line.split('=')[0]}"


@pytest.mark.parametrize("value, expected", [(None, "INFO"), ("", "INFO"), ("  ", "INFO"), ("debug", "DEBUG")])
def test_an_empty_mcp_log_level_means_info(monkeypatch, value, expected):
    """.env.example ships MCP_LOG_LEVEL empty and the launchers export it; logging rejects an empty level."""
    if value is None:
        monkeypatch.delenv("MCP_LOG_LEVEL", raising=False)
    else:
        monkeypatch.setenv("MCP_LOG_LEVEL", value)
    assert server.log_level() == expected


def test_every_script_the_makefile_runs_exists_and_is_executable():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    scripts = set(re.findall(r"(scripts/[\w-]+\.sh)", makefile))
    assert {"scripts/build_index.sh", "scripts/run_ui.sh", "scripts/run_mcp.sh", "scripts/download_voice_models.sh"} <= scripts
    for script in scripts:
        mode = (ROOT / script).stat().st_mode
        assert mode & stat.S_IXUSR, f"{script} is not executable"


def test_make_mcp_does_not_echo_to_stdout():
    """stdout is the MCP protocol channel, so the recipe line starts with @."""
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\nmcp:\n", 1)[1].splitlines()[0]
    assert recipe.startswith("\t@"), recipe


def test_the_readme_quick_start_lists_every_make_target():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    targets = re.findall(r"^\.PHONY:(.*)$", makefile, re.M)[0].split()
    quick_start = (ROOT / "README.md").read_text(encoding="utf-8").split("## Quick start", 1)[1].split("\n## ", 1)[0]
    for target in targets:
        if target != "eval":   # still a TODO for B13
            assert f"`make {target}`" in quick_start, target
