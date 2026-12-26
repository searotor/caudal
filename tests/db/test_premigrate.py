"""The copy before a schema upgrade, its return when the upgrade fails, and the refusal to start
empty on a data directory that lost its database. Invented data only."""

from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from alembic import command, op

from app.core.types import Role
from app.db import models as m
from app.db import premigrate
from app.db.datadir import DataDirError, check_permissions, prepare_data_dir
from app.db.engine import (
    DatabaseStartupError,
    alembic_config,
    create_db_engine,
    head_revision,
    make_session_factory,
)
from app.db.types import utc_now_text


@pytest.fixture(autouse=True)
def restore_umask() -> Iterator[None]:
    old = os.umask(0o022)
    os.umask(old)
    yield
    os.umask(old)


def make_db(root: Path, revision: str) -> Path:
    """A data directory whose database is at ``revision``, with one invented row."""
    db = prepare_data_dir(root).db
    engine = create_db_engine(db)
    command.upgrade(alembic_config(engine), revision)
    engine.dispose()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO setting (key, value) VALUES ('default_locale', '\"es\"')")
    return db


def content(db: Path) -> list[str]:
    with closing(sqlite3.connect(db)) as conn:
        return sorted(conn.iterdump())


def revision(db: Path) -> str:
    with closing(sqlite3.connect(db)) as conn:
        return str(conn.execute("SELECT version_num FROM alembic_version").fetchone()[0])


def migrate(db: Path) -> None:
    engine = create_db_engine(db)
    try:
        premigrate.migrate(engine, db)
    finally:
        engine.dispose()


def copies(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "pre-migration").glob("*"))


def boom(*_args: Any, **_kwargs: Any) -> None:
    raise RuntimeError("injected")


