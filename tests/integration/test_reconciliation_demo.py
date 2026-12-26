"""Phase 4 end to end on the demo: reconciliation (SPEC 13, criteria 1, 2 and 4).

The whole demo is imported with the real pipeline into one database (`baseline`, see
`recon_world` for how the cash statements and the operations files are combined). Injected errors
are applied to private copies of that database.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc import Calculator
from app.core.calc.flags import Flag
from app.core.calc.model import ReconciliationReport
from app.core.types import Actor, Role, Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.reconciliation import E_NOTHING_TO_ADJUST, Reconciler, ReconciliationError
from tests.integration.recon_world import (
    BANK_STATEMENTS,
    POSITIONS,
    STATEMENTS,
    Baseline,
    clone_database,
    expected_import,
)

ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
UNITS_TOL = Decimal("0.001")
CASH_TOL = Decimal("0.01")
ACCOUNTS = (1, 2, 3, 4, 5, 6)  # 6 = the credit card of phase 4b
ZERO = Decimal(0)


def _declared_vs_computed(
    report: ReconciliationReport,
) -> tuple[dict[int, tuple[Decimal, Decimal]], tuple[Decimal, Decimal] | None]:
    """(units by instrument id, cash) as (declared, computed); a missing side counts as 0."""
    units: dict[int, tuple[Decimal, Decimal]] = {}
    cash: tuple[Decimal, Decimal] | None = None
    for line in report.lines:
        if line.instrument_id is None:
            cash = (line.declared_cash or ZERO, line.computed_cash or ZERO)
        else:
            units[line.instrument_id] = (
                line.declared_units or ZERO,
                line.computed_units or ZERO,
            )
    return units, cash


# ---------------------------------------------------------------- criterion 1


def test_every_cash_account_has_a_statement_with_balance(baseline: Baseline) -> None:
    """Criterion 1: an extract with a balance column for each account with cash (from the data)."""
    out = baseline.world.out
    with baseline.world.factory() as s:
        cash_accounts = set(
            s.scalars(select(m.Account.id).where(m.Account.cash_tracking.is_(True)))
        ) & set(ACCOUNTS)
    names = list(BANK_STATEMENTS) + [name for name, _p, _t in STATEMENTS]
    covered = {expected_import(out, n)["last_balance"]["account_id"] for n in names}
    assert covered == cash_accounts == set(ACCOUNTS)
    # one snapshot per statement came from a cash batch and one per account per positions date
    from_statement = [x for x in baseline.snaps if x.from_statement]
    assert sorted(x.account_id for x in from_statement) == sorted(ACCOUNTS)
    assert len(baseline.snaps) == len(ACCOUNTS) * (1 + len(POSITIONS))
    assert {x.as_of for x in baseline.snaps if not x.from_statement} == {
        date(2024, 12, 31),
        date(2025, 12, 31),
    }


def test_every_snapshot_reconciles_within_tolerance(baseline: Baseline) -> None:
    """Criterion 1: all accounts reconcile, |du| <= 0.001 and |dc| <= 0.01, at every date."""
    rec = Reconciler(baseline.world.factory)
    for snap in baseline.snaps:
        report = rec.report(snap.id)
        assert report.ok, (snap.id, snap.account_id, snap.as_of)
        units, cash = _declared_vs_computed(report)
        for declared, computed in units.values():
            assert abs(declared - computed) <= UNITS_TOL
        assert cash is not None, "every snapshot declares the cash of its account"
        assert abs(cash[0] - cash[1]) <= CASH_TOL
        assert all(x.status == "ok" for x in report.lines)
    assert {x.status for x in rec.overview()} == {"ok"}


def test_cash_statement_snapshots_match_last_balance(baseline: Baseline) -> None:
    """The last balance of each statement is the snapshot of the account, and it reconciles."""
    w = baseline.world
    rec = Reconciler(w.factory)
    names = list(BANK_STATEMENTS) + [name for name, _p, _t in STATEMENTS]
    by_account = {x.account_id: x for x in baseline.snaps if x.from_statement}
    for name in names:
        exp = expected_import(w.out, name)["last_balance"]
        snap = by_account[exp["account_id"]]
        assert snap.as_of == date.fromisoformat(exp["date"]), name
        units, cash = _declared_vs_computed(rec.report(snap.id))
        assert units == {}, "a statement declares cash only"
        assert cash == (Decimal(exp["amount"]), Decimal(exp["amount"])), name


@pytest.mark.parametrize("name", [n for n, _p, _t in POSITIONS])
def test_positions_match_the_expected_reconciliation(baseline: Baseline, name: str) -> None:
    """The declared and computed values equal those of the expected `reconciliation` blocks."""
    w = baseline.world
    exp = expected_import(w.out, name)
    as_of = date.fromisoformat(exp["as_of"])
    assert exp["reconciliation"]["tolerance"] == {"units": "0.001", "cash": "0.01"}
    rec = Reconciler(w.factory)
    snaps = {x.account_id: x for x in baseline.snaps if x.as_of == as_of and not x.from_statement}
    assert sorted(snaps) == sorted(ACCOUNTS)
    for acc in exp["reconciliation"]["accounts"]:
        report = rec.report(snaps[acc["account_id"]].id)
        units, cash = _declared_vs_computed(report)
        assert report.ok
        assert acc["cash"]["ok"] is True
        assert cash is not None
        assert cash[0] == Decimal(acc["cash"]["declared"])
        assert abs(cash[1] - Decimal(acc["cash"]["calculated"])) <= CASH_TOL
        want = {w.isins[u["isin"]]: u for u in acc["units"]}
        assert set(units) == set(want)
        for instrument_id, (declared, computed) in units.items():
            assert declared == Decimal(want[instrument_id]["declared"])
            assert abs(computed - Decimal(want[instrument_id]["calculated"])) <= UNITS_TOL
            assert want[instrument_id]["ok"] is True


# ---------------------------------------------------------------- criterion 2: injected errors

SINCE = date(2023, 3, 1)  # the injected movement is always before the 2024-12-31 snapshots


def _pick(s: Session, account_id: int, *, types: tuple[str, ...] | None = None) -> m.Movement:
    """The first suitable movement of the account from `SINCE` (deterministic)."""
    stmt = select(m.Movement).where(
        m.Movement.account_id == account_id,
        m.Movement.trade_date >= SINCE,
        m.Movement.trade_date < date(2024, 12, 1),
    )
    if types is not None:
        stmt = stmt.where(m.Movement.type.in_(types))
    else:
        stmt = stmt.where(m.Movement.type.not_in(("transfer_in", "transfer_out")))
    for row in s.scalars(stmt.order_by(m.Movement.trade_date, m.Movement.seq, m.Movement.id)):
        if row.amount != 0:
            return row
    raise AssertionError("no candidate movement in the demo")


def _target(s: Session, account_id: int) -> m.Movement:
    """A buy for accounts that hold units (so a units line is affected), else any cash effect."""
    if account_id in (4, 5):
        return _pick(s, account_id, types=("buy",))
    return _pick(s, account_id)


def _inject(factory: sessionmaker[Session], kind: str, account_id: int) -> tuple[date, int | None]:
    """Apply one error to the account; returns (date of the error, affected instrument or None)."""
    with factory.begin() as s:
        if kind == "unpaired_leg":
            row = _pick(s, account_id, types=("transfer_in", "transfer_out"))
            assert row.transfer_peer_id is not None
        else:
            row = _target(s, account_id)
        on, instrument_id = row.trade_date, row.instrument_id
        if kind in ("delete", "unpaired_leg"):
            s.delete(row)
        elif kind == "invert_sign":
            row.amount = -row.amount  # the sign of the cash effect only; the units stay valid
        elif kind == "duplicate":
            s.add(
                m.Movement(
                    account_id=row.account_id,
                    instrument_id=row.instrument_id,
                    type=row.type,
                    trade_date=row.trade_date,
                    seq=row.seq + 1000,
                    units=row.units,
                    price=row.price,
                    amount=row.amount,
                    currency=row.currency,
                    amount_base=row.amount_base,
                    fee=row.fee,
                    tax=row.tax,
                    cost_override=row.cost_override,
                    description=row.description,
                    external_id=row.external_id,
                    origin=row.origin,
                )
            )
        else:  # pragma: no cover
            raise AssertionError(kind)
    return on, instrument_id


CASES = [
    (kind, account)
    for kind in ("delete", "invert_sign", "duplicate", "unpaired_leg")
    for account in ACCOUNTS
    # only accounts 1, 4, 5 and 6 (the card settlements) take part in transfers with a peer
    if kind != "unpaired_leg" or account in (1, 4, 5, 6)
]


@pytest.mark.parametrize(("kind", "account"), CASES)
def test_injected_error_is_detected(
    baseline: Baseline, tmp_path: Path, kind: str, account: int
) -> None:
    """Criterion 2: each injected error makes every later snapshot of the account fail."""
    factory = clone_database(baseline, tmp_path / f"{kind}-{account}.db")
    on, instrument_id = _inject(factory, kind, account)
    rec = Reconciler(factory)
    mine = [x for x in baseline.snaps if x.account_id == account]
    later = [x for x in mine if x.as_of >= on]
    assert len(later) >= 3  # the statement and the two positions dates
    for snap in later:
        report = rec.report(snap.id)
        assert not report.ok, (kind, account, snap.as_of)
        assert any(x.status != "ok" for x in report.lines)
        if (
            instrument_id is not None
            and kind in ("delete", "duplicate")
            and not snap.from_statement
        ):
            # a buy added or removed shows in the units of its instrument (positions files only;
            # a statement declares cash alone)
            line = next(x for x in report.lines if x.instrument_id == instrument_id)
            assert line.status == "diff"
    # the other accounts keep reconciling (the error is not smeared), except the peer of a leg
    for snap in baseline.snaps:
        if snap.account_id != account and kind != "unpaired_leg":
            assert rec.report(snap.id).ok


@pytest.mark.parametrize(("kind", "account"), CASES)
def test_adjust_settles_the_injected_error(
    baseline: Baseline, tmp_path: Path, kind: str, account: int
) -> None:
    """Criterion 4: an adjustment created from the reconciliation leaves the account reconciled."""
    factory = clone_database(baseline, tmp_path / f"adj-{kind}-{account}.db")
    _inject(factory, kind, account)
    rec = Reconciler(factory)
    latest = max(
        (x for x in baseline.snaps if x.account_id == account), key=lambda x: (x.as_of, x.id)
    )
    assert not rec.report(latest.id).ok
    result = rec.adjust(latest.id, ADMIN)
    assert result.movements >= 1
    assert result.account_id == account
    assert rec.report(latest.id).ok
    assert [x.status for x in rec.overview([account])] == ["ok"]
    with factory() as s:  # (the bank statements' opening balances are `profile` adjustments)
        written = s.scalar(
            select(func.count())
            .select_from(m.Movement)
            .where(
                m.Movement.account_id == account,
                m.Movement.type == "adjustment",
                m.Movement.origin == m.MovementOrigin.RECONCILIATION,
            )
        )
    assert written == result.movements
    with pytest.raises(ReconciliationError) as stop:  # nothing is left to adjust
        rec.adjust(latest.id, ADMIN)
    assert stop.value.code == E_NOTHING_TO_ADJUST


def test_a_transfer_with_both_legs_but_no_link_is_flagged_by_the_engine(
    baseline: Baseline, tmp_path: Path
) -> None:
    """Criterion 2, the unpaired transfer.

    When both legs exist and only the link between them is lost, the amounts still add up, so
    the reconciliation cannot see it, by design (it compares declared with computed balances).
    The engine does: the cash pocket is flagged `UNPAIRED_TRANSFER` (SPEC 5.2) and the legs are
    then external flows. A removed leg, instead, is caught by the reconciliation (the tests above).
    """
    factory = clone_database(baseline, tmp_path / "unlinked.db")
    with factory.begin() as s:
        out_leg = s.scalars(
            select(m.Movement)
            .where(
                m.Movement.account_id == 1,
                m.Movement.type == "transfer_out",
                m.Movement.transfer_peer_id.is_not(None),
                m.Movement.trade_date >= SINCE,
            )
            .order_by(m.Movement.trade_date, m.Movement.id)
        ).first()
        assert out_leg is not None
        in_leg = s.get_one(m.Movement, out_leg.transfer_peer_id)
        legs = (out_leg.account_id, in_leg.account_id)
        on = out_leg.trade_date
        out_leg.transfer_peer_id = None
        s.flush()
        in_leg.transfer_peer_id = None
    rec = Reconciler(factory)
    for snap in baseline.snaps:  # the reconciler cannot see it: every balance is still right
        assert rec.report(snap.id).ok
    end = date(2025, 12, 31)
    calc = Calculator(SqlLedgerRepository(factory).load(end))
    for account_id in legs:
        flags = Flag(0)
        for h in calc.holdings(Scope(ScopeKind.ACCOUNT, account_id), end):
            flags |= Flag(h.flags)
        assert Flag.UNPAIRED_TRANSFER in flags, (account_id, on)
    # and before the change the engine raised no such flag on those accounts
    clean = Calculator(SqlLedgerRepository(baseline.world.factory).load(end))
    for account_id in legs:
        flags = Flag(0)
        for h in clean.holdings(Scope(ScopeKind.ACCOUNT, account_id), end):
            flags |= Flag(h.flags)
        assert Flag.UNPAIRED_TRANSFER not in flags


# ---------------------------------------------------------------- criterion 3 on the demo


def test_one_flipped_sign_in_the_demo_statement_is_one_balance_mismatch(
    phase4_demo: Path, tmp_path: Path
) -> None:
    """Flip the sign of one amount of `fondos_gestora_efectivo.csv`: one E_BALANCE_MISMATCH."""
    from app.imports.types import ImportTarget
    from tests.integration.test_demo_imports import _make_world

    world = next(_make_world(phase4_demo, tmp_path))
    name, profile, target = "fondos_gestora_efectivo.csv", "fondos_gestora_efectivo_csv.yaml", 4
    original = (phase4_demo / name).read_bytes()
    lines = original.decode("utf-8").split("\r\n" if b"\r\n" in original else "\n")
    flipped = 3  # the third data line: a subscription, a negative amount
    cells = lines[flipped].split(";")
    assert cells[4].startswith("-")
    cells[4] = cells[4][1:]
    lines[flipped] = ";".join(cells)
    sep = "\r\n" if b"\r\n" in original else "\n"
    changed = sep.join(lines).encode("utf-8")
    assert changed != original

    def preview(data: bytes) -> list[tuple[str, int | None]]:
        pv = world.inline.preview(
            data, world.profiles[profile], ImportTarget(account_id=target), ADMIN, file_name=name
        )
        return [(i.code, i.ref.row) for i in pv.issues if i.code == "E_BALANCE_MISMATCH"]

    assert preview(original) == []
    found = preview(changed)
    assert len(found) == 1
    assert found[0][1] == flipped + 1  # file row (the header is row 1)
