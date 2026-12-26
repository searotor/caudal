"""Opening position from a snapshot (SPEC 6.3 step 3, phase 4 criterion 5 at service level)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import models as m
from app.imports.reconciliation import (
    COST_ESTIMATED,
    Reconciler,
    ReconciliationError,
)
from tests.imports.recon_support import ASOF, MT, add, extend_seed, lots, movements, snapshot
from tests.imports.service_support import ADMIN, VIEWER, Env, count

D = Decimal


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return extend_seed(env)


@pytest.fixture
def rec(env: Env) -> Reconciler:
    return Reconciler(env.factory)


def _opening_rows(env: Env, account: int) -> list[m.Movement]:
    return [r for r in movements(env, account) if r.reconciliation_kind == "opening"]


def test_opening_with_declared_cost_is_exact(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(
        env,
        ids["funds"],
        [
            {"instrument": ids["fa"], "units": D("10"), "cost": D("48.25"), "value": D("60")},
            {"instrument": ids["fb"], "units": D("4"), "cost": D("40")},
        ],
    )
    result = rec.use_as_opening(snap, ADMIN)
    assert (result.movements, result.estimated_cost, result.skipped_lines) == (2, 0, 0)
    rows = _opening_rows(env, ids["funds"])
    assert {r.origin for r in rows} == {m.MovementOrigin.RECONCILIATION}
    assert {r.type for r in rows} == {MT.ADJUSTMENT} and {r.trade_date for r in rows} == {ASOF}
    assert {r.cost_override for r in rows} == {D("48.25"), D("40")}
    assert not any(r.cost_estimated for r in rows)  # no W_OPENING_COST_ESTIMATED
    assert rec.estimated_cost_movements(ids["funds"]) == []
    assert lots(env, ids["funds"], ids["fa"], ASOF) == [(D("10"), D("48.25"))]
    assert rec.report(snap).ok  # the opening makes the snapshot reconcile


def test_opening_without_cost_is_estimated_and_flagged(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    with env.factory.begin() as s:
        s.add(m.Price(instrument_id=ids["fb"], on_date=date(2024, 2, 28), price=D("12.5"),
                      currency="EUR", source=m.PriceSourceKind.MANUAL))  # fmt: skip
    snap = snapshot(
        env,
        ids["funds"],
        [
            {"instrument": ids["fa"], "units": D("10"), "value": D("60")},  # declared value
            {"instrument": ids["fb"], "units": D("4")},  # units x last price = 50
        ],
    )
    result = rec.use_as_opening(snap, ADMIN)
    assert result.estimated_cost == 2
    assert lots(env, ids["funds"], ids["fa"], ASOF) == [(D("10"), D("60"))]
    assert lots(env, ids["funds"], ids["fb"], ASOF) == [(D("4"), D("50"))]
    assert {r.cost_estimated for r in _opening_rows(env, ids["funds"])} == {True}
    assert COST_ESTIMATED == "W_OPENING_COST_ESTIMATED"
    assert len(rec.estimated_cost_movements(ids["funds"])) == 2  # the warning is permanent


def test_opening_cash_line_and_value_only_lines(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    snap = snapshot(
        env,
        ids["cash"],
        [
            {"value": D("321.5")},
            {"instrument": ids["fa"], "value": D("9")},
            {"currency": "USD", "value": D("0")},
        ],
    )  # a value-only instrument line and a zero cash line cannot open anything
    result = rec.use_as_opening(snap, ADMIN)
    assert (result.movements, result.skipped_lines) == (1, 2)
    (row,) = _opening_rows(env, ids["cash"])
    assert row.amount == D("321.5") and row.instrument_id is None and row.units is None
    assert rec.estimated_cost_movements(ids["cash"]) == []  # a cash line carries no cost


def test_opening_refused_with_earlier_movements_and_writes_nothing(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 2, 29),
        units=D("1"), amount=D("-5"))  # fmt: skip
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10")},
                                        {"instrument": ids["fb"], "units": D("4")}])  # fmt: skip
    before = count(env, m.Movement)
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(snap, ADMIN)
    assert exc.value.code == "E_OPENING_EARLIER_MOVEMENTS"
    assert count(env, m.Movement) == before  # no partial writes
    # Only the accounts without earlier movements open: the other one still can.
    other = snapshot(env, ids["funds2"], [{"instrument": ids["fa"], "units": D("2")}])
    assert rec.use_as_opening(other, ADMIN).movements == 1


def test_movements_after_or_on_the_cut_date_do_not_block(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=ASOF,
        units=D("1"), amount=D("-5"))  # fmt: skip
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 3, 9),
        units=D("2"), amount=D("-10"))  # fmt: skip
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10"),
                                         "cost": D("50")}])  # fmt: skip
    result = rec.use_as_opening(snap, ADMIN)
    assert result.same_day_movements == 1
    assert result.movements == 1
    # Declared 10 at the close of f0, 1 already bought on f0: the opening is the delta (9) with
    # the declared cost prorated (45), not 10 on top (the double count of the review).
    (row,) = _opening_rows(env, ids["funds"])
    assert (row.units, row.cost_override) == (D("9"), D("45"))
    live = lots(env, ids["funds"], ids["fa"], date(2024, 3, 9))
    assert (D("9"), D("45")) in live  # the opening lot, plus the f0 and the later purchases
    assert sum(u for u, _ in live) == D("12")  # 10 at f0 + 2 bought on 2024-03-09


def test_report_is_ok_after_opening_with_same_day_movement(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=ASOF, amount=D("100"))
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=ASOF,
        units=D("1"), amount=D("-5"))  # fmt: skip
    funds = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10"),
                                          "value": D("60")}])  # fmt: skip
    cash = snapshot(env, ids["cash"], [{"value": D("350")}])
    assert not rec.report(funds).ok and not rec.report(cash).ok
    assert rec.use_as_opening(funds, ADMIN).movements == 1
    assert rec.use_as_opening(cash, ADMIN).movements == 1
    assert rec.report(funds).ok and rec.report(cash).ok
    (row,) = _opening_rows(env, ids["cash"])
    assert row.amount == D("250")  # declared 350 - 100 already contributed on f0


def test_a_second_opening_is_refused(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    first = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10")}])
    rec.use_as_opening(first, ADMIN)
    again = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("11")}],
                     as_of=date(2024, 3, 2))  # fmt: skip
    earlier = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("9")}],
                       as_of=date(2024, 2, 1))  # fmt: skip
    n = count(env, m.Movement)
    for snap_id in (first, again, earlier):
        with pytest.raises(ReconciliationError) as exc:
            rec.use_as_opening(snap_id, ADMIN)
        assert exc.value.code in ("E_OPENING_EXISTS", "E_OPENING_EARLIER_MOVEMENTS")
    # The same date, again: the idempotency guard (not the earlier-movements one) answers.
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(first, ADMIN)
    assert exc.value.code == "E_OPENING_EXISTS"
    assert count(env, m.Movement) == n


def test_opening_other_refusals(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    with pytest.raises(PermissionError):
        rec.use_as_opening(1, VIEWER)
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(999, ADMIN)
    assert exc.value.code == "E_SNAPSHOT_NOT_FOUND"
    empty = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "value": D("5")}])
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(empty, ADMIN)
    assert exc.value.code == "E_NOTHING_TO_OPEN"
    cash_in_funds = snapshot(env, ids["funds"], [{"value": D("5")}], as_of=date(2024, 3, 5))
    with pytest.raises(ReconciliationError) as exc:
        rec.use_as_opening(cash_in_funds, ADMIN)
    assert exc.value.code == "E_CASH_NOT_TRACKED"
    assert count(env, m.Movement) == 0


def test_opening_audit_has_counts_only(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    snap = snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D("10")}])
    rec.use_as_opening(snap, ADMIN)
    with env.factory() as s:
        row = s.scalars(
            select(m.AuditLog).where(m.AuditLog.action == "reconciliation.opening")
        ).one()
    assert row.detail == '{"estimated":1,"movements":1}' and row.object_id == snap


def test_a_line_in_another_currency_without_fx_writes_nothing(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    usd = snapshot(
        env,
        ids["funds"],
        [
            {"instrument": ids["fa"], "units": D("4"), "cost": D("40"), "currency": "USD"},
            {"instrument": ids["fb"], "units": D("2"), "cost": D("10")},
        ],
    )  # the second line is fine: all or nothing
    before = count(env, m.Movement)
    audits = count(env, m.AuditLog)
    for action in (rec.use_as_opening, rec.adjust):
        with pytest.raises(ReconciliationError) as exc:
            action(usd, ADMIN)
        assert exc.value.code == "E_FX_MISSING"
    assert count(env, m.Movement) == before and count(env, m.AuditLog) == audits
