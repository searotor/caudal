"""The change from one installation to the restored one, at start and in one go (stage 5, 5.6).

The confirmed copy waits, checked and complete, in ``<data>/restore/``; the application never
swaps its own files while it runs. ``place_pending`` is the first thing that happens to the data
directory at a start, before the database is opened and before anyone looks for lost keys.

    restore/manifest.json   what is new, with sizes and digests, and what stays as it is
    restore/new/            the files of the copy
    restore/before.json     written first: the files that were there; from here on it goes forward
    restore/old/            the files that were there, until the application has started
    restore/starts          how many starts have tried the new installation without getting to serve
    restore/undo            the new installation did not start: go back

Every step is one rename inside the same file system, and each start continues where the last one
was cut: with ``before.json`` it goes forward, with ``undo`` it goes back. If the system kills the
process while it starts (too little memory) nobody writes ``undo``, and it looks like a power cut:
after ``MOST_STARTS`` starts that did not get to serve it goes back too. So a cut at any point
ends, at the next start, in the whole old installation or in the whole new one. The old files are
deleted when the application is up (``finish``).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import stat
from collections.abc import Iterable, Mapping
from contextlib import closing
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.backup.format import DATABASE, INSTALL_ID, PEPPER, PROVIDER_KEYS, SECRET
from app.db.user_data import file_has_user_data
from app.logging import log_event

_log = logging.getLogger("caudal.restore")

WAITING: Final = "restore"
_PARTIAL: Final = "restore.partial"  # being written: worth nothing
_GONE: Final = "restore.gone"  # finished with: being deleted
MOST_STARTS: Final = 3
_SIDE_FILES: Final = tuple(f"{DATABASE}{suffix}" for suffix in ("-wal", "-shm", "-journal"))
# Everything that belongs to one installation and to no other. The rest of /data stays.
_PLACED: Final = (*_SIDE_FILES, DATABASE, SECRET, PEPPER, PROVIDER_KEYS, INSTALL_ID)

Name = Literal["caudal.db", "secret.key", "pepper.key", "provider_keys.json", "install_id"]


class Outcome(StrEnum):
    PLACED = "placed"  # the files of the copy are in place; not started yet
    UNDONE = "undone"  # the old installation is back
    DISCARDED = "discarded"  # refused before touching anything


class PlaceError(RuntimeError):
    """The files could not be moved, forwards or back: the next start tries again."""

    code = "E_RESTORE_PLACE"

    def __init__(self) -> None:
        super().__init__(self.code)


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    size: int
    sha256: str


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    files: dict[Name, _File]
    keep: list[Name] = Field(default_factory=list)


# --------------------------------------------------------------------------- files


def _sync_dir(folder: Path) -> None:
    fd = os.open(folder.resolve(), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write(target: Path, text: str) -> None:
    """A small file of ours, whole or not there at all."""
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    with os.fdopen(os.open(partial.absolute(), flags, 0o600), "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    partial.replace(target)
    _sync_dir(target.parent)


def _digest(path: Path) -> _File:
    """Size and digest of a file, which is also left on the disk for good."""
    digest, size = hashlib.sha256(), 0
    with os.fdopen(os.open(path.absolute(), os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
        while piece := handle.read(2**20):
            digest.update(piece)
            size += len(piece)
        os.fsync(handle.fileno())
    return _File(size=size, sha256=digest.hexdigest())


def _private(path: Path) -> None:
    """Only for us, also a file that stays and that somebody had opened to others."""
    try:
        fd = os.open(path.absolute(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return
    try:
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def _ours(folder: Path) -> bool:
    try:
        info = os.lstat(folder)
    except FileNotFoundError:
        return False
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise PlaceError
    return True


def _discard(root: Path) -> None:
    """Stop considering what waits (one rename) and delete it."""
    gone = root / _GONE
    if gone.is_dir():
        shutil.rmtree(gone)
    with contextlib.suppress(FileNotFoundError):
        (root / WAITING).rename(gone)
        _sync_dir(root)
    shutil.rmtree(gone, ignore_errors=True)  # what is left goes at the next start


# --------------------------------------------------------------------------- before the restart


def leave(root: Path, files: Mapping[Name, Path], keep: Iterable[Name] = ()) -> None:
    """Move the checked ``files`` to the waiting folder. The last rename is the decision: before
    it nothing has happened, after it the next start places them. ``keep``: files of this
    installation that stay; one that is in neither is removed."""
    partial = root / _PARTIAL
    if partial.is_dir():
        shutil.rmtree(partial)
    try:
        new = partial / "new"
        new.mkdir(mode=0o700, parents=True)
        partial.chmod(0o700)
        found: dict[Name, _File] = {}
        for name, source in files.items():
            source.chmod(0o600)
            source.replace(new / name)
            found[name] = _digest(new / name)
        _sync_dir(new)
        manifest = _Manifest(files=found, keep=list(keep))
        _write(partial / "manifest.json", manifest.model_dump_json())
        partial.rename(root / WAITING)
        _sync_dir(root)
    except BaseException:  # the caller says that it failed, so it must not happen later
        shutil.rmtree(partial, ignore_errors=True)
        _discard(root)
        raise


# --------------------------------------------------------------------------- at the start


def _manifest(waiting: Path) -> _Manifest | None:
    try:
        return _Manifest.model_validate_json((waiting / "manifest.json").read_bytes())
    except (OSError, ValidationError):
        return None


def _has_data(db: Path) -> bool:
    """The installation that is about to be replaced has data: someone added it between the
    confirmation and the restart. A database that cannot be read counts as having it."""
    if not db.is_file() or db.stat().st_size == 0:
        return False
    try:
        with closing(sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True)) as conn:
            return file_has_user_data(conn)
    except sqlite3.Error:
        return True


def _complete(waiting: Path, manifest: _Manifest) -> bool:
    try:
        return {DATABASE, SECRET} <= manifest.files.keys() and all(
            _digest(waiting / "new" / name) == expected for name, expected in manifest.files.items()
        )
    except OSError:
        return False


def _before(waiting: Path) -> set[str] | None:
    try:
        names = json.loads((waiting / "before.json").read_text("utf-8"))
    except FileNotFoundError:
        return None
    return {name for name in _PLACED if name in names}


def _starts(waiting: Path) -> int:
    try:
        return int((waiting / "starts").read_text("utf-8"))
    except (OSError, ValueError):
        return 0


def _count_start(waiting: Path, number: int) -> None:
    try:
        _write(waiting / "starts", str(number))
    except OSError as exc:  # no space: not counting is no reason to stop
        log_event(_log, logging.WARNING, "W_RESTORE_START", error_type=type(exc).__name__)


def _forward(root: Path, waiting: Path, manifest: _Manifest, before: set[str]) -> None:
    for name in _PLACED:
        if name in manifest.keep:
            continue
        new, old, current = waiting / "new" / name, waiting / "old" / name, root / name
        if name in manifest.files and not new.exists():
            continue  # already in place
        if name in before and not os.path.lexists(old) and os.path.lexists(current):
            current.replace(old)
        if name in manifest.files:
            new.replace(current)
    for name in (DATABASE, SECRET, PEPPER, PROVIDER_KEYS):
        _private(root / name)
    for folder in (waiting / "old", waiting / "new", root):
        _sync_dir(folder)


def _back(root: Path, waiting: Path, manifest: _Manifest, before: set[str]) -> None:
    for name in _PLACED:
        if name in manifest.keep:
            continue
        old, current = waiting / "old" / name, root / name
        if os.path.lexists(old):
            old.replace(current)
        elif name not in before:
            current.unlink(missing_ok=True)
    _sync_dir(root)


def place_pending(root: Path) -> Outcome | None:
    """Put a waiting copy in place, or finish going back; None if nothing waits."""
    waiting = root / WAITING
    try:
        for leftover in (root / _PARTIAL, root / _GONE):
            if _ours(leftover):
                shutil.rmtree(leftover)
        if not _ours(waiting):
            return None
        manifest, before = _manifest(waiting), _before(waiting)
        undo = (waiting / "undo").exists()
        if before is None:  # nothing has been moved yet
            if undo or manifest is None or not _complete(waiting, manifest):
                reason = "incomplete"
            elif _has_data(root / DATABASE):
                reason = "not_empty"
            else:
                (waiting / "old").mkdir(mode=0o700, exist_ok=True)
                before = {name for name in _PLACED if os.path.lexists(root / name)}
                _write(waiting / "before.json", json.dumps(sorted(before)))
                reason = ""
            if before is None:
                _discard(root)
                log_event(_log, logging.ERROR, "RESTORE_DISCARDED", reason=reason)
                return Outcome.DISCARDED
        if manifest is None:  # it was there when the first file was moved
            raise PlaceError
        starts = _starts(waiting)
        if undo or starts >= MOST_STARTS:  # the count stays: a cut on the way back goes on back
            _back(root, waiting, manifest, before)
            _discard(root)
            reason = "not_started" if undo else "killed"
            log_event(_log, logging.ERROR, "RESTORE_UNDONE", reason=reason)
            return Outcome.UNDONE
        _count_start(waiting, starts + 1)
        _forward(root, waiting, manifest, before)
    except OSError as exc:
        log_event(_log, logging.CRITICAL, "E_RESTORE_PLACE", error_type=type(exc).__name__)
        raise PlaceError from None
    log_event(_log, logging.INFO, "RESTORE_PLACED")
    return Outcome.PLACED


def give_up(root: Path) -> bool:
    """The application did not start on the restored files: mark that the next start goes back.
    False if what failed was not a restoration, or if it is already on its way back."""
    waiting = root / WAITING
    try:
        if not _ours(waiting) or _before(waiting) is None or (waiting / "undo").exists():
            return False
        _write(waiting / "undo", "")
    except (OSError, PlaceError):
        return False
    return True


def finish(root: Path) -> bool:
    """The application is up on the restored files: delete the ones it replaced."""
    waiting = root / WAITING
    if not _ours(waiting) or _before(waiting) is None:
        return False
    _discard(root)
    log_event(_log, logging.INFO, "RESTORE_FINISHED")
    return True
