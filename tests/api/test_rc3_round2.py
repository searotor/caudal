"""Regressions of the second security audit of 1.0.0rc3. Invented data only."""

from __future__ import annotations

import io
import json
import logging
import os
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import delete, func, insert, select, text

from app.api.routes.system import _build_export
from app.auth.modes import Mode
from app.db import models as m
from app.db import premigrate
from app.db.datadir import DataDirError, check_permissions, prepare_data_dir
from app.db.engine import BOOKKEEPING_SETTINGS, write_generation
from tests.api.conftest import Harness, build_harness
from tests.api.test_category_suggestions import _book, _stored
from tests.api.test_loan_previews import JSON, post


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


# ---------------------------------------------------------------- new keys and sessions


def test_accepting_new_keys_closes_every_session(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)  # builds users with sessions
    root = h.services.paths.root
    h.services.engine.dispose()

    def sessions() -> tuple[int, int]:
        services = build_harness_services(root)
        with services() as session:
            found = session.scalar(select(func.count()).select_from(m.UserSession))
            audited = session.scalar(
                select(func.count())
                .select_from(m.AuditLog)
                .where(m.AuditLog.action == "session.revoke")
            )
        return int(found or 0), int(audited or 0)

    had, before = sessions()
    assert had > 0
    (root / "pepper.key").unlink()
    with pytest.raises(DataDirError):
        prepare_data_dir(root)
    assert sessions() == (had, before)
    with caplog.at_level(logging.WARNING):
        prepare_data_dir(root, accept_new_keys=True)
    assert sessions() == (0, before + 1)
    assert "W_SESSIONS_REVOKED" in caplog.text


def build_harness_services(root: Path) -> Any:
    from app.db.engine import create_db_engine, make_session_factory

    return make_session_factory(create_db_engine(root / "caudal.db"))


# ---------------------------------------------------------------- snapshot leftovers


def leftover(root: Path) -> Path:
    folder = root / "snapshot"
    folder.mkdir(mode=0o700)
    (folder / "caudal.db").write_bytes(b"old")
    return folder


@pytest.mark.parametrize(("mode", "stays"), [(Mode.INGRESS, False), (Mode.STANDALONE, True)])
def test_the_add_on_removes_a_leftover_snapshot_after_a_clean_start(
    tmp_path: Path, mode: Mode, stays: bool
) -> None:
    (tmp_path / "data").mkdir()
    leftover(tmp_path / "data")
    prepared = tmp_path / "data" / "caudal.db"
    assert not prepared.exists()
    with pytest.raises(DataDirError):  # alone, it never becomes an empty start
        prepare_data_dir(tmp_path / "data")
    (tmp_path / "data" / "snapshot").rename(tmp_path / "aside")
    prepare_data_dir(tmp_path / "data")
    (tmp_path / "aside").rename(tmp_path / "data" / "snapshot")
    h = build_harness(tmp_path / "data", mode)
    try:
        assert (tmp_path / "data" / "snapshot").exists() is stays
    finally:
        h.services.engine.dispose()


def test_a_snapshot_that_is_a_link_is_left_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "caudal.db").write_bytes(b"keep")
    (tmp_path / "snapshot").symlink_to(outside)
    premigrate.drop_leftover_snapshot(tmp_path / "caudal.db")
    assert (outside / "caudal.db").read_bytes() == b"keep"
    assert "W_SNAPSHOT_LEFTOVER" in caplog.text


@pytest.mark.parametrize("name", ["snapshot", "pre-migration"])
def test_a_folder_that_cannot_be_read_is_a_warning(tmp_path: Path, name: str) -> None:
    paths = prepare_data_dir(tmp_path / "d")
    folder = paths.root / name
    folder.mkdir(mode=0o700)
    folder.chmod(0o000)
    try:
        codes = check_permissions(paths)
    finally:
        folder.chmod(0o700)
    assert codes == [f"W_PERM_{name.replace('-', '').upper()}"]


# ---------------------------------------------------------------- the total deletion

MARK = b"ZQXMARKERINVENTED"


def marked_book(h: Harness) -> None:
    bank = post(h, "/institutions", {"name": "Invented " + MARK.decode()}, status=201)["id"]
    body = {"institution_id": bank, "name": "Daily", "type": "current", "currency": "EUR"}
    account = post(h, "/accounts", body, status=201)["id"]
    for n in range(20):
        movement = {"account_id": account, "type": "withdrawal", "trade_date": "2025-03-04",
                    "amount": "-7", "description": f"{MARK.decode()} {n}"}  # fmt: skip
        post(h, "/movements", movement, status=201)


def marks(root: Path) -> int:
    return sum(p.read_bytes().count(MARK) for p in root.glob("caudal.db*"))


def test_the_total_deletion_empties_the_write_ahead_log(h: Harness) -> None:
    marked_book(h)
    assert marks(h.services.paths.root) > 0
    post(h, "/settings/wipe", {"confirmation": "confirm"})
    assert marks(h.services.paths.root) == 0