def test_an_upgrade_leaves_a_private_copy_of_the_old_database(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    before = content(db)
    migrate(db)
    assert revision(db) == head_revision()
    copy = tmp_path / "d" / "pre-migration" / "caudal-0019.db"
    assert content(copy) == before
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    assert stat.S_IMODE(copy.parent.stat().st_mode) == 0o700
    assert copies(tmp_path / "d") == ["caudal-0019.db"]  # no partial file left


def test_a_new_or_current_database_is_not_copied(tmp_path: Path) -> None:
    db = prepare_data_dir(tmp_path / "d").db
    migrate(db)
    migrate(db)
    assert not (tmp_path / "d" / "pre-migration").exists()


@pytest.mark.parametrize("start", ["0018", "0019"])
def test_a_failure_in_the_middle_of_the_chain_puts_the_copy_back(
    tmp_path: Path, start: str
) -> None:
    """From 0018, 0019 has committed when 0020 fails after its DDL: the copy undoes both."""
    db = make_db(tmp_path / "d", start)
    before = content(db)
    with patch.object(op, "bulk_insert", boom), pytest.raises(DatabaseStartupError) as info:
        migrate(db)
    assert info.value.code == "E_DB_MIGRATION"
    assert revision(db) == start
    assert content(db) == before
    assert content(tmp_path / "d" / "pre-migration" / f"caudal-{start}.db") == before
    migrate(db)  # the next start, with the fault gone
    assert revision(db) == head_revision()


def test_only_the_latest_copy_is_kept(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0017")
    for start in ("0017", "0018", "0019"):
        premigrate.write_copy(db, start)
    assert copies(tmp_path / "d") == ["caudal-0019.db"]


def test_too_little_space_says_so_and_changes_nothing(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    before = content(db)
    size = db.stat().st_size
    with patch.object(premigrate.shutil, "disk_usage") as usage:
        usage.return_value.free = size * 11 // 10  # the margin is missing
        with pytest.raises(DatabaseStartupError) as info:
            migrate(db)
    assert info.value.code == "E_PREMIGRATION_SPACE"
    assert content(db) == before
    assert copies(tmp_path / "d") == []


def factory_of(db: Path) -> Any:
    return make_session_factory(create_db_engine(db))


def test_the_copy_goes_thirty_days_after_the_first_clean_start(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    migrate(db)
    factory = factory_of(db)
    first = date(2026, 3, 1)
    for day in (first, first + timedelta(days=29)):  # a restart does not restart the count
        premigrate.expire_copies(factory, db, day)
        assert copies(tmp_path / "d") == ["caudal-0019.db"]
    premigrate.expire_copies(factory, db, first + timedelta(days=30))
    assert copies(tmp_path / "d") == []
    with factory() as session:
        assert session.get(m.Setting, premigrate.SETTING_KEY) is None
    factory.kw["bind"].dispose()


def test_a_newer_copy_starts_its_own_thirty_days(tmp_path: Path) -> None:
    """A rollback and a second upgrade must not meet the date of the first one."""
    db = make_db(tmp_path / "d", "0019")
    migrate(db)
    factory = factory_of(db)
    premigrate.expire_copies(factory, db, date(2026, 3, 1))
    copy = tmp_path / "d" / "pre-migration" / "caudal-0019.db"
    os.utime(copy, ns=(1, 1))
    premigrate.expire_copies(factory, db, date(2026, 6, 1))
    assert copies(tmp_path / "d") == ["caudal-0019.db"]
    factory.kw["bind"].dispose()


def test_lax_copies_and_snapshots_are_reported(tmp_path: Path) -> None:
    paths = prepare_data_dir(tmp_path / "d")
    assert check_permissions(paths) == []
    for name in ("pre-migration", "snapshot"):
        folder = paths.root / name
        folder.mkdir(mode=0o700)
        (folder / "caudal.db").write_bytes(b"x")
        folder.chmod(0o755)
        (folder / "caudal.db").chmod(0o644)
    assert check_permissions(paths) == [
        "W_PERM_PREMIGRATION",
        "W_PERM_PREMIGRATION_FILE",
        "W_PERM_SNAPSHOT",
        "W_PERM_SNAPSHOT_FILE",
    ]


def test_a_database_of_a_newer_version_is_left_alone(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "head")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE alembic_version SET version_num = '9999'")
    before = content(db)
    with pytest.raises(DatabaseStartupError):
        migrate(db)
    assert content(db) == before
    assert not (tmp_path / "d" / "pre-migration").exists()


def test_without_a_copy_nothing_is_migrated(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "d" / "pre-migration").symlink_to(outside)
    before = content(db)
    with pytest.raises(DatabaseStartupError) as info:
        migrate(db)
    assert info.value.code == "E_PREMIGRATION_COPY"
    assert content(db) == before
    assert list(outside.iterdir()) == []


def test_a_planted_link_is_not_written_through(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    folder = tmp_path / "d" / "pre-migration"
    folder.mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    (folder / "caudal-0019.db.partial").symlink_to(victim)
    (folder / "caudal-0019.db").symlink_to(victim)
    migrate(db)
    assert victim.read_text() == "keep me"
    assert not (folder / "caudal-0019.db").is_symlink()


def test_if_the_copy_cannot_be_put_back_the_code_says_so(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")

    def break_the_copy(*_args: Any, **_kwargs: Any) -> None:
        (tmp_path / "d" / "pre-migration" / "caudal-0019.db").write_bytes(b"not a database" * 100)
        raise RuntimeError("injected")

    with patch.object(op, "bulk_insert", break_the_copy), pytest.raises(DatabaseStartupError) as e:
        migrate(db)
    assert e.value.code == "E_PREMIGRATION_RESTORE"


def test_the_total_deletion_removes_the_copies(tmp_path: Path) -> None:
    db = make_db(tmp_path / "d", "0019")
    migrate(db)
    (tmp_path / "d" / "pre-migration" / "caudal-0018.db.partial").write_bytes(b"x")
    snapshot = tmp_path / "d" / "snapshot"
    snapshot.mkdir()
    for name in ("caudal.db", "caudal.db.partial", "caudal.db-wal"):
        (snapshot / name).write_bytes(b"x")
    premigrate.remove_copies(db)
    assert list(snapshot.iterdir()) == []
    premigrate.remove_copies(tmp_path / "nowhere" / "caudal.db")
    assert copies(tmp_path / "d") == []


def test_a_folder_that_is_not_ours_is_not_emptied_and_is_reported(tmp_path: Path) -> None:
    db = prepare_data_dir(tmp_path / "d").db
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "caudal.db").write_bytes(b"keep")
    (tmp_path / "d" / "snapshot").symlink_to(outside)
    assert premigrate.remove_copies(db) == ["snapshot"]
    assert (outside / "caudal.db").read_bytes() == b"keep"


# ------------------------------------------------------------------- a lost database


def used_dir(root: Path) -> Path:
    prepare_data_dir(root)
    return root


@pytest.mark.parametrize("loss", ["deleted", "empty", "snapshot"])
def test_keys_without_a_database_refuse_to_start(tmp_path: Path, loss: str) -> None:
    root = used_dir(tmp_path / "d")
    db = root / "caudal.db"
    if loss == "snapshot":  # a copy that nobody restored (standalone image)
        (root / "snapshot").mkdir()
        db.rename(root / "snapshot" / "caudal.db")
    elif loss == "empty":
        db.write_bytes(b"")
    else:
        db.unlink()
    with pytest.raises(DataDirError) as info:
        prepare_data_dir(root)
    assert info.value.code == "E_DB_MISSING"
    assert not db.exists() or db.stat().st_size == 0  # nothing was created


def test_removing_the_keys_is_the_deliberate_fresh_start(tmp_path: Path) -> None:
    root = used_dir(tmp_path / "d")
    for name in ("caudal.db", "secret.key", "pepper.key"):
        (root / name).unlink()
    assert prepare_data_dir(root).db.is_file()


def test_a_first_start_that_stopped_before_the_keys_goes_on(tmp_path: Path) -> None:
    root = used_dir(tmp_path / "d")
    (root / "secret.key").unlink()
    (root / "pepper.key").unlink()
    assert prepare_data_dir(root).pepper_key.is_file()


# ----------------------------------------------------------------------- lost keys


def with_a_user(root: Path, table: str) -> Path:
    paths = prepare_data_dir(root)
    engine = create_db_engine(paths.db)
    command.upgrade(alembic_config(engine), "head")
    factory = make_session_factory(engine)
    with factory.begin() as session:
        if table == "app_user":
            session.add(
                m.AppUser(
                    username="invented",
                    password_hash="x",
                    role=Role.ADMIN,
                    locale=m.Locale.ES,
                    must_change_password=False,
                    password_changed_at=utc_now_text(),
                )
            )
        elif table == "ha_user":
            session.add(
                m.HaUser(
                    ha_user_id="a" * 32, first_seen_at=utc_now_text(), last_seen_at=utc_now_text()
                )
            )
    engine.dispose()
    if table == "provider_keys":
        (root / "provider_keys.json").write_text('{"keys":{}}')
    return root


@pytest.mark.parametrize("key", ["secret.key", "pepper.key"])
@pytest.mark.parametrize("table", ["app_user", "ha_user", "provider_keys"])
def test_a_used_database_without_a_key_does_not_start(tmp_path: Path, table: str, key: str) -> None:
    root = with_a_user(tmp_path / "d", table)
    (root / key).unlink()
    with pytest.raises(DataDirError) as info:
        prepare_data_dir(root)
    assert info.value.code == "E_KEYS_MISSING"
    assert not (root / key).exists()
    assert prepare_data_dir(root, accept_new_keys=True).secret_key.is_file()
    assert (root / key).stat().st_size == 32
