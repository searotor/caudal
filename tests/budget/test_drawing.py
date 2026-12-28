"""Where each thing of the drawings goes (SPEC 16.3.14), by hand and with any figures."""

from __future__ import annotations

from decimal import Decimal as D
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.budget.drawing import bar, flow, glass, history, savings, shown

MONEY = st.decimals("0", "99999", places=2)
SIGNED = st.decimals("-99999", "99999", places=2)


def line(spent: str, budget: str, normal: str = "0") -> dict[str, Any]:
    return {"spent": spent, "budget": budget, "normal": normal}


@pytest.mark.parametrize(
    ("figures", "level", "air", "mark", "excess"),
    [
        (line("100", "400", "240"), "25", "75", "40", None),
        (line("100", "400", "100"), "25", "75", None, None),  # the mark would cross the text
        (line("400", "400", "400"), "100", "0", "2", None),
        (line("440", "400", "400"), "100", "0", "2", "0.2"),
        (line("900", "400", "400"), "100", "0", "2", "1"),  # the spill does not grow for ever
        (line("-20", "400", "0"), "0", "100", None, None),  # a refund
        (line("30", "0"), "0", "100", None, None),
    ],
)
def test_a_glass(
    figures: dict[str, Any], level: str, air: str, mark: str | None, excess: str | None
) -> None:
    found = glass(figures, current=True)
    assert (found["level"], found["air"], found["mark"], found["excess"]) == (
        level, air, mark, excess,
    )  # fmt: skip
    assert glass(figures, current=False)["mark"] is None  # only the month that is running


@pytest.mark.parametrize(
    ("spent", "budget", "closing", "state", "expected"),
    [
        ("143", "101.5", "150", "over", ("over", "41")),  # 143 of 102
        ("102.3", "102", "120", "over", ("ok", "0")),  # 102 of 102
        ("10", "99.6", "105.4", "fast", ("fast", "5")),
        ("1", "2.2", "2.4", "fast", ("ok", "1")),
        ("30.4", "50.5", "50", "ok", ("ok", "21")),
        ("30.5", "0", "30.5", "free", ("free", "31")),
    ],
)
def test_the_difference_is_that_of_the_amounts_on_the_screen(
    spent: str, budget: str, closing: str, state: str, expected: tuple[str, str]
) -> None:
    found = shown({"spent": spent, "budget": budget, "closing": closing, "state": state})
    assert (found["state"], found["gap"]) == expected


def test_a_month_that_spends_more_than_it_earns() -> None:
    """2000 in and 2500 out, 500 spent: the income ends at 80 % and the rest is from before."""
    assert flow(D(2000), D(500), D(2500)) == {
        "spent": "20", "rest": "60", "rest_at": "20", "last": "20", "last_at": "80",
        "negative": True, "limit": "80",
    }  # fmt: skip
    assert flow(D(2000), D(500), D(1500))["limit"] is None
    assert flow(D(0), D(0), D(0))["last"] == "0"


def test_the_months_of_savings_hang_below_the_line_when_they_are_negative() -> None:
    """300 and -100: the 84 px are shared, 63 over the line and 21 under it."""
    found = savings([{"saving": "300"}, {"saving": "-100"}, {"saving": "0"}])
    assert (found["zero"], found["height"]) == ("80", 118)
    assert [(b["y"], b["height"], b["below"]) for b in found["bars"]] == [
        ("17", "63", False), ("80", "21", True), ("77", "3", False),
    ]  # fmt: skip
    assert savings([])["bars"] == []
    assert savings([{"saving": "10"}])["zero"] is None


def test_the_scale_of_the_history_does_not_depend_on_the_amount_shown() -> None:
    data = {"history": [{"value": "50"}, {"value": "100"}], "slider_max": "200", "past": False,
            "line": {"budget": "9999"}}  # fmt: skip
    assert history(data) == {"height": 84, "top": "200", "bars": ["21", "42"]}
    assert history({**data, "past": True})["top"] == "9999"


@settings(max_examples=200, deadline=None)
@given(SIGNED, MONEY, SIGNED, MONEY, st.lists(SIGNED, max_size=13))
def test_nothing_is_drawn_outside(
    spent: D, budget: D, normal: D, pending: D, saved: list[D]
) -> None:
    drawn = glass(line(str(spent), str(budget), str(normal)), current=True)
    shares = [D(drawn["level"]), D(drawn["air"]), D(drawn["mark"] or 0)]
    assert abs(shares[0] + shares[1] - 100) <= D("0.01")
    month = flow(budget, spent, pending)
    parts = [D(month[k]) for k in ("spent", "rest", "last")]
    assert sum(parts) <= D("100.02")
    two = bar(spent, pending, budget)
    assert D(two["spent"]) <= D(two["pending"]) or spent <= 0
    chart = savings([{"saving": str(x)} for x in saved])
    for x in chart["bars"]:
        assert D(x["y"]) >= 0
        assert D(x["y"]) + D(x["height"]) <= chart["height"]
    assert all(0 <= x <= 100 for x in (*shares, *parts, D(two["spent"]), D(two["pending"])))
