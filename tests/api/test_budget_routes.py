"""The budget of the month over HTTP (SPEC 16.3.5): review, accept, the month, the answers and
the month of a movement. Every name and amount is invented."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from tests.api.conftest import Harness, build_harness, ha_headers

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


def test_first_time_shows_the_proposal_and_a_get_writes_nothing(h: Harness) -> None:
    data = get(h, "/budget")
    food = category(h, "expense.food")
    housing = category(h, "expense.housing")
    assert line(data["expense"], food)["total"] == "300.00"
    assert line(data["expense"], housing)["receipts"] == "800.00"
    assert data["totals"] == {"income": "2000.00", "expense": "1100.00"}
    assert not rows(h, m.BudgetLine)
    assert "budget" not in get(h, "/")  # nothing accepted yet


def test_accept_all_with_one_change(h: Harness) -> None:
    token = get(h, "/budget")["token"]
    food = category(h, "expense.food")
    change = {"category_id": food, "direction": "expense", "amount": "350"}
    post(h, "/budget/accept", {"token": token, "lines": [change]}, who="viewer", status=403)
    post(h, "/budget/accept", {"token": token, "lines": [change]})
    stored = {(x.category_id, x.kind.value): x for x in rows(h, m.BudgetLine)}
    assert (stored[(food, "usual")].amount, stored[(food, "usual")].origin.value) == (350, "edited")
    assert stored[(None, "contingency")].origin.value == "proposed"
    assert {x.valid_from for x in stored.values()} == {date(2025, 6, 1)}
    data = get(h, "/budget")  # now the month
    assert line(data["expense"]["lines"], food)["budget"] == "350.00"
    assert data["expense"]["total"]["budget"] == "1150.00"
    # accepting does not change a month that is over (3.g)
    before = get(h, "/budget/2025-05")
    assert line(before["expense"]["lines"], food)["budget"] == "300.00"


def test_a_proposal_that_changed_is_not_saved_blindly(h: Harness) -> None:
    token = get(h, "/budget")["token"]
    body = {
        "account_id": 1,
        "trade_date": "2025-05-20",
        "amount": "-90",
        "currency": "EUR",
        "type": "withdrawal",
    }
    r = h.call("admin", "POST", "/movements", json_body=body)
    assert r.status_code == 201, r.text
    answer = post(h, "/budget/accept", {"token": token}, status=409)
    assert answer["error"] == "E_BUDGET_STALE"
    assert not rows(h, m.BudgetLine)


def test_the_month_adds_up_and_says_how_it_goes(h: Harness) -> None:
    data = get(h, "/budget/2025-06")
    lines = [*data["expense"]["lines"], data["contingency"]]
    for key in ("spent", "budget", "normal", "closing"):
        assert D(data["expense"]["total"][key]) == sum(D(x[key]) for x in lines), key
    assert data["expense"]["total"]["spent"] == "840.00"
    assert data["accounts"][0]["name"] == "Account 1"
    assert data["accounts"][0]["until"] == "2025-06-03"
    assert data["accounts"][0]["behind"] is True


def test_up_to_date_and_a_statement_not_loaded(h: Harness) -> None:
    food = category(h, "expense.food")
    before = line(get(h, "/budget/2025-06")["expense"]["lines"], food)
    # nothing loaded after the 3rd: the rest of the usual is still expected (3.f)
    assert D(before["closing"]) >= D(300)
    post(h, "/budget/accounts/2/up-to-date", who="viewer", status=403)
    post(h, "/budget/accounts/999/up-to-date", status=404)
    post(h, "/budget/accounts/2/up-to-date")
    post(h, "/budget/accounts/2/up-to-date")
    [row] = rows(h, m.AccountUpToDate)
    assert (row.account_id, row.on_date) == (2, TODAY)
    after = line(get(h, "/budget/2025-06")["expense"]["lines"], food)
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
    assert detail["usual"] is None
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
    [question] = [q for q in get(h, "/budget")["possible"] if q["category_id"] == food]
    assert question["month_of_year"] == 8
    path = f"/budget/specials/{question['id']}"
    post(h, path, {"answer": "yes"}, who="viewer", status=403)
    post(h, path, {"answer": "maybe"}, status=400)
    post(h, "/budget/specials/1", {"answer": "yes"}, status=404)
    august = get(h, "/budget/2025-08")
    without = D(line(august["expense"]["lines"], food)["budget"])
    post(h, path, {"answer": "yes"})
    august = get(h, "/budget/2025-08")
    assert D(line(august["expense"]["lines"], food)["budget"]) == without + D(question["amount"])
    [row] = rows(h, m.BudgetSpecial)
    assert (row.state.value, row.month_of_year, row.group_key) == ("accepted", 8, None)
    review = get(h, "/budget")
    assert not review["possible"]
    [said] = review["answered"]
    assert (said["id"], said["accepted"], said["amount"]) == (
        question["id"], True, question["amount"],
    )  # fmt: skip
    assert get(h, "/budget/2025-06")["answered"] == [said]
    post(h, path + "/undo", {}, who="viewer", status=403)
    post(h, "/budget/specials/1/undo", {}, status=404)
    post(h, path + "/undo", {})
    assert not rows(h, m.BudgetSpecial)
    review = get(h, "/budget")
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
    assert line(get(h, "/budget/2025-06")["expense"]["lines"], food)["spent"] == "0.00"
    assert line(get(h, "/budget/2025-05")["expense"]["lines"], food)["spent"] == "340.00"
    shown = [x for x in get(h, "/movements")["items"] if x["id"] == ident]
    assert shown[0]["budget_month"] == "2025-05"
    post(h, path, {})
    assert line(get(h, "/budget/2025-06")["expense"]["lines"], food)["spent"] == "40.00"


def test_the_daily_job_keeps_the_finished_months(h: Harness) -> None:
    post(h, "/budget/accept", {"token": get(h, "/budget")["token"]})
    with h.services.factory.begin() as session:
        for row in session.scalars(select(m.BudgetLine)):
            row.valid_from = date(2025, 5, 1)
    assert get(h, "/budget/2025-05")["saved"] is False
    asyncio.run(h.services.maintenance.run())  # the network is a stub
    assert get(h, "/budget/2025-05")["saved"] is True


def test_finished_months_are_kept(h: Harness) -> None:
    food = category(h, "expense.food")
    assert h.services.budget.save_finished_months() == 0  # nothing accepted
    post(h, "/budget/accept", {"token": get(h, "/budget")["token"]})
    with h.services.factory.begin() as session:  # as if accepted two months ago
        for row in session.scalars(select(m.BudgetLine)):
            row.valid_from = date(2025, 4, 1)
    assert h.services.budget.save_finished_months() == 2
    assert h.services.budget.save_finished_months() == 0
    saved = get(h, "/budget/2025-05")
    assert saved["saved"] is True
    assert line(saved["expense"]["lines"], food)["budget"] == "300.00"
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
    saved = line(get(h, "/budget/2025-05")["expense"]["lines"], food)
    assert (saved["budget"], saved["spent"]) == ("300.00", "325.00")


def test_a_change_is_proposed_and_never_applied(h: Harness) -> None:
    food = category(h, "expense.food")
    token = get(h, "/budget")["token"]
    post(
        h,
        "/budget/accept",
        {"token": token, "lines": [{"category_id": food, "direction": "expense", "amount": "200"}]},
    )
    data = get(h, "/budget")
    [change] = [x for x in data["changes"] if x["category_id"] == food]
    assert (change["from"], change["to"]) == ("200.00", "300.00")
    assert line(data["expense"]["lines"], food)["budget"] == "200.00"


def test_the_summary_shows_the_closing(h: Harness) -> None:
    """40 of food are spent and, with the accounts loaded only up to the 3rd, the usual 300 are
    still to come: 340 for a budget of 300."""
    post(h, "/budget/accept", {"token": get(h, "/budget")["token"]})
    food = category(h, "expense.food")
    data = get(h, "/")["budget"]
    assert (data["budget"], data["closing"], data["over"]) == ("1100.00", "1140.00", False)
    assert (data["worst"]["category_id"], data["worst"]["excess"]) == (food, "40.00")
    post(
        h,
        "/budget/lines",
        {"lines": [{"category_id": food, "direction": "expense", "amount": "1000"}]},
    )
    assert get(h, "/")["budget"]["worst"] is None


def test_without_a_budget_nothing_is_over_it(h: Harness) -> None:
    """A line accepted empty is only followed: no warning (16.3.2, a short history)."""
    token = get(h, "/budget")["token"]
    food = category(h, "expense.food")
    empty = {"category_id": food, "direction": "expense"}
    post(h, "/budget/accept", {"token": token, "lines": [empty]})
    data = line(get(h, "/budget/2025-06")["expense"]["lines"], food)
    assert (data["budget"], data["over"]) == ("0.00", False)
    assert "sin presupuesto" in h.call("admin", "GET", "/budget/2025-06").text


def test_old_pages_lead_to_the_month(h: Harness) -> None:
    client = h.clients["admin"]
    for path, target in (
        ("/forecast/actual?month=2025-05&section=applied", "/budget/2025-05?section=applied"),
        ("/forecast/actual", "/budget/2025-06"),
        ("/forecast/settle?item_id=1&due=2025-06-01", "/budget/2025-06?item_id=1&due=2025-06-01"),
    ):
        r = client.get(path, headers=ha_headers("admin"), follow_redirects=False)
        assert r.status_code == 303, (path, r.text)
        assert r.headers["location"] == "/api/hassio_ingress/abcDEF123" + target


def test_pages_render_without_inline_styles(h: Harness) -> None:
    food = category(h, "expense.food")
    for path in (
        "/budget",
        "/budget/2025-06",
        "/budget/2025-05",
        "/budget/2025-08",
        f"/budget/2025-06/category/{food}",
        "/budget/2025-06/category/0",
    ):
        for who in ("admin", "viewer"):
            r = h.call(who, "GET", path)
            assert r.status_code == 200, (path, r.text)
            assert "style=" not in r.text, path
    post(h, "/budget/accept", {"token": get(h, "/budget")["token"]})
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
    post(h, "/budget/accept", {"token": get(h, "/budget")["token"], "lines": []})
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
