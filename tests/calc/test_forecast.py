"""Forecast: every hand example of SPEC 5.8 (invented data) and properties."""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.cashflow import add_months, month_start, planned_occurrences
from app.core.calc.forecast import (
    PlannedItemsSource,
    UnplannedAverage,
    covered_movements,
    estimated_monthly_savings,
    project_scenarios,
    unplanned_average,
)
from app.core.calc.model import CategoryInfo, CountedRow, Direction, PlannedItemInfo
from app.core.calc.planned_links import (
    AMBIGUOUS_SHOWN,
    MATCH_PAIR_BUDGET,
    ActualLine,
    OccurrenceRef,
    find_planned_links,
    forecast_error,
    occurrence_status,
)
from app.core.calc.recurring import RecurringProposal, covered_groups, detect_recurring
from app.imports import matching

SALARY, RENT, UTILITIES, INSURANCE, COMMUNITY, HOUSING, OTHER = 1, 3, 4, 5, 6, 2, 7
CATS = {
    SALARY: CategoryInfo(SALARY, None, "income"),
    HOUSING: CategoryInfo(HOUSING, None, "expense"),
    RENT: CategoryInfo(RENT, HOUSING, "expense"),
    UTILITIES: CategoryInfo(UTILITIES, HOUSING, "expense"),
    INSURANCE: CategoryInfo(INSURANCE, None, "expense"),
    COMMUNITY: CategoryInfo(COMMUNITY, HOUSING, "expense"),
    OTHER: CategoryInfo(OTHER, None, "expense"),
}
ACC_C, ACC_T = 1, 2


def item(
    ident: int,
    direction: Direction,
    amount: str,
    first: str,
    recurrence: str = "monthly",
    *,
    low: str | None = None,
    high: str | None = None,
    variable: bool = False,
    category: int | None = None,
    account: int | None = None,
    until: str | None = None,
    months: tuple[int, ...] = (),
    cp: str | None = None,
    tracked: str = "2025-01-01",
    active: bool = True,
) -> PlannedItemInfo:
    return PlannedItemInfo(
        id=ident,
        direction=direction,
        amount=D(amount),
        amount_min=None if low is None else D(low),
        amount_max=None if high is None else D(high),
        fixed=not variable,
        currency="EUR",
        first_due=date.fromisoformat(first),
        recurrence=recurrence,  # type: ignore[arg-type]
        months=frozenset(months),
        until=None if until is None else date.fromisoformat(until),
        tracked_from=date.fromisoformat(tracked),
        category_id=category,
        account_id=account,
        counterparty_key=cp,
        active=active,
    )


def row(
    ident: int,
    on: str,
    amount: str,
    *,
    category: int | None = None,
    account: int = ACC_C,
    cp: str | None = None,
    side: Direction | None = None,
) -> CountedRow:
    value = D(amount)
    if side is None:
        if category is None:
            side = "income" if value > 0 else "expense"
        else:
            side = "income" if CATS[category].kind == "income" else "expense"
    return CountedRow(
        ident,
        date.fromisoformat(on),
        account,
        "EUR",
        value,
        value,
        category,
        side,
        value if side == "income" else -value,
        cp,
        None,
    )


def test_occurrences_of_concrete_months() -> None:
    def days(p: PlannedItemInfo, end: str) -> list[str]:
        return [d.isoformat() for d in planned_occurrences(p, p.first_due, date.fromisoformat(end))]

    a = item(1, "expense", "1", "2025-06-30", "months", months=(6, 12))
    assert days(a, "2026-12-31") == ["2025-06-30", "2025-12-30", "2026-06-30", "2026-12-30"]
    b = item(1, "expense", "1", "2025-08-31", "months", months=(2, 8))
    assert days(b, "2026-08-31") == ["2025-08-31", "2026-02-28", "2026-08-31"]
    c = item(1, "expense", "1", "2025-08-31", "months", months=(2, 8), until="2026-03-01")
    assert days(c, "2027-01-01") == ["2025-08-31", "2026-02-28"]


# ---------------------------------------------------------------- 5.8.2


