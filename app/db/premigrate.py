"""Copy of the database before a schema upgrade, and its automatic return if the upgrade fails.

Each Alembic revision commits on its own, so a chain that fails half way leaves the database at
an intermediate revision. Before migrating an existing database, a consistent copy is written to
``<data>/pre-migration/caudal-<revision>.db`` with the SQLite online backup API (only the latest
one is kept); if the upgrade fails, the copy is put back with the same API (one transaction, the
WAL included) and the application does not start. The copy holds everything deleted since, so it
is removed ``RETENTION`` after the first clean start on the new schema (``expire_copies``), is
left out of the Home Assistant backups and goes with the total deletion of data
(``remove_copies``, which also removes the hot snapshot of ``dbtool``). Messages are closed codes.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import stat
from collections.abc import Collection, Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Final

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.db.engine import (
    DatabaseStartupError,
    alembic_config,
    check_database,
    corrupt_error,
    head_revision,
    is_corruption,
    truncate_wal,
    upgrade_to_head,
)
from app.logging import log_event

_log = logging.getLogger("caudal.premigrate")

DIR_NAME = "pre-migration"
SNAPSHOT_DIR_NAME = "snapshot"  # docker/dbtool.py
SPACE_MARGIN: Final = 16 * 1024 * 1024
RETENTION: Final = timedelta(days=30)
SETTING_KEY: Final = "premigration_clean_start"  # in engine.BOOKKEEPING_SETTINGS
PENDING_KEY: Final = "wipe_copies_pending"  # the same
_NAME = re.compile(r"caudal-[0-9A-Za-z_]{1,32}\.db")
_SNAPSHOT_NAME = re.compile(r"caudal\.db(\.partial|-wal|-shm|-journal)?")
RESTORING: Final = "caudal.db.restoring"  # docker/dbtool.py
COPY_TARGETS: Final = (DIR_NAME, SNAPSHOT_DIR_NAME, RESTORING)  # what the total deletion removes


def current_revision(engine: Engine) -> str | None:
    """The Alembic revision of the database; None for a new one."""
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    except Exception as exc:  # noqa: BLE001  # any failure -> closed code
        if is_corruption(exc):
            raise corrupt_error(exc) from None
        log_event(_log, logging.CRITICAL, "E_DB_UNREADABLE", error_type=type(exc).__name__)
        raise DatabaseStartupError("E_DB_UNREADABLE") from None


def _known_revisions() -> set[str]:
    return {s.revision for s in ScriptDirectory.from_config(alembic_config()).walk_revisions()}


def _copy_dir(root: Path) -> Path:
    """A real directory of ours (never a link), mode 0700."""
    folder = root / DIR_NAME
    folder.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(folder)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise OSError("not a directory of ours")
    folder.chmod(0o700)
    return folder


def _check_space(db: Path, folder: Path) -> None:
    """Room for one more copy of the database (and a little more), checked before writing it."""
    size = db.stat().st_size
    wal = db.with_name(db.name + "-wal")
    if wal.is_file():
        size += wal.stat().st_size
    if shutil.disk_usage(folder).free < size * 11 // 10 + SPACE_MARGIN:
        log_event(_log, logging.CRITICAL, "E_PREMIGRATION_SPACE")
        raise DatabaseStartupError("E_PREMIGRATION_SPACE")


def write_copy(db: Path, revision: str) -> Path:
    """A verified, self-contained copy of ``db``; an older one of this revision is replaced."""
    try:
        folder = _copy_dir(db.parent)
        target = folder / f"caudal-{revision}.db"
        partial = folder / f"{target.name}.partial"
        partial.unlink(missing_ok=True)  # removes a planted link, never its target
        _check_space(db, folder)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        os.close(os.open(partial, flags, 0o600))
        try:
            with (
                closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=60)) as source,
                closing(sqlite3.connect(partial)) as dest,
            ):
                source.backup(dest)
                if dest.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    log_event(_log, logging.CRITICAL, "E_DB_INTEGRITY")
                    raise DatabaseStartupError("E_DB_INTEGRITY")
                dest.execute("PRAGMA journal_mode=DELETE")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        _prune(folder, keep=target)
    except (OSError, sqlite3.Error) as exc:
        log_event(_log, logging.CRITICAL, "E_PREMIGRATION_COPY", error_type=type(exc).__name__)
        raise DatabaseStartupError("E_PREMIGRATION_COPY") from None
    return target


@contextmanager
def _open_folder(folder: Path) -> Iterator[int | None]:
    """A descriptor of a real directory of ours, None if there is nothing there; ``OSError`` for
    anything else. What is listed and unlinked through it stays in that directory, even if the
    path is swapped for a link meanwhile."""
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        # nosemgrep: caudal.no-user-path  (the data directory and a constant name)
        fd = os.open(folder, flags)
    except FileNotFoundError:
        fd = None
    try:
        if fd is not None and os.fstat(fd).st_uid != os.geteuid():
            raise OSError("not a directory of ours")
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def _names(folder_fd: int) -> list[str]:
    with os.scandir(folder_fd) as entries:
        return [entry.name for entry in entries]


def _unlink(
    name: str,
    folder_fd: int,
    before: int | None = None,
    also: Collection[tuple[str, int, int]] = (),
) -> None:
    """Delete one entry of an open folder (a link, never its target); with ``before`` only if it
    was last written no later than that (nanoseconds since the epoch) or is in ``also``."""
    try:
        info = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
        seen = (name, info.st_ino, info.st_mtime_ns)
        if before is None or info.st_mtime_ns <= before or seen in also:
            os.unlink(name, dir_fd=folder_fd)
    except FileNotFoundError:
        pass


def _prune(folder: Path, *, keep: Path) -> None:
    with _open_folder(folder) as fd:
        if fd is None:
            return
        for name in _names(fd):
            if _NAME.fullmatch(name) and name != keep.name:
                _unlink(name, fd)


_Seen = tuple[str, str, int, int]  # target, name, inode, mtime_ns of a file that was left


def _empty(
    folder: Path,
    names: re.Pattern[str],
    suffix: str = "",
    before: int | None = None,
    also: Collection[tuple[str, int, int]] = (),
) -> None:
    """Delete the matching files. ``before`` spares what was written later, except the files in
    ``also`` (name, inode, mtime_ns). One that cannot be deleted does not stop the rest."""
    failed: OSError | None = None
    with _open_folder(folder) as fd:
        if fd is None:
            return
        for name in _names(fd):
            if names.fullmatch(name.removesuffix(suffix)):
                try:
                    _unlink(name, fd, before, also)
                except OSError as exc:
                    failed = exc
    if failed is not None:
        raise failed


def _remove_target(
    db: Path, target: str, before: int | None, also: Collection[tuple[str, int, int]]
) -> None:
    if target == DIR_NAME:
        _empty(db.parent / target, _NAME, ".partial", before, also)
    elif target == SNAPSHOT_DIR_NAME:
        _empty(db.parent / target, _SNAPSHOT_NAME, "", before, also)
    else:  # in the data folder itself, which is configured: not ours to vet (it may be a link)
        restoring = db.with_name(RESTORING)
        try:
            info = os.lstat(restoring)
        except FileNotFoundError:
            return
        seen = (RESTORING, info.st_ino, info.st_mtime_ns)
        if before is None or info.st_mtime_ns <= before or seen in also:
            restoring.unlink(missing_ok=True)  # unlink never follows a link


def remove_copies(
    db: Path,
    targets: Collection[str] = COPY_TARGETS,
    *,
    before: int | None = None,
    seen: Collection[_Seen] = (),
) -> list[str]:
    """Delete the copies of the database (the total deletion of data must not leave one behind);
    with ``before`` only what was written until then, or is in ``seen``, so that a later copy
    stays.

    Every target is tried; the ones that could not be emptied are returned."""
    failed: list[str] = []
    for target in targets:
        also = {(name, inode, mtime) for where, name, inode, mtime in seen if where == target}
        try:
            _remove_target(db, target, before, also)
        except OSError as exc:
            failed.append(target)
            log_event(_log, logging.ERROR, "E_WIPE_COPIES", error_type=type(exc).__name__)
    return failed


def left_behind(db: Path, targets: Collection[str]) -> list[_Seen]:
    """The copies still in ``targets``, right after the deletion failed: they hold deleted data
    whatever their date says (a clock may have been ahead). Best effort; a folder that is a link
    or cannot be listed gives nothing."""
    found: list[_Seen] = []
    for target, names, suffix in (
        (DIR_NAME, _NAME, ".partial"),
        (SNAPSHOT_DIR_NAME, _SNAPSHOT_NAME, ""),
    ):
        if target not in targets:
            continue
        try:
            fd = os.open(db.parent / target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            for name in _names(fd):
                if names.fullmatch(name.removesuffix(suffix)):
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    found.append((target, name, info.st_ino, info.st_mtime_ns))
        except OSError:
            pass
        finally:
            os.close(fd)
    if RESTORING in targets:
        try:
            info = os.lstat(db.with_name(RESTORING))
            found.append((RESTORING, RESTORING, info.st_ino, info.st_mtime_ns))
        except OSError:
            pass
    return found


def drop_leftover_snapshot(db: Path) -> None:
    """Add-on only, after a clean start: a ``snapshot/`` left by the hot backups of 1.0.0rc1 is a
    full old copy that nothing uses any more. Never stops the application."""
    folder = db.parent / SNAPSHOT_DIR_NAME
    try:
        with _open_folder(folder) as fd:
            if fd is None:
                return
            found = [name for name in _names(fd) if _SNAPSHOT_NAME.fullmatch(name)]
            for name in found:
                _unlink(name, fd)
            empty = not _names(fd)
        if empty:
            folder.rmdir()
        if found:
            log_event(_log, logging.INFO, "I_SNAPSHOT_REMOVED")
    except OSError as exc:
        log_event(_log, logging.WARNING, "W_SNAPSHOT_LEFTOVER", error_type=type(exc).__name__)


def note_pending_removal(
    factory: sessionmaker[Session],
    targets: Collection[str],
    wiped_at: int,
    seen: Collection[_Seen] = (),
) -> None:
    """The total deletion could not remove a copy: try again at each start and once a day, only
    with ``targets`` and only with what was written before ``wiped_at`` or is in ``seen``. An
    empty ``targets`` still asks for the database WAL to be emptied."""
    files = [list(entry) for entry in seen if entry[0] in targets]
    value = json.dumps(
        {"at": wiped_at, "left": list(targets), "files": files}, separators=(",", ":")
    )
    with factory.begin() as session:
        row = session.get(m.Setting, PENDING_KEY)
        if row is None:
            session.add(m.Setting(key=PENDING_KEY, value=value))
        else:
            row.value = value


def _pending(stored: str) -> tuple[list[str], int | None, list[_Seen]]:
    try:
        value = json.loads(stored)
        targets = [t for t in COPY_TARGETS if t in value["left"]]
        seen = [
            (str(where), str(name), int(inode), int(mtime))
            for where, name, inode, mtime in value.get("files", [])
        ]
        return targets, int(value["at"]), seen
    except (ValueError, KeyError, TypeError):
        return list(COPY_TARGETS), None, []  # unreadable: better to delete than to keep a copy


def retry_pending_removal(factory: sessionmaker[Session], db: Path) -> None:
    try:
        with factory() as session:
            row = session.get(m.Setting, PENDING_KEY)
            if row is None:
                return
            stored = row.value
        targets, wiped_at, seen = _pending(stored)
        emptied = truncate_wal(factory)  # False while a reader keeps the database busy
        failed = remove_copies(db, targets, before=wiped_at, seen=seen)  # logs E_WIPE_COPIES
        if emptied and not failed:
            with factory.begin() as session:
                row = session.get(m.Setting, PENDING_KEY)
                if row is not None:
                    session.delete(row)
            log_event(_log, logging.INFO, "I_WIPE_COPIES_REMOVED")
        elif wiped_at is not None and len(failed) < len(targets):
            note_pending_removal(factory, failed, wiped_at, seen)  # the emptied ones are done
    except (OSError, sqlite3.Error, SQLAlchemyError) as exc:
        log_event(_log, logging.WARNING, "W_PREMIGRATION_EXPIRE", error_type=type(exc).__name__)


def _copies(db: Path) -> list[list[str | int]]:
    with _open_folder(db.parent / DIR_NAME) as fd:
        if fd is None:
            return []
        return sorted(
            [name, os.stat(name, dir_fd=fd, follow_symlinks=False).st_mtime_ns]
            for name in _names(fd)
            if _NAME.fullmatch(name)
        )


def expire_copies(factory: sessionmaker[Session], db: Path, today: date | None = None) -> None:
    """Run at each clean start and once a day: note the first day the current schema ran with the
    copy that is there, and delete the copy ``RETENTION`` later. Never stops the application."""
    today = today or datetime.now(UTC).date()
    try:
        copies = _copies(db)
        with factory.begin() as session:
            row = session.get(m.Setting, SETTING_KEY)
            if not copies:
                if row is not None:
                    session.delete(row)
                return
            mark = {"revision": head_revision(), "copies": copies}
            since = _clean_since(None if row is None else row.value, mark)
            if since is not None and today - since >= RETENTION:
                folder = db.parent / DIR_NAME
                _empty(folder, _NAME, ".partial")
                if row is not None:
                    session.delete(row)
                log_event(_log, logging.INFO, "I_PREMIGRATION_EXPIRED")
            elif since is None:
                value = json.dumps({**mark, "since": today.isoformat()}, separators=(",", ":"))
                if row is None:
                    session.add(m.Setting(key=SETTING_KEY, value=value))
                else:
                    row.value = value
    except (OSError, SQLAlchemyError) as exc:
        log_event(_log, logging.WARNING, "W_PREMIGRATION_EXPIRE", error_type=type(exc).__name__)


def _clean_since(stored: str | None, mark: Mapping[str, object]) -> date | None:
    """The day recorded for this schema and these copies; None if there is none."""
    if stored is None:
        return None
    try:
        value = json.loads(stored)
        if {k: value[k] for k in mark} != mark:
            return None
        return date.fromisoformat(value["since"])
    except (ValueError, KeyError, TypeError):
        return None


def _put_back(copy: Path, db: Path) -> None:
    try:
        with (
            closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(db, timeout=60)) as dest,
        ):
            source.backup(dest)
    except sqlite3.Error as exc:
        log_event(_log, logging.CRITICAL, "E_PREMIGRATION_RESTORE", error_type=type(exc).__name__)
        raise DatabaseStartupError("E_PREMIGRATION_RESTORE") from None
    log_event(_log, logging.WARNING, "I_PREMIGRATION_RESTORED")


def migrate(engine: Engine, db: Path) -> None:
    """Upgrade ``db`` to head and check it; an existing database is copied first and put back if
    anything fails. A database of a newer version (unknown revision) is left untouched."""
    current = current_revision(engine)
    if current is None or current == head_revision() or current not in _known_revisions():
        upgrade_to_head(engine)
        check_database(engine)
        return
    copy = write_copy(db, current)
    log_event(_log, logging.INFO, "I_PREMIGRATION_COPY")
    try:
        upgrade_to_head(engine)
        check_database(engine)
    except DatabaseStartupError:
        engine.dispose()
        _put_back(copy, db)
        raise
