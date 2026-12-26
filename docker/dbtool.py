#!/usr/bin/env python3
"""Consistent SQLite snapshot for copies made while the application runs (SPEC 11, 12).

    dbtool.py snapshot   online backup of caudal.db to <data>/snapshot/caudal.db
    dbtool.py restore    if caudal.db is missing but a snapshot exists (a restored copy), put the
                         snapshot in place (run by hand: nothing restores it on its own)
    dbtool.py cleanup    delete the snapshot

A hot copy of ``caudal.db`` plus ``-wal`` taken file by file can be torn; the SQLite online backup
API cannot. It is for the standalone image: the add-on uses a cold backup of the whole of /data
(``addon/config.yaml``). Standard library only; messages are closed codes (no
paths, names or amounts).
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import stat
import sys
from pathlib import Path

DATA = Path(os.environ.get("CAUDAL_DATA_DIR", "/data"))
DB = DATA / "caudal.db"
SNAP_DIR = DATA / "snapshot"
SNAP = SNAP_DIR / "caudal.db"
PARTIAL = SNAP_DIR / "caudal.db.partial"
FILE_MODE = 0o600
DIR_MODE = 0o700


def _open_new(path: Path) -> int:
    """Create ``path`` exclusively and never through a symbolic link (F5-M2)."""
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)


def _snapshot_dir_ok() -> bool:
    """``snapshot/`` is a real directory of ours (lstat: a link is never followed)."""
    try:
        info = os.lstat(SNAP_DIR)
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()


def _say(code: str) -> None:
    sys.stderr.write(f"caudal-dbtool {code}\n")


def _integrity_ok(conn: sqlite3.Connection) -> bool:
    return [row[0] for row in conn.execute("PRAGMA integrity_check")] == ["ok"]


def snapshot() -> int:
    if not DB.is_file() or DB.is_symlink():
        _say("E_NO_DATABASE")
        return 1
    SNAP_DIR.mkdir(mode=DIR_MODE, exist_ok=True)
    if not _snapshot_dir_ok():
        _say("E_SNAPSHOT_DIR")
        return 1
    SNAP_DIR.chmod(DIR_MODE)
    PARTIAL.unlink(missing_ok=True)  # unlink removes a planted link, never its target
    try:
        os.close(_open_new(PARTIAL))  # exclusive, no link followed; SQLite fills it in
    except OSError:
        _say("E_SNAPSHOT_FAILED")
        return 1
    try:
        source = sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True, timeout=60)
        dest = sqlite3.connect(PARTIAL)
        try:
            source.backup(dest)
            dest.commit()
            if not _integrity_ok(dest):
                _say("E_SNAPSHOT_INTEGRITY")
                return 1
            dest.execute("PRAGMA journal_mode=DELETE")  # a single self-contained file
        finally:
            dest.close()
            source.close()
    except sqlite3.Error:
        _say("E_SNAPSHOT_FAILED")
        PARTIAL.unlink(missing_ok=True)
        return 1
    PARTIAL.chmod(FILE_MODE)
    PARTIAL.replace(SNAP)
    return 0


def restore() -> int:
    if DB.exists() or DB.is_symlink():
        return 0  # a live database wins; a snapshot is only for a restored backup
    if not SNAP_DIR.exists() and not SNAP_DIR.is_symlink():
        return 0  # a fresh install
    if not _snapshot_dir_ok():
        _say("E_SNAPSHOT_DIR")
        return 1
    if not SNAP.is_file() or SNAP.is_symlink():
        return 0  # a fresh install
    try:
        conn = sqlite3.connect(f"{SNAP.as_uri()}?mode=ro", uri=True)
        try:
            if not _integrity_ok(conn):
                _say("E_RESTORE_INTEGRITY")
                return 1
        finally:
            conn.close()
    except sqlite3.Error:
        _say("E_RESTORE_UNREADABLE")
        return 1
    partial = DATA / "caudal.db.restoring"
    partial.unlink(missing_ok=True)  # a planted link is removed, never followed
    try:
        source_fd = os.open(SNAP, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(source_fd, "rb") as source, os.fdopen(_open_new(partial), "wb") as target:
            shutil.copyfileobj(source, target)
    except OSError:
        _say("E_RESTORE_FAILED")
        partial.unlink(missing_ok=True)
        return 1
    for suffix in ("-wal", "-shm"):  # of the database that is gone, never of this one
        DB.with_name(DB.name + suffix).unlink(missing_ok=True)
    partial.replace(DB)
    shutil.rmtree(SNAP_DIR, ignore_errors=True)
    _say("I_RESTORED")
    return 0


def cleanup() -> int:
    if SNAP_DIR.is_symlink() or (SNAP_DIR.exists() and not _snapshot_dir_ok()):
        _say("E_SNAPSHOT_DIR")
        return 1
    with contextlib.suppress(OSError):
        shutil.rmtree(SNAP_DIR)
    return 0


def main(argv: list[str]) -> int:
    commands = {"snapshot": snapshot, "restore": restore, "cleanup": cleanup}
    if len(argv) != 1 or argv[0] not in commands:
        _say("E_USAGE")
        return 2
    return commands[argv[0]]()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
