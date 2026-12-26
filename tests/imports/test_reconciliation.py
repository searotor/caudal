"""Reconciliation service: report, injected errors, adjust, review (phase 4 criteria 2 and 4)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.imports.reconciliation import (
    ADJUSTMENT_DESCRIPTION,
    Reconciler,
    ReconciliationError,
)
from tests.imports.recon_support import (
    ASOF,
    MT,
    add,
    extend_seed,
    lots,
    movements,
    snapshot,
    truthful_ledger,
    truthful_snapshots,
)
from tests.imports.service_support import ADMIN, VIEWER, Env, count

D = Decimal


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return extend_seed(env)


@pytest.fixture
def rec(env: Env) -> Reconciler:
    return Reconciler(env.factory)


# ------------------------------------------------------------------ report


def test_report_of_a_coherent_ledger_is_ok(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    truthful_ledger(env, ids)
    snaps = truthful_snapshots(env, ids)
    for snap_id in snaps.values():
        report = rec.report(snap_id)
        assert report.ok and all(x.status == "ok" for x in report.lines)
    assert rec.report(snaps["cash"]).as_of == ASOF


def test_tolerances_and_statuses(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    truthful_ledger(env, ids)
    inside = snapshot(env, ids["cash"], [{"value": D("750.01")}], as_of=date(2024, 3, 2))
    assert rec.report(inside).ok  # |dc| = 0.01 <= tolerance
    outside = snapshot(env, ids["cash"], [{"value": D("750.02")}], as_of=date(2024, 3, 3))
    report = rec.report(outside)
    assert not report.ok and report.lines[0].status == "diff"
    units_ok = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("10.001")}], as_of=date(2024, 3, 4)
    )
    assert rec.report(units_ok).ok  # |du| = 0.001 <= tolerance
    units_bad = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("10.002")}], as_of=date(2024, 3, 5)
    )
    assert not rec.report(units_bad).ok


def test_unknown_snapshot(rec: Reconciler) -> None:
    with pytest.raises(ReconciliationError) as exc:
        rec.report(999)
    assert exc.value.code == "E_SNAPSHOT_NOT_FOUND"


# ------------------------------------------------------------------ criterion 2


def _delete(env: Env, movement_id: int) -> None:
    with env.factory.begin() as s:
        row = s.get_one(m.Movement, movement_id)
        if row.transfer_peer_id is not None:
            s.get_one(m.Movement, row.transfer_peer_id).transfer_peer_id = None
            s.flush()
        s.delete(row)


def _invert_sign(env: Env, movement_id: int) -> None:
    with env.factory.begin() as s:
        row = s.get_one(m.Movement, movement_id)
        row.units = None if row.units is None else -row.units
        row.amount = -row.amount


def _duplicate(env: Env, movement_id: int) -> None:
    with env.factory.begin() as s:
        row = s.get_one(m.Movement, movement_id)
        s.add(
            m.Movement(
                account_id=row.account_id, instrument_id=row.instrument_id, type=row.type,
                trade_date=row.trade_date, seq=row.seq + 1, units=row.units, amount=row.amount,
                currency=row.currency, origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip


INJECTIONS: list[tuple[str, str, Callable[[Env, int], None], str]] = [
    ("deleted cash movement", "withdrawal", _delete, "cash"),
    ("deleted purchase", "buy2", _delete, "funds"),
    ("inverted sign of a purchase", "buy2", _invert_sign, "funds"),
    ("inverted sign of a cash movement", "withdrawal", _invert_sign, "cash"),
    ("duplicated purchase", "buy2", _duplicate, "funds"),
    ("duplicated cash movement", "contribution", _duplicate, "cash"),
    ("cash transfer without its incoming leg", "cash_in", _delete, "cash2"),
    ("securities transfer without its incoming leg", "sec_in", _delete, "funds2"),
    ("securities transfer without its outgoing leg", "sec_out", _delete, "funds"),
]


@pytest.mark.parametrize(
    ("name", "target", "inject", "affected"), INJECTIONS, ids=[i[0] for i in INJECTIONS]
)
def test_injected_errors_are_detected(
    env: Env,
    ids: dict[str, int],
    rec: Reconciler,
    name: str,
    target: str,
    inject: Callable[[Env, int], None],
    affected: str,
) -> None:
    moves = truthful_ledger(env, ids)
    snaps = truthful_snapshots(env, ids)
    assert all(rec.report(s).ok for s in snaps.values())  # baseline
    inject(env, moves[target])
    assert not rec.report(snaps[affected]).ok, name


# ------------------------------------------------------------------ adjust (criterion 4)


def test_adjust_settles_units_cash_missing_in_ledger_and_missing_in_file(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    truthful_ledger(env, ids)
    add(env, account=ids["funds"], instrument=ids["fc"], type=MT.BUY, day=date(2024, 2, 2),
        units=D("3"), amount=D("-9"))  # fmt: skip
    snap = snapshot(
        env,
        ids["funds"],
        [
            {"instrument": ids["fa"], "units": D("12"), "cost": D("24")},  # +2 with cost
            {"instrument": ids["fb"], "units": D("4"), "value": D("40")},  # missing_in_ledger
        ],
    )  # fc is held but not declared in a complete snapshot: missing_in_file
    before = rec.report(snap)
    assert {x.status for x in before.lines} == {"diff", "missing_in_ledger", "missing_in_file"}

    result = rec.adjust(snap, ADMIN)
    assert result.movements == 3 and result.estimated_cost == 1 and result.as_of == ASOF
    assert rec.report(snap).ok

    rows = [r for r in movements(env, ids["funds"]) if r.origin is m.MovementOrigin.RECONCILIATION]
    assert {r.type for r in rows} == {MT.ADJUSTMENT}
    assert {r.trade_date for r in rows} == {ASOF}
    assert {r.description for r in rows} == {ADJUSTMENT_DESCRIPTION}
    by_instrument = {r.instrument_id: r for r in rows}
    assert by_instrument[ids["fa"]].units == D("2") and by_instrument[ids["fa"]].cost_override == D(
        "4"
    )
    assert not by_instrument[ids["fa"]].cost_estimated  # declared cost: not estimated
    assert by_instrument[ids["fb"]].units == D("4") and by_instrument[ids["fb"]].cost_override == D(
        "40"
    )
    assert by_instrument[ids["fb"]].cost_estimated
    assert (
        by_instrument[ids["fc"]].units == D("-3") and by_instrument[ids["fc"]].cost_override is None
    )
    assert rec.estimated_cost_movements(ids["funds"]) == [by_instrument[ids["fb"]].id]
    # The retired units leave no gain: only the cost of the added lots is live.
    assert lots(env, ids["funds"], ids["fb"], ASOF) == [(D("4"), D("40"))]

    with pytest.raises(ReconciliationError) as exc:  # a second run has nothing to settle
        rec.adjust(snap, ADMIN)
    assert exc.value.code == "E_NOTHING_TO_ADJUST"


def test_adjust_cash(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    truthful_ledger(env, ids)
    snap = snapshot(env, ids["cash"], [{"value": D("800.50")}])
    result = rec.adjust(snap, ADMIN)
    assert result.movements == 1 and result.estimated_cost == 0
    (adj,) = [r for r in movements(env, ids["cash"]) if r.origin is m.MovementOrigin.RECONCILIATION]
    assert adj.amount == D("50.50") and adj.units is None and adj.instrument_id is None
    assert rec.report(snap).ok
    # A cash line declared without a cash pocket and a complete snapshot with cash not declared.
    other = snapshot(env, ids["cash"], [], as_of=date(2024, 4, 1))
    assert not rec.report(other).ok  # complete, cash 800.50 not declared: missing_in_file
    rec.adjust(other, ADMIN)
    assert rec.report(other).ok


def test_adjust_is_all_or_nothing_without_own_cash(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    truthful_ledger(env, ids)
    snap = snapshot(
        env, ids["funds"], [{"instrument": ids["fa"], "units": D("11")}, {"value": D("5")}]
    )
    before = count(env, m.Movement)
    with pytest.raises(ReconciliationError) as exc:
        rec.adjust(snap, ADMIN)
    assert exc.value.code == "E_CASH_NOT_TRACKED"
    assert count(env, m.Movement) == before


def test_adjust_needs_an_admin_and_audits_without_values(
    env: Env, ids: dict[str, int], rec: Reconciler
) -> None:
    truthful_ledger(env, ids)
    snap = snapshot(env, ids["cash"], [{"value": D("123.45")}])
    with pytest.raises(PermissionError):
        rec.adjust(snap, VIEWER)
    assert count(env, m.Movement) == 9
    rec.adjust(snap, ADMIN)
    with env.factory() as s:
        row = s.scalars(
            select(m.AuditLog).where(m.AuditLog.action == "reconciliation.adjust")
        ).one()
        assert (row.object_type, row.object_id) == ("position_snapshot", snap)
        assert json.loads(row.detail or "{}") == {"estimated": 0, "movements": 1}
        created = s.scalar(
            select(func.count())
            .select_from(m.AuditLog)
            .where(m.AuditLog.action == "movement.create", m.AuditLog.actor_id == ADMIN.id)
        )
        assert created == 1  # the mechanical audit of the new movement (ids and columns only)


def test_adjust_invalidates_the_cache(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    truthful_ledger(env, ids)
    with env.factory.begin() as s:
        s.add(m.DailyAccountValue(account_id=ids["cash"], on_date=date(2024, 3, 5),
                                  value_base=D("1"), cost_base=D("1"), flags=0))  # fmt: skip
        s.add(m.DailyAccountValue(account_id=ids["cash"], on_date=date(2024, 2, 5),
                                  value_base=D("1"), cost_base=D("1"), flags=0))  # fmt: skip
    rec.adjust(snapshot(env, ids["cash"], [{"value": D("1")}]), ADMIN)
    with env.factory() as s:
        days = list(s.scalars(select(m.DailyAccountValue.on_date)))
    assert days == [date(2024, 2, 5)]  # from as_of on, the cache is gone


# ------------------------------------------------------------------ review and overview


def test_review_and_overview(env: Env, ids: dict[str, int], rec: Reconciler) -> None:
    truthful_ledger(env, ids)
    good = snapshot(env, ids["cash2"], [{"value": D("200")}])
    bad = snapshot(env, ids["cash"], [{"value": D("1")}])
    older = snapshot(env, ids["cash"], [{"value": D("999")}], as_of=date(2024, 2, 1))
    status = {s.account_id: s for s in rec.overview()}
    assert status[ids["cash2"]].status == "ok" and status[ids["cash2"]].snapshot_id == good
    assert status[ids["cash"]].snapshot_id == bad  # the latest by date
    assert status[ids["cash"]].status == "diff" and status[ids["cash"]].diff_lines == 1
    assert older not in {s.snapshot_id for s in status.values()}

    with pytest.raises(PermissionError):
        rec.review(bad, VIEWER)
    rec.review(bad, ADMIN)
    rec.review(bad, ADMIN)  # idempotent: no second audit row
    assert {s.account_id: s for s in rec.overview([ids["cash"]])}[ids["cash"]].status == "reviewed"
    with env.factory() as s:
        row = s.get_one(m.PositionSnapshot, bad)
        assert row.reviewed_at is not None
        n = s.scalar(
            select(func.count())
            .select_from(m.AuditLog)
            .where(m.AuditLog.action == "reconciliation.review")
        )
        assert n == 1
    assert not rec.report(bad).ok  # the differences stay: reviewing does not hide them
    with pytest.raises(ReconciliationError):
        rec.review(999, ADMIN)
