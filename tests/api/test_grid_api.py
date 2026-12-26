"""The "File" tab over HTTP (SPEC 9; 13 row 8b criteria 6, 10, 11, 15). Invented data only."""

from __future__ import annotations

import io
import json
import logging
import zipfile
from types import SimpleNamespace
from typing import Any

import pytest

from app.db import models as m
from tests.api.conftest import Harness
from tests.imports.test_grid_service import FILE_A, cash_setup

JSON = {"Accept": "application/json"}


def _setup(h: Harness) -> tuple[int, int]:
    env: Any = SimpleNamespace(factory=h.services.factory)
    pid, account, _ = cash_setup(env)
    return pid, account


def _upload(h: Harness, pid: int, account: int, **extra: str) -> int:
    r = h.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(pid), "account_id": str(account), **extra},
        files={"file": ("a.csv", FILE_A, "text/csv")},
        headers=JSON,
    )
    assert r.status_code == 200, r.text
    assert r.json()["grid_version"] == 0 and r.json()["grid_status"] == "available"
    return int(r.json()["batch_id"])


def _ops(*cells: tuple[int, int, str], version: int = 0) -> dict[str, Any]:
    op = {"op": "set_cells", "sheet": 1, "cells": [list(c) for c in cells]}
    return {"version": version, "ops": [op]}


def _fix_all(version: int = 0) -> dict[str, Any]:
    return _ops((3, 1, "31/01/2025"), (4, 3, "-29,90"), (6, 3, "12000,00"), version=version)


def test_tab_rows_edit_and_confirm(harness: Harness, caplog: pytest.LogCaptureFixture) -> None:
    h = harness
    pid, account = _setup(h)
    batch = _upload(h, pid, account)
    base = f"/import/{batch}/grid"

    page = h.call("admin", "GET", base)
    assert page.status_code == 200 and 'class="grid-config"' in page.text
    assert 'data-tab="file" aria-current="page"' in page.text
    fragment = h.call("admin", "GET", base, headers={"HX-Request": "true"})
    assert "<html" not in fragment.text and 'x-data="importGrid"' in fragment.text

    rows = h.call("admin", "GET", base + ".json").json()
    assert set(rows) == {
        "batch_id", "version", "sheet", "sheets", "offset", "total", "rows", "counts",
        "profile_hint", "field_columns",
    }  # fmt: skip
    assert rows["field_columns"]["1"]["amount"] == [3]
    near = h.call("admin", "GET", base + ".json?around=5&limit=2").json()
    assert (near["offset"], [x["key"] for x in near["rows"]]) == (4, [5, 6])
    gone = h.call("admin", "GET", base + ".json?around=999&limit=2&offset=2").json()
    assert gone["offset"] == 2
    assert rows["sheets"] == [
        {"index": 1, "name": rows["sheets"][0]["name"], "rows": 6, "columns": 3}
    ]
    bad = rows["rows"][2]
    assert (bad["key"], bad["label"], bad["status"], bad["origin"]) == (3, "3", "error", "file")
    assert bad["issues"][0]["columns"] == [1] and bad["issues"][0]["message"] != "E_DATE"
    assert set(bad["cells"][0]) == {"t", "k", "e", "b"}
    only = h.call("admin", "GET", base + ".json?problems=1&limit=1&offset=1").json()
    assert (only["total"], only["rows"][0]["key"]) == (3, 4)
    for query in (
        "limit=201",
        "sheet=51",
        "offset=-1",
        "problems=2",
        "other=1",
        "around=0",
        "around=x",
    ):
        assert h.call("admin", "GET", f"{base}.json?{query}").status_code == 400, query

    with caplog.at_level(logging.DEBUG):
        r = h.call("admin", "POST", base + "/edits", json_body=_ops((2, 2, "SENTINEL-CELL")))
        assert r.status_code == 200, r.text
        stale = h.call("admin", "POST", base + "/edits", json_body=_fix_all(0))
        assert (stale.status_code, stale.json()["error"]) == (409, "E_GRID_STALE")
        r = h.call("admin", "POST", base + "/edits", json_body=_fix_all(1))
    body = r.json()
    assert set(body) == {
        "version", "changed", "created", "diff", "counts", "can_commit", "undo", "redo",
        "decisions_dropped",
    }  # fmt: skip
    assert body["version"] == 2 and body["can_commit"] is True
    assert [e["key"] for e in body["diff"]["fixed"]] == [3, 4, 6]
    assert set(body["diff"]["fixed"][0]) == {
        "sheet", "key", "label", "code", "field", "columns", "changed", "new_code",
        "new_field", "message",
    }  # fmt: skip
    # what undo returns is accepted back as a request
    back = h.call("admin", "POST", base + "/edits", json_body={"version": 2, "ops": body["undo"]})
    assert back.status_code == 200, back.text
    again = h.call("admin", "POST", base + "/edits", json_body={"version": 3, "ops": body["redo"]})
    assert again.status_code == 200, again.text
    assert "SENTINEL" not in caplog.text

    old = h.call("admin", "POST", f"/import/{batch}/confirm", json_body={"grid_version": 2})
    assert (old.status_code, old.json()["error"]) == (409, "E_GRID_STALE")
    none = h.call("admin", "POST", f"/import/{batch}/confirm", json_body={})
    assert none.status_code == 409
    done = h.call("admin", "POST", f"/import/{batch}/confirm", json_body={"grid_version": 4})
    assert done.status_code == 200, done.text

    listing = h.call("admin", "GET", "/import", headers=JSON).json()
    counts = listing["batches"][0]["edit_counts"]
    assert (counts["edited"], counts["requests"]) == (4, 4)
    result = h.call("admin", "GET", f"/import/{batch}")
    assert result.status_code == 200
    moves = h.call("admin", "GET", "/movements", headers=JSON).json()["items"]
    assert sorted(x["edited_row"] for x in moves) == [False, True, True, True, True]
    assert _reason(h, batch) == "E_GRID_CLOSED"
    for path in (base + ".json", base + "/edits"):
        method = "GET" if path.endswith("json") else "POST"
        refused = h.call("admin", method, path, json_body=None if method == "GET" else _fix_all(4))
        assert (refused.status_code, refused.json()["error"]) == (409, "E_GRID_NOT_EDITABLE")
    for method, path in (("GET", "/import/999999/grid"), ("GET", "/import/999999/grid.json")):
        assert h.call("admin", method, path).status_code == 404
    missing = h.call("admin", "POST", "/import/999999/grid/edits", json_body=_fix_all())
    assert missing.status_code == 404

    with h.services.factory() as s:
        audit = " ".join(str(x.detail) for x in s.query(m.AuditLog))
    assert "SENTINEL" not in audit


