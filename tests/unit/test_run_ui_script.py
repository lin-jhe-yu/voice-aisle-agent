"""scripts/run_ui.sh picks the page file with UI_VERSION: app.py by default, app_v3.py only for "v3".

The script is copied into a temp folder with a stand-in `python` that prints its arguments, so no Streamlit starts and the repo's own
.env and .venv are never read.
"""
import shutil
import stat
import subprocess
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_ui.sh"
APP = "src/voice_aisle_agent/ui/app.py"
APP_V3 = "src/voice_aisle_agent/ui/app_v3.py"
FLAGS = ["--browser.gatherUsageStats", "false"]


def _run(tmp_path, version=None, extra=()):
    (tmp_path / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, tmp_path / "scripts" / "run_ui.sh")
    shim = tmp_path / "bin"
    shim.mkdir()
    python = shim / "python"
    python.write_text('#!/bin/sh\nif [ "$1" = "-c" ]; then exit 0; fi\nfor a; do printf "%s\\n" "$a"; done\n')
    python.chmod(python.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{shim}:/usr/bin:/bin", "VIRTUAL_ENV": str(tmp_path)}
    if version is not None:
        env["UI_VERSION"] = version
    done = subprocess.run(["bash", str(tmp_path / "scripts" / "run_ui.sh"), *extra], env=env, capture_output=True, text=True, check=True)
    return done.stdout.split()


def test_without_ui_version_the_script_starts_the_current_page_exactly_as_before(tmp_path):
    assert _run(tmp_path) == ["-m", "streamlit", "run", APP, *FLAGS]


def test_ui_version_v3_starts_the_second_page(tmp_path):
    assert _run(tmp_path, "v3") == ["-m", "streamlit", "run", APP_V3, *FLAGS]


def test_any_other_value_falls_back_to_the_current_page(tmp_path):
    for number, value in enumerate(["", "v2", "V3", "v3 ", "app_v3", "1"]):
        assert _run(tmp_path / str(number), value) == ["-m", "streamlit", "run", APP, *FLAGS], repr(value)


def test_extra_arguments_still_go_to_streamlit_after_the_flags(tmp_path):
    assert _run(tmp_path, "v3", ["--server.port", "8502"]) == ["-m", "streamlit", "run", APP_V3, *FLAGS, "--server.port", "8502"]
