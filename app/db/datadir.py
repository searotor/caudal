"""Preparation and permission checks of the data directory (SPEC 4.1, THREAT_MODEL CON-I1)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import stat
from dataclasses import dataclass, replace
from pathlib import Path

from sqlalchemy import Connection, delete, select
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, sessionmaker

from app.backup.place import Outcome, PlaceError, place_pending
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.engine import corrupt_error, create_db_engine, is_corruption
from app.logging import log_event

_log = logging.getLogger("caudal.datadir")

KEY_BYTES = 32
FILE_MODE = 0o600
DIR_MODE = 0o700
KEY_CHECK_PREFIX = "key_check2."  # in engine.BOOKKEEPING_SETTINGS
_OLD_KEY_CHECK_PREFIX = "key_check."  # never compared, deleted at start
# Not an HMAC keyed by the key: a password pre-hash is HMAC(pepper, password), and a password may
# be any text, NUL included, so no message would be out of its reach.
_KEY_CHECK_DOMAIN = b"caudal-key-check\0"


class DataDirError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class DataPaths:
    root: Path
    db: Path
    secret_key: Path
    pepper_key: Path
    tmp: Path
    restored: Outcome | None = None  # what this start did with a copy that was waiting


def data_paths(root: Path) -> DataPaths:
    return DataPaths(
        root=root,
        db=root / "caudal.db",
        secret_key=root / "secret.key",
        pepper_key=root / "pepper.key",
        tmp=root / "tmp",
    )


def _create_key(path: Path) -> None:
    """Create a 32-byte random key, never overwriting an existing one."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, FILE_MODE)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != KEY_BYTES:
            raise DataDirError("E_KEY_INVALID") from None
        return
    try:
        data = secrets.token_bytes(KEY_BYTES)
        written = 0
        while written < len(data):
            written += os.write(fd, data[written:])
    finally:
        os.close(fd)


def _lstat(path: Path) -> os.stat_result | None:
    """None only if there is nothing there; any other failure is the caller's."""
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def _database_missing() -> DataDirError:
    log_event(_log, logging.CRITICAL, "E_DB_MISSING")
    return DataDirError("E_DB_MISSING")


def _refuse_a_lost_database(paths: DataPaths) -> None:
    """A data directory with keys has been used: without ``caudal.db`` (a backup that lacked
    it, a snapshot not restored) the application does not start empty. A deliberate fresh start
    removes the keys (or, in Home Assistant, reinstalls the add-on)."""
    if paths.db.is_dir():
        raise _database_missing()
    if paths.db.is_file() and paths.db.stat().st_size > 0:
        return
    # A snapshot alone (a Docker copy not restored, or a leftover of a hot backup): it is only
    # put in place by `dbtool.py restore`, on purpose, and never replaced by an empty database.
    try:
        snapshot = _lstat(paths.root / "snapshot" / "caudal.db")
    except OSError:  # a folder we cannot look into may hold one
        raise _database_missing() from None
    if snapshot is not None:
        raise _database_missing()
    for key in (paths.secret_key, paths.pepper_key):
        if key.is_file() and key.stat().st_size == KEY_BYTES:
            raise _database_missing()


def _key_files(paths: DataPaths) -> tuple[tuple[str, Path], ...]:
    return (
        (f"{KEY_CHECK_PREFIX}secret", paths.secret_key),
        (f"{KEY_CHECK_PREFIX}pepper", paths.pepper_key),
    )


