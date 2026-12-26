"""Unit tests of `app/core/calc/cashflow.py` (SPEC 5.8, 5.10). Invented data, computed by hand."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.calc import Calculator, Flag, FxMissing, MappingFxSeries
from app.core.calc.cashflow import (
    PROJECTION_MAX_MONTHS,
    CashflowCalculator,
    CashflowError,
    add_months,
    amount_in_base,
    cashflow_rows_from_ledger,
    month_end,
    monthly_rate,
    planned_in_base,
    planned_occurrences,
    project,
    project_monthly,
    wealth_bridge,
)
from app.core.calc.model import (
    CashflowRow,
    CategoryInfo,
    MovementRow,
    PerformanceSummary,
    PlannedItemInfo,
)
from app.core.calc.numeric import calc_context
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

D = Decimal
SALARY, OTHER_INCOME = 1, 2
HOUSING, RENT, FOOD = 10, 11, 20
OWN = 30
CATS = {
    SALARY: CategoryInfo(SALARY, None, "income"),
    OTHER_INCOME: CategoryInfo(OTHER_INCOME, None, "income"),
    HOUSING: CategoryInfo(HOUSING, None, "expense"),
    RENT: CategoryInfo(RENT, HOUSING, "expense"),
    FOOD: CategoryInfo(FOOD, None, "expense"),
    OWN: CategoryInfo(OWN, None, "internal"),
}


def cf(
    on: str, amount: str, category: int | None = None, t: T = T.WITHDRAWAL, account: int = 1
) -> CashflowRow:
    return CashflowRow(date.fromisoformat(on), account, t, D(amount), category)


def planned(
    first: str,
    recurrence: str,
    *,
    until: str | None = None,
    amount: str = "10",
    category: int | None = RENT,
    active: bool = True,
    currency: str = "EUR",
) -> PlannedItemInfo:
    return PlannedItemInfo(
        id=1,
        direction="expense",
        amount_min=None,
        amount_max=None,
        fixed=True,
        months=frozenset(),
        tracked_from=date(2000, 1, 1),
        account_id=None,
        counterparty_key=None,
        amount=D(amount),
        currency=currency,
        first_due=date.fromisoformat(first),
        recurrence=recurrence,  # type: ignore[arg-type]
        until=None if until is None else date.fromisoformat(until),
        category_id=category,
        active=active,
    )


# ---------------------------------------------------------------- dates


def test_add_months_clamps_the_day() -> None:
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2023, 1, 31), 1) == date(2023, 2, 28)
    assert add_months(date(2024, 1, 31), 2) == date(2024, 3, 31)
    assert add_months(date(2024, 3, 15), -3) == date(2023, 12, 15)
    assert add_months(date(2024, 12, 1), 1) == date(2025, 1, 1)
    assert month_end(date(2024, 2, 10)) == date(2024, 2, 29)


# ---------------------------------------------------------------- planned expenses (5.8)


def _occ(p: PlannedItemInfo, start: str, end: str) -> list[str]:
    return [
        d.isoformat()
        for d in planned_occurrences(p, date.fromisoformat(start), date.fromisoformat(end))
    ]


def test_planned_occurrences() -> None:
    # Monthly from the 31st: always from first_due, so March is the 31st again.
    p = planned("2024-01-31", "monthly")
    assert _occ(p, "2024-01-01", "2024-04-30") == [
        "2024-01-31",
        "2024-02-29",
        "2024-03-31",
        "2024-04-30",
    ]
    assert _occ(planned("2024-02-15", "quarterly"), "2024-01-01", "2024-12-31") == [
        "2024-02-15",
        "2024-05-15",
        "2024-08-15",
        "2024-11-15",
    ]
    assert _occ(planned("2024-02-15", "semiannual"), "2024-03-01", "2025-03-01") == [
        "2024-08-15",
        "2025-02-15",
    ]
    assert _occ(planned("2020-02-29", "yearly"), "2023-01-01", "2024-12-31") == [
        "2023-02-28",
        "2024-02-29",
    ]
    assert _occ(planned("2024-06-01", "none"), "2024-01-01", "2024-12-31") == ["2024-06-01"]
    assert _occ(planned("2024-06-01", "none"), "2024-07-01", "2024-12-31") == []
    # `until` is the last possible date, included.
    p = planned("2024-01-10", "monthly", until="2024-03-10")
    assert _occ(p, "2024-01-01", "2024-12-31") == ["2024-01-10", "2024-02-10", "2024-03-10"]
    assert _occ(planned("2024-01-10", "monthly", active=False), "2024-01-01", "2024-12-31") == []
    assert _occ(planned("2024-01-10", "monthly"), "2024-02-01", "2024-01-01") == []
    # Far from first_due the loop starts near `start` (bounded work).
    assert _occ(planned("1990-01-05", "monthly"), "2090-03-01", "2090-03-31") == ["2090-03-05"]
    with pytest.raises(CashflowError) as e:
        _occ(planned("2024-01-01", "weekly"), "2024-01-01", "2024-12-31")
    assert e.value.code == "E_PLANNED_RECURRENCE"


def test_planned_in_base() -> None:
    fx = MappingFxSeries("EUR", {"USD": [(date(2024, 1, 1), D("1.25"))]})  # USD per EUR
    eur = planned("2024-01-01", "monthly", amount="10")
    usd = planned("2024-01-01", "monthly", amount="10", currency="USD")
    out = planned_in_base([eur, usd], "EUR", fx, date(2024, 6, 1))
    assert out[0] is eur
    assert (out[1].amount, out[1].currency) == (D("8.00"), "EUR")  # 10 / 1,25
    with pytest.raises(FxMissing, match="E_FX_MISSING"):
        planned_in_base([usd], "EUR", fx, date(2023, 6, 1))


def test_planned_by_category_rolls_up_to_the_parent() -> None:
    rows = [cf("2024-03-02", "-500", RENT)]
    plan = [planned("2024-01-05", "monthly", amount="450"), planned("2024-03-20", "none")]
    s = CashflowCalculator(rows, CATS, plan, base_currency="EUR").month(date(2024, 3, 1))
    assert s.planned_by_category == {RENT: D(460), HOUSING: D(460)}
    assert s.expense_by_category == {RENT: D(500), HOUSING: D(500)}
    # Filtered by account: planned expenses are household figures, so none.
    calc = CashflowCalculator(rows, CATS, plan)
    assert calc.month(date(2024, 3, 1), account_id=1).planned_by_category == {}


# ---------------------------------------------------------------- base currency


def _movement(**kw: object) -> MovementRow:
    fields: dict[str, object] = {
        "id": 1,
        "account_id": 1,
        "instrument_id": None,
        "type": T.WITHDRAWAL,
        "trade_date": date(2024, 3, 4),
        "seq": 0,
        "units": None,
        "price": None,
        "amount": D("-10.00"),
        "currency": "EUR",
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "transfer_peer_id": None,
    }
    fields.update(kw)
    return MovementRow(**fields)  # type: ignore[arg-type]


def test_amount_in_base() -> None:
    fx = MappingFxSeries("EUR", {"USD": [(date(2024, 3, 1), D("1.1"))]})  # USD per EUR
    assert amount_in_base(_movement(), "EUR", fx) == D("-10.00")
    assert amount_in_base(_movement(currency="USD", amount_base=D("-9")), "EUR", fx) == D("-9")
    # −10,00 / 1,1 = −9,0909… → −9,0909 (money scale, as the engine does).
    assert amount_in_base(_movement(currency="USD"), "EUR", fx) == D("-9.0909")
    with pytest.raises(FxMissing, match="E_FX_MISSING"):
        amount_in_base(_movement(currency="GBP"), "EUR", fx)


# ---------------------------------------------------------------- month statistics


def test_month_definitions() -> None:
    rows = [
        cf("2024-03-01", "1000", SALARY, T.CONTRIBUTION),
        cf("2024-03-02", "-50", SALARY),  # a charge in an income category reduces income
        cf("2024-03-03", "300", None, T.CONTRIBUTION),  # uncategorized > 0: income
        cf("2024-03-04", "-200", FOOD),
        cf("2024-03-05", "20", FOOD, T.CONTRIBUTION),  # refund: reduces the expense
        cf("2024-03-06", "-70", None),  # uncategorized < 0: expense
        cf("2024-03-07", "-999", OWN),  # internal: neither
        cf("2024-03-08", "999", OWN, T.CONTRIBUTION),
        cf("2024-03-09", "0", None),  # zero: neither
        cf("2024-03-10", "2.5", OTHER_INCOME, T.INTEREST),
        cf("2024-03-11", "-4", None, T.FEE),
        cf("2024-03-12", "-1", None, T.TAX),
        cf("2024-04-01", "77", None, T.CONTRIBUTION),  # another month
    ]
    s = CashflowCalculator(rows, CATS, []).month(date(2024, 3, 15))
    assert s.month == date(2024, 3, 1)
    assert s.income == D("1252.5")  # 1000 − 50 + 300 + 2,5
    assert s.expense == D("255")  # 200 − 20 + 70 + 4 + 1
    assert s.savings == D("997.5")
    with calc_context():
        assert s.savings_rate == D("997.5") / D("1252.5")
    # flows: 1000 − 50 + 300 − 200 + 20 − 70 = 1000; results: 2,5 − 4 − 1 = −2,5
    assert (s.s_flows, s.s_results) == (D(1000), D("-2.5"))
    assert s.income_by_category == {SALARY: D(950), None: D(300), OTHER_INCOME: D("2.5")}
    assert s.expense_by_category == {FOOD: D(180), None: D(75)}


def test_savings_rate_not_computable() -> None:
    calc = CashflowCalculator([cf("2024-03-01", "-10", FOOD)], CATS, [])
    assert calc.month(date(2024, 3, 1)).savings_rate is None
    calc = CashflowCalculator([cf("2024-03-01", "-10", SALARY)], CATS, [])  # income −10
    assert calc.month(date(2024, 3, 1)).savings_rate is None
    assert calc.month(date(2023, 3, 1)).income == 0


def test_account_filter() -> None:
    rows = [cf("2024-03-01", "-10", FOOD, account=1), cf("2024-03-01", "-7", FOOD, account=4)]
    calc = CashflowCalculator(rows, CATS, [])
    assert calc.month(date(2024, 3, 1)).expense == 17
    assert calc.month(date(2024, 3, 1), account_id=4).expense == 7
    assert calc.month(date(2024, 3, 1), account_id=4).account_id == 4


@pytest.mark.parametrize(
    ("cats", "rows", "plan", "code"),
    [
        ({1: CategoryInfo(2, None, "income")}, [], [], "E_CATEGORY_ID"),
        ({1: CategoryInfo(1, 9, "income")}, [], [], "E_UNKNOWN_CATEGORY"),
        (
            {1: CategoryInfo(1, None, "income"), 2: CategoryInfo(2, 1, "expense")},
            [],
            [],
            "E_CATEGORY_KIND",
        ),
        (
            {
                1: CategoryInfo(1, None, "expense"),
                2: CategoryInfo(2, 1, "expense"),
                3: CategoryInfo(3, 2, "expense"),
            },
            [],
            [],
            "E_CATEGORY_DEPTH",
        ),
        ({1: CategoryInfo(1, None, "other")}, [], [], "E_CATEGORY_KIND"),  # type: ignore[arg-type]
        (CATS, [cf("2024-01-01", "-1", 99)], [], "E_UNKNOWN_CATEGORY"),
        (CATS, [cf("2024-01-01", "-1", None, T.TRANSFER_OUT)], [], "E_NOT_CATEGORIZABLE"),
        (CATS, [], [planned("2024-01-01", "none", category=SALARY)], "E_PLANNED_CATEGORY"),
        (CATS, [], [planned("2024-01-01", "none", currency="USD")], "E_PLANNED_CURRENCY"),
    ],
)
def test_calculator_validation(
    cats: dict[int, CategoryInfo],
    rows: list[CashflowRow],
    plan: list[PlannedItemInfo],
    code: str,
) -> None:
    with pytest.raises(CashflowError) as e:
        CashflowCalculator(rows, cats, plan, base_currency="EUR")
    assert e.value.code == code


# ---------------------------------------------------------------- rolling and comparison


def _monthly(savings: list[tuple[str, str, str]]) -> CashflowCalculator:
    rows = []
    for month, income, expense in savings:
        rows.append(cf(f"{month}-05", income, SALARY, T.CONTRIBUTION))
        rows.append(cf(f"{month}-20", f"-{expense}", FOOD))
    return CashflowCalculator(rows, CATS, [])


def test_rolling_needs_data_in_every_month() -> None:
    calc = _monthly([("2024-02", "100", "40"), ("2024-04", "200", "50")])
    assert calc.first_month() == date(2024, 2, 1)
    r = calc.rolling(date(2024, 4, 1), 3)
    # Feb 60, Mar 0 (no movements but after the first month with data), Apr 150.
    assert r.avg_savings == D(70)
    assert r.avg_income == D(100)
    assert r.avg_expense == D(30)
    with calc_context():
        assert r.period_rate == D(210) / D(300)
    assert r.avg_expense_by_category == {FOOD: D(30)}
    assert r.avg_income_by_category == {SALARY: D(100)}
    assert calc.rolling(date(2024, 3, 1), 3).avg_savings is None
    with calc_context():
        assert calc.rolling(date(2025, 1, 1), 12).avg_savings == D(210) / D(12)
    assert calc.rolling(date(2024, 12, 1), 12).avg_savings is None
    with pytest.raises(CashflowError):
        calc.rolling(date(2024, 4, 1), 6)  # type: ignore[arg-type]
    # Per account: account 4 has no data at all.
    assert calc.rolling(date(2024, 4, 1), 3, account_id=4).avg_savings is None


def test_period_rate_not_computable_without_income() -> None:
    calc = _monthly([("2024-01", "0", "10"), ("2024-02", "0", "10"), ("2024-03", "0", "10")])
    r = calc.rolling(date(2024, 3, 1), 3)
    assert r.avg_savings == D(-10)
    assert r.period_rate is None


def test_compare() -> None:
    months = [(f"2023-{m:02d}", "1000", "500") for m in range(1, 13)]
    months += [("2024-01", "1200", "500")]
    calc = _monthly(months)
    cmp = calc.compare(date(2024, 1, 1))
    # Previous month: savings 700 vs 500 → +200, +40 %.
    assert cmp["prev"]["savings"] == D(200)
    assert cmp["prev"]["savings_pct"] == D("0.4")
    assert cmp["prev"]["income_pct"] == D("0.2")
    assert cmp["prev"]["expense"] == D(0)
    with calc_context():
        assert cmp["prev"]["savings_rate"] == D(700) / D(1200) - D("0.5")
    # Same month a year before (2023-01).
    assert cmp["prev_year"]["savings"] == D(200)
    # 12-month mean ending in 2024-01: savings (11 × 500 + 700) / 12.
    with calc_context():
        avg = (D(11) * 500 + 700) / 12
        assert cmp["avg12"]["savings"] == D(700) - avg
        assert cmp["avg12"]["savings_pct"] == (D(700) - avg) / abs(avg)
    # Reference before the first month with data: not computable.
    early = calc.compare(date(2023, 1, 1))
    assert all(v is None for v in early["prev"].values())
    # x_ref = 0: the difference exists, the percentage does not.
    calc = _monthly([("2024-01", "500", "500"), ("2024-02", "600", "500")])
    cmp = calc.compare(date(2024, 2, 1))
    assert cmp["prev"]["savings"] == D(100)
    assert cmp["prev"]["savings_pct"] is None


# ---------------------------------------------------------------- bridge and projection


def _perf(start: date, end: date) -> PerformanceSummary:
    z = D(0)
    return PerformanceSummary(
        start, end, D(100), D(150), D(30), D(20), z, None, None, z, z, z, z, z, z, z, 0
    )


def test_wealth_bridge_checks_period_and_scope() -> None:
    calc = CashflowCalculator([cf("2024-03-01", "40", None, T.CONTRIBUTION)], CATS, [])
    stats = calc.month(date(2024, 3, 1))
    bridge = wealth_bridge(stats, _perf(date(2024, 3, 1), date(2024, 3, 31)))
    assert (bridge.delta_value, bridge.savings, bridge.returns, bridge.other) == (
        D(50),
        D(40),
        D(20),
        D(-10),
    )
    with pytest.raises(CashflowError) as e:
        wealth_bridge(stats, _perf(date(2024, 3, 1), date(2024, 3, 30)))
    assert e.value.code == "E_BRIDGE_PERIOD"
    with pytest.raises(CashflowError) as e:
        wealth_bridge(calc.month(date(2024, 3, 1), 1), _perf(date(2024, 3, 1), date(2024, 3, 31)))
    assert e.value.code == "E_BRIDGE_SCOPE"


def test_projection_limits() -> None:
    start = date(2024, 12, 31)
    assert project(D(1), D(1), D("0.03"), 0, start) == []
    assert len(project(D(1), D(1), D("0.03"), PROJECTION_MAX_MONTHS, start)) == 600
    assert project(D(1), D(1), D("0.03"), 1, start)[0].month == date(2025, 1, 1)
    with pytest.raises(CashflowError) as e:
        project(D(1), D(1), D("0.03"), PROJECTION_MAX_MONTHS + 1, start)
    assert e.value.code == "E_PROJECTION_MONTHS"
    for bad in (D(-1), D(-2), D("NaN"), D("Infinity")):
        with pytest.raises(CashflowError) as e:
            monthly_rate(bad)
        assert e.value.code == "E_PROJECTION_RETURN"
    with pytest.raises(CashflowError) as e:
        project_monthly(D("NaN"), D(1), D(0), 1, start)
    assert e.value.code == "E_PROJECTION_VALUE"


def test_monthly_rate() -> None:
    # (1 + 0,03)^(1/12) − 1 = 0,002466269772…; twelve months give back 3 % to 30 digits.
    i = monthly_rate(D("0.03"))
    assert round(i, 12) == D("0.002466269772")
    with calc_context():
        assert abs((1 + i) ** 12 - D("1.03")) < D("1e-30")
    assert monthly_rate(D(0)) == 0
    assert monthly_rate(D("-0.2")) < 0
    # Without savings and with r = 0 the value stays the same.
    assert all(p.value == D(1000) for p in project(D(1000), D(0), D(0), 24, date(2024, 1, 1)))


# ---------------------------------------------------------------- credit card (decision 28)


def test_credit_card_purchases_count_and_the_settlement_does_not() -> None:
    """Phase 4b criterion 10 at the pure level (the demo test is the demo agent's).

    Current account C (1) and credit card K (2). Purchases on K: −40,00 food, −25,50 food;
    on 2024-04-05 the paired settlement C → K of 65,50. Expense of March = 65,50; April = 0.
    K's balance is −65,50 at the end of March without the negative_cash flag.
    """
    b = LedgerBuilder()
    b.account(1, type="current", shares={1: D(100)})
    b.account(2, type="credit_card", shares={1: D(100)})
    b.move(1, T.ADJUSTMENT, "2024-02-28", "1000.00")
    p1 = b.move(2, T.WITHDRAWAL, "2024-03-10", "-40.00")
    p2 = b.move(2, T.WITHDRAWAL, "2024-03-22", "-25.50")
    out_id = b.move(1, T.TRANSFER_OUT, "2024-04-05", "-65.50")
    in_id = b.move(2, T.TRANSFER_IN, "2024-04-05", "65.50")
    b.pair(out_id, in_id)
    ledger = b.build()
    category_of: dict[int, int | None] = {p1: FOOD, p2: FOOD, out_id: FOOD, in_id: FOOD}
    calc = CashflowCalculator(cashflow_rows_from_ledger(ledger, category_of), CATS, [])
    assert calc.month(date(2024, 3, 1)).expense == D("65.50")
    assert calc.month(date(2024, 3, 1)).expense_by_category == {FOOD: D("65.50")}
    april = calc.month(date(2024, 4, 1))
    assert (april.income, april.expense) == (0, 0)
    engine = Calculator(ledger)
    assert engine.cash_balance(2, "EUR", date(2024, 3, 31)) == D("-65.50")
    points = engine.daily(Scope(ScopeKind.ACCOUNT, 2), date(2024, 3, 1), date(2024, 3, 31))
    assert not any(p.flags & Flag.NEGATIVE_CASH for p in points)
