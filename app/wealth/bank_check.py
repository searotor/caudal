"""Checking a portfolio with the bank, with or without a file.

``BankCheck`` answers three questions about one account: when it was last checked against the
bank and with what result, whether the internal figures are consistent (a review that needs
nothing from the bank), and it stores the figures the user reads on the bank's screen as a
manual position snapshot, compared like the one of a file (SPEC 5.7). ``accept`` stores
Caudal's own units as the bank's, all at once, marked as such (``accepted_bulk``), without
replacing a figure the user typed.

Only an ``admin`` writes. Nothing here logs amounts or names.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc import Calculator, Flag, NegativeUnits
from app.core.calc.cashflow import add_months
from app.core.calc.model import FxMissing, Ledger
from app.core.calc.numeric import MONEY_SCALE, UNITS_SCALE, ZERO, q
from app.core.roles import require_admin, require_viewer
from app.core.types import Actor, Scope, ScopeKind
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.repository import DateBasis, SqlLedgerRepository
from app.imports.matches import MatchService
from app.imports.reconciliation import Reconciler, ReconciliationError, SnapshotStatus
from app.logging import log_event
from app.prices.settings import stale_price_days

_log = logging.getLogger("caudal.reconciliation")

REMINDER_KEY: Final = "bank_check_months"
REMINDER_DEFAULT: Final = 3
REMINDER_MAX: Final = 24
MATCH_WINDOW_DAYS: Final = 365  # the default window of "Possible transfers"
CHECK_MIN_DATE: Final = date(1900, 1, 1)

E_CHECK_EMPTY: Final = "E_CHECK_EMPTY"
E_CHECK_DATE: Final = "E_CHECK_DATE"
E_CHECK_INSTRUMENT: Final = "E_CHECK_INSTRUMENT"
E_CHECK_CHANGED: Final = "E_CHECK_CHANGED"


def reminder_months(session: Session) -> int:
    """Months after which a check with the bank is old; 0 = no reminder."""
    row = session.get(m.Setting, REMINDER_KEY)
    if row is None:
        return REMINDER_DEFAULT
    try:
        value = int(row.value)
    except ValueError:
        return REMINDER_DEFAULT
    return value if 0 <= value <= REMINDER_MAX else REMINDER_DEFAULT


def is_overdue(checked_on: date | None, today: date, months: int) -> bool:
    if months <= 0:
        return False
    return checked_on is None or add_months(checked_on, months) < today


@dataclass(frozen=True, slots=True)
class CashDifference:
    currency: str
    amount: Decimal  # bank minus Caudal


@dataclass(frozen=True, slots=True)
class LastCheck:
    snapshot_id: int | None
    as_of: date | None
    status: str | None  # ok, reviewed, diff, fx_missing
    cash: tuple[CashDifference, ...]
    units_off: int  # instruments whose units do not match
    overdue: bool
    manual: bool = False
    accepted_bulk: int = 0  # unit figures accepted from Caudal's calculation


@dataclass(frozen=True, slots=True)
class Accepted:
    snapshot_id: int
    accepted: int  # rows filled with Caudal's units
    kept: int  # figures the user typed that differ from Caudal's, left as typed


@dataclass(frozen=True, slots=True)
class Finding:
    """One line of the internal review. ``count`` 0 means that this check found nothing."""

    code: str  # negative_units, unmatched_transfers, charged_twice, duplicates,
    #            missing_prices, old_prices, statement, stored_values
    count: int


class BankCheck:
    def __init__(
        self,
        factory: sessionmaker[Session],
        reconciler: Reconciler,
        matches: MatchService,
        *,
        today: Callable[[], date],
    ) -> None:
        self._factory = factory
        self._reconciler = reconciler
        self._matches = matches
        self._today = today
        self._repo = SqlLedgerRepository(factory)

    # ------------------------------------------------------------------ last check

    def months(self) -> int:
        with self._factory() as session:
            return reminder_months(session)

    def last(self, account_id: int, actor: Actor) -> LastCheck:
        require_viewer(actor)
        today, months = self._today(), self.months()
        found = self._reconciler.overview([account_id])
        if not found:
            return LastCheck(None, None, None, (), 0, is_overdue(None, today, months))
        status: SnapshotStatus = found[0]
        cash: list[CashDifference] = []
        units_off = 0
        if status.status in ("diff", "reviewed"):
            for line in self._reconciler.report(status.snapshot_id).lines:
                if line.status == "ok":
                    continue
                if line.instrument_id is not None:
                    units_off += 1
                else:
                    delta = q(
                        (line.declared_cash or ZERO) - (line.computed_cash or ZERO), MONEY_SCALE
                    )
                    cash.append(CashDifference(line.currency, delta))
        return LastCheck(
            status.snapshot_id,
            status.as_of,
            status.status,
            tuple(cash),
            units_off,
            is_overdue(status.as_of, today, months),
            status.manual,
            len(self.accepted_instruments(status.snapshot_id, actor)) if status.manual else 0,
        )

    def accepted_instruments(self, snapshot_id: int, actor: Actor) -> frozenset[int]:
        """Instruments of the snapshot whose units were accepted in bulk."""
        require_viewer(actor)
        with self._factory() as session:
            return frozenset(
                i
                for i in session.scalars(
                    select(m.DeclaredPosition.instrument_id).where(
                        m.DeclaredPosition.snapshot_id == snapshot_id,
                        m.DeclaredPosition.accepted_bulk.is_(True),
                    )
                )
                if i is not None
            )

    def is_manual(self, snapshot_id: int, actor: Actor) -> bool:
        """Whether the figures were typed by hand: no imported file is behind them."""
        require_viewer(actor)
        with self._factory() as session:
            row = session.get(m.PositionSnapshot, snapshot_id)
            return row is not None and row.import_batch_id is None

    # ------------------------------------------------------------------ internal review

    def _calculator(
        self, account_id: int, as_of: date, dates: DateBasis = "movement"
    ) -> tuple[Ledger, Calculator]:
        """The ledger of the account and its calculator, shared by the review and the form, kept
        until the next write. ``dates="value"`` gives the balance that the account shows."""

        def build() -> tuple[Ledger, Calculator]:
            ledger = self._repo.load(as_of, frozenset({account_id}), dates=dates)
            with self._factory() as session:
                stale = stale_price_days(session)
            return ledger, Calculator(ledger, stale_price_days=stale)

        return self._reconciler.calculators.get((account_id, as_of, dates), build)

    def review(self, account_id: int, actor: Actor) -> list[Finding] | None:
        """The checks that need nothing from the bank. None: an exchange rate is missing."""
        require_viewer(actor)
        today = self._today()
        try:
            _ledger, calc = self._calculator(account_id, today)
            holdings = calc.holdings(Scope(ScopeKind.ACCOUNT, account_id), today)
            positions = [h for h in holdings if h.instrument_id is not None]
            pending = self._matches.pending_items(
                actor, start=today - timedelta(days=MATCH_WINDOW_DAYS), end=today
            )
            with self._factory() as session:
                own = set(
                    session.scalars(
                        select(m.Movement.id).where(m.Movement.account_id == account_id)
                    )
                )
                duplicates = _duplicates(session, account_id)
                # the stored daily values count each movement on its value date
                _by_value, valued = self._calculator(account_id, today, "value")
                stored = _stored_values(session, account_id, valued)
            mine = [x for x in pending if own.intersection(x.movement_ids)]
            checked = self._reconciler.overview([account_id])
        except FxMissing:
            return None
        except NegativeUnits:  # nothing else can be computed until this is solved
            return [Finding("negative_units", 1)]
        unpaired = any(h.flags & Flag.UNPAIRED_TRANSFER for h in holdings)
        transfers = sum(1 for x in mine if x.kind != "charge")
        return [
            Finding(
                "negative_units", sum(1 for h in positions if h.units is not None and h.units < 0)
            ),
            Finding("unmatched_transfers", transfers or int(unpaired)),
            Finding("charged_twice", sum(1 for x in mine if x.kind == "charge")),
            Finding("duplicates", duplicates),
            Finding("missing_prices", sum(1 for h in positions if h.flags & Flag.UNPRICED)),
            Finding("old_prices", sum(1 for h in positions if h.flags & Flag.STALE_PRICE)),
            Finding("statement", sum(x.diff_lines for x in checked if x.status == "diff")),
            Finding("stored_values", stored),
        ]

    # ------------------------------------------------------------------ the bank's figures

    def form(self, account_id: int, actor: Actor) -> dict[str, Any]:
        """What Caudal computes today, to be compared with the bank's screen."""
        require_viewer(actor)
        today = self._today()
        ledger, calc = self._calculator(account_id, today)
        info = ledger.accounts.get(account_id)
        own_cash = info is not None and info.cash_tracking and info.settlement_account_id is None
        units = self._positions(account_id, today)
        # in the currency of the account: what ``record`` stores and the comparison reads
        cash = booked = ZERO
        if info and own_cash:
            _by_value, valued = self._calculator(account_id, today, "value")
            cash = valued.cash_balance(account_id, info.currency, today)
            booked = calc.cash_balance(account_id, info.currency, today)
        return {
            "date": today,
            "positions": units,
            "own_cash": own_cash,
            "cash": cash,  # the balance that the account shows, by value date
            "cash_booked": booked,  # by movement date; a typed balance may be either
        }

    def _positions(self, account_id: int, as_of: date) -> list[dict[str, Any]]:
        _ledger, calc = self._calculator(account_id, as_of)
        return [
            {"instrument_id": h.instrument_id, "units": h.units}
            for h in calc.holdings(Scope(ScopeKind.ACCOUNT, account_id), as_of)
            if h.instrument_id is not None and h.units is not None and h.units != 0
        ]

    def record(
        self,
        account_id: int,
        as_of: date,
        actor: Actor,
        *,
        cash: Decimal | None,
        units: Mapping[int, Decimal],
    ) -> int:
        """Store the bank's figures as the manual snapshot of ``(account, as_of)`` (replacing an
        earlier one of the same day) and return its id. A figure left empty is not compared."""
        require_admin(actor)
        if not CHECK_MIN_DATE <= as_of <= self._today():
            raise ReconciliationError(E_CHECK_DATE)
        if cash is None and not units:
            raise ReconciliationError(E_CHECK_EMPTY)
        with acting_as(actor), self._factory.begin() as session:
            account = _account(session, account_id)
            rows = {i: (held, False) for i, held in units.items()}
            snap = _open_snapshot(session, account_id, as_of)
            snapshot_id = snap.id
            _store(session, account, snap, cash, rows)
        log_event(_log, logging.INFO, "reconciliation.manual", snapshot_id=snapshot_id)
        return snapshot_id

    def accept(
        self,
        account_id: int,
        as_of: date,
        actor: Actor,
        *,
        shown: Mapping[int, Decimal],
        units: Mapping[int, Decimal],
        cash: Decimal | None,
    ) -> Accepted:
        """Accept Caudal's units of this account as the bank's, for every instrument at once.

        ``shown`` are the figures the user saw: if Caudal does not compute exactly those at
        ``as_of``, nothing is written (``E_CHECK_CHANGED``). A figure the user typed, now
        (``units``, ``cash``) or in an earlier save of the same day, stays as typed; only the
        rows without one take Caudal's units and are marked ``accepted_bulk``. Cash is never
        filled in.
        """
        require_admin(actor)
        if not CHECK_MIN_DATE <= as_of <= self._today():
            raise ReconciliationError(E_CHECK_DATE)
        computed = {
            int(p["instrument_id"]): q(p["units"], UNITS_SCALE)
            for p in self._positions(account_id, as_of)
        }
        if computed != dict(shown) or any(held < 0 for held in computed.values()):
            raise ReconciliationError(E_CHECK_CHANGED)
        if not computed:
            raise ReconciliationError(E_CHECK_EMPTY)
        with acting_as(actor), self._factory.begin() as session:
            account = _account(session, account_id)
            rows: dict[int, tuple[Decimal, bool]] = {}
            stored_cash: Decimal | None = None
            earlier = _manual_snapshot(session, account_id, as_of)
            if earlier is not None:
                for line in session.scalars(
                    select(m.DeclaredPosition).where(m.DeclaredPosition.snapshot_id == earlier.id)
                ):
                    if line.instrument_id is None:
                        stored_cash = line.value
                    elif line.units is not None and not line.accepted_bulk:
                        rows[line.instrument_id] = (line.units, False)
            rows.update({i: (held, False) for i, held in units.items()})
            kept = sum(1 for i, (held, _) in rows.items() if held != computed.get(i, ZERO))
            filled = {i: (held, True) for i, held in computed.items() if i not in rows}
            rows.update(filled)
            snap = _open_snapshot(session, account_id, as_of)
            snapshot_id = snap.id
            _store(session, account, snap, stored_cash if cash is None else cash, rows)
            # Our write now holds SQLite's write lock, so no import can commit until this one
            # does: if one committed since the check above, Caudal's units moved and this
            # snapshot would mark as accepted figures it no longer computes.
            again = {
                int(p["instrument_id"]): q(p["units"], UNITS_SCALE)
                for p in self._positions(account_id, as_of)
            }
            if again != computed:
                raise ReconciliationError(E_CHECK_CHANGED)
            write_audit(
                session.connection(),
                AuditAction.RECONCILIATION_ACCEPT,
                object_type="position_snapshot",
                object_id=snapshot_id,
                detail={"accepted": len(filled), "kept": kept},
                actor=actor,
            )
        log_event(_log, logging.INFO, "reconciliation.accept", snapshot_id=snapshot_id)
        return Accepted(snapshot_id, len(filled), kept)


