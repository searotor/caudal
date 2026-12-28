"""Making a copy: a snapshot of the database, what is left out of it, and the encrypted file."""

from __future__ import annotations

import contextlib
import hashlib
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sqlalchemy import func, select

from app.backup import format as fmt
from app.backup import provider_keys as keys_file
from app.backup.database import inspect, leave_out, revision_of, session_on
from app.db import models as m
from app.db.datadir import DataPaths
from app.imports.tmpfiles import TmpFiles
from app.imports.types import TmpFile

SPACE_MARGIN: Final = 16 * 2**20
Slot = Callable[[], AbstractContextManager[None]]


class SpaceError(Exception):
    """Not enough free space, seen before writing anything."""


@dataclass(frozen=True)
class Created:
    file: TmpFile
    accounts: int
    movements: int
    keys_left_out: bool  # the ones of the providers were asked for, but their file is damaged


def need_space(folder: Path, size: int) -> None:
    if shutil.disk_usage(folder).free < size + SPACE_MARGIN:
        raise SpaceError


def pieces(path: Path) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while piece := handle.read(fmt.BLOCK_BYTES):
            yield piece


def _snapshot(db: Path, target: Path) -> None:
    """The online backup of SQLite, in one step: the application goes on writing meanwhile."""
    with (
        closing(sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True, timeout=60)) as src,
        closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")


def _entry(name: str, chunks: Iterator[bytes]) -> fmt.Entry:
    digest, size = hashlib.sha256(), 0
    for chunk in chunks:
        digest.update(chunk)
        size += len(chunk)
    return fmt.Entry.model_validate({"name": name, "size": size, "sha256": digest.hexdigest()})


def create(
    paths: DataPaths,
    tmp: TmpFiles,
    slot: Slot,
    *,
    password: str,
    provider_keys: bool,
    version: str,
) -> Created:
    """The encrypted copy in ``tmp``. The snapshot in clear is deleted whatever happens."""
    live = sum(
        p.stat().st_size
        for p in (paths.db, paths.db.with_name(paths.db.name + "-wal"))
        if p.is_file()
    )
    need_space(paths.tmp, 2 * live)  # the snapshot and the file
    with tmp.managed(tmp.write((), 0)) as snapshot:
        path = tmp.path(snapshot)
        _snapshot(paths.db, path)
        with session_on(path) as session:
            leave_out(session)
            accounts = session.scalar(select(func.count()).select_from(m.Account)) or 0
            movements = session.scalar(select(func.count()).select_from(m.Movement)) or 0
        revision = revision_of(path)
        inspect(path, revision)  # a copy that could not be restored is refused now, not then
        sources = {
            fmt.SECRET: paths.secret_key,
            fmt.PEPPER: paths.pepper_key,
            fmt.INSTALL_ID: paths.root / fmt.INSTALL_ID,
        }
        small = {
            name: source.read_bytes()
            for name, source in sources.items()
            if source.is_file() and not source.is_symlink()
        }
        keys_left_out = False
        if provider_keys:
            with contextlib.suppress(FileNotFoundError):  # no key has ever been typed
                raw = keys_file.read(paths.root)
                keys_left_out = raw is None
                if raw is not None:
                    small[fmt.PROVIDER_KEYS] = raw
        names = [name for name in fmt.NAMES if name in small]  # in the order of the format
        index = fmt.Index(
            version=version,
            revision=revision,
            files=(
                *(_entry(name, iter((small[name],))) for name in names),
                _entry(fmt.DATABASE, pieces(path)),
            ),
        )
        header = fmt.Header.new()
        with slot():
            key = fmt.derive_key(password, header)
        content = fmt.content(index, [*((small[name],) for name in names), pieces(path)])
        file = tmp.write(fmt.seal(key, header, content), fmt.MAX_COPY_BYTES)
    return Created(file, accounts, movements, keys_left_out)
