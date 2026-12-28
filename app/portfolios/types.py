"""What the reports of the portfolios say (SPEC 16.4.3). Money in the base currency, unrounded;
percentages from 0 to 100; rates of return as fractions, as in the engine.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from app.core.calc.drawdown import Fall
from app.core.types import Money, Pct, Rate

ReportScopeKind = Literal["all", "portfolio", "holder", "institution"]
MissingCode = Literal[
    "price",  # no price of the instrument on or before `on` (or in the 7 days before it)
    "fx",  # no exchange rate: the account is left out
    "annual_cost",  # `instrument.annual_cost_pct` is not written
    "reference",  # the portfolio has no reference
    "targets",  # the portfolio has no targets
    "history",  # less than a year of values
    "negative_units",  # the position sold more than it had
]


@dataclass(frozen=True)
class ReportScope:
    kind: ReportScopeKind
    id: int | None = None  # None only with "all"


@dataclass(frozen=True)
class Missing:
    """What is not known and where: with it, the figure is not given."""

    code: MissingCode
    instrument_id: int | None = None
    account_id: int | None = None
    on: date | None = None


# --------------------------------------------------------------------------- 1. result


@dataclass(frozen=True)
class ResultLine:
    """gain = value_end - value_start - inflow + outflow = gain_currency + gain_instrument.
    `outflow` has what was sold and `income`, the dividends."""

    account_id: int
    instrument_id: int
    value_start: Money
    value_end: Money
    inflow: Money
    outflow: Money
    income: Money
    gain: Money
    gain_currency: Money
    gain_instrument: Money
    twr: Rate | None  # "the fund"
    xirr: Rate | None  # "your money"; None: it cannot be computed
    flags: int = 0


@dataclass(frozen=True)
class ResultReport:
    """total = sum of `gain` - unassigned_fees, exactly."""

    scope: ReportScope
    start: date
    end: date
    lines: Sequence[ResultLine]  # the largest gain first
    unassigned_fees: Money  # fees of the accounts without an instrument
    total: Money
    twr: Rate | None
    xirr: Rate | None
    missing: Sequence[Missing] = ()


# --------------------------------------------------------------------------- 2. comparison


@dataclass(frozen=True)
class ComparisonPoint:
    on: date
    value: Money
    reference: Money


@dataclass(frozen=True)
class ComparisonReport:
    """With something in `missing` there are no figures; the points stop at `compared_until`
    when a withdrawal was more than the reference would have had."""

    scope: ReportScope
    reference_id: int
    start: date
    end: date
    compared_until: date | None
    value_end: Money | None = None
    reference_end: Money | None = None
    twr: Rate | None = None
    reference_twr: Rate | None = None
    worst: Fall | None = None
    reference_worst: Fall | None = None
    points: Sequence[ComparisonPoint] = ()
    missing: Sequence[Missing] = ()


# --------------------------------------------------------------------------- 5. costs


@dataclass(frozen=True)
class CostLine:
    account_id: int
    instrument_id: int
    value: Money
    annual_cost_pct: Pct | None
    annual_cost: Money | None  # value x percentage
    fees: Money  # recorded in the last 12 months


@dataclass(frozen=True)
class CostProjection:
    """In 10 years, with the yearly return before costs that the user types."""

    return_pct: Pct
    years: int
    with_costs: Money
    without_costs: Money


@dataclass(frozen=True)
class CostReport:
    scope: ReportScope
    on: date
    lines: Sequence[CostLine]
    unassigned_fees: Money
    products: Money  # of the instruments whose cost is known
    fees: Money
    pct_of_value: Pct | None  # None while a cost is missing
    projection: CostProjection | None = None
    missing: Sequence[Missing] = ()


# --------------------------------------------------------------------------- 6. falls


@dataclass(frozen=True)
class IndexPoint:
    on: date
    index: Decimal  # 1 at the start
    fall: Pct  # from the highest so far, 0 or less


@dataclass(frozen=True)
class FallsReport:
    scope: ReportScope
    start: date
    end: date
    value: Money
    equity: Money  # the part in shares and equity funds
    worst: Fall | None
    worst_today: Money | None  # the same fall from the value of today
    from_peak: Pct | None
    peak_on: date | None
    equity_drop_pct: Pct
    equity_drop: Money
    points: Sequence[IndexPoint] = ()
    missing: Sequence[Missing] = ()


# --------------------------------------------------------------------------- 7. concentration


@dataclass(frozen=True)
class WeightLine:
    key: str  # an id, an asset class or a currency
    value: Money
    pct: Pct
    over: bool  # above `concentration_limit_pct`


@dataclass(frozen=True)
class GuaranteeLine:
    """Cash and deposits of a holder in an institution, by their share of each account."""

    holder_id: int
    institution_id: int
    amount: Money
    over: bool


@dataclass(frozen=True)
class ConcentrationReport:
    scope: ReportScope
    on: date
    total: Money
    limit_pct: Pct | None
    by_instrument: Sequence[WeightLine]
    by_institution: Sequence[WeightLine]
    by_class: Sequence[WeightLine]
    by_currency: Sequence[WeightLine]
    guarantee_limit: Money
    guarantee: Sequence[GuaranteeLine]
    missing: Sequence[Missing] = ()


# --------------------------------------------------------------------------- review


@dataclass(frozen=True)
class ReviewLine:
    """The answer of a report in one sentence. The page has the words; here, which one and its
    figures. `code` is closed: tests/portfolios lists every one."""

    report: Literal["result", "comparison", "allocation", "sale", "costs", "falls", "concentration"]
    code: str
    values: dict[str, Decimal | date | int | None] = field(default_factory=dict)
    missing: Sequence[Missing] = ()