def _account(session: Session, account_id: int) -> m.Account:
    account = session.get(m.Account, account_id)
    if account is None:
        raise ReconciliationError("E_NOT_FOUND")
    return account


def _manual_snapshot(session: Session, account_id: int, as_of: date) -> m.PositionSnapshot | None:
    return session.scalar(
        select(m.PositionSnapshot).where(
            m.PositionSnapshot.account_id == account_id,
            m.PositionSnapshot.as_of == as_of,
            m.PositionSnapshot.import_batch_id.is_(None),
        )
    )


def _open_snapshot(session: Session, account_id: int, as_of: date) -> m.PositionSnapshot:
    """The manual snapshot of ``(account, as_of)``, created if there is none."""
    snap = _manual_snapshot(session, account_id, as_of)
    if snap is None:
        snap = m.PositionSnapshot(account_id=account_id, as_of=as_of, complete=False)
        session.add(snap)
        session.flush()
    return snap


def _store(
    session: Session,
    account: m.Account,
    snap: m.PositionSnapshot,
    cash: Decimal | None,
    rows: Mapping[int, tuple[Decimal, bool]],
) -> None:
    """Write the lines of a manual snapshot, replacing the earlier ones. ``rows``: instrument to
    (units, accepted in bulk)."""
    known = {
        i: c
        for i, c in session.execute(
            select(m.Instrument.id, m.Instrument.currency).where(
                m.Instrument.id.in_(
                    select(m.Movement.instrument_id).where(
                        m.Movement.account_id == account.id,
                        m.Movement.instrument_id.is_not(None),
                    )
                )
            )
        )
    }
    if not set(rows) <= set(known):
        raise ReconciliationError(E_CHECK_INSTRUMENT)
    snap.reviewed_at = None
    # one by one through the ORM: a bulk delete leaves no audit row
    for old in session.scalars(
        select(m.DeclaredPosition).where(m.DeclaredPosition.snapshot_id == snap.id)
    ).all():
        session.delete(old)
    session.flush()
    if cash is not None:
        session.add(
            m.DeclaredPosition(
                snapshot_id=snap.id,
                instrument_id=None,
                units=None,
                value=cash,
                currency=account.currency,
            )
        )
    for instrument_id, (held, bulk) in sorted(rows.items()):
        session.add(
            m.DeclaredPosition(
                snapshot_id=snap.id,
                instrument_id=instrument_id,
                units=held,
                currency=known[instrument_id],
                accepted_bulk=bulk,
            )
        )
    session.flush()


def _duplicates(session: Session, account_id: int) -> int:
    """Groups of identical movements that arrived from different imports (or by hand and by
    import). Identical rows of one file are two real operations."""
    mv = m.Movement
    source = func.coalesce(mv.import_batch_id, 0)
    grouped = (
        select(mv.trade_date)
        .where(mv.account_id == account_id)
        .group_by(mv.trade_date, mv.type, mv.instrument_id, mv.amount, mv.units, mv.currency)
        .having(func.count(source.distinct()) > 1)
        .subquery()
    )
    return int(session.scalar(select(func.count()).select_from(grouped)) or 0)


def _stored_values(session: Session, account_id: int, calc: Calculator) -> int:
    """1 when the latest stored daily value of the account is not what its movements give."""
    row = session.scalar(
        select(m.DailyAccountValue)
        .where(m.DailyAccountValue.account_id == account_id)
        .order_by(m.DailyAccountValue.on_date.desc())
        .limit(1)
    )
    if row is None:
        return 0
    value = calc.value(Scope(ScopeKind.ACCOUNT, account_id), row.on_date)
    return int(q(value, MONEY_SCALE) != q(row.value_base, MONEY_SCALE))
