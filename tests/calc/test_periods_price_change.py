"""Period starts and price changes (SPEC 8.4), with the hand-calculated examples (invented data).

Today is 2026-06-22. Prices: 2025-06-20 8.00; 2025-12-19 9.00; 2025-12-31 10.00; 2026-05-22 11.50;
2026-06-22 12.00. References: 1m 2026-05-22, 6m 2025-12-21 (last price 2025-12-19), ytd 2025-12-31,
1y 2025-06-22 (last price 2025-06-20).
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

import pytest

from app.core.calc import MappingPriceSeries
from app.core.calc.numeric import ONE
from app.core.calc.periods import period_start
from app.core.calc.price_change import PriceChange, price_changes

TODAY = date(2026, 6, 22)
D = Decimal
BASE = [
    (date(2025, 6, 20), D("8.00")),
    (date(2025, 12, 19), D("9.00")),
    (date(2025, 12, 31), D("10.00")),
    (date(2026, 5, 22), D("11.50")),
    (date(2026, 6, 22), D("12.00")),
]
HALVED = [*BASE[:3], (date(2026, 5, 22), D("5.75")), (date(2026, 6, 22), D("6.00"))]


def pct(change: Decimal | None) -> Decimal | None:
    assert change is not None
    return (change * 100).quantize(D("0.01"), rounding=ROUND_HALF_EVEN)


def by_period(rows: list[PriceChange]) -> dict[str, PriceChange]:
    return {r.period: r for r in rows}


def run(
    prices: list[tuple[date, Decimal]],
    splits: list[tuple[date, int, int]] | None = None,
    today: date = TODAY,
) -> dict[str, PriceChange]:
    series = MappingPriceSeries({7: prices})
    return by_period(price_changes(series, splits or [], 7, today))


def test_period_starts() -> None:
    t = date(2026, 6, 22)
    assert period_start("1m", t) == date(2026, 5, 23)
    assert period_start("6m", t) == date(2025, 12, 22)
    assert period_start("ytd", t) == date(2026, 1, 1)
    assert period_start("1y", t) == date(2025, 6, 23)
    assert period_start("5y", t) == date(2021, 6, 23)
    assert period_start("all", t, first_activity=date(2020, 2, 3)) == date(2020, 2, 3)
    assert period_start("all", t) == t


def test_hand_example() -> None:
    r = run(BASE)
    assert [r[p].reference_on for p in ("1m", "6m", "ytd", "1y")] == [
        date(2026, 5, 22),
        date(2025, 12, 19),
        date(2025, 12, 31),
        date(2025, 6, 20),
    ]
    assert pct(r["1m"].change) == D("4.35")
    assert pct(r["6m"].change) == D("33.33")
    assert pct(r["ytd"].change) == D("20.00")
    assert pct(r["1y"].change) == D("50.00")
    assert all(x.split_factor == ONE and x.reason is None and not x.stale_end for x in r.values())
    assert r["1m"].end_on == TODAY
    assert r["1m"].end_price == D("12.00")
    assert r["ytd"].reference_price == D("10.00")


def test_split_gives_the_same_figures() -> None:
    r = run(HALVED, [(date(2026, 3, 2), 1, 2)])
    assert r["1m"].split_factor == ONE
    assert pct(r["1m"].change) == D("4.35")
    assert r["6m"].split_factor == D("0.5")
    assert pct(r["6m"].change) == D("33.33")
    assert pct(r["ytd"].change) == D("20.00")
    assert pct(r["1y"].change) == D("50.00")
    assert r["1y"].split_factor == D("0.5")


def test_reverse_split_and_thirds_are_exact() -> None:
    # 3:1 reverse split: price triples; 10.00 -> 30.00 is 0 % change, exactly.
    r = run(
        [(date(2026, 1, 5), D("10.00")), (date(2026, 6, 22), D("30.00"))],
        [(date(2026, 3, 2), 3, 1)],
        date(2026, 6, 22),
    )
    assert r["ytd"].change is None
    assert r["ytd"].reason == "no_reference"
    r = run(
        [(date(2025, 12, 31), D("10.00")), (date(2026, 6, 22), D("30.00"))],
        [(date(2026, 3, 2), 3, 1)],
    )
    assert r["ytd"].change == D(0)
    # 1:3 split: factor 1/3 is not representable, the change still comes out exact.
    r = run(
        [(date(2025, 12, 31), D("9.00")), (date(2026, 6, 22), D("3.00"))],
        [(date(2026, 3, 2), 1, 3)],
    )
    assert r["ytd"].change == D(0)


def test_reference_too_old() -> None:
    prices = [(date(2025, 6, 10), D("8.00")), *BASE[1:]]
    r = run(prices)
    assert r["1y"].reason == "reference_too_old"
    assert r["1y"].change is None
    assert r["1y"].reference_on == date(2025, 6, 10)
    assert pct(r["ytd"].change) == D("20.00")
    # Exactly 7 days is still accepted.
    r = run([(date(2025, 6, 15), D("8.00")), *BASE[1:]])
    assert r["1y"].reason is None
    assert pct(r["1y"].change) == D("50.00")


def test_no_reference_and_no_price() -> None:
    r = run(BASE[4:])
    assert all(x.reason == "no_reference" and x.change is None for x in r.values())
    assert r["1m"].end_price == D("12.00")
    r = run([])
    assert all(x.reason == "no_price" and x.end_on is None and x.change is None for x in r.values())
    # Prices only in the future count as no price.
    r = run([(date(2026, 7, 1), D("1"))])
    assert r["1m"].reason == "no_price"


def test_stale_end() -> None:
    r = run(BASE[:-1])  # last price 2026-05-22, a month old
    assert r["1m"].stale_end
    assert r["1m"].change == D(0)
    assert not run(BASE)["1m"].stale_end
    # 5 business days is not stale, 6 is: Monday 2026-06-15 -> Monday 2026-06-22 is 5.
    prices = [*BASE[:-1], (date(2026, 6, 15), D("12.00"))]
    assert not run(prices)["1m"].stale_end
    prices = [*BASE[:-1], (date(2026, 6, 14), D("12.00"))]
    assert run(prices)["1m"].stale_end


@pytest.mark.parametrize("p", ["1m", "6m", "ytd", "1y"])
def test_values_are_decimal(p: str) -> None:
    r = run(BASE)[p]
    assert isinstance(r.change, Decimal)
    assert isinstance(r.split_factor, Decimal)


def test_split_conflict_blocks_only_the_periods_that_contain_it() -> None:
    series = MappingPriceSeries({7: HALVED})
    rows = by_period(price_changes(series, [], 7, TODAY, split_conflicts=[date(2026, 3, 2)]))
    assert rows["1m"].reason is None
    assert pct(rows["1m"].change) == D("4.35")
    for p in ("6m", "ytd", "1y"):
        assert rows[p].change is None
        assert rows[p].reason == "split_conflict"
        assert rows[p].reference_price is not None
        assert rows[p].end_price == D("6.00")
