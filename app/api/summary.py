"""The summary of the home page (SPEC 10, 12): net worth, returns, allocation and warnings.

Computed with the calculation engine from the ledger and kept in memory until a write
invalidates it: every successful unsafe request and every job calls ``invalidate``, and any write
transaction of this process changes ``write_generation``. A warm request is a dictionary lookup.
The computation itself reads the daily values of the accounts from ``daily_account_value``
(SPEC 5.9, ``DailyValueCache``), filled lazily here and by the daily
job, so a recomputation after a write stays under the criterion 7 budget (p95 < 1 s).
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.advances.service import reopened
from app.api.notice_names import notice_names
from app.budget.service import BudgetService
from app.cashflow.errors import CashflowDomainError
from app.cashflow.headline import headline_of, last_month_savings
from app.cashflow.service import CashflowService, MonthReport
from app.core.calc import Calculator
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.flags import Flag
from app.core.calc.fx_gaps import FxGaps, find_gaps, tolerant_calculator
from app.core.calc.model import FxMissing, Ledger, MonthStats, PerformanceSummary
from app.core.calc.numeric import calc_context
from app.core.calc.totals import investment_totals
from app.core.roles import require_viewer
from app.core.types import SYSTEM_ACTOR, Actor, Money, Scope, ScopeKind
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.engine import write_generation
from app.db.repository import (
    SqlLedgerRepository,
    balance_date,
    liquidity_horizon_months,
    uncategorized_condition,
)
from app.db.value_cache import DailyValueCache
from app.prices import settings as cfg
from app.prices.state import failing_instruments, without_provider
from app.wealth.attention import AttentionService
from app.wealth.forecast import forecast_loans, liquidity_with_loans
from app.wealth.networth import NetWorthService

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
ZERO = Decimal(0)
TREND_MONTHS = 6


def _perf(
    calc: Calculator, scope: Scope, start: date, end: date, *, with_xirr: bool = True
) -> dict[str, Any]:
    """Figures of one row of the returns table.

    `with_xirr=False` drops the XIRR: an annualised rate over a day, a month or the year to
    date is not meaningful (SPEC 10 shows XIRR only since inception).
    """
    s = calc.summary(scope, start, end)
    return {
        "start": s.start,
        "end": s.end,
        "value_start": s.value_start,
        "value_end": s.value_end,
        "net_flows": s.net_flows,
        "gain": s.gain,
        "twr": s.twr,
        "xirr": s.xirr if with_xirr else None,
        "xirr_period": s.xirr_period if with_xirr else None,
        "unreliable": bool(s.flags & Flag.UNRELIABLE),
    }


@dataclass(frozen=True)
class AccountsToday:
    """What each account is worth today; an account left out for lack of a rate is not here."""

    figures: dict[int, dict[str, Any]]
    with_positions: list[int]  # the accounts that hold something


@dataclass(frozen=True)
class Engine:
    today: date
    ledger: Ledger
    calc: Calculator
    gaps: FxGaps = field(default_factory=FxGaps)  # what was left out for lack of an exchange rate
    _periods: dict[tuple[Scope, date, date], PerformanceSummary] = field(
        default_factory=dict, compare=False
    )
    _accounts: list[AccountsToday] = field(default_factory=list, compare=False)

    def accounts(self) -> AccountsToday:
        """Kept as long as the engine: the Summary and the list of accounts show the same."""
        if not self._accounts:
            self._accounts.append(self._accounts_today())
        return self._accounts[0]

    def _accounts_today(self) -> AccountsToday:
        figures: dict[int, dict[str, Any]] = {}
        with_positions: list[int] = []
        with calc_context():
            for account_id in self.ledger.accounts:
                if account_id in self.gaps.account_ids:
                    continue  # no figures rather than zeros
                scope = Scope(ScopeKind.ACCOUNT, account_id)
                held = self.calc.holdings(scope, self.today)
                if any(h.instrument_id is not None and h.units != 0 for h in held):
                    with_positions.append(account_id)
                figures[account_id] = {
                    "value": self.calc.value(scope, self.today),
                    "cost": sum((h.cost_base for h in held if h.cost_base is not None), ZERO),
                    "unrealized": sum(
                        (h.unrealized_base for h in held if h.unrealized_base is not None), ZERO
                    ),
                    "twr_ytd": self.period(scope, date(self.today.year, 1, 1), self.today).twr,
                }
        return AccountsToday(figures, with_positions)

    def period(self, scope: Scope, start: date, end: date) -> PerformanceSummary:
        """``calc.summary``, kept as long as the engine: the account pages ask for it again."""
        found = self._periods.get((scope, start, end))
        if found is None:
            found = self._periods[(scope, start, end)] = self.calc.summary(scope, start, end)
        return found


_GROUPS_SHOWN = 20


def _invalid_groups(ledger: Ledger, calc: Calculator) -> list[dict[str, Any]]:
    """W_TRANSFER_GROUP_INVALID (SPEC 6.8.6): the movements of each ignored group. Ids only."""
    groups = {g.match_id: g for g in ledger.transfer_groups}
    return [
        {"movement_ids": sorted({g.single_id, *(leg for leg, _weight in g.many)})}
        for g in (groups[w.match_id] for w in calc.warnings[:_GROUPS_SHOWN])
    ]


class SummaryService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        cashflow: CashflowService,
        *,
        today: Callable[[], date] | None = None,
        pending_reconciliations: Callable[[], int] | None = None,
        use_daily_cache: bool = True,
        attention: AttentionService | None = None,
        budget: BudgetService | None = None,
    ) -> None:
        self._factory = factory
        self._daily = DailyValueCache(factory, stale_price_days=cfg.stale_price_days)
        self._use_daily_cache = use_daily_cache
        self._pending_reconciliations = pending_reconciliations
        self._attention = attention
        self._budget = budget
        self._repo = SqlLedgerRepository(factory)
        self._cashflow = cashflow
        self._today = today or local_today_factory(factory)
        self._lock = threading.Lock()
        self._building = threading.Lock()  # held while the engine is computed
        # each with the generation it was computed from
        self._cached: tuple[tuple[int, int], date, dict[str, Any]] | None = None
        self._engine_cached: tuple[tuple[int, int], Engine] | None = None
        self._generation = 0

    def invalidate(self) -> None:
        with self._lock:
            self._generation += 1
            self._cached = None
            self._engine_cached = None

    def household(self, until: date) -> tuple[Ledger, Calculator] | None:
        """The ledger and calculator of today, for who needs them up to an earlier ``until``.
        None if something was left out of them or they do not reach that day."""
        engine = self._engine()
        return None if engine.gaps or until > engine.today else (engine.ledger, engine.calc)

    def engine(self, actor: Actor) -> Engine:
        """The ledger and the calculator for today, shared until the next write."""
        require_viewer(actor)
        return self._engine()

    def _current(self) -> tuple[int, int]:
        """Call with the lock held."""
        return self._generation, write_generation()

    def _engine(self) -> Engine:
        found, _generation = self._kept()
        if found is not None:
            return found
        with self._building:  # a page and the sensors asking together: one computes, both use it
            found, generation = self._kept()
            if found is not None:
                return found
            built = self._build(self._today())
            with self._lock:
                if generation == self._current():
                    self._engine_cached = (generation, built)
            return built

    def _kept(self) -> tuple[Engine | None, tuple[int, int]]:
        """The engine of today if nothing was written since, and the generation of now."""
        today = self._today()
        with self._lock:
            cached = self._engine_cached
            generation = self._current()
        if cached is not None and cached[0] == generation and cached[1].today == today:
            return cached[1], generation
        return None, generation

    def _build(self, today: date) -> Engine:
        try:
            ledger, calc = self._daily.calculator(today, use_cache=self._use_daily_cache)
            if not find_gaps(ledger):
                return Engine(today, ledger, calc)
        except FxMissing:
            ledger = self._repo.load(today)
        with self._factory() as session:
            stale_days = cfg.stale_price_days(session)
        ledger, calc, gaps = tolerant_calculator(ledger, stale_price_days=stale_days)
        return Engine(today, ledger, calc, gaps)

    def refresh_daily_cache(self) -> int:
        """Fill ``daily_account_value`` up to today (the daily job, SPEC 5.9)."""
        try:
            return self._daily.refresh(self._today())
        except FxMissing:
            return 0  # the figures are then computed without the cache (SPEC 5.9)

    def summary(self, actor: Actor) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        with self._lock:
            cached = self._cached
            generation = self._current()
        if cached is not None and cached[0] == generation and cached[1] == today:
            return cached[2]
        result = self._compute(today)
        with self._lock:
            if generation == self._current():  # nothing written meanwhile
                self._cached = (generation, today, result)
        return result

    # ------------------------------------------------------------------ computation

    def _compute(self, today: date) -> dict[str, Any]:
        engine = self._engine()
        ledger, calc = engine.ledger, engine.calc
        with self._factory() as session:
            review = session.scalar(
                select(func.count()).select_from(m.Price).where(m.Price.needs_review.is_(True))
            )
            previews = session.scalar(
                select(func.count())
                .select_from(m.ImportBatch)
                .where(m.ImportBatch.status == m.BatchStatus.PREVIEW)
            )
            failing_sources = len(failing_instruments(session))
            last_month = add_months(month_start(today), -1)
            uncategorized = session.scalar(
                select(func.count())
                .select_from(m.Movement)
                .where(
                    uncategorized_condition(),
                    balance_date() >= last_month,
                    balance_date() < month_start(today),
                )
            )
            planned = self._repo.load_planned_items(session=session)
            horizon = liquidity_horizon_months(session)
            loans = forecast_loans(session, today)
            institutions = {i.id: i.name for i in session.scalars(select(m.Institution))}
            holders = {
                h.id: h.display_name
                for h in session.scalars(select(m.Holder).where(m.Holder.archived_at.is_(None)))
            }
        with calc_context():
            net = calc.value(HOUSEHOLD, today)
            first = min(
                (d for a in ledger.accounts for d in [calc.first_activity(a)] if d is not None),
                default=None,
            )
            periods: dict[str, Any] = {
                "day": _perf(calc, HOUSEHOLD, today, today, with_xirr=False),
                "month": _perf(calc, HOUSEHOLD, month_start(today), today, with_xirr=False),
                "ytd": _perf(calc, HOUSEHOLD, date(today.year, 1, 1), today, with_xirr=False),
            }
            if first is not None and first < today:
                periods["inception"] = _perf(calc, HOUSEHOLD, first, today)
            by_class: dict[str, Decimal] = defaultdict(lambda: ZERO)
            flags = 0
            household_holdings = calc.holdings(HOUSEHOLD, today)
            investments = investment_totals(household_holdings)
            for holding in household_holdings:
                flags |= holding.flags
                if holding.instrument_id is None:
                    key = "cash"
                else:
                    key = ledger.instruments[holding.instrument_id].asset_class
                by_class[key] += holding.value_base
            by_institution: dict[int, Decimal] = defaultdict(lambda: ZERO)
            accounts = engine.accounts()
            for account_id, found in accounts.figures.items():
                by_institution[ledger.accounts[account_id].institution_id] += found["value"]
            by_holder: dict[int, Decimal] = {
                hid: calc.value(Scope(ScopeKind.HOLDER, hid), today) for hid in holders
            }
            with self._factory() as session:
                liquid = liquidity_with_loans(session, ledger, calc, planned, loans, today, horizon)
            figures = liquid.figures
            if figures.fx_missing:
                flags |= Flag.STALE_FX
            liquidity, planned_total = figures.liquidity, figures.planned_total
        savings = self._savings(today, None if engine.gaps else ledger)
        networth = NetWorthService(self._factory, today=self._today)
        left_out = engine.gaps.account_ids
        wealth = networth.summary(today, net, left_out=left_out)
        pending = networth.advances_by_holder(today, by_holder, left_out=left_out)
        with calc_context():
            by_holder = {k: v - pending[k] if k in pending else v for k, v in by_holder.items()}
        with self._factory() as session:
            about = notice_names(session, household_holdings, wealth["about"])
            advances_reopened = reopened(session)
            held_ids = {h.instrument_id for h in household_holdings if h.instrument_id is not None}
            provider_off = len(without_provider(session, held_ids))
        reconciliations = (
            self._pending_reconciliations() if self._pending_reconciliations is not None else 0
        )
        attention = None
        if self._attention is not None:
            attention = self._attention.collect(
                today,
                [p["month"] for p in savings["history"]],
                accounts.with_positions,
            )
        budget = self._budget_of_the_month()
        return {
            "as_of": today,
            "attention": attention,
            "fx_missing": list(engine.gaps.currencies),
            "currency": ledger.base_currency,
            "net_worth": net,
            "wealth": wealth["wealth"],
            "periods": periods,
            # 0.1.0.dev14: the same totals as the Portfolio page
            "investments": investments if investments.positions else None,
            "allocation": {
                "asset_class": dict(sorted(by_class.items())),
                "institution": {institutions.get(k, str(k)): v for k, v in by_institution.items()},
                "holder": {holders[k]: v for k, v in by_holder.items()},
            },
            "accounts": accounts.figures,
            "liquidity": liquidity,
            # of the advances to justify: already taken off the liquidity
            **({"liquidity_foreign": liquid.foreign} if liquid.foreign else {}),
            "planned_expenses_horizon": planned_total,
            "coverage": liquidity - planned_total,
            "horizon_months": horizon,
            "savings": savings,
            # absent until a budget is accepted
            **({"budget": budget} if budget else {}),
            "about": about,  # 1.0.1: which items each notice is about
            "warnings": {
                "stale_prices": bool(flags & Flag.STALE_PRICE),
                "stale_fx": bool(flags & Flag.STALE_FX),
                "unpriced": bool(flags & Flag.UNPRICED),
                "unpaired_transfers": bool(flags & Flag.UNPAIRED_TRANSFER),
                "prices_in_review": review or 0,
                "imports_in_preview": previews or 0,
                "failing_sources": failing_sources,
                **({"provider_off": provider_off} if provider_off else {}),
                "pending_reconciliations": reconciliations,
                "uncategorized_last_month": uncategorized or 0,
                **wealth["warnings"],
                **({"advances_reopened": advances_reopened} if advances_reopened else {}),
                "invalid_transfer_groups": _invalid_groups(ledger, calc),
            },
        }

    def _budget_of_the_month(self) -> dict[str, Any] | None:
        if self._budget is None:
            return None
        try:  # never in the way of the Summary
            return self._budget.home(SYSTEM_ACTOR)
        except (CashflowDomainError, FxMissing):
            return None

    def _savings(self, today: date, ledger: Ledger | None) -> dict[str, Any]:
        """Last complete month, month to date, 12-month rate and the trend of the last months
        (5.10); None or empty when not computable."""
        current = month_start(today)
        report: MonthReport | None
        try:
            if ledger is None:
                figures = last_month_savings(self._cashflow, today)
                report, series = self._cashflow.trend(SYSTEM_ACTOR, current, months=TREND_MONTHS)
            else:
                last, report, series = self._cashflow.recent(
                    SYSTEM_ACTOR, current, months=TREND_MONTHS, ledger=ledger
                )
                figures = headline_of(add_months(current, -1), last)
        except CashflowDomainError:  # one of them may still be computable by itself
            figures = last_month_savings(self._cashflow, today, ledger=ledger)
            report, series = None, []
        to_date, history = self._history(current, report, series)
        return {
            "month": figures.month,
            "last_month": figures.savings,
            "rate_12m": figures.rate_12m,
            "current_month": to_date,
            "history": history,
        }

    @staticmethod
    def _history(
        current: date, report: MonthReport | None, series: list[MonthStats]
    ) -> tuple[Money | None, list[dict[str, Any]]]:
        """The month to date and the months of the chart, from the first one with movements."""
        if report is None:
            return None, []
        first = report.first_month
        if first is None or first > month_end(current):
            return None, []
        # the current month from the ledger up to today, not up to the end of the month
        stats = [*series[:-1], report.stats]
        history = [
            {"month": x.month, "savings": x.savings, "partial": x.month == current}
            for x in stats
            if first <= month_end(x.month)
        ]
        return report.stats.savings, history
