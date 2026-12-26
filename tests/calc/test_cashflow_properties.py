"""Property tests of SPEC 13 phase 4b criterion 3 (hypothesis, 1 000 examples each).

The rule properties (applying twice, manual categories) are in `tests/core/test_categorize.py`.
Ledgers come from `tests.calc.strategies` (accounts 1 current and 4 savings have
track_cashflow = 1; 2 brokerage and 3 fund account do not), shifted by a random number of days so
that the 2-week window of activity may cross a month boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator
from app.core.calc.cashflow import (
    CashflowCalculator,
    add_months,
    cashflow_rows_from_ledger,
    exact_context,
    month_end,
    month_start,
    wealth_bridge,
)
from app.core.calc.model import CashflowRow, CategoryInfo, Ledger, MovementRow, PriceSeries
from app.core.calc.numeric import ZERO
from app.core.categorize import is_categorizable
from app.core.types import MovementType as T
from app.core.types import Price, Scope, ScopeKind
from tests.calc.strategies import DAY0, END, ledgers

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
D = Decimal
TINY = D("1e-20")  # far below the 0.0001 money scale: only the 34th digit may differ

# Two levels: income 1 (child 2), expense 10 (children 11, 12), expense 20, internal 30.
CATS = {
    1: CategoryInfo(1, None, "income"),
    2: CategoryInfo(2, 1, "income"),
    10: CategoryInfo(10, None, "expense"),
    11: CategoryInfo(11, 10, "expense"),
    12: CategoryInfo(12, 10, "expense"),
    20: CategoryInfo(20, None, "expense"),
    30: CategoryInfo(30, None, "internal"),
}
EXPENSE_CATS = [10, 11, 12, 20]
category_st = st.sampled_from([None, None, 1, 2, 10, 11, 12, 20, 30])
CATEGORIZABLE = [T.CONTRIBUTION, T.WITHDRAWAL, T.INTEREST, T.FEE, T.TAX]

row_st = st.builds(
    CashflowRow,
    on=st.dates(date(2024, 1, 1), date(2024, 4, 30)),
    account_id=st.sampled_from([1, 4]),
    type=st.sampled_from(CATEGORIZABLE),
    amount_base=st.decimals(min_value=-5000, max_value=5000, places=4),
    category_id=category_st,
)
month_st = st.dates(date(2024, 1, 1), date(2024, 4, 30))


class _ShiftedPrices:
    """The prices of a ledger moved by `delta` days."""

    def __init__(self, inner: PriceSeries, delta: timedelta) -> None:
        self._inner, self._delta = inner, delta

    def last_on_or_before(self, instrument_id: int, d: date) -> tuple[date, Price] | None:
        hit = self._inner.last_on_or_before(instrument_id, d - self._delta)
        return None if hit is None else (hit[0] + self._delta, hit[1])


def _shift(ledger: Ledger, days: int) -> Ledger:
    delta = timedelta(days=days)
    return replace(
        ledger,
        movements=[replace(m, trade_date=m.trade_date + delta) for m in ledger.movements],
        prices=_ShiftedPrices(ledger.prices, delta),
    )


@st.composite
def categorized_ledgers(draw: st.DrawFn) -> tuple[Ledger, dict[int, int | None], date]:
    """A shifted ledger, a category for every movement (even non-categorizable ones), a month."""
    days = draw(st.integers(0, 45))
    ledger = _shift(draw(ledgers()), days)
    category_of = {m.id: draw(category_st) for m in ledger.movements}
    first = month_start(DAY0 + timedelta(days=days))
    last = month_start(END + timedelta(days=days))
    month = draw(st.sampled_from(sorted({first, last, add_months(first, 1)})))
    return ledger, category_of, month


def _stats(rows: list[CashflowRow], month: date, account: int | None = None):  # type: ignore[no-untyped-def]
    return CashflowCalculator(rows, CATS, []).month(month, account)


@PROPERTY
@given(st.lists(row_st, max_size=30), month_st, st.sampled_from([None, 1, 4]))
def test_income_minus_expense_is_savings(
    rows: list[CashflowRow], month: date, account: int | None
) -> None:
    s = _stats(rows, month, account)
    assert s.income - s.expense == s.savings
    assert s.s_flows + s.s_results == s.savings
    # Independent restatement of SPEC 5.10 over the rows of the month.
    mine = [
        r
        for r in rows
        if month_start(r.on) == month_start(month) and account in (None, r.account_id)
    ]
    kind = {r.category_id: CATS[r.category_id].kind for r in mine if r.category_id is not None}
    income = sum(
        (
            r.amount_base
            for r in mine
            if (r.category_id is None and r.amount_base > 0)
            or (r.category_id is not None and kind[r.category_id] == "income")
        ),
        ZERO,
    )
    expense = -sum(
        (
            r.amount_base
            for r in mine
            if (r.category_id is None and r.amount_base < 0)
            or (r.category_id is not None and kind[r.category_id] == "expense")
        ),
        ZERO,
    )
    assert (s.income, s.expense) == (income, expense)
    # First-level figures include their children: first level + uncategorized = total.
    by_exp, by_inc = s.expense_by_category, s.income_by_category
    assert sum((by_exp.get(k, ZERO) for k in (10, 20, None)), ZERO) == s.expense
    assert sum((by_inc.get(k, ZERO) for k in (1, None)), ZERO) == s.income


@PROPERTY
@given(st.lists(row_st, min_size=1, max_size=30), month_st, st.data())
def test_reassigning_between_expense_categories_keeps_expense(
    rows: list[CashflowRow], month: date, data: st.DataObject
) -> None:
    k = data.draw(st.integers(0, len(rows) - 1))
    a, b = data.draw(st.sampled_from(EXPENSE_CATS)), data.draw(st.sampled_from(EXPENSE_CATS))
    before = [*rows[:k], replace(rows[k], category_id=a), *rows[k + 1 :]]
    after = [*rows[:k], replace(rows[k], category_id=b), *rows[k + 1 :]]
    s1, s2 = _stats(before, month), _stats(after, month)
    assert (s1.expense, s1.income, s1.savings) == (s2.expense, s2.income, s2.savings)


@PROPERTY
@given(categorized_ledgers())
def test_wealth_bridge_identity(case: tuple[Ledger, dict[int, int | None], date]) -> None:
    """ΔV = S + R + X exactly, and S_flows / S_results are what the engine sees as such."""
    ledger, category_of, month = case
    calc = Calculator(ledger)
    perf = calc.summary(HOUSEHOLD, month, month_end(month))
    stats = CashflowCalculator(cashflow_rows_from_ledger(ledger, category_of), CATS, []).month(
        month
    )
    bridge = wealth_bridge(stats, perf)
    with exact_context():  # no rounding at all: the identity holds digit by digit
        assert bridge.delta_value == bridge.savings + bridge.returns + bridge.other
        assert bridge.delta_value == perf.value_end - perf.value_start
        assert bridge.other == perf.net_flows - stats.s_flows
        assert bridge.savings == stats.s_flows + stats.s_results
    with exact_context():  # R is gain − S_results (the engine's gain is rounded to 34 digits)
        assert abs(bridge.returns - (perf.gain - stats.s_results)) <= TINY
    # Each counted contribution / withdrawal is an external flow of exactly its amount; each
    # counted interest / fee / tax without instrument stays inside the household (a result).
    external: dict[int, Decimal] = {}
    d = month
    while d <= month_end(month):
        for leg in calc.legs_on(d):
            if (leg.src is None) != (leg.dst is None):
                signed = leg.value if leg.src is None else -leg.value
                external[leg.movement_id] = external.get(leg.movement_id, ZERO) + signed
        d += timedelta(days=1)
    s_flows = ZERO
    for m in ledger.movements:
        cat = category_of[m.id]
        counted = (
            month_start(m.trade_date) == month
            and is_categorizable(m, ledger.accounts[m.account_id])
            and (cat is None or CATS[cat].kind != "internal")
        )
        if not counted:
            continue
        if m.type in (T.CONTRIBUTION, T.WITHDRAWAL):
            assert external.get(m.id, ZERO) == m.amount
            s_flows += m.amount
        else:
            assert m.id not in external
    assert s_flows == stats.s_flows
    with exact_context():  # X = the other external flows (the engine sums them to 34 digits)
        assert abs(bridge.other - (sum(external.values(), ZERO) - s_flows)) <= TINY


def _extra_movements(ledger: Ledger, on: date) -> list[MovementRow]:
    """A paired cash transfer, instrument operations and adjustments (never categorizable)."""
    n = max(m.id for m in ledger.movements)

    def row(mid: int, account: int, t: T, amount: str, **kw: object) -> MovementRow:
        fields: dict[str, object] = {
            "instrument_id": None,
            "units": None,
            "price": None,
            "amount_base": None,
            "fee": None,
            "tax": None,
            "cost_override": None,
            "cash_account_id": None,
            "transfer_peer_id": None,
        }
        fields.update(kw)
        return MovementRow(
            id=mid,
            account_id=account,
            type=t,
            trade_date=on,
            seq=0,
            amount=D(amount),
            currency="EUR",
            **fields,  # type: ignore[arg-type]
        )

    return [
        row(n + 1, 1, T.TRANSFER_OUT, "-123.45", transfer_peer_id=n + 2),
        row(n + 2, 4, T.TRANSFER_IN, "123.45", transfer_peer_id=n + 1),
        row(n + 3, 1, T.BUY, "-50.00", instrument_id=1, units=D(5)),
        row(n + 4, 1, T.SELL, "20.00", instrument_id=1, units=D(-2)),
        row(n + 5, 1, T.DIVIDEND, "3.10", instrument_id=1),
        row(n + 6, 1, T.FEE, "-1.50", instrument_id=1),
        row(n + 7, 4, T.TAX, "-0.70", instrument_id=2),
        row(n + 8, 1, T.INTEREST, "0.40", instrument_id=3),
        row(n + 9, 1, T.ADJUSTMENT, "-77.00"),
        row(n + 10, 3, T.ADJUSTMENT, "0", instrument_id=2, units=D(1)),
        row(n + 11, 2, T.CONTRIBUTION, "500.00"),  # account without track_cashflow
        row(n + 12, 3, T.WITHDRAWAL, "-9.00"),
    ]


@PROPERTY
@given(categorized_ledgers(), st.data())
def test_transfers_instruments_and_adjustments_never_change_income_or_expense(
    case: tuple[Ledger, dict[int, int | None], date], data: st.DataObject
) -> None:
    ledger, category_of, month = case
    on = data.draw(st.dates(month, month_end(month)))
    extra = _extra_movements(ledger, on)
    # Even with an income or expense category on them, they stay out.
    extra_cats: Mapping[int, int | None] = {m.id: data.draw(category_st) for m in extra}
    base_rows = cashflow_rows_from_ledger(ledger, category_of)
    more = replace(ledger, movements=[*ledger.movements, *extra])
    more_rows = cashflow_rows_from_ledger(more, {**category_of, **extra_cats})
    assert more_rows == base_rows
    s1, s2 = _stats(base_rows, month), _stats(more_rows, month)
    assert (s1.income, s1.expense) == (s2.income, s2.expense)
    # And the ledger's own non-categorizable movements weigh nothing either.
    only = replace(
        ledger,
        movements=[
            m for m in ledger.movements if is_categorizable(m, ledger.accounts[m.account_id])
        ],
    )
    s3 = _stats(cashflow_rows_from_ledger(only, category_of), month)
    assert (s3.income, s3.expense) == (s1.income, s1.expense)
