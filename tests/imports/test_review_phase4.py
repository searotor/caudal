"""Regression tests of the phase 4 security review (THREAT_MODEL 8.4) and the integration finding.

F4-A1 (TOCTOU), F4-M1 (settling accounts), F4-M2 (provenance and rollback), F4-B1 (negative
lines), F4-B2 (markers as columns), F4-B3 (line limit), F4-B4 (adjust then opening), F4-B5 (last
balance tie, snapshot per batch) and a cash statement that only stores its balance. Invented data.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import models as m
from app.imports import assemble
from app.imports.manual import ManualMovements, MovementError, MovementInput
from app.imports.reconciliation import (
    KIND_ADJUST,
    KIND_OPENING,
    Reconciler,
    ReconciliationError,
)
from app.imports.types import ImportError_, ImportTarget
from tests.imports.recon_support import ASOF, MT, add, extend_seed, movements, snapshot
from tests.imports.service_support import ADMIN, TODAY, Env, add_profile, count
from tests.imports.test_service_kinds import HOLDINGS, POSITIONS_PROFILE

D = Decimal


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return extend_seed(env)


@pytest.fixture
def rec(env: Env) -> Reconciler:
    return Reconciler(env.factory)


def _recon(env: Env, account: int) -> list[m.Movement]:
    return [r for r in movements(env, account) if r.origin is m.MovementOrigin.RECONCILIATION]


def _race(calls: list[object]) -> list[object]:
    """Run the callables at the same time; return each result or the exception it raised."""
    barrier = threading.Barrier(len(calls))
    out: list[object] = [None] * len(calls)

    def go(i: int) -> None:
        barrier.wait()
        try:
            out[i] = calls[i]()  # type: ignore[operator]
        except Exception as exc:  # noqa: BLE001 - the test inspects it
            out[i] = exc

    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(calls))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


# ------------------------------------------------------------------ F4-A1: TOCTOU


@pytest.mark.parametrize("trial", range(4))
def test_two_simultaneous_openings_write_one(
    env: Env, ids: dict[str, int], rec: Reconciler, trial: int
) -> None:
    snap = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("10"), "cost": D("50")}]
    )
    results = _race([lambda: rec.use_as_opening(snap, ADMIN)] * 2)
    errors = [r for r in results if isinstance(r, ReconciliationError)]
    assert len(errors) == 1 and errors[0].code in (
        "E_OPENING_EXISTS",
        "E_OPENING_EARLIER_MOVEMENTS",
    )
    assert len(_recon(env, ids["funds"])) == 1


@pytest.mark.parametrize("trial", range(4))
def test_two_simultaneous_adjusts_write_once(
    env: Env, ids: dict[str, int], rec: Reconciler, trial: int
) -> None:
    snap = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("10"), "cost": D("50")}]
    )
    results = _race([lambda: rec.adjust(snap, ADMIN)] * 2)
    errors = [r for r in results if isinstance(r, ReconciliationError)]
    assert len(errors) == 1 and errors[0].code == "E_NOTHING_TO_ADJUST"
    assert len(_recon(env, ids["funds"])) == 1


def _write_lock_is_taken(env: Env) -> bool:
    """True if another connection cannot take the write lock right now."""
    other = sqlite3.connect(env.engine.url.database, timeout=0, isolation_level=None)  # type: ignore[arg-type]
    try:
        other.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        return True
    other.execute("ROLLBACK")
    return False


def test_a_write_session_takes_the_write_lock_when_it_begins(env: Env) -> None:
    """`factory.begin()` is `BEGIN IMMEDIATE`: before any statement, the lock is taken."""
    assert not _write_lock_is_taken(env)
    with env.factory.begin() as s:
        s.connection()  # the connection is acquired; no statement has run
        assert _write_lock_is_taken(env)
    assert not _write_lock_is_taken(env)


def test_a_read_session_does_not_take_the_write_lock(env: Env) -> None:
    with env.factory() as s:
        s.execute(select(func.count()).select_from(m.Movement))
        assert not _write_lock_is_taken(env)


def test_the_engine_does_not_leave_pysqlite_in_charge_of_transactions(env: Env) -> None:
    with env.engine.connect() as c:
        raw = c.connection.dbapi_connection
        assert raw is not None and raw.isolation_level is None


# ------------------------------------------------------------------ F4-M1: settling accounts


def test_opening_is_refused_when_an_account_that_settles_in_it_has_earlier_movements(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        broker = m.Account(
            institution_id=inst.id, name="Broker", type=m.AccountType.BROKERAGE, currency="EUR",
            cash_tracking=False, settlement_account_id=ids["cash"], counts_as_liquidity=False,
        )  # fmt: skip
        s.add(broker)
        s.flush()
        broker_id = broker.id
    add(env, account=broker_id, instrument=ids["fa"], type=MT.BUY, day=date(2024, 1, 5),
        units=D("1"), amount=D("-5"))  # fmt: skip  # moves cash of `cash` before ASOF
    snap = snapshot(env, ids["cash"], [{"value": D("100")}])
    n = count(env, m.Movement)
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(snap, ADMIN)
    assert exc.value.code == "E_OPENING_EARLIER_MOVEMENTS" and count(env, m.Movement) == n


def test_same_day_count_includes_settling_accounts(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        broker = m.Account(
            institution_id=inst.id, name="Broker", type=m.AccountType.BROKERAGE, currency="EUR",
            cash_tracking=False, settlement_account_id=ids["cash"], counts_as_liquidity=False,
        )  # fmt: skip
        s.add(broker)
        s.flush()
        broker_id = broker.id
    add(env, account=broker_id, instrument=ids["fa"], type=MT.BUY, day=ASOF,
        units=D("1"), amount=D("-5"))  # fmt: skip
    snap = snapshot(env, ids["cash"], [{"value": D("100")}])
    assert rec.use_as_opening(snap, ADMIN).same_day_movements == 1


# ------------------------------------------------------------------ F4-M2: provenance, rollback


def _positions_batch(env: Env, ids: dict[str, int]) -> int:
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["funds"], as_of=ASOF)
    pv = env.importer.preview(HOLDINGS.replace(b";Cash;;;;12.50;EUR\n", b""), pid, target, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    return pv.batch_id


def test_movements_carry_their_snapshot_and_kind(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    batch = _positions_batch(env, ids)
    with env.factory() as s:
        snap_id = s.scalars(select(m.PositionSnapshot.id)).one()
    rec.use_as_opening(snap_id, ADMIN)
    rows = _recon(env, ids["funds"])
    assert {r.reconciliation_snapshot_id for r in rows} == {snap_id}
    assert {r.reconciliation_kind for r in rows} == {KIND_OPENING}
    assert batch > 0


@pytest.mark.parametrize("action", ["adjust", "opening"])
def test_rollback_of_a_batch_with_reconciliation_movements_is_refused(
    env: Env, ids: dict[str, int], rec: Reconciler, action: str
) -> None:
    batch = _positions_batch(env, ids)
    with env.factory() as s:
        snap_id = s.scalars(select(m.PositionSnapshot.id)).one()
    if action == "adjust":
        rec.adjust(snap_id, ADMIN)
    else:
        rec.use_as_opening(snap_id, ADMIN)
    before = (
        count(env, m.Movement),
        count(env, m.PositionSnapshot),
        count(env, m.DeclaredPosition),
    )
    with pytest.raises(ImportError_) as exc:
        env.importer.rollback(batch, ADMIN)
    assert exc.value.code == "E_BATCH_HAS_RECONCILIATION"
    assert (
        count(env, m.Movement),
        count(env, m.PositionSnapshot),
        count(env, m.DeclaredPosition),
    ) == before  # nothing was written
    with env.factory() as s:
        assert s.get_one(m.ImportBatch, batch).status is m.BatchStatus.COMMITTED


def test_the_database_refuses_to_delete_a_snapshot_that_originated_movements(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("3"), "cost": D("9")}])
    rec.use_as_opening(snap, ADMIN)
    with pytest.raises(IntegrityError), env.factory.begin() as s:
        s.execute(text("DELETE FROM position_snapshot WHERE id = :i"), {"i": snap})


def test_rollback_after_deleting_the_reconciliation_movements_works(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    batch = _positions_batch(env, ids)
    with env.factory() as s:
        snap_id = s.scalars(select(m.PositionSnapshot.id)).one()
    rec.use_as_opening(snap_id, ADMIN)
    svc = ManualMovements(env.factory, today=lambda: TODAY)
    for row in _recon(env, ids["funds"]):
        svc.delete(row.id, ADMIN)
    env.importer.rollback(batch, ADMIN)
    assert count(env, m.PositionSnapshot) == 0


# ------------------------------------------------------------------ F4-B2: markers as columns


def _edit(row: m.Movement, **changes: object) -> MovementInput:
    base = {
        "account_id": row.account_id,
        "instrument_id": row.instrument_id,
        "type": row.type,
        "trade_date": row.trade_date,
        "units": row.units,
        "price": row.price,
        "amount": row.amount,
        "cost_override": row.cost_override,
        "description": row.description,
        "currency": row.currency,
    }
    base.update(changes)
    return MovementInput(**base)  # type: ignore[arg-type]


def test_a_reconciliation_movement_cannot_move_account_or_date(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("3")}])
    rec.use_as_opening(snap, ADMIN)
    (row,) = _recon(env, ids["funds"])
    svc = ManualMovements(env.factory, today=lambda: TODAY)
    for change in (
        {"account_id": ids["funds2"]},
        {"trade_date": date(2024, 3, 2)},
        {"currency": "USD"},  # N4: the currency is what the snapshot declared too
    ):
        with pytest.raises(MovementError) as exc:
            svc.update(row.id, _edit(row, **change), ADMIN)
        assert exc.value.code == "E_RECONCILIATION_LOCKED"


def test_editing_the_text_does_not_change_the_markers(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("3")}])
    rec.use_as_opening(snap, ADMIN)
    (row,) = _recon(env, ids["funds"])
    svc = ManualMovements(env.factory, today=lambda: TODAY)
    svc.update(row.id, _edit(row, description="my note"), ADMIN)
    (after,) = _recon(env, ids["funds"])
    assert after.description == "my note"
    assert (after.reconciliation_kind, after.cost_estimated) == (KIND_OPENING, True)
    assert rec.estimated_cost_movements(ids["funds"]) == [row.id]
    again = snapshot(
        env, ids["funds"], [{"instrument": ids["fb"], "units": D("4")}], as_of=date(2024, 2, 1)
    )
    with pytest.raises(ReconciliationError) as exc:  # the opening is still found
        rec.use_as_opening(again, ADMIN)
    assert exc.value.code == "E_OPENING_EXISTS"
    # Supplying the cost clears the warning.
    svc.update(row.id, _edit(after, cost_override=D("12")), ADMIN)
    assert rec.estimated_cost_movements(ids["funds"]) == []
    (final,) = _recon(env, ids["funds"])
    assert final.reconciliation_kind == KIND_OPENING


def test_a_manual_movement_with_the_opening_text_is_not_an_opening(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    svc = ManualMovements(env.factory, today=lambda: TODAY)
    svc.create(
        MovementInput(account_id=ids["cash"], type=MT.ADJUSTMENT, trade_date=date(2024, 3, 1),
                      amount=D("1"), description="posición de apertura"),
        ADMIN,
    )  # fmt: skip
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("3")}])
    assert rec.use_as_opening(snap, ADMIN).movements == 1


def test_the_database_allows_one_opening_line_per_account_instrument_and_currency(
    env: Env, ids: dict[str, int]
) -> None:
    def opening() -> None:
        with env.factory.begin() as s:
            s.add(
                m.Movement(
                    account_id=ids["funds"],
                    instrument_id=ids["fa"],
                    type=MT.ADJUSTMENT,
                    trade_date=ASOF,
                    seq=0,
                    units=D("1"),
                    amount=D("0"),
                    currency="EUR",
                    origin=m.MovementOrigin.RECONCILIATION,
                    reconciliation_kind=KIND_OPENING,
                )
            )

    opening()
    with pytest.raises(IntegrityError):
        opening()
    with env.factory.begin() as s:  # an adjustment of the same instrument is not an opening
        s.add(
            m.Movement(
                account_id=ids["funds"],
                instrument_id=ids["fa"],
                type=MT.ADJUSTMENT,
                trade_date=ASOF,
                seq=1,
                units=D("1"),
                amount=D("0"),
                currency="EUR",
                origin=m.MovementOrigin.RECONCILIATION,
                reconciliation_kind=KIND_ADJUST,
            )
        )


def test_the_markers_are_checked_by_the_database(env: Env, ids: dict[str, int]) -> None:
    with pytest.raises(IntegrityError), env.factory.begin() as s:  # kind on a manual movement
        s.add(
            m.Movement(
                account_id=ids["cash"],
                type=MT.ADJUSTMENT,
                trade_date=ASOF,
                amount=D("1"),
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
                reconciliation_kind=KIND_ADJUST,
            )
        )
    with pytest.raises(IntegrityError), env.factory.begin() as s:  # unknown kind
        s.add(
            m.Movement(
                account_id=ids["cash"],
                type=MT.ADJUSTMENT,
                trade_date=ASOF,
                amount=D("1"),
                currency="EUR",
                origin=m.MovementOrigin.RECONCILIATION,
                reconciliation_kind="x",
            )
        )


# ------------------------------------------------------------------ F4-B4: adjust, then opening


def test_adjust_then_opening_on_the_same_snapshot_is_refused(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("10"), "cost": D("50")}]
    )
    rec.adjust(snap, ADMIN)
    n = count(env, m.Movement)
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(snap, ADMIN)
    assert exc.value.code == "E_OPENING_EXISTS"
    assert count(env, m.Movement) == n


# ------------------------------------------------------------------ F4-B1: negative lines


def test_a_negative_value_or_cost_on_an_instrument_line_is_refused_by_the_parser(env: Env) -> None:
    seeded = extend_seed(env)
    pid = add_profile(
        env, POSITIONS_PROFILE.replace('  value: "Value"\n', '  value: "Value"\n  cost: "Cost"\n')
    )
    head = b"ISIN;Fund;Units;Price;Price date;Value;Ccy;Cost\n"
    target = ImportTarget(account_id=seeded["funds"], as_of=ASOF)
    for line, field in (
        (b"QZ0000000009;Qz Alpha Fund;10;5.5;2024-03-01;-55.00;EUR;50\n", "value"),
        (b"QZ0000000009;Qz Alpha Fund;10;5.5;2024-03-01;55.00;EUR;-50\n", "cost"),
    ):
        pv = env.importer.preview(head + line, pid, target, ADMIN)
        assert [(i.code, i.field) for i in pv.issues if i.severity == "error"] == [
            ("E_SIGN", field)
        ]
        assert not pv.can_commit
    cash = head + b";Cash;;;;-12.50;EUR;\n"  # a cash line may be negative (an overdraft)
    assert env.importer.preview(cash, pid, target, ADMIN).can_commit


def test_a_stored_negative_line_cannot_open_a_position(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("2"), "cost": D("-5")}]
    )
    n = count(env, m.Movement)
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(snap, ADMIN)
    assert exc.value.code == "E_SIGN" and count(env, m.Movement) == n


# ------------------------------------------------------------------ F4-B3: limit of lines


def test_a_snapshot_over_the_line_limit_blocks_the_commit(
    env: Env, ids: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assemble, "MAX_SNAPSHOT_LINES", 2)
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["funds"], as_of=ASOF)
    pv = env.importer.preview(HOLDINGS, pid, target, ADMIN)  # three lines
    assert not pv.can_commit and "E_SNAPSHOT_LINES" in {i.code for i in pv.issues}
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert exc.value.code == "E_BATCH_NOT_READY" and exc.value.detail == "snapshot_lines"
    monkeypatch.setattr(assemble, "MAX_SNAPSHOT_LINES", 3)
    assert env.importer.preview(HOLDINGS, pid, target, ADMIN).can_commit


# ------------------------------------------------------------------ F4-B5 and the statement balance


STATEMENT_PROFILE = """\
schema: 1
name: Invented tie statement
kind: cash
match: {headers: ["Date", "Concept", "Amount", "Balance"]}
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns:
  date: "Date"
  description: "Concept"
  amount: "Amount"
  balance: "Balance"
  currency: {const: "EUR"}
