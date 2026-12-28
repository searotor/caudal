"""Falls of an index of returns (SPEC 16.4.3, report 6). Hand-calculated, invented data."""

from __future__ import annotations

from datetime import date, timedelta

from hypothesis import given
from hypothesis import strategies as st

from app.core.calc.drawdown import Fall, levels, twr_index, worst_fall
from app.core.calc.model import DailyPoint
from app.core.calc.returns import twr
from tests.calc.helpers import D, d

DAY = d("2025-01-01")


def _index(*values: str) -> list[tuple[date, object]]:
    return [(DAY + timedelta(days=k), D(v)) for k, v in enumerate(values)]


def _points(*rows: tuple[str, str, str]) -> list[DailyPoint]:
    """value, in and out (negative) of each day."""
    return [
        DailyPoint(DAY + timedelta(days=k), D(v), D(i), D(o), D(0), 0)
        for k, (v, i, o) in enumerate(rows)
    ]


def test_the_worst_fall_goes_from_the_highest_to_the_lowest_and_back() -> None:
    """1.20 -> 0.90 is a quarter; 1.30 -> 1.17, a tenth."""
    found = worst_fall(_index("1", "1.2", "1.0", "0.9", "1.1", "1.2", "1.3", "1.17"))
    assert found == Fall(D("-25"), d("2025-01-02"), d("2025-01-04"), d("2025-01-06"))


def test_how_far_below_the_highest_each_day_is() -> None:
    found = levels(_index("1", "1.25", "1", "1.25", "1.0"))
    assert [x.fall for x in found] == [0, 0, -20, 0, -20]
    assert found[-1].peak_on == d("2025-01-02")
    assert levels([]) == []


def test_a_fall_that_has_not_been_recovered_has_no_end() -> None:
    found = worst_fall(_index("1", "0.8", "0.9"))
    assert found == Fall(D("-20"), d("2025-01-01"), d("2025-01-02"), None)


def test_an_index_that_never_fell_has_none() -> None:
    assert worst_fall(_index("1", "1", "1.1")) is None
    assert worst_fall([]) is None


def test_money_put_in_does_not_hide_a_fall() -> None:
    """1000 fall to 900 while 500 more come in: the value goes up to 1400, the index to
    1400 / 1500. Back at 1500, the index is at 1 again whatever the rounding of the division."""
    points = _points(("1000", "0", "0"), ("1400", "500", "0"), ("1500", "0", "0"))
    index = twr_index(points, D(1000))
    assert index[0] == (d("2024-12-31"), 1)
    assert [on for on, _ in index[1:]] == [p.on for p in points]
    found = worst_fall(index)
    assert found is not None
    assert round(found.pct, 6) == D("-6.666667")
    assert (found.peak_on, found.trough_on) == (d("2024-12-31"), d("2025-01-02"))
    assert found.recovered_on == d("2025-01-03")


amount_st = st.decimals(min_value=0, max_value=1000, places=2)


@given(st.lists(st.tuples(amount_st, amount_st), max_size=12), amount_st)
def test_the_index_ends_where_the_engine_says(
    rows: list[tuple[object, object]], before: object
) -> None:
    points = _points(*((str(v), str(i), "0") for v, i in rows))
    index = twr_index(points, D(str(before)))
    deepest = min((x.fall for x in levels(index)), default=D(0))
    worst = worst_fall(index)
    assert deepest == (D(0) if worst is None else worst.pct)
    assert abs(index[-1][1] - 1 - twr(points, D(str(before)))) < D("1e-15") if points else not index