EXAMPLE_ITEMS = [
    item(1, "income", "2000.00", "2025-04-28", category=SALARY),
    item(2, "expense", "800.00", "2025-04-01", category=RENT),
    item(
        3,
        "expense",
        "100.00",
        "2025-04-15",
        low="80.00",
        high="130.00",
        variable=True,
        category=UTILITIES,
    ),
    item(4, "expense", "300.00", "2025-05-20", "yearly", category=INSURANCE),
]


def example_rows() -> list[CountedRow]:
    rows: list[CountedRow] = []
    for k in range(12):
        month = add_months(date(2024, 4, 1), k)
        rows.append(row(len(rows) + 1, month.isoformat(), "2000.00", category=SALARY))
        rows.append(row(len(rows) + 1, month.isoformat(), "-800.00", category=RENT))
        rows.append(row(len(rows) + 1, month.isoformat(), "-100.00", category=UTILITIES))
        rows.append(row(len(rows) + 1, month.isoformat(), "50.00"))  # 600.00 of other income
        rows.append(row(len(rows) + 1, month.isoformat(), "-600.00"))  # 7200.00 of other expense
    rows.append(row(len(rows) + 1, "2024-07-01", "-290.00", category=INSURANCE))
    return rows


def test_example_of_three_scenarios() -> None:
    today = date(2025, 4, 1)
    rows = example_rows()
    covered = covered_movements(rows, EXAMPLE_ITEMS, {}, CATS, today, horizon_months=3)
    avg = unplanned_average(rows, covered, today, date(2024, 4, 1))
    assert avg == UnplannedAverage(12, D(50), D(600))
    everything = unplanned_average(rows, frozenset(), today, date(2024, 4, 1))
    assert everything is not None
    assert everything.income == D(2050)
    assert round(everything.expense, 2) == D("1524.17")

    source = PlannedItemsSource(EXAMPLE_ITEMS)
    points = project_scenarios(D("10000.00"), [source], avg, today, 3)
    got = [
        (
            p.income,
            p.expense,
            p.expense_low,
            p.expense_high,
            p.conservative,
            p.planned,
            p.estimated,
            p.estimated_low,
            p.estimated_high,
        )
        for p in points
    ]
    table = [
        "2000 900 880 930 9100 11100 10550 10520 10570",
        "2000 1200 1180 1230 7900 11900 10800 10740 10840",
        "2000 900 880 930 7000 13000 11350 11260 11410",
    ]
    assert got == [tuple(D(x) for x in line.split()) for line in table]
    assert estimated_monthly_savings([source], avg, today) == D("525")


def test_minimal_case_and_the_fraction_of_the_current_month() -> None:
    items = [
        item(1, "income", "2000", "2025-04-28"),
        item(2, "expense", "800", "2025-04-28"),
    ]
    avg = UnplannedAverage(12, D(300), D(100))
    points = project_scenarios(D(10000), [PlannedItemsSource(items)], avg, date(2025, 4, 16), 4)
    for k, p in enumerate(points):
        assert p.planned - p.conservative == D(2000) * (k + 1)
    for before, after in itertools.pairwise(points):
        assert after.planned - before.planned == D(1200)
        assert after.conservative - before.conservative == D(-800)
    assert points[0].estimated is not None
    assert points[0].estimated - points[0].planned == D(100)  # f0 = 0.5


def test_without_income_items_planned_is_the_conservative_scenario() -> None:
    items = [item(2, "expense", "800", "2025-04-28")]
    points = project_scenarios(D(10000), [PlannedItemsSource(items)], None, date(2025, 4, 16), 6)
    assert [p.planned for p in points] == [p.conservative for p in points]
    assert points[-1].conservative == D(10000 - 6 * 800)


