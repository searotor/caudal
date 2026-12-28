"""Where each thing goes in the drawings of the budget (SPEC 16.3.14): percentages of a glass, of
a bar or of the history. Only figures already computed by `BudgetService` come in, and nothing
that is read as an amount comes out. The content policy allows no style in the markup, so the
templates write these numbers as attributes of an SVG."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final

HUNDRED: Final = Decimal(100)
MARK_FROM: Final = 42  # a lower mark would cross the name and the amount of the glass
SAVINGS_AREA: Final = 84  # px, from the best month to the worst one
SAVINGS_TOP: Final = 17  # px, for the figure over the highest bar
SAVINGS_BELOW: Final = 17  # px, for the one under the lowest
SMALLEST_BAR: Final = 3  # px: a month near zero is seen too
HISTORY_AREA: Final = 84
HISTORY_ROOM: Final = Decimal("1.15")  # over the highest month


def _share(part: Decimal, whole: Decimal) -> str:
    """``part`` of ``whole`` as a percentage from 0 to 100, with two decimals."""
    if whole <= 0 or part <= 0:
        return "0"
    return _plain(min(HUNDRED, part / whole * HUNDRED))


def _plain(value: Decimal) -> str:
    text = format(value.quantize(Decimal("0.01"), ROUND_HALF_UP), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def whole(value: Any) -> Decimal:
    """An amount as the page writes it, without cents."""
    return Decimal(value).quantize(Decimal(1), ROUND_HALF_UP)


def less(value: Any) -> str:
    """A tenth less, in steps of 5: an amount to try."""
    return format((Decimal(value) * 9 / 50).quantize(Decimal(1), ROUND_HALF_UP) * 5, "f")


def shown(line: Mapping[str, Any]) -> dict[str, Any]:
    """The line with the difference between the amounts that are read: 143 of 102 is 41 over, not
    the 42 of the exact figures. A difference that is not seen is not told."""
    spent, budget, closing = (whole(line[k]) for k in ("spent", "budget", "closing"))
    state = line["state"]
    if state == "over" and spent <= budget:
        state = "ok"
    if state == "fast" and closing <= budget:
        state = "ok"
    gap = {"over": spent - budget, "fast": closing - budget, "free": spent}.get(
        state, max(Decimal(0), budget - spent)
    )
    return {**line, "state": state, "gap": format(gap, "f")}


def glass(line: Mapping[str, Any], *, current: bool) -> dict[str, Any]:
    """How full a glass is, and the mark of what is usual by now."""
    spent, budget, normal = (Decimal(line[k]) for k in ("spent", "budget", "normal"))
    if budget <= 0:  # without an amount there is nothing to fill
        return {"level": "0", "air": "100", "wave": False, "mark": None, "excess": None}
    full = spent > 0 and spent >= budget
    mark = _share(normal, budget)
    return {
        "level": "100" if full else _share(spent, budget),
        "air": "0" if full else _plain(HUNDRED - Decimal(_share(spent, budget))),
        "wave": not full and spent > 0,
        "mark": _plain(HUNDRED - min(Decimal(98), Decimal(mark)))
        if current and Decimal(mark) >= MARK_FROM
        else None,
        # the spill grows with what is spent beyond the amount and stops at half as much again
        "excess": _plain(min(Decimal(1), (spent / budget - 1) * 2))
        if whole(spent) > whole(budget)
        else None,
    }


def bar(spent: Decimal, pending: Decimal, budget: Decimal) -> dict[str, str]:
    """What is spent and, after it, what is still to come."""
    whole = max(spent, budget)
    return {"spent": _share(spent, whole), "pending": _share(spent + pending, whole)}


def flow(income: Decimal, spent: Decimal, expense: Decimal) -> dict[str, Any]:
    """The bar of the month: spent, still to spend and saved. What goes beyond the income is out
    of what was already saved."""
    whole = max(income, expense)
    done = min(max(spent, Decimal(0)), max(income, Decimal(0)))
    rest = max(Decimal(0), min(expense, income) - done)
    a, b = Decimal(_share(done, whole)), Decimal(_share(rest, whole))
    last = max(Decimal(0), HUNDRED - a - b)
    return {
        "spent": _plain(a),
        "rest": _plain(b),
        "rest_at": _plain(a),
        "last": _plain(last) if whole > 0 else "0",
        "last_at": _plain(a + b),
        "negative": expense > income,
        "limit": _share(income, whole) if expense > income else None,
    }


def savings(points: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One bar a month; those in which more was spent than earned hang below the line."""
    values = [Decimal(x["saving"]) for x in points]
    high, low = max([Decimal(0), *values]), max([Decimal(0), *(-v for v in values)])
    span = high + low
    zero = SAVINGS_TOP + (high / span * SAVINGS_AREA if span else Decimal(SAVINGS_AREA))
    bars = []
    for value in values:
        size = max(Decimal(SMALLEST_BAR), abs(value) / span * SAVINGS_AREA if span else Decimal(0))
        below = value < 0
        bars.append(
            {
                "y": _plain(zero if below else zero - size),
                "height": _plain(size),
                "text": _plain(zero + size + 13 if below else zero - size - 5),
                "below": below,
            }
        )
    return {
        "height": SAVINGS_TOP + SAVINGS_AREA + (SAVINGS_BELOW if low else 0),
        "zero": _plain(zero) if low else None,
        "bars": bars,
    }