formats: {date: ["%d/%m/%Y"], decimal: ",", thousands: "."}
amount: {mode: signed}
types:
  source: description
  rules:
    - {starts_with: "Salary", type: contribution}
    - {starts_with: "Coffee", type: ignore}
cash: {opening_balance: none, balance_check: true}
"""

TIE_STATEMENT = (
    b"Date;Concept;Amount;Balance\n"
    b"01/03/2024;Salary invented;10,00;100,00\n"
    b"01/03/2024;Coffee;-10,00;90,00\n"
    b"01/03/2024;Salary bonus;5,00;95,00\n"
)


def test_last_balance_on_a_tie_is_the_last_row_of_the_file(env: Env, ids: dict[str, int]) -> None:
    pid = add_profile(env, STATEMENT_PROFILE)
    pv = env.importer.preview(TIE_STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert pv.can_commit
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        assert s.scalars(select(m.DeclaredPosition.value)).one() == D("95.00")


ALL_IGNORED = STATEMENT_PROFILE.replace("contribution}", "ignore}")


def test_a_statement_of_ignored_rows_commits_and_stores_only_its_balance(
    env: Env, ids: dict[str, int]
) -> None:
    pid = add_profile(env, ALL_IGNORED)
    pv = env.importer.preview(TIE_STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert pv.counts["ok"] == 0 and pv.counts["ignored"] == 3 and pv.can_commit
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.movements, result.cash_snapshots) == (0, 1)
    assert count(env, m.Movement) == 0 and count(env, m.PositionSnapshot) == 1
    env.importer.rollback(pv.batch_id, ADMIN)  # no reconciliation movements: allowed
    assert count(env, m.PositionSnapshot) == 0


def test_a_statement_of_ignored_rows_without_balance_is_still_empty(
    env: Env, ids: dict[str, int]
) -> None:
    profile = ALL_IGNORED.replace('  balance: "Balance"\n', "").replace(", balance_check: true", "")
    pid = add_profile(env, profile)
    data = b"Date;Concept;Amount\n01/03/2024;Coffee;-10,00\n"
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert pv.counts["ok"] == 0 and not pv.can_commit
