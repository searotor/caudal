"""The three loan previews (SPEC 9, criterion 12 of 8c). Invented loan and amounts."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import MetaData

from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from tests.api.conftest import Harness, build_harness

JSON = {"Accept": "application/json"}


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def h(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", request.param)
    yield harness
    harness.services.engine.dispose()


def post(h: Harness, path: str, body: Any = None, *, who: str = "admin", status: int = 200) -> Any:
    response = h.call(who, "POST", path, json_body=body or {}, headers=dict(JSON))
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def get(h: Harness, path: str) -> Any:
    response = h.call("admin", "GET", path, headers=dict(JSON))
    assert response.status_code == 200, (path, response.text)
    return response.json()


def terms(h: Harness, **changes: Any) -> dict[str, Any]:
    first = add_months(h.services.today().replace(day=1), -5)
    return {
        "name": "Invented mortgage",
        "purpose": "mortgage",
        "currency": "EUR",
        "principal": "100000.00",
        "signed_on": str(add_months(first, -1)),
        "first_payment_on": str(first),
        "n_payments": 240,
        "frequency": "monthly",
        "system": "french",
        "rate_type": "variable",
        "initial_rate_pct": "3",
        "spread_pct": "1",
        "fixed_months": 12,
        "review_months": 12,
        "cap_pct": "4.5",
        **changes,
    }


def dump(h: Harness) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table but the sessions (a request may refresh them)."""
    tables = MetaData()
    tables.reflect(h.services.engine)
    with h.services.engine.connect() as c:
        return {
            name: sorted((tuple(r) for r in c.execute(table.select())), key=repr)
            for name, table in tables.tables.items()
            if name not in ("user_session", "ha_user", "app_user")
        }


def review_date(h: Harness) -> str:
    first = add_months(h.services.today().replace(day=1), -5)
    return str(add_months(first, 11))


def test_previews_write_nothing_and_match_what_is_saved(h: Harness) -> None:
    before = dump(h)
    shown = post(h, "/loans/preview", terms(h))
    assert dump(h) == before
    assert shown["installments"] == 240 and shown["rate_pct"] == "3.0000"
    assert shown["link_conflicts"] == [] and shown["currency"] == "EUR"

    loan = post(h, "/loans", terms(h), status=201)["id"]
    saved = get(h, f"/loans/{loan}/schedule.json")
    first = saved["installments"][0]
    for name in ("due", "payment", "interest", "principal", "balance_after"):
        assert shown["first"][name] == first[name], name
    assert shown["total_interest"] == saved["totals"]["interest"]
    assert shown["last_due"] == saved["installments"][-1]["due"]
    # editing: the loan itself does not clash by name
    edited = post(h, "/loans/preview", terms(h, loan_id=loan, n_payments=200))
    assert edited["installments"] == 200

    before = dump(h)
    rate = {"effective_from": review_date(h), "kind": "index", "value_pct": "5"}
    review = post(h, f"/loans/{loan}/rates/preview", rate)
    assert dump(h) == before
    assert (review["index_pct"], review["spread_pct"]) == ("5.0000", "1.0000")
    assert (review["raw_rate_pct"], review["rate_pct"]) == ("6.0000", "4.5000")
    assert review["caps_applied"] == ["ceiling"]
    assert review["total_interest_before"] == saved["totals"]["interest"]

    rid = post(h, f"/loans/{loan}/rates", rate, status=201)["id"]
    revised = get(h, f"/loans/{loan}/schedule.json")
    assert revised["totals"]["interest"] == review["total_interest_after"]
    again = post(h, f"/loans/{loan}/rates/preview", {**rate, "rid": rid, "value_pct": "2"})
    assert again["rate_pct"] == "3.0000" and again["caps_applied"] == []

    before = dump(h)
    prepayment = {
        "kind": "prepayment",
        "on_date": str(add_months(h.services.today().replace(day=1), 10)),  # no review
        "amount": "10000.00",
        "mode": "reduce_term",
    }
    event = post(h, f"/loans/{loan}/events/preview", prepayment)
    assert dump(h) == before
    assert event["diff"]["installments"] < 0 and event["diff"]["months"] < 0
    assert event["diff"]["payment"] == "0.00"
    assert event["diff"]["interest"].startswith("-")
    lower = post(h, f"/loans/{loan}/events/preview", {**prepayment, "mode": "reduce_payment"})
    assert lower["diff"]["installments"] == 0 and lower["diff"]["payment"].startswith("-")

    eid = post(h, f"/loans/{loan}/events", prepayment, status=201)["id"]
    stored = get(h, f"/loans/{loan}/schedule.json")
    assert stored["installments"][-1]["due"] == event["after"]["last_due"]
    edit = post(h, f"/loans/{loan}/events/preview", {**prepayment, "eid": eid})
    assert edit["before"] == event["before"] and edit["after"] == event["after"]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"principal": "100.001"}, "E_LOAN_AMOUNT_SCALE"),
        ({"system": "us_fixed"}, "E_LOAN_SYSTEM_PARAMS"),
        ({"charge_account_id": 999}, "E_LOAN_ACCOUNT"),
        ({"n_payments": 601}, None),
    ],
)
def test_the_preview_refuses_what_the_save_refuses(
    h: Harness, changes: dict[str, Any], code: str | None
) -> None:
    preview = post(h, "/loans/preview", terms(h, **changes), status=400)
    save = post(h, "/loans", terms(h, **changes), status=400)
    assert preview["error"] == save["error"]
    if code is not None:
        assert preview["error"] == code


