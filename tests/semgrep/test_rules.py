"""Runs the semgrep rule tests and checks that the application code is clean.

Skipped when semgrep is not installed (CI installs it; locally: `uv tool install semgrep`).
"""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SEMGREP = shutil.which("semgrep") or str(Path.home() / ".local" / "bin" / "semgrep")

pytestmark = pytest.mark.skipif(not Path(SEMGREP).exists(), reason="semgrep not installed")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "SEMGREP_SEND_METRICS": "off", "SEMGREP_ENABLE_VERSION_CHECK": "0"}
    return subprocess.run(  # noqa: S603  # nosec B603
        [SEMGREP, *args, "--metrics=off"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        check=False,
    )


@pytest.mark.parametrize("fixture", ["tests/semgrep/caudal.py", "tests/semgrep/calc/caudal.py"])
def test_rule_fixtures(fixture: str) -> None:
    result = run("--test", "--config", ".semgrep/caudal.yml", fixture)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "All tests passed" in result.stdout + result.stderr


def test_app_is_clean() -> None:
    result = run("--config", ".semgrep", "--error", "--quiet", "app")
    assert result.returncode == 0, result.stdout + result.stderr
