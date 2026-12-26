"""Temporary upload files in ``<data>/tmp`` (SPEC 6 step 1; THREAT_MODEL SUB-T4, SUB-I1).

Files get a ``secrets.token_hex`` name (never the uploaded name), mode 0600, are written in
streaming with a byte limit enforced *while* writing, and are deleted by the context manager
whatever happens (acceptance criterion 12: ``/data/tmp`` is empty after every import).
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
import time
from collections.abc import AsyncIterable, Iterable, Iterator
from pathlib import Path

from app.db.datadir import DIR_MODE, FILE_MODE, data_paths
from app.imports.types import FileLimitExceeded, TmpFile, UnsupportedFile

_TOKEN_RE = re.compile(r"[0-9a-f]{32}")


class TmpFiles:
    def __init__(self, tmp_dir: Path) -> None:
        self.tmp_dir = tmp_dir

    @classmethod
    def for_data_root(cls, root: Path) -> TmpFiles:
        return cls(data_paths(root).tmp)

    # ------------------------------------------------------------------ paths

    def path(self, tmp: TmpFile) -> Path:
        """Path of a stored file; the token is validated so it can never escape ``tmp_dir``."""
        if not _TOKEN_RE.fullmatch(tmp.token):
            raise UnsupportedFile("E_FILE_TYPE", "token")
        return self.tmp_dir / tmp.token

    def _create(self) -> tuple[int, str]:
        if self.tmp_dir.is_symlink():
            raise UnsupportedFile("E_FILE_TYPE", "tmp_dir")
        self.tmp_dir.mkdir(mode=DIR_MODE, parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        for _ in range(8):
            token = secrets.token_hex(16)
            try:
                fd = os.open(self.tmp_dir / token, flags, FILE_MODE)
            except FileExistsError:
                continue
            os.fchmod(fd, FILE_MODE)
            return fd, token
        raise OSError("tmp name collision")

    # ------------------------------------------------------------------ writing

    def write(self, chunks: Iterable[bytes], max_bytes: int) -> TmpFile:
        """Stream ``chunks`` to a new file; over ``max_bytes`` raise and clean up."""
        fd, token = self._create()
        digest = hashlib.sha256()
        size = 0
        try:
            with os.fdopen(fd, "wb") as handle:
                for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileLimitExceeded("E_FILE_LIMIT", "bytes")
                    digest.update(chunk)
                    handle.write(chunk)
        except BaseException:
            self._unlink(self.tmp_dir / token)
            raise
        return TmpFile(token=token, size=size, sha256=digest.hexdigest())

    async def awrite(self, chunks: AsyncIterable[bytes], max_bytes: int) -> TmpFile:
        """Async variant for request bodies (the byte limit is checked before each write)."""
        fd, token = self._create()
        digest = hashlib.sha256()
        size = 0
        try:
            with os.fdopen(fd, "wb") as handle:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileLimitExceeded("E_FILE_LIMIT", "bytes")
                    digest.update(chunk)
                    handle.write(chunk)
        except BaseException:
            self._unlink(self.tmp_dir / token)
            raise
        return TmpFile(token=token, size=size, sha256=digest.hexdigest())

    # ------------------------------------------------------------------ cleanup

    @staticmethod
    def _unlink(path: Path) -> None:
        with contextlib.suppress(FileNotFoundError):
            path.unlink()

    def delete(self, tmp: TmpFile) -> None:
        self._unlink(self.path(tmp))

    @contextlib.contextmanager
    def managed(self, tmp: TmpFile) -> Iterator[TmpFile]:
        """Delete ``tmp`` when the block ends, with or without an error."""
        try:
            yield tmp
        finally:
            self.delete(tmp)

    @contextlib.contextmanager
    def scoped(self, chunks: Iterable[bytes], max_bytes: int) -> Iterator[TmpFile]:
        """Write ``chunks`` and delete the file when the block ends."""
        tmp = self.write(chunks, max_bytes)
        with self.managed(tmp):
            yield tmp

    def purge(self, older_than_seconds: float = 0.0) -> int:
        """Delete leftover regular files (startup sweep after a crash). Returns the count."""
        if not self.tmp_dir.is_dir():
            return 0
        cutoff = time.time() - older_than_seconds
        removed = 0
        for child in self.tmp_dir.iterdir():
            try:
                if child.is_symlink() or child.is_file():
                    if older_than_seconds and child.lstat().st_mtime > cutoff:
                        continue
                    child.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
        return removed