def test_rate_and_event_errors_and_levels(h: Harness) -> None:
    loan = post(h, "/loans", terms(h), status=201)["id"]
    bad_date = {"effective_from": "2001-01-02", "kind": "index", "value_pct": "1"}
    for path in ("rates/preview", "rates"):
        assert post(h, f"/loans/{loan}/{path}", bad_date, status=400)["error"] == "E_LOAN_RATE_DATE"
    wrong = {"kind": "grace", "on_date": review_date(h), "amount": "1", "periods": 3}
    for path in ("events/preview", "events"):
        answer = post(h, f"/loans/{loan}/{path}", wrong, status=400)
        assert answer["error"] == "E_LOAN_EVENT_CONFLICT"
    rate = {"effective_from": review_date(h), "kind": "index", "value_pct": "1"}
    post(h, "/loans/999/rates/preview", rate, status=404)
    post(h, f"/loans/{loan}/rates/preview", {**rate, "extra": 1}, status=400)

    grace = {"kind": "grace", "on_date": review_date(h), "periods": 3}
    bodies = {
        "/loans/preview": terms(h, name="Another"),
        f"/loans/{loan}/rates/preview": rate,
        f"/loans/{loan}/events/preview": grace,
    }
    for path, body in bodies.items():
        post(h, path, body, who="viewer")
        assert post(h, path, body, who="guest", status=403)["error"] == "E_FORBIDDEN"
        refused = h.call("viewer", "POST", path, json_body=body, csrf=False, headers=dict(JSON))
        assert refused.status_code == 403


def test_a_self_build_mortgage_with_grace_and_phased_disbursements(h: Harness) -> None:
    """0.1.0.dev10: an interest-only period set when creating, and disbursements on any day."""
    body = terms(h, rate_type="fixed", spread_pct=None, fixed_months=None, review_months=None,
                 cap_pct=None, initial_grace=12)  # fmt: skip
    shown = post(h, "/loans/preview", body)
    assert shown["installments"] == 240
    loan = post(h, "/loans", body, status=201)["id"]
    saved = get(h, f"/loans/{loan}/schedule.json")
    assert [e["kind"] for e in saved["events"]] == ["grace"]
    assert all(x["grace"] for x in saved["installments"][:12])
    assert not saved["installments"][12]["grace"]
    # a disbursement in the middle of the third period: 40 000 of the 100 000
    second_due = saved["installments"][1]["due"]
    day = str(date.fromisoformat(second_due) + timedelta(days=10))
    disbursement = {"kind": "disbursement", "on_date": day, "amount": "40000.00"}
    preview = post(h, f"/loans/{loan}/events/preview", disbursement)
    assert preview["kind"] == "disbursement" and preview["after_seq"] == 2
    post(h, f"/loans/{loan}/events", disbursement, status=201)
    after = get(h, f"/loans/{loan}/schedule.json")
    assert after["totals"]["disbursed"] == "40000.00" and after["totals"]["prepaid"] == "0.00"
    assert after["installments"][0]["balance_after"] == "60000.00"  # owed from the signing
    assert after["installments"][2]["balance_after"] == "100000.00"
    assert after["installments"][-1]["due"] == saved["installments"][-1]["due"]  # same end
    for bad in (
        {**disbursement, "mode": "reduce_term"},
        {**disbursement, "periods": 2},
        {"kind": "disbursement", "on_date": day},  # no amount
    ):
        post(h, f"/loans/{loan}/events/preview", bad, status=400)
    page = h.call("admin", "GET", f"/loans/{loan}")
    assert page.status_code == 200 and 'value="disbursement"' in page.text