def test_a_copy_that_could_not_be_removed_is_retried(h: Harness, tmp_path: Path) -> None:
    marked_book(h)
    root = h.services.paths.root
    (root / "snapshot").symlink_to(tmp_path)
    changed: list[bool] = []
    h.services.change_hooks.append(lambda: changed.append(True))
    response = h.call("admin", "POST", "/settings/wipe", json_body={"confirmation": "confirm"},
                      headers=dict(JSON))  # fmt: skip
    assert response.status_code == 409
    assert changed == [True] and marks(root) == 0

    def pending() -> bool:
        with h.services.factory() as session:
            return session.get(m.Setting, premigrate.PENDING_KEY) is not None

    assert pending()
    h.services.maintenance._housekeeping()
    assert pending()  # still in the way
    (root / "snapshot").unlink()
    leftover(root)
    os.utime(root / "snapshot" / "caudal.db", ns=(1, 1))  # as it was before the deletion
    h.services.maintenance._housekeeping()
    assert not pending() and not (root / "snapshot" / "caudal.db").exists()


# ---------------------------------------------------------------- the bookkeeping exemption

NOTICE = "credential_notices.6"


def _rows(*keys: str) -> list[dict[str, str]]:
    return [{"key": k, "value": "3"} for k in keys]


@pytest.mark.parametrize(
    "statement",
    [
        lambda s: s.execute(insert(m.Setting), _rows(NOTICE, "bank_check_months")),
        lambda s: s.execute(insert(m.Setting).values(_rows(NOTICE, "bank_check_months"))),
        lambda s: s.execute(
            delete(m.Setting).where(m.Setting.key.in_([NOTICE, "bank_check_months"]))
        ),
        lambda s: s.execute(
            text("UPDATE setting SET value='4' WHERE key = :a OR key = :b"),
            {"a": NOTICE, "b": "bank_check_months"},
        ),
    ],
    ids=["many-rows", "multi-values", "in", "or"],
)
def test_a_statement_that_mixes_keys_is_a_write_of_data(h: Harness, statement: Any) -> None:
    before = write_generation()
    with h.services.factory.begin() as session:
        statement(session)
    assert write_generation() > before


# ---------------------------------------------------------------- routes that change no figure


def test_signing_in_and_out_and_previewing_a_rule_leave_the_caches(h: Harness) -> None:
    _account, category, pending = _book(h)
    changed: list[bool] = []
    h.services.change_hooks.append(lambda: changed.append(True))
    post(h, f"/movements/review/{pending}/rule", {"category_id": category})
    post(h, "/logout", {}, who="viewer")
    assert changed == []


# ---------------------------------------------------------------- new keys left on


def test_accepting_new_keys_is_said_at_every_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        h = build_harness(tmp_path / "data", Mode.STANDALONE, accept_new_keys=True)
    try:
        assert "W_ACCEPT_NEW_KEYS_ON" in caplog.text
        for who, seen in (("admin", True), ("viewer", False)):
            page = h.call(who, "GET", "/", headers={"Accept": "text/html"})
            assert ('id="accept-new-keys-notice"' in page.text) is seen
    finally:
        h.services.engine.dispose()


def test_no_notice_without_the_option(h: Harness) -> None:
    page = h.call("admin", "GET", "/", headers={"Accept": "text/html"})
    assert 'id="accept-new-keys-notice"' not in page.text


# ---------------------------------------------------------------- the review assign


def test_assigning_scores_one_movement(h: Harness) -> None:
    _account, category, pending = _book(h)
    assert h.call("admin", "GET", "/movements/review").status_code == 200
    service = h.services.suggestions
    with (
        patch.object(service, "_train", wraps=service._train) as train,
        patch.object(service, "_compute", wraps=service._compute) as rescore,
    ):
        response = h.call(  # as the page sends it: no list is loaded again
            "admin", "POST", f"/movements/review/{pending}/category",
            json_body={"category_id": category}, headers={**JSON, "HX-Request": "true"},
        )  # fmt: skip
        assert response.status_code == 200
    assert (train.call_count, rescore.call_count) == (0, 0)
    assert _stored(h, pending)[2] is True


# ---------------------------------------------------------------- the full export


def test_bookkeeping_settings_stay_out_of_the_export(h: Harness) -> None:
    with h.services.factory.begin() as session:
        for key in BOOKKEEPING_SETTINGS:
            name = f"{key}1" if key.endswith(".") else key
            if session.get(m.Setting, name) is None:
                session.add(m.Setting(key=name, value='"x"'))
    with h.services.factory() as session:
        archive = zipfile.ZipFile(io.BytesIO(_build_export(session)))
    keys = [s["key"] for s in json.loads(archive.read("data.json"))["tables"]["setting"]]
    assert not [k for k in keys if k.startswith(tuple(BOOKKEEPING_SETTINGS))]
