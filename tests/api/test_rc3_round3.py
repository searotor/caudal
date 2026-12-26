"""Regressions of the third security audit of 1.0.0rc3. Invented data only."""

from __future__ import annotations

import inspect
import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import pytest
from sqlalchemy import delete

from app.api.app import create_app
from app.auth.modes import Mode
from app.cashflow import suggestions
from app.core.roles import Role
from app.core.types import Actor
from app.db import models as m
from app.db import premigrate
from app.db.datadir import DataDirError, prepare_data_dir
from app.db.engine import _only_bookkeeping
from docker import dbtool
from tests.api.conftest import Harness, _config, build_harness, fast_hasher, offline_http
from tests.api.test_category_suggestions import _book
from tests.api.test_loan_previews import JSON

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _pending(h: Harness) -> str | None:
    with h.services.factory() as session:
        row = session.get(m.Setting, premigrate.PENDING_KEY)
        return None if row is None else row.value


def _retry(h: Harness) -> None:
    premigrate.retry_pending_removal(h.services.factory, h.services.paths.db)


def _copy(folder: Path, name: str, content: bytes) -> Path:
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / name
    path.write_bytes(content)
    return path


def _wipe(h: Harness) -> None:
    body = {"confirmation": "confirm"}
    response = h.call("admin", "POST", "/settings/wipe", json_body=body, headers=JSON)
    assert response.status_code == 409, response.text
    assert response.json()["error"] == "E_WIPE_COPIES"


# ------------------------------------------------------- R3-1: the retry of a failed wipe


def test_the_retry_keeps_what_was_written_after_the_wipe(h: Harness, tmp_path: Path) -> None:
    root = h.services.paths.root
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "snapshot").symlink_to(elsewhere)
    _wipe(h)
    time.sleep(0.05)
    (root / "snapshot").unlink()
    _copy(root / "snapshot", "caudal.db", b"after the wipe")
    _copy(root / "pre-migration", "caudal-0001.db", b"after the wipe")
    old = _copy(root / "snapshot", "caudal.db.partial", b"before the wipe")
    os.utime(old, ns=(1, 1))
    _retry(h)
    assert _names(root / "snapshot") == ["caudal.db"]
    assert _names(root / "pre-migration") == ["caudal-0001.db"]
    assert _pending(h) is None


def test_an_emptied_folder_leaves_the_retry(h: Harness, tmp_path: Path) -> None:
    root = h.services.paths.root
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / "pre-migration").symlink_to(elsewhere)
    _copy(root / "snapshot", "caudal.db", b"before the wipe")
    _wipe(h)
    assert _names(root / "snapshot") == []
    assert '"left":["pre-migration"]' in str(_pending(h))
    later = _copy(root / "snapshot", "caudal.db", b"copied back keeping its date")
    os.utime(later, ns=(1, 1))
    _retry(h)
    assert later.exists()
    assert _pending(h) is not None


def test_a_wal_that_cannot_be_emptied_is_a_closed_code_and_retried(h: Harness) -> None:
    failing = sqlite3.OperationalError("disk I/O error")
    with patch("app.api.routes.settings_routes.truncate_wal", side_effect=failing):
        _wipe(h)
    assert '"left":[]' in str(_pending(h))
    with patch("app.db.premigrate.truncate_wal", side_effect=failing):
        _retry(h)
    assert _pending(h) is not None
    _retry(h)
    assert _pending(h) is None


# ------------------------------------------------------------- R3-2: a replaced key


def _restart(data: Path, *, accept: bool = False) -> None:
    app = create_app(
        _config(data, Mode.STANDALONE, accept_new_keys=accept),
        hasher=fast_hasher(b"q" * 32),
        http=offline_http(),
    )
    app.state.services.engine.dispose()


def _count(data: Path, sql: str) -> int:
    with sqlite3.connect(data / "caudal.db") as conn:
        return int(conn.execute(sql).fetchone()[0])


SESSIONS = "SELECT count(*) FROM user_session"
CHECKS = "SELECT count(*) FROM setting WHERE key LIKE 'key_check2.%'"


@pytest.mark.parametrize("name", ["pepper.key", "secret.key"])
def test_a_replaced_key_is_refused_until_new_keys_are_accepted(
    tmp_path: Path, name: str, caplog: pytest.LogCaptureFixture
) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    root = h.services.paths.root
    h.services.engine.dispose()
    assert _count(root, CHECKS) == 2
    assert _count(root, SESSIONS) > 0
    (root / name).write_bytes(b"z" * 32)
    with pytest.raises(DataDirError) as info:
        _restart(root)
    assert info.value.code == "E_KEYS_MISMATCH"
    assert _count(root, SESSIONS) > 0
    with caplog.at_level(logging.WARNING):
        _restart(root, accept=True)
    assert "W_SESSIONS_REVOKED" in caplog.text
    assert _count(root, SESSIONS) == 0
    _restart(root)  # the new values were recorded
    assert _count(root, CHECKS) == 2


def test_the_first_start_after_the_upgrade_records_the_keys(h: Harness) -> None:
    root = h.services.paths.root
    with h.services.factory.begin() as session:
        session.execute(delete(m.Setting).where(m.Setting.key.startswith("key_check2.")))
    h.services.engine.dispose()
    _restart(root)
    assert _count(root, CHECKS) == 2
    with sqlite3.connect(root / "caudal.db") as conn:
        stored = " ".join(r[0] for r in conn.execute("SELECT value FROM setting"))
    for name in ("secret.key", "pepper.key"):
        assert (root / name).read_bytes().hex() not in stored


