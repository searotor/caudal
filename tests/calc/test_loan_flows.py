"""Loans in income and expenses (SPEC 5.10, 5.13.7) and in the forecast (5.8.5); row 8c of 13,
the pure parts of criteria 8 and 9. Invented data; the figures are the hand examples of 5.13.7
and 5.8.5, repeated in the comments."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator, MappingFxSeries
from app.core.calc.cashflow import (
    CashflowCalculator,
    add_months,
    apply_loan_splits,
    apply_loan_splits_counted,
    cashflow_rows_from_ledger,
    exact_context,
    month_end,
    wealth_bridge,
)
from app.core.calc.forecast import (
    DepositSource,
    ForecastSource,
    LoanSource,
    Occurrence,
    PlannedItemsSource,
    UnplannedAverage,
    covered_movements,
    estimated_monthly_savings,
    loan_planned_duplicates,
    project_scenarios,
)
from app.core.calc.loans import Schedule, build_schedule
from app.core.calc.model import CategoryInfo, CountedRow, LoanSplit
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder
from tests.calc.test_forecast import item
from tests.calc.test_loans import loan_a

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
LOAN_INTEREST, BANK_FEES, GROCERIES = 50, 51, 52
CATS = {
    LOAN_INTEREST: CategoryInfo(LOAN_INTEREST, None, "expense"),
    BANK_FEES: CategoryInfo(BANK_FEES, None, "expense"),
    GROCERIES: CategoryInfo(GROCERIES, None, "expense"),
}
MARCH = date(2025, 3, 1)


def march_ledger() -> tuple[LedgerBuilder, int]:
    book = LedgerBuilder()
    book.account(1)
    book.move(1, MovementType.CONTRIBUTION, "2025-02-01", "10000.00")
    charge = book.move(1, MovementType.WITHDRAWAL, "2025-03-03", "-560.10")
    return book, charge


def test_linked_installment_in_march() -> None:
    """The linked charge of −560,10 (split 305,36 / 254,74 / 0) gives an expense of 254,74 in
    expense.loan_interest, S_flows −254,74 and X −305,36; ΔV of the cash = −560,10 = S + R + X."""
    book, charge = march_ledger()
    ledger = book.build()
    rows = cashflow_rows_from_ledger(ledger, {})
    split = {charge: LoanSplit(D("305.36"), D("254.74"), D("0.00"))}
    parts = apply_loan_splits(rows, split, {charge: D("-560.10")}, LOAN_INTEREST, BANK_FEES)
    assert [(r.part, r.amount_base, r.category_id) for r in parts if r.movement_id == charge] == [
        ("interest", D("-254.7400"), LOAN_INTEREST),
        ("principal", D("-305.3600"), None),
    ]
    stats = CashflowCalculator(parts, CATS, [], base_currency="EUR").month(MARCH)
    assert stats.expense == D("254.74")
    assert stats.expense_by_category == {LOAN_INTEREST: D("254.74")}
    assert stats.s_flows == D("-254.74")
    perf = Calculator(ledger).summary(Scope(ScopeKind.HOUSEHOLD), MARCH, month_end(MARCH))
    bridge = wealth_bridge(stats, perf)
    assert bridge.other == D("-305.36")
    assert bridge.delta_value == D("-560.10")
    assert bridge.savings + bridge.returns + bridge.other == bridge.delta_value
    # without the link the whole charge is an expense
    plain = CashflowCalculator(rows, CATS, [], base_currency="EUR").month(MARCH)
    assert plain.expense - stats.expense == D("305.36")


def test_prepayment_fee_goes_to_bank_fees_and_base_currency_split() -> None:
    """A linked prepayment of 2 760,12 (2 732,79 / 0 / 27,33): fee 27,33 in expense.bank_fees.
    In USD with amount_base −2 208,10 (b): i_base = 0, f_base = q4(2 208,10 × 27,33 / 2 760,12)
    = q4(21,8640…) = 21,8640 and p_base = b − f_base = 2 186,2360."""
    book = LedgerBuilder()
    book.account(1)
    book.move(1, MovementType.CONTRIBUTION, "2025-02-01", "9000.00")
    eur = book.move(1, MovementType.WITHDRAWAL, "2025-03-01", "-2760.12")
    rows = cashflow_rows_from_ledger(book.build(), {})
    split = {eur: LoanSplit(D("2732.79"), D("0.00"), D("27.33"))}
    parts = apply_loan_splits(rows, split, {eur: D("2760.12")}, LOAN_INTEREST, BANK_FEES)
    stats = CashflowCalculator(parts, CATS, [], base_currency="EUR").month(MARCH)
    assert stats.expense_by_category == {BANK_FEES: D("27.33")}
    assert stats.expense == D("27.33")
    usd = book.move(
        1, MovementType.WITHDRAWAL, "2025-03-02", "-2760.12", currency="USD", amount_base="-2208.10"
    )
    rows = cashflow_rows_from_ledger(book.build(), {})
    split = {usd: LoanSplit(D("2732.79"), D("0.00"), D("27.33"))}
    parts = [
        r
        for r in apply_loan_splits(rows, split, {usd: D("-2760.12")}, LOAN_INTEREST, BANK_FEES)
        if r.movement_id == usd
    ]
    assert [(r.part, r.amount_base) for r in parts] == [
        ("fee", D("-21.8640")),
        ("principal", D("-2186.2360")),
    ]
    assert sum((r.amount_base for r in parts), D(0)) == D("-2208.10")


def test_counted_rows_keep_only_interest_and_fee() -> None:
    """Reports (5.11), forecast and views (5.12): a linked movement contributes 254,74."""
    row = CountedRow(
        7,
        date(2025, 3, 3),
        1,
        "EUR",
        D("-560.10"),
        D("-560.10"),
        None,
        "expense",
        D("560.10"),
        None,
        None,
    )
    other = CountedRow(
        8,
        date(2025, 3, 4),
        1,
        "EUR",
        D("-20.00"),
        D("-20.00"),
        GROCERIES,
        "expense",
        D("20.00"),
        None,
        None,
    )
    split = {7: LoanSplit(D("305.36"), D("254.74"), D("0.00"))}
    out = apply_loan_splits_counted([row, other], split, LOAN_INTEREST, BANK_FEES)
    assert [(r.movement_id, r.part, r.amount, r.value, r.category_id) for r in out] == [
        (7, "interest", D("-254.74"), D("254.7400"), LOAN_INTEREST),
        (8, "whole", D("-20.00"), D("20.00"), GROCERIES),
    ]


# ---------------------------------------------------------------- criterion 8: properties

DAY = st.integers(0, 89).map(lambda n: date(2025, 1, 1) + timedelta(days=n))
CENTS = st.integers(1, 500_000).map(lambda n: D(n) / 100)


@PROPERTY
@given(
    moves=st.lists(
        st.tuples(DAY, CENTS, st.booleans(), st.integers(0, 100), st.integers(0, 3)),
        min_size=1,
        max_size=20,
    ),
)
def test_bridge_holds_and_links_only_remove_principal(
    moves: list[tuple[date, D, bool, int, int]],
) -> None:
    """ΔV = S + R + X exactly in every month with links; with links, the expense of each month
    is the one without links minus exactly the principal parts."""
    book = LedgerBuilder()
    book.account(1)
    book.move(1, MovementType.CONTRIBUTION, "2024-12-01", "100000.00")
    splits: dict[int, LoanSplit] = {}
    amounts: dict[int, D] = {}
    for on, amount, linked, share, fee in moves:
        mid = book.move(1, MovementType.WITHDRAWAL, on, -amount)
        if linked:
            principal = (amount * share / 100).quantize(D("0.01"))
            fee_part = min(D(fee), amount - principal)
            splits[mid] = LoanSplit(principal, amount - principal - fee_part, fee_part)
            amounts[mid] = amount
    ledger = book.build()
    rows = cashflow_rows_from_ledger(ledger, {})
    parts = apply_loan_splits(rows, splits, amounts, LOAN_INTEREST, BANK_FEES)
    with_links = CashflowCalculator(parts, CATS, [], base_currency="EUR")
    without = CashflowCalculator(rows, CATS, [], base_currency="EUR")
    calc = Calculator(ledger)
    for k in range(3):
        month = add_months(date(2025, 1, 1), k)
        stats = with_links.month(month)
        perf = calc.summary(Scope(ScopeKind.HOUSEHOLD), month, month_end(month))
        bridge = wealth_bridge(stats, perf)
        with exact_context():
            assert bridge.savings + bridge.returns + bridge.other == bridge.delta_value
        principal = sum(
            (-r.amount_base for r in parts if r.part == "principal" and r.on.month == month.month),
            D(0),
        )
        assert without.month(month).expense - stats.expense == principal


# ---------------------------------------------------------------- 5.8.5: forecast

TODAY = date(2025, 4, 1)


def loan_on_day_10() -> Schedule:
    """Loan A with installments of 554,60 on day 10 (signed 2025-03-10)."""
    t = replace(loan_a("french"), signed_on=date(2025, 3, 10), first_payment_on=date(2025, 4, 10))
    return build_schedule(t, [], [], TODAY)


def test_example_of_5_8_5() -> None:
    """t = 2025-04-01, H = 3, no planned items. L_caja = 10 000,00; deposit D of 5 000,00 maturing
    2025-05-15; installments of 554,60 on 04-10, 05-10 and 06-10 (07-10 is outside). L =
    15 000,00; planned expenses 3 × 554,60 = 1 663,80; coverage 13 336,20. Conservative: April
    10 000,00 − 554,60 = 9 445,40; May 9 445,40 − 554,60 + 5 000,00 = 13 890,80; June 13 336,20
    (= coverage). Planned = conservative."""
    fx = MappingFxSeries("EUR", {})
    sources: list[ForecastSource] = [
        LoanSource([loan_on_day_10()], "EUR", fx, TODAY),
        DepositSource([(9, date(2025, 5, 15), D("5000.00"))]),
    ]
    points = project_scenarios(D("15000.00"), sources, None, TODAY, 3, liquidity_cash=D("10000.00"))
    assert [p.conservative for p in points] == [D("9445.40"), D("13890.80"), D("13336.20")]
    assert [p.planned for p in points] == [p.conservative for p in points]
    assert [p.deposits for p in points] == [D(0), D("5000.00"), D(0)]
    expenses = sum((p.expense for p in points), D(0))
    assert expenses == D("1663.80")
    assert D("15000.00") - expenses == D("13336.20") == points[-1].conservative
    # without loans or deposits the scenarios are those of 0.1.0.dev5
    items = [item(1, "expense", "100", "2025-04-20")]
    old = project_scenarios(D(1000), [PlannedItemsSource(items)], None, TODAY, 3)
    new = project_scenarios(
        D(1000), [PlannedItemsSource(items)], None, TODAY, 3, liquidity_cash=D(1000)
    )
    assert old == new


def test_loan_source_and_estimated_savings() -> None:
    schedule = loan_on_day_10()
    source = LoanSource([schedule], "EUR", MappingFxSeries("EUR", {}), TODAY)
    found = list(source.occurrences(TODAY, date(2025, 6, 30)))
    assert [(o.source, o.ref, o.due, o.direction, o.expected) for o in found] == [
        ("loan", 1, date(2025, 4, 10), "expense", D("554.60")),
        ("loan", 1, date(2025, 5, 10), "expense", D("554.60")),
        ("loan", 1, date(2025, 6, 10), "expense", D("554.60")),
    ]
    usd = LoanSource([schedule], "USD", MappingFxSeries("USD", {}), TODAY)
    assert usd.fx_missing == 1
    assert list(usd.occurrences(TODAY, date(2025, 6, 30))) == []
    # s_est: installments are expenses, deposit maturities are own money (left out)
    avg = UnplannedAverage(12, D("3000"), D("1000"))
    deposit = DepositSource([(9, date(2025, 6, 15), D("5000.00"))])
    assert estimated_monthly_savings([deposit], avg, TODAY) == D(2000)
    assert estimated_monthly_savings([source], avg, TODAY) == D(2000) - D("554.60")


def test_what_was_paid_before_its_date_is_not_counted_again() -> None:
    """The example of 5.8.5 with the installment of 04-10 (number 1) paid on 03-28: the 554,60
    already left the cash of 10 000,00, so April ends with 10 000,00 and June with 8 890,80. The
    same for a planned expense of 100 on 04-20 and 05-20 whose first date is settled."""
    fx = MappingFxSeries("EUR", {})
    paid = frozenset({(1, "installment", 1)})
    loans = LoanSource([loan_on_day_10()], "EUR", fx, TODAY, paid)
    points = project_scenarios(D("10000.00"), [loans], None, TODAY, 3)
    assert [p.conservative for p in points] == [D("10000.00"), D("9445.40"), D("8890.80")]
    monthly = item(1, "expense", "100", "2025-04-20", recurrence="monthly")
    settled = replace(monthly, settled=frozenset({date(2025, 4, 20)}))
    points = project_scenarios(D(1000), [PlannedItemsSource([settled])], None, TODAY, 2)
    assert [p.conservative for p in points] == [D(1000), D(900)]


def test_linked_movements_are_covered_and_duplicates_warn() -> None:
    row = CountedRow(
        7,
        date(2025, 3, 3),
        1,
        "EUR",
        D("-554.60"),
        D("-554.60"),
        None,
        "expense",
        D("554.60"),
        None,
        None,
    )
    assert covered_movements([row], [], {}, {}, TODAY, horizon_months=3) == frozenset()
    assert covered_movements([row], [], {}, {}, TODAY, horizon_months=3, loan_linked={7}) == {7}
    schedule = loan_on_day_10()
    items = [
        item(1, "expense", "550.00", "2025-04-10"),  # |4,60| ≤ 5,546
        item(2, "expense", "560.10", "2025-04-10"),  # |5,50| ≤ 5,546
        item(3, "expense", "561.00", "2025-04-10"),  # 6,40 > 5,546
        item(4, "expense", "554.60", "2025-04-10", account=2),  # another account
        item(5, "expense", "554.60", "2025-04-10", "quarterly"),
        item(6, "income", "554.60", "2025-04-10"),
        item(7, "expense", "554.60", "2025-04-10", account=1),
        item(8, "expense", "554.60", "2025-04-10", active=False),
    ]
    assert loan_planned_duplicates(schedule, 1, items, TODAY) == [1, 2, 7]


@settings(max_examples=1000, deadline=None)
@given(
    payments=st.lists(st.tuples(st.integers(0, 400), CENTS), max_size=8),
    deposits=st.lists(st.tuples(st.integers(0, 400), CENTS), max_size=4),
    cash=CENTS,
    day=st.integers(0, 27),
    horizon=st.integers(1, 12),
)
def test_end_of_horizon_is_the_coverage(
    payments: list[tuple[int, D]],
    deposits: list[tuple[int, D]],
    cash: D,
    day: int,
    horizon: int,
) -> None:
    """C_{H−1} = L − Σ E, with L = L_caja + the deposits that mature in the projected months
    and Σ E the expenses of those months (see the note on the horizon tail in the report)."""
    today = date(2025, 1, 1) + timedelta(days=day)
    last = month_end(add_months(today, horizon - 1))
    in_months = [
        (today + timedelta(days=n), v) for n, v in deposits if today + timedelta(days=n) <= last
    ]

    class Payments:
        def occurrences(self, start: date, end: date) -> Iterator[Occurrence]:
            for n, v in payments:
                due = today + timedelta(days=n)
                if start <= due <= end:
                    yield Occurrence("loan", 1, due, "expense", v, v, v)

    sources: list[ForecastSource] = [
        Payments(),
        DepositSource([(n, d, v) for n, (d, v) in enumerate(in_months)]),
    ]
    points = project_scenarios(
        cash + sum((v for _, v in in_months), D(0)),
        sources,
        None,
        today,
        horizon,
        liquidity_cash=cash,
    )
    total = cash + sum((v for _, v in in_months), D(0))
    expenses = sum((p.expense for p in points), D(0))
    assert points[-1].conservative == total - expenses
    assert points[-1].planned == total - expenses
