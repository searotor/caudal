"""The reports that only look back: result, comparison, costs, falls, concentration, and the
answers of all seven in one page (SPEC 16.4.3). Nothing is written."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import HOUSEHOLD, Engine
from app.core.calc.attribution import attribute, fees_without_instrument, unknowns
from app.core.calc.benchmark import compare, fixed_index, mix_index, not_known
from app.core.calc.cashflow import add_months
from app.core.calc.concentration import guaranteed_money, weights
from app.core.calc.costs import NO_MANAGER, projected, recorded_fees, yearly_cost
from app.core.calc.drawdown import levels, twr_index, worst_fall
from app.core.calc.model import DailyPoint
from app.core.calc.numeric import HUNDRED, ZERO, calc_context
from app.core.calc.periods import period_start
from app.core.roles import require_viewer
from app.core.types import (
    POSITIONS_SCOPE_MAX,
    Actor,
    Money,
    MovementType,
    Pct,
    Rate,
    positions_scope,
)
from app.db import models as m
from app.db.generation_cache import GenerationCache
from app.portfolios.planning import PlanningService
from app.portfolios.review import (
    allocation_line,
    allocations_line,
    comparison_line,
    concentration_line,
    costs_line,
    falls_line,
    result_line,
    sale_line,
)
from app.portfolios.scopes import positions_in
from app.portfolios.service import PortfolioError
from app.portfolios.settings import portfolio_settings
from app.portfolios.types import (
    ComparisonPoint,
    ComparisonReport,
    ConcentrationReport,
    CostLine,
    CostProjection,
    CostReport,
    FallsReport,
    GuaranteeLine,
    IndexPoint,
    Missing,
    ReportScope,
    ResultLine,
    ResultReport,
    ReviewLine,
    WeightLine,
)

ONE_DAY = timedelta(days=1)
PROJECTION_YEARS = 10
FEE_MONTHS = 12
YEAR_DAYS = 365  # of values, before saying anything of the falls
RETURN_RANGE = Decimal(-20), Decimal(100)  # the same as the rate of a reference
# What the page «Review» asks the reports for: there is nobody to type it
REVIEW_SALE = Decimal(1000)
REVIEW_DROP = Decimal(40)
LONG_AGO = date(1900, 1, 1)  # the reports start at the first movement anyway
Position = tuple[int, int]  # account, instrument
_OWNERS = {"portfolio": m.Portfolio, "holder": m.Holder, "institution": m.Institution}


@dataclass(frozen=True)
class _Asked:
    """The positions of a report between two days, and what is not known of them."""

    engine: Engine
    positions: Mapping[Position, Decimal]  # every one, with its weight
    begin: date  # not before the first movement: there is nothing earlier to look at
    known: Mapping[Position, Decimal]  # those that can have figures
    missing: tuple[Missing, ...]


class PortfolioAnalysis:
    def __init__(
        self,
        factory: sessionmaker[Session],
        engine: Callable[[Actor], Engine],
        planning: PlanningService,
    ) -> None:
        self._factory = factory
        self._engine = engine
        self._planning = planning
        self._results: GenerationCache[tuple[date, ReportScope, date, date], ResultReport] = (
            GenerationCache(32)
        )
        self._comparisons: GenerationCache[
            tuple[date, ReportScope, int, date, date], ComparisonReport
        ] = GenerationCache(8)  # each one has a point per day
        self._falls: GenerationCache[tuple[date, ReportScope, date, date, Pct], FallsReport] = (
            GenerationCache(8)
        )

    # ------------------------------------------------------------------ 1. result

    def result(self, actor: Actor, scope: ReportScope, start: date, end: date) -> ResultReport:
        """The gain of each position. Those with something in `missing` have no line and are not
        in the total nor in the returns."""
        require_viewer(actor)
        engine = self._engine(actor)
        return self._results.get(
            (engine.today, scope, start, end), lambda: self._result(engine, scope, start, end)
        )

    def _result(self, engine: Engine, scope: ReportScope, start: date, end: date) -> ResultReport:
        asked = self._ask(engine, scope, start, end)
        ledger, calc = engine.ledger, engine.calc
        fees = fees_without_instrument(ledger, _whole_accounts(asked), start, end)
        if not asked.known or asked.begin > end:
            return ResultReport(scope, start, end, (), fees, -fees, None, None, asked.missing)
        found = attribute(calc, ledger, positions_scope(asked.known), asked.begin, end)
        lines = [
            ResultLine(
                account_id=account_id,
                instrument_id=instrument_id,
                value_start=x.value_start,
                value_end=x.value_end,
                inflow=x.inflow,
                outflow=x.outflow,
                income=x.income,
                gain=x.gain,
                gain_currency=x.gain_currency,
                gain_instrument=x.gain_instrument,
                twr=x.twr,
                xirr=x.xirr,
                flags=x.flags,
            )
            for (account_id, instrument_id), x in found.lines.items()
        ]
        lines.sort(key=lambda x: (-x.gain, x.account_id, x.instrument_id))
        with calc_context():
            total = found.gain - fees
        return ResultReport(
            scope, start, end, tuple(lines), fees, total, found.twr, found.xirr, asked.missing
        )

    def estimated_positions(self, actor: Actor, scope: ReportScope) -> frozenset[Position]:
        """Those opened with units whose cost was estimated, to say so next to their figures."""
        require_viewer(actor)
        engine = self._engine(actor)
        with self._factory() as session:
            _check_owner(session, scope)
            rows = session.execute(
                select(m.Movement.account_id, m.Movement.instrument_id)
                .where(m.Movement.cost_estimated.is_(True), m.Movement.instrument_id.is_not(None))
                .distinct()
            )
            return frozenset(positions_in(session, engine, scope)) & {(a, i) for a, i in rows}

    # ------------------------------------------------------------------ 2. comparison

    def comparison(
        self, actor: Actor, scope: ReportScope, reference_id: int, start: date, end: date
    ) -> ComparisonReport:
        """The same money in a reference. `compared_until` is None when it goes up to `end`. No
        figures and nothing in `missing`: there was no money to compare."""
        require_viewer(actor)
        engine = self._engine(actor)
        return self._comparisons.get(
            (engine.today, scope, reference_id, start, end),
            lambda: self._comparison(engine, scope, reference_id, start, end),
        )

    def _comparison(
        self, engine: Engine, scope: ReportScope, reference_id: int, start: date, end: date
    ) -> ComparisonReport:
        with self._factory() as session:
            reference = session.get(m.Reference, reference_id)
            if reference is None:
                raise PortfolioError("E_NOT_FOUND")
            rate = reference.annual_rate_pct
            parts = _parts(session, reference_id)
        asked = self._ask(engine, scope, start, end)
        empty = ComparisonReport(scope, reference_id, start, end, None, missing=asked.missing)
        if rate is None and not parts:
            return replace(empty, missing=(*asked.missing, Missing("reference")))
        if asked.missing or not asked.known or asked.begin > end:
            return empty
        ledger, calc = engine.ledger, engine.calc
        points, v_before = _with_money(asked, end)
        if not points:
            return empty
        first = points[0].on - ONE_DAY if v_before != 0 else points[0].on
        moved = [p.on for p in points if p.inflow or p.outflow]
        index: Sequence[tuple[date, Rate]]
        if rate is not None:
            index = fixed_index(rate, first, end)
        else:
            unknown = not_known(calc, ledger, parts, [first, *moved, end])
            if unknown:
                return replace(
                    empty,
                    missing=tuple(
                        Missing(x.code, instrument_id=x.instrument_id, on=x.on) for x in unknown
                    ),
                )
            index = mix_index(calc, ledger, parts, first, end)
        found = compare(points, v_before, dict(index))
        if found is None:
            return empty
        _, value, in_reference = found.points[-1]
        return ComparisonReport(
            scope=scope,
            reference_id=reference_id,
            start=start,
            end=end,
            compared_until=found.stopped_on,
            value_end=value,
            reference_end=in_reference,
            twr=found.twr,
            reference_twr=found.reference_twr,
            worst=found.worst,
            reference_worst=found.reference_worst,
            points=tuple(ComparisonPoint(*x) for x in found.points),
        )

    def distributing(self, actor: Actor, reference_id: int) -> tuple[int, ...]:
        """The instruments of a reference that have paid a dividend in some account: their price
        alone says less than what they give."""
        require_viewer(actor)
        with self._factory() as session:
            if session.get(m.Reference, reference_id) is None:
                raise PortfolioError("E_NOT_FOUND")
            return tuple(
                session.scalars(
                    select(m.Movement.instrument_id)
                    .join(
                        m.ReferencePart,
                        m.ReferencePart.instrument_id == m.Movement.instrument_id,
                    )
                    .where(
                        m.ReferencePart.reference_id == reference_id,
                        m.Movement.type == MovementType.DIVIDEND,
                    )
                    .distinct()
                    .order_by(m.Movement.instrument_id)
                )
            )

    # ------------------------------------------------------------------ what they all ask

    def _ask(
        self,
        engine: Engine,
        scope: ReportScope,
        start: date,
        end: date,
        *,
        only_end: bool = False,
    ) -> _Asked:
        """`only_end`: what is not known on the days before `end` does not matter."""
        if not start <= end <= engine.today:
            raise PortfolioError("E_PORTFOLIO_VALUE")
        with self._factory() as session:
            _check_owner(session, scope)
            positions = positions_in(session, engine, scope)
            left_out = _left_out(session, engine, scope)
        if len(positions) > POSITIONS_SCOPE_MAX:
            raise PortfolioError("E_PORTFOLIO_SCOPE_LIMIT")
        calc = engine.calc
        firsts = [d for a, _ in positions if (d := calc.first_activity(a)) is not None]
        begin = max(start, min(firsts, default=start))
        since = end + ONE_DAY if only_end else begin  # it also looks at the day before
        unknown = unknowns(calc, engine.ledger, positions, since, end) if begin <= end else []
        stopped = frozenset[Position]().union(*(x.positions for x in unknown))
        return _Asked(
            engine=engine,
            positions=positions,
            begin=begin,
            known={p: w for p, w in positions.items() if p not in stopped},
            missing=(
                *(Missing("fx", account_id=a, on=engine.gaps.first_on) for a in left_out),
                *(Missing(x.code, x.instrument_id, x.account_id, x.on) for x in unknown),
            ),
        )

    # ------------------------------------------------------------------ 5. costs

    def costs(self, actor: Actor, scope: ReportScope, return_pct: Pct | None = None) -> CostReport:
        """Of the positions of today and of those that paid a fee in the last 12 months. `fees`
        has every one, `unassigned_fees` too. A fund without its cost written is in `missing`:
        then there is neither percentage nor projection. The projection takes off only the cost
        of the products. A share or a bond without a cost has none."""
        require_viewer(actor)
        if return_pct is not None and not (
            return_pct.is_finite() and RETURN_RANGE[0] <= return_pct <= RETURN_RANGE[1]
        ):
            raise PortfolioError("E_PORTFOLIO_VALUE")
        engine = self._engine(actor)
        asked = self._ask(engine, scope, engine.today, engine.today, only_end=True)
        calc, ledger, today = engine.calc, engine.ledger, engine.today
        start = add_months(today, -FEE_MONTHS) + ONE_DAY
        with self._factory() as session:
            written = {
                i: pct
                for i, pct in session.execute(
                    select(m.Instrument.id, m.Instrument.annual_cost_pct).where(
                        m.Instrument.annual_cost_pct.is_not(None)
                    )
                )
                if pct is not None
            }
        paid = recorded_fees(calc, ledger, start, today)
        unassigned = fees_without_instrument(ledger, _whole_accounts(asked), start, today)
        values = _values(asked, today)
        missing = list(asked.missing)
        lines: list[CostLine] = []
        costed: list[tuple[Money, Pct]] = []
        with calc_context():
            for key, weight in asked.known.items():
                value, fees = values.get(key, ZERO), weight * paid.get(key, ZERO)
                if not value and not fees:
                    continue
                pct = written.get(key[1])
                known = ZERO if pct is None and calc.instruments[key[1]].kind in NO_MANAGER else pct
                if known is not None:
                    costed.append((value, known))
                elif value:
                    lacks = Missing("annual_cost", key[1])
                    if lacks not in missing:
                        missing.append(lacks)
                cost = None if known is None else yearly_cost(value, known)
                lines.append(CostLine(*key, value, pct, cost, fees))
            lines.sort(
                key=lambda x: (-((x.annual_cost or ZERO) + x.fees), x.account_id, x.instrument_id)
            )
            total = sum((x.value for x in lines), ZERO)
            products = sum((x.annual_cost for x in lines if x.annual_cost is not None), ZERO)
            all_fees = sum((x.fees for x in lines), ZERO) + unassigned
            pct_of_value = (
                (products + all_fees) * HUNDRED / total if total > 0 and not missing else None
            )
        projection = None
        if return_pct is not None and not missing:
            projection = CostProjection(
                return_pct, PROJECTION_YEARS, *projected(costed, return_pct, PROJECTION_YEARS)
            )
        return CostReport(
            scope, today, tuple(lines), unassigned, products, all_fees, pct_of_value, projection,
            tuple(missing),
        )  # fmt: skip

    # ------------------------------------------------------------------ 6. falls

    def falls(
        self, actor: Actor, scope: ReportScope, start: date, end: date, equity_drop_pct: Pct
    ) -> FallsReport:
        """`worst_today` and `equity_drop` are what would be lost, 0 or more. With less than a year
        of values, or with a position that is not known, only the second one."""
        require_viewer(actor)
        if not (equity_drop_pct.is_finite() and 0 <= equity_drop_pct <= HUNDRED):
            raise PortfolioError("E_PORTFOLIO_VALUE")
        engine = self._engine(actor)
        return self._falls.get(
            (engine.today, scope, start, end, equity_drop_pct),
            lambda: self._falls_of(engine, scope, start, end, equity_drop_pct),
        )

    def _falls_of(
        self, engine: Engine, scope: ReportScope, start: date, end: date, drop_pct: Pct
    ) -> FallsReport:
        asked = self._ask(engine, scope, start, end)
        instruments = engine.calc.instruments
        with calc_context():
            values = _values(asked, end)
            value = sum(values.values(), ZERO)
            equity = sum(
                (v for (_, i), v in values.items() if instruments[i].asset_class == "equity"), ZERO
            )
            report = FallsReport(
                scope, start, end, value, equity, None, None, None, None,
                drop_pct, equity * drop_pct / HUNDRED, (), asked.missing,
            )  # fmt: skip
            if asked.missing:
                return report
            empty = not asked.known or asked.begin > end
            points, v_before = ([], ZERO) if empty else _with_money(asked, end)
            if len(points) < YEAR_DAYS:
                return replace(report, missing=(Missing("history"),))
            index = twr_index(points, v_before)
            found, worst = levels(index), worst_fall(index)
            return replace(
                report,
                worst=worst,
                worst_today=None if worst is None else -value * worst.pct / HUNDRED,
                from_peak=found[-1].fall,
                peak_on=found[-1].peak_on,
                points=tuple(IndexPoint(x.on, x.index, x.fall) for x in found),
            )

    # ------------------------------------------------------------------ 7. concentration

    def concentration(self, actor: Actor, scope: ReportScope) -> ConcentrationReport:
        """The weights are of the positions, without cash. The guarantee is of the cash and the
        deposits of the holders and institutions of the scope; a portfolio has none."""
        require_viewer(actor)
        engine = self._engine(actor)
        asked = self._ask(engine, scope, engine.today, engine.today, only_end=True)
        ledger, today = engine.ledger, engine.today
        with self._factory() as session:
            settings = portfolio_settings(session)
        missing = list(asked.missing)
        by: tuple[dict[str, Money], ...] = tuple(defaultdict(lambda: ZERO) for _ in range(4))
        guarantee: list[GuaranteeLine] = []
        with calc_context():
            for (account_id, instrument_id), value in _values(asked, today).items():
                instrument = ledger.instruments[instrument_id]
                institution = ledger.accounts[account_id].institution_id
                keys = str(instrument_id), str(institution), instrument.asset_class
                for group, key in zip(by, (*keys, instrument.currency), strict=True):
                    group[key] += value
            if scope.kind != "portfolio":
                cash: dict[int, Money] = defaultdict(lambda: ZERO)
                for h in engine.calc.holdings(HOUSEHOLD, today):
                    if h.instrument_id is None:
                        cash[h.account_id] += h.value_base
                shared = guaranteed_money(cash, ledger.accounts)
                limit = settings.deposit_guarantee_limit
                guarantee = [
                    GuaranteeLine(holder, institution, money, money > limit)
                    for (holder, institution), money in sorted(
                        shared.items(), key=lambda x: (-x[1], x[0])
                    )
                    if scope.kind == "all"
                    or scope.id == (holder if scope.kind == "holder" else institution)
                ]
                said = {x.account_id for x in missing if x.code == "fx"}
                missing += [
                    Missing("fx", account_id=a, on=engine.gaps.first_on)
                    for a in sorted(engine.gaps.account_ids - said)
                    if _has_account(engine, scope, a)
                ]
            total = sum(by[0].values(), ZERO)
        limit_pct = settings.concentration_limit_pct
        instruments, institutions, classes, currencies = (_weight_lines(x, limit_pct) for x in by)
        return ConcentrationReport(
            scope=scope,
            on=today,
            total=total,
            limit_pct=limit_pct,
            by_instrument=instruments,
            by_institution=institutions,
            by_class=classes,
            by_currency=currencies,
            guarantee_limit=settings.deposit_guarantee_limit,
            guarantee=tuple(guarantee),
            missing=tuple(missing),
        )

    # ------------------------------------------------------------------ the page «Review»

    def review(self, actor: Actor, scope: ReportScope) -> Sequence[ReviewLine]:
        """The seven answers, in the order of the reports: `app/portfolios/review.py` lists them.
        The result and the comparison are of the last 12 months; the falls, of all there is."""
        require_viewer(actor)
        today = self._engine(actor).today
        start = period_start("1y", today)  # as the reports open
        result = self.result(actor, scope, start, today)  # E_NOT_FOUND before anything else
        with self._factory() as session:
            portfolio = session.get(m.Portfolio, scope.id) if scope.kind == "portfolio" else None
            reference_id = None if portfolio is None else portfolio.reference_id
            aimed = [] if portfolio is not None else self._aimed(session, actor, scope)
        if portfolio is not None and scope.id is not None:
            allocation = allocation_line(self._planning.rebalance(actor, scope.id))
        else:
            allocation = allocations_line([self._planning.rebalance(actor, x) for x in aimed])
        return (
            result_line(result),
            comparison_line(
                None
                if reference_id is None
                else self.comparison(actor, scope, reference_id, start, today)
            ),
            allocation,
            sale_line(self._planning.sale(actor, scope, REVIEW_SALE)),
            costs_line(self.costs(actor, scope)),
            falls_line(self.falls(actor, scope, LONG_AGO, today, REVIEW_DROP)),
            concentration_line(self.concentration(actor, scope)),
        )

    def _aimed(self, session: Session, actor: Actor, scope: ReportScope) -> list[int]:
        """The portfolios with targets that have a position in the scope."""
        positions = positions_in(session, self._engine(actor), scope)
        rows = session.execute(
            select(
                m.PortfolioPosition.portfolio_id,
                m.PortfolioPosition.account_id,
                m.PortfolioPosition.instrument_id,
            )
            .join(m.Portfolio, m.Portfolio.id == m.PortfolioPosition.portfolio_id)
            .where(
                m.Portfolio.archived_at.is_(None),
                m.PortfolioPosition.portfolio_id.in_(
                    select(m.PortfolioTarget.portfolio_id).where(
                        m.PortfolioTarget.target_pct.is_not(None)
                    )
                ),
            )
        )
        return sorted({p for p, a, i in rows if (a, i) in positions})


def _with_money(asked: _Asked, end: date) -> tuple[list[DailyPoint], Money]:
    """The daily values of what is known from its first day with money, and what it was worth on
    the day before. No points when there was never any."""
    calc, chosen = asked.engine.calc, positions_scope(asked.known)
    v_before = calc.value(chosen, asked.begin - ONE_DAY)
    points = calc.daily(chosen, asked.begin, end)
    if v_before == 0:
        first = next((k for k, p in enumerate(points) if p.value or p.inflow or p.outflow), None)
        points = [] if first is None else points[first:]
    return points, v_before


def _values(asked: _Asked, on: date) -> Mapping[Position, Money]:
    """What each known position is worth, by its weight and with what is on its way to it."""
    out: dict[Position, Money] = defaultdict(lambda: ZERO)
    if asked.known:
        with calc_context():
            for h in asked.engine.calc.holdings(positions_scope(asked.known), on):
                if h.instrument_id is not None:
                    out[(h.account_id, h.instrument_id)] += h.value_base
    return out


def _weight_lines(values: Mapping[str, Money], limit_pct: Pct | None) -> tuple[WeightLine, ...]:
    return tuple(WeightLine(x.key, x.value, x.pct, x.over) for x in weights(values, limit_pct))


def _has_account(engine: Engine, scope: ReportScope, account_id: int) -> bool:
    account = engine.ledger.accounts[account_id]
    if scope.kind == "holder":
        return scope.id in account.shares
    return scope.kind == "all" or account.institution_id == scope.id


def _check_owner(session: Session, scope: ReportScope) -> None:
    if scope.kind != "all" and (
        scope.id is None or session.get(_OWNERS[scope.kind], scope.id) is None
    ):
        raise PortfolioError("E_NOT_FOUND")


def _left_out(session: Session, engine: Engine, scope: ReportScope) -> list[int]:
    """The accounts of the scope with positions that lack an exchange rate."""
    if not engine.gaps.account_ids:
        return []
    query = (
        select(m.Movement.account_id)
        .where(
            m.Movement.account_id.in_(engine.gaps.account_ids),
            m.Movement.instrument_id.is_not(None),
        )
        .distinct()
        .order_by(m.Movement.account_id)
    )
    if scope.kind == "portfolio":
        query = query.join(
            m.PortfolioPosition,
            (m.PortfolioPosition.account_id == m.Movement.account_id)
            & (m.PortfolioPosition.instrument_id == m.Movement.instrument_id),
        ).where(m.PortfolioPosition.portfolio_id == scope.id)
    elif scope.kind == "holder":
        query = query.join(
            m.AccountHolder, m.AccountHolder.account_id == m.Movement.account_id
        ).where(m.AccountHolder.holder_id == scope.id)
    elif scope.kind == "institution":
        query = query.join(m.Account, m.Account.id == m.Movement.account_id).where(
            m.Account.institution_id == scope.id
        )
    return list(session.scalars(query))


def _whole_accounts(asked: _Asked) -> dict[int, Decimal]:
    """The accounts with every position in the report, and their weight: only then are the fees
    that name no instrument its own (SPEC 16.4.2)."""
    weights = {account_id: w for (account_id, _), w in asked.positions.items()}
    return {
        account_id: w
        for account_id, w in weights.items()
        if all(
            (account_id, i) in asked.positions
            for i in asked.engine.calc.position_instruments(account_id)
        )
    }


def _parts(session: Session, reference_id: int) -> dict[int, Pct]:
    rows = session.execute(
        select(m.ReferencePart.instrument_id, m.ReferencePart.weight_pct)
        .where(m.ReferencePart.reference_id == reference_id)
        .order_by(m.ReferencePart.instrument_id)
    )
    return {instrument_id: weight for instrument_id, weight in rows}
