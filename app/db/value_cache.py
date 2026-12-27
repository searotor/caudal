"""The derived cache `daily_account_value` / `daily_flow`: refresh and use (SPEC 4.2, 5.9).

The cache is never a source of truth. Writes delete the rows of the affected accounts from the
earliest affected date (`SqlLedgerRepository.invalidate_cache`); this module fills what is
missing up to *today* (lazily, the first time a calculator is asked for, and from the daily
job) and installs the rows in the `Calculator`, which then adds account values instead of
valuing every pocket on every day (`Calculator.use_daily_values`).

Consistency: the rows are computed from a ledger read in one read transaction (one snapshot)
with no write lock held, then installed in short write transactions (`WRITE_BATCH` rows each,
`BEGIN IMMEDIATE`), each of which first checks that the ledger fingerprint (movement count and
highest id) and the invalidation generation (`bump_cache_generation`) are unchanged; if not, the
rows are discarded and the request is answered from the ledger (F5d-B3). Per request the work is
bounded (`MAX_ROWS_PER_REQUEST`); the daily job completes the rest. Whatever goes wrong (a
locked database, a missing exchange rate), the calculator is returned without the cache: the
figures are then computed from the ledger, as without a cache.

Rows end at the *today* of the refresh. When a later today brings into the ledger a
`transfer_in` paired with a `transfer_out` dated on or before the last cached day, the value in
transit between the two changes days already cached: those rows are recomputed from the
departure (`_future_pairs`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import partial

from sqlalchemy import Executable, delete, func, insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.cache import AccountDayRow, FlowRow, account_rows_in, flow_rows
from app.core.calc.engine import DEFAULT_STALE_PRICE_DAYS, Calculator, IncompleteDailyValues
from app.core.calc.flags import CalcError
from app.core.calc.model import FxMissing, Ledger
from app.core.calc.numeric import MONEY_SCALE, q
from app.core.types import MovementType
from app.db import models as m
from app.db.engine import DERIVED_ROWS, NestedWriteSessionError
from app.db.repository import SqlLedgerRepository, cache_generation
from app.logging import log_event

_log = logging.getLogger("caudal.cache")
ONE_DAY = timedelta(days=1)
WRITE_BATCH = 2000  # rows per write transaction: a writer waits for one batch, not for a refill
MAX_ROWS_PER_REQUEST = 100_000  # rows computed by one request; the daily job fills the rest
MAX_REFRESH_ATTEMPTS = 3


# How the cached rows are computed. A version that values a stored movement in another way raises
# it, and the rows of the previous one are thrown away at the first start (`discard_old_values`).
# 2 (1.0.1): cash movements count on their value date.
CACHE_VERSION = 2
_VERSION_KEY = "daily_values_version"


def discard_old_values(factory: sessionmaker[Session]) -> bool:
    """At start: empty the derived cache if another version computed it. Only derived rows go;
    they are computed again from the movements, which are not touched."""
    with factory() as session:
        stored = session.get(m.Setting, _VERSION_KEY)
        if stored is not None and stored.value == str(CACHE_VERSION):
            return False
    SqlLedgerRepository(factory).clear_cache()
    with factory.begin() as session:
        stored = session.get(m.Setting, _VERSION_KEY)
        if stored is None:
            session.add(m.Setting(key=_VERSION_KEY, value=str(CACHE_VERSION)))
        else:
            stored.value = str(CACHE_VERSION)
    log_event(_log, logging.INFO, "cache.discard_old", version=CACHE_VERSION)
    return True


@dataclass(frozen=True)
class _Coverage:
    first: date
    last: date
    count: int


@dataclass
class RefreshPlan:
    """What a refresh deletes and computes so that the rows cover every account up to today."""

    drop: set[int] = field(default_factory=set)  # accounts whose rows are all deleted
    cut: dict[int, date] = field(default_factory=dict)  # account -> delete rows >= date
    ranges: dict[int, tuple[date, date]] = field(default_factory=dict)  # rows to compute

    @property
    def empty(self) -> bool:
        return not (self.drop or self.cut or self.ranges)

    @property
    def flows_from(self) -> date | None:
        starts = [start for start, _end in self.ranges.values()] + list(self.cut.values())
        return min(starts, default=None)


def _coverage(rows: Iterable[AccountDayRow]) -> dict[int, _Coverage]:
    out: dict[int, _Coverage] = {}
    for r in rows:
        c = out.get(r.account_id)
        if c is None:
            out[r.account_id] = _Coverage(r.on_date, r.on_date, 1)
        else:
            out[r.account_id] = _Coverage(
                min(c.first, r.on_date), max(c.last, r.on_date), c.count + 1
            )
    return out


def _future_pairs(ledger: Ledger, coverage: Mapping[int, _Coverage]) -> dict[int, date]:
    """Accounts whose rows from a date on were cached before a paired `transfer_in` existed in
    the ledger (dated after their last cached day, its `transfer_out` on or before it)."""
    by_id = {mv.id: mv for mv in ledger.movements}
    pairs = [
        (mv.transfer_peer_id, mv.id)
        for mv in ledger.movements
        if mv.type is MovementType.TRANSFER_IN and mv.transfer_peer_id is not None
    ]
    for group in ledger.transfer_groups:  # SPEC 6.8.7: the same for every out and in
        for movement_id, _weight in group.many:
            single_out = group.shape == "one_to_many"
            pairs.append(
                (group.single_id, movement_id) if single_out else (movement_id, group.single_id)
            )
    cut: dict[int, date] = {}
    for out_id, in_id in pairs:
        out, mv = by_id.get(out_id), by_id.get(in_id)
        if out is None or mv is None or out.trade_date >= mv.trade_date:
            continue
        for account_id, c in coverage.items():
            # Conservative: every account cached inside the transit window is recomputed.
            if out.trade_date <= c.last < mv.trade_date:
                prev = cut.get(account_id)
                if prev is None or out.trade_date < prev:
                    cut[account_id] = out.trade_date
    return cut


def plan_refresh(
    calc: Calculator, ledger: Ledger, rows: Iterable[AccountDayRow], today: date
) -> RefreshPlan:
    """Rows to delete and to compute so that every account with activity has exactly one row
    per day from its first activity to `today` (pure; SPEC 5.9)."""
    coverage = _coverage(rows)
    plan = RefreshPlan()
    cuts = _future_pairs(ledger, coverage)
    for account_id in sorted(ledger.accounts):
        first = calc.first_activity(account_id)
        c = coverage.get(account_id)
        if first is None or first > today:
            if c is not None:
                plan.drop.add(account_id)
            continue
        if c is None:
            plan.ranges[account_id] = (first, today)
            continue
        if c.first != first or c.last > today or c.count != (c.last - c.first).days + 1:
            plan.drop.add(account_id)  # not a contiguous prefix: rebuild the account
            plan.ranges[account_id] = (first, today)
            continue
        last = c.last
        cut = cuts.get(account_id)
        if cut is not None and cut <= last:
            plan.cut[account_id] = cut
            last = cut - ONE_DAY
        if last < first:
            plan.ranges[account_id] = (first, today)
        elif last < today:
            plan.ranges[account_id] = (last + ONE_DAY, today)
    return plan


class DailyValueCache:
    """Fills `daily_account_value` / `daily_flow` and builds calculators that use them."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        stale_price_days: Callable[[Session], int] | None = None,
    ) -> None:
        self._factory = factory
        self._repo = SqlLedgerRepository(factory)
        self._stale_days = stale_price_days or (lambda _s: DEFAULT_STALE_PRICE_DAYS)

    # ------------------------------------------------------------------ reading

    @staticmethod
    def _rows(session: Session) -> list[AccountDayRow]:
        stmt = select(
            m.DailyAccountValue.account_id,
            m.DailyAccountValue.on_date,
            m.DailyAccountValue.value_base,
            m.DailyAccountValue.cost_base,
            m.DailyAccountValue.flags,
        )
        return [AccountDayRow(*r) for r in session.execute(stmt)]

    def _snapshot(self, session: Session, today: date) -> tuple[Ledger, Calculator]:
        ledger = self._repo.load(today, session=session)
        return ledger, Calculator(ledger, stale_price_days=self._stale_days(session))

    @staticmethod
    def _fingerprint(session: Session) -> tuple[int, int, int]:
        """What a refill must find unchanged before it writes: the movements (count and highest
        id) and the invalidation generation (edits, prices, rates and imports bump it)."""
        count, top = session.execute(
            select(func.count(m.Movement.id), func.coalesce(func.max(m.Movement.id), 0))
        ).one()
        return (count, top, cache_generation())

    def _read(
        self, today: date, *, with_rows: bool
    ) -> tuple[Ledger, Calculator, list[AccountDayRow], tuple[int, int, int]]:
        """The ledger, its calculator, the cached rows and the fingerprint: one read snapshot."""
        with self._factory() as session:
            fingerprint = (*self._fingerprint(session)[:2], cache_generation())
            ledger, calc = self._snapshot(session, today)
            rows = self._rows(session) if with_rows else []
        return ledger, calc, rows, fingerprint

    # ------------------------------------------------------------------ public

    def calculator(self, today: date, *, use_cache: bool = True) -> tuple[Ledger, Calculator]:
        """The ledger up to `today` and its calculator, with the cached daily values installed
        (refreshing them first if needed). Without `use_cache`, the plain calculator.

        A refill computes outside any write lock and writes in short batches; if the ledger
        changed meanwhile, or the work exceeds `MAX_ROWS_PER_REQUEST` (the daily job finishes
        it), this request is answered from the ledger without the cache."""
        ledger, calc, rows, fingerprint = self._read(today, with_rows=use_cache)
        if not use_cache:
            return ledger, calc
        try:
            plan = plan_refresh(calc, ledger, rows, today)
            if not plan.empty:
                _written, complete = self._fill(
                    calc, plan, today, fingerprint, MAX_ROWS_PER_REQUEST
                )
                if not complete:
                    return ledger, calc
                # nothing changed since the ledger was read: only the rows are read again
                with self._factory() as session:
                    if not self._unchanged(session, fingerprint):
                        return ledger, calc
                    rows = self._rows(session)
                if not plan_refresh(calc, ledger, rows, today).empty:
                    return ledger, calc
            calc.use_daily_values(rows, today)
        except (
            SQLAlchemyError,
            NestedWriteSessionError,  # called inside a write: no second writer in the thread
            CalcError,
            FxMissing,
            IncompleteDailyValues,
        ) as exc:
            # The figures are still right without the cache, only slower.
            log_event(_log, logging.WARNING, "W_CACHE_UNUSED", exc_type=type(exc).__name__)
            with self._factory() as session:
                return self._snapshot(session, today)
        return ledger, calc

    def refresh(self, today: date) -> int:
        """Fill the cache up to `today` (the daily job); returns the number of rows written."""
        total = 0
        for _attempt in range(MAX_REFRESH_ATTEMPTS):
            ledger, calc, rows, fingerprint = self._read(today, with_rows=True)
            plan = plan_refresh(calc, ledger, rows, today)
            if plan.empty:
                break
            written, complete = self._fill(calc, plan, today, fingerprint, None)
            total += written
            if complete:
                break
        log_event(_log, logging.INFO, "cache.refresh", rows=total)
        return total

    # ------------------------------------------------------------------ writing

    def _unchanged(self, session: Session, fingerprint: tuple[int, int, int]) -> bool:
        return self._fingerprint(session) == fingerprint

    def _fill(
        self,
        calc: Calculator,
        plan: RefreshPlan,
        today: date,
        fingerprint: tuple[int, int, int],
        cap: int | None,
    ) -> tuple[int, bool]:
        """Compute the rows of `plan` (no lock held) and install them in short write
        transactions of `WRITE_BATCH` rows, each one after checking that nothing changed since
        `fingerprint`. Returns the rows written and whether the plan was completed.

        The first transaction applies the deletions and the flows (small), then rows follow in
        date order per account, so an interrupted fill leaves a contiguous prefix that the next
        plan continues from. With `cap`, only accounts up to that many rows are computed.
        """
        ranges = dict(sorted(plan.ranges.items()))
        complete = True
        if cap is not None:
            kept: dict[int, tuple[date, date]] = {}
            budget = 0
            for account_id, (start, end) in ranges.items():
                if kept and budget + (end - start).days + 1 > cap:
                    complete = False
                    break
                kept[account_id] = (start, end)
                budget += (end - start).days + 1
            ranges = kept
        rows = account_rows_in(calc, ranges)
        starts = [start for start, _end in ranges.values()] + list(plan.cut.values())
        flows_start = min(starts, default=None)
        flows: list[FlowRow] = []
        if flows_start is not None:
            flows = [
                f for f in flow_rows(calc, flows_start, today) if q(f.value_base, MONEY_SCALE) > 0
            ]
        value = m.DailyAccountValue
        # a refill that stops half way makes stale what was computed: the next visit continues it
        install = partial(_install, derived=complete)
        written = 0
        first = True
        position = 0
        while first or position < len(rows):
            batch = rows[position : position + WRITE_BATCH]
            with self._factory.begin() as session:
                if not self._unchanged(session, fingerprint):
                    return written, False  # the ledger moved: this request uses no cache
                if first:
                    if plan.drop:
                        install(
                            session, delete(value).where(value.account_id.in_(sorted(plan.drop)))
                        )
                    for account_id, cut in plan.cut.items():
                        install(
                            session,
                            delete(value).where(
                                value.account_id == account_id, value.on_date >= cut
                            ),
                        )
                    if flows_start is not None:
                        install(
                            session, delete(m.DailyFlow).where(m.DailyFlow.on_date >= flows_start)
                        )
                        if flows:
                            install(session, insert(m.DailyFlow), [_flow_dict(f) for f in flows])
                if batch:
                    install(session, insert(value), [_row_dict(r) for r in batch])
            first = False
            written += len(batch)
            position += len(batch)
        return written, complete


def _install(
    session: Session,
    statement: Executable,
    rows: list[dict[str, object]] | None = None,
    *,
    derived: bool,
) -> None:
    """Run a write of the refill. ``derived``: it does not make stale what it was computed from."""
    session.execute(statement, rows, execution_options={DERIVED_ROWS: derived})


def _row_dict(r: AccountDayRow) -> dict[str, object]:
    return {
        "account_id": r.account_id,
        "on_date": r.on_date,
        "value_base": r.value_base,
        "cost_base": r.cost_base,
        "flags": r.flags,
    }


def _flow_dict(f: FlowRow) -> dict[str, object]:
    return {
        "on_date": f.on_date,
        "from_account_id": f.from_account_id,
        "to_account_id": f.to_account_id,
        "value_base": f.value_base,
    }


__all__ = [
    "DailyValueCache",
    "RefreshPlan",
    "discard_old_values",
    "plan_refresh",
]