def test_one_off_and_ended_items_do_not_erase_the_history_of_their_category() -> None:
    today = date(2025, 4, 1)
    rows = [
        row(n, add_months(date(2024, 4, 5), n).isoformat(), "-100", category=RENT)
        for n in range(12)
    ]

    def covered(p: PlannedItemInfo, linked: dict[int, int] | None = None) -> int:
        return len(covered_movements(rows, [p], linked or {}, CATS, today, horizon_months=3))

    past = item(1, "expense", "100", "2024-01-10", "none", category=RENT)
    assert covered(past) == 0
    assert covered(past, {rows[0].movement_id: 1}) == 1  # what is linked stays out
    assert covered(item(1, "expense", "100", "2025-09-01", "none", category=RENT)) == 0  # beyond H
    assert covered(item(1, "expense", "100", "2025-06-01", "none", category=RENT)) == 12
    assert covered(item(1, "expense", "100", "2024-06-01", "none", category=RENT)) == 12
    ended = item(1, "expense", "100", "2022-01-01", category=RENT, until="2023-12-31")
    assert covered(ended) == 0
    assert covered(item(1, "expense", "100", "2028-01-01", category=RENT)) == 12  # recurring
    yearly = item(1, "expense", "100", "2023-09-01", "yearly", category=RENT)
    assert covered(yearly) == 12


def test_short_history_has_no_estimate() -> None:
    today = date(2025, 4, 1)
    assert unplanned_average([], frozenset(), today, None) is None
    assert unplanned_average([], frozenset(), today, date(2025, 2, 10)) is None
    assert unplanned_average([], frozenset(), today, date(2025, 1, 10)) is not None
    points = project_scenarios(D(1), [], None, today, 2)
    assert points[0].estimated is None
    assert points[0].estimated_low is None


amounts = st.decimals(min_value=D("0.01"), max_value=D("99999"), places=2)


@settings(max_examples=1000, deadline=None)
@given(
    income=amounts,
    expense=amounts,
    spread=amounts,
    avg_in=amounts,
    avg_out=amounts,
    day=st.integers(0, 700),
    horizon=st.integers(1, 24),
)
def test_scenario_properties(
    income: D, expense: D, spread: D, avg_in: D, avg_out: D, day: int, horizon: int
) -> None:
    today = date(2025, 1, 1) + timedelta(days=day)
    items = [
        item(1, "income", str(income), "2025-01-28"),
        item(
            2,
            "expense",
            str(expense),
            "2025-01-15",
            variable=True,
            high=str(expense + spread),
        ),
    ]
    liquidity = D(1000)
    avg = UnplannedAverage(12, avg_in, avg_out)
    for p in project_scenarios(liquidity, [PlannedItemsSource(items)], avg, today, horizon):
        assert p.conservative <= p.planned
        assert p.estimated_low is not None
        assert p.estimated is not None
        assert p.estimated_high is not None
        assert p.estimated_low <= p.estimated <= p.estimated_high


# ---------------------------------------------------------------- 5.8.3


KEY = {
    name: f"{n:064x}"
    for n, name in enumerate(["acme", "stream", "power", "market", "insure", "bonus", "gym"], 1)
}


def recurring_rows() -> list[CountedRow]:
    rows: list[CountedRow] = []

    def add(on: str, amount: str, name: str | None, category: int | None = None) -> None:
        rows.append(
            row(
                len(rows) + 1,
                on,
                amount,
                cp=None if name is None else KEY[name],
                category=category,
            )
        )

    for m in ("2024-12", "2025-01", "2025-02", "2025-03"):
        add(f"{m}-28" if m != "2025-02" else "2025-02-28", "2500.00", "acme")
        add(f"{m}-05", "-60.00", None, COMMUNITY)
        add(f"{m}-10", "-30.00", "gym")
    add("2024-12-03", "-12.99", "stream")
    add("2025-01-03", "-12.99", "stream")
    add("2025-03-03", "-13.99", "stream")
    for m, a in (("2024-12", "90"), ("2025-01", "120"), ("2025-02", "100"), ("2025-03", "80")):
        add(f"{m}-12", f"-{a}.00", "power")
    for m, total, n in (
        ("2024-12", 410, 6),
        ("2025-01", 400, 5),
        ("2025-02", 405, 6),
        ("2025-03", 415, 6),
    ):
        for i in range(n):
            part = D(total) - (n - 1) if i == 0 else D(1)
            add(f"{m}-{i + 1:02d}", f"-{part}.00", "market")
    add("2024-03-20", "-300.00", "insure")
    add("2025-03-20", "-315.00", "insure")
    add("2023-06-30", "1000.00", "bonus")
    add("2023-12-20", "1000.00", "bonus")
    add("2024-06-30", "1050.00", "bonus")
    add("2024-12-20", "1000.00", "bonus")
    return rows


