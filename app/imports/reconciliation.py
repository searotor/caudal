"""Reconciliation service (SPEC 5.7, 6.3 step 3): declared positions against the ledger.

``Reconciler`` works on stored ``position_snapshot`` rows (a positions file or the last balance of
a cash statement):

* ``report``: the SPEC 5.7 comparison (tolerances 0.001 units, 0.01 cash, 1.00 value, informative);
* ``overview``: per account, the latest snapshot and its status;
* ``adjust``: ``adjustment`` movements (``origin = 'reconciliation'``) dated ``as_of`` that settle
  every line that is not ``ok``, so ``report`` is ``ok`` afterwards;
* ``review``: mark the snapshot as reviewed (the differences stay, annotated);
* ``use_as_opening``: the opening position of SPEC 6.3 step 3.

Every write is one transaction (all or nothing), audited with ids and counts only (never amounts,
names or descriptions) and invalidates the cache from ``as_of``. Only an ``admin`` writes. Errors
are ``ReconciliationError`` with a closed ``code``. Nothing here logs values.

Cost warning ``W_OPENING_COST_ESTIMATED``: a unit adjustment created without a declared cost
(market value or units x price instead) has ``movement.cost_estimated = 1``;
``estimated_cost_movements`` lists them (the warning stays until the cost of the movement is
edited). The kind (``adjust`` / ``opening``) and the snapshot that originated a movement are
columns (``reconciliation_kind``, ``reconciliation_snapshot_id``), not free text; the manual
editor cannot change them. See DECISIONS, "Decisiones de la fase 4".

Concurrency: the engine opens every write transaction (a session from ``factory.begin()``) with
``BEGIN IMMEDIATE`` (``app/db/engine.py``), so the checks of ``adjust`` and ``use_as_opening``
run under the write lock. Read sessions (``factory()``) use a deferred ``BEGIN``.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc import (
    Calculator,
    opening_cost_estimated,
    opening_from_snapshot,
    reconcile,
)
from app.core.calc.model import (
    DeclaredLine,
    DeclaredSnapshot,
    FxMissing,
    Ledger,
    ReconciliationLine,
    ReconciliationReport,
    Tolerances,
)
from app.core.calc.numeric import MONEY_SCALE, UNITS_SCALE, ZERO, q
from app.core.types import Actor, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.generation_cache import GenerationCache
from app.db.models import MovementOrigin
from app.db.repository import DateBasis, SqlLedgerRepository
from app.db.types import utc_now_text
from app.imports.types import ImportError_
from app.logging import log_event
from app.prices.settings import reconciliation_tolerances, require_admin

_log = logging.getLogger("caudal.reconciliation")

TOLERANCES: Final = Tolerances()
OPENING_DESCRIPTION: Final = "posición de apertura"  # stored text is Spanish (SPEC 6.3)
ADJUSTMENT_DESCRIPTION: Final = "ajuste de conciliación"
COST_ESTIMATED: Final = "W_OPENING_COST_ESTIMATED"  # warning code (movement.cost_estimated)
KIND_ADJUST: Final = "adjust"  # movement.reconciliation_kind
KIND_OPENING: Final = "opening"

# Error codes (closed list)
E_SNAPSHOT_NOT_FOUND: Final = "E_SNAPSHOT_NOT_FOUND"
E_NOTHING_TO_ADJUST: Final = "E_NOTHING_TO_ADJUST"
E_CASH_NOT_TRACKED: Final = "E_CASH_NOT_TRACKED"
E_FX_MISSING: Final = "E_FX_MISSING"
E_OPENING_EARLIER_MOVEMENTS: Final = "E_OPENING_EARLIER_MOVEMENTS"
E_OPENING_EXISTS: Final = "E_OPENING_EXISTS"
E_NOTHING_TO_OPEN: Final = "E_NOTHING_TO_OPEN"
E_SIGN: Final = "E_SIGN"  # a declared instrument line with a negative value or cost


class ReconciliationError(ImportError_):
    """A refused reconciliation action; ``code`` is one of the ``E_*`` constants above."""


@dataclass(frozen=True, slots=True)
class SnapshotStatus:
    """The latest snapshot of an account and where it stands (``overview``).

    ``status``: ``ok`` (every line within tolerance), ``reviewed`` (differences, marked as
    reviewed), ``diff`` (differences, pending) or ``fx_missing`` (it cannot be computed: a linked
    account has a movement in a currency without an exchange rate).
    """

    snapshot_id: int
    account_id: int
    as_of: date
    complete: bool
    from_cash_statement: bool
    reviewed_at: str | None
    status: Literal["ok", "reviewed", "diff", "fx_missing"]
    diff_lines: int
    manual: bool = False  # the bank's figures typed by hand, without a file


@dataclass(frozen=True, slots=True)
class AdjustResult:
    snapshot_id: int
    account_id: int
    as_of: date
    movements: int
    estimated_cost: int  # unit adjustments with `W_OPENING_COST_ESTIMATED`


@dataclass(frozen=True, slots=True)
class OpeningResult:
    snapshot_id: int
    account_id: int
    as_of: date
    movements: int
    estimated_cost: int
    skipped_lines: int  # lines that cannot open a position (value only, zero units, zero cash)
    same_day_movements: int  # movements dated `as_of`: the opening is the delta after them


@dataclass(frozen=True, slots=True)
class _Draft:
    instrument_id: int | None
    units: Decimal | None
    price: Decimal | None
    amount: Decimal
    currency: str
    cost_override: Decimal | None
    estimated: bool


# --------------------------------------------------------------------------- loading


def load_declared(
    session: Session, snapshot_id: int
) -> tuple[DeclaredSnapshot, m.PositionSnapshot]:
    snap = session.get(m.PositionSnapshot, snapshot_id)
    if snap is None:
        raise ReconciliationError(E_SNAPSHOT_NOT_FOUND)
    lines = [
        DeclaredLine(
            instrument_id=p.instrument_id,
            units=p.units,
            price=p.price,
            price_date=p.price_date,
            value=p.value,
            currency=p.currency,
            cost=p.cost,
        )
        for p in session.scalars(
            select(m.DeclaredPosition)
            .where(m.DeclaredPosition.snapshot_id == snapshot_id)
            .order_by(m.DeclaredPosition.id)
        )
    ]
    return DeclaredSnapshot(snap.id, snap.account_id, snap.as_of, snap.complete, lines), snap


def run_reconcile(
    ledger: Ledger,
    declared: DeclaredSnapshot,
    tolerances: Tolerances = TOLERANCES,
) -> ReconciliationReport:
    currencies = {i.id: i.currency for i in ledger.instruments.values()}
    return reconcile(declared, Calculator(ledger), tolerances, currencies)


def _cash_differs(line: ReconciliationLine) -> bool:
    return (
        line.instrument_id is None
        and line.declared_cash is not None
        and line.status in ("diff", "missing_in_ledger")
    )


def _own_cash(ledger: Ledger, account_id: int) -> bool:
    """True if the cash of the account's own movements lands in the account's own pocket."""
    info = ledger.accounts.get(account_id)
    return info is not None and info.cash_tracking and info.settlement_account_id is None


# --------------------------------------------------------------------------- the service


class Reconciler:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self._repo = SqlLedgerRepository(factory)
        # until the next write (the Summary, the accounts and the check page ask again and again)
        self._statuses: GenerationCache[tuple[int, ...] | None, tuple[SnapshotStatus, ...]] = (
            GenerationCache()
        )
        self._reports: GenerationCache[int, ReconciliationReport] = GenerationCache()
        # (account, date, dates) -> its ledger and calculator, for the page that checks a portfolio
        self.calculators: GenerationCache[
            tuple[int, date, DateBasis], tuple[Ledger, Calculator]
        ] = GenerationCache(6)

    def _load_ledger(self, session: Session, declared: DeclaredSnapshot) -> Ledger:
        extra = frozenset(x.instrument_id for x in declared.lines if x.instrument_id is not None)
        return self._repo.load(
            declared.as_of,
            frozenset({declared.account_id}),
            session=session,
            extra_instruments=extra,
            dates="movement",
        )

    def _typed_cash(
        self,
        session: Session,
        declared: DeclaredSnapshot,
        snap: m.PositionSnapshot,
        report: ReconciliationReport,
    ) -> ReconciliationReport:
        """A balance typed by hand is right by either date: the bank's screen may already count a
        charge that it books later. A statement follows the movement dates only."""
        if snap.import_batch_id is not None or not any(_cash_differs(x) for x in report.lines):
            return report
        calc = Calculator(
            self._repo.load(declared.as_of, frozenset({declared.account_id}), session=session)
        )
        tolerance = reconciliation_tolerances(session).cash
        lines = []
        for line in report.lines:
            if _cash_differs(line) and calc.has_cash_pocket(declared.account_id, line.currency):
                balance = calc.cash_balance(declared.account_id, line.currency, declared.as_of)
                if abs((line.declared_cash or ZERO) - balance) <= tolerance:
                    line = replace(line, computed_cash=balance, status="ok", by_value_date=True)
            lines.append(line)
        return replace(report, lines=lines, ok=all(x.status == "ok" for x in lines))

    # ------------------------------------------------------------------ reading

    def report(self, snapshot_id: int) -> ReconciliationReport:
        """Declared against computed at the close of ``as_of`` (SPEC 5.7)."""
        return self._reports.get(snapshot_id, lambda: self._report(snapshot_id))

    def _report(self, snapshot_id: int) -> ReconciliationReport:
        with self._factory() as session:
            declared, snap = load_declared(session, snapshot_id)
            # a missing rate propagates: the application answers 409 E_FX_MISSING with a page
            report = run_reconcile(
                self._load_ledger(session, declared), declared, reconciliation_tolerances(session)
            )
            return self._typed_cash(session, declared, snap, report)

    def overview(self, account_ids: Sequence[int] | None = None) -> list[SnapshotStatus]:
        """The latest snapshot of each account (by ``as_of``, then id) with its status."""
        key = None if account_ids is None else tuple(sorted(set(account_ids)))
        return list(self._statuses.get(key, lambda: tuple(self._overview(account_ids))))

    def _overview(self, account_ids: Sequence[int] | None) -> list[SnapshotStatus]:
        out: list[SnapshotStatus] = []
        # linked accounts with the same date share one ledger and one calculator
        built: dict[tuple[date, frozenset[int]], tuple[Ledger, Calculator]] = {}
        scopes: list[frozenset[int]] = []  # the groups of linked accounts found so far
        with self._factory() as session:
            stmt = (
                select(m.PositionSnapshot.account_id)
                .distinct()
                .order_by(m.PositionSnapshot.account_id)
            )
            if account_ids is not None:
                stmt = stmt.where(m.PositionSnapshot.account_id.in_(list(account_ids)))
            for account_id in session.scalars(stmt).all():
                snap = session.scalars(
                    select(m.PositionSnapshot)
                    .where(m.PositionSnapshot.account_id == account_id)
                    .order_by(m.PositionSnapshot.as_of.desc(), m.PositionSnapshot.id.desc())
                    .limit(1)
                ).one()
                declared, _ = load_declared(session, snap.id)
                status: Literal["ok", "reviewed", "diff", "fx_missing"]
                try:
                    report = self._reconcile_shared(session, declared, built, scopes)
                    report = self._typed_cash(session, declared, snap, report)
                except FxMissing:
                    # An account linked to this one (settlement, transfers) has a movement in a
                    # currency without a rate: this snapshot cannot be checked, the rest can.
                    log_event(_log, logging.WARNING, "reconcile.fx_missing")
                    status, diffs = "fx_missing", 0
                else:
                    diffs = sum(1 for x in report.lines if x.status != "ok")
                    status = "ok" if report.ok else ("reviewed" if snap.reviewed_at else "diff")
                from_cash = False
                if snap.import_batch_id is not None:
                    batch = session.get(m.ImportBatch, snap.import_batch_id)
                    from_cash = batch is not None and batch.kind is m.BatchKind.CASH
                out.append(
                    SnapshotStatus(
                        snap.id,
                        account_id,
                        snap.as_of,
                        snap.complete,
                        from_cash,
                        snap.reviewed_at,
                        status,
                        diffs,
                        snap.import_batch_id is None,
                    )
                )
        return out

    def _reconcile_shared(
        self,
        session: Session,
        declared: DeclaredSnapshot,
        built: dict[tuple[date, frozenset[int]], tuple[Ledger, Calculator]],
        scopes: list[frozenset[int]],
    ) -> ReconciliationReport:
        """``run_reconcile`` with the ledger of an earlier snapshot of the same date and linked
        accounts, when there is one that already knows the declared instruments."""
        scope = next((s for s in scopes if declared.account_id in s), None)
        if scope is None:  # links go both ways: every account of a group gives the same group
            scope = self._repo.related_accounts(session, frozenset({declared.account_id}))
            scopes.append(scope)
        found = built.get((declared.as_of, scope))
        wanted = {x.instrument_id for x in declared.lines if x.instrument_id is not None}
        if found is None or not wanted <= found[0].instruments.keys():
            ledger = self._load_ledger(session, declared)
            found = built[(declared.as_of, scope)] = (ledger, Calculator(ledger))
        ledger, calc = found
        currencies = {i.id: i.currency for i in ledger.instruments.values()}
        return reconcile(declared, calc, reconciliation_tolerances(session), currencies)

    def estimated_cost_movements(self, account_id: int) -> list[int]:
        """Ids of the movements of the account with ``W_OPENING_COST_ESTIMATED`` (permanent)."""
        with self._factory() as session:
            return list(
                session.scalars(
                    select(m.Movement.id)
                    .where(
                        m.Movement.account_id == account_id,
                        m.Movement.origin == MovementOrigin.RECONCILIATION,
                        m.Movement.cost_estimated.is_(True),
                    )
                    .order_by(m.Movement.id)
                )
            )

    # ------------------------------------------------------------------ adjust

    def adjust(self, snapshot_id: int, actor: Actor) -> AdjustResult:
        """Settle every line that is not ``ok`` with an ``adjustment`` dated ``as_of``.

        Raises ``E_NOTHING_TO_ADJUST`` if the snapshot already reconciles, ``E_CASH_NOT_TRACKED``
        if a cash difference exists in an account whose cash is not its own, ``E_FX_MISSING`` if a
        line in a foreign currency has no exchange rate. Nothing is written on an error.
        """
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            declared, snap = load_declared(session, snapshot_id)
            ledger = self._load_ledger(session, declared)
            report = run_reconcile(ledger, declared, reconciliation_tolerances(session))
            report = self._typed_cash(session, declared, snap, report)
            if report.ok:
                raise ReconciliationError(E_NOTHING_TO_ADJUST)
            drafts = self._settle(declared, report, ledger)
            if not drafts:  # pragma: no cover - a non-ok line always yields a draft
                raise ReconciliationError(E_NOTHING_TO_ADJUST)
            _write(session, declared, drafts, KIND_ADJUST)
            estimated = sum(1 for d in drafts if d.estimated)
            write_audit(
                session.connection(),
                AuditAction.RECONCILIATION_ADJUST,
                object_type="position_snapshot",
                object_id=snapshot_id,
                detail={"movements": len(drafts), "estimated": estimated},
                actor=actor,
            )
        self._invalidate(declared)
        log_event(
            _log, logging.INFO, "reconciliation.adjust", snapshot_id=snapshot_id, n=len(drafts)
        )
        return AdjustResult(
            snapshot_id, declared.account_id, declared.as_of, len(drafts), estimated
        )

    @staticmethod
    def _settle(
        declared: DeclaredSnapshot, report: ReconciliationReport, ledger: Ledger
    ) -> list[_Draft]:
        by_instrument = {x.instrument_id: x for x in declared.lines if x.instrument_id is not None}
        positive: list[DeclaredLine] = []
        drafts: list[_Draft] = []
        cash_delta: dict[str, Decimal] = {}
        for line in report.lines:
            if line.status == "ok":
                continue
            if line.instrument_id is not None:
                computed = line.computed_units if line.computed_units is not None else ZERO
                target = line.declared_units if line.declared_units is not None else ZERO
                delta = q(target - computed, UNITS_SCALE)
                if delta == 0:
                    continue
                if delta < 0:
                    drafts.append(
                        _Draft(
                            instrument_id=line.instrument_id,
                            units=delta,
                            price=None,
                            amount=ZERO,
                            currency=line.currency,
                            cost_override=None,
                            estimated=False,
                        )
                    )
                else:
                    src = by_instrument[line.instrument_id]
                    if src.units is None or src.units <= 0:  # pragma: no cover - delta > 0
                        continue
                    share = delta / src.units
                    positive.append(
                        DeclaredLine(
                            src.instrument_id,
                            delta,
                            src.price,
                            src.price_date,
                            None if src.value is None else src.value * share,
                            src.currency,
                            None if src.cost is None else src.cost * share,
                        )
                    )
            else:
                declared_cash = line.declared_cash if line.declared_cash is not None else ZERO
                computed_cash = line.computed_cash if line.computed_cash is not None else ZERO
                delta = q(declared_cash - computed_cash, MONEY_SCALE)
                if delta != 0:
                    cash_delta[line.currency] = delta
        if cash_delta and not _own_cash(ledger, declared.account_id):
            raise ReconciliationError(E_CASH_NOT_TRACKED)
        drafts.extend(_from_rows(declared, positive, ledger))
        for currency, delta in sorted(cash_delta.items()):
            drafts.append(
                _Draft(
                    instrument_id=None,
                    units=None,
                    price=None,
                    amount=delta,
                    currency=currency,
                    cost_override=None,
                    estimated=False,
                )
            )
        return drafts

    # ------------------------------------------------------------------ review

    def review(self, snapshot_id: int, actor: Actor) -> None:
        """Mark the snapshot as reviewed (no-op if it already is)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            snap = session.get(m.PositionSnapshot, snapshot_id)
            if snap is None:
                raise ReconciliationError(E_SNAPSHOT_NOT_FOUND)
            if snap.reviewed_at is not None:
                return
            snap.reviewed_at = utc_now_text()
            session.flush()
            write_audit(
                session.connection(),
                AuditAction.RECONCILIATION_REVIEW,
                object_type="position_snapshot",
                object_id=snapshot_id,
                actor=actor,
            )

    # ------------------------------------------------------------------ opening position

    def use_as_opening(self, snapshot_id: int, actor: Actor) -> OpeningResult:
        """SPEC 6.3 step 3: the declared position becomes the opening position of the account.

        Only for an account without movements before ``as_of`` (strictly: movements dated
        ``as_of`` itself are allowed; the result reports how many) and without an earlier opening.
        The declared position is the one at the close of ``as_of``, so each line opens the delta
        declared - computed after those movements (SPEC 6.3): ``report`` is ``ok`` afterwards.
        One ``adjustment`` per instrument line with units to open (``cost_override`` = declared
        cost, else declared value, else units x price, prorated to the delta; the last two carry
        ``W_OPENING_COST_ESTIMATED``) and one per cash line with a difference, all dated ``as_of``
        with description "posición de apertura". Nothing is written on an error.

        Refused with ``E_OPENING_EXISTS`` if the account has an opening or any reconciliation
        movement dated ``as_of`` (an ``adjust`` first would be counted twice), and with
        ``E_OPENING_EARLIER_MOVEMENTS`` for any movement before ``as_of`` that touches the account
        (its own, its cash, or the cash of an account that settles in it).
        """
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            declared, _snap = load_declared(session, snapshot_id)
            account_id = declared.account_id
            settling = select(m.Account.id).where(m.Account.settlement_account_id == account_id)
            # The engine also moves into the account the cash of the accounts that settle in it.
            touches = or_(
                m.Movement.account_id == account_id,
                m.Movement.cash_account_id == account_id,
                m.Movement.account_id.in_(settling),
            )
            earlier = session.scalar(
                select(func.count())
                .select_from(m.Movement)
                .where(touches, m.Movement.trade_date < declared.as_of)
            )
            if earlier:
                raise ReconciliationError(E_OPENING_EARLIER_MOVEMENTS)
            opened = session.scalar(
                select(func.count())
                .select_from(m.Movement)
                .where(
                    m.Movement.account_id == account_id,
                    m.Movement.origin == MovementOrigin.RECONCILIATION,
                    or_(
                        m.Movement.reconciliation_kind == KIND_OPENING,
                        and_(
                            m.Movement.reconciliation_kind == KIND_ADJUST,
                            m.Movement.trade_date <= declared.as_of,
                        ),
                    ),
                )
            )
            if opened:
                raise ReconciliationError(E_OPENING_EXISTS)
            same_day = int(
                session.scalar(
                    select(func.count())
                    .select_from(m.Movement)
                    .where(touches, m.Movement.trade_date == declared.as_of)
                )
                or 0
            )
            ledger = self._load_ledger(session, declared)
            usable = [
                x
                for x in declared.lines
                if (x.instrument_id is not None and x.units is not None and x.units > 0)
                or (
                    x.instrument_id is None
                    and (x.value if x.value is not None else x.units) not in (None, 0)
                )
            ]
            if any(x.instrument_id is None for x in usable) and not _own_cash(ledger, account_id):
                raise ReconciliationError(E_CASH_NOT_TRACKED)
            # Open by the delta declared - computed at the close of `as_of` (the declared position
            # is at that close, so a movement dated `as_of` is already part of it): the report is
            # `ok` afterwards. Without movements on `as_of` the delta is the declared position.
            subset = DeclaredSnapshot(
                declared.snapshot_id, account_id, declared.as_of, False, usable
            )
            drafts = self._settle(
                declared, run_reconcile(ledger, subset, reconciliation_tolerances(session)), ledger
            )
            if not drafts:
                raise ReconciliationError(E_NOTHING_TO_OPEN)
            _write(session, declared, drafts, KIND_OPENING)
            estimated = sum(1 for d in drafts if d.estimated)
            write_audit(
                session.connection(),
                AuditAction.RECONCILIATION_OPENING,
                object_type="position_snapshot",
                object_id=snapshot_id,
                detail={"movements": len(drafts), "estimated": estimated},
                actor=actor,
            )
        self._invalidate(declared)
        log_event(
            _log, logging.INFO, "reconciliation.opening", snapshot_id=snapshot_id, n=len(drafts)
        )
        return OpeningResult(
            snapshot_id,
            account_id,
            declared.as_of,
            len(drafts),
            estimated,
            len(declared.lines) - len(usable),
            same_day,
        )

    def _invalidate(self, declared: DeclaredSnapshot) -> None:
        self._repo.invalidate_cache(frozenset({declared.account_id}), declared.as_of)


