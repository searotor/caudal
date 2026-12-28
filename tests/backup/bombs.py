"""Small copies whose database takes gigabytes to read: ``python -m tests.backup.bombs write <kind>
<file>`` makes one and ``... look <file>`` asks for it to be examined, as the application does.

The second prints how the database is refused and the most memory, in MB, of this process (what the
application would take) and of the one that looks at it."""

from __future__ import annotations

import json
import resource
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from app.backup.examine import examine
from app.backup.format import CopyError
from app.db.engine import create_db_engine, head_revision, upgrade_to_head

NUMBERS = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?) "
LONG = "replace(hex(zeroblob(30000000)), '0', 'x')"  # 60 MB
USER = """INSERT INTO app_user (username, password_hash, role, locale, must_change_password,
    created_at, updated_at, password_changed_at)
    SELECT 'user' || i, '$argon2id$v=19$m=65536,t=3,p=4$'
    || {hash}, 'admin', 'en', 0, '2025-01-01T00:00:00.000Z', '2025-01-01T00:00:00.000Z',
    '2025-01-01T00:00:00.000Z' FROM n"""
KINDS: dict[str, tuple[str, int]] = {
    "views": (
        "INSERT INTO sqlite_master SELECT 'view', 'v' || i, 'v' || i, 0, 'CREATE VIEW v' || i || "
        "' AS SELECT ' || substr(replace(hex(zeroblob(20000)), '0', '1,'), 1, 79999) || '1' FROM n",
        600,
    ),
    "one long statement": (
        "INSERT INTO sqlite_master SELECT 'view', 'v', 'v', 0, 'CREATE VIEW v AS SELECT ' || "
        "replace(hex(zeroblob(400000)), '0', '1,') || '1' FROM n",
        1,
    ),
    "many objects": (
        "INSERT INTO sqlite_master SELECT 'view', 'v' || i, 'v' || i, 0, 'CREATE VIEW v' || i || "
        "' AS SELECT 1' FROM n",
        20_000,
    ),
    "revisions": (f"INSERT INTO alembic_version SELECT i || {LONG} FROM n", 4),  # noqa: S608
    "many revisions": ("INSERT INTO alembic_version SELECT 'r' || i FROM n", 1_000_000),
    "password hash": (USER.format(hash=LONG), 2),
    "many users": (USER.format(hash="'x'"), 200_000),
    "settings": (
        "INSERT INTO setting SELECT 'k' || i, '\"' || replace(hex(zeroblob(450000)), '0', 'x') || "
        "'\"' FROM n",
        40,
    ),
}


def database(path: Path, kind: str) -> None:
    engine = create_db_engine(path)
    upgrade_to_head(engine)
    engine.dispose()
    statement, times = KINDS[kind]
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA writable_schema=ON")
        conn.execute(NUMBERS + statement, (times,))
        conn.commit()


def look(path: Path) -> dict[str, object]:
    """In a process that has not written the database, which also takes memory."""

    def peak(who: int) -> int:
        return resource.getrusage(who).ru_maxrss // 1024

    before = peak(resource.RUSAGE_SELF)
    reason = "accepted"
    try:
        examine(path, head_revision())
    except CopyError as exc:
        reason = exc.reason
    return {
        "reason": reason, "before": before, "here": peak(resource.RUSAGE_SELF),
        "child": peak(resource.RUSAGE_CHILDREN),
    }  # fmt: skip


if __name__ == "__main__":
    if sys.argv[1] == "write":
        database(Path(sys.argv[3]), sys.argv[2])
    else:
        sys.stdout.write(json.dumps(look(Path(sys.argv[2]))) + "\n")
