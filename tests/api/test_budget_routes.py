"""The budget of the month over HTTP (SPEC 16.3.5 and 16.3.14): the amounts, the month, the
panel of a category, the items of one month, the answers and the month of a movement. Every name
and amount is invented."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from tests.api.conftest import Harness, build_harness, ha_headers
from tests.web.pagecheck import check_page

JSON = {"accept": "application/json"}
TODAY = date(2025, 6, 15)
MONTHS = [add_months(date(2025, 6, 1), -k) for k in range(8, 0, -1)]


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    """Eight months: a salary of 2000 on the 28th, a rent of 800 on the 1st, and 300 of groceries
    and restaurants on the 10th; in June, the rent and 40 of groceries."""
    harness = build_harness(tmp_path / "data", Mode.INGRESS, app_options={"today": lambda: TODAY})
    with harness.services.factory.begin() as session:
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        for ident in (1, 2):
            session.add(
                m.Account(
                    id=ident,
                    institution_id=1,
                    name=f"Account {ident}",
                    currency="EUR",
                    type=m.AccountType.CURRENT,
                    cash_tracking=True,
                    counts_as_liquidity=True,
                    track_cashflow=True,
                )
            )
        keys = dict(session.execute(select(m.Category.system_key, m.Category.id)).all())
        rows: list[tuple[date, str, str, str | None, int]] = []
        for month in MONTHS:
            rows += [
                (month.replace(day=28), "2000", "income.salary", "Demo Employer", 1),
                (month, "-800", "expense.housing.rent_mortgage", "Demo Landlord", 1),
                (month.replace(day=10), "-150", "expense.food.groceries", None, 1),
                (month.replace(day=12), "-150", "expense.food.restaurants", None, 2),
            ]
        rows += [
            (date(2025, 6, 1), "-800", "expense.housing.rent_mortgage", "Demo Landlord", 1),
            (date(2025, 6, 3), "-40", "expense.food.groceries", None, 1),
        ]
        for seq, (on, amount, key, party, account) in enumerate(rows, start=1):
            session.add(
                m.Movement(
                    account_id=account,
                    type=m.MovementType.CONTRIBUTION
                    if D(amount) > 0
                    else m.MovementType.WITHDRAWAL,
                    trade_date=on,
                    amount=D(amount),
                    currency="EUR",
                    seq=seq,
                    origin=m.MovementOrigin.MANUAL,
                    category_id=keys[key],
                    category_source="manual",
                    counterparty=party,
                )
            )
    yield harness
    harness.services.engine.dispose()


def category(h: Harness, key: str) -> int:
    with h.services.factory() as session:
        return session.scalars(select(m.Category.id).where(m.Category.system_key == key)).one()


def get(h: Harness, path: str, who: str = "admin", status: int = 200) -> Any:
    r = h.call(who, "GET", path, headers=JSON)
    assert r.status_code == status, (path, r.status_code, r.text)
    return r.json()


def post(h: Harness, path: str, body: Any = None, who: str = "admin", status: int = 200) -> Any:
    r = h.call(who, "POST", path, json_body=body or {}, headers=JSON)
    assert r.status_code == status, (path, r.status_code, r.text)
    return r.json()


def rows(h: Harness, model: Any) -> list[Any]:
    with h.services.factory() as session:
        return list(session.scalars(select(model)))


def line(data: list[dict[str, Any]], ident: int | None) -> dict[str, Any]:
    [found] = [x for x in data if x["category_id"] == ident]
    return found


def accept(h: Harness, changes: dict[int, str] | None = None) -> None:
    """Save what «Ajustar importes» shows, with some amounts changed."""
    data = get(h, "/budget/adjust")
    shown = [*data["income"], *data["daily"], *data["fixed"], data["contingency"]]
    lines = [
        {
            "direction": x["direction"],
            "kind": x["kind"],
            "amount": (changes or {}).get(x["category_id"], x["amount"]),
            **({} if x["category_id"] is None else {"category_id": x["category_id"]}),
        }
        for x in shown
    ]
    post(h, "/budget/lines", {"lines": lines})


def test_first_time_shows_the_proposal_and_a_get_writes_nothing(h: Harness) -> None:
    data = get(h, "/budget")
    food, housing = category(h, "expense.food"), category(h, "expense.housing")
    assert data["first"] is True
    assert line(data["daily"], food)["amount"] == "300.00"
    assert line(data["fixed"], housing)["amount"] == "800.00"  # with its bills
    assert data["totals"] == {"income": "2000.00", "expense": "1100.00"}
    assert data["saving"] == "900.00"
    assert not rows(h, m.BudgetLine)
    assert "budget" not in get(h, "/")  # nothing accepted yet


def test_save_all_with_one_change(h: Harness) -> None:
    food = category(h, "expense.food")
    accept(h, {food: "350"})
    stored = {(x.category_id, x.kind.value): x for x in rows(h, m.BudgetLine)}
    assert (stored[(food, "total")].amount, stored[(food, "total")].origin.value) == (350, "edited")
    assert stored[(None, "contingency")].origin.value == "proposed"
    assert {x.valid_from for x in stored.values()} == {date(2025, 6, 1)}
    data = get(h, "/budget")  # now the month
    assert line(data["lines"], food)["budget"] == "350.00"
    assert data["result"]["planned"] == "1150.00"
    # it does not change a month that is over (3.g)
    before = get(h, "/budget/2025-05")
    assert line(before["lines"], food)["budget"] == "300.00"
    # saved again without a change, nothing is written
    seen = len(rows(h, m.AuditLog))
    accept(h)
    assert len(rows(h, m.AuditLog)) == seen


def test_the_month_adds_up_and_says_how_it_goes(h: Harness) -> None:
    data = get(h, "/budget/2025-06")
    lines = [*data["lines"], data["contingency"]]
    result = data["result"]
    assert D(result["spent"]) == sum(D(x["spent"]) for x in lines) == 840
    assert D(result["planned"]) == sum(D(x["budget"]) for x in lines) == 1100
    assert D(result["income"]) - D(result["expense"]) == D(result["saving"])
    assert D(result["saving"]) - D(result["plan"]) == D(result["gap"])
    assert result["by_plan"] is False
    assert [(x["name"], x["until"]) for x in data["accounts"]] == [
        ("Account 1", "2025-06-03"), ("Account 2", "2025-05-12"),
    ]  # fmt: skip
    [now] = [x for x in data["chart"] if x["current"]]
    assert now["saving"] == result["saving"]
    assert [x["month"] for x in data["chart"]][-1] == "2025-07"


def test_a_budget_beyond_the_income_gives_the_result(h: Harness) -> None:
    """2000 of income and 3800 of budget: 1800 out of what was saved, whatever the pace says."""
    accept(h, {category(h, "expense.food"): "3000"})
    for account in (1, 2):
        post(h, f"/budget/accounts/{account}/up-to-date")
    result = get(h, "/budget/2025-06")["result"]
    assert (result["saving"], result["by_plan"]) == ("-1800.00", True)
    page = h.call("admin", "GET", "/budget/2025-06").text
    assert "Con este presupuesto gastarás 1.800" in page and "is-negative" in page


def test_an_amount_for_one_month_or_from_it_on(h: Harness) -> None:
    food = category(h, "expense.food")
    accept(h)

    def budget(month: str) -> str:
        return str(line(get(h, f"/budget/{month}")["lines"], food)["budget"])

    body = {"category_id": food, "direction": "expense", "amount": "220"}
    path = "/budget/2025-06/amount"
    post(h, path, body, who="viewer", status=403)
    post(h, path + "/alone", body)
    assert (budget("2025-06"), budget("2025-07")) == ("220.00", "300.00")
    assert line(get(h, "/budget/2025-06")["lines"], food)["alone"] is True
    post(h, path, {**body, "amount": "240"})
    assert (budget("2025-06"), budget("2025-07")) == ("240.00", "240.00")
    post(h, "/budget/2025-08/amount/alone", {**body, "amount": "500"})
    assert (budget("2025-07"), budget("2025-08"), budget("2025-09")) == (
        "240.00", "500.00", "240.00",
    )  # fmt: skip
    # the same as a normal month: nothing is kept for August
    post(h, "/budget/2025-08/amount/alone", {**body, "amount": "240"})
    assert not [x for x in rows(h, m.BudgetLine) if x.kind.value == "month"]
    for wrong in ("/budget/2025-05/amount/alone", "/budget/2025-07/amount"):
        assert post(h, wrong, body, status=400)["error"] == "E_MONTH_RANGE"
    child = {**body, "category_id": category(h, "expense.food.restaurants")}
    assert post(h, path, child, status=400)["error"] == "E_BUDGET_CATEGORY"
    for amount in ("-1", "nope", "1.23456"):
        post(h, path, {**body, "amount": amount}, status=400)


def test_what_is_kept_for_the_unexpected(h: Harness) -> None:
    accept(h)
    post(h, "/budget/unexpected", {"amount": "75"}, who="viewer", status=403)
    post(h, "/budget/unexpected", {"amount": "75"})
    data = get(h, "/budget/2025-06/unexpected", who="viewer")
    assert (data["line"]["budget"], data["kind"]) == ("75.00", "contingency")
    assert get(h, "/budget/2025-10")["contingency"]["budget"] == "75.00"


def test_an_item_of_one_month(h: Harness) -> None:
    """A trip of 400 in June with the 40 of groceries of the 3rd: they leave the food of the
    budget, and only of the budget."""
    accept(h)
    food = category(h, "expense.food")
    with h.services.factory() as session:
        mine, income, old = (
            session.scalars(select(m.Movement.id).where(m.Movement.trade_date == on)).one()
            for on in (date(2025, 6, 3), date(2025, 5, 28), date(2025, 5, 10))
        )
    new = {"name": "  Sample   trip ", "month": "2025-06", "amount": "400", "movements": [mine]}
    post(h, "/budget/one-offs", new, who="viewer", status=403)
    get(h, "/budget/one-offs/new", who="viewer", status=403)
    form = get(h, "/budget/one-offs/new?month=2025-06")
    offered = [x["id"] for x in form["movements"]]
    assert offered[0] == mine
    assert old in offered  # a trip is often paid months before
    assert income not in offered
    with h.services.factory() as session:
        rent = set(session.scalars(select(m.Movement.id).where(m.Movement.amount == D(-800))))
    assert not rent & set(offered)  # nor the bills
    before = get(h, "/budget/2025-06")["result"]
    ident = post(h, "/budget/one-offs", new, status=201)["id"]
    data = get(h, "/budget/2025-06")
    [item] = data["one_offs"]
    assert (item["name"], item["budget"], item["spent"]) == ("Sample trip", "400.00", "40.00")
    assert line(data["lines"], food)["spent"] == "0.00"
    assert data["result"]["spent"] == before["spent"] == "840.00"
    assert D(data["result"]["planned"]) == D(before["planned"]) + 400
    assert not get(h, "/budget/2025-07")["one_offs"]
    # the movement keeps its category everywhere else
    assert [x["category_id"] for x in get(h, "/movements")["items"] if x["id"] == mine] == [
        category(h, "expense.food.groceries")
    ]
    # each movement in one item; no income; not what does not exist
    for movements in ([mine], [income], [999_999]):
        found = post(h, "/budget/one-offs", {**new, "movements": movements}, status=409)
        assert found["error"] == "E_BUDGET_ONE_OFF_MOVEMENT"
    assert len(rows(h, m.BudgetOneOff)) == 1
    for wrong in ({"month": "2025-05"}, {"month": "2027-01"}, {"name": "x" * 61}, {"name": "  "}):
        post(h, "/budget/one-offs", {**new, "movements": [], **wrong}, status=400)
    path = f"/budget/one-offs/{ident}"
    assert get(h, path, who="viewer")["movements"][0]["chosen"] is True
    post(h, path, {**new, "amount": "90", "movements": [old]})
    data = get(h, "/budget/2025-06")
    assert line(data["lines"], food)["spent"] == "40.00"
    assert data["one_offs"][0]["spent"] == "150.00"  # paid before its month
    assert line(get(h, "/budget/2025-05")["lines"], food)["spent"] == "150.00"
    post(h, path + "/delete", {}, who="viewer", status=403)
    post(h, path + "/delete", {})
    assert not rows(h, m.BudgetOneOffMovement) and not get(h, "/budget/2025-06")["one_offs"]
    get(h, path, status=404)
    post(h, path, new, status=404)
    post(h, path + "/delete", {}, status=404)


def test_an_item_of_a_month_that_has_ended_is_only_read(h: Harness) -> None:
    accept(h)
    body = {"name": "Sample trip", "month": "2025-06", "amount": "400", "movements": []}
    path = f"/budget/one-offs/{post(h, '/budget/one-offs', body, status=201)['id']}"
    with h.services.factory.begin() as session:
        session.scalars(select(m.BudgetOneOff)).one().month = date(2025, 5, 1)
    for who in ("admin", "viewer"):
        for headers in ({}, {"HX-Request": "true"}):
            r = h.call(who, "GET", path, headers=headers)
            assert r.status_code == 200, r.text
            assert "Sample trip" in r.text
            assert "panel-amount" not in r.text
    for change in (body, {**body, "month": "2025-05"}):
        assert post(h, path, change, status=400)["error"] == "E_MONTH_RANGE"


def test_what_an_item_refuses(h: Harness) -> None:
    body = {"name": "Sample trip", "month": "2025-06", "amount": "400", "movements": []}
    for wrong in (
        {"name": "a\x00b"},
        {"name": "a\u202eb"},
        {"movements": [10**30]},
        {"movements": [0]},
    ):
        post(h, "/budget/one-offs", {**body, **wrong}, status=400)
    assert not rows(h, m.BudgetOneOff)


def test_all_the_expenses_of_an_item_are_shown(h: Harness) -> None:
    """The form sends the whole list: what it does not show would leave the item."""
    food = category(h, "expense.food")
    with h.services.factory.begin() as session:
        added = [
            m.Movement(
                account_id=1, type=m.MovementType.WITHDRAWAL, trade_date=date(2025, 6, 2),
                amount=D(-1), currency="EUR", seq=1000 + k, origin=m.MovementOrigin.MANUAL,
                category_id=food, category_source="manual",
            )
            for k in range(130)
        ]  # fmt: skip
        session.add_all(added)
        session.flush()
        chosen = [x.id for x in added]
    body = {"name": "Trip", "month": "2025-06", "amount": "400", "movements": chosen}
    ident = post(h, "/budget/one-offs", body, status=201)["id"]
    seen = get(h, f"/budget/one-offs/{ident}")["movements"]
    assert {x["id"] for x in seen if x["chosen"]} == set(chosen)


def test_an_amount_from_a_dear_month_on(h: Harness) -> None:
    """June with 380 more than its 300 of food: what is chosen for it never leaves the other
    months without an amount."""
    food = category(h, "expense.food")
    accept(h)
    with h.services.factory.begin() as session:
        session.add(
            m.PlannedItem(
                direction=m.PlannedDirection.EXPENSE, name="Sample feast", amount=D(380),
                currency="EUR", category_id=food, recurrence=m.Recurrence.YEARLY,
                first_due=date(2025, 6, 25), tracked_from=date(2025, 6, 1), active=True,
            )
        )  # fmt: skip

    def budgets() -> tuple[str, ...]:
        return tuple(
            str(line(get(h, f"/budget/2025-{x:02}")["lines"], food)["budget"]) for x in (6, 7, 12)
        )

    assert budgets() == ("680.00", "300.00", "300.00")
    for amount, others in (
        ("700", "320.00"),  # more than it had: 20 more every month
        ("500", "320.00"),  # only less of what June has on top
        ("320", "320.00"),  # «A normal month»
        ("100", "100.00"),  # less than a normal month: every month
        ("480", "100.00"),
    ):
        body = {"category_id": food, "direction": "expense", "amount": amount}
        post(h, "/budget/2025-06/amount", body)
        assert budgets() == (f"{amount}.00", others, others), amount


def test_a_finished_month_keeps_what_was_wanted(h: Harness) -> None:
    """Also below what had a date: it was the budget while the month lasted."""
    rent = category(h, "expense.housing")
    accept(h)
    body = {"category_id": rent, "direction": "expense", "amount": "500"}
    post(h, "/budget/2025-06/amount", body)
    with h.services.factory.begin() as session:
        for row in session.scalars(select(m.BudgetLine)):
            row.valid_from = date(2025, 5, 1)
    before = line(get(h, "/budget/2025-05")["lines"], rent)["budget"]
    assert h.services.budget.save_finished_months() == 1
    after = get(h, "/budget/2025-05")
    assert after["saved"] is True
    assert line(after["lines"], rent)["budget"] == before == "500.00"


def test_a_conversion_that_failed_is_said(h: Harness) -> None:
    accept(h)
    text = "Reinicia Caudal para volver a intentarlo"
    assert text not in h.call("admin", "GET", "/budget/2025-06").text
    with h.services.factory.begin() as session:
        session.execute(delete(m.Setting).where(m.Setting.key == "budget_version"))
        session.scalars(select(m.BudgetLine)).first().kind = m.BudgetLineKind.USUAL  # type: ignore[union-attr]
    for path in ("/budget/2025-06", "/budget/adjust"):
        assert text in h.call("admin", "GET", path).text


def test_up_to_date_and_a_statement_not_loaded(h: Harness) -> None:
    food = category(h, "expense.food")
    before = line(get(h, "/budget/2025-06")["lines"], food)
    # nothing loaded after the 3rd: the rest of the usual is still expected (3.f)
    assert D(before["closing"]) >= D(300)
    post(h, "/budget/accounts/2/up-to-date", who="viewer", status=403)
    post(h, "/budget/accounts/999/up-to-date", status=404)
    post(h, "/budget/accounts/2/up-to-date")
    post(h, "/budget/accounts/2/up-to-date")
    [row] = rows(h, m.AccountUpToDate)
    assert (row.account_id, row.on_date) == (2, TODAY)
    after = line(get(h, "/budget/2025-06")["lines"], food)
    assert D(after["closing"]) < D(before["closing"])


def test_amounts_and_limits(h: Harness) -> None:
    food = category(h, "expense.food")
    restaurants = category(h, "expense.food.restaurants")
    change = {"lines": [{"category_id": food, "direction": "expense", "amount": "250"}]}
    post(h, "/budget/lines", change, who="viewer", status=403)
    post(h, "/budget/lines", change)
    post(h, "/budget/lines", change)  # the same month: one row
    assert [(x.category_id, x.amount) for x in rows(h, m.BudgetLine)] == [(food, D(250))]
    wrong = {"lines": [{"category_id": restaurants, "direction": "expense", "amount": "1"}]}
    assert post(h, "/budget/lines", wrong, status=400)["error"] == "E_BUDGET_CATEGORY"
    post(h, "/budget/lines", {"lines": []}, status=400)
    bad = {"lines": [{"category_id": food, "direction": "expense", "amount": "-1"}]}
    post(h, "/budget/lines", bad, status=400)

    post(
        h, "/budget/limits", {"category_id": restaurants, "amount": "10"}, who="viewer", status=403
    )
    post(h, "/budget/limits", {"category_id": food, "amount": "10"}, status=400)
    post(h, "/budget/limits", {"category_id": restaurants, "amount": "100"})
    detail = get(h, f"/budget/2025-05/category/{food}")
    assert all(x["limit"] is None for x in detail["subcategories"])  # not in the past
    detail = get(h, f"/budget/2025-06/category/{food}")
    [found] = [x for x in detail["subcategories"] if x["category_id"] == restaurants]
    assert found["limit"] == "100.00"
    post(h, "/budget/limits", {"category_id": restaurants})
    detail = get(h, f"/budget/2025-06/category/{food}")
    assert all(x["limit"] is None for x in detail["subcategories"])


def test_category_detail(h: Harness) -> None:
    food = category(h, "expense.food")
    detail = get(h, f"/budget/2025-05/category/{food}", who="viewer")
    assert [x["value"] for x in detail["movements"]] == ["150.00", "150.00"]
    assert detail["chart"]["spent"][9] == "150.00"
    assert detail["chart"]["spent"][-1] == "300.00"
    assert detail["line"]["budget"] == "300.00"
    assert [x["month"] for x in detail["history"]][-1] == "2025-04"
    june = get(h, f"/budget/2025-06/category/{food}")
    assert june["chart"]["spent"][14] == "40.00" and june["chart"]["spent"][15] is None
    assert june["usual"] == "300.00"
    get(h, "/budget/2025-06/category/999999", status=404)
    get(h, f"/budget/2025-06/category/{category(h, 'expense.food.restaurants')}", status=404)
    get(h, f"/budget/2025-06/category/{food}?direction=x", status=400)
    get(h, f"/budget/2025-06/category/{food}", who="guest", status=403)


@pytest.mark.parametrize("path", ["/budget/2025-13", "/budget/2019-01", "/budget/2027-06"])
def test_months_out_of_range(h: Harness, path: str) -> None:
    get(h, path, status=400)


def test_possible_counts_only_when_confirmed(h: Harness) -> None:
    """Seen one year: May last year cost 400 more (3.h)."""
    food = category(h, "expense.food")
    with h.services.factory.begin() as session:
        for k in range(9, 13):
            month = add_months(date(2025, 6, 1), -k)
            session.add(
                m.Movement(
                    account_id=1,
                    type=m.MovementType.WITHDRAWAL,
                    trade_date=month.replace(day=10),
                    amount=D(-150),
                    currency="EUR",
                    seq=100 + k,
                    origin=m.MovementOrigin.MANUAL,
                    category_id=food,
                    category_source="manual",
                )
            )
        # August 2024, seen only once
        for n, amount in enumerate((-200, -190, -180)):
            session.add(
                m.Movement(
                    account_id=1,
                    type=m.MovementType.WITHDRAWAL,
                    trade_date=date(2024, 8, 5 + n),
                    amount=D(amount),
                    currency="EUR",
                    seq=200 + n,
                    origin=m.MovementOrigin.MANUAL,
                    category_id=food,
                    category_source="manual",
                )
            )
    [question] = [q for q in get(h, "/budget/recurring")["possible"] if q["category_id"] == food]
    assert question["month_of_year"] == 8
    path = f"/budget/specials/{question['id']}"
    post(h, path, {"answer": "yes"}, who="viewer", status=403)
    post(h, path, {"answer": "maybe"}, status=400)
    post(h, "/budget/specials/1", {"answer": "yes"}, status=404)
    august = get(h, "/budget/2025-08")
    without = D(line(august["lines"], food)["budget"])
    post(h, path, {"answer": "yes"})
    august = get(h, "/budget/2025-08")
    assert D(line(august["lines"], food)["budget"]) == without + D(question["amount"])
    [row] = rows(h, m.BudgetSpecial)
    assert (row.state.value, row.month_of_year, row.group_key) == ("accepted", 8, None)
    review = get(h, "/budget/recurring")
    assert not review["possible"]
    [said] = review["answered"]
    assert (said["id"], said["accepted"], said["amount"]) == (
        question["id"], True, question["amount"],
    )  # fmt: skip
    post(h, path + "/undo", {}, who="viewer", status=403)
    post(h, "/budget/specials/1/undo", {}, status=404)
    post(h, path + "/undo", {})
    assert not rows(h, m.BudgetSpecial)
    review = get(h, "/budget/recurring")
    assert question in review["possible"]
    assert not review["answered"]


def test_budget_month_of_a_movement(h: Harness) -> None:
    with h.services.factory() as session:
        ident = session.scalars(
            select(m.Movement.id).where(m.Movement.trade_date == date(2025, 6, 3))
        ).one()
    path = f"/movements/{ident}/budget-month"
    post(h, path, {"month": "2025-05"}, who="viewer", status=403)
    post(h, path, {"month": "2025-5"}, status=400)
    post(h, path, {"month": "2025-13"}, status=400)
    post(h, "/movements/999999/budget-month", {"month": "2025-05"}, status=404)
    post(h, path, {"month": "2025-05"})
    food = category(h, "expense.food")
    assert line(get(h, "/budget/2025-06")["lines"], food)["spent"] == "0.00"
    assert line(get(h, "/budget/2025-05")["lines"], food)["spent"] == "340.00"
    shown = [x for x in get(h, "/movements")["items"] if x["id"] == ident]
    assert shown[0]["budget_month"] == "2025-05"
    post(h, path, {})
    assert line(get(h, "/budget/2025-06")["lines"], food)["spent"] == "40.00"


def test_the_daily_job_keeps_the_finished_months(h: Harness) -> None:
    accept(h)
    with h.services.factory.begin() as session:
        for row in session.scalars(select(m.BudgetLine)):
            row.valid_from = date(2025, 5, 1)
    assert get(h, "/budget/2025-05")["saved"] is False
    asyncio.run(h.services.maintenance.run())  # the network is a stub
    assert get(h, "/budget/2025-05")["saved"] is True


def test_finished_months_are_kept(h: Harness) -> None:
    food = category(h, "expense.food")
    assert h.services.budget.save_finished_months() == 0  # nothing accepted
    accept(h)
    with h.services.factory.begin() as session:  # as if accepted two months ago
        for row in session.scalars(select(m.BudgetLine)):
            row.valid_from = date(2025, 4, 1)
    assert h.services.budget.save_finished_months() == 2
    assert h.services.budget.save_finished_months() == 0
    saved = get(h, "/budget/2025-05")
    assert saved["saved"] is True
    assert line(saved["lines"], food)["budget"] == "300.00"
    # a later change and a late statement do not rewrite it
    with h.services.factory.begin() as session:
        session.add(
            m.Movement(
                account_id=1,
                type=m.MovementType.WITHDRAWAL,
                trade_date=date(2025, 5, 30),
                amount=D(-25),
                currency="EUR",
                seq=999,
                origin=m.MovementOrigin.MANUAL,
                category_id=food,
                category_source="manual",
            )
        )
    post(
        h,
        "/budget/lines",
        {"lines": [{"category_id": food, "direction": "expense", "amount": "500"}]},
    )
    saved = line(get(h, "/budget/2025-05")["lines"], food)
    assert (saved["budget"], saved["spent"]) == ("300.00", "325.00")


def test_what_is_usual_is_shown_and_never_applied(h: Harness) -> None:
    food = category(h, "expense.food")
    accept(h, {food: "200"})
    found = line(get(h, "/budget/adjust")["daily"], food)
    assert (found["amount"], found["usual"]) == ("200.00", "300.00")
    assert line(get(h, "/budget")["lines"], food)["budget"] == "200.00"


def test_the_summary_shows_the_closing(h: Harness) -> None:
    """40 of food are spent and, with the accounts loaded only up to the 3rd, the usual 300 are
    still to come: 340 for a budget of 300."""
    accept(h)
    food = category(h, "expense.food")
    data = get(h, "/")["budget"]
    assert (data["planned"], data["expense"], data["saving"]) == ("1100.00", "1140.00", "860.00")
    assert (data["worst"]["category_id"], data["worst"]["excess"]) == (food, "40.00")
    post(
        h,
        "/budget/lines",
        {"lines": [{"category_id": food, "direction": "expense", "amount": "1000"}]},
    )
    assert get(h, "/")["budget"]["worst"] is None


def test_without_a_budget_nothing_is_over_it(h: Harness) -> None:
    """A line accepted empty is only followed: no warning (16.3.2, a short history)."""
    food = category(h, "expense.food")
    accept(h, {food: "0"})
    data = line(get(h, "/budget/2025-06")["lines"], food)
    assert (data["budget"], data["state"]) == ("0.00", "free")
    assert "Sin importe" in h.call("admin", "GET", "/budget/2025-06").text


def test_old_pages_lead_to_the_links(h: Harness) -> None:
    client = h.clients["admin"]
    for path, target in (
        (
            "/forecast/actual?month=2025-05&section=applied",
            "/forecast/links?month=2025-05&section=applied",
        ),
        ("/forecast/actual", "/forecast/links"),
        ("/forecast/settle?item_id=1&due=2025-06-01", "/forecast/links?item_id=1&due=2025-06-01"),
        ("/budget?item_id=1&due=2025-06-01", "/forecast/links?item_id=1&due=2025-06-01#settle"),
        ("/budget/2025-05?section=applied", "/forecast/links?section=applied&month=2025-05#links"),
    ):
        r = client.get(path, headers=ha_headers("admin"), follow_redirects=False)
        assert r.status_code == 303, (path, r.text)
        assert r.headers["location"] == "/api/hassio_ingress/abcDEF123" + target


def test_the_name_of_an_item_is_only_text(h: Harness) -> None:
    accept(h)
    name = "<img src=x onerror=alert(1)>'\"{{7*7}}"
    body = {"name": name, "month": "2025-06", "amount": "400", "movements": []}
    ident = post(h, "/budget/one-offs", body, status=201)["id"]
    for path in ("/budget/2025-06", f"/budget/one-offs/{ident}", "/budget/2025-05", "/"):
        for who in ("admin", "viewer"):
            r = h.call(who, "GET", path)
            assert r.status_code == 200, (who, path)
            text = r.text
            assert "<img src=x" not in text, path
            assert "'&#34;49" not in text, path
    assert "&lt;img src=x" in h.call("admin", "GET", "/budget/2025-06").text


def test_pages_render_without_inline_styles(h: Harness) -> None:
    food = category(h, "expense.food")
    for path in (
        "/budget",
        "/budget/2025-06",
        "/budget/2025-05",
        "/budget/2025-08",
        f"/budget/2025-06/category/{food}",
        "/budget/2025-06/category/0",
        "/budget/2025-06/unexpected",
        "/budget/adjust",
        "/budget/recurring",
        "/forecast/links",
    ):
        for who in ("admin", "viewer"):
            r = h.call(who, "GET", path)
            assert r.status_code == 200, (path, r.text)
            assert "style=" not in r.text, path
    accept(h)
    for path in ("/budget", "/", "/movements", "/forecast"):
        assert h.call("admin", "GET", path).status_code == 200, path


# ------------------------------------------------------------- planned items that begin later


def planned(**values: Any) -> dict[str, Any]:
    return {
        "direction": "expense", "name": "Invented", "amount": "150", "currency": "EUR",
        "first_due": "2025-09-01", "recurrence": "monthly", **values,
    }  # fmt: skip


def expense(h: Harness) -> list[D]:
    found = h.services.estimates.estimate(SYSTEM_ACTOR)
    return [round(found.total(m, "expense"), 2) for m in found.months]


def test_accepting_knows_that_an_item_begins_later(h: Harness) -> None:
    """150 planned for groceries from September, where 150 are spent: 1100 before and after, also
    with everything accepted in June; and with 50 more written by the user, 1150."""
    post(
        h, "/forecast/items", planned(category_id=category(h, "expense.food.groceries")), status=201
    )
    assert expense(h) == [D(1100)] * 12
    accept(h)
    assert expense(h) == [D(1100)] * 12
    change = {"category_id": category(h, "expense.food"), "direction": "expense", "amount": "350"}
    post(h, "/budget/lines", {"lines": [change]})
    assert expense(h) == [D(1150)] * 12
    # the step of September that was replaced is in the audit log
    assert "budget_line.delete" in {x.action for x in rows(h, m.AuditLog)}


def test_an_item_says_what_it_replaces(h: Harness) -> None:
    """A rent of 1000 instead of 800 from September, a fourth more: chosen in the form."""
    data = get(h, "/forecast/items")
    rent = next(x for x in data["repeated"] if x["name"] == "Demo Landlord")
    salary = next(x for x in data["repeated"] if x["direction"] == "income")
    assert (rent["amount"], rent["monthly"], "key" in rent) == ("800.00", True, False)
    assert get(h, "/forecast/items", who="viewer")["repeated"] == []
    home = category(h, "expense.housing.rent_mortgage")
    body = planned(category_id=home, amount="1000")
    for wrong in (
        {**body, "replaces": salary["id"]},
        {**body, "replaces": 999999},
        {**body, "replaces": rent["id"], "recurrence": "yearly"},
    ):
        found = post(h, "/forecast/items", wrong, status=400)
        assert found["error"] == "E_PLANNED_REPLACES"
    ident = post(h, "/forecast/items", {**body, "replaces": rent["id"]}, status=201)["id"]
    assert expense(h) == [D(1100)] * 3 + [D(1300)] * 9
    for value, shown, september in (("keep", rent["id"], 1300), (None, None, 2100)):
        post(h, f"/forecast/items/{ident}", {**body, "replaces": value})
        assert get(h, "/forecast/items")["items"][0]["replaces"] == shown
        assert expense(h)[3] == september
    page = h.call("admin", "GET", "/forecast/items", headers={"accept": "text/html"}).text
    assert 'name="replaces"' in page and "Demo Landlord" in page


def test_extraordinary_income_is_apart_from_the_budget(h: Harness) -> None:
    """1.1.2. 5000 of the usual payer in June and in May: marked, June still expects 2000, and
    so do the months to come, those of the year after included."""
    accept(h)
    with h.services.factory.begin() as session:
        pay = session.scalars(
            select(m.Category.id).where(m.Category.system_key == "income.salary")
        ).one()
        for seq, on in ((900, date(2025, 6, 2)), (901, date(2025, 5, 5))):
            session.add(
                m.Movement(
                    account_id=1, type=m.MovementType.CONTRIBUTION, trade_date=on, seq=seq,
                    amount=D(5000), currency="EUR", origin=m.MovementOrigin.MANUAL,
                    category_id=pay, category_source="manual", counterparty="Demo Employer",
                    extraordinary="yes",
                )
            )  # fmt: skip
    h.services.data_changed()
    for path in ("2025-06", "2025-07", "2026-01"):
        data = get(h, f"/budget/{path}")
        assert D(data["result"]["income"]) == 2000, path
    data = get(h, "/budget/2025-06")
    assert D(data["extra_income"]) == 5000
    page = h.call("admin", "GET", "/budget/2025-06")
    check_page(page)
    assert "Ingresos extraordinarios, aparte del presupuesto" in page.text
    assert "aparte del presupuesto" not in h.call("admin", "GET", "/budget/2025-07").text
