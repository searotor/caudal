"""Income, expenses and savings (SPEC 5.10, 5.8, 8.4 bis): pure, no database, no network.

Every amount is a `Decimal` in the base currency. Sums are exact; averages, rates and the
projection are computed in the engine context (34 digits) and are **not** quantized: the caller
quantizes to 2 decimals only to present them.

Definitions (SPEC 5.10), over the categorizable movements of the month:

- income  = Σ amount (category `income`) + Σ amount (uncategorized, amount > 0)
- expense = −Σ amount (category `expense`) − Σ amount (uncategorized, amount < 0)
- savings = income − expense; category `internal` counts in neither.
- savings = s_flows (contribution / withdrawal) + s_results (interest / fee / tax).
- Bridge with the household performance of the month: ΔV = S + R + X with R = gain − s_results
  and X = net_flows − s_flows.

This module is not re-exported by `app.core.calc` (it imports `app.core.categorize`, which
imports `app.core.calc.model`): import it as `app.core.calc.cashflow`.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import date
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    Inexact,
    InvalidOperation,
    Overflow,
    localcontext,
)
from typing import Literal

from app.core.calc.amounts import movement_amount_base
from app.core.calc.model import (
    AccountInfo,
    CashflowRow,
    CategoryInfo,
    CountedRow,
    Direction,
    FxMissing,
    FxSeries,
    Ledger,
    LoanPart,
    LoanSplit,
    MonthStats,
    MovementRow,
    PerformanceSummary,
    PlannedItemInfo,
    ProjectionPoint,
    RollingStats,
    WealthBridge,
)
from app.core.calc.numeric import MONEY_SCALE, ONE, ZERO, calc_context, in_calc_context, q
from app.core.categorize import is_categorizable
from app.core.types import Money, MovementType

FLOW_TYPES = frozenset({MovementType.CONTRIBUTION, MovementType.WITHDRAWAL})
RESULT_TYPES = frozenset({MovementType.INTEREST, MovementType.FEE, MovementType.TAX})
RECURRENCE_MONTHS: Mapping[str, int] = {
    "monthly": 1,
    "quarterly": 3,
    "semiannual": 6,
    "yearly": 12,
}
ROLLING_WINDOWS = (3, 12)
PROJECTION_MAX_MONTHS = 600  # SPEC 4.2 setting projection_horizon_months: 12-600
COMPARE_METRICS = ("income", "expense", "savings")

CompareKey = Literal["prev", "prev_year", "avg12"]

_EXACT_CONTEXT = Context(
    prec=200,
    rounding=ROUND_HALF_EVEN,
    traps=[Inexact, InvalidOperation, DivisionByZero, Overflow],
)


class CashflowError(ValueError):
    """Invalid input of the cash-flow calculations. Closed `code`; no amounts or texts."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- month helpers


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, k: int) -> date:
    """`d` moved by `k` calendar months; the day is clamped to the end of the target month."""
    index = d.year * 12 + (d.month - 1) + k
    year, month0 = divmod(index, 12)
    last = calendar.monthrange(year, month0 + 1)[1]
    return date(year, month0 + 1, min(d.day, last))


def month_end(d: date) -> date:
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def _months_between(a: date, b: date) -> int:
    """Whole months from the month of `a` to the month of `b`."""
    return (b.year - a.year) * 12 + (b.month - a.month)


# ---------------------------------------------------------------- planned items (SPEC 5.8)