def summary(p: RecurringProposal) -> tuple[Any, ...]:
    return (
        p.group[1],
        p.recurrence,
        sorted(p.months),
        str(p.expected),
        str(p.amount_min),
        str(p.amount_max),
        p.fixed,
        p.first_due.isoformat(),
    )


def test_recurring_example() -> None:
    rows = recurring_rows()
    gym = item(1, "expense", "30", "2025-01-10", cp=KEY["gym"])
    excluded = covered_groups(rows, [gym], {}, CATS, date(2025, 4, 10), 12)
    today, ref = date(2025, 4, 10), date(2025, 3, 1)
    found = detect_recurring(rows, ref, today, excluded=excluded)
    money = "2500.00"
    assert [summary(p) for p in found] == [
        (KEY["acme"], "monthly", [], money, money, money, True, "2025-04-28"),
        (KEY["bonus"], "months", [6, 12], "1000.00", "1000.00", "1050.00", False, "2025-06-20"),
        (KEY["insure"], "yearly", [], "307.50", "300.00", "315.00", False, "2026-03-20"),
        (str(COMMUNITY), "monthly", [], "60.00", "60.00", "60.00", True, "2025-05-05"),
        (KEY["stream"], "monthly", [], "12.99", "12.99", "13.99", False, "2025-05-03"),
    ]
    assert found[3].category_id == COMMUNITY
    assert detect_recurring(list(reversed(rows)), ref, today, excluded=excluded) == found
    dismissed = excluded | {(found[0].direction, found[0].group)}
    assert [p.group for p in detect_recurring(rows, ref, today, excluded=dismissed)] == [
        p.group for p in found[1:]
    ]
    community = item(2, "expense", "60", "2025-05-05", category=COMMUNITY)
    again = covered_groups(rows, [gym, community], {}, CATS, date(2025, 4, 10), 12)
    assert ("expense", ("category", str(COMMUNITY))) in again


@settings(max_examples=1000, deadline=None)
@given(
    data=st.lists(
        st.tuples(
            st.integers(0, 800),
            st.sampled_from([D("-10.00"), D("-10.50"), D("-40.00"), D("100.00")]),
            st.sampled_from([None, "acme", "gym"]),
        ),
        max_size=40,
    ),
    order=st.randoms(use_true_random=False),
)
def test_detection_does_not_depend_on_the_order(
    data: Sequence[tuple[int, D, str | None]], order: Any
) -> None:
    rows = [
        row(
            n,
            (date(2023, 4, 1) + timedelta(days=d)).isoformat(),
            str(a),
            cp=None if k is None else KEY[k],
        )
        for n, (d, a, k) in enumerate(data, 1)
    ]
    shuffled = list(rows)
    order.shuffle(shuffled)
    today, ref = date(2025, 4, 10), month_start(date(2025, 3, 1))
    a = detect_recurring(rows, ref, today, excluded=frozenset())
    assert detect_recurring(shuffled, ref, today, excluded=frozenset()) == a
    for p in a:
        assert p.first_due > today
        assert p.amount_min <= p.expected <= p.amount_max


# ---------------------------------------------------------------- 5.8.4


LINK_ITEMS = [
    item(1, "expense", "800.00", "2025-01-01", account=ACC_C),
    item(2, "expense", "100.00", "2025-01-15", low="80.00", high="130.00", variable=True),
    item(3, "income", "2000.00", "2025-01-28"),
]
LINK_ROWS = [
    row(1, "2025-03-02", "-800.00"),
    row(2, "2025-03-03", "-800.00", account=ACC_T),
    row(3, "2025-03-14", "-95.00"),
    row(4, "2025-03-17", "-110.00"),
    row(5, "2025-03-27", "2030.00"),
    row(6, "2025-02-27", "2015.00"),
]
RENT_03 = OccurrenceRef(1, date(2025, 3, 1))
POWER_03 = OccurrenceRef(2, date(2025, 3, 15))
PAY_03 = OccurrenceRef(3, date(2025, 3, 28))
PAY_02 = OccurrenceRef(3, date(2025, 2, 28))
LINK_OCCURRENCES = [RENT_03, POWER_03, PAY_03, PAY_02]


