"""The memory that a copy and its restoration need with a large database (5.f), measured in the
real process: ``python -m tests.backup.memory <folder> <megabytes>``. Prints, in MB, the size of
the database and of the copy, and the peak of each process before and after the work."""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from app.auth.modes import Mode
from tests.backup.process import Running

NOTE = "invented text of a movement, repeated to take up room. " * 8
FILL = """
INSERT INTO movement (account_id, type, trade_date, amount, currency, origin, dedupe_key,
    description)
WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?)
SELECT 1, 'contribution', date('2000-01-01', (i % 9000) || ' days'), 100000000, 'EUR', 'manual',
    printf('%064x', i), ? FROM n
"""


def fill(database: Path, megabytes: int) -> None:
    """Add invented movements to the first account of a stopped installation."""
    with closing(sqlite3.connect(database)) as conn:
        conn.execute(FILL, (megabytes * 1_000_000 // 780, NOTE))
        conn.commit()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def measure(base: Path, megabytes: int) -> dict[str, float]:
    found: dict[str, float] = {}
    mb = 1_000_000
    copy = base / "copy.caudal"
    with Running(base / "source", Mode.STANDALONE) as source:
        source.first_admin()
        source.add_institution("Invented Bank")
        source.add_account()
    database = base / "source" / "caudal.db"
    fill(database, megabytes)
    found["database"] = database.stat().st_size / mb
    with Running(base / "source", Mode.STANDALONE) as source:
        assert source.sign_in() == 200
        found["create, before"] = source.peak_memory() / mb
        start = time.monotonic()
        source.make_copy(copy)
        found["create, seconds"] = time.monotonic() - start
        found["create, peak"] = source.peak_memory() / mb
    found["copy"] = copy.stat().st_size / mb
    with Running(base / "target", Mode.STANDALONE) as target:
        target.first_admin()
        found["restore, before"] = target.peak_memory() / mb
        start = time.monotonic()
        target.send(copy)
        found["restore, seconds"] = time.monotonic() - start
        found["restore, peak"] = target.peak_memory() / mb
        start = time.monotonic()
        target.confirm()
        target.wait_for_log("RESTORE_FINISHED", 600)
        found["start again, seconds"] = time.monotonic() - start
        found["start again, peak"] = target.peak_memory() / mb
    return {k: round(v, 1) for k, v in found.items()}


if __name__ == "__main__":
    sys.stdout.write(json.dumps(measure(Path(sys.argv[1]), int(sys.argv[2])), indent=1) + "\n")
