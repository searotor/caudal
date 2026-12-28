"""The database inside a copy: looking at it without trusting it, and leaving out what is not for
another installation (stage 5, 5.2 and 5.5). Everything here works on a file of ``<data>/tmp``."""

from __future__ import annotations

import re
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Final

from sqlalchemy import (
    LargeBinary,
    cast,
    column,
    create_engine,
    delete,
    event,
    func,
    literal,
    or_,
    select,
    table,
    update,
)
from sqlalchemy.dialects import sqlite
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.backup.format import CopyError
from app.backup.schema import same_schema
from app.db import models as m
from app.imports.grid_service import drop_grid

# What belongs to this machine, to its keys or to what is going on in it now. The check values of
# the keys are written again at the first start.
_LEFT_OUT: Final = (
    "setup_token_sha256",
    "setup_token_expires_at",
    "admin_promotion_notices",
    "premigration_clean_start",
    "wipe_copies_pending",
    "allowed_hosts",
)
_LEFT_OUT_PREFIXES: Final = ("credential_notices.", "key_check.", "key_check2.")
_MAX_VALUE: Final = 16 * 2**20  # of one value; what the application stores is far smaller
# Of SQLite in the process that looks at a received copy: 256 MiB.
_MAX_HEAP: Final = "PRAGMA hard_heap_limit=268435456"
# The bytes that one value can have, in any column: SQLite keeps a text in a number too. What the
# application writes elsewhere is at most 500 characters or a detail of 2048 bytes.
_LONGEST: Final = 4096
_LONGER: Final = {
    ("import_batch", "counts"): 2**16,
    ("import_batch", "state"): 2**20,  # what a rollback needs of each account
    ("import_grid_row", "cells"): 5 * 2**20,  # 200 cells of 4096 characters
    ("import_grid_row", "orig_cells"): 5 * 2**20,
    ("import_profile", "yaml"): 2**16,
    ("import_row", "payload"): 5 * 2**20,
    ("movement_match", "original"): 4 * 8192,
    ("setting", "value"): 2**20,
}
_MOST_ROWS: Final = {"app_user": 1000, "ha_user": 1000, "setting": 5000}  # they are read whole
_MAX_SETTINGS: Final = 16 * 2**20  # of all the settings together
_MAX_SQL: Final = 1_000_000
_MAX_SECONDS: Final = 1800.0
_SQLITE_MAGIC: Final = b"SQLite format 3\x00"
_REVISION: Final = re.compile(r"[0-9A-Za-z_]{1,32}")


def limit_heap() -> None:
    """The most memory that SQLite takes in this whole process, from here on."""
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute(_MAX_HEAP)


def _open_untrusted(path: Path) -> sqlite3.Connection:
    """Read only, and nothing that the file says is run: no views, no triggers, no functions
    named by its schema, no extensions (off unless they are asked for)."""
    uri = f"{path.absolute().as_uri()}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, cached_statements=0)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_VIEW, False)
    conn.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE)
    conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, _MAX_SQL)
    conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    deadline = time.monotonic() + _MAX_SECONDS
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 100_000)
    conn.execute("PRAGMA cell_size_check=ON")
    return conn


def inspect(path: Path, revision: str) -> None:
    """Refuse a database that is not exactly one that Caudal could have written at ``revision``.

    The schema goes first: until it is known to be ours, no table is read."""
    with path.open("rb") as handle:
        if handle.read(len(_SQLITE_MAGIC)) != _SQLITE_MAGIC:
            raise CopyError("database_header")
    try:
        with closing(_open_untrusted(path)) as conn:
            if not same_schema(conn, revision):
                raise CopyError("database_schema")
            # cut short: a value can be as long as the file
            found = conn.execute("SELECT substr(version_num, 1, 40) FROM alembic_version")
            if found.fetchmany(2) != [(revision,)]:
                raise CopyError("database_revision")
            _require_short(conn)
            if conn.execute("PRAGMA encoding").fetchone() != ("UTF-8",):
                raise CopyError("database_encoding")
            if conn.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
                raise CopyError("database_integrity")
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise CopyError("database_references")
    except (sqlite3.Error, UnicodeDecodeError, OverflowError, MemoryError):
        raise CopyError("database_unreadable") from None


def _require_short(conn: sqlite3.Connection) -> None:
    """No value is longer than the ones we write. The schema is already known to be ours."""
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")
    for name in [str(r[0]) for r in tables]:
        names = [str(r[0]) for r in conn.execute("SELECT name FROM pragma_table_info(?)", (name,))]
        source = table(name, *(column(n) for n in names))
        row = select(literal(1)).select_from(source).limit(1)
        long = or_(
            *(
                func.length(cast(c, LargeBinary)) > _LONGER.get((name, c.name), _LONGEST)
                for c in source.c
            )
        )
        queries = [row.where(long)]
        if name in _MOST_ROWS:
            queries.append(row.offset(_MOST_ROWS[name]))
        for query in queries:
            options = {"literal_binds": True}
            text = str(query.compile(dialect=sqlite.dialect(), compile_kwargs=options))
            if conn.execute(text).fetchone() is not None:
                raise CopyError("database_long_values")
    (total,) = conn.execute("SELECT sum(length(CAST(value AS BLOB))) FROM setting").fetchone()
    if (total or 0) > _MAX_SETTINGS:
        raise CopyError("database_long_values")


def revision_of(path: Path) -> str:
    """The revision a database says it has, for a copy made by this very application."""
    with closing(_open_untrusted(path)) as conn:
        (value,) = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if not isinstance(value, str) or not _REVISION.fullmatch(value):
        raise CopyError("database_revision")
    return value


def _pragmas(connection: Any, _record: Any) -> None:
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=DELETE")  # a single file, with nothing beside it
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA secure_delete=ON")  # what is left out does not stay in free pages
    finally:
        cursor.close()


@contextmanager
def session_on(path: Path) -> Iterator[Session]:
    """A transaction on a copy. Not the engine of the application: that one leaves a WAL beside
    the file and tells the caches that the data of the installation changed.

    Only for a snapshot of ours or for what ``inspect`` accepted: the schema is trusted here. With
    ``trusted_schema=OFF`` the SQLite of the image (3.40) refuses the ``CHECK (json_valid(...))``
    of our own tables when it opens a database to write."""
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)
    event.listen(engine, "connect", _pragmas)
    try:
        with Session(engine, expire_on_commit=False) as session, session.begin():
            yield session
    finally:
        engine.dispose()


def leave_out(session: Session) -> None:
    """Remove the open sessions, the notices and delays of signing in, the previews that were not
    imported and the notes about this machine. The database is at the current revision."""
    session.execute(delete(m.UserSession))
    session.execute(
        update(m.AppUser).values(
            failed_logins=0, next_attempt_at=None, slow_failures=0, last_failed_at=None
        )
    )
    session.execute(
        delete(m.Setting).where(
            or_(
                m.Setting.key.in_(_LEFT_OUT),
                *(m.Setting.key.startswith(p, autoescape=True) for p in _LEFT_OUT_PREFIXES),
            )
        )
    )
    previews = list(
        session.scalars(
            select(m.ImportBatch.id).where(m.ImportBatch.status == m.BatchStatus.PREVIEW)
        )
    )
    for batch_id in previews:  # as `Importer.expire_previews` leaves them
        session.execute(delete(m.ImportRow).where(m.ImportRow.batch_id == batch_id))
        drop_grid(session, batch_id)
        session.execute(
            update(m.ImportBatch)
            .where(m.ImportBatch.id == batch_id)
            .values(status=m.BatchStatus.EXPIRED, state="{}")
        )
