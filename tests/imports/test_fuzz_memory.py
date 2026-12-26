"""Criterion 6: the 10 000-example fuzz runs of the readers and the profile loader stay under
512 MB. They run in a child process; its peak resident memory comes from `getrusage`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LIMIT_BYTES = 512 * 1024 * 1024

# Runs pytest on the fuzz tests in a grandchild and reports the peak RSS of the children of
# this helper (ru_maxrss: bytes on macOS, KiB on Linux).
_RUNNER = """
import json, resource, subprocess, sys
done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                       "-m", "slow", *sys.argv[1:]], capture_output=True, text=True)
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
print(json.dumps({"code": done.returncode, "peak": peak, "tail": done.stdout[-400:]}))
"""


def peak_bytes(raw: int) -> int:
    """Normalise `ru_maxrss`: bytes on macOS, kibibytes elsewhere."""
    return raw if sys.platform == "darwin" else raw * 1024


def test_normalisation_of_the_unit() -> None:
    assert peak_bytes(1024) == (1024 if sys.platform == "darwin" else 1024 * 1024)


@pytest.mark.slow
def test_fuzz_of_readers_and_profile_loader_stays_under_512_mb() -> None:
    targets = [
        "tests/imports/test_readers_fuzz.py",
        "tests/imports/test_profile_yaml.py::test_fuzz_loader_10000",
    ]
    done = subprocess.run(  # noqa: S603 - this interpreter and the repository's own tests
        [sys.executable, "-I", "-c", _RUNNER, *targets],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=3000,
    )
    report = json.loads(done.stdout.strip().splitlines()[-1])
    assert report["code"] == 0, report["tail"]
    assert 0 < peak_bytes(report["peak"]) < LIMIT_BYTES
