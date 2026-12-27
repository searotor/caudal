"""The editable grid against the database: the hand examples of SPEC 6.7.8 and criteria 7-9,
11-14 of row 8b. Every file here is invented."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db import models as m
from app.imports.grid import GridEditRequest, GridLimits, tombstone_fp
from app.imports.grid_service import GridService
from app.imports.sandbox import ReaderSandbox
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions, SourceRef
from tests.imports.builders import STYLES_DATE, c, inline, make_xlsx, row, sheet_xml
from tests.imports.service_support import (
    ADMIN,
    TODAY,
    VIEWER,
    Env,
    InlineSandbox,
    add_profile,
    count,
    make_env,
    seed,
)
from tests.imports.test_service import OPS_FILE, OPS_PROFILE

CASH = """\
schema: 1
name: Invented cash statement
kind: cash
match:
  headers: ["fecha", "concepto", "importe"]
file: {type: csv, encoding: utf-8, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns:
  date: "fecha"
  description: "concepto"
  amount: "importe"
formats: {date: ["%d/%m/%Y"], decimal: ",", thousands: none}
amount: {mode: signed}
types: {source: description, otherwise: by_sign}
"""

HEAD = "fecha;concepto;importe\n"
FILE_A = (
    HEAD
    + "03/01/2025;Panadería Ejemplo;-4,50\n"
    + "32/01/2025;Nómina Ejemplo;1500,00\n"
    + "05/01/2025;Gimnasio Ejemplo;-29,9O\n"
    + "07/01/2025;Luz Ejemplo;-61,20\n"
    + "10/01/2025;Transferencia Ejemplo;12.000,00\n"
).encode()
TWIN = "04/02/2025;Café Ejemplo;-2,00\n"


def service(env: Env, sandbox: Any = None, **kwargs: Any) -> GridService:
    return GridService(
        env.factory,
        sandbox or InlineSandbox(env.tmp_dir),
        importer=env.importer,
        today=lambda: TODAY,
        **kwargs,
    )


def edits(version: int, *ops: dict[str, Any]) -> GridEditRequest:
    return GridEditRequest.model_validate({"version": version, "ops": list(ops)})


def cells(*entries: tuple[Any, int, str | None], sheet: int = 1) -> dict[str, Any]:
    return {"op": "set_cells", "sheet": sheet, "cells": [list(e) for e in entries]}


def delete(*rows: int) -> dict[str, Any]:
    return {"op": "delete_rows", "sheet": 1, "rows": list(rows)}


def cash_setup(env: Env) -> tuple[int, int, int]:
    ids = seed(env)
    with env.factory.begin() as s:
        first = s.get(m.Account, ids["cash"])
        assert first is not None
        other = m.Account(
            institution_id=first.institution_id, name="Other", type=m.AccountType.CURRENT,
            currency="EUR", cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        s.add(other)
        s.flush()
        other_id = other.id
    return add_profile(env, CASH), ids["cash"], other_id


def preview(env: Env, data: bytes, pid: int, account: int, **kw: Any) -> Any:
    return env.importer.preview(data, pid, ImportTarget(account_id=account), ADMIN, **kw)


def snapshot(env: Env, batch_id: int) -> tuple[Any, ...]:
    with env.factory() as s:
        batch = s.get(m.ImportBatch, batch_id)
        assert batch is not None
        g, r = m.ImportGridRow, m.ImportRow
        grid = s.execute(
            select(g.sheet_index, g.row_key, g.position, g.deleted, g.cells)
            .where(g.batch_id == batch_id)
            .order_by(g.sheet_index, g.row_key)
        ).all()
        rows = s.execute(
            select(r.sheet_index, r.row_number, r.status, r.payload)
            .where(r.batch_id == batch_id)
            .order_by(r.sheet_index, r.row_number)
        ).all()
        return batch.grid_version, batch.state, batch.status, tuple(grid), tuple(rows)


def _seen(row: Any) -> tuple[Any, ...]:
    errors = [(i[0], i[1]) for i in row.issues if i[2] == "error"]
    return row.row_key, [c.text for c in row.cells], row.status, errors


def rows_of(entries: Any) -> list[tuple[int | None, str, str | None]]:
    return [(e.row_key, e.code, e.field) for e in entries]


def test_example_a_b(env: Env) -> None:
    pid, account, other = cash_setup(env)
    grid = service(env)
    pv = preview(env, FILE_A, pid, account)
    assert pv.counts["error"] == 3 and pv.grid_status == "available" and pv.grid_version == 0
    assert env.leftovers() == []
    original_page = grid.page(pv.batch_id, ADMIN)

    one = grid.edit(
        pv.batch_id,
        edits(
            0,
            cells((3, 1, "31/01/2025"), (4, 3, "-29,90"), (5, 1, "07/13/2025")),
            {"op": "insert_rows", "sheet": 1, "after": 5, "count": 1},
            cells(("+1", 1, "09/01/2025"), ("+1", 2, "Ajuste")),
        ),
        ADMIN,
    )
    assert (one.version, list(one.created), one.can_commit) == (1, [(1, 7)], False)
    assert rows_of(one.diff.fixed) == [(3, "E_DATE", "date"), (4, "E_NUMBER", "amount")]
    assert rows_of(one.diff.persisting) == [(6, "E_NUMBER", "amount")]
    assert rows_of(one.diff.new) == [(5, "E_DATE", "date"), (7, "E_REQUIRED", "amount")]
    assert one.diff.new[1].label == "+1" and one.diff.new[1].columns == (3,)
    assert rows_of(one.diff.removed) == []
    assert [o.model_dump(exclude_none=False) for o in one.undo] == [
        {"sheet": 1, "op": "delete_rows", "rows": [7]},
        {"sheet": 1, "op": "set_cells", "cells": [(5, 1, None), (4, 3, None), (3, 1, None)]},
    ]
    assert [o.model_dump() for o in one.redo] == [
        {"sheet": 1, "op": "restore_rows", "rows": [7]},
        {
            "sheet": 1,
            "op": "set_cells",
            "cells": [
                (3, 1, "31/01/2025"),
                (4, 3, "-29,90"),
                (5, 1, "07/13/2025"),
                (7, 1, "09/01/2025"),
                (7, 2, "Ajuste"),
            ],
        },
    ]
    with env.factory() as s:
        row = s.get(m.ImportGridRow, (pv.batch_id, 1, 7))
        assert row is not None and row.position == 5632 and row.origin == "inserted"
    after_one = grid.page(pv.batch_id, ADMIN)
    assert [r.label for r in after_one.rows] == ["1", "2", "3", "4", "5", "+1", "6"]
    assert after_one.counts == {
        "errors": 3,
        "warnings": 0,
        "edited": 3,
        "inserted": 1,
        "deleted": 0,
    }

    # undo restores the grid and the errors of version 0; redo gives version 1 back
    undone = grid.edit(pv.batch_id, GridEditRequest(version=1, ops=list(one.undo)), ADMIN)
    page = grid.page(pv.batch_id, ADMIN)
    assert [_seen(r) for r in page.rows] == [_seen(r) for r in original_page.rows]
    grid.edit(pv.batch_id, GridEditRequest(version=undone.version, ops=list(one.redo)), ADMIN)

    two = grid.edit(pv.batch_id, edits(3, cells((5, 1, None)), delete(7)), ADMIN)
    assert rows_of(two.diff.fixed) == [(5, "E_DATE", "date")]
    assert rows_of(two.diff.persisting) == [(6, "E_NUMBER", "amount")]
    assert rows_of(two.diff.removed) == [(7, "E_REQUIRED", "amount")]
    assert not two.diff.new and not two.can_commit
    three = grid.edit(pv.batch_id, edits(4, cells((6, 3, "12000,00"))), ADMIN)
    assert rows_of(three.diff.fixed) == [(6, "E_NUMBER", "amount")] and three.can_commit
    assert not three.diff.persisting and not three.diff.new and not three.diff.removed

    with pytest.raises(ImportError_, match="E_GRID_STALE"):
        env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=4)
    with pytest.raises(ImportError_, match="E_GRID_STALE"):
        env.importer.commit(pv.batch_id, ADMIN)
    result = env.importer.commit(
        pv.batch_id, ADMIN, expected_sha256=pv.file_sha256, expected_grid_version=5
    )
    assert result.movements == 5
    with env.factory() as s:
        moves = list(s.scalars(select(m.Movement).order_by(m.Movement.trade_date)))
        assert [(x.description, x.edited_row) for x in moves] == [
            ("Panadería Ejemplo", False),
            ("Gimnasio Ejemplo", True),
            ("Luz Ejemplo", False),
            ("Transferencia Ejemplo", True),
            ("Nómina Ejemplo", True),
        ]
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.edit_counts is not None
        stored = batch.edit_counts
        assert batch.file_sha256 == pv.file_sha256
    # The five requests of this test: the three of the example plus the undo and redo.
    assert stored == (
        '{"edited":3,"inserted":0,"deleted":0,"requests":5,"tombstones":3,'
        '"fixed":{"E_DATE:date":1,"E_NUMBER:amount":2}}'
    )
    assert count(env, m.ImportEditTombstone) == 3
    assert count(env, m.ImportGridRow) == 0 and count(env, m.ImportRow) == 0

    # B: the original again
    again = preview(env, FILE_A, pid, account)
    assert again.counts["ok"] == 0 and again.counts["duplicate"] == 5
    assert again.counts["error"] == 0 and again.needs_dedupe_ack
    assert sorted(w.ref.row for w in again.issues if w.code == "W_ROW_EDITED_EARLIER") == [3, 4, 6]
    elsewhere = preview(env, FILE_A, pid, other)
    assert elsewhere.counts["error"] == 3

    env.importer.rollback(pv.batch_id, ADMIN)
    assert count(env, m.ImportEditTombstone) == 0
    fresh = preview(env, FILE_A, pid, account)
    assert fresh.counts["ok"] == 2 and fresh.counts["error"] == 3


def test_example_c_identical_rows(env: Env) -> None:
    pid, account, _other = cash_setup(env)
    data = (HEAD + TWIN + TWIN).encode()
    pv = preview(env, data, pid, account)
    service(env).edit(pv.batch_id, edits(0, delete(2)), ADMIN)
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1).movements == 1
    with env.factory() as s:
        assert [t.reason for t in s.scalars(select(m.ImportEditTombstone))] == ["deleted"]
    again = preview(env, data, pid, account)
    assert again.counts["ok"] == 0 and again.counts["duplicate"] == 2
    again = env.importer.resolve(again.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    assert env.importer.commit(again.batch_id, ADMIN).movements == 0


XLSX = """\
schema: 1
name: Invented native statement
kind: cash
match:
  headers: ["fecha", "concepto", "importe"]
file: {type: xlsx}
table: {header: {row: 1}, order: ascending}
columns:
  date: "fecha"
  description: "concepto"
  amount: "importe"
formats: {decimal: ",", thousands: none}
amount: {mode: signed}
types: {source: description, otherwise: by_sign}
"""


def test_example_d_native_types(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, XLSX)
    body = row(1, inline("A1", "fecha"), inline("B1", "concepto"), inline("C1", "importe"))
    for number, (day, amount) in enumerate(
        [(3, "-1.5"), (4, "-1.5"), (5, "-1.5"), (7, "-61.2")], start=2
    ):
        serial = (date(2025, 1, day) - date(1899, 12, 30)).days
        body += row(
            number,
            c(f"A{number}", str(serial), s=1),
            inline(f"B{number}", "Ejemplo"),
            c(f"C{number}", amount),
        )
    data = make_xlsx([("Hoja", sheet_xml(body))], styles=STYLES_DATE)
    pv = preview(env, data, pid, ids["cash"])
    grid = service(env)
    version = 0

    def stored(row: int, col: int, *ops: dict[str, Any]) -> Any:
        nonlocal version
        version = grid.edit(pv.batch_id, edits(version, *ops), ADMIN).version
        with env.factory() as s:
            found = s.get(m.ImportGridRow, (pv.batch_id, 1, row))
            assert found is not None and found.cells is not None
            import json

            return json.loads(found.cells)[col - 1]

    assert stored(5, 3, cells((5, 3, "-61.20"))) == ["n", "-61.20"]
    assert stored(5, 3, cells((5, 3, "-61,20"))) == "-61,20"
    assert stored(5, 1, cells((5, 1, "2025-01-08"))) == ["d", "2025-01-08"]
    assert stored(5, 1, cells((5, 1, "08/01/2025"))) == "08/01/2025"
    assert grid.page(pv.batch_id, ADMIN).rows[4].issues[0][:2] == ("E_DATE", "date")
    assert stored(5, 1, cells((5, 1, "2025-01-07"))) == ["d", "2025-01-07"]
    insert = {"op": "insert_rows", "sheet": 1, "after": 5, "count": 1}
    assert stored(6, 1, insert, cells(("+1", 1, "2025-01-09"))) == ["d", "2025-01-09"]
    assert stored(6, 2, cells((6, 2, "2025-01-09"))) == "2025-01-09"


# --------------------------------------------------------------------------- guards


def test_who_may_edit_what(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    grid = service(env)
    pv = preview(env, FILE_A, pid, account)
    op = edits(0, cells((3, 1, "31/01/2025")))
    with pytest.raises(PermissionError):
        grid.edit(pv.batch_id, op, VIEWER)
    with pytest.raises(PermissionError):
        grid.page(pv.batch_id, VIEWER)
    with pytest.raises(ImportError_, match="E_BATCH_NOT_FOUND"):
        grid.edit(999, op, ADMIN)
    trial = preview(env, FILE_A, pid, account, trial=True)
    with pytest.raises(ImportError_, match="E_GRID_NOT_EDITABLE"):
        grid.edit(trial.batch_id, op, ADMIN)
    assert grid.info(trial.batch_id, ADMIN).reason == "trial"
    env.importer.discard(pv.batch_id, ADMIN)
    with pytest.raises(ImportError_, match="E_GRID_NOT_EDITABLE"):
        grid.edit(pv.batch_id, op, ADMIN)
    with env.factory() as s:
        left = s.scalars(
            select(m.ImportGridRow.batch_id).where(m.ImportGridRow.batch_id == pv.batch_id)
        ).all()
    assert not left


def test_stale_busy_and_killed_child_change_nothing(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    inside, release = threading.Event(), threading.Event()

    class Slow(InlineSandbox):
        def run_grid(self, job: Any, limits: Any) -> Any:
            inside.set()
            assert release.wait(10)
            return super().run_grid(job, limits)

    grid = service(env, Slow(env.tmp_dir))
    op = edits(0, cells((3, 1, "31/01/2025")))
    done: list[Any] = []
    worker = threading.Thread(target=lambda: done.append(grid.edit(pv.batch_id, op, ADMIN)))
    worker.start()
    assert inside.wait(10)
    # no write transaction is open while the child works
    with env.factory.begin() as s:
        s.add(m.Institution(name="While the child works"))
    with pytest.raises(ImportError_, match="E_GRID_BUSY"):
        grid.edit(pv.batch_id, op, ADMIN)
    release.set()
    worker.join(10)
    assert done[0].version == 1
    before = snapshot(env, pv.batch_id)
    with pytest.raises(ImportError_, match="E_GRID_STALE"):
        service(env).edit(pv.batch_id, op, ADMIN)
    assert snapshot(env, pv.batch_id) == before
    with env.factory() as s:
        denied = s.scalars(
            select(m.AuditLog.detail).where(
                m.AuditLog.action == "import.grid_edit",
                m.AuditLog.outcome == m.AuditOutcome.DENIED,
            )
        ).all()
    assert sorted(denied) == ['{"code":"e_grid_busy"}', '{"code":"e_grid_stale"}']

    real = ReaderSandbox(env.tmp_dir)
    real._grid_hook = _die
    with pytest.raises(ImportError_, match="E_FILE_READER_KILLED"):
        service(env, real).edit(pv.batch_id, edits(1, cells((4, 3, "-29,90"))), ADMIN)
    assert snapshot(env, pv.batch_id) == before


def _die(_job: Any) -> Any:
    import os

    os._exit(9)


def test_the_real_child_gives_the_same_result(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    result = service(env, ReaderSandbox(env.tmp_dir)).edit(
        pv.batch_id, edits(0, cells((3, 1, "31/01/2025"))), ADMIN
    )
    assert rows_of(result.diff.fixed) == [(3, "E_DATE", "date")]


def test_a_file_too_large_to_edit_is_imported_as_usual(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    env.importer._grid_limits = GridLimits(max_rows=2)
    data = (HEAD + TWIN + "05/02/2025;Ejemplo;-3,00\n").encode()
    pv = preview(env, data, pid, account)
    assert pv.grid_status == "unavailable" and count(env, m.ImportGridRow) == 0
    assert any(w.code == "W_GRID_UNAVAILABLE" for w in pv.issues)
    with pytest.raises(ImportError_, match="E_GRID_NOT_EDITABLE"):
        service(env).edit(pv.batch_id, edits(0, delete(2)), ADMIN)
    assert env.importer.commit(pv.batch_id, ADMIN).movements == 2


def test_a_change_that_leaves_the_file_as_it_was_is_not_a_version(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    result = service(env).edit(pv.batch_id, edits(0, cells((2, 1, "03/01/2025"))), ADMIN)
    assert (result.version, result.changed) == (0, False)


def test_a_broken_header_blocks_the_commit(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, (HEAD + TWIN).encode(), pid, account)
    grid = service(env)
    broken = grid.edit(pv.batch_id, edits(0, cells((1, 1, "otra"))), ADMIN)
    assert not broken.can_commit and broken.counts["errors"] == 1
    assert [e.row_key for e in broken.diff.new] == [None]
    with pytest.raises(ImportError_, match="E_BATCH_"):
        env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1)
    fixed = grid.edit(pv.batch_id, GridEditRequest(version=1, ops=list(broken.undo)), ADMIN)
    assert fixed.can_commit and [e.row_key for e in fixed.diff.fixed] == [None]


def test_decisions_on_changed_rows_are_dropped_and_others_kept(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    data = (HEAD + TWIN + "05/02/2025;Ejemplo;-3,00\n06/02/2025;Otro;-4,00\n").encode()
    pv = preview(env, data, pid, account)
    with env.factory() as s:
        category = s.scalars(
            select(m.Category.id).where(m.Category.system_key == "expense.health")
        ).one()
    env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(
            category_overrides={
                SourceRef(1, 3, None): category,
                SourceRef(1, 4, None): category,
            }
        ),
        ADMIN,
    )
    grid = service(env)
    result = grid.edit(
        pv.batch_id,
        edits(0, cells((3, 3, "-9,00")), delete(2), {"op": "append_rows", "sheet": 1, "count": 1},
              cells(("+1", 1, "07/02/2025"), ("+1", 3, "-1,00"))),
        ADMIN,
    )  # fmt: skip
    assert result.decisions_dropped == 1
    got = env.importer.get_preview(pv.batch_id, ADMIN)
    assert any(w.code == "W_DECISION_DROPPED" for w in got.issues)
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1).movements == 3
    with env.factory() as s:
        chosen = {x.description: x.category_id for x in s.scalars(select(m.Movement))}
    assert chosen["Otro"] == category and chosen["Ejemplo"] != category


def test_profile_hint_after_two_of_three_imports(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    grid = service(env)

    def import_fixed(number: int, fix: bool) -> None:
        day = "32/03/2025" if fix else f"0{number}/03/2025"
        pv = preview(env, (HEAD + f"{day};Cuota {number};-1,00\n").encode(), pid, account)
        version = None
        if fix:
            version = grid.edit(pv.batch_id, edits(0, cells((2, 1, "15/03/2025"))), ADMIN).version
        env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=version)

    bad = (HEAD + "31/04/2025;Nueva;-2,00\n").encode()
    import_fixed(1, True)
    import_fixed(2, False)
    assert preview(env, bad, pid, account).profile_hint is None
    import_fixed(4, False)  # 1 of the last 3
    assert preview(env, bad, pid, account).profile_hint is None
    import_fixed(3, True)  # still 1 of the last 3
    assert preview(env, bad, pid, account).profile_hint is None
    import_fixed(5, True)
    again = preview(env, bad, pid, account)
    assert again.profile_hint == ("E_DATE", "date")
    assert grid.page(again.batch_id, ADMIN).profile_hint == ("E_DATE", "date")


def test_no_value_reaches_logs_or_audit(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    grid = service(env)
    with caplog.at_level(logging.DEBUG):
        grid.edit(
            pv.batch_id,
            edits(0, cells((2, 2, "SENTINEL-CELL")),
                  {"op": "replace", "sheet": 1, "col": 2, "find": "SENTINEL", "replace": "ZZTOP"},
                  {"op": "paste", "sheet": 1, "row": 3, "col": 2, "text": "SENTINEL-PASTE"}),
            ADMIN,
        )  # fmt: skip
        with pytest.raises(ImportError_) as exc:
            grid.edit(pv.batch_id, edits(1, cells((99, 1, "SENTINEL-BAD"))), ADMIN)
    with env.factory() as s:
        audit = " ".join(str(x) for x in s.scalars(select(m.AuditLog.detail)))
        entry = s.scalars(
            select(m.AuditLog.detail).where(m.AuditLog.action == "import.grid_edit")
        ).first()
    for text in (caplog.text, audit, str(exc.value)):
        assert "SENTINEL" not in text and "ZZTOP" not in text and "Ejemplo" not in text
    import json

    assert entry is not None and set(json.loads(entry)) == {
        "version", "ops", "cells", "rows_inserted", "rows_deleted", "rows_restored",
        "errors_before", "errors_after", "fixed", "persisting", "new", "removed",
        "decisions_dropped",
    }  # fmt: skip


def test_hostile_text_stays_text(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, (HEAD + TWIN).encode(), pid, account)
    grid = service(env)
    hostile = ["=SUMA(A1:A3)", '=HYPERLINK("x")', "+1", "@x", "-x", "<script>alert(1)</script>"]
    version = 0
    for text in hostile:
        version = grid.edit(
            pv.batch_id, edits(version, cells((2, 2, text), (2, 3, text))), ADMIN
        ).version
        row = grid.page(pv.batch_id, ADMIN).rows[1]
        assert [c.text for c in row.cells][1:] == [text, text]
        if text != "+1":
            assert row.issues[0][:2] == ("E_NUMBER", "amount")


def test_paged_rows_and_problem_filter(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    grid = service(env)
    page = grid.page(pv.batch_id, ADMIN, offset=1, limit=2)
    assert (page.total, [r.row_key for r in page.rows], page.rows[0].ordinal) == (6, [2, 3], 2)
    bad = grid.page(pv.batch_id, ADMIN, problems=True)
    assert [(r.row_key, r.status) for r in bad.rows] == [(3, "error"), (4, "error"), (6, "error")]
    for kwargs in ({"limit": 201}, {"sheet": 2}, {"offset": -1}):
        with pytest.raises(ImportError_, match="E_RANGE"):
            grid.page(pv.batch_id, ADMIN, **kwargs)


# --------------------------------------------------------------------------- reimport (crit. 7)


def row_states(env: Env, batch_id: int) -> list[tuple[Any, ...]]:
    r = m.ImportRow
    with env.factory() as s:
        return [
            tuple(x)
            for x in s.execute(
                select(
                    r.sheet_index, r.row_number, r.status, r.error_code, r.error_field, r.payload
                )
                .where(r.batch_id == batch_id)
                .order_by(r.sheet_index, r.row_number)
            )
        ]


def edit_commit_reimport(
    env: Env,
    pid: int,
    account: int,
    data: bytes,
    ops: list[dict[str, Any]],
    repair: dict[int, str],
) -> None:
    """Edit (then correct whatever is still wrong), commit, import the original again (nothing
    new), revert and import it once more (every row as the first time)."""
    grid = service(env)
    pv = preview(env, data, pid, account)
    first = row_states(env, pv.batch_id)
    version = grid.edit(pv.batch_id, edits(0, *ops), ADMIN).version
    assert version == 1
    now = env.importer.get_preview(pv.batch_id, ADMIN)
    wrong = sorted({i.ref.row for i in now.issues if i.severity == "error"})
    if wrong:
        fixes = [(key, col, value) for key in wrong for col, value in repair.items()]
        version = grid.edit(pv.batch_id, edits(1, cells(*fixes)), ADMIN).version
        now = env.importer.get_preview(pv.batch_id, ADMIN)
    if not now.can_commit and now.needs_dedupe_ack:
        now = env.importer.resolve(pv.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    assert now.can_commit, (now.counts, now.issues[:3])
    env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=version)
    total = count(env, m.Movement)
    again = preview(env, data, pid, account)
    assert again.counts["ok"] == 0 and again.counts["error"] == 0, again.counts
    env.importer.discard(again.batch_id, ADMIN)
    assert count(env, m.Movement) == total
    env.importer.rollback(pv.batch_id, ADMIN)
    back = preview(env, data, pid, account)
    assert row_states(env, back.batch_id) == first
    env.importer.discard(back.batch_id, ADMIN)


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, int, int]]:
    for environment in make_env(Path(tmp_path_factory.mktemp("grid"))):
        pid, account, _ = cash_setup(environment)
        yield environment, pid, account


_ROW = st.tuples(
    st.sampled_from(["01", "02", "01", "02", "32"]),  # day: 32 is an error
    st.sampled_from(["Uno", "Dos"]),
    st.sampled_from(["-1,00", "2,50", "-1,00", "2,50", "x"]),
)
_EDIT = st.tuples(
    st.sampled_from(["set", "delete", "insert"]),
    st.integers(0, 4),
    st.sampled_from([(1, "03/05/2025"), (2, "Tres"), (3, "-7,00"), (3, "x")]),
)


def test_reimporting_the_original_adds_nothing(shared: tuple[Env, int, int]) -> None:
    env, pid, account = shared
    confirmed: list[int] = []

    @settings(max_examples=500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(st.lists(_ROW, min_size=1, max_size=4), st.lists(_EDIT, max_size=4))
    def run(rows: list[tuple[str, str, str]], changes: list[Any]) -> None:
        data = (HEAD + "".join(f"{d}/05/2025;{c};{a}\n" for d, c, a in rows)).encode()
        alive = list(range(2, len(rows) + 2))
        ops: list[dict[str, Any]] = []
        inserted = 0
        for kind, pick, (col, value) in changes:
            if kind == "insert":
                inserted += 1
                new = f"+{inserted}"
                ops.append({"op": "append_rows", "sheet": 1, "count": 1})
                ops.append(cells((new, 1, "09/05/2025"), (new, 3, "-1,00")))
            elif alive:
                key = alive[pick % len(alive)]
                if kind == "delete":
                    alive.remove(key)
                    ops.append(delete(key))
                else:
                    ops.append(cells((key, col, value)))
        # one change that always counts, so that every confirmed batch is an edited one
        if alive:
            ops.append(cells((alive[0], 2, "Cambiado")))
        else:
            new = f"+{inserted + 1}"
            ops.append({"op": "append_rows", "sheet": 1, "count": 1})
            ops.append(cells((new, 1, "09/05/2025"), (new, 3, "-9,00")))
        edit_commit_reimport(env, pid, account, data, ops, {1: "03/05/2025", 3: "-7,00"})
        confirmed.append(1)

    run()
    assert len(confirmed) >= 500, len(confirmed)


def test_a_value_filled_down_from_an_edited_row_is_marked(env: Env) -> None:
    ids = seed(env)
    filled = CASH.replace("name: Invented cash statement", "name: Invented filled statement")
    filled = filled.replace("formats:", "fill_down: [date]\nformats:")
    pid = add_profile(env, filled)
    data = (HEAD + "03/03/2025;Uno;-1,00\n;Dos;-2,00\n05/03/2025;Tres;-3,00\n").encode()
    pv = preview(env, data, pid, ids["cash"])
    version = service(env).edit(pv.batch_id, edits(0, cells((2, 1, "04/03/2025"))), ADMIN).version
    env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=version)
    with env.factory() as s:
        marks = {x.description: x.edited_row for x in s.scalars(select(m.Movement))}
    assert marks == {"Uno": True, "Dos": True, "Tres": False}
    assert count(env, m.ImportEditTombstone) == 2


def test_transactions_pairs_are_dropped_and_reimport_adds_nothing(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    pv = preview(env, OPS_FILE, pid, ids["funds"])
    env.importer.resolve(
        pv.batch_id, PreviewDecisions(accept_group=[g.key for g in pv.group_proposals]), ADMIN
    )
    grid = service(env)
    # row 4 is the outgoing side of the accepted pair: changing its amount drops the decision
    result = grid.edit(pv.batch_id, edits(0, cells((4, 5, "9"), (2, 7, "55.00"))), ADMIN)
    assert result.decisions_dropped == 1
    assert env.importer.get_preview(pv.batch_id, ADMIN).group_accepted == []
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1).movements == 5
    again = preview(env, OPS_FILE, pid, ids["funds"])
    assert (again.counts["ok"], again.counts["error"], again.counts["duplicate"]) == (0, 0, 5)


def test_example_a_as_written(env: Env) -> None:
    """The three requests of 6.7.8 A and nothing else."""
    pid, account, _ = cash_setup(env)
    grid = service(env)
    pv = preview(env, FILE_A, pid, account)
    table = m.ImportRow
    with env.factory() as s:
        records = {
            number: (sha, ordinal)
            for number, sha, ordinal in s.execute(
                select(table.row_number, table.record_sha, table.record_ord).where(
                    table.batch_id == pv.batch_id
                )
            )
        }
    grid.edit(
        pv.batch_id,
        edits(
            0,
            cells((3, 1, "31/01/2025"), (4, 3, "-29,90"), (5, 1, "07/13/2025")),
            {"op": "insert_rows", "sheet": 1, "after": 5, "count": 1},
            cells(("+1", 1, "09/01/2025"), ("+1", 2, "Ajuste")),
        ),
        ADMIN,
    )
    grid.edit(pv.batch_id, edits(1, cells((5, 1, None)), delete(7)), ADMIN)
    last = grid.edit(pv.batch_id, edits(2, cells((6, 3, "12000,00"))), ADMIN)
    assert last.can_commit
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=3).movements == 5
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None
        assert batch.edit_counts == (
            '{"edited":3,"inserted":0,"deleted":0,"requests":3,"tombstones":3,'
            '"fixed":{"E_DATE:date":1,"E_NUMBER:amount":2}}'
        )
        stored = sorted((t.fp, t.reason) for t in s.scalars(select(m.ImportEditTombstone)))
    wanted = []
    for number in (3, 4, 6):
        sha, ordinal = records[number]
        assert sha is not None
        assert ordinal is not None
        wanted.append((tombstone_fp("cash", account, sha, ordinal), "edited"))
    assert stored == sorted(wanted)


def test_a_row_that_stays_wrong_for_another_reason(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    result = service(env).edit(
        pv.batch_id, edits(0, cells((3, 1, "31/01/2025"), (3, 3, "mil"))), ADMIN
    )
    entry = next(e for e in result.diff.persisting if e.row_key == 3)
    assert (entry.code, entry.field, entry.changed) == ("E_DATE", "date", True)
    assert (entry.new_code, entry.new_field, entry.columns) == ("E_NUMBER", "amount", (3,))


def test_each_group_of_the_diff_is_cut_at_500(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    data = (HEAD + "".join(f"32/01/2025;Fila {i};-1,00\n" for i in range(600))).encode()
    pv = preview(env, data, pid, account)
    diff = service(env).edit(pv.batch_id, edits(0, cells((2, 2, "Otra"))), ADMIN).diff
    assert len(diff.persisting) == 500
    assert diff.omitted["persisting"] == 100


def test_an_unused_column_leaves_no_mark(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    data = b"fecha;concepto;importe;nota\n03/01/2025;Uno;-4,50;x\n"
    pv = preview(env, data, pid, account)
    service(env).edit(pv.batch_id, edits(0, cells((2, 4, "otra nota"))), ADMIN)
    env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1)
    with env.factory() as s:
        assert [x.edited_row for x in s.scalars(select(m.Movement))] == [False]
    assert count(env, m.ImportEditTombstone) == 0


def test_aliases_survive_an_edit(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(
        env, OPS_PROFILE.replace('  isin: "ISIN"\n', '  isin: "ISIN"\n  account_ref: "Acct"\n')
    )
    data = (
        b"Trade date;Operation;ISIN;Fund;Units;NAV;Net amount;Acct\n"
        b"2024-01-10;BUY;;Qz Unknown Fund;10;5.00;50.00;EXT-1\n"
        b"2024-01-20;BUY;;Qz Unknown Fund;10;5.00;50.00;EXT-1\n"
    )
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert list(pv.unresolved_accounts) == ["EXT-1"]
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(account_aliases={"EXT-1": ids["funds"]}), ADMIN
    )
    assert len(pv.unresolved_instruments) == 1
    pv = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(instrument_aliases={pv.unresolved_instruments[0]: ids["fa"]}),
        ADMIN,
    )
    assert pv.can_commit
    result = service(env).edit(pv.batch_id, edits(0, cells((3, 5, "3")), delete(2)), ADMIN)
    assert result.can_commit
    after = env.importer.get_preview(pv.batch_id, ADMIN)
    assert not after.unresolved_accounts
    assert not after.unresolved_instruments
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1).movements == 1
    with env.factory() as s:
        only = s.scalars(select(m.Movement)).one()
        assert (only.account_id, only.instrument_id) == (ids["funds"], ids["fa"])


def test_expired_previews_leave_no_grid_and_an_empty_wal(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    preview(env, FILE_A, pid, account)
    database = Path(str(env.factory.kw["bind"].url.database))
    wal = database.with_name(database.name + "-wal")
    assert count(env, m.ImportGridRow) == 6
    assert wal.stat().st_size > 0
    assert env.importer.expire_previews(timedelta(seconds=-5)) == 1
    assert count(env, m.ImportGridRow) == 0
    assert wal.stat().st_size == 0
