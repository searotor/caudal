"""What 1.1.1 converts of a budget kept with 1.1.0 (SPEC 16.3.14): the totals are the same to the
cent, and the monthly bills whose text changes stop being questions. Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest
from sqlalchemy import select

from app.budget import upgrade
from app.budget.estimates import BudgetEstimates
from app.budget.service import BudgetService
from app.budget.upgrade import upgrade_budget
from app.cashflow.categories import Categories
from app.cashflow.keys import cp_key, text_key, text_key_before
from app.core.calc.budget import Estimate
from app.core.calc.cashflow import add_months
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from tests.budget.test_estimates import SECRET, TODAY, World, world  # noqa: F401 - fixture

JUNE = date(2025, 6, 1)
EXPENSE = m.PlannedDirection.EXPENSE


def before(world: World) -> Estimate:  # noqa: F811
    """The estimate with the keys of 1.1.0."""
    return BudgetEstimates(
        world.factory, secret=SECRET, today=lambda: TODAY, text_key_of=text_key_before
    ).estimate(SYSTEM_ACTOR)


def totals(world: World, found: Estimate, figure: str) -> dict[Any, D]:  # noqa: F811
    """The whole of each month of what was accepted: `total` in 1.1.0, which put the bills on top,
    and `budget` now, which has them inside."""
    accepted = {
        (x.category_id, x.direction.value)
        for x in stored(world, m.BudgetLine)
        if x.kind is not m.BudgetLineKind.CONTINGENCY
    }
    return {
        (x.category_id, x.direction, x.month): getattr(x, figure).quantize(D("0.01"))
        for x in found.lines
        if (x.category_id, x.direction) in accepted
    }


def usual(
    world: World,  # noqa: F811
    category: str | None,
    amount: str,
    since: date = JUNE,
    *,
    kind: m.BudgetLineKind = m.BudgetLineKind.USUAL,
) -> None:
    ident = None if category is None else world.categories[category]
    side = m.PlannedDirection.INCOME if (category or "").startswith("income") else EXPENSE
    world.store(
        m.BudgetLine(
            category_id=ident, direction=side, kind=kind, amount=D(amount),
            origin=m.BudgetOrigin.EDITED, valid_from=since,
        )
    )  # fmt: skip


def stored(world: World, model: Any) -> list[Any]:  # noqa: F811
    with world.factory() as session:
        return list(session.scalars(select(model)))


def bill(month: date, company: str = "Aguas Inventadas") -> str:
    """Each month another number, with other letters; the mandate does not change."""
    letters = "".join(chr(ord("A") + (month.month * 7 + k * 5 + month.year) % 26) for k in range(4))
    return f"Recibo {company} Nº Recibo 0012 {month.month:04} {letters} Ref. Mandato ZX000999"


def changing_bills(world: World, company: str = "Aguas Inventadas", amount: int = 60) -> list[str]:  # noqa: F811
    texts = []
    for k in range(7):
        month = add_months(date(2024, 11, 1), k)
        texts.append(bill(month, company))
        world.add(
            month.replace(day=5), f"-{amount + k}", "expense.insurance", None, description=texts[-1]
        )
    return texts


def test_nothing_to_convert(world: World) -> None:  # noqa: F811
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY) is True
    assert not stored(world, m.BudgetLine)
    assert not stored(world, m.BudgetMonth)
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY) is False


def test_the_amounts_become_totals_and_no_total_changes(world: World) -> None:  # noqa: F811
    """A rent of 800 with 25.55 more, food below the usual, a step in September and a yearly
    insurance in its month."""
    for on in ("2023-10-20", "2024-10-20"):
        world.add(on, "-333.33", "expense.insurance", "Demo Insurer")
    usual(world, "expense.food", "250.01")
    usual(world, "expense.housing", "25.55")
    usual(world, "expense.housing", "40", date(2025, 9, 1))
    usual(world, "expense.insurance", "10")
    usual(world, "income.salary", "0")
    usual(world, None, "35", kind=m.BudgetLineKind.CONTINGENCY)
    was = totals(world, before(world), "total")
    assert was
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY)
    found = world.estimates.estimate(SYSTEM_ACTOR)
    assert totals(world, found, "budget") == was
    rows = {
        (x.category_id, x.valid_from): x.amount
        for x in stored(world, m.BudgetLine)
        if x.kind is m.BudgetLineKind.TOTAL
    }
    home, food = world.categories["expense.housing"], world.categories["expense.food"]
    assert rows[(home, JUNE)] == D("825.55")
    assert rows[(home, date(2025, 9, 1))] == 840
    assert rows[(food, JUNE)] == D("250.01")
    kinds = {x.kind for x in stored(world, m.BudgetLine)}
    assert kinds == {m.BudgetLineKind.TOTAL, m.BudgetLineKind.CONTINGENCY}
    [october] = [
        x
        for x in found.lines
        if (x.category_id, x.month) == (world.categories["expense.insurance"], date(2025, 10, 1))
    ]
    assert (october.normal, october.total) == (10, D("343.33"))


def test_the_months_that_ended_keep_the_plan_they_had(world: World) -> None:  # noqa: F811
    usual(world, "expense.food", "250", date(2025, 4, 1))
    upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert {x.month for x in stored(world, m.BudgetMonth)} == {date(2025, 4, 1), date(2025, 5, 1)}
    budget = BudgetService(
        world.factory, secret=SECRET, estimates=world.estimates,
        categories=Categories(world.factory), today=lambda: TODAY,
    )  # fmt: skip
    [food] = [
        x
        for x in budget.month(SYSTEM_ACTOR, date(2025, 4, 1))["lines"]
        if x["category_id"] == world.categories["expense.food"]
    ]
    assert food["budget"] == "250.00"


def test_monthly_bills_with_another_text_are_no_longer_questions(world: World) -> None:  # noqa: F811
    """1.1.0 asked «does it come back every year?» of each one. After «No» to all of them, in both
    places, they are one monthly bill."""
    texts = changing_bills(world)
    asked = before(world).possible
    assert len(asked) >= 5
    ident = world.categories["expense.insurance"]
    for text in texts:
        old = text_key_before(SECRET, None, text)
        assert old is not None
        world.store(
            m.RecurringAnswer(
                direction=EXPENSE, group_kind=m.RecurringGroupKind.TEXT, group_key=old,
                currency="EUR", answer=m.RecurringReply.NOT_RECURRING, amount=D(60),
                answered_on=TODAY,
            )
        )  # fmt: skip
    for q in asked:
        world.store(
            m.BudgetSpecial(
                category_id=None, group_key=q.group_key, direction=EXPENSE,
                month_of_year=q.month_of_year, amount=q.amount,
                state=m.BudgetSpecialState.DECLINED, valid_from=JUNE,
            )
        )  # fmt: skip
    usual(world, "expense.insurance", "63")
    was = totals(world, before(world), "total")
    assert was
    upgrade_budget(world.factory, SECRET, lambda: TODAY)
    found = world.estimates.estimate(SYSTEM_ACTOR)
    assert not found.possible
    [series] = [
        x
        for x in world.estimates.series(SYSTEM_ACTOR)
        if x.key[1] == text_key(SECRET, None, texts[0])
    ]
    assert series.periodicity == "monthly"
    assert totals(world, found, "budget") == was
    [row] = [x for x in found.lines if (x.category_id, x.month) == (ident, JUNE)]
    assert row.normal == 63  # with the bill inside, not besides it
    assert not stored(world, m.RecurringAnswer)
    assert not stored(world, m.BudgetSpecial)


def test_what_was_joined_told_apart_or_planned_follows_its_text(world: World) -> None:  # noqa: F811
    water, light = changing_bills(world), changing_bills(world, "Luces Inventadas", 40)
    olds = [text_key_before(SECRET, None, x) for x in water]
    lights = [text_key_before(SECRET, None, x) for x in light]
    new, new_light = text_key(SECRET, None, water[0]), text_key(SECRET, None, light[0])
    shop = cp_key(SECRET, "tienda inventada", field="text")
    assert new is not None
    assert new_light is not None
    world.store(m.CounterpartyGroup(id=1, name="Aguas"))
    world.store(*(m.CounterpartyGroupKey(text_key=str(x), group_id=1) for x in olds))
    pair = sorted((str(olds[0]), shop))
    both = sorted((str(olds[1]), str(olds[2])))  # the same bill now: nothing to tell apart
    world.store(m.CounterpartyDismissal(key_a=pair[0], key_b=pair[1]))
    world.store(m.CounterpartyDismissal(key_a=both[0], key_b=both[1]))
    world.store(
        m.PlannedItem(
            direction=EXPENSE, name="Luz", amount=D(40), currency="EUR",
            recurrence=m.Recurrence.MONTHLY, first_due=date(2025, 7, 5),
            counterparty_key=str(lights[0]), tracked_from=JUNE, active=True,
        ),
        m.RecurringAnswer(
            direction=EXPENSE, group_kind=m.RecurringGroupKind.TEXT, group_key=str(lights[1]),
            currency="EUR", answer=m.RecurringReply.CANCEL, amount=D(41), answered_on=TODAY,
        ),
    )  # fmt: skip
    upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert [(x.text_key, x.group_id) for x in stored(world, m.CounterpartyGroupKey)] == [(new, 1)]
    assert [(x.key_a, x.key_b) for x in stored(world, m.CounterpartyDismissal)] == [
        tuple(sorted((new, shop)))
    ]
    assert [x.counterparty_key for x in stored(world, m.PlannedItem)] == [new_light]
    assert [(x.group_key, x.answer.value) for x in stored(world, m.RecurringAnswer)] == [
        (new_light, "cancel")
    ]


def test_a_start_that_is_cut_short_goes_on_the_next_time(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    changing_bills(world)
    usual(world, "expense.food", "250")
    usual(world, "expense.housing", "25.55")
    was = totals(world, before(world), "total")
    assert was

    def cut(*_: Any) -> int:
        raise RuntimeError("cut")

    with monkeypatch.context() as patch:
        patch.setattr(upgrade, "_write_shorter", cut)
        with pytest.raises(RuntimeError):
            upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert totals(world, world.estimates.estimate(SYSTEM_ACTOR), "budget") == was  # already right
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert totals(world, world.estimates.estimate(SYSTEM_ACTOR), "budget") == was
    rows = stored(world, m.BudgetLine)
    assert {x.kind for x in rows} == {m.BudgetLineKind.TOTAL}
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY) is False
    assert len(stored(world, m.BudgetLine)) == len(rows)


def test_a_month_not_kept_yet_keeps_the_plan_it_had(world: World) -> None:  # noqa: F811
    """Updated early on the first of the month, before the daily job: with bills whose key
    changes, which must not be added to an amount that was besides them."""
    changing_bills(world)
    usual(world, "expense.insurance", "63", date(2025, 4, 1))
    usual(world, "expense.housing", "25.55", date(2025, 4, 1))
    was = {}
    for end in (date(2025, 4, 30), date(2025, 5, 31)):
        found = BudgetEstimates(
            world.factory, secret=SECRET, today=lambda end=end: end, text_key_of=text_key_before
        ).outlook(SYSTEM_ACTOR, months=1)
        for x in found.estimate.lines:
            was[(x.month, x.category_id, x.direction)] = x.total.quantize(D("0.01"))
    assert was[(JUNE.replace(month=5), world.categories["expense.insurance"], "expense")] == 63
    upgrade_budget(world.factory, SECRET, lambda: TODAY)
    kept = {
        (x.month, x.category_id, x.direction.value): x.total
        for x in stored(world, m.BudgetMonthLine)
        if x.kind is m.BudgetMonthLineKind.CATEGORY
    }
    assert kept
    assert {k: v for k, v in kept.items() if v} == {k: v for k, v in was.items() if v}


def service(world: World) -> BudgetService:  # noqa: F811
    return BudgetService(
        world.factory, secret=SECRET, estimates=world.estimates,
        categories=Categories(world.factory), today=lambda: TODAY,
    )  # fmt: skip


@pytest.mark.parametrize("step", ["_move_keys", "_write_shorter"])
@pytest.mark.parametrize("alone", [True, False])
def test_what_is_changed_after_a_failed_start_is_kept(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    alone: bool,
) -> None:
    changing_bills(world)
    usual(world, "expense.food", "250")
    usual(world, "expense.food", "270", date(2025, 9, 1))
    food = world.categories["expense.food"]

    def cut(*_: Any) -> int:
        raise RuntimeError("cut")

    def budgets() -> list[D]:
        lines = world.estimates.estimate(SYSTEM_ACTOR).lines
        return [x.budget for x in lines if (x.category_id, x.direction) == (food, "expense")]

    with monkeypatch.context() as patch:
        patch.setattr(upgrade, step, cut)
        with pytest.raises(RuntimeError):
            upgrade_budget(world.factory, SECRET, lambda: TODAY)
    month = date(2025, 8, 1) if alone else JUNE
    service(world).set_amount(SYSTEM_ACTOR, (food, "expense"), month, D(400), alone=alone)
    wanted = [D(250)] * 2 + [D(400)] + [D(270)] * 9 if alone else [D(400)] * 12
    assert budgets() == wanted
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert budgets() == wanted


def test_an_answer_that_the_new_key_already_has(world: World) -> None:  # noqa: F811
    """The same company, once with the number of the receipt and once without it."""
    numbered = "Recibo Aguas Inventadas Nº Recibo 0012 ABCD Ref. Mandato ZX000999"
    plain = "Recibo Aguas Inventadas Ref. Mandato ZX000999"
    old, new = text_key_before(SECRET, None, numbered), text_key(SECRET, None, numbered)
    assert text_key_before(SECRET, None, plain) == new != old
    world.add("2024-11-05", "-300", "expense.insurance", None, description=numbered)
    world.add("2024-11-20", "-200", "expense.insurance", None, description=plain)
    for key in (old, new):
        world.store(
            m.BudgetSpecial(
                category_id=None, group_key=key, direction=EXPENSE, month_of_year=11,
                amount=D(60), state=m.BudgetSpecialState.ACCEPTED, valid_from=JUNE,
            )
        )  # fmt: skip
    assert upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert [x.group_key for x in stored(world, m.BudgetSpecial)] == [new]


def test_texts_of_different_groups_are_not_joined(world: World) -> None:  # noqa: F811
    texts = [f"Papeles Nº factura {x} {y}" for x, y in (("AB12", "Taller"), ("CD34", "Dentista"))]
    assert text_key(SECRET, None, texts[0]) == text_key(SECRET, None, texts[1])
    for k, text in enumerate(texts, start=1):
        world.add(f"2025-0{k}-05", "-90", None, None, description=text)
        world.store(m.CounterpartyGroup(id=k, name=f"Group {k}"))
        world.store(
            m.CounterpartyGroupKey(text_key=str(text_key_before(SECRET, None, text)), group_id=k)
        )
    upgrade_budget(world.factory, SECRET, lambda: TODAY)
    assert not stored(world, m.CounterpartyGroupKey)
