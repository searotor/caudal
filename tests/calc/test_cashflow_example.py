"""SPEC 5.10 worked example as a test (phase 4b, criterion 2): exact equality at 2 decimals.

All data is invented. Base currency EUR. Accounts: C (id 1, current) and A (id 2, savings) with
track_cashflow = 1; F (id 3, fund account without cash, track_cashflow = 0). Instrument 1 is a
fund.

Hand calculation (the SPEC numbers):

Months before (invented so that the 3-month figures of SPEC hold):
- 2025-01: salary +2 400,00; groceries −1 400,00 → income 2 400,00, savings 1 000,00.
- 2025-02: salary +2 600,00; rent −1 200,00 → income 2 600,00, savings 1 400,00.

Opening on 2024-12-31 (adjustments, never income or expense): C 37 600,00 cash, A 5 000,00 cash,
F 100 units at 50,00. At the close of 2025-02-28: C = 37 600 + 1 000 + 1 400 = 40 000,00,
A = 5 000,00, F = 100 × 50,00 = 5 000,00 → V_start = 50 000,00.

Month 2025-03 (SPEC table, rows 1-10):
- income = 2 500,00 + 1,20 = 2 501,20
- expense = 800,00 + (320,50 − 20,50) + 5,00 + 150,00 = 1 255,00
- savings = 1 246,20; rate = 1 246,20 / 2 501,20 = 0,49824084… → 49,82 %
- C at the close: 40 000 + 2 500 − 800 − 320,50 + 20,50 − 300 − 1 000 − 5 − 150 = 39 945,00
- A at the close: 5 000 + 1 000 + 1,20 = 6 001,20
- F: buys 8 units for 300,00 from EXTERIOR (price 37,50 that day); 108 units at 52,35 on
  2025-03-31 = 5 653,80. V_end = 39 945,00 + 6 001,20 + 5 653,80 = 51 600,00 → ΔV = 1 600,00.
- net_flows = 2 500 + 20,50 − 800 − 320,50 − 300 − 150 + 300 = 1 250,00; gain = 350,00.
- S_flows = 2 500 + 20,50 − 800 − 320,50 − 150 = 1 250,00; S_results = 1,20 − 5,00 = −3,80.
- X = 1 250,00 − 1 250,00 = 0,00; R = 350,00 + 3,80 = 353,80; S + R + X = 1 600,00 = ΔV.

Averages: avg_3(savings) = (1 000 + 1 400 + 1 246,20) / 3 = 3 646,20 / 3 = 1 215,40;
3-month rate = 3 646,20 / (2 400 + 2 600 + 2 501,20) = 3 646,20 / 7 501,20 = 0,486082… → 48,61 %.
Against the previous month: 1 246,20 − 1 400,00 = −153,80 → −153,80 / 1 400,00 = −10,99 %.

Projection with P_0 = 10 000,00, s = 500,00 and i = 0,01: P_1 = 10 600,00, P_2 = 11 206,00,
P_3 = 11 818,06; with r = 0: P_3 = 11 500,00.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.calc import Calculator
from app.core.calc.cashflow import (
    CashflowCalculator,
    cashflow_rows_from_ledger,
    project,
    project_monthly,
    wealth_bridge,
)
from app.core.calc.model import CategoryInfo, Ledger, PlannedItemInfo
from app.core.calc.numeric import q
from app.core.categorize import (
    CategorizableRow,
    CategoryRuleSpec,
    RuleMatcher,
    RuleTarget,
    apply_rules,
    is_categorizable,
    normalize_rule_value,
)
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

D = Decimal
C, A, F = 1, 2, 3
FUND = 1
MARCH = date(2025, 3, 1)

# Categories (first level and second level).
SALARY, INTEREST = 1, 2
HOUSING, RENT = 10, 11
FOOD, GROCERIES = 20, 21
BANK_FEES = 30
OWN_ASSETS = 40
CATEGORIES = {
    SALARY: CategoryInfo(SALARY, None, "income"),
    INTEREST: CategoryInfo(INTEREST, None, "income"),
    HOUSING: CategoryInfo(HOUSING, None, "expense"),
    RENT: CategoryInfo(RENT, HOUSING, "expense"),
    FOOD: CategoryInfo(FOOD, None, "expense"),
    GROCERIES: CategoryInfo(GROCERIES, FOOD, "expense"),
    BANK_FEES: CategoryInfo(BANK_FEES, None, "expense"),
    OWN_ASSETS: CategoryInfo(OWN_ASSETS, None, "internal"),
}


def _rule(rid: int, op: str, raw: str, category: int) -> CategoryRuleSpec:
    return CategoryRuleSpec(
        id=rid,
        priority=rid * 10,
        field="description",
        op=op,  # type: ignore[arg-type]
        value=normalize_rule_value(raw),
        sign="any",
        account_id=None,
        category_id=category,
    )


RULES = [
    _rule(1, "contains", "acme payroll", SALARY),
    _rule(2, "starts_with", "rent ", RENT),
    _rule(3, "contains", "qz market", GROCERIES),
    _rule(4, "contains", "to fund", OWN_ASSETS),
]


def _ledger() -> tuple[Ledger, dict[int, str], dict[int, int]]:
    """The ledger, the description of each movement and the manual categories."""
    b = LedgerBuilder()
    b.account(C, type="current", shares={1: D(100)})
    b.account(A, type="savings", shares={1: D(100)})
    b.account(F, type="fund_account", cash=False, shares={1: D(100)})
    b.instrument(FUND)
    b.price(FUND, "2024-12-31", "50.00")
    b.price(FUND, "2025-02-28", "50.00")
    b.price(FUND, "2025-03-14", "37.50")
    b.price(FUND, "2025-03-31", "52.35")
    texts: dict[int, str] = {}
    # Opening (adjustments: never income or expense).
    b.move(C, T.ADJUSTMENT, "2024-12-31", "37600.00")
    b.move(A, T.ADJUSTMENT, "2024-12-31", "5000.00")
    b.move(F, T.ADJUSTMENT, "2024-12-31", instrument=FUND, units="100", cost_override="5000.00")
    # 2025-01 and 2025-02 (invented, SPEC "dos meses anteriores").
    texts[b.move(C, T.CONTRIBUTION, "2025-01-25", "2400.00")] = "ACME PAYROLL JAN"
    texts[b.move(C, T.WITHDRAWAL, "2025-01-28", "-1400.00")] = "QZ MARKET JAN"
    texts[b.move(C, T.CONTRIBUTION, "2025-02-25", "2600.00")] = "ACME PAYROLL FEB"
    texts[b.move(C, T.WITHDRAWAL, "2025-02-27", "-1200.00")] = "RENT FLAT 3B FEB"
    # 2025-03, rows 1 to 10 of the SPEC table.
    texts[b.move(C, T.CONTRIBUTION, "2025-03-03", "2500.00")] = "ACME PAYROLL MAR"  # 1
    texts[b.move(C, T.WITHDRAWAL, "2025-03-05", "-800.00")] = "RENT FLAT 3B"  # 2
    texts[b.move(C, T.WITHDRAWAL, "2025-03-10", "-320.50")] = "QZ MARKET 0412"  # 3
    texts[b.move(C, T.CONTRIBUTION, "2025-03-12", "20.50")] = "QZ MARKET REFUND"  # 4
    texts[b.move(C, T.WITHDRAWAL, "2025-03-14", "-300.00")] = "TRANSFER TO FUND"  # 5
    b.move(F, T.BUY, "2025-03-14", "-300.00", instrument=FUND, units="8", price="37.50")  # 6
    out_id = b.move(C, T.TRANSFER_OUT, "2025-03-20", "-1000.00")  # 7
    in_id = b.move(A, T.TRANSFER_IN, "2025-03-20", "1000.00")
    b.pair(out_id, in_id)
    fee_id = b.move(C, T.FEE, "2025-03-31", "-5.00")  # 8
    interest_id = b.move(A, T.INTEREST, "2025-03-31", "1.20")  # 9
    texts[b.move(C, T.WITHDRAWAL, "2025-03-25", "-150.00")] = "ATM 1234"  # 10
    manual = {fee_id: BANK_FEES, interest_id: INTEREST}
    return b.build(), texts, manual


def _categories_by_rules(ledger: Ledger, texts: dict[int, str], manual: dict[int, int]) -> dict:
    """Rules over every categorizable movement without a manual category (SPEC 5.10)."""
    targets = []
    for m in ledger.movements:
        if not is_categorizable(m, ledger.accounts[m.account_id]):
            continue
        manual_cat = manual.get(m.id)
        targets.append(
            RuleTarget(
                movement_id=m.id,
                row=CategorizableRow(m.account_id, m.amount, texts.get(m.id), None),
                category_id=manual_cat,
                source="manual" if manual_cat is not None else None,
            )
        )
    category_of: dict[int, int | None] = dict(manual)
    for change in apply_rules(targets, RuleMatcher(RULES)):
        category_of[change.movement_id] = change.new_category_id
    return category_of


@pytest.fixture(scope="module")
def example() -> tuple[Ledger, CashflowCalculator]:
    ledger, texts, manual = _ledger()
    category_of = _categories_by_rules(ledger, texts, manual)
    rows = cashflow_rows_from_ledger(ledger, category_of)
    planned = [
        # Rent planned monthly from January: 800,00 in March, compared with 800,00 spent.
        PlannedItemInfo(
            id=1,
            direction="expense",
            amount_min=None,
            amount_max=None,
            fixed=True,
            months=frozenset(),
            tracked_from=date(2000, 1, 1),
            account_id=None,
            counterparty_key=None,
            until=None,
            active=True,
            amount=D("800.00"),
            currency="EUR",
            first_due=date(2025, 1, 5),
            recurrence="monthly",
            category_id=RENT,
        ),
        # Yearly insurance due in June: nothing in March.
        PlannedItemInfo(
            id=2,
            direction="expense",
            amount_min=None,
            amount_max=None,
            fixed=True,
            months=frozenset(),
            tracked_from=date(2000, 1, 1),
            account_id=None,
            counterparty_key=None,
            until=None,
            active=True,
            amount=D("90.00"),
            currency="EUR",
            first_due=date(2024, 6, 1),
            recurrence="yearly",
            category_id=BANK_FEES,
        ),
    ]
    return ledger, CashflowCalculator(rows, CATEGORIES, planned, base_currency="EUR")


def m2(x: Decimal | None) -> Decimal:
    assert x is not None
    return q(x, 2)


def test_rules_assign_the_spec_categories() -> None:
    ledger, texts, manual = _ledger()
    category_of = _categories_by_rules(ledger, texts, manual)
    by_text = {texts[mid]: category_of.get(mid) for mid in texts}
    assert by_text["ACME PAYROLL MAR"] == SALARY
    assert by_text["RENT FLAT 3B"] == RENT
    assert by_text["QZ MARKET 0412"] == GROCERIES
    assert by_text["QZ MARKET REFUND"] == GROCERIES
    assert by_text["TRANSFER TO FUND"] == OWN_ASSETS
    assert by_text["ATM 1234"] is None
    # Rows 6 (buy) and 7 (paired cash transfer) are not categorizable.
    outside = [m for m in ledger.movements if m.type in (T.BUY, T.TRANSFER_IN, T.TRANSFER_OUT)]
    assert outside
    assert not any(is_categorizable(m, ledger.accounts[m.account_id]) for m in outside)


def test_month(example: tuple[Ledger, CashflowCalculator]) -> None:
    _, calc = example
    s = calc.month(MARCH)
    assert m2(s.income) == D("2501.20")
    assert m2(s.expense) == D("1255.00")
    assert m2(s.savings) == D("1246.20")
    assert q(s.savings_rate * 100, 2) == D("49.82")  # type: ignore[operator]
    exp = {k: m2(v) for k, v in s.expense_by_category.items()}
    assert exp == {
        HOUSING: D("800.00"),
        RENT: D("800.00"),
        FOOD: D("300.00"),
        GROCERIES: D("300.00"),
        BANK_FEES: D("5.00"),
        None: D("150.00"),
    }
    assert {k: m2(v) for k, v in s.income_by_category.items()} == {
        SALARY: D("2500.00"),
        INTEREST: D("1.20"),
    }
    assert {k: m2(v) for k, v in s.planned_by_category.items()} == {
        RENT: D("800.00"),
        HOUSING: D("800.00"),
    }
    assert m2(s.s_flows) == D("1250.00")
    assert m2(s.s_results) == D("-3.80")


def test_previous_months(example: tuple[Ledger, CashflowCalculator]) -> None:
    _, calc = example
    jan, feb = calc.month(date(2025, 1, 1)), calc.month(date(2025, 2, 1))
    assert (m2(jan.savings), m2(jan.income)) == (D("1000.00"), D("2400.00"))
    assert (m2(feb.savings), m2(feb.income)) == (D("1400.00"), D("2600.00"))


def test_rolling_and_comparison(example: tuple[Ledger, CashflowCalculator]) -> None:
    _, calc = example
    r3 = calc.rolling(MARCH, 3)
    assert m2(r3.avg_savings) == D("1215.40")
    assert q(r3.period_rate * 100, 2) == D("48.61")  # type: ignore[operator]
    assert m2(r3.avg_income) == D("2500.40")  # 7 501,20 / 3
    # 12 months: data starts in 2025-01, so it is not computable.
    r12 = calc.rolling(MARCH, 12)
    assert r12.avg_savings is None
    assert r12.period_rate is None
    cmp = calc.compare(MARCH)
    assert m2(cmp["prev"]["savings"]) == D("-153.80")
    assert q(cmp["prev"]["savings_pct"] * 100, 2) == D("-10.99")  # type: ignore[operator]
    assert all(v is None for v in cmp["prev_year"].values())
    assert all(v is None for v in cmp["avg12"].values())


def test_wealth_bridge(example: tuple[Ledger, CashflowCalculator]) -> None:
    ledger, calc = example
    perf = Calculator(ledger).summary(Scope(ScopeKind.HOUSEHOLD), MARCH, date(2025, 3, 31))
    assert m2(perf.value_start) == D("50000.00")
    assert m2(perf.value_end) == D("51600.00")
    assert m2(perf.net_flows) == D("1250.00")
    assert m2(perf.gain) == D("350.00")
    bridge = wealth_bridge(calc.month(MARCH), perf)
    assert m2(bridge.delta_value) == D("1600.00")
    assert m2(bridge.savings) == D("1246.20")
    assert m2(bridge.returns) == D("353.80")
    assert m2(bridge.other) == D("0.00")
    assert bridge.savings + bridge.returns + bridge.other == bridge.delta_value


def test_projection() -> None:
    points = project_monthly(D("10000.00"), D("500.00"), D("0.01"), 3, date(2025, 3, 1))
    assert [m2(p.value) for p in points] == [D("10600.00"), D("11206.00"), D("11818.06")]
    assert m2(points[-1].value_zero_return) == D("11500.00")
    assert [p.month for p in points] == [date(2025, 4, 1), date(2025, 5, 1), date(2025, 6, 1)]
    # Closed form: P_0 (1+i)^n + s ((1+i)^n − 1) / i = 10 303,01 + 1 515,05.
    assert points[-1].value == D("10000") * D("1.01") ** 3 + D("500") * (D("1.01") ** 3 - 1) / D(
        "0.01"
    )
    # With r = 1,01^12 − 1 (≈ 12,68 %), i = (1 + r)^(1/12) − 1 = 0,01 to 34 digits.
    r = D("1.01") ** 12 - 1
    via_r = project(D("10000.00"), D("500.00"), r, 3, date(2025, 3, 1))
    assert [m2(p.value) for p in via_r] == [D("10600.00"), D("11206.00"), D("11818.06")]
    assert m2(project(D("10000.00"), D("500.00"), D(0), 3, date(2025, 3, 1))[-1].value) == D(
        "11500.00"
    )