def history(data: Mapping[str, Any]) -> dict[str, Any]:
    """The last months of a category with a scale that does not move with the slider."""
    values = [Decimal(x["value"]) for x in data["history"]]
    top = max([Decimal(data["slider_max"]), *(v * HISTORY_ROOM for v in values), Decimal(1)])
    if data["past"]:
        top = max(top, Decimal(data["line"]["budget"]))
    return {
        "height": HISTORY_AREA,
        "top": _plain(top),
        "bars": [_plain(v / top * HISTORY_AREA) for v in values],
    }


def month(data: Mapping[str, Any]) -> dict[str, Any]:
    """All the drawings of the page of a month, with its lines in the order they are shown."""
    current = bool(data["current"])
    lines = [shown(x) for x in data["lines"]]
    daily = [x for x in lines if not x["fixed"]]
    fixed = [x for x in lines if x["fixed"]]
    tiles = [*daily, *map(shown, data["one_offs"])]
    reserve = shown(data["contingency"])
    if Decimal(reserve["budget"]) or Decimal(reserve["spent"]):
        tiles.append(reserve)

    def order(x: Mapping[str, Any]) -> tuple[int, Decimal]:
        if x["state"] in ("over", "fast"):
            return 0, -(Decimal(x["closing"]) - Decimal(x["budget"]))
        return (1 if x["kind"] == "one_off" or x["more"] else 2), Decimal(0)

    def coming(x: Mapping[str, Any]) -> Decimal:
        return Decimal(x["pending"]["amount"]) if x["pending"] and current else Decimal(0)

    def total(lines: Sequence[Mapping[str, Any]], name: str) -> Decimal:
        return sum((Decimal(x[name]) for x in lines), Decimal(0))

    result = data["result"]
    income, spent, saving = (whole(result[k]) for k in ("income", "spent", "saving"))
    due = sum((coming(x) for x in fixed), Decimal(0))
    return {
        "tiles": [{**x, "glass": glass(x, current=current)} for x in sorted(tiles, key=order)],
        "fixed": [
            {**x, "bar": bar(Decimal(x["spent"]), coming(x), Decimal(x["budget"]))} for x in fixed
        ],
        "fixed_total": {
            "spent": format(total(fixed, "spent"), "f"),
            "budget": format(total(fixed, "budget"), "f"),
            "bar": bar(total(fixed, "spent"), due, total(fixed, "budget")),
            "off": sum(x["state"] in ("over", "fast") for x in fixed),
        },
        "flow": flow(*(Decimal(result[k]) for k in ("income", "spent", "expense"))),
        # as they are read: the three parts of the bar add up to the income
        "left": format(max(Decimal(0), income - spent - saving), "f"),
        "gap": format(saving - whole(result["plan"]), "f"),
        "savings": savings(data["chart"]),
        "more": format(
            sum((Decimal(x["more"]["amount"]) for x in data["lines"] if x["more"]), Decimal(0)),
            "f",
        ),
        "why": [x["category_id"] for x in data["lines"] if x["more"]],
        "off": [
            x["category_id"]
            for x in sorted(daily, key=order)
            if x["state"] in ("over", "fast") and x["category_id"] is not None
        ][:2],
    }


__all__ = ["bar", "flow", "glass", "history", "month", "savings", "shown", "whole"]
