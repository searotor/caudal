"""The total deletion over a whole household: every relation between its rows (ASVS 8.3.2)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.api.routes.settings_routes import _WIPE_ONLY, _WIPE_ORDER
from app.auth.modes import Mode
from app.backup.service import BackupError
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import build_harness
from tests.backup import support as sup
from tests.golden import households


def test_the_total_deletion_leaves_nothing_of_a_whole_household(tmp_path: Path) -> None:
    document, today = households.small_document(tmp_path / "demo")
    households.write_database(document, tmp_path / "small.db", today)
    (tmp_path / "data").mkdir()
    h = build_harness(
        tmp_path / "data",
        Mode.INGRESS,
        db_source=tmp_path / "small.db",
        app_options={"today": lambda: today},
    )
    with h.services.factory() as s:
        # an account that settles in another one: neither can be deleted before the other
        assert s.scalar(select(func.count()).where(m.Account.settlement_account_id.is_not(None)))
    sup.make_copy(h)

    with h.services.backups.reserved():  # as while a copy is being made
        busy = sup.post(h, "/settings/wipe", dict(sup.CONFIRM))
        assert (busy.status_code, busy.json()["error"]) == (409, "E_BACKUP_BUSY")
    assert h.call("admin", "GET", "/backup/download").status_code == 200  # nothing was deleted

    done = sup.post(h, "/settings/wipe", dict(sup.CONFIRM))
    assert done.status_code == 200, done.text
    with h.services.factory() as s:
        for model in _WIPE_ORDER:
            rows = select(func.count()).select_from(model)
            if model in _WIPE_ONLY:
                rows = rows.where(_WIPE_ONLY[model])
            assert s.scalar(rows) == 0, model.__tablename__
    assert h.call("admin", "GET", "/backup/download").status_code == 404
    h.services.engine.dispose()


def test_the_losses_of_a_holder_are_not_left_to_the_next_one(tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "data", Mode.INGRESS)
    first = sup.post(h, "/holders", {"display_name": "Invented Person"}).json()["id"]
    year = h.services.today().year - 1
    loss = {"holder_id": first, "year": year, "amount": "4321"}
    r = sup.post(h, "/settings", {"prior_losses": [loss], "tax_estimate_pct": "19"})
    assert r.status_code == 200, r.text
    assert sup.post(h, "/settings/wipe", dict(sup.CONFIRM)).status_code == 200
    with h.services.factory() as s:
        left = set(s.scalars(select(m.Setting.key)))
    assert "prior_losses" not in left
    assert "tax_estimate_pct" in left  # the other settings stay
    h.services.engine.dispose()


def test_a_copy_that_was_not_downloaded_outlives_a_deletion_that_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = sup.installation(tmp_path / "data", Mode.INGRESS, data=True)
    sup.make_copy(h)

    def fails(*_a: object, **_k: object) -> None:
        raise BackupError("E_BACKUP_SPACE")

    monkeypatch.setattr("app.api.routes.settings_routes.write_audit", fails)
    assert sup.post(h, "/settings/wipe", dict(sup.CONFIRM)).status_code >= 400
    monkeypatch.undo()
    assert h.call("admin", "GET", "/backup/download").status_code == 200
    h.services.engine.dispose()


@pytest.mark.parametrize("copies_left", [False, True])
def test_nothing_begins_while_the_data_is_being_deleted(
    copies_left: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = sup.installation(tmp_path / "data", Mode.STANDALONE, data=True)
    sup.make_copy(h)
    backups, me = h.services.backups, Actor("user", "1", Role.ADMIN)
    refused: list[str] = []
    changed: list[int] = []

    def meanwhile(_db: Path) -> list[str]:  # the data is deleted, and its copies are not yet
        for begin in (
            lambda: backups.create(me, sup.COPY_PASSWORD, sup.COPY_PASSWORD, provider_keys=False),
            lambda: backups.start(me, 100),
            lambda: backups.receive(me, "0" * 32, 0, b"x"),
        ):
            with pytest.raises(BackupError) as error:
                begin()
            refused.append(error.value.code)
        return ["pre-migration"] if copies_left else []

    monkeypatch.setattr("app.api.routes.settings_routes.remove_copies", meanwhile)
    monkeypatch.setattr(h.services, "data_changed", lambda: changed.append(1))
    done = sup.post(h, "/settings/wipe", dict(sup.CONFIRM))
    assert refused == ["E_BACKUP_BUSY"] * 3
    if copies_left:
        assert (done.status_code, done.json()["error"]) == (409, "E_WIPE_COPIES")
    else:
        assert done.status_code == 200, done.text
    assert changed  # what was calculated is not shown any more, whatever the answer
    assert h.call("admin", "GET", "/backup/download").status_code == 404
    assert sup.post(h, "/backup/restore/start", {"size": 100}).status_code == 201
    h.services.engine.dispose()