def test_an_unused_database_takes_other_keys(tmp_path: Path) -> None:
    data = tmp_path / "data"
    _restart(data)
    (data / "pepper.key").write_bytes(b"z" * 32)
    _restart(data)
    _restart(data)


def test_missing_keys_accepted_are_recorded_again(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    root = h.services.paths.root
    h.services.engine.dispose()
    (root / "pepper.key").unlink()
    _restart(root, accept=True)
    _restart(root)


# ------------------------------------------------------- I-1: a folder swapped for a link


def test_a_folder_swapped_while_it_is_emptied_does_not_move_the_deletion(tmp_path: Path) -> None:
    data = tmp_path / "data"
    victim = tmp_path / "victim"
    folder = data / "snapshot"
    data.mkdir()
    _copy(victim, "caudal.db", b"live")
    _copy(folder, "caudal.db", b"old")
    real = premigrate._names

    def swap(fd: int) -> list[str]:
        found = real(fd)
        if not (data / "moved").exists():
            folder.rename(data / "moved")
            folder.symlink_to(victim)
        return found

    with patch.object(premigrate, "_names", swap):
        premigrate.remove_copies(data / "caudal.db", ["snapshot"])
    assert (victim / "caudal.db").read_bytes() == b"live"
    assert _names(data / "moved") == []


# ------------------------------------------------------------- I-2: E_DB_MISSING edges


def test_a_database_that_is_a_folder_is_a_closed_code(tmp_path: Path) -> None:
    (tmp_path / "d" / "caudal.db").mkdir(parents=True)
    with pytest.raises(DataDirError) as info:
        prepare_data_dir(tmp_path / "d")
    assert info.value.code == "E_DB_MISSING"


def test_a_snapshot_folder_that_cannot_be_read_never_starts_empty(tmp_path: Path) -> None:
    real = os.lstat

    def denied(path: str | Path) -> os.stat_result:
        if Path(path).parent.name == "snapshot":
            raise PermissionError(13, "denied")
        return real(path)

    with patch("app.db.datadir.os.lstat", denied), pytest.raises(DataDirError) as info:
        prepare_data_dir(tmp_path / "d")
    assert info.value.code == "E_DB_MISSING"
    assert not (tmp_path / "d" / "caudal.db").exists()


# ----------------------------------------------------------- I-3: backups of 1.0.0rc1


def test_the_backups_of_rc1_hold_no_database_and_the_docs_say_so() -> None:
    # the Supervisor matches each pattern with PurePath.match; this was the rc1 configuration
    assert PurePosixPath("/data/snapshot/caudal.db").match("caudal.db")
    for path, words in (
        ("addon/DOCS.md", ("cannot be recovered", "no se pueden recuperar")),
        ("docs/user/en/13-backup-restore.md", ("cannot be recovered",)),
        ("docs/user/es/13-backup-restore.md", ("no se puede recuperar",)),
        ("docs/user/en/14-updating.md", ("cannot be recovered",)),
        ("docs/user/es/14-updating.md", ("no se pueden recuperar",)),
    ):
        text = " ".join((ROOT / path).read_text().replace("\n> ", " ").split())
        for expected in words:
            assert expected in text, path


# ---------------------------------------------------- I-4: scoring one pending movement


def test_one_movement_outside_the_window_has_no_proposal(h: Harness) -> None:
    _account, category, movement = _book(h)
    service = h.services.suggestions
    actor = Actor("user", "1", Role.ADMIN)
    found = service.current(movement, actor)
    assert found is not None and found.category_id == category
    with patch.object(suggestions, "MAX_PENDING", 0):
        assert service.current(movement, actor) is None


def test_the_kept_model_is_read_under_its_lock(h: Harness) -> None:
    source = inspect.getsource(suggestions.Suggestions.current)
    assert "with self._model_lock:\n                kept = self._model" in source


# ---------------------------------------------------------------- the rest


def test_the_snapshot_tool_no_longer_says_it_runs_at_start() -> None:
    assert "entry point runs it" not in str(dbtool.__doc__)


@pytest.mark.parametrize("row", [{"key": "setup_token_sha256"}, (), None])
def test_an_unexpected_parameter_shape_counts_as_a_write_of_data(row: object) -> None:
    statement = 'DELETE FROM setting WHERE setting."key" = ?'
    assert _only_bookkeeping(statement, ("setup_token_sha256",), False)
    assert _only_bookkeeping(statement, row, False) is False


def test_the_leftover_snapshot_remedy_can_be_done_from_home_assistant() -> None:
    for language, word in (("en", "reinstall"), ("es", "instala de nuevo")):
        text = (ROOT / f"docs/user/{language}/16-troubleshooting.md").read_text()
        row = next(x for x in text.splitlines() if x.startswith("| `W_SNAPSHOT_LEFTOVER`"))
        assert word in row


def test_the_threat_model_covers_what_is_new_since_rc1() -> None:
    text = (ROOT / "docs/THREAT_MODEL.md").read_text()
    for expected in ("| INC-D3 |", "| INC-T7 |", "| INC-T8 |", "### 8.13", "E_KEYS_MISMATCH"):
        assert expected in text
    row = next(x for x in text.splitlines() if x.startswith("| CON-I3 |"))
    assert "tests/api/test_rc3_round2.py" in row
