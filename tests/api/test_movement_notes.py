"""Notes and the extraordinary mark of a movement (SPEC 16.2.5 and 16.2.6). Invented data."""

from __future__ import annotations

import csv
import io
import logging
from typing import Any

import pytest
from sqlalchemy import select

from app.api.errors import FORBIDDEN_BODY
from app.core.types import MovementType
from app.db import models as m
from app.logging import JsonFormatter
from app.mqtt.snapshot import build_snapshot

from .conftest import Harness
from .test_category_edits import _code
from .test_category_suggestions import _book, _listed, post

JSON = {"Accept": "application/json"}
NOTE = "ZQX-nota-inventada"


def _audit(h: Harness, movement: int) -> list[str]:
    with h.services.factory() as s:
        rows = s.scalars(
            select(m.AuditLog)
            .where(m.AuditLog.object_id == movement, m.AuditLog.object_type == "movement")
            .order_by(m.AuditLog.id)
        ).all()
        return [f"{r.action} {r.detail}" for r in rows]


# --------------------------------------------------------------------------- notes


def test_write_change_and_remove_a_note(harness: Harness) -> None:
    h = harness
    _account, _category, pending = _book(h)
    path = f"/movements/{pending}/note"
    for who in ("guest", "viewer"):
        assert post(h, who, path, {"note": NOTE}).content == FORBIDDEN_BODY
    assert post(h, "admin", path, {"note": NOTE}, csrf=False).status_code == 403
    assert _listed(h, "viewer", pending)["note"] is None

    r = post(h, "admin", path, {"note": f"  {NOTE}\r\nsegunda línea "})
    assert (r.status_code, r.json()) == (200, {"ok": True, "note": True})
    assert _listed(h, "viewer", pending)["note"] == f"{NOTE}\nsegunda línea"
    form = h.call("admin", "POST", path, data={"note": "x" * 500})
    assert form.status_code == 200
    for blank in ("", "   ", None):
        assert post(h, "admin", path, {"note": NOTE}).status_code == 200
        assert post(h, "admin", path, {"note": blank}).json()["note"] is False
        assert _listed(h, "admin", pending)["note"] is None

    assert post(h, "admin", path, {"note": "x" * 501}).status_code == 400
    assert post(h, "admin", path, {"note": "a\u202eb"}).status_code == 400
    assert _code(post(h, "admin", path, {"note": "x", "id": 1})) == (400, "E_VALIDATION")
    assert _code(post(h, "admin", "/movements/99999/note", {"note": "x"})) == (404, "E_NOT_FOUND")


@pytest.mark.parametrize("origin", ["profile", "reconciliation"])
def test_an_imported_or_locked_movement_takes_a_note(ingress: Harness, origin: str) -> None:
    h = ingress
    _account, _category, pending = _book(h)
    with h.services.factory.begin() as s:
        row = s.get_one(m.Movement, pending)
        row.origin = m.MovementOrigin(origin)
        row.type = MovementType.ADJUSTMENT
        row.dedupe_key = "a" * 64
    assert post(h, "admin", f"/movements/{pending}/note", {"note": NOTE}).status_code == 200
    with h.services.factory() as s:
        row = s.get_one(m.Movement, pending)
        assert (row.note, row.dedupe_key) == (NOTE, "a" * 64)  # not in what finds duplicates


def test_editing_the_movement_keeps_the_note_and_the_mark(ingress: Harness) -> None:
    h = ingress
    account, _category, pending = _book(h)
    post(h, "admin", f"/movements/{pending}/note", {"note": NOTE})
    post(h, "admin", "/movements/extraordinary", {"ids": [pending], "value": "yes"})
    body = {"account_id": account, "type": "withdrawal", "trade_date": "2025-03-09",
            "amount": "-21.00", "description": "Otro texto"}  # fmt: skip
    assert post(h, "admin", f"/movements/{pending}", body).status_code == 200
    shown = _listed(h, "admin", pending)
    assert (shown["note"], shown["extraordinary"]) == (NOTE, "yes")
    # the form does not accept them: each has its own route
    assert post(h, "admin", f"/movements/{pending}", {**body, "note": "x"}).status_code == 400


def test_the_note_is_searched_and_exported_without_formulas(harness: Harness) -> None:
    h = harness
    _account, _category, pending = _book(h)
    post(h, "admin", f"/movements/{pending}/note", {"note": "=SUMA(1) canción"})
    r = h.call("viewer", "GET", "/movements?search=CANCION", headers=JSON)
    assert [i["id"] for i in r.json()["items"]] == [pending]
    text = h.call("viewer", "GET", "/movements/export?format=csv").content.decode("utf-8-sig")
    dialect = csv.Sniffer().sniff(text.splitlines()[0], ";,")
    rows = list(csv.reader(io.StringIO(text), dialect))
    notes = [row[len(rows[0]) - 1] for row in rows[1:]]
    assert "'=SUMA(1) canción" in notes and "=SUMA(1) canción" not in notes


