"""Temporary upload files: names, modes, limits and guaranteed cleanup (criterion 12)."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import stat
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

from app.imports.tmpfiles import TmpFiles
from app.imports.types import FileLimitExceeded, TmpFile, UnsupportedFile


@pytest.fixture
def store(tmp_path: Path) -> TmpFiles:
    return TmpFiles.for_data_root(tmp_path / "data")


def listing(store: TmpFiles) -> list[str]:
    return sorted(p.name for p in store.tmp_dir.iterdir())


def test_write_streams_with_random_name_mode_and_hash(store: TmpFiles) -> None:
    chunks = [b"abc", b"def" * 1000]
    tmp = store.write(iter(chunks), 10_000)
    assert re.fullmatch(r"[0-9a-f]{32}", tmp.token)
    assert tmp.size == 3003
    assert tmp.sha256 == hashlib.sha256(b"".join(chunks)).hexdigest()
    path = store.path(tmp)
    assert path.read_bytes() == b"".join(chunks)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.tmp_dir.stat().st_mode) == 0o700
    assert store.write(iter([b"x"]), 10).token != tmp.token


def test_limit_is_enforced_while_writing_and_leaves_nothing(store: TmpFiles) -> None:
    seen = 0

    def gen() -> Iterator[bytes]:
        nonlocal seen
        for _ in range(100):
            seen += 1
            yield b"x" * 100

    with pytest.raises(FileLimitExceeded):
        store.write(gen(), 450)
    assert seen == 5  # stopped as soon as the limit was crossed, not after reading everything
    assert listing(store) == []


def test_error_while_reading_the_source_cleans_up(store: TmpFiles) -> None:
    def gen() -> Iterator[bytes]:
        yield b"partial"
        raise ConnectionError

    with pytest.raises(ConnectionError):
        store.write(gen(), 100)
    assert listing(store) == []


def test_scoped_deletes_on_success_and_on_error(store: TmpFiles) -> None:
    with store.scoped(iter([b"data"]), 100) as tmp:
        assert store.path(tmp).exists()
    assert listing(store) == []
    with pytest.raises(RuntimeError), store.scoped(iter([b"data"]), 100):
        raise RuntimeError
    assert listing(store) == []
    store.delete(tmp)  # idempotent


def test_async_write_and_limit(store: TmpFiles) -> None:
    async def source(n: int) -> AsyncIterator[bytes]:
        for _ in range(n):
            yield b"y" * 10

    tmp = asyncio.run(store.awrite(source(3), 100))
    assert tmp.size == 30 and store.path(tmp).read_bytes() == b"y" * 30
    with pytest.raises(FileLimitExceeded):
        asyncio.run(store.awrite(source(20), 100))
    assert listing(store) == [tmp.token]


@pytest.mark.parametrize("token", ["../x", "/etc/passwd", "a" * 31, "A" * 32, "", "a/b" + "0" * 29])
def test_token_is_validated_as_path(store: TmpFiles, token: str) -> None:
    with pytest.raises(UnsupportedFile):
        store.path(TmpFile(token=token, size=0, sha256=""))


def test_purge_removes_leftovers_and_respects_age(store: TmpFiles) -> None:
    old = store.write(iter([b"1"]), 10)
    new = store.write(iter([b"2"]), 10)
    past = time.time() - 3600
    os.utime(store.path(old), (past, past))
    assert store.purge(older_than_seconds=600) == 1
    assert listing(store) == [new.token]
    assert store.purge() == 1
    assert listing(store) == []


def test_symlinked_tmp_dir_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "tmp"
    link.symlink_to(real)
    with pytest.raises(UnsupportedFile):
        TmpFiles(link).write(iter([b"x"]), 10)
    assert list(real.iterdir()) == []
