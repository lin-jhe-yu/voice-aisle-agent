"""Runner checks that do not require the optional ProofAgent environment."""

import json
from unittest.mock import Mock

import pytest

from eval import run_proofagent as runner


def test_version_guard_matches_eval_requirements(monkeypatch):
    requirements = (runner.CONFIG.parent / "requirements.txt").read_text().splitlines()
    distribution, pinned = next(line for line in requirements if line.startswith("proofagent-harness==")).split("==")
    installed_version = Mock(return_value=pinned)
    monkeypatch.setattr(runner, "version", installed_version)

    runner._check_harness_version()
    installed_version.assert_called_once_with(distribution)
    installed_version.return_value = "0.0.0"
    with pytest.raises(RuntimeError, match="pinned ProofAgent Harness"):
        runner._check_harness_version()


def test_early_failure_writes_unavailable_receipt_fields(tmp_path, monkeypatch):
    async def fail_before_grading(config, receipt, output, key):
        raise RuntimeError("fixture initialization failed")

    monkeypatch.setattr(runner, "evaluate", fail_before_grading)
    monkeypatch.setenv("PROOFAGENT_JUDGE_API_KEY", "offline-placeholder")
    monkeypatch.delenv("PROOFAGENT_JUDGE_MODEL", raising=False)
    out = tmp_path / "smoke"
    assert runner.main(["--output", str(out)]) == 1
    receipt = json.loads((out / "run.json").read_text())
    assert receipt["status"] == "failed" and receipt["error_type"] == "RuntimeError"
    assert receipt["calibration_available"] is None and receipt["metrics"] is None