def test_link_example() -> None:
    result = find_planned_links(LINK_ITEMS, LINK_OCCURRENCES, LINK_ROWS, CATS)
    assert not result.truncated
    assert {(p.occurrence, p.movement_id) for p in result.proposals} == {(RENT_03, 1), (PAY_02, 6)}
    [ambiguous] = result.ambiguous
    assert ambiguous.occurrence == POWER_03
    assert [(c.movement_id, c.days) for c in ambiguous.candidates] == [(3, 1), (4, 2)]
    after = find_planned_links(
        LINK_ITEMS, LINK_OCCURRENCES, LINK_ROWS, CATS, dismissed={(POWER_03, 3)}
    )
    assert (POWER_03, 4) in {(p.occurrence, p.movement_id) for p in after.proposals}
    assert not after.ambiguous
    short = find_planned_links(LINK_ITEMS, LINK_OCCURRENCES, LINK_ROWS, CATS, pair_budget=1)
    assert short.truncated
    assert not short.proposals
    assert not short.ambiguous


def test_limits_are_the_ones_of_the_import_matching() -> None:
    assert MATCH_PAIR_BUDGET == matching.MATCH_PAIR_BUDGET
    assert AMBIGUOUS_SHOWN == matching.AMBIGUOUS_SHOWN


def test_deviation_example() -> None:
    today = date(2025, 4, 10)
    actual = {3: ("2000", "2000", "2050"), 1: ("800", "800", "800"), 2: ("90", "120", "0")}
    lines = [
        ActualLine(
            OccurrenceRef(ident, date(2025, m, 1)),
            "income" if ident == 3 else "expense",
            D({3: 2000, 1: 800, 2: 100}[ident]),
            D(values[m - 1]),
            "linked",
        )
        for ident, values in actual.items()
        for m in (1, 2, 3)
    ]
    error = forecast_error(lines, today)
    assert error is not None
    assert round(error * 100, 2) == D("2.07")
    assert forecast_error([x for x in lines if x.occurrence.due.month < 3], today) is None
    assert occurrence_status(date(2025, 4, 1), today, False) == "overdue"
    assert occurrence_status(date(2025, 4, 3), today, False) == "pending"


@settings(max_examples=1000, deadline=None)
@given(
    days=st.lists(
        st.tuples(
            st.integers(0, 60),
            st.sampled_from(
                [
                    "-800.00",
                    "-808.00",
                    "-808.01",
                    "-95.00",
                    "-79.99",
                    "-130.00",
                    "-130.01",
                    "800.00",
                    "2000.00",
                    "2020.00",
                    "2020.01",
                    "-2000.00",
                ]
            ),
        ),
        max_size=30,
    )
)
def test_links_are_unique_on_both_sides(days: list[tuple[int, str]]) -> None:
    rows = [
        row(n, (date(2025, 2, 1) + timedelta(days=d)).isoformat(), a)
        for n, (d, a) in enumerate(days, 1)
    ]
    occurrences = [
        OccurrenceRef(p.id, d)
        for p in LINK_ITEMS
        for d in planned_occurrences(p, date(2025, 2, 1), date(2025, 3, 31))
    ]
    result = find_planned_links(LINK_ITEMS, occurrences, rows, CATS)
    movements = [p.movement_id for p in result.proposals]
    assert len(movements) == len(set(movements))
    assert len({p.occurrence for p in result.proposals}) == len(movements)
    by_item = {p.id: p for p in LINK_ITEMS}
    by_movement = {r.movement_id: r for r in rows}
    for p in result.proposals:
        planned, found = by_item[p.occurrence.item_id], by_movement[p.movement_id]
        assert abs((found.on - p.occurrence.due).days) == p.days <= 7
        assert (found.amount > 0) == (planned.direction == "income")
        assert planned.account_id is None or found.account_id == planned.account_id
        amount = abs(found.amount)
        if planned.amount_min is not None and planned.amount_max is not None:
            assert planned.amount_min <= amount <= planned.amount_max
        else:
            assert abs(amount - planned.amount) <= planned.amount * D("0.01")
