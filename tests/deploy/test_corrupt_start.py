"""Phase 6 criterion 5 (local part): a damaged database prevents the start with a closed error.

Runs ``python -m app`` as a subprocess over a throwaway data directory (no Docker needed); the
container variant of the same check is in ``test_backup_restore.py``.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app.db.engine import create_db_engine, upgrade_to_head

REPO = Path(__file__).resolve().parents[2]
CLOSED = ("E_DB_CORRUPT", "E_DB_INTEGRITY", "E_DB_UNREADABLE")


def _migrated_db(data: Path) -> Path:
    data.mkdir(mode=0o700)
    db = data / "caudal.db"
    engine = create_db_engine(db)
    upgrade_to_head(engine)
    engine.dispose()
    for side in ("-wal", "-shm"):
        data.joinpath(f"caudal.db{side}").unlink(missing_ok=True)
    return db


def _start(data: Path) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "CAUDAL_DATA_DIR": str(data),
        "CAUDAL_TLS": "off",
        "CAUDAL_PORT": "18099",
        "CAUDAL_HOST": "127.0.0.1",
    }
    return subprocess.run(
        [sys.executable, "-m", "app"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def _overwrite_header(db: Path) -> None:
    with db.open("r+b") as fh:
        fh.write(b"\x00garbage-not-sqlite" * 8)


def _truncate_half(db: Path) -> None:
    os.truncate(db, (db.stat().st_size // 8192) * 4096)


def _overwrite_middle(db: Path) -> None:
    """Overwrite a page in use (the root of `movement`): integrity_check skips free pages, so a
    blind offset in the middle of the file would only sometimes hit live data."""
    with sqlite3.connect(db) as con:
        root = con.execute("select rootpage from sqlite_master where name = 'movement'").fetchone()
        page_size = con.execute("pragma page_size").fetchone()[0]
    con.close()
    with db.open("r+b") as fh:
        fh.seek((root[0] - 1) * page_size)
        fh.write(b"\xff" * page_size)


@pytest.mark.parametrize("damage", [_overwrite_header, _truncate_half, _overwrite_middle])
def test_a_damaged_database_stops_the_start_with_a_closed_error(tmp_path: Path, damage) -> None:  # type: ignore[no-untyped-def]
    db = _migrated_db(tmp_path / "data")
    damage(db)
    result = _start(tmp_path / "data")
    output = result.stdout + result.stderr
    assert result.returncode == 1, output
    assert "STARTUP_REFUSED" in output
    assert any(code in output for code in CLOSED), output
    assert "Traceback" not in output
    assert str(tmp_path) not in output  # closed codes only: no paths


def test_an_intact_database_starts_and_stops_cleanly(tmp_path: Path) -> None:
    """Control: the same procedure with no damage does not end in a refusal."""
    _migrated_db(tmp_path / "data")
    proc = subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=REPO,
        env={
            "PATH": os.environ.get("PATH", ""),
            "CAUDAL_DATA_DIR": str(tmp_path / "data"),
            "CAUDAL_TLS": "off",
            "CAUDAL_PORT": "18098",
            "CAUDAL_HOST": "127.0.0.1",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        assert proc.stdout is not None
        seen = ""
        for line in proc.stdout:
            seen += line
            if "LISTENING" in line or "STARTUP_REFUSED" in line:
                break
        assert "LISTENING" in seen, seen
    finally:
        proc.terminate()
        proc.wait(timeout=30)
