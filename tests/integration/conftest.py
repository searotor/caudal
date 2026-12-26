"""Fixtures shared by the phase 4 integration tests (the demo is generated once per session)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests.integration.recon_world import Baseline, build_baseline

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def phase4_demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The demo files (seed 42, without ``--large``) in a temporary directory."""
    out = tmp_path_factory.mktemp("demo4")
    subprocess.run(  # noqa: S603 - trusted: this interpreter and the repository's own script
        [sys.executable, str(REPO / "demo" / "generate.py"), "--out", str(out), "--seed", "42"],
        check=True,
        capture_output=True,
    )
    return out


@pytest.fixture(scope="session")
def baseline(phase4_demo: Path, tmp_path_factory: pytest.TempPathFactory) -> Baseline:
    return build_baseline(phase4_demo, tmp_path_factory.mktemp("data4"))
