"""Before 1.0: a Home Assistant backup (and a standalone copy of ``/data``) recovers everything.

The data directory has rows in every table (``backup_world``). The application runs as its own
process, writes are in flight when the backup starts, and the restored directory is started and
compared table by table. Invented data only.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command, op
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.auth.modes import AddonOptions, Mode
from app.db.engine import (
    DatabaseStartupError,
    alembic_config,
    create_db_engine,
    head_revision,
)
from app.db.models import Base
from tests.api.conftest import PROXY, offline_http
from tests.deploy.support import REPO, http, login, summary
from tests.integration import backup_world as world
from tests.integration.recon_world import Baseline

pytestmark = pytest.mark.slow

PAGES = ("/", "/movements", "/interest", "/interest/list", "/deposits", "/reconciliation",
         "/accounts", "/settings")  # fmt: skip
# what using the application changes by itself: compared before it serves, not after
TOUCHED_BY_USE = {"audit_log", "user_session", "app_user", "ha_user", "daily_account_value",
                  "daily_flow"}  # fmt: skip


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Source:
    def __init__(self, app: world.App, cookies: list[str]) -> None:
        self.app, self.cookies, self.data = app, cookies, app.data


@pytest.fixture(scope="module")
def template(baseline: Baseline, tmp_path_factory: pytest.TempPathFactory) -> Source:
    root = tmp_path_factory.mktemp("backup-source")
    world.seed_database(baseline.root / "caudal.db", root / "data")
    app = world.App(root / "data", free_port(), root / "app.log").start()
    try:
        cookies = world.create_users(app)
    finally:
        app.stop()
    world.fill_features(app.data)
    return Source(app, cookies)


@pytest.fixture
def source(template: Source, tmp_path: Path) -> Source:
    shutil.copytree(template.data, tmp_path / "source" / "data")
    app = world.App(tmp_path / "source" / "data", free_port(), tmp_path / "source.log")
    return Source(app, template.cookies)


def test_every_table_of_the_schema_has_rows(template: Source) -> None:
    found = world.digest(template.data / "caudal.db")
    assert set(found) == set(Base.metadata.tables) | {"alembic_version"}
    assert [name for name, (count, _) in found.items() if not count] == []


def serve_and_check(
    data: Path, log: Path, source: Source, migrated: frozenset[str] = frozenset()
) -> dict[str, object]:
    """Start on ``data``: old sessions and passwords work and the pages are served."""
    before = world.digest(data / "caudal.db")
    app = world.App(data, free_port(), log).start()
    try:
        for cookie in source.cookies:  # sessions live in the database: they survive
            for path in PAGES:
                page = http(f"{app.base}{path}", headers={"Accept": "text/html", "Cookie": cookie})
                assert page.status == 200, (path, page.status)
        figures = summary(app.base, source.cookies[0])
        login(app.base)  # pepper.key came back: the password still verifies
    finally:
        app.stop()
    after = world.digest(data / "caudal.db")
    changed = {t for t in before if before[t] != after[t]}
    assert changed <= TOUCHED_BY_USE | migrated, changed
    assert (data / "provider_keys.json").is_file()
    assert world.PROVIDER_KEY in (data / "provider_keys.json").read_text("utf-8")
    text = log.read_text("utf-8")
    for bad in ("Traceback", "E_DB_", "STARTUP_REFUSED"):
        assert bad not in text
    assert world.PROVIDER_KEY not in text
    return figures


def assert_same(restored: Path, source: Path) -> None:
    want, got = world.digest(source / "caudal.db"), world.digest(restored / "caudal.db")
    assert {t: c for t, (c, _) in got.items()} == {t: c for t, (c, _) in want.items()}
    assert got == want
    assert world.files(restored) == world.files(source)


def stop_with_writes(source: Source, sig: signal.Signals) -> list[str]:
    source.app.start()
    try:
        writer = world.Writer(source.app, world.csrf_headers(source.app, source.cookies[0])).start()
        source.app.stop(sig)
        writer.join()
    finally:
        source.app.stop()
    return writer.done


def holders(data: Path) -> set[str]:
    with closing(sqlite3.connect(data / "caudal.db")) as conn:
        return {r[0] for r in conn.execute("SELECT display_name FROM holder")}


def test_supervisor_cold_backup_restores_everything(source: Source, tmp_path: Path) -> None:
    assert world.ADDON_CONFIG["backup"] == "cold"
    confirmed = stop_with_writes(source, signal.SIGTERM)  # the Supervisor stops the add-on
    archive = tmp_path / "addon.tar.gz"
    world.supervisor_backup(source.data, archive)
    with tarfile.open(archive) as tar:
        names = set(tar.getnames())
    assert {"data/caudal.db", "data/secret.key", "data/pepper.key"} <= names
    assert "data/tmp/upload.part" not in names
    restored = world.supervisor_restore(archive, tmp_path / "restored")
    assert_same(restored, source.data)
    assert set(confirmed) <= holders(restored)
    source.app.start()  # the figures of the original, to compare with
    try:
        original = summary(source.app.base, source.cookies[0])
    finally:
        source.app.stop()
    assert serve_and_check(restored, tmp_path / "restored.log", source) == original


def test_a_backup_after_a_crash_keeps_what_is_only_in_the_wal(
    source: Source, tmp_path: Path
) -> None:
    confirmed = stop_with_writes(source, signal.SIGKILL)  # no checkpoint on close
    assert (source.data / "caudal.db-wal").stat().st_size > 0
    archive = tmp_path / "addon.tar.gz"
    world.supervisor_backup(source.data, archive)
    restored = world.supervisor_restore(archive, tmp_path / "restored")
    assert set(confirmed) <= holders(restored)
    serve_and_check(restored, tmp_path / "restored.log", source)


def test_the_add_on_serves_the_restored_data_through_ingress(
    template: Source, tmp_path: Path
) -> None:
    archive = tmp_path / "addon.tar.gz"
    world.supervisor_backup(template.data, archive)
    restored = world.supervisor_restore(archive, tmp_path / "restored")
    previous = os.umask(0o022)
    try:
        config = AppConfig(
            mode=Mode.INGRESS,
            data_dir=restored,
            addon_options=AddonOptions(admins=("invented-admin",)),
        )
        app = create_app(config, http=offline_http())
        client = TestClient(app, client=PROXY, raise_server_exceptions=False)
        headers = {
            "X-Remote-User-Id": world.HA_VIEWER_ID,
            "X-Remote-User-Name": "invented-ha-viewer",
            "Accept": "text/html",
        }
        for path in ("/", "/movements", "/interest"):
            assert client.get(path, headers=headers).status_code == 200, path
        app.state.services.engine.dispose()
    finally:
        os.umask(previous)


def test_standalone_hot_copy_with_writes_in_flight(source: Source, tmp_path: Path) -> None:
    """The documented Docker steps: snapshot, copy it and the key files, restore, start."""

    def dbtool(data: Path, verb: str) -> str:
        done = subprocess.run(  # noqa: S603 - this interpreter, the repo's script
            [sys.executable, str(REPO / "docker" / "dbtool.py"), verb],
            env={"CAUDAL_DATA_DIR": str(data)}, capture_output=True, text=True, check=True,
        )  # fmt: skip
        return done.stderr

    source.app.start()
    copy = tmp_path / "copy"
    try:
        writer = world.Writer(source.app, world.csrf_headers(source.app, source.cookies[0])).start()
        before = set(writer.done)
        dbtool(source.data, "snapshot")
        copy.mkdir()
        shutil.copyfile(source.data / "snapshot" / "caudal.db", copy / "caudal.db")
        for name in ("secret.key", "pepper.key", "provider_keys.json", "install_id"):
            shutil.copyfile(source.data / name, copy / name)
        shutil.copytree(source.data / "tls", copy / "tls")
        dbtool(source.data, "cleanup")
        writer.join()
    finally:
        source.app.stop()

    restored = tmp_path / "restored"
    shutil.copytree(copy, restored)
    (restored / "snapshot").mkdir()
    (restored / "caudal.db").rename(restored / "snapshot" / "caudal.db")
    assert "I_RESTORED" in dbtool(restored, "restore")
    assert before <= holders(restored)
    want, got = world.digest(source.data / "caudal.db"), world.digest(restored / "caudal.db")
    written_meanwhile = {"holder", "audit_log", "user_session"}
    assert {t: v for t, v in got.items() if t not in written_meanwhile} == {
        t: v for t, v in want.items() if t not in written_meanwhile
    }
    serve_and_check(restored, tmp_path / "restored.log", source)


def test_an_rc1_database_is_migrated_forward_after_the_restore(
    source: Source, tmp_path: Path
) -> None:
    engine = create_db_engine(source.data / "caudal.db")
    command.downgrade(alembic_config(engine), "0019")  # the schema of 1.0.0rc1
    engine.dispose()
    old = world.digest(source.data / "caudal.db")
    archive = tmp_path / "addon.tar.gz"
    world.supervisor_backup(source.data, archive)
    restored = world.supervisor_restore(archive, tmp_path / "restored")
    # `setting` gains the day of the first clean start on the new schema (the copy expires) and
    # the version of the budget, already converted
    migrated = frozenset(
        {"alembic_version", "deposit", "withholding_rule", "interest_link", "setting"}
        | {"declared_position"}  # 0021 adds a column
        | {"movement", "category"}  # 0023 adds two columns and seven categories
        | {"loan", "loan_event"}  # 0024 moves the opening fee and adds a column
        | {"instrument"}  # 0025 adds a column
    )
    serve_and_check(restored, tmp_path / "restored.log", source, migrated)
    new = world.digest(restored / "caudal.db")
    with closing(sqlite3.connect(restored / "caudal.db")) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (
            head_revision(),
        )
        # 0020 gives each existing deposit the percentage of the settings
        assert conn.execute("SELECT withholding_pct FROM deposit").fetchall() == [("19.0000",)]
    assert {t: new[t][0] for t in old} == {t: old[t][0] for t in old} | {
        "audit_log": new["audit_log"][0],
        "user_session": new["user_session"][0],
        "daily_account_value": new["daily_account_value"][0],
        "daily_flow": new["daily_flow"][0],
        "setting": old["setting"][0] + 2,
        "category": old["category"][0] + 7,
    }


def to_revision(data: Path, revision: str) -> None:
    engine = create_db_engine(data / "caudal.db")
    command.downgrade(alembic_config(engine), revision)
    engine.dispose()


def rows(data: Path, table: str) -> int:
    return world.digest(data / "caudal.db")[table][0]


def test_updating_rc1_in_place_keeps_everything_and_a_copy_of_the_old_database(
    source: Source, tmp_path: Path
) -> None:
    to_revision(source.data, "0019")  # the data directory 1.0.0rc1 leaves
    old = world.digest(source.data / "caudal.db")
    assert [name for name, (count, _) in old.items() if not count] == []
    # `setting` gains the day of the first clean start on the new schema (the copy expires) and
    # the version of the budget, already converted
    migrated = frozenset(
        {"alembic_version", "deposit", "withholding_rule", "interest_link", "setting"}
        | {"declared_position"}  # 0021 adds a column
        | {"movement", "category"}  # 0023 adds two columns and seven categories
        | {"loan", "loan_event"}  # 0024 moves the opening fee and adds a column
        | {"instrument"}  # 0025 adds a column
    )
    serve_and_check(source.data, tmp_path / "updated.log", source, migrated)
    copy = source.data / "pre-migration" / "caudal-0019.db"
    assert world.digest(copy) == old
    new = world.digest(source.data / "caudal.db")
    changed = {"alembic_version", "declared_position", "deposit", "setting", "movement"}
    changed |= {"category", "loan", "loan_event", "instrument"}
    untouched = set(old) - TOUCHED_BY_USE - changed
    assert new["setting"][0] == old["setting"][0] + 2
    assert {t: new[t] for t in untouched} == {t: old[t] for t in untouched}
    assert new["deposit"][0] == old["deposit"][0]
    assert new["movement"][0] == old["movement"][0]
    assert new["category"][0] == old["category"][0] + 7
    assert new["declared_position"][0] == old["declared_position"][0]
    assert (new["loan"][0], new["loan_event"][0]) == (old["loan"][0], old["loan_event"][0])
    assert new["loan_cost"][0] == 1
    assert "I_PREMIGRATION_COPY" in (tmp_path / "updated.log").read_text("utf-8")


def test_a_failed_update_leaves_the_populated_database_as_it_was(
    source: Source, tmp_path: Path
) -> None:
    to_revision(source.data, "0018")  # two steps to take: the first commits, the second fails
    old = world.digest(source.data / "caudal.db")
    previous = os.umask(0o022)
    try:
        config = AppConfig(mode=Mode.STANDALONE, data_dir=source.data)
        fault = patch.object(op, "bulk_insert", side_effect=RuntimeError("injected"))
        with fault, pytest.raises(DatabaseStartupError) as info:
            create_app(config, http=offline_http())
    finally:
        os.umask(previous)
    assert info.value.code == "E_DB_MIGRATION"
    assert world.digest(source.data / "caudal.db") == old
    assert world.digest(source.data / "pre-migration" / "caudal-0018.db") == old


def test_the_application_does_not_start_empty_when_the_database_is_lost(
    source: Source, tmp_path: Path
) -> None:
    """What restoring a backup of 1.0.0rc1 leaves: the keys and no database."""
    (source.data / "caudal.db").unlink()
    with pytest.raises(AssertionError, match="E_DB_MISSING"):
        source.app.start()
    assert not (source.data / "caudal.db").exists()


def test_the_rc1_exclusions_left_the_database_out_of_the_backup(
    template: Source, tmp_path: Path
) -> None:
    """Why the add-on changed: the Supervisor's matching also dropped ``snapshot/caudal.db``."""
    data = tmp_path / "data"
    shutil.copytree(template.data, data)
    (data / "snapshot").mkdir()
    shutil.copyfile(data / "caudal.db", data / "snapshot" / "caudal.db")
    archive = tmp_path / "rc1.tar.gz"
    world.supervisor_backup(data, archive, ["caudal.db", "caudal.db-wal", "caudal.db-shm", "tmp/*"])
    with tarfile.open(archive) as tar:
        assert [n for n in tar.getnames() if n.endswith("caudal.db")] == []
