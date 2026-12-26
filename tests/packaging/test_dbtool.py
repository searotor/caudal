"""A hot copy of /data made with dbtool restores with an intact database (SPEC 12)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import sqlite3
import stat
import threading
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text

from app.db.engine import check_database, create_db_engine, upgrade_to_head

REPO = Path(__file__).resolve().parents[2]


def load_tool(data: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("CAUDAL_DATA_DIR", str(data))
    spec = importlib.util.spec_from_file_location("dbtool", REPO / "docker" / "dbtool.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_data_dir(root: Path) -> None:
    root.mkdir()
    engine = create_db_engine(root / "caudal.db")
    upgrade_to_head(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO setting (key, value) VALUES ('probe_0', '0')"))
    engine.dispose()
    (root / "secret.key").write_bytes(b"k" * 32)
    (root / "tmp").mkdir()
    (root / "tmp" / "upload.part").write_bytes(b"x")


def hot_copy(src: Path, dest: Path) -> None:
    """The documented standalone copy: /data without the live database files and tmp/."""
    for path in sorted(src.rglob("*")):
        rel = path.relative_to(src).as_posix()
        if rel in ("caudal.db", "caudal.db-wal", "caudal.db-shm") or rel.startswith("tmp/"):
            continue
        target = dest / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def test_hot_backup_with_a_writer_restores_an_intact_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = tmp_path / "live"
    make_data_dir(live)
    stop = threading.Event()
    written: list[int] = []

    def writer() -> None:
        conn = sqlite3.connect(live / "caudal.db", timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        n = 1
        while not stop.is_set():
            with conn:
                conn.execute("INSERT INTO setting (key, value) VALUES (?, '0')", (f"probe_{n}",))
            written.append(n)
            n += 1
        conn.close()

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        while len(written) < 20:
            pass
        tool = load_tool(live, monkeypatch)
        before = len(written)
        assert tool.snapshot() == 0  # with the application writing
        backup = tmp_path / "backup"
        hot_copy(live, backup)
    finally:
        stop.set()
        thread.join()
    assert tool.cleanup() == 0 and not (live / "snapshot").exists()

    assert not (backup / "caudal.db").exists() and not (backup / "caudal.db-wal").exists()
    assert not (backup / "tmp" / "upload.part").exists()  # tmp/ is left out
    assert (backup / "secret.key").read_bytes() == b"k" * 32

    restored = tmp_path / "restored"  # a clean installation receives the backup
    shutil.copytree(backup, restored)
    tool2 = load_tool(restored, monkeypatch)
    assert tool2.restore() == 0
    assert stat.S_IMODE((restored / "caudal.db").stat().st_mode) == 0o600
    assert not (restored / "snapshot").exists()

    engine = create_db_engine(restored / "caudal.db")
    try:
        check_database(engine)  # PRAGMA integrity_check ok and Alembic at head
        with engine.connect() as conn:
            count = conn.execute(
                text("SELECT count(*) FROM setting WHERE key LIKE 'probe_%'")
            ).scalar_one()
    finally:
        engine.dispose()
    assert count >= before  # everything committed before the snapshot is there


def test_restore_never_overwrites_a_live_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_data_dir(tmp_path / "d")
    tool = load_tool(tmp_path / "d", monkeypatch)
    assert tool.snapshot() == 0
    (tmp_path / "d" / "snapshot" / "caudal.db").write_bytes(b"garbage")
    assert tool.restore() == 0
    assert sqlite3.connect(tmp_path / "d" / "caudal.db").execute(
        "PRAGMA integrity_check"
    ).fetchone() == ("ok",)


def test_a_damaged_snapshot_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "d"
    (data / "snapshot").mkdir(parents=True)
    (data / "snapshot" / "caudal.db").write_bytes(b"not a database" * 100)
    tool = load_tool(data, monkeypatch)
    assert tool.restore() == 1
    assert not (data / "caudal.db").exists()  # the app would not start without a database


def test_fresh_install_and_missing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "d"
    data.mkdir()
    tool = load_tool(data, monkeypatch)
    assert tool.restore() == 0 and not (data / "caudal.db").exists()
    assert tool.snapshot() == 1  # nothing to snapshot: backup_pre fails loudly
    assert tool.main(["bogus"]) == 2 and tool.main([]) == 2


def test_symlinks_are_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_data_dir(tmp_path / "d")
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, tmp_path / "d" / "snapshot")
    tool = load_tool(tmp_path / "d", monkeypatch)
    assert tool.snapshot() == 1
    assert list(outside.iterdir()) == []
    assert tool.cleanup() == 1 and outside.exists()


def test_restore_does_not_follow_a_planted_link_for_the_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5-M2: the destination is created exclusively and never through a symbolic link."""
    data = tmp_path / "d"
    make_data_dir(data)
    tool = load_tool(data, monkeypatch)
    assert tool.snapshot() == 0
    (data / "caudal.db").unlink()
    for name in ("caudal.db-wal", "caudal.db-shm"):
        (data / name).unlink(missing_ok=True)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    os.symlink(victim, data / "caudal.db.restoring")
    assert tool.restore() == 0
    assert victim.read_text() == "keep me"  # the link was removed, not written through
    assert not (data / "caudal.db.restoring").exists()
    assert stat.S_IMODE((data / "caudal.db").stat().st_mode) == 0o600


def test_snapshot_does_not_write_through_a_planted_partial_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "d"
    make_data_dir(data)
    (data / "snapshot").mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    os.symlink(victim, data / "snapshot" / "caudal.db.partial")
    tool = load_tool(data, monkeypatch)
    assert tool.snapshot() == 0
    assert victim.read_text() == "keep me"


def test_open_new_refuses_existing_files_and_links(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = load_tool(tmp_path, monkeypatch)
    target = tmp_path / "t"
    os.close(tool._open_new(target))
    with pytest.raises(FileExistsError):
        tool._open_new(target)
    link = tmp_path / "l"
    os.symlink(tmp_path / "nowhere", link)
    with pytest.raises(OSError):
        tool._open_new(link)


def test_a_snapshot_directory_that_is_a_link_is_refused_by_restore_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "d"
    data.mkdir()
    real = tmp_path / "real"
    (real).mkdir()
    (real / "caudal.db").write_bytes(b"x")
    os.symlink(real, data / "snapshot")
    tool = load_tool(data, monkeypatch)
    assert tool.restore() == 1
    assert tool.cleanup() == 1
    assert not (data / "caudal.db").exists() and (real / "caudal.db").exists()


def test_restore_drops_a_leftover_wal_of_a_deleted_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deleting only caudal.db must not let the old -wal be applied to the restored one."""
    data = tmp_path / "d"
    make_data_dir(data)
    tool = load_tool(data, monkeypatch)
    assert tool.snapshot() == 0
    (data / "caudal.db").unlink()
    for name in ("caudal.db-wal", "caudal.db-shm"):
        (data / name).write_bytes(b"leftover" * 64)
    assert tool.restore() == 0
    assert not (data / "caudal.db-wal").exists() and not (data / "caudal.db-shm").exists()