def _check_value(path: Path) -> str | None:
    """The check value of a well formed key file; None for anything else (``_create_key``
    refuses it). A key that cannot be read is ``E_KEY_INVALID``."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != KEY_BYTES:
            return None
        key = path.read_bytes()
    except OSError:
        log_event(_log, logging.CRITICAL, "E_KEY_INVALID")
        raise DataDirError("E_KEY_INVALID") from None
    return json.dumps(hashlib.sha256(_KEY_CHECK_DOMAIN + key).hexdigest())


def _replaced(conn: Connection, paths: DataPaths) -> bool:
    """A key that is there is not the one this database was used with."""
    for name, path in _key_files(paths):
        stored = conn.execute(select(m.Setting.value).where(m.Setting.key == name)).scalar()
        current = _check_value(path)
        if (
            stored is not None
            and current is not None
            and not hmac.compare_digest(stored.encode(), current.encode())
        ):
            return True
    return False


def record_key_checks(factory: sessionmaker[Session], paths: DataPaths) -> None:
    """After the upgrade, at each start: remember which keys this database is used with."""
    with factory.begin() as session:
        for name, path in _key_files(paths):
            old = session.get(m.Setting, name.replace(KEY_CHECK_PREFIX, _OLD_KEY_CHECK_PREFIX))
            if old is not None:
                session.delete(old)
            value = _check_value(path)
            if value is None:
                continue
            row = session.get(m.Setting, name)
            if row is None:
                session.add(m.Setting(key=name, value=value))
            elif row.value != value:
                row.value = value


def _refuse_lost_keys(conn: Connection, paths: DataPaths, accept: bool) -> None:
    """A database with accounts (or stored provider keys) whose keys are gone or were replaced:
    other keys would silently break every password and the encrypted and keyed values.
    ``accept`` is the administrator saying that the new keys are wanted."""
    tables = {
        str(row[0])
        for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    if any(not os.path.lexists(path) for _, path in _key_files(paths)):
        code = "E_KEYS_MISSING"
    elif "setting" in tables and _replaced(conn, paths):
        code = "E_KEYS_MISMATCH"
    else:
        return
    provider_keys = paths.root / "provider_keys.json"
    used = provider_keys.is_file() and provider_keys.stat().st_size > 0
    if "app_user" in tables:
        used = used or bool(conn.exec_driver_sql("SELECT 1 FROM app_user LIMIT 1").first())
    if "ha_user" in tables:
        used = used or bool(conn.exec_driver_sql("SELECT 1 FROM ha_user LIMIT 1").first())
    if used:
        if not accept:
            log_event(_log, logging.CRITICAL, code)
            raise DataDirError(code)
        log_event(_log, logging.WARNING, "W_NEW_KEYS_ACCEPTED")
    if "setting" in tables:  # the values of the keys that are left behind
        conn.execute(delete(m.Setting).where(m.Setting.key.startswith(KEY_CHECK_PREFIX)))
    if used and "user_session" in tables:
        # Session tokens do not depend on the keys: close them here, before the keys are
        # created, so that a start that fails later does it again.
        conn.execute(delete(m.UserSession))
        write_audit(conn, AuditAction.SESSION_REVOKE, actor=SYSTEM_ACTOR, object_type="session")
        log_event(_log, logging.WARNING, "W_SESSIONS_REVOKED")
    conn.commit()


def prepare_data_dir(root: Path, *, accept_new_keys: bool = False) -> DataPaths:
    """Create the data layout with strict permissions and return its paths.

    Sets the process umask to 077 (kept for the life of the process: everything the application
    creates afterwards is private). Existing files are never overwritten; the database file is
    created through the engine and then forced to 0600.
    """
    os.umask(0o077)
    paths = data_paths(root)
    root.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
    # chmod and SQLite follow symlinks: a planted link would redirect them outside /data.
    if paths.tmp.is_symlink() or paths.db.is_symlink():
        raise DataDirError("E_DATA_SYMLINK")
    paths.tmp.mkdir(mode=DIR_MODE, exist_ok=True)
    paths.tmp.chmod(DIR_MODE)
    # First of all: a restoration cut half way is completed before anyone looks at the files.
    try:
        paths = replace(paths, restored=place_pending(root))
    except PlaceError as exc:
        raise DataDirError(exc.code) from None
    _refuse_a_lost_database(paths)
    # The database is created before the keys: keys without a database always mean it was lost.
    engine = create_db_engine(paths.db)
    try:
        # opening creates caudal.db (and its WAL side files) under umask 077
        with engine.connect() as conn:
            _refuse_lost_keys(conn, paths, accept_new_keys)
    except DatabaseError as exc:
        if is_corruption(exc):  # a file that is not a database: closed error, exit 1
            raise corrupt_error(exc) from None
        raise
    finally:
        engine.dispose()
    paths.db.chmod(FILE_MODE)
    _create_key(paths.secret_key)
    _create_key(paths.pepper_key)
    return paths


def make_private(fd: int) -> bool:
    """Take back the access of others to a file of ours (moving or restoring data can widen it).

    Returns whether anything was changed. Raises ``PermissionError`` when it is not a regular file
    that is ours alone: a file of someone else, or one with a second name, is not trusted.
    """
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise PermissionError
    if not info.st_mode & 0o077:
        return False
    if info.st_uid != os.geteuid() or info.st_nlink != 1:
        raise PermissionError
    os.fchmod(fd, FILE_MODE)
    return True


def repair_key_files(paths: DataPaths) -> None:
    """Make the key files private again at start; what cannot be repaired is only reported."""
    for which, path in (
        ("secret", paths.secret_key),
        ("pepper", paths.pepper_key),
        ("providers", paths.root / "provider_keys.json"),
    ):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            continue  # missing, a link or unreadable: whoever reads it says so
        try:
            if make_private(fd):
                log_event(_log, logging.WARNING, "W_KEYS_MODE_FIXED", which=which)
        except OSError:
            continue  # check_permissions warns
        finally:
            os.close(fd)


def check_permissions(paths: DataPaths) -> list[str]:
    """Return codes of laxer-than-required permissions and log each one (codes only)."""
    problems: list[str] = []

    def lax(path: Path, expected: int) -> bool:
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
        except FileNotFoundError:
            return False
        return bool(mode & ~expected)

    for code, path in (
        ("W_PERM_DB", paths.db),
        ("W_PERM_DB_WAL", paths.db.with_name(paths.db.name + "-wal")),
        ("W_PERM_DB_SHM", paths.db.with_name(paths.db.name + "-shm")),
        ("W_PERM_SECRET_KEY", paths.secret_key),
        ("W_PERM_PEPPER_KEY", paths.pepper_key),
    ):
        if lax(path, FILE_MODE):
            problems.append(code)
    for code, folder in (
        ("W_PERM_TMP", paths.tmp),
        ("W_PERM_PREMIGRATION", paths.root / "pre-migration"),
        ("W_PERM_SNAPSHOT", paths.root / "snapshot"),
    ):
        try:
            if folder.is_symlink():
                problems.append(code)  # ours is never a link
                continue
            if lax(folder, DIR_MODE):
                problems.append(code)
            if folder.is_dir() and any(
                child.is_file() and not child.is_symlink() and lax(child, FILE_MODE)
                for child in folder.iterdir()
            ):
                problems.append(f"{code}_FILE")
        except OSError:  # a folder we cannot look into (made as root): warn, never stop
            if code not in problems:
                problems.append(code)
    for code in problems:
        log_event(_log, logging.WARNING, code)
    return problems