def test_refused_requests_never_echo_the_input(harness: Harness) -> None:
    h = harness
    pid, account = _setup(h)
    batch = _upload(h, pid, account)
    path = f"/import/{batch}/grid/edits"
    secret = "SENTINEL-77"

    def refused(body: Any, status: int = 400) -> dict[str, Any]:
        r = h.call("admin", "POST", path, json_body=body)
        assert r.status_code == status, r.text
        assert secret not in r.text
        return dict(r.json())

    assert refused({**_fix_all(), secret: 1})["error"] == "E_BODY_INVALID"
    assert refused({"version": secret, "ops": []})["error"] == "E_BODY_INVALID"
    assert refused({"version": 0, "ops": [{"op": secret, "sheet": 1}]})["error"] == "E_BODY_INVALID"
    long = refused(_ops((2, 1, secret + "x" * 500)))
    assert (long["error"], long["detail"], long["op_index"]) == ("E_GRID_LIMIT", "cell", 0)
    assert refused(_ops((2, 1, secret + "\x00")))["error"] == "E_GRID_CELL_CHARS"
    assert refused(_ops((99, 1, secret)))["error"] == "E_GRID_ROW_INVALID"
    for headers, data in (
        ({"Content-Type": "text/plain"}, secret),
        ({"Content-Type": "application/x-www-form-urlencoded"}, "version=0&ops=" + secret),
    ):
        r = h.call("admin", "POST", path, data=data, headers=headers)
        assert (r.status_code, r.json()["error"]) == (400, "E_BODY_INVALID"), r.text
        assert secret not in r.text
    big = json.dumps({"version": 0, "ops": [], "pad": "x" * (4 * 2**20)})
    r = h.call("admin", "POST", path, data=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    assert r.json() == {"error": "E_GRID_LIMIT", "detail": "body"}
    # a body over the general 2 MiB limit but under 4 MiB reaches the route
    fits = json.dumps({"version": 0, "ops": [], "pad": "x" * (3 * 2**20)})
    r = h.call("admin", "POST", path, data=fits, headers={"Content-Type": "application/json"})
    assert r.status_code == 400
    assert h.call("admin", "GET", f"/import/{batch}/grid.json").json()["version"] == 0


def test_levels_and_csrf(harness: Harness) -> None:
    h = harness
    pid, account = _setup(h)
    batch = _upload(h, pid, account)
    base = f"/import/{batch}/grid"
    for who in ("viewer", "guest"):
        for method, path, body in (
            ("GET", base, None),
            ("GET", base + ".json", None),
            ("POST", base + "/edits", _fix_all()),
        ):
            r = h.call(who, method, path, json_body=body)
            assert (r.status_code, r.json()["error"]) == (403, "E_FORBIDDEN"), (who, path)
    r = h.call("admin", "POST", base + "/edits", json_body=_fix_all(), csrf=False)
    assert r.status_code == 403
    trial = _upload(h, pid, account, trial="true")
    r = h.call("admin", "POST", f"/import/{trial}/grid/edits", json_body=_fix_all())
    assert (r.status_code, r.json()["error"]) == (409, "E_GRID_NOT_EDITABLE")


def test_export_and_wipe(ingress: Harness) -> None:
    h = ingress
    pid, account = _setup(h)
    batch = _upload(h, pid, account)
    h.call("admin", "POST", f"/import/{batch}/grid/edits", json_body=_fix_all())
    r = h.call("admin", "POST", f"/import/{batch}/confirm", json_body={"grid_version": 1})
    assert r.status_code == 200, r.text
    _upload(h, pid, account)  # a preview with its grid
    export = h.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert export.status_code == 200, export.text
    archive = zipfile.ZipFile(io.BytesIO(export.content))
    names = archive.namelist()
    assert "import_edit_tombstone.csv" in names
    assert not any("import_grid_row" in name for name in names)
    wiped = h.call("admin", "POST", "/settings/wipe", json_body={"confirmation": "confirmar"})
    assert wiped.status_code == 200, wiped.text
    with h.services.factory() as s:
        assert s.query(m.ImportGridRow).count() == 0
        assert s.query(m.ImportEditTombstone).count() == 0


def test_cell_texts_are_not_in_the_full_export(ingress: Harness) -> None:
    h = ingress
    pid, account = _setup(h)
    note = (
        b"fecha;concepto;importe;nota\n03/01/2025;Uno;-4,50;SENTINEL-FILE\n04/01/2025;Dos;-1,00;x\n"
    )

    def upload() -> int:
        r = h.call(
            "admin",
            "POST",
            "/import/upload",
            data={"profile_id": str(pid), "account_id": str(account)},
            files={"file": ("a.csv", note, "text/csv")},
            headers=JSON,
        )
        assert r.status_code == 200, r.text
        return int(r.json()["batch_id"])

    def edit(batch: int) -> None:
        ops = [
            {"op": "set_cells", "sheet": 1, "cells": [[2, 4, "SENTINEL-CELL"]]},
            {"op": "paste", "sheet": 1, "row": 3, "col": 4, "text": "SENTINEL-PASTE"},
            {"op": "replace", "sheet": 1, "col": 4, "find": "CELL", "replace": "SENTINEL-REPL"},
        ]
        r = h.call(
            "admin", "POST", f"/import/{batch}/grid/edits", json_body={"version": 0, "ops": ops}
        )
        assert r.status_code == 200, r.text

    done = upload()
    edit(done)
    r = h.call("admin", "POST", f"/import/{done}/confirm", json_body={"grid_version": 1})
    assert r.status_code == 200, r.text
    edit(upload())  # a second one stays in preview, with its grid
    export = h.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert export.status_code == 200, export.text
    archive = zipfile.ZipFile(io.BytesIO(export.content))
    for name in archive.namelist():
        assert b"SENTINEL" not in archive.read(name), name


def _reason(h: Harness, batch: int) -> str:
    r = h.call("admin", "GET", f"/import/{batch}/grid", headers=JSON)
    assert r.status_code == 200, r.text
    return str(r.json()["grid"]["reason"])


def test_the_tab_says_why_and_the_data_routes_refuse(ingress: Harness) -> None:
    h = ingress
    pid, account = _setup(h)
    legacy, trial, big = (
        _upload(h, pid, account),
        _upload(h, pid, account, trial="true"),
        _upload(h, pid, account),
    )
    with h.services.factory.begin() as s:
        for batch_id, status in ((legacy, "none"), (big, "unavailable")):
            row = s.get(m.ImportBatch, batch_id)
            assert row is not None
            row.grid_status = status
        other = m.ImportBatch(
            source=m.BatchSource.PORTFOLIO_PERFORMANCE, kind=m.BatchKind.PORTFOLIO,
            file_sha256="0" * 64, file_name="x.xml", file_size=1,
            status=m.BatchStatus.PREVIEW, counts="{}", created_by="test",
        )  # fmt: skip
        s.add(other)
        s.flush()
        portfolio = other.id
    wanted = {
        legacy: "E_GRID_LEGACY",
        trial: "E_GRID_TRIAL",
        portfolio: "E_GRID_SOURCE",
        big: "W_GRID_UNAVAILABLE",
    }
    for batch, reason in wanted.items():
        assert _reason(h, batch) == reason
        for method, path, body in (("GET", "grid.json", None), ("POST", "grid/edits", _fix_all())):
            r = h.call("admin", method, f"/import/{batch}/{path}", json_body=body)
            assert (r.status_code, r.json()["error"]) == (409, "E_GRID_NOT_EDITABLE"), reason