# --------------------------------------------------------------------------- cash statements


def store_cash_snapshots(
    session: Session, batch_id: int, balances: Sequence[tuple[int, str, date, Decimal]]
) -> int:
    """Store the last balance of a cash statement as position snapshots (SPEC 5.7).

    ``balances``: ``(account_id, currency, as_of, balance)``. One snapshot per (account, date) with
    one cash line per currency, ``complete = 0``, tied to the batch (rolling the batch back deletes
    it, lines included, by ``ON DELETE CASCADE``). Always stored per batch, even if an identical
    snapshot exists from another batch: rolling back the first batch must not remove the only
    one (the latest by date, then id, is the one shown). Returns the number of snapshots written.
    """
    groups: dict[tuple[int, date], dict[str, Decimal]] = {}
    for account_id, currency, as_of, balance in balances:
        groups.setdefault((account_id, as_of), {})[currency] = balance
    written = 0
    for (account_id, as_of), cash in sorted(groups.items()):
        snap = m.PositionSnapshot(
            account_id=account_id, as_of=as_of, complete=False, import_batch_id=batch_id
        )
        session.add(snap)
        session.flush()
        for currency, balance in sorted(cash.items()):
            session.add(
                m.DeclaredPosition(
                    snapshot_id=snap.id,
                    instrument_id=None,
                    units=None,
                    value=balance,
                    currency=currency,
                )
            )
        written += 1
    session.flush()
    return written


