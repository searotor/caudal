"""Further criteria of SPEC 13 row 8b against the database: limits (6), reimport of operations
(7), a child killed by its limit (8), no file bytes left (9), MQTT (11), match decisions (12),
positions (13) and the time budget (16). Every file here is invented."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import event, select, text

from app.db import models as m
from app.imports.grid import GridLimits
from app.imports.sandbox import ReaderSandbox
from app.imports.types import ImportError_, ImportTarget, Limits
from tests.imports.match_support import PROFILE, build_book, statement_csv
from tests.imports.service_support import ADMIN, Env, add_profile, count, make_env, seed
from tests.imports.test_grid_service import (
    FILE_A,
    HEAD,
    cash_setup,
    cells,
    delete,
    edit_commit_reimport,
    edits,
    preview,
    service,
    snapshot,
)
from tests.imports.test_match_import import accept_the_three
from tests.imports.test_service import OPS_PROFILE
from tests.imports.test_service_kinds import HOLDINGS, POSITIONS_PROFILE
from tests.mqtt.test_service import Rig, enable

# --------------------------------------------------------------------------- 6: size limit


@pytest.mark.parametrize("over", [False, True])
def test_the_byte_limit_of_the_grid(env: Env, over: bool) -> None:
    """The 32 MiB check with a lowered constant: the same code path (``store_grid``)."""
    pid, account, _ = cash_setup(env)
    assert GridLimits().max_bytes == 32 * 2**20
    first = preview(env, FILE_A, pid, account)
    with env.factory() as s:
        size = sum(len(x) for x in s.scalars(select(m.ImportGridRow.orig_cells)) if x is not None)
    env.importer.discard(first.batch_id, ADMIN)
    env.importer._grid_limits = GridLimits(max_bytes=size - 1 if over else size)
    pv = preview(env, FILE_A, pid, account)
    assert pv.grid_status == ("unavailable" if over else "available")
    assert count(env, m.ImportGridRow) == (0 if over else 6)
    assert any(w.code == "W_GRID_UNAVAILABLE" for w in pv.issues) is over
    assert pv.counts["error"] == 3  # imported as usual


# --------------------------------------------------------------------------- 7: operations


@pytest.fixture(scope="module")
def operations(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, int, int]]:
    for environment in make_env(Path(tmp_path_factory.mktemp("grid-ops"))):
        ids = seed(environment)
        yield environment, add_profile(environment, OPS_PROFILE), ids["funds"]


_OPERATION = st.tuples(
    st.sampled_from(["01", "02", "01", "02", "32"]),  # day: 32 is an error
    st.sampled_from(["BUY", "IN"]),
    st.sampled_from(["10", "2", "10", "2", "x"]),
    st.sampled_from(["50.00", "7.50"]),
)
_CHANGE = st.tuples(
    st.sampled_from(["set", "delete", "insert"]),
    st.integers(0, 4),
    st.sampled_from([(1, "2024-04-03"), (6, "3.00"), (7, "99.00"), (5, "4"), (5, "x"), (4, "Q")]),
)
_REPAIR = {1: "2024-05-03", 5: "3", 6: "5.00", 7: "9.00"}


def _new_row(mark: str) -> list[dict[str, Any]]:
    filled = ("2024-05-09", "BUY", "QZ0000000009", "Qz Alpha Fund", "1", "5.00", "5.00")
    return [
        {"op": "append_rows", "sheet": 1, "count": 1},
        cells(*[(mark, i, v) for i, v in enumerate(filled, start=1)]),
    ]


def test_reimporting_operations_adds_nothing(operations: tuple[Env, int, int]) -> None:
    env, pid, account = operations
    confirmed: list[int] = []

    @settings(max_examples=500, deadline=None, suppress_health_check=[HealthCheck.too_slow])
    @given(st.lists(_OPERATION, min_size=1, max_size=4), st.lists(_CHANGE, max_size=4))
    def run(rows: list[tuple[str, str, str, str]], changes: list[Any]) -> None:
        head = "Trade date;Operation;ISIN;Fund;Units;NAV;Net amount\n"
        data = (
            head
            + "".join(
                f"2024-05-{day};{op};QZ0000000009;Qz Alpha Fund;{units};5.00;{amount}\n"
                for day, op, units, amount in rows
            )
        ).encode()
        alive = list(range(2, len(rows) + 2))
        ops: list[dict[str, Any]] = []
        inserted = 0
        for kind, pick, (col, value) in changes:
            if kind == "insert":
                inserted += 1
                ops.extend(_new_row(f"+{inserted}"))
            elif alive:
                key = alive[pick % len(alive)]
                if kind == "delete":
                    alive.remove(key)
                    ops.append(delete(key))
                else:
                    ops.append(cells((key, col, value)))
        # one change that always counts, so that every confirmed batch is an edited one
        ops.extend([cells((alive[0], 7, "61.00"))] if alive else _new_row(f"+{inserted + 1}"))
        edit_commit_reimport(env, pid, account, data, ops, _REPAIR)
        confirmed.append(1)

    run()
    assert len(confirmed) >= 500, len(confirmed)


# --------------------------------------------------------------------------- 8: real limit


def test_a_child_over_its_time_limit_leaves_everything_as_it_was(env: Env) -> None:
    """The real child with the real code, killed by the parent at the wall clock limit."""
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    before = snapshot(env, pv.batch_id)
    grid = service(env, ReaderSandbox(env.tmp_dir), reader_limits=Limits(wall_clock_seconds=0))
    with pytest.raises(ImportError_) as exc:
        grid.edit(pv.batch_id, edits(0, cells((3, 1, "31/01/2025"))), ADMIN)
    assert exc.value.code == "E_FILE_READER_KILLED"
    assert snapshot(env, pv.batch_id) == before


# --------------------------------------------------------------------------- 9: no file bytes


def _tables_with(env: Env, needle: str) -> list[str]:
    found = []
    with env.engine.connect() as c:
        tables = [
            r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
        ]
        for table in tables:
            # identifiers come from the schema itself
            for row in c.exec_driver_sql(f'SELECT * FROM "{table}"'):  # noqa: S608
                if any(
                    needle in (v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v))
                    for v in row
                ):
                    found.append(table)
                    break
    return found


def test_nothing_keeps_the_bytes_of_the_file(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(
        env,
        "schema: 1\nname: Invented statement with a note\nkind: cash\n"
        'file: {type: csv, delimiter: ";"}\ntable: {header: {row: 1}, order: ascending}\n'
        'columns: {date: "fecha", description: "concepto", amount: "importe"}\n'
        'formats: {date: ["%d/%m/%Y"], decimal: ",", thousands: none}\n'
        "amount: {mode: signed}\ntypes: {source: description, otherwise: by_sign}\n",
    )
    data = b"fecha;concepto;importe;nota\n03/01/2025;Uno;-4,50;SENTINEL-UNMAPPED\n"
    pv = preview(env, data, pid, ids["cash"])
    assert _tables_with(env, "SENTINEL-UNMAPPED") == ["import_grid_row"]  # while in preview
    service(env).edit(pv.batch_id, edits(0, cells((2, 3, "-5,00"))), ADMIN)
    env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1)
    assert _tables_with(env, "SENTINEL-UNMAPPED") == []
    assert env.leftovers() == []
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.file_sha256 == pv.file_sha256


# --------------------------------------------------------------------------- 11: MQTT


def test_edited_texts_never_reach_mqtt(env: Env, tmp_path: Path) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    service(env).edit(
        pv.batch_id,
        edits(
            0,
            cells((3, 1, "31/01/2025"), (4, 3, "-29,90"), (6, 3, "12000,00")),
            cells((2, 2, "SENTINEL-CELL")),
            {"op": "paste", "sheet": 1, "row": 3, "col": 2, "text": "SENTINEL-PASTE"},
            {"op": "replace", "sheet": 1, "col": 2, "find": "Luz", "replace": "SENTINEL-REPL"},
        ),
        ADMIN,
    )
    env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1)
    enable(env.factory)
    rig = Rig(env.factory, tmp_path)
    assert rig.service.start() is True
    rig.service._on_connected()
    rig.service.publish_now()
    blob = b"".join(x.payload for x in rig.transport.sent).decode()
    assert rig.transport.sent and "SENTINEL" not in blob


# --------------------------------------------------------------------------- 12: matches


def test_match_decisions_follow_their_rows(env: Env) -> None:
    ids = build_book(env)
    plain = PROFILE.replace('  balance: "Balance"\n', "").replace(
        "cash:\n  balance_check: true\n", ""
    )
    pid = add_profile(env, plain)
    pv = env.importer.preview(statement_csv(), pid, ImportTarget(account_id=ids["C"]), ADMIN)
    accept_the_three(env, pv.batch_id)
    grid = service(env)

    def keys() -> list[str]:
        got = env.importer.get_preview(pv.batch_id, ADMIN)
        return sorted(k.format() for k, v in got.match_decisions.items() if v == "accept")

    accepted = keys()
    assert len(accepted) == 3
    # other rows are deleted and inserted: every decision stays
    kept = grid.edit(
        pv.batch_id,
        edits(0, delete(10), {"op": "insert_rows", "sheet": 1, "before": 2, "count": 1},
              cells(("+1", 1, "2025-03-01"), ("+1", 2, "X1"), ("+1", 5, "-1.00"))),
        ADMIN,
    )  # fmt: skip
    assert kept.decisions_dropped == 0 and keys() == accepted
    # row 3 (r7, a charge) changes its amount: only its decision goes
    changed = grid.edit(pv.batch_id, edits(1, cells((3, 5, "-301.00"))), ADMIN)
    assert changed.decisions_dropped == 1
    assert len(keys()) == 2 and all(":r3" not in k for k in keys())
    got = env.importer.get_preview(pv.batch_id, ADMIN)
    assert any(w.code == "W_DECISION_DROPPED" for w in got.issues)


# --------------------------------------------------------------------------- 13: positions


def test_an_edited_positions_batch_leaves_no_tombstones(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["funds"], as_of=date(2024, 3, 1))
    pv = env.importer.preview(HOLDINGS, pid, target, ADMIN)
    result = service(env).edit(pv.batch_id, edits(0, cells((2, 3, "11"), (2, 6, "60.50"))), ADMIN)
    assert result.can_commit
    assert env.importer.commit(pv.batch_id, ADMIN, expected_grid_version=1).positions == 3
    assert count(env, m.ImportEditTombstone) == 0
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.edit_counts is not None
        assert '"edited":1' in batch.edit_counts and '"tombstones":0' in batch.edit_counts
        units = [x.units for x in s.scalars(select(m.DeclaredPosition))]
    assert Decimal(11) in units


# --------------------------------------------------------------------------- 16: time budget

# SPEC 13 row 8b, criterion 16, on the reference machine: an edit request (apply, revalidate and
# refresh) under 2 s with 1 000 rows and 5 s with 10 000; a page of 200 rows under 0.3 s. CI
# machines vary, so the test allows three times the budget.
_MARGIN = 3


@pytest.mark.parametrize(("size", "budget"), [(1_000, 2.0), (10_000, 5.0)])
def test_time_budget(env: Env, size: int, budget: float, record_property: Any) -> None:
    pid, account, _ = cash_setup(env)
    lines = "".join(
        f"{i % 28 + 1:02d}/0{i % 9 + 1}/2025;Movimiento {i};-{i % 97 + 1},{i % 100:02d}\n"
        for i in range(size)
    )
    pv = preview(env, (HEAD + lines).encode(), pid, account)
    grid = service(env, ReaderSandbox(env.tmp_dir))
    started = time.perf_counter()
    result = grid.edit(pv.batch_id, edits(0, cells((3, 3, "x"))), ADMIN)
    edit_time = time.perf_counter() - started
    started = time.perf_counter()
    page = grid.page(pv.batch_id, ADMIN, around=size)
    page_time = time.perf_counter() - started
    record_property("edit_seconds", round(edit_time, 2))
    record_property("page_seconds", round(page_time, 3))
    assert result.changed and size in [r.row_key for r in page.rows]
    assert edit_time < budget * _MARGIN
    assert page_time < 0.3 * _MARGIN


# --------------------------------------------------------------------------- review F10


def test_the_write_transaction_of_an_edit_is_short_and_writes_only_what_changed(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    written: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if statement.split(" ", 1)[0] in ("INSERT", "UPDATE", "DELETE") and (
            "import_row " in statement
        ):
            written.append(statement.split(" ", 1)[0])

    event.listen(env.engine, "before_cursor_execute", note)
    service(env).edit(pv.batch_id, edits(0, cells((3, 1, "31/01/2025"))), ADMIN)
    event.remove(env.engine, "before_cursor_execute", note)
    assert written == ["UPDATE"]  # one changed row: nothing deleted or inserted again


def test_an_answer_saved_during_the_revalidation_is_not_overwritten(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    pv = preview(env, FILE_A, pid, account)
    importer = env.importer
    real = importer.assemble_rows

    def answered_meanwhile(*args: Any, **kwargs: Any) -> Any:
        with env.factory.begin() as s:
            batch = s.get(m.ImportBatch, pv.batch_id)
            assert batch is not None
            batch.state = batch.state.replace("{", '{"acknowledge_dedupe":true,', 1)
        return real(*args, **kwargs)

    importer.assemble_rows = answered_meanwhile  # type: ignore[method-assign]
    with pytest.raises(ImportError_, match="E_GRID_STALE"):
        service(env).edit(pv.batch_id, edits(0, cells((3, 1, "31/01/2025"))), ADMIN)
    with env.factory() as s:
        assert s.get(m.ImportBatch, pv.batch_id).grid_version == 0  # type: ignore[union-attr]


def test_purged_rows_do_not_stay_on_disk(env: Env) -> None:
    pid, account, _ = cash_setup(env)
    with env.engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA secure_delete").scalar() == 1
    data = (HEAD + "03/01/2025;SENTINEL-ON-DISK;-4,50\n").encode()
    pv = preview(env, data, pid, account)
    env.importer.discard(pv.batch_id, ADMIN)
    database = Path(str(env.engine.url.database))
    wal = database.with_name(database.name + "-wal")
    assert b"SENTINEL-ON-DISK" not in database.read_bytes()
    assert not wal.exists() or wal.stat().st_size == 0


# --------------------------------------------------------------------------- 6: rows


def test_exactly_50_000_rows_are_editable_and_refusals_change_nothing(env: Env) -> None:
    assert GridLimits().max_rows == 50_000
    pid, account, _ = cash_setup(env)

    def statement(rows: int) -> bytes:  # the header is one of the rows of the grid
        return (HEAD + "".join(f"03/01/2025;M {i};-1,00\n" for i in range(rows - 1))).encode()

    over = preview(env, statement(50_001), pid, account)
    assert over.grid_status == "unavailable"
    env.importer.discard(over.batch_id, ADMIN)
    full = preview(env, statement(50_000), pid, account)
    assert full.grid_status == "available"
    assert count(env, m.ImportGridRow) == 50_000
    before = snapshot(env, full.batch_id)
    grid = service(env)
    refused = [
        ("rows", {"op": "append_rows", "sheet": 1, "count": 1}),
        ("cell", {"op": "replace", "sheet": 1, "col": 2, "find": "M", "replace": "x" * 500}),
        ("paste", {"op": "paste", "sheet": 1, "row": 2, "col": 1, "text": "a\n" * 2001}),
        ("columns", {"op": "paste", "sheet": 1, "row": 2, "col": 200, "text": "a\tb"}),
    ]
    for reason, op in refused:
        with pytest.raises(ImportError_) as exc:
            grid.edit(full.batch_id, edits(0, cells((2, 2, "antes")), op), ADMIN)
        assert exc.value.detail == reason, exc.value.code
        assert snapshot(env, full.batch_id) == before, reason
