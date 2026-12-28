"""Engine factory, session factory and startup checks (SPEC 4.1, 12)."""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.core.textnorm import search_fold
from app.db.audit import install_audit
from app.logging import log_event

_log = logging.getLogger("caudal.db")

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
BUSY_TIMEOUT_MS = 5000


class DatabaseStartupError(RuntimeError):
    """The database cannot be used. `code` is a closed error code (no data in the message)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _set_pragmas(dbapi_connection: Any, _record: Any) -> None:
    # pysqlite's legacy transaction control opens a transaction only before the first write, so a
    # check-then-write service would run its check outside the write lock (TOCTOU, F4-A1).
    # Disable it: `_begin` emits the BEGIN itself (SQLAlchemy "serializable" recipe).
    dbapi_connection.isolation_level = None
    # the text search of Movements (0.1.0.dev11): case and accents folded in Python
    dbapi_connection.create_function("caudal_fold", 1, search_fold, deterministic=True)
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA secure_delete=ON")  # deleted rows are overwritten (LCE-I7)
    finally:
        cursor.close()


_WRITE_OPTION = "caudal_write"
_WRITE_ENGINE_ATTR = "_caudal_write_engine"  # the option engine, stored on its parent engine
_WRITE_ENGINES_LOCK = threading.Lock()
_OPEN_WRITES = threading.local()  # per thread: {id(engine): open write transactions}


def truncate_wal(factory: sessionmaker[Session]) -> bool:
    """Move the WAL into the database and empty it, so that purged rows do not stay in it
    (THREAT_MODEL LCE-I7). Outside any transaction. False if the database was busy (a reader held
    it past ``busy_timeout``): the WAL keeps those pages until a later checkpoint."""
    connection = factory.kw["bind"].raw_connection()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            rows = cursor.fetchall()
        finally:
            cursor.close()
    finally:
        connection.close()
    return bool(rows) and rows[0][0] == 0


class NestedWriteSessionError(RuntimeError):
    """A write session was opened while another one of the same engine is open in this thread.

    SQLite has one writer: the second `BEGIN IMMEDIATE` would wait for the lock held by the first
    (this very thread) until `busy_timeout` and then fail with "database is locked". Fail at once.
    """


class ReadOnlySessionError(RuntimeError):
    """A session not opened with `begin()` tried to write (new, modified or deleted objects)."""


_write_generation_lock = threading.Lock()
_write_generation = 0


def _bump_write_generation() -> None:
    global _write_generation
    with _write_generation_lock:
        _write_generation += 1


def write_generation() -> int:
    """A number that changes whenever data is written and when that write commits, in any
    session of this process (0.1.0.dev15): a cache of something computed from the database is
    valid only while it stays the same as when the computation started.

    Writes that only keep accounts, sessions and the audit trail (``NON_DATA_TABLES`` and
    ``BOOKKEEPING_SETTINGS``) leave it alone: an anonymous failed sign-in must not empty the
    caches (1.0.0rc3). Every other table counts, a new one included; of the derived cache, all but
    the rows that its own refill installs (``DERIVED_ROWS``)."""
    with _write_generation_lock:
        return _write_generation


# What no cached result is computed from. Adding a table here needs the test of
# `tests/api/test_generation.py`, which records what the cached computations read.
NON_DATA_TABLES: frozenset[str] = frozenset(
    {"app_user", "user_session", "ha_user", "ha_grant", "audit_log", "provider_usage"}
)
# Rows of `setting` of the same kind: a key, or a prefix ending in a dot. They also stay out of
# the full export.
BOOKKEEPING_SETTINGS: tuple[str, ...] = (
    "setup_token_sha256",
    "setup_token_expires_at",
    "admin_promotion_notices",
    "credential_notices.",
    "premigration_clean_start",
    "wipe_copies_pending",
    "daily_values_version",  # app/db/value_cache.py: how the cached rows were computed
    "budget_version",  # app/budget/upgrade.py: how the keys of texts and the budget are kept
    "key_check.",  # old check names, deleted at start (app/db/datadir.py)
    "key_check2.",  # app/db/datadir.py: a check value of each key, never the key
)
# The only statements on `setting` that can be bookkeeping: one row, found by its key alone, as
# the ORM writes them; with the position of the key among the parameters. Anything else (several
# keys, another condition) counts as a write of data.
_ONE_SETTING: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r'INSERT INTO setting \("key", value\) VALUES \(\?, \?\)'), 0),
    (re.compile(r'UPDATE setting SET value=\? WHERE setting\."key" = \?'), -1),
    (re.compile(r'DELETE FROM setting WHERE setting\."key" = \?'), 0),
)
# Execution option of the statements that install the rows of the derived cache, which only
# app/db/value_cache.py uses: they hold what the calculation that is running has just given, so
# they do not make it stale. It is a mark of each statement, not of the tables: a delete by
# `invalidate_cache` or `clear_cache` still counts, because the data behind the rows did change.
DERIVED_ROWS = "caudal_derived_rows"
DERIVED_TABLES: frozenset[str] = frozenset({"daily_account_value", "daily_flow"})
_DATA_DIRTY = "caudal_data_dirty"
_COMMITTING = threading.local()
_READ_STATEMENT = re.compile(
    r"\s*(?:SELECT|PRAGMA|BEGIN|SAVEPOINT|RELEASE|ROLLBACK|COMMIT|EXPLAIN)\b", re.IGNORECASE
)
_CTE = re.compile(r"\s*WITH\b", re.IGNORECASE)
_CTE_WRITE = re.compile(r"\b(?:INSERT|UPDATE|DELETE|REPLACE\s+INTO)\b", re.IGNORECASE)

_categorisation_generation = 0
_CATEGORISATION_DIRTY = "caudal_categorisation_dirty"
_WRITE_STATEMENT = re.compile(
    r"\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE|DELETE\s+FROM)\s+\"?(\w+)",
    re.IGNORECASE,
)
# What a category suggestion is computed from. `setting` only counts for its own key.
_CATEGORISATION_TABLES = frozenset(
    {
        "movement",
        "category",
        "category_rule",
        "account",
        "deposit",
        "loan_payment_link",
        "advance_item",
    }
)


def categorisation_generation() -> int:
    """Like `write_generation`, but it only changes with writes to what category suggestions are
    computed from: a session or a price written meanwhile leaves their cache valid."""
    with _write_generation_lock:
        return _categorisation_generation


def _bump_categorisation() -> None:
    global _categorisation_generation
    with _write_generation_lock:
        _categorisation_generation += 1


def is_bookkeeping_setting(key: str) -> bool:
    return any(
        key == known or (known.endswith(".") and key.startswith(known))
        for known in BOOKKEEPING_SETTINGS
    )


def _only_bookkeeping(statement: str, parameters: Any, many: bool) -> bool:
    """A single-key write (or a batch of them) of bookkeeping keys only."""
    for shape, position in _ONE_SETTING:
        if shape.fullmatch(statement):
            try:
                rows = parameters if many else [parameters]
                return all(
                    isinstance(row[position], str) and is_bookkeeping_setting(row[position])
                    for row in rows
                )
            except (TypeError, IndexError, KeyError):  # not the expected shape: a data write
                return False
    return False


def _data_write(
    conn: Any, statement: str, parameters: Any, many: bool, *, derived: bool = False
) -> None:
    found = _WRITE_STATEMENT.match(statement)
    if found is None:
        # anything not recognised as a read counts as a write of data
        if _READ_STATEMENT.match(statement) or (
            _CTE.match(statement) and not _CTE_WRITE.search(statement)
        ):
            return
    else:
        table = found.group(1).lower()
        if (
            (derived and table in DERIVED_TABLES)
            or table in NON_DATA_TABLES
            or (table == "setting" and _only_bookkeeping(statement, parameters, many))
        ):
            return
    conn.info[_DATA_DIRTY] = True
    _bump_write_generation()


def _categorisation_write(
    conn: Any, _cursor: Any, statement: str, parameters: Any, context: Any, many: bool
) -> None:
    derived = context is not None and context.execution_options.get(DERIVED_ROWS) is True
    _data_write(conn, statement, parameters, many, derived=derived)
    found = _WRITE_STATEMENT.match(statement)
    if found is None:
        return
    table = found.group(1).lower()
    if table in _CATEGORISATION_TABLES or (
        table == "setting" and "category_suggestions" in repr(parameters)
    ):
        conn.info[_CATEGORISATION_DIRTY] = True
        _bump_categorisation()


def _commit(conn: Any) -> None:
    if conn.info.pop(_DATA_DIRTY, False):
        _bump_write_generation()
        _COMMITTING.dirty = True  # and once more when the commit is done (`_after_commit`)
    # again at the commit: what was computed while the transaction was open is stale
    if conn.info.pop(_CATEGORISATION_DIRTY, False):
        _bump_categorisation()


def _begin(conn: Any) -> None:
    """Open the transaction ourselves (pysqlite's lazy BEGIN is off, see `_set_pragmas`).

    A write transaction (a session opened with `factory.begin()`, the idiom of every service that
    writes) takes the write lock when it begins: `BEGIN IMMEDIATE`. Check-then-write services
    (opening position, adjustment, batch commit and rollback, manual movements, catalog, prices)
    thus run their checks inside the lock, and a concurrent writer waits (up to `busy_timeout`)
    and then sees the state already written. A read session (`factory()`) and plain connections
    use a deferred `BEGIN` (a reader never blocks a writer and a leaked or nested read session
    cannot deadlock one); if such a session later writes on a stale snapshot, SQLite refuses it
    (`SQLITE_BUSY_SNAPSHOT`) instead of letting it overwrite.
    """
    if conn.get_execution_options().get(_WRITE_OPTION):
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    else:
        conn.exec_driver_sql("BEGIN")


class _CaudalSession(Session):
    """A session whose explicit `begin()` (and so `sessionmaker.begin()`) is a write transaction."""

    _write = False
    _open_counts: dict[int, int] | None = None  # the per-thread counters this session counts in

    def _engine_key(self) -> int:
        return id(self.bind)

    def begin(self, nested: bool = False) -> SessionTransaction:
        if not nested:
            counts: dict[int, int] = _OPEN_WRITES.__dict__.setdefault("counts", {})
            if counts.get(self._engine_key(), 0) > 0 and not self._write:
                raise NestedWriteSessionError("a write session is already open in this thread")
            self._write = True
        return super().begin(nested)

    def get_bind(self, *args: Any, **kwargs: Any) -> Any:
        bind = super().get_bind(*args, **kwargs)
        if self._write and isinstance(bind, Engine):
            # One option engine per engine: the session keys its connection by bind, and a second
            # connection in one session would wait for the lock of the first.
            with _WRITE_ENGINES_LOCK:
                found: Engine | None = getattr(bind, _WRITE_ENGINE_ATTR, None)
                if found is None:
                    found = bind.execution_options(**{_WRITE_OPTION: True})
                    setattr(bind, _WRITE_ENGINE_ATTR, found)  # no global dict: no leak (N1)
            return found
        return bind


@event.listens_for(_CaudalSession, "after_transaction_create")
def _count_write_open(session: Session, transaction: SessionTransaction) -> None:
    if isinstance(session, _CaudalSession) and session._write and transaction.parent is None:
        counts: dict[int, int] = _OPEN_WRITES.__dict__.setdefault("counts", {})
        key = session._engine_key()
        counts[key] = counts.get(key, 0) + 1
        session._open_counts = counts


@event.listens_for(_CaudalSession, "after_transaction_end")
def _count_write_close(session: Session, transaction: SessionTransaction) -> None:
    if isinstance(session, _CaudalSession) and session._write and transaction.parent is None:
        counts = session._open_counts  # the thread that opened it, wherever it ends
        key = session._engine_key()
        if counts is not None and counts.get(key, 0) > 0:
            counts[key] -= 1


@event.listens_for(_CaudalSession, "after_commit")
def _after_commit(_session: Session) -> None:
    # The engine's "commit" event runs before SQLite commits: what another thread computed in
    # between read the old rows.
    if getattr(_COMMITTING, "dirty", False):
        _COMMITTING.dirty = False
        _bump_write_generation()


@event.listens_for(_CaudalSession, "before_flush")
def _refuse_read_session_writes(session: Session, *_: Any) -> None:
    if not isinstance(session, _CaudalSession) or session._write:
        return
    if session.new or session.deleted or any(session.is_modified(o) for o in session.dirty):
        raise ReadOnlySessionError("write attempted in a session not opened with begin()")


def create_db_engine(db_path: Path | str) -> Engine:
    """SQLite engine with WAL, foreign keys and busy timeout set on every connection."""
    url = URL.create("sqlite", database=str(db_path))
    # hide_parameters: bound values (amounts, names) never appear in SQLAlchemy exception
    # messages or SQL echo logs (THREAT_MODEL LCE-I1).
    engine = create_engine(
        url, connect_args={"timeout": BUSY_TIMEOUT_MS / 1000}, hide_parameters=True
    )
    event.listen(engine, "connect", _set_pragmas)
    event.listen(engine, "begin", _begin)
    event.listen(engine, "commit", _commit)
    event.listen(engine, "before_cursor_execute", _categorisation_write)
    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Session factory with the audit listener installed (LCE-R1)."""
    factory: sessionmaker[Session] = sessionmaker(
        engine, class_=_CaudalSession, expire_on_commit=False
    )
    install_audit(factory)
    return factory


def alembic_config(engine: Engine | None = None) -> Config:
    """Programmatic Alembic config (the CLI uses /alembic.ini, same script location)."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    if engine is not None:
        cfg.attributes["engine"] = engine
    return cfg


_CORRUPT_MARKERS = ("not a database", "malformed", "disk image", "encrypted")


def is_corruption(exc: BaseException) -> bool:
    """True if ``exc`` is SQLite saying that the file is not a usable database (damaged file)."""
    return isinstance(exc, DatabaseError) and any(
        marker in str(exc).lower() for marker in _CORRUPT_MARKERS
    )


def corrupt_error(exc: BaseException) -> DatabaseStartupError:
    """The closed startup error of a damaged database file (no path, no message of SQLite)."""
    log_event(_log, logging.CRITICAL, "E_DB_CORRUPT", error_type=type(exc).__name__)
    return DatabaseStartupError("E_DB_CORRUPT")


def upgrade_to_head(engine: Engine) -> None:
    try:
        command.upgrade(alembic_config(engine), "head")
    except Exception as exc:  # noqa: BLE001  # any migration failure -> closed startup code
        if is_corruption(exc):
            raise corrupt_error(exc) from None
        log_event(_log, logging.CRITICAL, "E_DB_MIGRATION", error_type=type(exc).__name__)
        raise DatabaseStartupError("E_DB_MIGRATION") from None


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:  # pragma: no cover
        raise DatabaseStartupError("E_DB_NO_MIGRATIONS")
    return head


def check_database(engine: Engine) -> None:
    """Startup check: `PRAGMA integrity_check` is 'ok' and the Alembic revision is head."""
    try:
        with engine.connect() as conn:
            rows = [str(r[0]) for r in conn.execute(text("PRAGMA integrity_check")).all()]
            current = MigrationContext.configure(conn).get_current_revision()
    except Exception as exc:  # noqa: BLE001  # any failure -> closed code (seguridad, review 2027-06)
        if is_corruption(exc):
            raise corrupt_error(exc) from None
        log_event(_log, logging.CRITICAL, "E_DB_UNREADABLE", error_type=type(exc).__name__)
        raise DatabaseStartupError("E_DB_UNREADABLE") from None
    if rows != ["ok"]:
        log_event(_log, logging.CRITICAL, "E_DB_INTEGRITY", problems=len(rows))
        raise DatabaseStartupError("E_DB_INTEGRITY")
    if current != head_revision():
        log_event(_log, logging.CRITICAL, "E_DB_REVISION", at_head=False)
        raise DatabaseStartupError("E_DB_REVISION")
