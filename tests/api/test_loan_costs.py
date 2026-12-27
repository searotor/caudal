"""The fees and expenses of a loan with their movements (SPEC 16.3.13). Every loan, account and
amount is invented; the figures are worked out by hand."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.cashflow.counted import load_counted
from app.db import models as m
from tests.api.conftest import Harness
from tests.api.extra_book import JSON, get_json, harness_at_today
from tests.api.test_advances import post, put
from tests.api.test_loan_events import (
    LATER,
    SIGNED,
    choose,
    disburse,
    events,
    figures,
    loan_b,
    month,
    new_account,
    new_loan,
    repay,
    states,
    terms,
    undo,
)
from tests.web.pagecheck import check_page

APPRAISAL = date(2024, 5, 15)
NOTARY = date(2024, 6, 10)


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    """Today is 2025-04-10. The pages are in English."""
    found = harness_at_today(tmp_path)
    speak(found, "en")
    return found


def speak(h: Harness, locale: str) -> None:
    h.services.default_locale = locale
    with h.services.factory.begin() as s:
        s.merge(m.Setting(key="default_locale", value=json.dumps(locale)))
        for user in s.scalars(select(m.AppUser)):
            user.locale = m.Locale(locale)


@pytest.fixture
def account(h: Harness) -> int:
    return new_account(h, "Current")


def add_cost(
    h: Harness, loan: str, kind: str, on: date, amount: str, status: int = 201, **more: Any
) -> Any:
    body = {"kind": kind, "on_date": str(on), "amount": amount, **more}
    found = post(h, f"{loan}/costs", body, status=status)
    return found["id"] if status == 201 else found


def costs(h: Harness, loan: str) -> dict[int, dict[str, Any]]:
    return {c["id"]: c for c in get_json(h, f"{loan}/costs.json")["costs"]}


def link_cost(h: Harness, loan: str, cost: int, *movements: int, status: int = 200) -> Any:
    body = {"movement_ids": list(movements)}
    return post(h, f"{loan}/costs/{cost}/link", body, status=status)


def fee_of(h: Harness, movement: int) -> tuple[Decimal | None, Decimal | None]:
    """(principal, fee) stored in the link of an entry."""
    with h.services.factory() as s:
        row = s.scalars(
            select(m.LoanPaymentLink).where(
                m.LoanPaymentLink.movement_id == movement, m.LoanPaymentLink.status == "applied"
            )
        ).one()
        return row.principal, row.fee


def total(h: Harness, loan: str) -> dict[str, tuple[str, str]]:
    found = get_json(h, f"{loan}/costs.json")["total"]
    return {k: (v["until_today"], v["expected"]) for k, v in found.items()}


# --------------------------------------------------------------------- the example


def net_changes(h: Harness, holder: int | None = None) -> dict[str, Decimal]:
    """The change of the net worth in May (from nothing) and June of 2024."""
    of = "" if holder is None else f"&holder={holder}"
    points = get_json(h, f"/charts/networth/series.json?range=all{of}")["points"]
    net = {p["date"]: Decimal(p["net"]) for p in points}
    may, june = net["2024-05-31"], net["2024-06-30"]
    return {"2024-05": may, "2024-06": june - may}


@pytest.mark.parametrize(
    ("currency", "rate"), [("EUR", Decimal(1)), ("USD", Decimal("0.8"))], ids=["EUR", "USD"]
)
def test_the_example(h: Harness, currency: str, rate: Decimal) -> None:
    """3.af. 100 000 signed on 1 June. An appraisal of 300 charged on 15 May, an opening fee of
    1 000 that the bank keeps, a notary of 600 charged on 10 June and an entry of 99 000.

    May: expenses 300, net worth -300. June: expenses 1 000 + 600 = 1 600, of them 1 000 as bank
    fees; net worth 99 000 - 100 000 - 600 = -1 600. In dollars at 1,25 for each euro, 0,8 times
    as much. With two holders, half for each."""
    account = new_account(h, "Current")
    with h.services.factory.begin() as s:
        holders = [
            m.Holder(display_name=f"Invented holder {n}", sensor_slug=f"h{n}") for n in (1, 2)
        ]
        s.add_all(holders)
        s.flush()
        people = [x.id for x in holders]
        s.get_one(m.Account, account).currency = currency
        s.add_all(
            m.AccountHolder(account_id=account, holder_id=i, share_pct=Decimal(50)) for i in people
        )
        legal = m.Category(kind=m.CategoryKindEnum.EXPENSE, name="Invented paperwork")
        s.add(legal)
        s.flush()
        paperwork = legal.id
        fees = s.scalars(
            select(m.Category.id).where(m.Category.system_key == "expense.bank_fees")
        ).one()
        s.add(m.FxRate(currency="USD", on_date=date(2020, 1, 1), per_eur=Decimal("1.25"),
                       source=m.FxSource.MANUAL))  # fmt: skip
    shares = [{"holder_id": i, "share_pct": "50"} for i in people]
    loan = new_loan(h, account, opening_fee="1000", currency=currency, holders=shares)
    [opening] = costs(h, loan)
    appraisal = add_cost(h, loan, "appraisal", APPRAISAL, "300")
    notary = add_cost(h, loan, "notary", NOTARY, "600", detail="Invented deed")
    in_loan: dict[str, Any] = {"currency": currency}
    put(h, account, APPRAISAL, "-300", "Invented appraisal", **in_loan)
    put(h, account, NOTARY, "-600", "Invented notary", **in_loan, category_id=paperwork,
        category_source=m.CategorySource.MANUAL)  # fmt: skip
    entry = put(h, account, SIGNED, "99000", "Invented entry", **in_loan)
    assert month(h, "2024-06") == (99000 * rate, 600 * rate)
    changes = net_changes(h)

    # the entry came without the opening fee, and that is said before accepting
    [event] = events(h, loan).values()
    assert (event["state"], event["opening_fee"], event["missing"]) == ("proposed", opening, None)
    assert event["movements"][0]["split"] == {
        "principal": "100000.00", "interest": "0.00", "fee": "1000.00",
    }  # fmt: skip
    assert "arrived without the opening fee" in h.call("admin", "GET", loan).text
    body = {"movement_ids": [entry], "opening_fee": opening}
    post(h, f"{loan}/events/0/link", body)
    assert fee_of(h, entry) == (100000, 1000)
    [event] = events(h, loan).values()
    assert (event["withheld"], event["missing"]) == ("1000.00", None)
    for cost in (appraisal, notary):
        found = costs(h, loan)[cost]
        assert found["state"] == "proposed"
        link_cost(h, loan, cost, *(x["id"] for x in found["movements"]))

    assert month(h, "2024-05") == (0, 300 * rate)
    assert month(h, "2024-06") == (0, 1600 * rate)
    by_category = get_json(h, "/cashflow/2024-06")["stats"]["expense_by_category"]
    assert Decimal(by_category[str(fees)]) == 1000 * rate
    assert Decimal(by_category[str(paperwork)]) == 600 * rate
    # income less expenses is the change of the net worth, that the links have not moved
    assert changes == net_changes(h) == {"2024-05": -300 * rate, "2024-06": -1600 * rate}
    for person in people:
        half = {"2024-05": -150 * rate, "2024-06": -800 * rate}
        assert net_changes(h, person) == half
        report = get_json(h, f"/reports/breakdown.json?period=year&ref=2024&holder={person}")
        assert Decimal(report["expense"]["total"]) in (1900 * rate, 950 * rate)
    assert Decimal(get_json(h, "/")["liquidity"]) == 98100 * rate
    assert total(h, loan)["expenses"] == ("1900.00", "0.00")

    listed = {x["id"]: x for x in get_json(h, "/movements?counted=1")["items"]}
    assert Decimal(listed[entry]["counted_amount"]) == -1000
    found = get_json(h, f"/movements?category={fees}")
    assert [x["id"] for x in found["items"]] == [entry]


def test_the_opening_fee_is_not_taken_for_granted(h: Harness, account: int) -> None:
    """Accepting without saying so, or with a fee that is not that one, does not convert it."""
    loan = new_loan(h, account, opening_fee="1000")
    other = add_cost(h, loan, "notary", SIGNED, "1000")
    [opening] = [i for i, c in costs(h, loan).items() if c["kind"] == "opening_fee"]
    entry = put(h, account, SIGNED, "99000", "Entry")
    for wrong in (other, 999):
        body = {"movement_ids": [entry], "opening_fee": wrong}
        r = post(h, f"{loan}/events/0/link", body, status=409)
        assert r["error"] == "E_LOAN_LINK_STALE"
    post(h, f"{loan}/costs/{opening}", cost_body("opening_fee", SIGNED, "999.98"))
    body = {"movement_ids": [entry], "opening_fee": opening}
    assert post(h, f"{loan}/events/0/link", body, status=409)["error"] == "E_LOAN_LINK_STALE"
    choose(h, loan, 0, entry)
    assert events(h, loan)[0]["missing"] == "1000.00"
    assert costs(h, loan)[opening]["state"] == "free"
    assert fee_of(h, entry) == (99000, 0)


def test_all_the_disbursements_at_once_with_the_opening_fee(h: Harness, account: int) -> None:
    loan = new_loan(h, account, opening_fee="1000")
    seq = disburse(h, loan, LATER, "30000")["id"]
    add_cost(h, loan, "appraisal", LATER, "250", withheld_from=seq)
    first = put(h, account, SIGNED, "69000", "First entry")
    second = put(h, account, LATER, "29750", "Second entry")  # 30 000 - 250
    page = h.call("admin", "GET", loan)
    check_page(page)
    assert "In one of them the money arrived without the opening fee" in page.text
    assert post(h, f"{loan}/disbursements/link")["applied"] == 2
    assert fee_of(h, first) == (70000, 1000) and fee_of(h, second) == (30000, 250)
    assert {c["state"] for c in costs(h, loan).values()} == {"withheld"}
    assert (month(h, "2024-06"), month(h, "2024-09")) == ((0, 1000), (0, 250))
    # undone, the fee is still written as taken out, and nothing counts
    undo(h, loan, 0)
    assert month(h, "2024-06") == (69000, 0)
    assert [c["disbursement"]["linked"] for c in costs(h, loan).values()] == [False, True]


def cost_body(kind: str, on: date, amount: str, **more: Any) -> dict[str, Any]:
    return {"kind": kind, "on_date": str(on), "amount": amount, **more}


# --------------------------------------------------------------------- taken out


def test_each_change_counts_again(h: Harness, account: int) -> None:
    """3.ah, and that adding, changing or removing recomputes the link: 99 000 of 100 000 in two
    entries. The debt and the schedule never move (3.ai)."""
    loan = new_loan(h, account)
    main = put(h, account, SIGNED, "60000", "Entry")
    rest = put(h, account, SIGNED + timedelta(days=2), "39000", "Entry")
    choose(h, loan, 0, main, rest)
    schedule, net = get_json(h, f"{loan}/schedule.json"), get_json(h, "/networth")

    def now() -> tuple[Decimal, str | None, str | None]:
        """(expense of June, left to explain, counted when it is less than what is written)."""
        assert get_json(h, f"{loan}/schedule.json") == schedule
        assert get_json(h, "/networth") == net
        [event] = events(h, loan).values()
        assert fee_of(h, rest) == (39000, 0)
        principal, fee = fee_of(h, main)
        assert principal is not None and fee is not None and principal - fee == 60000
        assert month(h, "2024-06") == (0, fee)
        return fee, event["missing"], event.get("counted")

    assert now() == (0, "1000.00", None)
    a = add_cost(h, loan, "opening_fee", SIGNED, "400", withheld_from=0)
    assert now() == (400, "600.00", None)
    # the page of what is missing has it written
    form = get_json(h, f"{loan}/costs/new?withheld_from=0")
    assert form["cost"] == {"on_date": str(SIGNED), "withheld_from": 0, "amount": "600.00"}
    b = add_cost(h, loan, "taxes", SIGNED, "600", withheld_from=0)
    assert now() == (1000, None, None)
    post(h, f"{loan}/costs/{b}", cost_body("taxes", SIGNED, "1100", withheld_from=0))
    assert now() == (1000, None, "1000.00")
    assert {c["disbursement"]["counted"] for c in costs(h, loan).values()} == {"1000.00"}
    # and the total of the loan has what counts, not the 1500 written
    assert total(h, loan)["expenses"][0] == "1000.00"
    assert "Counts only in part" in h.call("viewer", "GET", loan).text
    post(h, f"{loan}/costs/{b}/delete")
    assert now() == (400, "600.00", None)
    post(h, f"{loan}/costs/{a}", cost_body("opening_fee", SIGNED, "400"))  # a charge apart
    assert now() == (0, "1000.00", None)


def test_a_disbursement_with_expenses_stays(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    seq = disburse(h, loan, LATER, "30000")["id"]
    cost = add_cost(h, loan, "notary", LATER, "100", withheld_from=seq)
    grace = {"kind": "grace", "on_date": "2024-10-01", "periods": 3}
    for path, body in (
        (f"{loan}/events/{seq}/delete", {}),
        (f"{loan}/events/{seq}", grace),
        (f"{loan}/events/preview", {**grace, "eid": seq}),
    ):
        assert post(h, path, body, status=409)["error"] == "E_LOAN_EVENT_HAS_COSTS"
    changed = {"kind": "disbursement", "on_date": str(LATER), "amount": "20000"}
    post(h, f"{loan}/events/{seq}", changed)  # its amount and its date do change
    post(h, f"{loan}/costs/{cost}/delete")
    post(h, f"{loan}/events/{seq}/delete")


def test_the_initial_disbursement_that_is_gone(h: Harness, account: int) -> None:
    """The entered ones reach the whole loan. Not linked, its expenses become charged apart, and
    it is told before and after; linked, the change is refused."""
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "opening_fee", SIGNED, "500", withheld_from=0)
    entry = put(h, account, SIGNED, "99500", "Entry")
    body = {"kind": "disbursement", "on_date": str(LATER), "amount": "100000"}
    choose(h, loan, 0, entry)
    r = post(h, f"{loan}/events", body, status=409)
    assert r["error"] == "E_LOAN_LINK_CONFLICT"
    assert costs(h, loan)[cost]["withheld_from"] == 0
    undo(h, loan, 0)
    assert post(h, f"{loan}/events/preview", body)["warnings"] == ["W_LOAN_COSTS_CHARGED"]
    assert costs(h, loan)[cost]["withheld_from"] == 0
    assert post(h, f"{loan}/events", body, status=201)["warnings"] == ["W_LOAN_COSTS_CHARGED"]
    assert costs(h, loan)[cost]["withheld_from"] is None

    # the same by lowering the amount of the loan
    second = new_loan(h, account, name="Another invented loan")
    disburse(h, second, LATER, "30000")
    cost = add_cost(h, second, "opening_fee", SIGNED, "500", withheld_from=0)
    less = terms(account, name="Another invented loan", principal="30000")
    shown = post(h, "/loans/preview", {**less, "loan_id": int(second.rsplit("/", 1)[1])})
    assert shown["warnings"] == ["W_LOAN_COSTS_CHARGED"]
    assert post(h, second, less)["warnings"] == ["W_LOAN_COSTS_CHARGED"]
    assert costs(h, second)[cost]["withheld_from"] is None
    # there is nothing to take it out of any more
    r = add_cost(h, second, "notary", SIGNED, "5", withheld_from=0, status=409)
    assert r["error"] == "E_LOAN_LINK_STALE"
    assert "warnings" not in post(h, second, less)


# --------------------------------------------------------------------- charged apart


def test_linking_a_charge_changes_no_figure(h: Harness, account: int) -> None:
    """3.ag, and 3.ai: neither linking nor undoing. Only the list of expenses says so."""
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "agency", NOTARY, "250")
    advance = put(h, account, NOTARY - timedelta(days=5), "-400", "Invented agency")
    refund = put(h, account, NOTARY + timedelta(days=20), "150", "Invented agency")
    paths = (loan, f"{loan}/schedule.json", f"{loan}/events.json")
    before = figures(h, *paths)
    link_cost(h, loan, cost, advance, refund)
    after = figures(h, *paths)
    for row in after["/movements?counted=1"]["items"]:
        assert row.pop("loan_cost", None) == (1 if row["id"] in (advance, refund) else None)
    assert after == before
    found = costs(h, loan)[cost]
    assert (found["paid"], found.get("difference")) == ("250.00", None)
    assert all(x["counts"] for x in found["movements"])
    pending = get_json(h, "/movements?uncategorized=1")["items"]
    assert {advance, refund} <= {x["id"] for x in pending}
    page = h.call("admin", "GET", "/movements")
    check_page(page)
    assert f"{loan}#tab-costs" in page.text
    post(h, f"{loan}/costs/{cost}/undo")
    assert figures(h, *paths) == before
    assert post(h, f"{loan}/costs/{cost}/undo", status=404)["error"] == "E_LOAN_LINK_NOT_FOUND"


def test_the_difference_with_what_was_paid(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    charge = put(h, account, NOTARY, "-612.5", "Invented notary")
    assert costs(h, loan)[cost]["state"] == "free"
    link_cost(h, loan, cost, charge)
    found = costs(h, loan)[cost]
    assert (found["amount"], found["paid"], found["difference"]) == ("600.00", "612.50", "12.50")
    assert total(h, loan)["expenses"] == ("612.50", "0.00")
    check_page(h.call("admin", "GET", loan))
    post(h, f"{loan}/costs/{cost}/use-paid")
    found = costs(h, loan)[cost]
    assert (found["amount"], found.get("difference")) == ("612.50", None)
    # the movement is not locked: the difference is seen
    body = {
        "account_id": account, "type": "withdrawal", "trade_date": str(NOTARY),
        "amount": "-600", "currency": "EUR",
    }  # fmt: skip
    post(h, f"/movements/{charge}", body)
    assert costs(h, loan)[cost]["difference"] == "-12.50"
    # only what is a payment can be used
    refund = put(h, account, NOTARY, "50", "Invented refund")
    link_cost(h, loan, cost, refund)
    r = post(h, f"{loan}/costs/{cost}/use-paid", status=409)
    assert r["error"] == "E_LOAN_LINK_STALE"
    # without the movement there is no link
    with h.services.factory.begin() as s:
        s.delete(s.get_one(m.Movement, refund))
    h.services.data_changed()
    assert costs(h, loan)[cost]["state"] == "free"


def test_a_movement_that_no_longer_counts(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    charge = put(h, account, NOTARY, "-600", "Invented notary")
    link_cost(h, loan, cost, charge)
    text = "This movement no longer counts as an expense"
    assert text not in h.call("viewer", "GET", loan).text
    other = put(h, new_account(h, "Savings"), NOTARY, "600", "The other side")
    post(h, "/transfers/pair", {"first_id": charge, "second_id": other})
    assert costs(h, loan)[cost]["movements"][0]["counts"] is False
    assert text in h.call("viewer", "GET", loan).text


def test_choosing_the_charges(h: Harness, account: int) -> None:
    """Of any account, up to 60 days away, up to 10, charges and refunds; one use for each."""
    other = new_account(h, "Savings")
    loan = new_loan(h, None)  # without a charge account nothing is proposed
    cost = add_cost(h, loan, "agency", NOTARY, "100")
    second = add_cost(h, loan, "taxes", NOTARY, "100")
    a = put(h, account, NOTARY + timedelta(days=60), "-150", "First")
    b = put(h, other, NOTARY - timedelta(days=60), "50", "Second")
    far = put(h, other, NOTARY + timedelta(days=61), "-100", "Too far")
    dollars = put(h, account, NOTARY, "-100", "Dollars", currency="USD")
    assert costs(h, loan)[cost]["state"] == "free"
    shown = get_json(h, f"{loan}/costs/{cost}/movements")
    assert {x["id"] for x in shown["movements"]} == {a, b}
    check_page(h.call("admin", "GET", f"{loan}/costs/{cost}/movements"))
    for wrong in (far, dollars):
        r = link_cost(h, loan, cost, a, wrong, status=409)
        assert r["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    link_cost(h, loan, cost, a, b)
    assert link_cost(h, loan, second, a, status=409)["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    link_cost(h, loan, cost, b)  # the set is replaced
    link_cost(h, loan, second, a)
    shown = get_json(h, f"{loan}/costs/{cost}/movements")["movements"]
    assert [(x["id"], x["chosen"]) for x in shown] == [(b, True)]
    # it has its own charges: it cannot be written as taken out of a disbursement as well
    body = cost_body("agency", NOTARY, "100", withheld_from=0)
    r = post(h, f"{loan}/costs/{cost}", body, status=409)
    assert r["error"] == "E_LOAN_COST_HAS_MOVEMENTS"
    post(h, f"{loan}/costs/{cost}/undo")
    post(h, f"{loan}/costs/{cost}", body)
    for path, sent in (("link", {"movement_ids": [b]}), ("use-paid", {})):
        r = post(h, f"{loan}/costs/{cost}/{path}", sent, status=409)
        assert r["error"] == "E_LOAN_LINK_STALE"
    r = h.call("admin", "GET", f"{loan}/costs/{cost}/movements", headers=JSON)
    assert r.status_code == 409


def test_doubts_are_not_proposed(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    ids = [put(h, account, NOTARY + timedelta(days=k), "-600", "Charge") for k in (0, 3)]
    assert costs(h, loan)[cost]["state"] == "ambiguous"
    shown = get_json(h, f"{loan}/costs/{cost}/movements")
    assert [o["movement_ids"] for o in shown["options"]] == [[i] for i in ids]
    check_page(h.call("admin", "GET", f"{loan}/costs/{cost}/movements"))
    link_cost(h, loan, cost, ids[0])
    other = new_loan(h, account, name="Another invented loan")
    first = add_cost(h, other, "notary", NOTARY, "600")
    assert costs(h, other)[first]["state"] == "proposed"
    add_cost(h, other, "registry", NOTARY, "600")
    assert {c["state"] for c in costs(h, other).values()} == {"ambiguous"}


def test_one_use_for_each_movement(h: Harness, account: int) -> None:
    """What pays an expense is not the charge of an installment or a repayment, and the other way
    round; nor part of an advance. A planned item does not matter."""
    loan = loan_b(h, account)
    on = date(2025, 2, 1)
    cost = add_cost(h, loan, "taxes", on, "1725.48")
    charge = put(h, account, on, "-1725.48", "Charge")
    url = "/loans/links?from=2025-01-01&to=2025-04-10"
    assert get_json(h, url)["counts"]["proposals"] == 1
    link_cost(h, loan, cost, charge)
    assert get_json(h, url)["counts"]["proposals"] == 0
    key = {"loan_id": 1, "kind": "installment", "seq": 1, "movement_id": charge}
    r = post(h, "/loans/links/apply", {"links": [key]}, status=409)
    assert r["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    seq = repay(h, loan, "1700", on="2025-02-03")
    assert choose(h, loan, seq, charge, status=409)["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    post(h, "/advances", {"name": "Invented trip", "ids": [charge]}, status=409)
    post(h, f"{loan}/costs/{cost}/undo")
    post(h, "/loans/links/apply", {"links": [key]})
    assert link_cost(h, loan, cost, charge, status=409)["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    trip = put(h, account, on, "-20", "Trip")
    post(h, "/advances", {"name": "Invented trip", "ids": [trip]}, status=201)
    assert link_cost(h, loan, cost, trip, status=409)["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"

    planned = put(h, account, on, "-30", "Planned")
    with h.services.factory.begin() as s:
        item = m.PlannedItem(
            direction="expense", name="Invented plan", amount=Decimal(30), currency="EUR",
            account_id=account, first_due=on, recurrence="none", tracked_from=on, active=True,
            amount_kind="fixed", origin="manual",
        )  # fmt: skip
        s.add(item)
        s.flush()
        s.add(m.PlannedLink(item_id=item.id, movement_id=planned, due_on=on, status="applied",
                            created_by="test"))  # fmt: skip
    link_cost(h, loan, cost, planned)


# --------------------------------------------------------------------- the loan and its cost


def test_the_opening_fee_of_a_new_loan(h: Harness, account: int) -> None:
    """The form of a new loan has it; after that it is one of the expenses."""
    loan = new_loan(h, account, opening_fee="1000.5")
    [cost] = costs(h, loan).values()
    assert (cost["kind"], cost["on_date"], cost["amount"], cost["withheld_from"]) == (
        "opening_fee", str(SIGNED), "1000.50", None,
    )  # fmt: skip
    assert get_json(h, loan)["opening_fee"] == get_json(h, "/loans")["items"][0]["opening_fee"]
    assert get_json(h, loan)["opening_fee"] == "1000.50"
    r = post(h, loan, terms(account, opening_fee="1"), status=400)
    assert (r["error"], r["field"]) == ("E_RANGE", "opening_fee")
    post(h, loan, terms(account, name="Renamed"))
    assert get_json(h, loan)["opening_fee"] == "1000.50"
    with h.services.factory() as s:
        assert s.scalars(select(m.Loan.opening_fee)).all() == [None]
    for amount in ("0", None):
        other = new_loan(h, account, name=f"Loan without fee {amount}", opening_fee=amount)
        assert costs(h, other) == {} and get_json(h, other)["opening_fee"] is None


def test_what_a_loan_costs(h: Harness, account: int) -> None:
    """3.aj. Loan B cancelled on 16 March: interest 100,00 + 83,75 + 33,66 = 217,41 and a fee of
    60, all of them in the past. An appraisal of 300, an opening fee of 200 taken out, that is
    also in the link of its disbursement and is not counted twice, and 80 of a registry in May,
    that has been paid already with 85. Total 217,41 + 60 + 300 + 200 + 85 = 862,41. A broker of
    40 in June is expected."""
    loan = loan_b(h, account, opening_fee="200")
    seq = repay(h, loan, "6732.79", fee="60")
    entry = put(h, account, date(2025, 1, 1), "9800", "Entry")
    [opening] = costs(h, loan)
    post(h, f"{loan}/events/0/link", {"movement_ids": [entry], "opening_fee": opening})
    charge = put(h, account, date(2025, 3, 16), "-6826.45", "Cancellation")
    choose(h, loan, seq, charge)
    add_cost(h, loan, "appraisal", date(2024, 12, 1), "300")
    registry = add_cost(h, loan, "registry", date(2025, 5, 2), "80")
    assert total(h, loan)["expenses"] == ("500.00", "80.00")
    link_cost(h, loan, registry, put(h, account, date(2025, 4, 1), "-85", "Registry"))
    add_cost(h, loan, "broker", date(2025, 6, 1), "40")
    assert total(h, loan) == {
        "interest": ("217.41", "0.00"), "prepayment_fees": ("60.00", "0.00"),
        "expenses": ("585.00", "40.00"), "total": ("862.41", "40.00"),
    }  # fmt: skip
    page = h.call("viewer", "GET", loan)
    check_page(page)
    assert "862.41" in page.text and "It is not the APR" in page.text


def test_the_linked_disbursements_do_not_start_the_data(h: Harness, account: int) -> None:
    """The first month with data was that of an entry that counts for nothing. With something
    taken out of it, it does count."""
    loan = new_loan(h, account)
    entry = put(h, account, SIGNED, "99000", "Entry")
    put(h, account, LATER, "-20", "Invented shopping")

    def first() -> tuple[date | None, int]:
        with h.services.factory() as s:
            found = load_counted(s, None)
        return found.first_month, get_json(h, "/movements?counted=1")["total"]

    assert first() == (SIGNED, 2)
    choose(h, loan, 0, entry)
    assert first() == (LATER, 1)
    cost = add_cost(h, loan, "opening_fee", SIGNED, "1000", withheld_from=0)
    assert first() == (SIGNED, 2)
    post(h, f"{loan}/costs/{cost}/delete")
    assert first() == (LATER, 1)


def test_what_was_taken_out_is_not_a_recurring_expense(h: Harness, account: int) -> None:
    """Six disbursements, a month apart, of which the bank keeps 50 each time."""
    loan = new_loan(h, account, signed_on="2024-09-01", first_payment_on="2024-10-01")
    for k in range(6):
        on = date(2024, 10, 5) + timedelta(days=30 * k)
        seq = disburse(h, loan, on, "1000")["id"]
        add_cost(h, loan, "taxes", on, "50", withheld_from=seq)
        put(h, account, on, "950", "Invented entry", counterparty="Invented Bank")
    assert post(h, f"{loan}/disbursements/link")["applied"] == 6
    assert month(h, "2024-10") == (0, 50)
    assert get_json(h, "/forecast/proposals")["proposals"] == []
    # nor a fixed one, and on the side of the expenses although it is money in
    report = get_json(h, "/reports/fixed-variable.json?months=12&end=2024-10")
    october = report["points"][-1]
    assert (Decimal(october["fixed"]), Decimal(october["variable"])) == (0, 50)
    (row,) = get_json(h, "/movements?from=2024-10-01&to=2024-10-31&counted=1")["items"]
    assert Decimal(row["amount"]) == 950
    for exact in ("", "&exact=1"):
        report = get_json(h, f"/reports/counterparties.json?period=month&ref=2024-10{exact}")
        (bank,) = [x for x in report["rows"] if x["label"] == "Invented Bank"]
        assert Decimal(bank["value"]) == 50
        assert "side=expense" in bank["href"]
        assert [x["id"] for x in get_json(h, bank["href"])["items"]] == [row["id"]]
        other = bank["href"].replace("side=expense", "side=income")
        assert get_json(h, other)["total"] == 0


def test_the_export_has_them(h: Harness, account: int) -> None:
    speak(h, "es")
    loan = new_loan(h, account)

    def lines() -> list[str]:
        r = h.call("viewer", "GET", f"{loan}/schedule/export?format=csv")
        assert r.status_code == 200
        return r.content.decode("utf-8-sig").splitlines()

    before = lines()
    add_cost(h, loan, "other", APPRAISAL, "300", detail="=1+1")
    add_cost(h, loan, "opening_fee", SIGNED, "1000", withheld_from=0)
    after = lines()
    assert after[: len(before)] == before
    rows = [[x.strip('"') for x in line.split(";")] for line in after[len(before) + 1 :]]
    assert rows[0][:7] == [
        "Comisiones y gastos", "Núm.", "Fecha", "Concepto", "Detalle", "Importe", "Cómo se pagó",
    ]  # fmt: skip
    assert rows[1][1:7] == ["1", "15/05/2024", "Otro", "'=1+1", "300,00", "Con un cargo aparte"]
    assert rows[2][3:7] == [
        "Comisión de apertura", "", "1000,00", "Descontado de una disposición",
    ]  # fmt: skip
    for fmt in ("xlsx", "ods"):
        r = h.call("viewer", "GET", f"{loan}/schedule/export?format={fmt}")
        assert r.status_code == 200


def test_deleting_the_loan_deletes_them(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    seq = disburse(h, loan, LATER, "30000")["id"]
    add_cost(h, loan, "taxes", LATER, "50", withheld_from=seq)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    link_cost(h, loan, cost, put(h, account, NOTARY, "-600", "Notary"))
    post(h, f"{loan}/delete")
    with h.services.factory() as s:
        assert not s.scalars(select(m.LoanCost)).all()
        assert not s.scalars(select(m.LoanCostMovement)).all()
        assert len(s.scalars(select(m.Movement)).all()) == 1


# --------------------------------------------------------------------- input and access


WRONG = [
    {"kind": "tip"}, {"kind": None}, {"on_date": "x"}, {"on_date": "1899-12-31"},
    {"on_date": "2100-01-01"}, {"amount": "0"}, {"amount": "-1"}, {"amount": "1.001"},
    {"amount": "1e15"}, {"amount": None}, {"kind": "other"}, {"kind": "other", "detail": "  "},
    {"detail": "x" * 121}, {"detail": "a\x00b"}, {"withheld_from": -1}, {"paid": "withheld"},
]  # fmt: skip


@pytest.mark.parametrize("changes", WRONG, ids=str)
def test_wrong_expenses(h: Harness, account: int, changes: dict[str, Any]) -> None:
    loan = new_loan(h, account)
    body = {**cost_body("notary", NOTARY, "600"), **changes}
    post(h, f"{loan}/costs", body, status=400)
    good = add_cost(h, loan, "notary", NOTARY, "600")
    before = costs(h, loan)
    post(h, f"{loan}/costs/{good}", body, status=400)
    assert costs(h, loan) == before


def test_a_hundred_at_most(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    with h.services.factory.begin() as s:
        s.add_all(
            m.LoanCost(loan_id=1, kind="taxes", on_date=NOTARY, amount=Decimal(1))
            for _ in range(100)
        )
    r = add_cost(h, loan, "notary", NOTARY, "600", status=400)
    assert r["error"] == "E_LOAN_COST_LIMIT"
    page = h.call("admin", "GET", loan)
    check_page(page)
    assert 'id="cost-add"' not in page.text


@pytest.mark.parametrize("ids", [[], [1, 1], list(range(1, 12)), [0], ["x"]])
def test_a_wrong_choice(h: Harness, account: int, ids: list[Any]) -> None:
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    put(h, account, NOTARY, "-600", "Charge")
    post(h, f"{loan}/costs/{cost}/link", {"movement_ids": ids}, status=400)
    post(h, f"{loan}/costs/{cost}/link", {"movement_ids": [1], "other": 1}, status=400)


def test_what_does_not_exist(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    other = new_loan(h, account, name="Another invented loan")
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    charge = put(h, account, NOTARY, "-600", "Charge")
    assert link_cost(h, loan, cost, 999, status=409)["error"] == "E_LOAN_LINK_STALE"
    r = add_cost(h, loan, "notary", NOTARY, "600", withheld_from=999, status=409)
    assert r["error"] == "E_LOAN_LINK_STALE"
    body = cost_body("notary", NOTARY, "600")
    for base in (f"{loan}/costs/999", f"{other}/costs/{cost}", f"/loans/999/costs/{cost}"):
        for action, sent in (
            ("", body), ("/link", {"movement_ids": [charge]}), ("/undo", {}), ("/use-paid", {}),
            ("/delete", {}),
        ):  # fmt: skip
            r = post(h, base + action, sent, status=404)
            assert r["error"] in ("E_LOAN_COST_NOT_FOUND", "E_LOAN_NOT_FOUND")
        for page in ("", "/movements"):
            assert h.call("admin", "GET", base + page, headers=JSON).status_code == 404
    post(h, "/loans/999/costs", body, status=404)
    for path in ("/loans/999/costs.json", "/loans/999/costs/new"):
        assert h.call("admin", "GET", path, headers=JSON).status_code == 404
    for query, status in (("withheld_from=999", 409), ("withheld_from=x", 400), ("other=1", 400)):
        r = h.call("admin", "GET", f"{loan}/costs/new?{query}", headers=JSON)
        assert r.status_code == status, query
    assert set(costs(h, loan)) == {cost}


def test_a_viewer_reads_and_a_guest_does_not(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "notary", NOTARY, "600")
    charge = put(h, account, NOTARY, "-600", "Charge")
    before = costs(h, loan)
    assert get_json(h, f"{loan}/costs.json", who="viewer")["costs"]
    page = h.call("viewer", "GET", loan)
    check_page(page)
    assert "/costs/" not in page.text and 'action="' + loan not in page.text
    base = f"{loan}/costs/{cost}"
    body = cost_body("notary", NOTARY, "600")
    for who in ("viewer", "guest"):
        for path, sent in (
            (f"{loan}/costs", body), (base, body), (f"{base}/link", {"movement_ids": [charge]}),
            (f"{base}/undo", {}), (f"{base}/use-paid", {}), (f"{base}/delete", {}),
        ):  # fmt: skip
            post(h, path, sent, who=who, status=403)
        for path in (base, f"{base}/movements", f"{loan}/costs/new"):
            assert h.call(who, "GET", path, headers=JSON).status_code == 403
    assert h.call("guest", "GET", f"{loan}/costs.json", headers=JSON).status_code == 403
    assert costs(h, loan) == before


def test_the_pages_of_an_expense(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    evil = "<b>Quillfeather</b>"
    cost = add_cost(h, loan, "other", NOTARY, "600", detail=evil)
    for path in (f"{loan}/costs/{cost}", f"{loan}/costs/new", f"{loan}/costs/new?withheld_from=0",
                 f"{loan}/costs/{cost}/movements", loan):  # fmt: skip
        page = h.call("admin", "GET", path)
        check_page(page)
        assert evil not in page.text
    assert get_json(h, f"{loan}/costs/new?withheld_from=0")["cost"]["amount"] is None


def test_nothing_written_down_says_how_much_or_what(
    h: Harness, account: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    loan = new_loan(h, account)
    cost = add_cost(h, loan, "other", NOTARY, "707.07", detail="Quillfeather paper")
    charge = put(h, account, NOTARY, "-717.07", "Quillfeather charge")
    link_cost(h, loan, cost, charge)
    post(h, f"{loan}/costs/{cost}/use-paid")
    post(h, f"{loan}/costs/{cost}/undo")
    post(h, f"{loan}/costs/{cost}/delete")
    with h.services.factory() as s:
        rows = s.scalars(select(m.AuditLog).order_by(m.AuditLog.id)).all()
    kinds = [r.action for r in rows if r.action.startswith("loan_cost")]
    assert kinds == [
        "loan_cost.create", "loan_cost_movement.create", "loan_cost.update",
        "loan_cost_movement.delete", "loan_cost.delete",
    ]  # fmt: skip
    written = " ".join(str(r.detail) for r in rows) + caplog.text
    assert "707" not in written and "717" not in written and "Quillfeather" not in written


def test_the_states_of_the_events_do_not_depend_on_them(h: Harness, account: int) -> None:
    """3.al: with expenses paid apart that fit nothing, what is proposed is what it was."""
    loan = new_loan(h, account)
    put(h, account, SIGNED, "100000", "Entry")
    before = get_json(h, f"{loan}/events.json")
    assert states(h, loan) == {0: "proposed"}
    add_cost(h, loan, "opening_fee", SIGNED, "1000")
    add_cost(h, loan, "notary", NOTARY, "600")
    assert get_json(h, f"{loan}/events.json") == before
