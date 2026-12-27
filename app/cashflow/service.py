"""Income, expenses and savings: the read service of SPEC 5.10 (phase 4b).

``CashflowService`` loads the household ledger and the categories of the movements, runs the pure
calculations of ``app.core.calc.cashflow`` and returns their results; the screens, ``.json``
series and sensors of phase 5 use it and nothing else. It writes nothing.

* ``month``: the statistics of one month, the 3 and 12 month averages that end in it and the
  comparison with the previous month, the same month a year earlier and the 12-month average;
* ``series``: the statistics of the last N months (the 12-month summary);
* ``bridge`` and ``bridge_series``: ΔV = S + R + X per month for the household scope, with the
  performance summary of the existing engine;
* ``projection``: the simulation of 5.10 with validated parameters (they are never stored).

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, ``guest`` gets ``PermissionError("E_FORBIDDEN")``
from every method. Bad parameters raise ``CashflowParamError`` (the HTTP layer answers 400);
other refusals are ``CashflowServiceError``. Codes are closed; no message carries an amount.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.advances.splits import AdvancesState, advance_shares, load_advances
from app.cashflow.counted import applied_links, load_counted
from app.cashflow.errors import CashflowDomainError
from app.core.calc import Calculator
from app.core.calc.advances import own_part
from app.core.calc.cashflow import (
    CashflowCalculator,
    CashflowError,
    CompareKey,
    add_months,
    apply_loan_splits,
    cashflow_rows_from_ledger,
    exact_context,
    month_end,
    month_start,
    planned_in_base_lenient,
    project,
    wealth_bridge,
)
from app.core.calc.forecast import (
    PlannedItemsSource,
    covered_movements,
    estimated_monthly_savings,
    unplanned_average,
)
from app.core.calc.model import (
    FxMissing,
    Ledger,
    MonthStats,
    ProjectionPoint,
    RollingStats,
    WealthBridge,
)
from app.core.calc.numeric import calc_context
from app.core.categorize import CATEGORIZABLE_TYPES
from app.core.roles import require_viewer
from app.core.types import Actor, Money, Scope, ScopeKind
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.engine import write_generation
from app.db.repository import (
    SqlLedgerRepository,
    balance_date,
    base_currency,
    liquidity_horizon_months,
    load_fx_series,
)
from app.forecast.present import money
from app.reports.links import Scope as LinkScope
from app.wealth.splits import load_splits

HOUSEHOLD: Final = Scope(ScopeKind.HOUSEHOLD)
MAX_SERIES_MONTHS: Final = 120
MIN_MONTH: Final = date(1900, 1, 1)

# SPEC 4.2 settings of the projection: default and range.
DEFAULT_RETURN_PCT: Final = Decimal("3.00")
RETURN_PCT_RANGE: Final = (Decimal(-20), Decimal(20))
DEFAULT_HORIZON_MONTHS: Final = 120
HORIZON_RANGE: Final = (12, 600)
DEFAULT_SAVINGS_WINDOW: Final = 12
SAVINGS_WINDOWS: Final = (3, 12)

# The fixed text of every projection screen (SPEC 5.10, criterion 9 of phase 4b). Phase 5's
# template prints it from here; it is a constant, never built from user input.
SIMULATION_TEXT: Final[Mapping[str, str]] = {
    "es": (
        "Simulación con supuestos constantes elegidos por ti. No es una previsión ni un consejo "
        "de inversión; la rentabilidad real varía y puede ser negativa."
    ),
    "en": (
        "Simulation with constant assumptions chosen by you. It is not a forecast or investment "
        "advice; the actual return varies and can be negative."
    ),
}

E_MONTH_RANGE: Final = "E_MONTH_RANGE"
E_SERIES_RANGE: Final = "E_SERIES_RANGE"
E_ACCOUNT_NOT_FOUND: Final = "E_ACCOUNT_NOT_FOUND"
E_PROJECTION_RETURN: Final = "E_PROJECTION_RETURN"
E_PROJECTION_WINDOW: Final = "E_PROJECTION_WINDOW"
E_PROJECTION_MONTHS: Final = "E_PROJECTION_MONTHS"
E_FX_MISSING: Final = "E_FX_MISSING"
E_LOCALE: Final = "E_LOCALE"
W_PLANNED_FX_MISSING: Final = "W_PLANNED_FX_MISSING"

_DECIMAL_TEXT = re.compile(r"-?[0-9]{1,3}(\.[0-9]{1,6})?")


class CashflowServiceError(CashflowDomainError):
    """A refused request; ``code`` is a closed ``E_*`` code."""


class CashflowParamError(CashflowServiceError):
    """A parameter out of range or of the wrong type (HTTP 400)."""


def simulation_text(locale: str) -> str:
    """The fixed simulation text in ``es`` or ``en`` (``E_LOCALE`` otherwise)."""
    try:
        return SIMULATION_TEXT[locale]
    except KeyError:
        raise CashflowParamError(E_LOCALE) from None


@dataclass(frozen=True, slots=True)
class MonthReport:
    stats: MonthStats
    rolling3: RollingStats
    rolling12: RollingStats
    # "prev", "prev_year" and "avg12" -> metric -> difference or fraction; None = not computable
    compare: Mapping[CompareKey, Mapping[str, Decimal | None]]
    first_month: date | None  # month of the oldest categorizable movement (household or account)
    # Closed codes of what the figures leave out: ``W_PLANNED_FX_MISSING`` = a planned expense in
    # a currency without a rate is not in the planned amounts.
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BridgeSeries:
    months: tuple[WealthBridge, ...]
    total: WealthBridge  # sums of the months (``month`` = the last one)


@dataclass(frozen=True, slots=True)
class Projection:
    """The simulation. ``points`` is empty when the average savings are not computable."""

    start: date  # month of ``p0`` (the last complete month)
    p0: Money
    monthly_savings: Money | None
    return_pct: Decimal
    savings_window: int
    horizon_months: int
    points: tuple[ProjectionPoint, ...]

    def text(self, locale: str) -> str:
        """The fixed text that must accompany the projection."""
        return simulation_text(locale)


def _calc_error(error: Exception) -> CashflowServiceError:
    code = error.code if isinstance(error, CashflowError) else E_FX_MISSING
    return CashflowServiceError(code)


def _decimal_param(value: Decimal | int | str, code: str) -> Decimal:
    """A number from a request: ``Decimal``, ``int`` or plain decimal text (no exponent)."""
    if isinstance(value, bool):
        raise CashflowParamError(code)
    if isinstance(value, str):
        if not _DECIMAL_TEXT.fullmatch(value):
            raise CashflowParamError(code)
        try:
            return Decimal(value)
        except InvalidOperation:  # pragma: no cover - the pattern only admits numbers
            raise CashflowParamError(code) from None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, Decimal) and value.is_finite():
        return value
    raise CashflowParamError(code)


def _int_param(value: int | str, code: str) -> int:
    if isinstance(value, bool):
        raise CashflowParamError(code)
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]{1,4}", value):
            raise CashflowParamError(code)
        return int(value)
    if isinstance(value, int):
        return value
    raise CashflowParamError(code)


_BUILT_MAX: Final = 4


def _pending(advances: AdvancesState, ledger: Ledger, on: date) -> Money:
    """What is pending of the advances to justify on `on`, which is not part of the net worth."""
    value, missing = advances.pending(on, ledger.base_currency, ledger.fx)
    if missing:
        raise FxMissing(f"{E_FX_MISSING} on={on.isoformat()}")
    return value


class CashflowService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._repo = SqlLedgerRepository(factory)
        self._today = today or local_today_factory(factory)
        # The calculators already built, by cut-off date, until the next write (0.1.0.dev15):
        # building one reads the whole ledger, and the screens ask for the same dates again.
        self._lock = threading.Lock()
        self._generation = 0
        # each entry keeps the generations it was built at: any write since (in any session, see
        # `write_generation`) makes it stale, even inside the request that wrote
        self._built: dict[
            tuple[date, bool],  # cut-off date, without the extraordinary movements
            tuple[tuple[int, int], tuple[Ledger, CashflowCalculator, tuple[str, ...]]],
        ] = {}

    def invalidate(self) -> None:
        """Data may have changed: forget the calculators built so far."""
        with self._lock:
            self._generation += 1
            self._built.clear()

    # ------------------------------------------------------------------ loading

    def _calculator(
        self, session: Session, until: date, loaded: Ledger | None = None, *, without: bool = False
    ) -> tuple[Ledger, CashflowCalculator, tuple[str, ...]]:
        """`loaded`: a ledger already read up to a later date (the summary's), cut at `until`
        instead of being read again. Same result: prices and rates are only looked up on or
        before the dates asked for, all of them <= `until`."""
        if loaded is None:
            with self._lock:
                generation = (self._generation, write_generation())
                hit = self._built.get((until, without))
                if hit is not None and hit[0] == generation:
                    return hit[1]
            # a session opened after the generation was taken: the one passed in may hold an
            # older snapshot (it has already read), and a calculator built from it would be kept
            with self._factory() as fresh:
                built = self._build_calculator(fresh, until, None, without)
            with self._lock:
                if generation == (self._generation, write_generation()):
                    if len(self._built) >= _BUILT_MAX:
                        self._built.pop(next(iter(self._built)))
                    self._built.pop((until, without), None)
                    self._built[(until, without)] = (generation, built)
            return built
        return self._build_calculator(session, until, loaded, without)

    def _build_calculator(
        self, session: Session, until: date, loaded: Ledger | None, without: bool
    ) -> tuple[Ledger, CashflowCalculator, tuple[str, ...]]:
        if loaded is None:
            ledger = self._repo.load(until, session=session)
        else:
            ledger = replace(
                loaded, movements=[mv for mv in loaded.movements if mv.trade_date <= until]
            )
        categories = self._repo.load_categories(session=session)
        category_of = {
            mid: cid
            for mid, cid in session.execute(
                select(m.Movement.id, m.Movement.category_id).where(
                    m.Movement.category_id.is_not(None),
                    m.Movement.instrument_id.is_(None),
                    balance_date() <= until,
                    m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES)),
                )
            )
        }
        try:
            rows = cashflow_rows_from_ledger(ledger, category_of)
            splits = load_splits(session)
            if splits.by_movement:
                rows = apply_loan_splits(
                    rows,
                    splits.by_movement,
                    splits.amounts,
                    splits.interest_category,
                    splits.fees_category,
                )
            rows = own_part(rows, advance_shares(session))
            planned, skipped = planned_in_base_lenient(
                self._repo.load_planned_items(session=session),
                ledger.base_currency,
                ledger.fx,
                until,
            )
            marked = (
                frozenset(
                    session.scalars(select(m.Movement.id).where(m.Movement.extraordinary == "yes"))
                )
                if without
                else frozenset()
            )
            calc = CashflowCalculator(
                rows, categories, planned, base_currency=ledger.base_currency, without=marked
            )
        except (CashflowError, FxMissing) as error:
            raise _calc_error(error) from None
        warnings = (W_PLANNED_FX_MISSING,) if skipped else ()
        return ledger, calc, warnings

    @staticmethod
    def _check_month(month: date) -> date:
        if not isinstance(month, date) or not MIN_MONTH <= month <= date(2200, 12, 31):
            raise CashflowParamError(E_MONTH_RANGE)
        return month_start(month)

    @staticmethod
    def _check_months(months: int) -> None:
        if (
            not isinstance(months, int)
            or isinstance(months, bool)
            or not 1 <= months <= MAX_SERIES_MONTHS
        ):
            raise CashflowParamError(E_SERIES_RANGE)

    @staticmethod
    def _check_account(session: Session, account_id: int | None) -> None:
        if account_id is not None and session.get(m.Account, account_id) is None:
            raise CashflowServiceError(E_ACCOUNT_NOT_FOUND)

    # ------------------------------------------------------------------ statistics

    def month(
        self,
        month: date,
        actor: Actor,
        *,
        account_id: int | None = None,
        ledger: Ledger | None = None,
        without_extraordinary: bool = False,
    ) -> MonthReport:
        """Statistics of the calendar month of ``month`` (household, or one account).

        ``ledger``: the ledger already loaded by the caller up to a date on or after the end of
        the month (the summary), so that it is not read twice."""
        require_viewer(actor)
        start = self._check_month(month)
        with self._factory() as session:
            self._check_account(session, account_id)
            _ledger, calc, warnings = self._calculator(
                session, month_end(start), ledger, without=without_extraordinary
            )
        return self._report(calc, start, account_id, warnings)

    @staticmethod
    def _report(
        calc: CashflowCalculator, start: date, account_id: int | None, warnings: tuple[str, ...]
    ) -> MonthReport:
        try:
            return MonthReport(
                stats=calc.month(start, account_id),
                rolling3=calc.rolling(start, 3, account_id),
                rolling12=calc.rolling(start, 12, account_id),
                compare=calc.compare(start, account_id),
                first_month=calc.first_month(account_id),
                warnings=warnings,
            )
        except (CashflowError, FxMissing) as error:
            raise _calc_error(error) from None

    def series(
        self,
        actor: Actor,
        *,
        end_month: date | None = None,
        months: int = 12,
        account_id: int | None = None,
        without_extraordinary: bool = False,
    ) -> list[MonthStats]:
        """The statistics of the ``months`` months that end in ``end_month`` (default: the
        current month), oldest first: the data of the 12-month summary and of ``series.json``."""
        require_viewer(actor)
        self._check_months(months)
        end = self._check_month(end_month or self._today())
        with self._factory() as session:
            self._check_account(session, account_id)
            _ledger, calc, _warn = self._calculator(
                session, month_end(end), without=without_extraordinary
            )
        return [calc.month(add_months(end, -k), account_id) for k in range(months - 1, -1, -1)]

    def set_aside(
        self,
        actor: Actor,
        *,
        end_month: date | None = None,
        months: int = 12,
        account_id: int | None = None,
    ) -> dict[str, dict[str, str | int | None]]:
        """What «without extraordinary movements» leaves out of the months that end in
        ``end_month``, by side: value, number of movements and the link to them."""
        require_viewer(actor)
        self._check_months(months)
        end = self._check_month(end_month or self._today())
        first = add_months(end, -(months - 1))
        with self._factory() as session:
            self._check_account(session, account_id)
            _ledger, calc, _warn = self._calculator(session, month_end(end), without=True)
        found = [x for k in range(months) for x in calc.set_aside(add_months(first, k), account_id)]
        scope = LinkScope(() if account_id is None else (account_id,))
        out: dict[str, dict[str, str | int | None]] = {}
        for side in ("income", "expense"):
            mine = [x for x in found if x[0] == side]
            categories = {x[3] for x in mine}
            with calc_context():
                value = sum((x[1] for x in mine), Decimal(0))
            out[side] = {
                "value": money(value),
                "count": len({x[2] for x in mine}),
                "href": scope.href(
                    first,
                    month_end(end),
                    categories=[c for c in categories if c is not None],
                    uncategorized=side if None in categories else None,
                )
                + "&extra=yes"
                if mine
                else None,
            }
        return out

    def trend(
        self, actor: Actor, month: date, *, months: int, ledger: Ledger | None = None
    ) -> tuple[MonthReport, list[MonthStats]]:
        """``month`` and ``series`` ending in the same month from one calculator (the Summary).
        With ``ledger``, the caller's, nothing is read again."""
        require_viewer(actor)
        start = self._check_month(month)
        with self._factory() as session:
            _ledger, calc, warnings = self._calculator(session, month_end(start), ledger)
        report = self._report(calc, start, None, warnings)
        return report, [calc.month(add_months(start, -k)) for k in range(months - 1, -1, -1)]

    def recent(
        self, actor: Actor, month: date, *, months: int, ledger: Ledger
    ) -> tuple[MonthReport, MonthReport, list[MonthStats]]:
        """``month`` of the month before, and ``trend``, from one calculator (the Summary). The
        planned items in another currency of both months take the rate of ``month``."""
        require_viewer(actor)
        start = self._check_month(month)
        with self._factory() as session:
            _ledger, calc, warnings = self._calculator(session, month_end(start), ledger)
        return (
            self._report(calc, add_months(start, -1), None, warnings),
            self._report(calc, start, None, warnings),
            [calc.month(add_months(start, -k)) for k in range(months - 1, -1, -1)],
        )

    # ------------------------------------------------------------------ wealth bridge

    def _bridges(self, end: date, months: int) -> list[WealthBridge]:
        with self._factory() as session:
            ledger, calc, _warn = self._calculator(session, month_end(end))
            advances = load_advances(session)
        out: list[WealthBridge] = []
        try:
            engine = Calculator(ledger)
            for k in range(months - 1, -1, -1):
                first = add_months(end, -k)
                perf = engine.summary(HOUSEHOLD, first, month_end(first))
                bridge = wealth_bridge(calc.month(first), perf)
                before = _pending(advances, ledger, first - timedelta(days=1))
                with exact_context():  # the money of an advance does not move the net worth
                    moved = _pending(advances, ledger, month_end(first)) - before
                    if moved:
                        bridge = replace(
                            bridge,
                            delta_value=bridge.delta_value - moved,
                            other=bridge.other - moved,
                        )
                out.append(bridge)
        except (CashflowError, FxMissing) as error:
            raise _calc_error(error) from None
        return out

    def bridge(self, month: date, actor: Actor) -> WealthBridge:
        """ΔV = S + R + X of one month, household scope (exact identity)."""
        require_viewer(actor)
        return self._bridges(self._check_month(month), 1)[0]

    def bridge_series(
        self, actor: Actor, *, end_month: date | None = None, months: int = 12
    ) -> BridgeSeries:
        """The bridge of the last ``months`` months (12 by default) and their sum."""
        require_viewer(actor)
        self._check_months(months)
        end = self._check_month(end_month or self._today())
        parts = self._bridges(end, months)
        with exact_context():  # the sums keep S + R + X = ΔV digit by digit, however many digits
            total = WealthBridge(
                month=parts[-1].month,
                delta_value=sum((b.delta_value for b in parts), Decimal(0)),
                savings=sum((b.savings for b in parts), Decimal(0)),
                returns=sum((b.returns for b in parts), Decimal(0)),
                other=sum((b.other for b in parts), Decimal(0)),
            )
        return BridgeSeries(tuple(parts), total)

    # ------------------------------------------------------------------ projection

    def projection_defaults(self, actor: Actor) -> tuple[Decimal, int, int]:
        """(return %, horizon in months, savings window in months) from the settings."""
        require_viewer(actor)
        with self._factory() as session:
            return self._defaults(session)

    @staticmethod
    def _setting(session: Session, key: str) -> object:
        row = session.get(m.Setting, key)
        return None if row is None else json.loads(row.value)

    def _defaults(self, session: Session) -> tuple[Decimal, int, int]:
        ret = self._setting(session, "projection_return_pct")
        horizon = self._setting(session, "projection_horizon_months")
        window = self._setting(session, "projection_savings_window")
        ret_value = DEFAULT_RETURN_PCT
        if isinstance(ret, int | float | str) and not isinstance(ret, bool):
            try:
                candidate = Decimal(str(ret))
            except InvalidOperation:
                candidate = DEFAULT_RETURN_PCT
            if candidate.is_finite() and RETURN_PCT_RANGE[0] <= candidate <= RETURN_PCT_RANGE[1]:
                ret_value = candidate
        horizon_value = (
            horizon
            if isinstance(horizon, int)
            and not isinstance(horizon, bool)
            and HORIZON_RANGE[0] <= horizon <= HORIZON_RANGE[1]
            else DEFAULT_HORIZON_MONTHS
        )
        window_value = (
            window
            if isinstance(window, int) and window in SAVINGS_WINDOWS
            else DEFAULT_SAVINGS_WINDOW
        )
        return ret_value, horizon_value, window_value

    def _estimated_savings(self, window: int) -> Money | None:
        """s_est of SPEC 5.8.2 with the savings window: the planned items of the next 12 months
        plus the average of what was not planned. None, as before, unless there is data in all
        the months of the window."""
        today = self._today()
        with self._factory() as session:
            base = base_currency(session)
            fx = load_fx_series(session, base)
            items, _skipped = planned_in_base_lenient(
                self._repo.load_planned_items(session=session), base, fx, today
            )
            horizon = liquidity_horizon_months(session)
            counted = load_counted(
                session,
                None,
                since=add_months(month_start(today), -window),
                until=month_end(today),
            )
            linked = applied_links(session)
        covered = covered_movements(
            counted.rows,
            items,
            linked,
            counted.categories,
            today,
            horizon_months=horizon,
            window=window,
        )
        average = unplanned_average(
            counted.rows, covered, today, counted.first_month, window=window
        )
        if average is None or average.months < window:
            return None
        return estimated_monthly_savings([PlannedItemsSource(items)], average, today)

    def projection(
        self,
        actor: Actor,
        *,
        return_pct: Decimal | int | str | None = None,
        savings_window: int | str | None = None,
        horizon_months: int | str | None = None,
    ) -> Projection:
        """Simulation of SPEC 5.10 from the last complete month.

        The parameters (annual return in percent, window of the savings average in months,
        horizon in months) default to the settings and are checked against their ranges
        (-20..20, 3 or 12, 12..600): anything else is ``CashflowParamError`` (400). They are not
        stored. The simulation text (``Projection.text``) must always be shown with it.
        """
        require_viewer(actor)
        with self._factory() as session:
            d_ret, d_horizon, d_window = self._defaults(session)
        ret = d_ret if return_pct is None else _decimal_param(return_pct, E_PROJECTION_RETURN)
        if not RETURN_PCT_RANGE[0] <= ret <= RETURN_PCT_RANGE[1]:
            raise CashflowParamError(E_PROJECTION_RETURN)
        window = (
            d_window if savings_window is None else _int_param(savings_window, E_PROJECTION_WINDOW)
        )
        if window not in SAVINGS_WINDOWS:
            raise CashflowParamError(E_PROJECTION_WINDOW)
        horizon = (
            d_horizon if horizon_months is None else _int_param(horizon_months, E_PROJECTION_MONTHS)
        )
        if not HORIZON_RANGE[0] <= horizon <= HORIZON_RANGE[1]:
            raise CashflowParamError(E_PROJECTION_MONTHS)

        last = add_months(month_start(self._today()), -1)  # last complete month
        with self._factory() as session:
            ledger, _calc, _warn = self._calculator(session, month_end(last))
            advances = load_advances(session)
        try:
            p0 = Calculator(ledger).value(HOUSEHOLD, month_end(last))
            if advances.items:
                with calc_context():
                    p0 -= _pending(advances, ledger, month_end(last))
            savings = self._estimated_savings(window)
            points: list[ProjectionPoint] = (
                [] if savings is None else project(p0, savings, ret / Decimal(100), horizon, last)
            )
        except (CashflowError, FxMissing) as error:
            raise _calc_error(error) from None
        return Projection(last, p0, savings, ret, window, horizon, tuple(points))
