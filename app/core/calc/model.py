"""Immutable input and output data of the calculation engine (SPEC 8.4).

Pure data only: no database, no network. `app/db` builds a `Ledger`; the tests build one from
the demo ledger JSON.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Protocol, get_args

from app.core.calc.transfers import TransferGroup
from app.core.types import (
    AssetClass,
    CategoryKind,
    InstrumentKind,
    Money,
    MovementType,
    Pct,
    Price,
    Rate,
    Units,
)


class FxMissing(LookupError):
    """No exchange rate on or before the requested date."""


@dataclass(frozen=True)
class AccountInfo:
    id: int
    institution_id: int
    type: str
    currency: str
    cash_tracking: bool
    settlement_account_id: int | None
    shares: Mapping[int, Pct]  # holder_id -> share_pct (0-100)
    counts_as_liquidity: bool
    maturity_on: date | None
    # SPEC 4.2 / 5.10: its cash movements count in income and expenses (phase 4b). Defaulted so
    # that positional construction with the SPEC 8.4 fields still works; `app/db` sets it from
    # `account.track_cashflow` (default 1 for current, savings and credit_card accounts).
    track_cashflow: bool = False


@dataclass(frozen=True)
class InstrumentInfo:
    id: int
    currency: str
    kind: InstrumentKind
    asset_class: AssetClass


@dataclass(frozen=True)
class MovementRow:
    id: int
    account_id: int
    instrument_id: int | None
    type: MovementType
    trade_date: date
    seq: int
    units: Units | None
    price: Price | None
    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None
    cost_override: Money | None
    cash_account_id: int | None
    transfer_peer_id: int | None
    # Ratio of a `split` (SPEC 4.3, 5.4): `split_from` old units become `split_to` new units.
    # Both set only for splits; defaults keep positional construction with the SPEC 8.4 fields.
    split_from: int | None = None
    split_to: int | None = None


class PriceSeries(Protocol):
    def last_on_or_before(self, instrument_id: int, d: date) -> tuple[date, Price] | None: ...


class FxSeries(Protocol):
    def to_base(self, currency: str, d: date) -> tuple[date, Rate]: ...  # raises FxMissing


@dataclass(frozen=True)
class DepositLink:
    """A term deposit of a cash account (0.1.0.dev13). ``open_id`` is the withdrawal that took
    the money; ``close_id`` the entry that brought it back with the net interest (None while it
    lasts, or if the entry is after the ledger). ``until`` is the day the money is back: the
    date of the closing entry, or the day after the end of the ledger. ``withholding`` is the
    tax on the interest, when known, in the account currency."""

    open_id: int
    close_id: int | None
    principal: Money
    until: date
    withholding: Money = Decimal("0.00")
    # the agreed maturity and the currency of the account: liquidity (SPEC 5.8) and forecast
    matures_on: date | None = None
    account_id: int = 0
    currency: str = ""


@dataclass(frozen=True)
class Ledger:
    base_currency: str
    accounts: Mapping[int, AccountInfo]
    instruments: Mapping[int, InstrumentInfo]
    movements: Sequence[MovementRow]  # already in SPEC 4.3 order
    prices: PriceSeries  # without needs_review prices
    fx: FxSeries
    # Applied `security_transfer` groups (SPEC 6.8.6, 6.8.11), besides `transfer_peer_id`.
    # Defaulted so that construction with the SPEC 8.4 fields still works.
    transfer_groups: Sequence[TransferGroup] = ()
    deposits: Sequence[DepositLink] = ()  # 0.1.0.dev13


@dataclass(frozen=True)
class DeclaredLine:
    instrument_id: int | None
    units: Units | None
    price: Price | None
    price_date: date | None
    value: Money | None
    currency: str
    # Declared cost (declared_position.cost); needed by opening_from_snapshot (SPEC 6.3 step 3).
    # Added with a default so that positional construction with the SPEC 8.4 fields still works.
    cost: Money | None = None


@dataclass(frozen=True)
class DeclaredSnapshot:
    snapshot_id: int
    account_id: int
    as_of: date
    complete: bool
    lines: Sequence[DeclaredLine]


@dataclass(frozen=True)
class Lot:
    units: Units
    cost_base: Money
    acquired_on: date


@dataclass(frozen=True)
class Holding:
    account_id: int
    instrument_id: int | None  # None = cash
    units: Units | None
    price: Price | None
    price_date: date | None
    value_base: Money
    cost_base: Money | None
    unrealized_base: Money | None
    flags: int
    deposit: bool = False  # 0.1.0.dev13: cash in a term deposit of the account (in transit)
    transit: bool = False  # a value between two accounts (cash rows have no units either way)


@dataclass(frozen=True)
class DailyPoint:
    on: date
    value: Money
    inflow: Money
    outflow: Money
    cost: Money
    flags: int


@dataclass(frozen=True)
class RealizedGain:
    on: date
    account_id: int
    instrument_id: int
    units: Units
    proceeds_base: Money
    cost_base: Money
    gain_base: Money
    acquired_on: date


@dataclass(frozen=True)
class PerformanceSummary:
    start: date
    end: date
    value_start: Money
    value_end: Money
    net_flows: Money
    gain: Money  # value_end - value_start - net_flows
    twr: Decimal
    twr_annualized: Decimal | None
    xirr: Decimal | None  # None = not computable
    income_gross: Money
    taxes: Money
    fees: Money
    income_net: Money
    trading_costs: Money
    realized: Money
    unrealized: Money
    flags: int
    # 0.1.0.dev14: the XIRR over the period itself, (1 + xirr)^(days / 365) - 1, when the money
    # was invested for less than a year; None from a year on (then the annualised `xirr` is shown)
    xirr_period: Decimal | None = None


@dataclass(frozen=True)
class Tolerances:
    units: Units = Decimal("0.001")
    cash: Money = Decimal("0.01")
    value: Money = Decimal("1.00")


@dataclass(frozen=True)
class ReconciliationLine:
    instrument_id: int | None
    currency: str
    declared_units: Units | None
    computed_units: Units | None
    declared_cash: Money | None
    computed_cash: Money | None
    status: Literal["ok", "diff", "missing_in_ledger", "missing_in_file"]
    value_warning: bool
    by_value_date: bool = False  # cash typed by hand that matches the balance by value date


@dataclass(frozen=True)
class ReconciliationReport:
    account_id: int
    as_of: date
    lines: Sequence[ReconciliationLine]
    ok: bool


# ---------------------------------------------------------------- income, expenses and savings
# SPEC 5.10 and 8.4 bis. Pure data shared by `app/core/categorize.py` and
# `app/core/calc/cashflow.py`.

Direction = Literal["income", "expense"]
LoanPart = Literal["whole", "interest", "fee", "principal"]  # SPEC 5.10, 8.4 quater
Recurrence = Literal["none", "monthly", "quarterly", "semiannual", "yearly", "months"]
GroupKey = tuple[Literal["counterparty", "category"], str]  # (kind, 64 hex key or decimal id)


@dataclass(frozen=True)
class CategoryInfo:
    id: int
    parent_id: int | None  # None = first level (two levels at most, same kind as the parent)
    kind: CategoryKind


@dataclass(frozen=True)
class PlannedItemInfo:
    """A planned income or expense (SPEC 4.2 `planned_item`, 5.8.1)."""

    id: int
    direction: Direction
    amount: Money  # expected, > 0, in `currency`
    amount_min: Money | None
    amount_max: Money | None
    fixed: bool
    currency: str
    first_due: date
    recurrence: Recurrence
    months: frozenset[int]  # only with recurrence "months"
    until: date | None  # last possible occurrence, included
    tracked_from: date
    category_id: int | None  # a category of the same kind as `direction`, or None
    account_id: int | None
    counterparty_key: str | None
    active: bool
    # Dates whose movement is already in the balance (an applied link, 1.0.1): what is still to
    # come leaves them out (`cashflow.pending_occurrences`).
    settled: frozenset[date] = frozenset()
    # `counterparty_key` is the payer of what the item replaces: the new ones may be of another
    any_payer: bool = False


@dataclass(frozen=True)
class CountedRow:
    """A counted movement (SPEC 5.10) with its contribution (5.11)."""

    movement_id: int
    on: date
    account_id: int
    currency: str
    amount: Money  # signed, as in `movement`
    amount_base: Money
    category_id: int | None
    side: Direction
    value: Money  # contribution to its side (a refund is negative)
    cp_key: str | None  # key of `counterparty` (5.11); None without one
    desc_key: str | None  # key of `description` (ranking only)
    # Phase 8c: part of a movement linked to a loan installment (`apply_loan_splits_counted`).
    part: LoanPart = "whole"
    # Key of the counterparty, or else the description, without numbers (5.8.3).
    text_key: str | None = None
    # The user set the movement apart as extraordinary (1.1); it still counts unless asked.
    extraordinary: bool = False


@dataclass(frozen=True)
class CashflowRow:
    """A categorizable movement already converted to the base currency (SPEC 5.10)."""

    on: date
    account_id: int
    type: MovementType
    amount_base: Money
    category_id: int | None
    # Phase 8c (SPEC 8.4 quater): the movement and, for a movement linked to a loan installment,
    # which part of it the row is (`apply_loan_splits`). "principal" rows are not counted (5.10:
    # they go to X). Defaulted so that construction with the SPEC 8.4 bis fields still works.
    movement_id: int | None = None
    part: LoanPart = "whole"


@dataclass(frozen=True)
class MonthStats:
    month: date  # first day of the month
    income: Money
    expense: Money
    savings: Money
    savings_rate: Decimal | None  # None = not computable (income <= 0)
    expense_by_category: Mapping[int | None, Money]  # leaf and first level; None = uncategorized
    income_by_category: Mapping[int | None, Money]
    planned_by_category: Mapping[int, Money]
    s_flows: Money  # part of savings from contribution / withdrawal (external flows)
    s_results: Money  # part of savings from interest / fee / tax without instrument (results)
    # None = household; an account id when the month was filtered by account. Defaulted so that
    # construction with the SPEC 8.4 bis fields still works.
    account_id: int | None = None
    # SPEC 5.10 «Previsto» (phase 8a): planned income of the month by category.
    planned_income_by_category: Mapping[int, Money] = field(default_factory=dict)


@dataclass(frozen=True)
class RollingStats:
    months: int  # 3 or 12
    avg_income: Money | None  # None = not computable (fewer than `months` months of data)
    avg_expense: Money | None
    avg_savings: Money | None
    period_rate: Decimal | None  # Σ savings / Σ income (not the mean of the rates)
    end_month: date | None = None
    avg_expense_by_category: Mapping[int | None, Money] | None = None
    avg_income_by_category: Mapping[int | None, Money] | None = None


@dataclass(frozen=True)
class WealthBridge:
    """ΔV = S + R + X (exact identity, SPEC 5.10)."""

    month: date
    delta_value: Money
    savings: Money
    returns: Money
    other: Money


@dataclass(frozen=True)
class ProjectionPoint:
    month: date  # first day of the k-th month after the start
    value: Money  # not quantized: quantize to 2 decimals only to present (SPEC 5.10)
    value_zero_return: Money


# ---------------------------------------------------------------- assets and loans (phase 8c)
# SPEC 5.13 and 8.4 quater. The dataclasses live in assets.py, loans.py, networth.py and
# loan_links.py; the shared literals and the error live here.

OccurrenceSource = Literal["planned", "loan", "deposit"]  # replaces the one of 8.4 ter
AssetClassW = Literal["real_estate", "vehicle", "other"]
ValuationModel = Literal["index", "age_table", "fixed_rate", "none"]
Frequency = Literal["monthly", "quarterly", "semiannual", "annual"]  # s = 1, 3, 6, 12
AmortSystem = Literal["french", "german", "bullet", "us_fixed", "us_arm"]
DayCount = Literal["30_360", "act_365", "act_360"]
RateType = Literal["fixed", "variable", "mixed"]

ASSET_CLASSES: tuple[AssetClassW, ...] = get_args(AssetClassW)
FREQUENCY_MONTHS: Mapping[Frequency, int] = {
    "monthly": 1,
    "quarterly": 3,
    "semiannual": 6,
    "annual": 12,
}


class LoanError(ValueError):
    """A loan, its rates or events cannot be computed (SPEC 5.13). `code` is a closed `E_LOAN_*`
    code; `detail` carries only sequence numbers, dates and enumerations (never amounts or
    names)."""

    def __init__(self, code: str, detail: Mapping[str, int | str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail: Mapping[str, int | str] = dict(detail or {})


class AssetError(ValueError):
    """An asset cannot be valued with its model (SPEC 5.13.1), e.g. an unknown depreciation table.
    Closed `code` (`E_ASSET_*`), no amounts or names."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class LoanSplit:
    """Split stored in an applied `loan_payment_link` (SPEC 5.13.7), in the movement currency;
    the three add up to |amount|. In the entry of a disbursement there is no interest and the fee
    is what the bank kept: principal - fee = amount (SPEC 16.3.13). Re-exported by
    `app.core.calc.loan_links`."""

    principal: Money
    interest: Money
    fee: Money
    # 0.1.0.dev13: the closing entry of a deposit is split the same way (principal back, net
    # interest as income in this category, no fee). None = a loan charge.
    interest_category: int | None = None