def planned_occurrences(p: PlannedItemInfo, start: date, end: date) -> list[date]:
    """Due dates of an active planned item within [start, end], both included (SPEC 5.8.1).

    Occurrence k is `first_due` moved by k × step months (monthly 1, quarterly 3, semiannual 6,
    yearly 12), always from `first_due` (a 31st stays a 31st where the month has one); a
    one-off (`none`) has only `first_due`; `months` has the day of `first_due` (clamped) in each
    listed month of the year, from `first_due` on. `until`, when set, is the last possible date.
    """
    if not p.active or end < start:
        return []
    last = end if p.until is None else min(end, p.until)
    if p.recurrence == "none":
        return [p.first_due] if start <= p.first_due <= last else []
    if p.recurrence == "months":
        lower = max(start, p.first_due)
        found: list[date] = []
        for year in range(lower.year, last.year + 1):
            for month in sorted(p.months):
                day = min(p.first_due.day, calendar.monthrange(year, month)[1])
                due = date(year, month, day)
                if lower <= due <= last:
                    found.append(due)
        return found
    step = RECURRENCE_MONTHS.get(p.recurrence)
    if step is None:
        raise CashflowError("E_PLANNED_RECURRENCE")
    k = max(0, _months_between(p.first_due, start) // step - 1)
    out: list[date] = []
    while True:
        due = add_months(p.first_due, k * step)
        if due > last:
            return out
        if due >= start:
            out.append(due)
        k += 1


def pending_occurrences(p: PlannedItemInfo, start: date, end: date) -> list[date]:
    """The occurrences that have not been received or paid yet. One linked to a movement that is
    already in the balance, maybe before its date, must not move the money again (SPEC 5.8.1)."""
    return [due for due in planned_occurrences(p, start, end) if due not in p.settled]


@in_calc_context
def planned_in_base(
    planned: Iterable[PlannedItemInfo], base_currency: str, fx: FxSeries, on: date
) -> list[PlannedItemInfo]:
    """Planned items converted to the base currency with the last rate on or before `on`.

    SPEC 5.8 converts with the last available rate; the result is not quantized. Raises
    `FxMissing` with a closed code.
    """
    converted, skipped = planned_in_base_lenient(planned, base_currency, fx, on)
    if skipped:
        raise FxMissing(f"E_FX_MISSING on={on.isoformat()}")
    return converted


@in_calc_context
def planned_in_base_lenient(
    planned: Iterable[PlannedItemInfo], base_currency: str, fx: FxSeries, on: date
) -> tuple[list[PlannedItemInfo], int]:
    """Like `planned_in_base`, but a planned item whose currency has no rate on or before
    `on` is left out and counted instead of failing: one such expense must not break the
    statistics of every month (the caller reports the count as a warning)."""
    out: list[PlannedItemInfo] = []
    skipped = 0
    for p in planned:
        if p.currency == base_currency:
            out.append(p)
            continue
        try:
            _, rate = fx.to_base(p.currency, on)
        except FxMissing:
            skipped += 1
            continue
        out.append(
            replace(
                p,
                amount=p.amount * rate,
                amount_min=None if p.amount_min is None else p.amount_min * rate,
                amount_max=None if p.amount_max is None else p.amount_max * rate,
                currency=base_currency,
            )
        )
    return out, skipped


# ---------------------------------------------------------------- rows from the ledger


@in_calc_context
def amount_in_base(m: MovementRow, base_currency: str, fx: FxSeries) -> Money:
    """`amount_base` if set; else amount × ECB rate of `trade_date` (SPEC 4.2), like the engine.

    The computed value plays the role of the persisted column, so it is quantized to the money
    scale (the engine does the same, so both see the same amount).
    """

    def rate_of(currency: str, on: date) -> Decimal:
        if currency == base_currency:
            return ONE
        try:
            return fx.to_base(currency, on)[1]
        except FxMissing:
            raise FxMissing(f"E_FX_MISSING on={on.isoformat()}") from None

    return movement_amount_base(m, rate_of)


def cashflow_rows(
    movements: Iterable[MovementRow],
    accounts: Mapping[int, AccountInfo],
    *,
    base_currency: str,
    fx: FxSeries,
    category_of: Mapping[int, int | None],
    skip: frozenset[int] = frozenset(),
) -> list[CashflowRow]:
    """The categorizable movements (SPEC 5.10) as `CashflowRow`, in base currency.

    `category_of` maps movement id → its `category_id` (missing = uncategorized). Movements that
    are not categorizable are dropped whatever their category says, and so are those of `skip`
    (the withdrawals that open a deposit, 0.1.0.dev13).
    """
    out: list[CashflowRow] = []
    for m in movements:
        account = accounts.get(m.account_id)
        if account is None:
            raise CashflowError("E_UNKNOWN_ACCOUNT")
        if not is_categorizable(m, account) or m.id in skip:
            continue
        out.append(
            CashflowRow(
                on=m.trade_date,
                account_id=m.account_id,
                type=m.type,
                amount_base=amount_in_base(m, base_currency, fx),
                category_id=category_of.get(m.id),
                movement_id=m.id,
            )
        )
    return out


def cashflow_rows_from_ledger(
    ledger: Ledger, category_of: Mapping[int, int | None]
) -> list[CashflowRow]:
    """`cashflow_rows` over the movements, accounts and FX of a `Ledger`; the withdrawal that
    opens a deposit is not a flow (0.1.0.dev13)."""
    return cashflow_rows(
        ledger.movements,
        ledger.accounts,
        base_currency=ledger.base_currency,
        fx=ledger.fx,
        category_of=category_of,
        skip=frozenset(d.open_id for d in ledger.deposits),
    )


# ---------------------------------------------------------------- loan installments (phase 8c)


def _loan_parts(
    amount_base: Money, split: LoanSplit, amount_abs: Money
) -> list[tuple[LoanPart, Money]]:
    """(part, signed amount in base) of a linked charge (SPEC 5.10): with b = |amount_base|,
    i_base = q4(b × i / a), f_base = q4(b × f / a) and p_base = b − i_base − f_base, all with the
    sign of `amount_base`. In the base currency they are i, f and p. A part of 0 (no interest, no
    fee) gives no row.

    The entry of a disbursement with a withheld fee has p − f = a (SPEC 16.3.13): the fee is an
    expense inside an entry, so its sign is the opposite, and p_base = b + f_base."""
    withheld = split.fee > 0 and split.interest == 0 and split.principal - split.fee == amount_abs
    total = split.principal + split.interest + split.fee
    if amount_abs <= 0 or (total != amount_abs and not withheld):
        raise CashflowError("E_LOAN_SPLIT")
    b = abs(amount_base)
    sign = -1 if amount_base < 0 else 1
    interest = q(b * split.interest / amount_abs, MONEY_SCALE)
    fee = q(b * split.fee / amount_abs, MONEY_SCALE)
    if withheld:
        return [("fee", -sign * fee), ("principal", sign * (b + fee))]
    principal = b - interest - fee
    parts: list[tuple[LoanPart, Money]] = []
    if split.interest != 0:
        parts.append(("interest", sign * interest))
    if split.fee > 0:
        parts.append(("fee", sign * fee))
    parts.append(("principal", sign * principal))
    return parts


@in_calc_context
def apply_loan_splits(
    rows: Sequence[CashflowRow],
    splits: Mapping[int, LoanSplit],
    movement_amounts: Mapping[int, Money],
    loan_interest_id: int,
    bank_fees_id: int,
) -> list[CashflowRow]:
    """Replace each row of a movement with an applied `loan_payment_link` by its parts
    (SPEC 5.10, «Cuotas de préstamo enlazadas»): interest in `expense.loan_interest`, the fee (if
    any) in `expense.bank_fees` and the principal as a non-counted `principal` row (it goes to X).
    The movement keeps its type, so interest and fee stay in S_flows; Σ parts = the row amount.

    `splits` and `movement_amounts` (|amount| in the movement currency) are keyed by movement
    id. Rows without `movement_id` or without a split are returned unchanged.
    """
    out: list[CashflowRow] = []
    for r in rows:
        split = None if r.movement_id is None else splits.get(r.movement_id)
        if split is None or r.part != "whole" or r.movement_id is None:
            out.append(r)
            continue
        amount_abs = movement_amounts.get(r.movement_id)
        if amount_abs is None:
            raise CashflowError("E_LOAN_SPLIT")
        for part, value in _loan_parts(r.amount_base, split, abs(amount_abs)):
            interest_id = split.interest_category or loan_interest_id
            category = {"interest": interest_id, "fee": bank_fees_id}.get(part)
            out.append(replace(r, amount_base=value, category_id=category, part=part))
    return out


@in_calc_context
def apply_loan_splits_counted(
    rows: Sequence[CountedRow],
    splits: Mapping[int, LoanSplit],
    loan_interest_id: int,
    bank_fees_id: int,
) -> list[CountedRow]:
    """`apply_loan_splits` over the counted rows of the reports (5.11), the forecast and the
    views (5.12): a linked movement contributes only its interest and fee rows (expense side);
    the principal is not counted, so it is left out."""
    out: list[CountedRow] = []
    for r in rows:
        split = splits.get(r.movement_id)
        if split is None or r.part != "whole":
            out.append(r)
            continue
        side: Direction = "income" if split.interest_category is not None else "expense"
        sign = 1 if side == "income" else -1
        for part, value in _loan_parts(r.amount_base, split, abs(r.amount)):
            if part == "principal":
                continue
            interest = part == "interest"
            out.append(
                replace(
                    r,
                    amount=sign * (split.interest if interest else split.fee),
                    amount_base=value,
                    category_id=(split.interest_category or loan_interest_id)
                    if interest
                    else bank_fees_id,
                    side=side,
                    value=value if side == "income" else -value,
                    part=part,
                )
            )
    return out


# ---------------------------------------------------------------- calculator


def _check_categories(categories: Mapping[int, CategoryInfo]) -> None:
    for cid, c in categories.items():
        if c.id != cid:
            raise CashflowError("E_CATEGORY_ID")
        if c.kind not in ("income", "expense", "internal"):
            raise CashflowError("E_CATEGORY_KIND")
        if c.parent_id is None:
            continue
        parent = categories.get(c.parent_id)
        if parent is None:
            raise CashflowError("E_UNKNOWN_CATEGORY")
        if parent.parent_id is not None:
            raise CashflowError("E_CATEGORY_DEPTH")
        if parent.kind != c.kind:
            raise CashflowError("E_CATEGORY_KIND")


def _add(target: dict[int | None, Money], key: int | None, value: Money) -> None:
    target[key] = target.get(key, ZERO) + value


class CashflowCalculator:
    """Monthly statistics of SPEC 5.10 over a fixed set of `CashflowRow`.

    `planned` must already be in the base currency (`planned_in_base`); when `base_currency` is
    given, a planned item in another currency is rejected (`E_PLANNED_CURRENCY`).
    """

    def __init__(
        self,
        rows: Sequence[CashflowRow],
        categories: Mapping[int, CategoryInfo],
        planned: Sequence[PlannedItemInfo],
        *,
        base_currency: str | None = None,
        without: frozenset[int] = frozenset(),
    ) -> None:
        """`without`: movements left out of the statistics (the extraordinary ones, 16.2.6).
        They still say since when there is data."""
        _check_categories(categories)
        self._without = without
        self._categories = dict(categories)
        for r in rows:
            if r.category_id is not None and r.category_id not in self._categories:
                raise CashflowError("E_UNKNOWN_CATEGORY")
            if r.type not in FLOW_TYPES and r.type not in RESULT_TYPES:
                raise CashflowError("E_NOT_CATEGORIZABLE")
        for p in planned:
            if p.category_id is not None:
                c = self._categories.get(p.category_id)
                if c is None or c.kind != p.direction:
                    raise CashflowError("E_PLANNED_CATEGORY")
            if base_currency is not None and p.currency != base_currency:
                raise CashflowError("E_PLANNED_CURRENCY")
        self._planned = tuple(p for p in planned if p.active and p.category_id is not None)
        self._by_month: dict[date, list[CashflowRow]] = defaultdict(list)
        for r in rows:
            self._by_month[month_start(r.on)].append(r)
        self._first: dict[int | None, date] = {}
        for r in rows:
            if r.part == "principal":  # not counted (SPEC 5.10): it does not start the data
                continue
            m = month_start(r.on)
            for key in (None, r.account_id):
                if key not in self._first or m < self._first[key]:
                    self._first[key] = m
        self._memo: dict[tuple[date, int | None], MonthStats] = {}

    def first_month(self, account_id: int | None = None) -> date | None:
        """Month of the oldest categorizable movement (of the account, if given)."""
        return self._first.get(account_id)

    @in_calc_context
    def month(self, month: date, account_id: int | None = None) -> MonthStats:
        """Statistics of the calendar month of `month` (household, or one account)."""
        start = month_start(month)
        key = (start, account_id)
        hit = self._memo.get(key)
        if hit is not None:
            return hit
        income = expense = s_flows = s_results = ZERO
        by_expense: dict[int | None, Money] = {}
        by_income: dict[int | None, Money] = {}
        for r in self._by_month.get(start, ()):
            if r.part == "principal" or (account_id is not None and r.account_id != account_id):
                continue  # the principal of a linked installment is not counted: it goes to X
            if r.movement_id in self._without:
                continue
            amount = r.amount_base
            if r.category_id is None:
                if amount > 0:
                    income += amount
                    _add(by_income, None, amount)
                elif amount < 0:
                    expense -= amount
                    _add(by_expense, None, -amount)
            else:
                c = self._categories[r.category_id]
                if c.kind == "internal":
                    continue
                if c.kind == "income":
                    income += amount
                    target, value = by_income, amount
                else:
                    expense -= amount
                    target, value = by_expense, -amount
                _add(target, c.id, value)
                if c.parent_id is not None:
                    _add(target, c.parent_id, value)
            if r.type in FLOW_TYPES:
                s_flows += amount
            else:
                s_results += amount
        savings = income - expense
        planned: dict[int, Money] = {}
        planned_income: dict[int, Money] = {}
        if account_id is None:
            end = month_end(start)
            for p in self._planned:
                cid = p.category_id
                n = len(planned_occurrences(p, start, end))
                if n == 0 or cid is None:
                    continue
                sums = planned if p.direction == "expense" else planned_income
                sums[cid] = sums.get(cid, ZERO) + p.amount * n
                parent = self._categories[cid].parent_id
                if parent is not None:
                    sums[parent] = sums.get(parent, ZERO) + p.amount * n
        stats = MonthStats(
            month=start,
            income=income,
            expense=expense,
            savings=savings,
            savings_rate=savings / income if income > 0 else None,
            expense_by_category=by_expense,
            income_by_category=by_income,
            planned_by_category=planned,
            planned_income_by_category=planned_income,
            s_flows=s_flows,
            s_results=s_results,
            account_id=account_id,
        )
        self._memo[key] = stats
        return stats

    @in_calc_context
    def set_aside(
        self, month: date, account_id: int | None = None
    ) -> list[tuple[Direction, Money, int, int | None]]:
        """(side, value of that side, movement id, category id) of what `without` leaves out of
        the month: added to `month()` it gives the statistics of all the movements."""
        out: list[tuple[Direction, Money, int, int | None]] = []
        for r in self._by_month.get(month_start(month), ()):
            if (
                r.movement_id is None
                or r.movement_id not in self._without
                or r.part == "principal"
                or (account_id is not None and r.account_id != account_id)
            ):
                continue
            if r.category_id is None:
                side: Direction = "income" if r.amount_base > 0 else "expense"
                if r.amount_base == 0:
                    continue
            else:
                kind = self._categories[r.category_id].kind
                if kind == "internal":
                    continue
                side = "income" if kind == "income" else "expense"
            value = r.amount_base if side == "income" else -r.amount_base
            out.append((side, value, r.movement_id, r.category_id))
        return out

    def _computable(self, first_needed: date, account_id: int | None) -> bool:
        first = self._first.get(account_id)
        return first is not None and first <= first_needed

    @in_calc_context
    def rolling(
        self, end_month: date, months: Literal[3, 12], account_id: int | None = None
    ) -> RollingStats:
        """Moving averages of the `months` months that end in `end_month` (SPEC 5.10).

        Computable only if there is data in all of them: the first month with data (that of the
        oldest categorizable movement) is not after the first month of the window.
        """
        if months not in ROLLING_WINDOWS:
            raise CashflowError("E_ROLLING_WINDOW")
        end = month_start(end_month)
        first_needed = add_months(end, -(months - 1))
        if not self._computable(first_needed, account_id):
            return RollingStats(months, None, None, None, None, end_month=end)
        n = Decimal(months)
        income = expense = savings = ZERO
        by_expense: dict[int | None, Money] = {}
        by_income: dict[int | None, Money] = {}
        for k in range(months):
            s = self.month(add_months(first_needed, k), account_id)
            income += s.income
            expense += s.expense
            savings += s.savings
            for key, v in s.expense_by_category.items():
                _add(by_expense, key, v)
            for key, v in s.income_by_category.items():
                _add(by_income, key, v)
        return RollingStats(
            months=months,
            avg_income=income / n,
            avg_expense=expense / n,
            avg_savings=savings / n,
            period_rate=savings / income if income > 0 else None,
            end_month=end,
            avg_expense_by_category={k: v / n for k, v in by_expense.items()},
            avg_income_by_category={k: v / n for k, v in by_income.items()},
        )

    @in_calc_context
    def compare(
        self, month: date, account_id: int | None = None
    ) -> Mapping[CompareKey, Mapping[str, Decimal | None]]:
        """The month against the previous one, the same month a year before and the 12-month mean.

        For each of `income`, `expense` and `savings`: the difference `x − x_ref` (key = metric)
        and `(x − x_ref) / |x_ref|` (key = metric + `_pct`, None if `x_ref = 0`); plus
        `savings_rate` (difference of rates, None if either is not computable). A reference
        before the first month with data, or a 12-month mean that is not computable, gives None
        everywhere. The 12-month mean is the one that ends in `month` (the one on screen).
        """
        current = self.month(month, account_id)
        out: dict[CompareKey, Mapping[str, Decimal | None]] = {}
        start = month_start(month)
        refs: tuple[tuple[CompareKey, date], ...] = (
            ("prev", add_months(start, -1)),
            ("prev_year", add_months(start, -12)),
        )
        for name, ref_month in refs:
            if not self._computable(ref_month, account_id):
                out[name] = _none_comparison()
                continue
            ref = self.month(ref_month, account_id)
            values = {m: getattr(ref, m) for m in COMPARE_METRICS}
            out[name] = _comparison(current, values, ref.savings_rate)
        avg = self.rolling(start, 12, account_id)
        if avg.avg_income is None:
            out["avg12"] = _none_comparison()
        else:
            values = {
                "income": avg.avg_income,
                "expense": avg.avg_expense,
                "savings": avg.avg_savings,
            }
            out["avg12"] = _comparison(current, values, avg.period_rate)
        return out


def _none_comparison() -> dict[str, Decimal | None]:
    out: dict[str, Decimal | None] = {"savings_rate": None}
    for m in COMPARE_METRICS:
        out[m] = None
        out[f"{m}_pct"] = None
    return out


def _comparison(
    current: MonthStats, refs: Mapping[str, Money | None], ref_rate: Decimal | None
) -> dict[str, Decimal | None]:
    out: dict[str, Decimal | None] = {}
    for m in COMPARE_METRICS:
        x: Money = getattr(current, m)
        ref = refs[m]
        if ref is None:  # pragma: no cover - refs are all set or all None
            out[m] = out[f"{m}_pct"] = None
            continue
        diff = x - ref
        out[m] = diff
        out[f"{m}_pct"] = diff / abs(ref) if ref != 0 else None
    rate = current.savings_rate
    out["savings_rate"] = rate - ref_rate if rate is not None and ref_rate is not None else None
    return out


# ---------------------------------------------------------------- wealth bridge and projection


def exact_context() -> AbstractContextManager[Context]:
    """A context where additions and subtractions of engine values never round.

    Engine values have at most 34 significant digits and |x| < 10^15, so 200 digits hold any
    sum of a few of them exactly; `Inexact` is trapped so that a rounding can never pass
    silently. Used by the bridge (and by its tests to check the identity).
    """
    return localcontext(_EXACT_CONTEXT)


def wealth_bridge(stats: MonthStats, perf: PerformanceSummary) -> WealthBridge:
    """ΔV = S + R + X for one month, household scope (SPEC 5.10).

    `perf` must be the household summary of exactly that calendar month; `stats` must not be
    filtered by account (`E_BRIDGE_SCOPE`, `E_BRIDGE_PERIOD`).

    R = gain − S_results with gain = value_end − value_start − net_flows (8.4), recomputed here
    without rounding instead of taking `perf.gain` (rounded to 34 digits by the engine), and
    every operation runs in `exact_context()`: S + R + X = ΔV holds exactly, digit by digit.
    """
    if stats.account_id is not None:
        raise CashflowError("E_BRIDGE_SCOPE")
    if perf.start != stats.month or perf.end != month_end(stats.month):
        raise CashflowError("E_BRIDGE_PERIOD")
    with exact_context():
        delta_value = perf.value_end - perf.value_start
        gain = delta_value - perf.net_flows
        return WealthBridge(
            month=stats.month,
            delta_value=delta_value,
            savings=stats.savings,
            returns=gain - stats.s_results,
            other=perf.net_flows - stats.s_flows,
        )


def monthly_rate(annual_return: Decimal) -> Decimal:
    """i = (1 + r)^(1/12) − 1, in a 34-digit context (SPEC 5.10). `r` as a fraction (0.03)."""
    if not annual_return.is_finite() or annual_return <= -1:
        raise CashflowError("E_PROJECTION_RETURN")
    with calc_context():
        if annual_return == 0:
            return ZERO
        return (ONE + annual_return) ** (ONE / Decimal(12)) - ONE


def project_monthly(
    p0: Money, monthly_savings: Money, monthly_return: Decimal, months: int, start: date
) -> list[ProjectionPoint]:
    """P_k = P_{k−1} × (1 + i) + s for k = 1…months, next to the same series with i = 0.

    `start` is any day of the month of P_0; point k is dated on the first day of the k-th
    following month. Not quantized (quantize to 2 decimals only to present).
    """
    if not 0 <= months <= PROJECTION_MAX_MONTHS:
        raise CashflowError("E_PROJECTION_MONTHS")
    if not (p0.is_finite() and monthly_savings.is_finite() and monthly_return.is_finite()):
        raise CashflowError("E_PROJECTION_VALUE")
    with calc_context():
        growth = ONE + monthly_return
        value = zero_return = p0
        base = month_start(start)
        out: list[ProjectionPoint] = []
        for k in range(1, months + 1):
            value = value * growth + monthly_savings
            zero_return = zero_return + monthly_savings
            out.append(ProjectionPoint(add_months(base, k), value, zero_return))
        return out


def project(
    p0: Money, monthly_savings: Money, annual_return: Decimal, months: int, start: date
) -> list[ProjectionPoint]:
    """SPEC 5.10 projection with an annual return `r` (fraction): i = (1 + r)^(1/12) − 1."""
    return project_monthly(p0, monthly_savings, monthly_rate(annual_return), months, start)
