"""A small prepared copy does not exhaust the memory of the application (security review, M1)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.backup.bombs import KINDS

MOST_HERE = 40  # MB more than before asking
MOST_CHILD = 700  # MB: with the application, under the 1536 of the compose example


@pytest.mark.parametrize("kind", KINDS)
def test_memory_of_a_prepared_database(kind: str, tmp_path: Path) -> None:
    def run(*args: str) -> str:
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "tests.backup.bombs", *args],
            check=True, timeout=100, capture_output=True, text=True,
        )  # fmt: skip
        return done.stdout

    path = str(tmp_path / "bomb.db")
    run("write", kind, path)
    seen = json.loads(run("look", path).splitlines()[-1])
    assert seen["reason"] in {"database_unreadable", "database_schema", "database_revision",
                              "database_long_values", "check_memory"}, seen  # fmt: skip
    assert seen["here"] - seen["before"] < MOST_HERE, seen
    assert seen["child"] < MOST_CHILD, seen