# --------------------------------------------------------------------------- helpers


def _from_rows(
    declared: DeclaredSnapshot, lines: Sequence[DeclaredLine], ledger: Ledger
) -> list[_Draft]:
    """Opening-style positive adjustments for ``lines`` (SPEC 6.3), in the base currency."""
    if not lines:
        return []
    for x in lines:  # a negative value or cost cannot open a position (movement CHECKs)
        if x.instrument_id is not None and (
            (x.value is not None and x.value < 0) or (x.cost is not None and x.cost < 0)
        ):
            raise ReconciliationError(E_SIGN)
    snapshot = DeclaredSnapshot(
        declared.snapshot_id, declared.account_id, declared.as_of, False, lines
    )
    try:
        rows = opening_from_snapshot(
            snapshot, ledger.prices, base_currency=ledger.base_currency, fx=ledger.fx
        )
    except FxMissing:
        raise ReconciliationError(E_FX_MISSING) from None
    sources = {(x.instrument_id, x.currency): x for x in lines}
    drafts: list[_Draft] = []
    for row in rows:
        source = sources.get((row.instrument_id, row.currency))
        price = row.price if row.price is not None and row.price > 0 else None
        drafts.append(
            _Draft(
                instrument_id=row.instrument_id,
                units=row.units,
                price=price,
                amount=row.amount,
                currency=row.currency,
                cost_override=row.cost_override,
                estimated=source is not None and opening_cost_estimated(source),
            )
        )
    return drafts


