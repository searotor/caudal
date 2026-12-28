"""A cut at any step leaves the whole old installation or the whole new one (5.c)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_killed_at_every_step(tmp_path: Path) -> None:
    """In a process without threads, which can fork; see ``cuts.py``."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "tests.backup.cuts", str(tmp_path)],
        capture_output=True, text=True, timeout=110, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    cuts = json.loads(done.stdout.splitlines()[-1])
    assert cuts["leave"] >= 10
    assert cuts["place"] >= 10
    assert min(cuts.values()) >= 3, cuts