def test_a_note_never_leaves_the_list(harness: Harness, caplog: pytest.LogCaptureFixture) -> None:
    """Criterion 2.f: logs, audit, guest view, MQTT and suggestions."""
    h = harness
    _account, _category, pending = _book(h)
    before = _listed(h, "admin", pending)["suggestion"]
    with caplog.at_level(logging.DEBUG):
        post(h, "admin", f"/movements/{pending}/note", {"note": NOTE})
        post(h, "admin", f"/movements/{pending}/note", {"note": f"{NOTE} {'x' * 500}"})
        post(h, "admin", f"/movements/{pending}/note", {"note": NOTE, "x": NOTE})
        assert _listed(h, "admin", pending)["note"] == NOTE
        for path in ("/", "/movements", f"/movements/{pending}", "/movements/export"):
            assert NOTE not in h.call("guest", "GET", path).text
        snapshot = build_snapshot(h.services.factory, today=h.services.today)
    lines = [JsonFormatter().format(r) + r.getMessage() + str(r.__dict__) for r in caplog.records]
    assert any("movement.note" in line for line in lines)
    assert not any(NOTE in line for line in lines)
    assert NOTE not in repr(snapshot)
    assert _audit(h, pending)[-1] == 'movement.update {"cols":["note"]}'
    with h.services.factory() as s:
        audit = [f"{r.action} {r.detail}" for r in s.scalars(select(m.AuditLog))]
    assert not any(NOTE in line for line in audit)
    assert _listed(h, "admin", pending)["suggestion"] == before


def test_reverting_an_import_says_how_many_notes_go(ingress: Harness) -> None:
    h = ingress
    _account, _category, pending = _book(h)
    with h.services.factory.begin() as s:
        batch = m.ImportBatch(
            source=m.BatchSource.PROFILE, kind=m.BatchKind.TRANSACTIONS, file_sha256="0" * 64,
            file_name="x.csv", file_size=1, status=m.BatchStatus.COMMITTED, counts="{}",
            created_by="test", committed_at="2025-04-09T10:00:00.000Z",
        )  # fmt: skip
        s.add(batch)
        s.flush()
        s.get_one(m.Movement, pending).import_batch_id = batch.id
        batch_id = batch.id

    def shown() -> tuple[int, int]:
        page = h.call("admin", "GET", f"/import/{batch_id}", headers=JSON).json()
        listed = h.call("admin", "GET", "/import", headers=JSON).json()["batches"]
        return page["notes"], next(b["notes"] for b in listed if b["id"] == batch_id)

    assert shown() == (0, 0)
    post(h, "admin", f"/movements/{pending}/note", {"note": NOTE})
    assert shown() == (1, 1)


# --------------------------------------------------------------------------- extraordinary


def test_mark_one_or_several(harness: Harness) -> None:
    h = harness
    _account, _category, pending = _book(h)
    path = "/movements/extraordinary"
    with h.services.factory() as s:
        ids = list(s.scalars(select(m.Movement.id).order_by(m.Movement.id)))
    for who in ("guest", "viewer"):
        assert post(h, who, path, {"ids": ids, "value": "yes"}).content == FORBIDDEN_BODY
    assert post(h, "admin", path, {"ids": ids, "value": "yes"}, csrf=False).status_code == 403

    def marks() -> set[Any]:
        return {_listed(h, "viewer", i)["extraordinary"] for i in ids}

    assert marks() == {None}
    for value, stored in (("yes", "yes"), ("no", "no"), ("", None), ("yes", "yes"), (None, None)):
        r = post(h, "admin", path, {"ids": ids, "value": value})
        assert (r.status_code, r.json()) == (200, {"ok": True, "changed": len(ids)})
        assert marks() == {stored}
    # the same as a form, with one box or several
    for some in ([pending], ids):
        r = h.call("admin", "POST", path, data={"ids": some, "value": "yes"})
        assert (r.status_code, r.json()) == (200, {"ok": True, "changed": len(some)})
    r = h.call("admin", "POST", path, data={"ids": ids, "value": ""})
    assert r.status_code == 200 and marks() == {None}
    assert _audit(h, pending)[-1] == 'movement.update {"cols":["extraordinary"]}'

    for bad in ({"ids": []}, {"ids": [0]}, {"ids": ids, "value": "maybe"}, {"value": "yes"},
                {"ids": ids, "x": 1}, {"ids": list(range(1, 502))}):  # fmt: skip
        assert post(h, "admin", path, bad).status_code == 400, bad
    # all or nothing
    r = post(h, "admin", path, {"ids": [pending, 99999], "value": "yes"})
    assert _code(r) == (404, "E_NOT_FOUND")
    assert marks() == {None}