def _write(
    session: Session, declared: DeclaredSnapshot, drafts: Sequence[_Draft], kind: str
) -> None:
    description = OPENING_DESCRIPTION if kind == KIND_OPENING else ADJUSTMENT_DESCRIPTION
    last = session.scalar(
        select(func.max(m.Movement.seq)).where(
            m.Movement.account_id == declared.account_id,
            m.Movement.trade_date == declared.as_of,
        )
    )
    seq = 0 if last is None else int(last) + 1
    for draft in drafts:
        session.add(
            m.Movement(
                account_id=declared.account_id,
                instrument_id=draft.instrument_id,
                type=MovementType.ADJUSTMENT,
                trade_date=declared.as_of,
                seq=seq,
                units=draft.units,
                price=draft.price,
                amount=draft.amount,
                currency=draft.currency,
                cost_override=draft.cost_override,
                description=description,
                origin=MovementOrigin.RECONCILIATION,
                reconciliation_kind=kind,
                reconciliation_snapshot_id=declared.snapshot_id,
                cost_estimated=draft.estimated,
            )
        )
        seq += 1
    session.flush()


__all__ = [
    "ADJUSTMENT_DESCRIPTION",
    "COST_ESTIMATED",
    "KIND_ADJUST",
    "KIND_OPENING",
    "OPENING_DESCRIPTION",
    "TOLERANCES",
    "AdjustResult",
    "OpeningResult",
    "Reconciler",
    "ReconciliationError",
    "SnapshotStatus",
    "store_cash_snapshots",
]
