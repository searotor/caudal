"""The methods of the design of the budget over the invented households of `demo/`: what each one
would have said of a month with what came before it, against what was spent."""

from __future__ import annotations

import importlib.util
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path
from statistics import median
from typing import Any

from app.core.calc.budget import EstimateInput, SpecialAnswer, estimate
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.model import CategoryInfo, CountedRow

ROOT = Path(__file__).resolve().parents[2]
ZERO = Decimal(0)
YEARLY = ("expense.insurance", "expense.taxes", "expense.leisure.subscriptions")
YEARLY_CATEGORIES = (*YEARLY, "expense.housing.community_fees")


@cache
def households() -> Any:
    spec = importlib.util.spec_from_file_location("households", ROOT / "demo" / "households.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["households"] = module
    spec.loader.exec_module(module)
    return module


@dataclass(frozen=True)
class Book:
    """A household as the calculation reads it."""

    data: EstimateInput
    kinds: Mapping[int, str]  # movement -> what it really is
    codes: Mapping[int, str]

    def top(self, category: int | None) -> int | None:
        info = None if category is None else self.data.categories[category]
        return category if info is None or info.parent_id is None else info.parent_id


def book(home: Any, *, kinds: Iterable[str] | None = None) -> Book:
    """All its movements, or only those of some kinds."""
    ids: dict[str, int] = {}
    for m in home.movements:
        top = ".".join(m.category.split(".")[:2])
        for code in (top, m.category):
            ids.setdefault(code, len(ids) + 1)
    categories = {
        i: CategoryInfo(
            i,
            ids[".".join(c.split(".")[:2])] if c.count(".") > 1 else None,
            "income" if c.startswith("income") else "expense",
        )
        for c, i in ids.items()
    }
    rows, real = [], {}
    for n, m in enumerate(home.movements, start=1):
        real[n] = m.kind
        if kinds is not None and m.kind not in kinds:
            continue
        side = categories[ids[m.category]].kind
        rows.append(
            CountedRow(
                n, m.trade_date, m.account, "EUR", m.amount, m.amount, ids[m.category],
                "income" if side == "income" else "expense", abs(m.amount), m.counterparty,
                None, text_key=m.counterparty,
            )
        )  # fmt: skip
    data = EstimateInput(
        today=home.as_of,
        rows=rows,
        first_month=min((r.on for r in rows), default=None),
        categories=categories,
        yearly_categories=frozenset(ids[c] for c in YEARLY_CATEGORIES if c in ids),
        data_until={a.id: a.last_date for a in home.accounts},
    )
    return Book(data, real, {i: c for c, i in ids.items()})


Totals = dict[tuple[int | None, date], Decimal]
Method = Callable[[Sequence[Decimal]], Decimal | None]  # the months before, oldest first

SIMPLE: dict[str, Method] = {
    "previous month": lambda x: x[-1],
    "same month a year before": lambda x: x[-12] if len(x) >= 12 else None,
    "median of 12 months": lambda x: Decimal(median(x[-12:])),
    "mean of 12 months": lambda x: sum(x[-12:], ZERO) / len(x[-12:]),
}
CHOSEN = "mean without the extraordinary, and a contingency"
ANSWERED = "the same, once the user answers the questions"


@dataclass
class Score:
    error: Decimal = ZERO  # by category, against the spending that is not extraordinary
    ordinary: Decimal = ZERO
    said: Decimal = ZERO  # the total, against everything
    spent: Decimal = ZERO

    @property
    def by_category(self) -> Decimal:
        return 100 * self.error / self.ordinary

    @property
    def total(self) -> Decimal:
        return 100 * (self.said - self.spent) / self.spent


def compare(
    homes: Sequence[Any], *, kinds: Iterable[str] | None, months: int = 12
) -> dict[str, Score]:
    """Every method over the same months: the last `months` of each household that have at least
    three before them and, to compare it too, a year before only for the method that needs it."""
    kinds = None if kinds is None else set(kinds)
    scores: dict[str, Score] = defaultdict(Score)
    for home in homes:
        b = book(home, kinds=kinds)
        rows = [r for r in b.data.rows if r.side == "expense"]
        first = month_start(home.movements[0].trade_date)
        totals: Totals = defaultdict(lambda: ZERO)
        ordinary: Totals = defaultdict(lambda: ZERO)
        for r in rows:
            key = (b.top(r.category_id), month_start(r.on))
            totals[key] += r.value
            if b.kinds[r.movement_id] != "extraordinary":
                ordinary[key] += r.value
        lines = sorted({c for c, _ in totals}, key=str)
        for k in range(min(months, home.months - 3)):
            month = add_months(month_start(home.as_of), -k)
            before = [
                add_months(first, i)
                for i in range((month.year - first.year) * 12 + month.month - first.month)
            ]
            said: dict[str, dict[int | None, Decimal] | None] = {}
            for name, method in SIMPLE.items():
                found = {c: method([totals[(c, m)] for m in before]) for c in lines}
                said[name] = (
                    None if None in found.values() else {c: v or ZERO for c, v in found.items()}
                )
            data = replace(
                b.data, today=min(month_end(month), home.as_of), first_month=first, months=1
            )
            plan = estimate(data)
            answers = [
                SpecialAnswer(
                    x.category_id if x.group_key is None else None,
                    x.group_key,
                    x.direction,
                    x.month_of_year,
                    x.amount,
                    # what is really special is the trips of some months
                    x.month_of_year in home.special_months
                    and b.codes[x.category_id or 0].startswith("expense.leisure"),
                    month,
                )
                for x in plan.possible
            ]
            plans = {CHOSEN: plan, ANSWERED: estimate(replace(data, specials=answers))}
            for name, found_plan in plans.items():
                said[name] = {
                    None: found_plan.contingency,
                    **{
                        x.category_id: x.total for x in found_plan.lines if x.direction == "expense"
                    },
                }
            for name, values in said.items():
                if values is None:
                    continue
                score = scores[name]
                score.error += sum(
                    (abs(values.get(c, ZERO) - ordinary[(c, month)]) for c in lines), ZERO
                )
                score.ordinary += sum((ordinary[(c, month)] for c in lines), ZERO)
                score.said += sum(values.values(), ZERO)
                score.spent += sum((totals[(c, month)] for c in lines), ZERO)
    return dict(scores)


def table(scores: Mapping[str, Score]) -> str:
    return "\n".join(f"{n:52} {s.by_category:6.1f} % {s.total:+6.1f} %" for n, s in scores.items())


def main() -> None:
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    sample = households().sample(size, 42)
    for title, kinds in (
        ("Only what is not a receipt", ("purchase", "special", "extraordinary")),
        ("Everything, also the receipts", None),
    ):
        sys.stdout.write(f"{title}\n{table(compare(sample, kinds=kinds))}\n")


if __name__ == "__main__":
    main()