def test_an_old_mortgage_paid_on_the_last_day_of_each_month(h: Harness) -> None:
    """0.1.0.dev10: payments at the end of the month, signed years ago, with an interest-only
    start, phased disbursements and two changes of a fixed rate. Invented loan."""
    body = terms(h, signed_on="2019-03-12", first_payment_on="2019-03-31", n_payments=300,
                 rate_type="fixed", initial_rate_pct="1.2", spread_pct=None, fixed_months=None,
                 review_months=None, cap_pct=None, initial_grace=20, month_end=True)  # fmt: skip
    loan = post(h, "/loans", body, status=201)["id"]
    saved = get(h, f"/loans/{loan}/schedule.json")
    dues = [x["due"] for x in saved["installments"]]
    assert dues[:3] == ["2019-03-31", "2019-04-30", "2019-05-31"]
    assert "2020-02-29" in dues and dues[-1] == "2044-02-29"
    assert all(x["grace"] for x in saved["installments"][:20])
    disbursement = {"kind": "disbursement", "on_date": "2019-09-17", "amount": "30000.00"}
    post(h, f"/loans/{loan}/events", disbursement, status=201)
    for on, value in (("2021-08-31", "1.1"), ("2023-08-31", "1.15")):
        post(h, f"/loans/{loan}/rates", {"effective_from": on, "kind": "rate", "value_pct": value},
             status=201)  # fmt: skip
    after = get(h, f"/loans/{loan}/schedule.json")
    rates = {x["due"]: x["rate"] for x in after["installments"]}
    assert (rates["2021-08-31"], rates["2021-09-30"]) == ("1.2000", "1.1000")  # from the next one
    assert rates["2023-09-30"] == "1.1500"
    assert after["installments"][-1]["due"] == "2044-02-29"
    assert after["installments"][-1]["balance_after"] == "0.00"
    # a rate on a day that is not a payment date of the month-end grid is refused
    post(h, f"/loans/{loan}/rates", {"effective_from": "2023-09-28", "kind": "rate",
                                      "value_pct": "1"}, status=400)  # fmt: skip
    page = h.call("admin", "GET", f"/loans/{loan}")
    assert page.status_code == 200
    assert 'name="month_end" data-bool checked' in page.text  # the edit form keeps it


def test_a_day_count_for_the_grace_set_on_an_existing_loan(h: Harness) -> None:
    """0.1.0.dev12: changing it later keeps the disbursements and the rate entries."""
    body = terms(h, signed_on="2020-01-15", first_payment_on="2020-01-31", n_payments=120,
                 rate_type="fixed", initial_rate_pct="1.2", spread_pct=None, fixed_months=None,
                 review_months=None, cap_pct=None, initial_grace=6, month_end=True)  # fmt: skip
    loan = post(h, "/loans", body, status=201)["id"]
    post(h, f"/loans/{loan}/events",
         {"kind": "disbursement", "on_date": "2020-02-10", "amount": "20000.00"}, status=201)  # fmt: skip
    post(h, f"/loans/{loan}/rates", {"effective_from": "2021-06-30", "kind": "rate",
                                      "value_pct": "1.1"}, status=201)  # fmt: skip
    before = get(h, f"/loans/{loan}/schedule.json")
    edit = {k: v for k, v in body.items() if k != "initial_grace"}
    post(h, f"/loans/{loan}", {**edit, "grace_day_count": "act_360"})
    after = get(h, f"/loans/{loan}/schedule.json")
    assert [e["kind"] for e in after["events"]] == [e["kind"] for e in before["events"]]
    first, second = (x["installments"] for x in (before, after))
    # February 2020 has 29 days: actual/360 gives another interest than a 30/360 month
    assert second[1]["interest"] != first[1]["interest"]
    assert all(x["grace"] for x in second[:6]) and not second[6]["grace"]
    assert second[7]["rate"] == first[7]["rate"]
    assert get(h, f"/loans/{loan}")["grace_day_count"] == "act_360"
    post(h, f"/loans/{loan}", {**edit, "grace_day_count": None})
    assert get(h, f"/loans/{loan}/schedule.json")["installments"] == first
    post(h, f"/loans/{loan}", {**edit, "grace_day_count": "act_999"}, status=400)
