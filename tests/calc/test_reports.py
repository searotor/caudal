"""Reports: every figure of the examples of SPEC 5.11.2 and 5.12 (book R, invented data)."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from decimal import Decimal as D

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.cashflow import add_months, month_end
from app.core.calc.model import CategoryInfo, CountedRow, Direction
from app.core.calc.reports import (
    BreakdownSide,
    ReportCalculator,
    ReportError,
    ReportFilter,
    heat_class,
    period_bounds,
    reference_period,
)

SALARY, REFUNDS, HOUSING, RENT, FOOD, GROCERIES, RESTAURANTS, TRANSPORT, FUEL = range(1, 10)
CATS = {
    SALARY: CategoryInfo(SALARY, None, "income"),
    REFUNDS: CategoryInfo(REFUNDS, None, "income"),
    HOUSING: CategoryInfo(HOUSING, None, "expense"),
    RENT: CategoryInfo(RENT, HOUSING, "expense"),
    FOOD: CategoryInfo(FOOD, None, "expense"),
    GROCERIES: CategoryInfo(GROCERIES, FOOD, "expense"),
    RESTAURANTS: CategoryInfo(RESTAURANTS, FOOD, "expense"),
    TRANSPORT: CategoryInfo(TRANSPORT, None, "expense"),
    FUEL: CategoryInfo(FUEL, TRANSPORT, "expense"),
}
C, T = 1, 2
FIRST = date(2024, 3, 5)
KEYS = {
    name: f"{n:064x}"
    for n, name in enumerate(["payroll", "tax", "landlord", "market", "bistro", "fuel", "atm"], 1)
}
HOME = {C: D(1), T: D(1)}


def money(value: Decimal | None) -> Decimal:
    assert value is not None
    return value.quantize(D("0.01"), rounding=ROUND_HALF_EVEN)


def pct(value: Decimal | None) -> Decimal:
    assert value is not None
    return money(value * 100)


def book() -> list[CountedRow]:
    rows: list[CountedRow] = []

    def add(
        on: date,
        account: int,
        amount: str,
        category: int | None,
        party: str | None,
        concept: str | None = None,
    ) -> None:
        value = D(amount)
        side: Direction
        if category is None:
            side = "income" if value > 0 else "expense"
        else:
            side = "income" if CATS[category].kind == "income" else "expense"
        rows.append(
            CountedRow(
                len(rows) + 1,
                on,
                account,
                "EUR",
                value,
                value,
                category,
                side,
                value if side == "income" else -value,
                None if party is None else KEYS[party],
                None if concept is None else KEYS[concept],
            )
        )

    # months before 2025-03 (household totals of the table of 5.11.2)
    history = [(date(2024, 3, 1), 440, 50)]
    history += [(date(2024, m, 1), 440, 60) for m in range(4, 13)]
    history += [(date(2025, 1, 1), 410, 70), (date(2025, 2, 1), 430, 80)]
    for month, food, fuel in history:
        day = FIRST if month == date(2024, 3, 1) else month
        add(day, C, "2500", SALARY, "payroll")
        add(day, C, "-800", RENT, "landlord")
        add(day, C, f"-{food}", GROCERIES, "market")
        add(day, C, f"-{fuel}", FUEL, "fuel")
    march = date(2025, 3, 10)
    add(march, C, "2500", SALARY, "payroll")
    add(march, C, "100", REFUNDS, "tax")
    add(march, C, "-800", RENT, "landlord")
    add(march, C, "-300", GROCERIES, "market")
    add(march, T, "-120", GROCERIES, "market")
    add(march, T, "20", GROCERIES, "market")
    add(march, T, "-64", RESTAURANTS, "bistro")
    add(march, C, "-55", FUEL, "fuel")
    add(march, T, "-35", FUEL, "fuel")
    add(march, C, "-150", None, None, "atm")
    return rows


def calculator() -> ReportCalculator:
    return ReportCalculator(book(), CATS, FIRST)


def filt(
    start: str = "2025-03-01",
    end: str = "2025-03-31",
    weights: dict[int, Decimal] | None = None,
    categories: frozenset[int] | None = None,
    uncategorized: bool = True,
) -> ReportFilter:
    return ReportFilter(
        date.fromisoformat(start),
        date.fromisoformat(end),
        HOME if weights is None else weights,
        categories,
        uncategorized,
    )


def test_breakdown_of_march() -> None:
    b = calculator().breakdown(filt())
    assert (b.income.total, b.expense.total, b.savings) == (D(2600), D(1504), D(1096))
    assert pct(b.savings_rate) == D("42.15")
    assert [(r.category_id, r.value, pct(r.pct)) for r in b.income.rows] == [
        (SALARY, D(2500), D("96.15")),
        (REFUNDS, D(100), D("3.85")),
    ]
    assert [(r.category_id, r.value, pct(r.pct)) for r in b.expense.rows] == [
        (HOUSING, D(800), D("53.19")),
        (FOOD, D(464), D("30.85")),
        (None, D(150), D("9.97")),
        (TRANSPORT, D(90), D("5.98")),
    ]
    food = next(r for r in b.expense.rows if r.category_id == FOOD)
    assert [(r.category_id, r.value, pct(r.pct)) for r in food.children] == [
        (GROCERIES, D(400), D("26.60")),
        (RESTAURANTS, D(64), D("4.26")),
    ]


def test_holders_and_one_account() -> None:
    calc = calculator()
    h1 = calc.breakdown(filt(weights={C: D("0.5"), T: D(1)}))
    assert (h1.income.total, h1.expense.total, h1.savings) == (D(1300), D("851.5"), D("448.5"))
    assert pct(h1.savings_rate) == D("34.50")
    h2 = calc.breakdown(filt(weights={C: D("0.5")}))
    assert (h2.income.total, h2.expense.total, h2.savings) == (D(1300), D("652.5"), D("647.5"))
    assert pct(h2.savings_rate) == D("49.81")
    assert h1.expense.total + h2.expense.total == D(1504)
    only = calc.breakdown(filt(weights={T: D(1)}))
    assert (only.income.total, only.expense.total, only.savings) == (D(0), D(199), D(-199))
    assert only.savings_rate is None


def test_quarter_and_comparisons() -> None:
    calc = calculator()
    start, end = period_bounds("quarter", "2025-q1", None, None, date(2025, 4, 10))
    quarter = filt(start.isoformat(), end.isoformat())
    b = calc.breakdown(quarter, compare="prev", kind="quarter")
    assert (b.income.total, b.expense.total, b.savings) == (D(7600), D(4094), D(3506))
    assert pct(b.savings_rate) == D("46.13")
    assert (b.expense.ref, b.expense.diff, pct(b.expense.diff_pct)) == (
        D(3900),
        D(194),
        D("4.97"),
    )
    assert calc.breakdown(quarter, compare="avg12", kind="quarter").expense.ref is None

    expected = {
        "prev": ("1310.00", "194.00", "14.81"),
        "prev_year": ("1290.00", "214.00", "16.59"),
        "avg12": ("1298.33", "205.67", "15.84"),
    }
    for mode, (ref, diff, percent) in expected.items():
        total = calc.compare(filt(), mode, "month").totals["expense"]  # type: ignore[arg-type]
        assert (money(total.ref), money(total.diff), pct(total.diff_pct)) == (
            D(ref),
            D(diff),
            D(percent),
        )
    prev = calc.compare(filt(), "prev", "month")
    assert [(r.category_id, r.diff) for r in prev.expense] == [
        (None, D(150)),
        (FOOD, D(34)),
        (TRANSPORT, D(10)),
        (HOUSING, D(0)),
    ]
    assert prev.expense[0].diff_pct is None
    assert pct(prev.expense[1].diff_pct) == D("7.91")
    assert pct(prev.expense[2].diff_pct) == D("12.50")
    assert [(r.category_id, r.diff) for r in prev.income] == [(REFUNDS, D(100)), (SALARY, D(0))]
    assert prev.income[0].diff_pct is None


def test_fuel_series() -> None:
    calc = calculator()
    s = calc.category_series(filt(), FUEL)
    assert [p.value for p in s.points] == [D(60)] * 9 + [D(70), D(80), D(90)]
    assert (s.total, s.mean, s.ytd) == (D(780), D(65), D(240))
    assert (s.max.value, s.max.month, s.min.value) == (D(90), date(2025, 3, 1), D(60))
    ma3 = {p.month: p.ma3 for p in s.points}
    assert ma3[date(2024, 4, 1)] is None
    assert money(ma3[date(2024, 5, 1)]) == D("56.67")
    assert money(ma3[date(2025, 1, 1)]) == D("63.33")
    assert ma3[date(2025, 2, 1)] == D(70)
    assert ma3[date(2025, 3, 1)] == D(80)
    fuel = filt(categories=frozenset({FUEL}), uncategorized=False)
    for mode, diff, percent in (
        ("prev", "10.00", "12.50"),
        ("prev_year", "40.00", "80.00"),
        ("avg12", "28.33", "45.95"),
    ):
        total = calc.compare(fuel, mode, "month").totals["expense"]  # type: ignore[arg-type]
        assert (money(total.diff), pct(total.diff_pct)) == (D(diff), D(percent))
    february = filt("2025-02-01", "2025-02-28", categories=frozenset({FUEL}), uncategorized=False)
    assert calc.compare(february, "avg12", "month").totals["expense"].ref is None


def test_flow() -> None:
    calc = calculator()
    flow = calc.flow(filt())
    assert [(n.label_kind, n.category_id, n.value) for n in flow.left] == [
        ("category", SALARY, D(2500)),
        ("category", REFUNDS, D(100)),
    ]
    assert [(n.label_kind, n.category_id, n.value) for n in flow.right] == [
        ("category", HOUSING, D(800)),
        ("category", FOOD, D(464)),
        ("uncategorized", None, D(150)),
        ("category", TRANSPORT, D(90)),
        ("savings", None, D(1096)),
    ]
    assert sum(n.value for n in flow.left) == sum(n.value for n in flow.right) == D(2600)
    card = calc.flow(filt(weights={T: D(1)}))
    assert [(n.label_kind, n.value) for n in card.left] == [("deficit", D(199))]
    assert [(n.category_id, n.value) for n in card.right] == [(FOOD, D(164)), (TRANSPORT, D(35))]

    def one(n: int, amount: int, category: int) -> CountedRow:
        value = D(amount)
        side: Direction = "income" if category == SALARY else "expense"
        signed = value if side == "income" else -value
        return CountedRow(
            n, date(2025, 3, 1), C, "EUR", value, value, category, side, signed, None, None
        )

    refund = ReportCalculator(
        [one(1, 1000, SALARY), one(2, -500, RENT), one(3, 30, GROCERIES)], CATS, FIRST
    ).flow(filt())
    assert [(n.label_kind, n.value) for n in refund.left] == [
        ("category", D(1000)),
        ("refund", D(30)),
    ]
    assert [(n.label_kind, n.value) for n in refund.right] == [
        ("category", D(500)),
        ("savings", D(530)),
    ]


def test_heatmap_of_the_quarter() -> None:
    h = calculator().heatmap(filt("2025-01-01", "2025-03-31"), "expense")
    got = {r.category_id: [(c.value, c.heat) for c in r.cells] for r in h.rows}
    assert got == {
        HOUSING: [(D(800), 9)] * 3,
        FOOD: [(D(410), 5), (D(430), 5), (D(464), 6)],
        TRANSPORT: [(D(70), 1), (D(80), 1), (D(90), 2)],
        None: [(D(0), 0), (D(0), 0), (D(150), 2)],
    }
    assert [r.total for r in h.rows] == [D(2400), D(1304), D(240), D(150)]
    assert h.col_totals == (D(1280), D(1310), D(1504))
    assert h.total == D(4094)
    assert heat_class(D(-1), D(10)) == 0


def test_counterparties() -> None:
    calc = calculator()
    spent = calc.counterparties(filt(), "expense")
    assert [(r.key, r.count, r.value, pct(r.pct)) for r in spent.rows] == [
        (KEYS["landlord"], 1, D(800), D("53.19")),
        (KEYS["market"], 3, D(400), D("26.60")),
        (KEYS["atm"], 1, D(150), D("9.97")),
        (KEYS["fuel"], 2, D(90), D("5.98")),
        (KEYS["bistro"], 1, D(64), D("4.26")),
    ]
    earned = calc.counterparties(filt(), "income")
    assert [(r.key, r.value, pct(r.pct)) for r in earned.rows] == [
        (KEYS["payroll"], D(2500), D("96.15")),
        (KEYS["tax"], D(100), D("3.85")),
    ]
    top = calc.counterparties(filt(), "expense", limit=2)
    assert (top.others_count, top.others_value, top.total) == (4, D(304), D(1504))


def test_savings_rate() -> None:
    points = calculator().savings_rate(filt(), date(2025, 3, 1), 12)
    by = {p.month: p for p in points}
    for month, rate in ((1, "48.80"), (2, "47.60"), (3, "42.15")):
        assert pct(by[date(2025, month, 1)].rate) == D(rate)
    assert pct(by[date(2025, 3, 1)].rate_12m) == D("47.53")
    assert pct(by[date(2025, 2, 1)].rate_12m) == D("48.07")
    assert by[date(2025, 1, 1)].rate_12m is None


def test_periods() -> None:
    today = date(2025, 4, 10)
    assert period_bounds("month", None, None, None, today) == (date(2025, 4, 1), date(2025, 4, 30))
    assert period_bounds("last12", None, None, None, today) == (
        date(2024, 4, 1),
        date(2025, 3, 31),
    )
    assert reference_period("range", date(2025, 3, 1), date(2025, 3, 10), "prev") == (
        date(2025, 2, 19),
        date(2025, 2, 28),
        1,
    )
    assert reference_period("range", date(2024, 2, 29), date(2024, 3, 1), "prev_year") == (
        date(2023, 2, 28),
        date(2023, 3, 1),
        1,
    )
    for bad in (("month", "2025-13", None, None), ("range", None, date(2025, 2, 1), None)):
        try:
            period_bounds(bad[0], bad[1], bad[2], bad[3], today)  # type: ignore[arg-type]
        except ReportError:
            continue
        raise AssertionError(bad)


rows_strategy = st.lists(
    st.tuples(
        st.integers(0, 89),
        st.sampled_from([C, T]),
        st.decimals(min_value=D(-5000), max_value=D(5000), places=2),
        st.sampled_from([None, SALARY, RENT, GROCERIES, RESTAURANTS, FUEL]),
    ),
    max_size=40,
)


@settings(max_examples=1000, deadline=None)
@given(data=rows_strategy, share=st.integers(0, 100))
def test_report_identities(data: list[tuple[int, int, Decimal, int | None]], share: int) -> None:
    rows = []
    for n, (days, account, amount, category) in enumerate(data, 1):
        side: Direction
        if category is None:
            side = "income" if amount > 0 else "expense"
        else:
            side = "income" if CATS[category].kind == "income" else "expense"
        on = add_months(date(2025, 1, 1), days // 30).replace(day=days % 28 + 1)
        value = amount if side == "income" else -amount
        rows.append(
            CountedRow(n, on, account, "EUR", amount, amount, category, side, value, None, None)
        )
    calc = ReportCalculator(rows, CATS, date(2025, 1, 1))
    f = filt("2025-01-01", "2025-03-31")
    b = calc.breakdown(f)
    sides: tuple[tuple[Direction, BreakdownSide], ...] = (
        ("income", b.income),
        ("expense", b.expense),
    )
    for side, side_data in sides:
        assert sum((r.value for r in side_data.rows), D(0)) == side_data.total
        for r in side_data.rows:
            if r.children and len(r.children) == len({c.category_id for c in r.children}):
                leaves = sum((c.value for c in r.children), D(0))
                own = sum(
                    (x.value for x in rows if x.category_id == r.category_id and x.side == side),
                    D(0),
                )
                assert leaves + own == r.value
    flow = calc.flow(f)
    assert sum((n.value for n in flow.left), D(0)) == sum((n.value for n in flow.right), D(0))
    heat = calc.heatmap(f, "expense")
    assert heat.total == b.expense.total
    a = D(share) / 100
    one = calc.breakdown(filt("2025-01-01", "2025-03-31", weights={C: a, T: D(1)}))
    two = calc.breakdown(filt("2025-01-01", "2025-03-31", weights={C: 1 - a}))
    assert one.expense.total + two.expense.total == b.expense.total
    for month in (date(2025, 1, 1), date(2025, 2, 1)):
        [p] = calc.fixed_variable(f, month, 1, linked_recurring=frozenset())
        assert p.fixed + p.variable == p.total
        spent = calc.breakdown(filt(month.isoformat(), month_end(month).isoformat()))
        assert p.total == spent.expense.total
