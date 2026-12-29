"""What is received or paid before its date does not count twice in the forecast, and the notice
of a planned item that repeats a loan payment (1.0.1). Invented data."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.core.calc.cashflow import add_months, month_end
from app.core.types import MovementType
from app.db import models as m
from app.mqtt.snapshot import build_snapshot

from .conftest import Harness
from .test_category_suggestions import _created, post
from .test_value_date import _account, _get, _move

HTML = {"Accept": "text/html"}


def _item(h: Harness, due: date, **kw: Any) -> int:
    body = {
        "direction": "income", "name": "Nómina inventada", "amount": "2000.00",
        "currency": "EUR", "first_due": due.isoformat(), "recurrence": "none", **kw,
    }  # fmt: skip
    return _created(h, "/forecast/items", body)


def _end(h: Harness) -> Decimal:
    """The planned scenario at the end of the last month."""
    return Decimal(_get(h, "/forecast/scenarios.json")["points"][-1]["planned"])


def test_income_received_early_counts_once_when_linked(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account, due = _account(h), today + timedelta(days=5)
    _move(h, account, today - timedelta(days=20), "100.00")
    item = _item(h, due)
    assert _end(h) == 2100
    movement = _move(h, account, today, "2000.00")
    data = _get(h, "/forecast/scenarios.json")
    assert data["to_link"] == 1  # not linked yet: said on the screen
    assert "#links" in h.call("admin", "GET", "/forecast", headers=HTML).text
    link = {"item_id": item, "due": due.isoformat(), "movement_id": movement}
    assert post(h, "admin", "/forecast/links/apply", {"links": [link]}).status_code == 200
    data = _get(h, "/forecast/scenarios.json")
    assert data["to_link"] == 0 and _end(h) == 2100
    calendar = _get(h, "/forecast/calendar.json")
    assert calendar["totals"]["income"] == "0.00"
    [event] = [e for d in calendar["days"] for e in d["events"]]
    assert event["settled"] is True


def test_an_expense_paid_long_before_is_chosen_by_hand(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account, due = _account(h), today + timedelta(days=30)
    _move(h, account, today - timedelta(days=20), "1000.00")
    item = _item(h, due, direction="expense", name="Seguro inventado", amount="300.00")
    paid = _move(h, account, today - timedelta(days=1), "-280.00")
    other = _move(h, account, today - timedelta(days=1), "-5.00")
    income = _move(h, account, today - timedelta(days=1), "300.00")
    old = _move(h, account, today - timedelta(days=40), "-300.00")
    settings = _get(h, "/forecast/scenarios.json")
    assert settings["planned_expenses_horizon"] == "300.00"
    query = f"/forecast/links?item_id={item}&due={due}"
    options = _get(h, query)["settle"]
    assert [x["id"] for x in options["movements"]] == [paid, other]  # the closest amount first
    page = h.call("admin", "GET", query, headers=HTML).text
    assert page.count('/forecast/settle"') == 2
    link = f"/forecast/links?item_id={item}&amp;due={due}#settle"
    assert link in h.call("admin", "GET", "/forecast/items", headers=HTML).text
    key = {"item_id": item, "due": due.isoformat(), "movement_id": paid}
    assert h.call("viewer", "GET", query, headers=HTML).status_code == 403
    assert h.call("viewer", "POST", "/forecast/settle", json_body=key).status_code == 403
    for wrong in (
        {**key, "movement_id": income},
        {**key, "movement_id": old},
        {**key, "due": (due + timedelta(days=1)).isoformat()},
    ):
        r = post(h, "admin", "/forecast/settle", wrong)
        assert (r.status_code, r.json()["error"]) == (409, "E_LINK_NOT_ELIGIBLE"), wrong
    assert post(h, "admin", "/forecast/settle", key).status_code == 200
    data = _get(h, "/forecast/scenarios.json")
    assert data["planned_expenses_horizon"] == "0.00" and _end(h) == Decimal(data["liquidity"])
    assert Decimal(str(_get(h, "/")["planned_expenses_horizon"])) == 0
    assert build_snapshot(h.services.factory, today=lambda: today).planned_expenses_horizon == 0
    assert post(h, "admin", "/forecast/settle", {**key, "movement_id": other}).status_code == 409
    assert _get(h, query)["settle"]["linked"]["id"] == paid
    # undone, it is planned again
    applied = _get(h, f"/forecast/links?section=applied&to={due}")["links"]["rows"]
    assert post(h, "admin", f"/forecast/links/{applied[0]['id']}/undo", {}).status_code == 200
    assert _get(h, "/forecast/scenarios.json")["planned_expenses_horizon"] == "300.00"


def _loan(h: Harness, account: int, first: date) -> int:
    with h.services.factory.begin() as s:
        loan = m.Loan(
            name="Préstamo inventado", purpose=m.LoanPurpose.MORTGAGE, currency="EUR",
            principal=Decimal(1200), signed_on=add_months(first, -1), first_payment_on=first,
            n_payments=12, frequency=m.LoanFrequency.MONTHLY, system=m.LoanSystem.FRENCH,
            day_count=m.LoanDayCount.D30_360, rate_type=m.LoanRateType.FIXED,
            initial_rate_pct=Decimal(0), include_in_forecast=True, charge_account_id=account,
        )  # fmt: skip
        s.add(loan)
        s.flush()
        return loan.id


def test_a_loan_payment_made_early_is_not_paid_again(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account, due = _account(h), today + timedelta(days=3)
    _move(h, account, today - timedelta(days=20), "5000.00")
    loan = _loan(h, account, due)
    assert _get(h, "/forecast/scenarios.json")["planned_expenses_horizon"] == "1200.00"
    paid = _move(h, account, today, "-100.00")
    with h.services.factory.begin() as s:
        assert s.get(m.Movement, paid).type is MovementType.WITHDRAWAL  # type: ignore[union-attr]
        s.add(
            m.LoanPaymentLink(
                loan_id=loan,
                kind=m.LoanDueKind.INSTALLMENT,
                seq=1,
                due_on=due,
                movement_id=paid,
                status=m.LoanLinkStatus.APPLIED,
                principal=Decimal(100),
                interest=Decimal(0),
                fee=Decimal(0),
                created_by="user:1",
            )
        )
    data = _get(h, "/forecast/scenarios.json")
    assert data["planned_expenses_horizon"] == "1100.00"
    # the twelve of the loan, or eleven near the end of a month: the first one falls in the next
    # month and the last one after the twelve months of the forecast
    beyond = add_months(due, 11) > month_end(add_months(today, 11))
    assert _end(h) == 5000 - (1100 if beyond else 1200)
    dates = [d["date"] for d in _get(h, "/forecast/calendar.json")["days"]]
    assert due.isoformat() not in dates and add_months(due, 1).isoformat() in dates


def test_the_item_that_repeats_a_loan_payment(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account, due = _account(h), today + timedelta(days=3)
    loan = _loan(h, account, due)
    fields = {"direction": "expense", "amount": "100.00", "recurrence": "monthly"}
    item = _item(h, due, name="Cuota a mano", **fields)
    expected = [
        {
            "loan_id": loan,
            "loan_name": "Préstamo inventado",
            "item_id": item,
            "item_name": "Cuota a mano",
        }
    ]
    assert _get(h, "/forecast/scenarios.json")["loan_duplicates"] == expected
    assert _get(h, "/forecast/items")["loan_duplicates"] == expected
    for path in ("/forecast", "/forecast/items"):
        page = h.call("admin", "GET", path, headers=HTML).text
        assert page.count("data-loan-duplicate") == 1
        assert f"/forecast/items#planned-{item}" in page
        assert f'/forecast/items/{item}/deactivate"' in page
    viewer = h.call("viewer", "GET", "/forecast", headers=HTML).text
    assert "data-loan-duplicate" in viewer and "/deactivate" not in viewer
    # only in the forecast: the loans say nothing
    assert "W_LOAN_PLANNED_DUPLICATE" not in str(_get(h, "/loans"))
    assert "W_LOAN_PLANNED_DUPLICATE" not in str(_get(h, f"/loans/{loan}"))
    pair = {"loan_id": loan, "item_id": item}
    path = "/forecast/loan-duplicates/distinct"
    assert h.call("viewer", "POST", path, json_body=pair).status_code == 403
    assert post(h, "admin", path, {**pair, "loan_id": 999}).status_code == 404
    assert post(h, "admin", path, {**pair, "item_id": 999}).status_code == 404
    assert post(h, "admin", path, pair).status_code == 200
    assert _get(h, "/forecast/scenarios.json")["loan_duplicates"] == []
    [row] = _get(h, "/forecast/items")["items"]
    assert row["distinct_loans"] == [{"loan_id": loan, "loan_name": "Préstamo inventado"}]
    assert post(h, "admin", "/forecast/loan-duplicates/restore", pair).status_code == 200
    assert _get(h, "/forecast/items")["loan_duplicates"] == expected
    assert post(h, "admin", f"/forecast/items/{item}/deactivate", {}).status_code == 200
    data = _get(h, "/forecast/scenarios.json")
    assert data["loan_duplicates"] == [] and data["planned_expenses_horizon"] == "1200.00"


def test_a_new_item_does_not_inherit_the_answer_of_a_deleted_one(ingress: Harness) -> None:
    h = ingress
    due = h.services.today() + timedelta(days=3)
    loan = _loan(h, _account(h), due)
    fields = {"direction": "expense", "amount": "100.00", "recurrence": "monthly"}
    item = _item(h, due, name="Primera", **fields)
    pair = {"loan_id": loan, "item_id": item}
    assert post(h, "admin", "/forecast/loan-duplicates/distinct", pair).status_code == 200
    assert post(h, "admin", f"/forecast/items/{item}/delete", {}).status_code == 200
    again = _item(h, due, name="Segunda", **fields)
    assert again == item  # SQLite gives the id again
    [found] = _get(h, "/forecast/items")["loan_duplicates"]
    assert found["item_name"] == "Segunda"


def test_what_is_pending_has_no_deviation(ingress: Harness) -> None:
    h = ingress
    today = h.services.today()
    account = _account(h)
    pending = _item(h, today, name="Pendiente", direction="expense", amount="50.00")
    linked = _item(h, today, name="Enlazada", direction="expense", amount="40.00")
    paid = _move(h, account, today, "-42.00")
    key = {"item_id": linked, "due": today.isoformat(), "movement_id": paid}
    assert post(h, "admin", "/forecast/settle", key).status_code == 200
    data = _get(h, f"/forecast/links?month={today:%Y-%m}")["planned"]
    assert {x["item_id"]: x["diff"] for x in data["lines"]} == {pending: None, linked: "2.00"}
    assert data["totals"]["expense"] == {"planned": "90.00", "actual": "42.00", "diff": "2.00"}
    assert data["totals"]["net"]["diff"] == "-2.00" and data["pending"] == 1
