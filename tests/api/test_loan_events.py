"""The disbursements and early repayments of a loan with their movements (SPEC 16.3.11 and
16.3.12). Every loan, account and amount is invented; the figures are worked out by hand."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc.cashflow import add_months
from app.db import models as m
from app.wealth.links import excluded_movements
from tests.api.conftest import Harness
from tests.api.extra_book import JSON, get_json, harness_at_today
from tests.api.test_advances import post, put
from tests.web.pagecheck import check_page

SIGNED = date(2024, 6, 1)
LATER = date(2024, 9, 10)


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    """Today is 2025-04-10."""
    return harness_at_today(tmp_path)


@pytest.fixture
def account(h: Harness) -> int:
    return new_account(h, "Current")


def new_account(h: Harness, name: str) -> int:
    with h.services.factory.begin() as s:
        bank = m.Institution(name=f"Invented Bank of {name}")
        s.add(bank)
        s.flush()
        row = m.Account(
            institution_id=bank.id, name=name, type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True, track_cashflow=True,
        )  # fmt: skip
        s.add(row)
        s.flush()
        return row.id


def terms(account: int | None, **changes: Any) -> dict[str, Any]:
    return {
        "name": "Invented loan", "purpose": "mortgage", "currency": "EUR", "principal": "100000",
        "signed_on": str(SIGNED), "first_payment_on": "2024-07-01", "n_payments": 120,
        "frequency": "monthly", "system": "french", "rate_type": "fixed", "initial_rate_pct": "3",
        "charge_account_id": account, **changes,
    }  # fmt: skip


def new_loan(h: Harness, account: int | None, **changes: Any) -> str:
    return f"/loans/{post(h, '/loans', terms(account, **changes), status=201)['id']}"


def uncategorized(h: Harness) -> int:
    """What the list, the pending ones and the notices of the Summary say is without category."""
    listed = get_json(h, "/movements?uncategorized=true")["total"]
    assert (
        listed == get_json(h, "/movements")["pending"] == get_json(h, "/movements/review")["total"]
    )
    assert listed == get_json(h, "/")["attention"]["uncategorized"]
    return int(listed)


def disburse(h: Harness, loan: str, on: date, amount: str, status: int = 201) -> Any:
    body = {"kind": "disbursement", "on_date": str(on), "amount": amount}
    return post(h, f"{loan}/events", body, status=status)


def loan_b(h: Harness, account: int | None, **changes: Any) -> str:
    """Loan B of SPEC 5.13.5: 10 000, 6 payments, 12 %, signed on 2025-01-01. After the second
    payment, on 1 March, 6 732,79 are owed."""
    return new_loan(
        h, account, **{
            "principal": "10000", "signed_on": "2025-01-01", "first_payment_on": "2025-02-01",
            "n_payments": 6, "initial_rate_pct": "12", **changes,
        }
    )  # fmt: skip


def repay(h: Harness, loan: str, amount: str, on: str = "2025-03-16", **more: Any) -> int:
    body = {"kind": "prepayment", "on_date": on, "amount": amount, "mode": "reduce_payment", **more}
    return int(post(h, f"{loan}/events", body, status=201)["id"])


def events(h: Harness, loan: str) -> dict[int, dict[str, Any]]:
    return {e["seq"]: e for e in get_json(h, f"{loan}/events.json")["events"]}


def states(h: Harness, loan: str) -> dict[int, str]:
    return {seq: e["state"] for seq, e in events(h, loan).items()}


def choose(h: Harness, loan: str, seq: int, *movements: int, status: int = 200) -> Any:
    body = {"movement_ids": list(movements)}
    return post(h, f"{loan}/events/{seq}/link", body, status=status)


def undo(h: Harness, loan: str, seq: int) -> None:
    post(h, f"/loans/links/{events(h, loan)[seq]['link_id']}/undo")


def month(h: Harness, text: str) -> tuple[Decimal, Decimal]:
    """(income, expense) of a month."""
    found = get_json(h, f"/cashflow/{text}")["stats"]
    return Decimal(found["income"]), Decimal(found["expense"])


FIGURES = (
    "/", "/cashflow/2024-06", "/cashflow/2024-09", "/cashflow/bridge.json", "/networth",
    "/reports/breakdown.json?period=year&ref=2024", "/reports/counterparties.json?period=year&ref=2024",
    "/reports/flow.json?period=year&ref=2024", "/forecast", "/forecast/calendar.json",
    "/movements?counted=1", "/loans", "/loans/links",
)  # fmt: skip


def figures(h: Harness, *more: str) -> dict[str, Any]:
    return {path: get_json(h, path) for path in (*FIGURES, *more)}


# --------------------------------------------------------------------- disbursements


def test_the_example_of_the_disbursements(h: Harness, account: int) -> None:
    """3.p. 100 000 signed on 1 June, 30 000 of them on 10 September: two entries, of 70 000 and
    30 000, and a payroll of 1 500 on 13 September. Unlinked, June has an income of 70 000 and
    September of 31 500; linked, 0 and 1 500. The balance is 101 500 in both cases."""
    loan = new_loan(h, account)
    seq = disburse(h, loan, LATER, "30000")["id"]
    first = put(h, account, SIGNED, "70000", "Invented first entry")
    put(h, account, LATER, "30000", "Invented second entry")
    put(h, account, date(2024, 9, 13), "1500", "Invented payroll")
    before = figures(h, loan, f"{loan}/schedule.json")
    assert (month(h, "2024-06")[0], month(h, "2024-09")[0]) == (70000, 31500)
    assert states(h, loan) == {0: "proposed", seq: "proposed"}
    assert get_json(h, f"{loan}/events.json")["to_link"] == 2

    assert post(h, f"{loan}/disbursements/link")["applied"] == 2
    assert (month(h, "2024-06"), month(h, "2024-09")) == ((0, 0), (1500, 0))
    assert get_json(h, "/")["liquidity"] == before["/"]["liquidity"] == "101500.0000"
    assert get_json(h, "/networth") == before["/networth"]
    assert (
        get_json(h, f"{loan}/schedule.json")["installments"]
        == (before[f"{loan}/schedule.json"]["installments"])
    )
    report = get_json(h, "/reports/breakdown.json?period=year&ref=2024")
    assert report["income"]["total"] == "1500.00"
    row = next(x for x in get_json(h, "/movements")["items"] if x["id"] == first)
    assert row["loan_link"]["kind"] == "disbursement"
    assert (row["counted_amount"], row["categorizable"]) == ("0.0000", False)
    assert uncategorized(h) == 1  # only the payroll has a category to choose
    page = h.call("admin", "GET", "/movements", headers={"Accept": "text/html"})
    check_page(page)
    assert page.text.count("Sin categorizar</span>") == 1

    undo(h, loan, 0)
    undo(h, loan, seq)
    assert figures(h, loan, f"{loan}/schedule.json") == before
    assert states(h, loan) == {0: "free", seq: "free"}  # it is not proposed again


def test_a_manual_income_category_does_not_exclude_an_entry(h: Harness, account: int) -> None:
    """It is what the link puts right. The category stays, and counts again when it is undone."""
    with h.services.factory() as s:
        salary = s.scalars(select(m.Category.id).where(m.Category.system_key == "income.salary"))
        category = salary.one()
    loan = new_loan(h, account)
    entry = put(
        h, account, SIGNED, "100000", "Invented entry", category_id=category,
        category_source=m.CategorySource.MANUAL,
    )  # fmt: skip
    assert states(h, loan) == {0: "proposed"}
    choose(h, loan, 0, entry)
    assert month(h, "2024-06")[0] == 0
    assert get_json(h, f"/movements?category={category}")["total"] == 0
    undo(h, loan, 0)
    assert month(h, "2024-06")[0] == 100000
    assert get_json(h, f"/movements?category={category}")["total"] == 1


def test_every_loan_has_a_disbursement(h: Harness, account: int) -> None:
    """3.q: none, some and all of the principal entered. They add up to it, and showing the initial
    one changes neither the debt nor the schedule."""
    cases = {
        "Without": ([], ["100000.00"]),
        "Part": ([(LATER, "30000")], ["70000.00", "30000.00"]),
        "Whole": (
            [(SIGNED + timedelta(days=1), "60000"), (LATER, "40000")], ["60000.00", "40000.00"],
        ),
    }  # fmt: skip
    for name, (entered, shown) in cases.items():
        loan = new_loan(h, account, name=name)
        for on, amount in entered:
            disburse(h, loan, on, amount)
        schedule = get_json(h, f"{loan}/schedule.json")
        found = get_json(h, f"{loan}/events.json")["events"]
        assert [e["amount"] for e in found] == shown, name
        assert (0 in {e["seq"] for e in found}) == (name != "Whole")
        assert sum(Decimal(e["amount"]) for e in found) == 100000
        assert get_json(h, f"{loan}/schedule.json") == schedule
        for who in ("admin", "viewer"):
            check_page(h.call(who, "GET", loan))
        # it is not stored: there is nothing to edit or delete
        post(h, f"{loan}/events/0/delete", status=404)


def test_twenty_old_disbursements_at_once(h: Harness, account: int) -> None:
    """3.r: more than three years old, and linked in one go."""
    signed = date(2020, 1, 1)
    loan = new_loan(
        h, account, signed_on=str(signed), first_payment_on="2020-02-01", principal="21000"
    )
    put(h, account, signed, "2000", "Invented entry 0")
    for k in range(1, 20):
        on = signed + timedelta(days=30 * k + 3)
        disburse(h, loan, on, "1000")
        put(h, account, on + timedelta(days=k % 8), "1000", f"Invented entry {k}")
    assert get_json(h, f"{loan}/events.json")["to_link"] == 20
    assert post(h, f"{loan}/disbursements/link")["applied"] == 20
    assert set(states(h, loan).values()) == {"linked"}
    assert month(h, "2020-03")[0] == 0


def test_doubts_are_never_proposed(h: Harness, account: int) -> None:
    """3.s: two candidates, or one that serves two loans."""
    loan = new_loan(h, account)
    entries = [put(h, account, SIGNED + timedelta(days=k), "100000", "Entry") for k in (0, 7)]
    put(h, account, SIGNED + timedelta(days=8), "100000", "Too late")
    assert states(h, loan) == {0: "ambiguous"}
    assert post(h, f"{loan}/disbursements/link")["applied"] == 0
    page = get_json(h, f"{loan}/events/0/movements")
    assert [o["movement_ids"] for o in page["options"]] == [[entries[0]], [entries[1]]]
    assert len(page["movements"]) == 3
    post(h, f"{loan}/events/0/dismiss", {"movement_ids": [entries[1]]})
    assert states(h, loan) == {0: "proposed"}

    other = new_loan(h, account, name="Another invented loan")
    assert states(h, loan) == {0: "ambiguous"} and states(h, other) == {0: "ambiguous"}
    # an archived loan keeps its claim
    post(h, f"{other}/archive", {"archived": True})
    assert states(h, loan) == {0: "ambiguous"}
    choose(h, loan, 0, entries[0])
    assert states(h, loan) == {0: "linked"}


def test_choosing_by_hand(h: Harness, account: int) -> None:
    """Several entries, of any account, up to 60 days away, that do not go over the amount."""
    other = new_account(h, "Savings")
    loan = new_loan(h, None)  # without a charge account nothing is proposed
    a = put(h, account, SIGNED + timedelta(days=60), "60000", "First part")
    b = put(h, other, SIGNED - timedelta(days=60), "39000", "Second part")
    far = put(h, other, SIGNED + timedelta(days=61), "500", "Too far")
    dollars = put(h, account, SIGNED, "500", "Dollars", currency="USD")
    charge = put(h, account, SIGNED, "-500", "Charge")
    over = put(h, account, SIGNED, "1000.02", "Over by two cents")
    exact = put(h, account, SIGNED, "1000.01", "Over by one cent")
    assert states(h, loan) == {0: "free"}
    shown = get_json(h, f"{loan}/events/0/movements")
    assert {x["id"] for x in shown["movements"]} == {a, b, over, exact}
    for wrong in (far, dollars, charge):
        refused = choose(h, loan, 0, a, wrong, status=409)
        assert refused["error"] == "E_LOAN_LINK_NOT_ELIGIBLE"
    assert choose(h, loan, 0, a, b, over, status=400)["error"] == "E_LOAN_LINK_OVER"
    choose(h, loan, 0, a, b, exact)
    choose(h, loan, 0, a, b)  # the set is replaced
    [event] = events(h, loan).values()
    assert [x["id"] for x in event["movements"]] == [b, a]
    assert event["missing"] == "1000.00"
    # what fell out is free again, and what is in is marked
    shown = get_json(h, f"{loan}/events/0/movements")["movements"]
    assert {x["id"] for x in shown if x["chosen"]} == {a, b}
    with h.services.factory() as s:
        assert excluded_movements(s, [a, b, exact]) == {a, b}
    undo(h, loan, 0)
    assert states(h, loan) == {0: "free"}
    with h.services.factory() as s:
        assert excluded_movements(s, [a, b, exact]) == set()


@pytest.mark.parametrize("ids", [[], [1, 1], list(range(1, 12)), [0], ["x"], [True, None]])
def test_a_wrong_choice(h: Harness, account: int, ids: list[Any]) -> None:
    loan = new_loan(h, account)
    put(h, account, SIGNED, "100000", "Entry")
    for action in ("link", "dismiss"):
        if action == "dismiss" and ids == [1, 1]:
            continue
        post(h, f"{loan}/events/0/{action}", {"movement_ids": ids}, status=400)
    post(h, f"{loan}/events/0/link", {"movement_ids": [1], "other": 1}, status=400)


def test_what_does_not_exist(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    entry = put(h, account, SIGNED, "100000", "Entry")
    grace = post(
        h, f"{loan}/events", {"kind": "grace", "on_date": str(SIGNED), "periods": 2}, status=201
    )["id"]
    for seq in (999, grace):  # nothing is linked to an interest-only period
        assert choose(h, loan, seq, entry, status=409)["error"] == "E_LOAN_LINK_STALE"
        r = h.call("admin", "GET", f"{loan}/events/{seq}/movements", headers=JSON)
        assert r.status_code == 409
    assert choose(h, loan, 0, 999, status=409)["error"] == "E_LOAN_LINK_STALE"
    for path in ("/loans/999/events.json", "/loans/999/events/day.json?date=2025-01-01"):
        assert h.call("admin", "GET", path, headers=JSON).status_code == 404
    post(h, "/loans/999/disbursements/link", status=404)
    choose(h, "/loans/999", 0, entry, status=404)
    for query in ("", "?date=x", "?date=2025-01-01&other=1"):
        r = h.call("admin", "GET", f"{loan}/events/day.json{query}", headers=JSON)
        assert r.status_code == 400, query


# --------------------------------------------------------------------- changes of the loan


@pytest.fixture
def linked(h: Harness, account: int) -> tuple[str, int]:
    """70 000 at the signing and 30 000 later, both linked."""
    loan = new_loan(h, account)
    seq = disburse(h, loan, LATER, "30000")["id"]
    put(h, account, SIGNED, "70000", "First entry")
    put(h, account, LATER, "30000", "Second entry")
    assert post(h, f"{loan}/disbursements/link")["applied"] == 2
    return loan, seq


def stored(h: Harness) -> list[tuple[Any, ...]]:
    x = m.LoanPaymentLink
    with h.services.factory() as s:
        rows = s.execute(
            select(x.seq, x.movement_id, x.due_on, x.principal, x.status).order_by(x.id)
        )
        return [tuple(r) for r in rows]


def test_changing_a_linked_disbursement(h: Harness, linked: tuple[str, int]) -> None:
    loan, seq = linked
    path, body = f"{loan}/events/{seq}", {"kind": "disbursement", "amount": "30000"}
    # a date the entry is still near: the link follows it
    post(h, path, {**body, "on_date": str(LATER + timedelta(days=60))})
    assert stored(h)[1][2] == LATER + timedelta(days=60)
    # a larger amount leaves the initial one below its entry; a smaller one, itself
    before = stored(h)
    for changes in (
        {"on_date": str(LATER + timedelta(days=61))},
        {"on_date": str(LATER), "amount": "29999.98"},
        {"on_date": str(LATER), "amount": "30001"},
        {"on_date": "2024-10-01", "kind": "grace", "amount": None, "periods": 3},
    ):
        r = post(h, path, {**body, **changes}, status=409)
        assert r["error"] == "E_LOAN_LINK_CONFLICT", changes
    post(h, f"{path}/delete", status=409)
    assert stored(h) == before


def test_another_disbursement_and_the_initial_one(h: Harness, linked: tuple[str, int]) -> None:
    loan, seq = linked
    on = date(2024, 12, 5)
    for amount in ("1000", "70000"):  # it leaves the initial one short, or without anything
        r = disburse(h, loan, on, amount, status=409)
        assert r["error"] == "E_LOAN_LINK_CONFLICT"
        assert [(x["kind"], x["seq"]) for x in r["links"]] == [("disbursement", 0)]
    # the preview says the same, and does not take the new one for the initial one
    body = {"kind": "disbursement", "on_date": str(on), "amount": "1000"}
    assert len(post(h, f"{loan}/events/preview", body)["link_conflicts"]) == 1
    before = stored(h)
    undo(h, loan, 0)
    third = disburse(h, loan, on, "1000")["id"]
    assert states(h, loan) == {0: "free", seq: "linked", third: "free"}
    post(h, f"{loan}/events/{third}/delete")
    assert stored(h)[1] == before[1]


def test_the_rest_of_the_loan(h: Harness, linked: tuple[str, int], account: int) -> None:
    loan, _seq = linked
    before = stored(h)
    other = new_account(h, "Savings")
    for charged in (other, None):  # the charge account has nothing to do with it
        post(h, loan, terms(charged))
        assert stored(h) == before
    post(h, loan, terms(account, principal="100001"))  # the initial one grows
    assert events(h, loan)[0]["missing"] == "1.00"
    for changes in (
        {"principal": "99999"}, {"signed_on": "2023-06-01", "first_payment_on": "2023-07-01"},
    ):  # fmt: skip
        assert post(h, loan, terms(account, **changes), status=409)["error"] == (
            "E_LOAN_LINK_CONFLICT"
        )
    assert post(h, f"{loan}/delete", status=409)["error"] == "E_LOAN_HAS_LINKS"
    # the movement is locked; without it, the link goes too
    entry = before[0][1]
    body = {
        "account_id": account, "type": "contribution", "trade_date": str(SIGNED),
        "amount": "69000", "currency": "EUR",
    }  # fmt: skip
    refused = post(h, f"/movements/{entry}", body, status=409)
    assert refused["error"] == "E_MOVEMENT_HAS_LOAN_LINK"
    with h.services.factory.begin() as s:
        s.delete(s.get_one(m.Movement, entry))
    assert len(stored(h)) == 1


def test_deleting_an_event_forgets_what_was_dismissed(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    seq = disburse(h, loan, LATER, "30000")["id"]
    entry = put(h, account, LATER, "30000", "Second entry")
    post(h, f"{loan}/events/{seq}/dismiss", {"movement_ids": [entry]})
    post(h, f"{loan}/events/{seq}/dismiss", {"movement_ids": [entry]})  # once is enough
    assert len(stored(h)) == 1 and states(h, loan)[seq] == "free"
    grace = {"kind": "grace", "on_date": "2024-10-01", "periods": 3}
    post(h, f"{loan}/events/{seq}", grace)  # it is no longer a disbursement
    assert stored(h) == []
    post(h, f"{loan}/events/{seq}/delete")
    seq = disburse(h, loan, LATER, "30000")["id"]
    post(h, f"{loan}/events/{seq}/dismiss", {"movement_ids": [entry]})
    post(h, f"{loan}/events/{seq}/delete")
    assert stored(h) == []


# --------------------------------------------------------------------- one use of a movement


def test_a_movement_serves_one_thing(h: Harness, account: int) -> None:
    """3.u, from the other side: taken by something else, it is neither proposed nor accepted."""
    loan = new_loan(h, account, principal="700")
    other = new_account(h, "Savings")
    on = SIGNED
    names = ("transfer", "closing", "planned", "advance", "loan")
    entries = {name: put(h, account, on, "700", name) for name in names}
    paid = put(h, other, on, "-700", "The other side")
    opening = put(h, account, on - timedelta(days=30), "-700", "Opening")
    second = new_loan(h, None, principal="700", name="Another invented loan")
    choose(h, second, 0, entries["loan"])
    post(h, "/advances", {"name": "Invented trip", "ids": [entries["advance"]]}, status=201)
    with h.services.factory.begin() as s:
        item = m.PlannedItem(
            direction="income", name="Invented plan", amount=Decimal(700), currency="EUR",
            account_id=account, first_due=on, recurrence="monthly", tracked_from=on, active=True,
            amount_kind="fixed", origin="manual",
        )  # fmt: skip
        s.add(item)
        s.flush()
        s.add_all([
            m.PlannedLink(item_id=item.id, movement_id=entries["planned"], due_on=on,
                          status="applied", created_by="test"),
            m.MovementMatch(kind=m.MatchKind.TRANSFER, first_id=entries["transfer"],
                            second_id=paid, status=m.MatchStatus.APPLIED, original="{}",
                            created_by="test"),
            m.Deposit(account_id=account, currency="EUR", principal=Decimal(700),
                      opened_on=on - timedelta(days=30), matures_on=on, open_movement_id=opening,
                      close_movement_id=entries["closing"], created_by="test"),
        ])  # fmt: skip
    h.services.data_changed()
    assert states(h, loan) == {0: "free"}
    assert get_json(h, f"{loan}/events/0/movements")["movements"] == []
    for name, movement in entries.items():
        refused = choose(h, loan, 0, movement, status=409)
        assert refused["error"] == "E_LOAN_LINK_NOT_ELIGIBLE", name


def test_nothing_else_takes_the_movement_of_an_event(h: Harness, account: int) -> None:
    """3.u: linked here, no transfer, deposit, planned item, advance or other loan takes it."""
    other = new_account(h, "Savings")
    loan = new_loan(h, account, principal="700")
    entry = put(h, account, SIGNED, "700", "Entry")
    paid = put(h, other, SIGNED, "-700", "The other side")
    opening = put(h, account, SIGNED - timedelta(days=30), "-700", "Opening")
    second = new_loan(h, None, principal="700", name="Another invented loan")
    plan = {
        "direction": "income", "name": "Invented plan", "amount": "700", "currency": "EUR",
        "first_due": str(SIGNED), "recurrence": "monthly", "account_id": account,
    }  # fmt: skip
    item = post(h, "/forecast/items", plan, status=201)["id"]
    with h.services.factory.begin() as s:
        s.get_one(m.PlannedItem, item).tracked_from = SIGNED
    body = {"movement_id": opening, "matures_on": str(SIGNED), "rate_pct": "2"}
    deposit = post(h, "/deposits", body, status=201)["id"]
    attempts: tuple[tuple[str, dict[str, Any]], ...] = (
        ("/transfers/pair", {"first_id": paid, "second_id": entry}),
        (f"/deposits/{deposit}/close", {"movement_id": entry}),
        ("/forecast/links/apply",
         {"links": [{"item_id": item, "due": str(SIGNED), "movement_id": entry}]}),
        ("/advances", {"name": "Invented trip", "ids": [entry]}),
        (f"{second}/events/0/link", {"movement_ids": [entry]}),
    )  # fmt: skip

    def tried(path: str, body: dict[str, Any]) -> int:
        r = h.call("admin", "POST", path, json_body=body, headers=JSON)
        return int(r.status_code)

    choose(h, loan, 0, entry)
    for path, body in attempts:
        assert 400 <= tried(path, body) < 500, path
    undo(h, loan, 0)
    # the link was the reason: without it, each of them takes it (and the next one no longer can)
    with h.services.factory.begin() as s:
        assert excluded_movements(s, [entry]) == set()
    assert tried(*attempts[1]) == 200


# --------------------------------------------------------------------- early repayments


def test_a_cancellation_in_three_charges(h: Harness, account: int) -> None:
    """3.ab. Owed on 16 March: 6 732,79; its interest, 6 732,79 x 1 % x 15/30 = 33,66; the fee,
    60. Three charges, proposed together; an expense of 33,66 + 60 = 93,66."""
    loan = loan_b(h, account)
    seq = repay(h, loan, "6732.79", fee="60")
    event = events(h, loan)[seq]
    assert (event["cancels"], event["expected"], event["interest"]) == (True, "6826.45", "33.66")
    on = date(2025, 3, 16)
    ids = [put(h, account, on, x, "Charge") for x in ("-6732.79", "-33.66", "-60")]
    assert month(h, "2025-03")[1] == Decimal("6826.45")
    event = events(h, loan)[seq]
    assert (event["state"], event["difference"]) == ("proposed", None)
    parts = [tuple(x["split"].values()) for x in event["movements"]]
    assert parts == [
        ("6732.79", "0.00", "0.00"), ("0.00", "33.66", "0.00"), ("0.00", "0.00", "60.00"),
    ]  # fmt: skip
    assert uncategorized(h) == 3
    choose(h, loan, seq, *ids)
    assert uncategorized(h) == 0
    assert month(h, "2025-03")[1] == Decimal("93.66")
    rows = {x["id"]: x["loan_link"] for x in get_json(h, "/movements")["items"]}
    assert {rows[i]["kind"] for i in ids} == {"cancellation"}
    detail = get_json(h, loan)
    assert len(detail["links"]) == 3 and detail["events"][0]["cancels"] is True
    [schedule_event] = get_json(h, f"{loan}/schedule.json")["events"]
    assert [x["movement_id"] for x in schedule_event["links"]] == ids
    # undoing one undoes them all
    post(h, f"/loans/links/{detail['links'][1]['id']}/undo")
    assert states(h, loan)[seq] == "free" and month(h, "2025-03")[1] == Decimal("6826.45")


def test_choosing_the_charges_by_hand(h: Harness, account: int) -> None:
    """2 000 and a fee of 20 of another account, 14 days later; the interest, in the next payment.
    They must reach 2 020; what is over is interest, and it is said."""
    other = new_account(h, "Savings")
    loan = loan_b(h, account)
    seq = repay(h, loan, "2000", fee="20")
    main = put(h, other, date(2025, 3, 30), "-2010", "Charge")
    small = put(h, other, date(2025, 3, 30), "-9.99", "Small charge")
    more = put(h, other, date(2025, 3, 30), "-43.66", "Larger charge")
    assert states(h, loan)[seq] == "free"
    assert choose(h, loan, seq, main, small, status=400)["error"] == "E_LOAN_LINK_SHORT"
    choose(h, loan, seq, main, more)
    event = events(h, loan)[seq]
    # 2 053,66 instead of 2 020: the bank charged 33,66 of interest at once
    assert event["difference"] == "33.66"
    assert [tuple(x["split"].values()) for x in event["movements"]] == [
        ("2000.00", "0.00", "10.00"), ("0.00", "33.66", "10.00"),
    ]  # fmt: skip
    # saying so leaves nothing to explain
    body = {
        "kind": "prepayment", "on_date": "2025-03-16", "amount": "2000", "fee": "20",
        "mode": "reduce_payment", "interest_charge": "separate",
    }  # fmt: skip
    post(h, f"{loan}/events/{seq}", body)
    assert events(h, loan)[seq]["difference"] is None
    # a larger one is no longer covered
    r = post(h, f"{loan}/events/{seq}", {**body, "amount": "2050"}, status=409)
    assert r["error"] == "E_LOAN_LINK_CONFLICT" and len(r["links"]) == 2


def test_the_links_that_were_there_go_on_working(h: Harness, account: int) -> None:
    """Something earlier that moves a linked repayment recalculates its split, and the charge
    account may change: the link does not depend on it."""
    loan = loan_b(h, account)
    seq = repay(h, loan, "2000", fee="20", interest_charge="deducted")
    charge = put(h, account, date(2025, 3, 16), "-2020", "Charge")
    assert states(h, loan)[seq] == "proposed"
    choose(h, loan, seq, charge)
    assert stored(h)[0][3] == Decimal("1966.34")
    rate = {"effective_from": "2025-03-01", "kind": "rate", "value_pct": "24"}
    post(h, f"{loan}/rates", rate, status=201)
    # twice the rate, twice the interest: 67,33 (6 732,79 x 2 % x 15/30) of the 2 000
    assert stored(h)[0][3] == Decimal("1932.67")
    second = new_account(h, "Savings")
    changed = {
        "principal": "10000", "signed_on": "2025-01-01", "first_payment_on": "2025-02-01",
        "n_payments": 6, "initial_rate_pct": "12",
    }  # fmt: skip
    post(h, loan, terms(second, **changed))
    assert states(h, loan)[seq] == "linked"


PREVIEWS = [
    ({"fee": "20"}, ("2000.00", "0.00", "2020.00"), ("1222.92", "57.33", ["33.66", "23.67"])),
    ({"fee": "20", "interest_charge": "deducted"}, ("1966.34", "33.66", "2020.00"),
     ("1197.72", "23.83", ["0.00", "23.83"])),
    ({"fee": "20", "interest_charge": "separate"}, ("2000.00", "33.66", "2053.66"),
     ("1189.26", "23.67", ["0.00", "23.67"])),
    ({"mode": "reduce_term"}, ("2000.00", "0.00", "2000.00"),
     ("1735.48", "57.33", ["33.66", "23.67"])),
]  # fmt: skip


@pytest.mark.parametrize(("changes", "now", "following"), PREVIEWS)
def test_the_preview_of_the_example(
    h: Harness, account: int, changes: Any, now: Any, following: Any
) -> None:
    """The table of SPEC 16.3.12: 2 000 on 16 March."""
    loan = loan_b(h, account)
    body = {
        "kind": "prepayment", "on_date": "2025-03-16", "amount": "2000",
        "mode": "reduce_payment", **changes,
    }  # fmt: skip
    shown = post(h, f"{loan}/events/preview", body, who="viewer")
    p = shown["prepayment"]
    assert (p["principal"], p["interest"], p["charge"]) == now
    assert (p["accrued"], p["cancels"], p["on_payment_date"]) == ("33.66", False, False)
    assert (p["next"]["payment"], p["next"]["interest"], p["next"]["parts"]) == following
    # and the totals, with the interest charged at once, are those once it is saved
    before = Decimal(get_json(h, f"{loan}/schedule.json")["totals"]["interest"])
    post(h, f"{loan}/events", body, status=201)
    saved = get_json(h, f"{loan}/schedule.json")
    after = Decimal(saved["totals"]["interest"])
    assert after - before == Decimal(shown["diff"]["interest"])
    assert after == sum(Decimal(y["interest"]) for y in saved["years"])
    assert Decimal(get_json(h, loan)["interest_total"]) == after


def test_the_day_and_the_whole_debt(h: Harness, account: int) -> None:
    loan = loan_b(h, account)
    for on, owed, due in (
        ("2025-03-16", "6732.79", False), ("2025-03-01", "6732.79", True),
        ("2025-01-01", "10000.00", True), ("2024-12-31", "0.00", False),
    ):  # fmt: skip
        day = get_json(h, f"{loan}/events/day.json?date={on}", who="viewer")
        assert day == {"date": on, "outstanding": owed, "on_payment_date": due}
    body = {"kind": "prepayment", "on_date": "2025-03-16", "amount": "6732.79",
            "mode": "reduce_payment", "fee": "60"}  # fmt: skip
    p = post(h, f"{loan}/events/preview", body)["prepayment"]
    assert (p["cancels"], p["charge"], p["next"]) == (True, "6826.45", None)
    for kind in ("grace", "novation"):  # they have no interest to charge
        wrong = {"kind": kind, "on_date": "2025-03-01", "periods": 2, "interest_charge": "separate"}
        r = post(h, f"{loan}/events/preview", wrong, status=400)
        assert r["error"] == "E_LOAN_EVENT_CONFLICT"
    post(h, f"{loan}/events/preview", {**body, "interest_charge": "never"}, status=400)


@pytest.mark.parametrize("where", ["first period", "grace", "after disbursements"])
def test_everything_opens_after_a_cancellation(h: Harness, account: int, where: str) -> None:
    """3.ad: in the first period there is not a single installment left."""
    grace = {"initial_grace": 3} if where == "grace" else {}
    loan = loan_b(h, account, **grace)
    on = {"first period": "2025-01-20", "grace": "2025-02-20"}.get(where, "2025-03-16")
    if where == "after disbursements":
        disburse(h, loan, date(2025, 1, 15), "4000")
    owed = get_json(h, f"{loan}/events/day.json?date={on}")["outstanding"]
    repay(h, loan, owed, on=on)
    schedule = get_json(h, f"{loan}/schedule.json")
    assert (schedule["installments"] == []) == (where == "first period")
    row = get_json(h, loan)
    assert (row["status"], row["outstanding"]) == ("repaid", "0.00")
    body = {
        "principal": "10000", "signed_on": "2025-01-01", "first_payment_on": "2025-02-01",
        "n_payments": 6, "initial_rate_pct": "12", "loan_id": row["id"],
    }  # fmt: skip
    shown = post(h, "/loans/preview", terms(account, **body))
    assert (shown["first"] is None) == (where == "first period") and shown["rate_pct"] == "12.0000"
    for path in ("/loans", loan, "/", "/networth", "/forecast", "/forecast/calendar",
                 "/budget", "/loans/links", "/movements"):  # fmt: skip
        check_page(h.call("admin", "GET", path))
    for fmt in ("csv", "xlsx", "ods"):
        assert h.call("admin", "GET", f"{loan}/schedule/export?format={fmt}").status_code == 200


# --------------------------------------------------------------------- the screen of installments


def test_the_screen_of_payment_links_has_only_installments(h: Harness, account: int) -> None:
    """3.ae: the installments proposed are those of before, when repayments were in it too: a
    charge that may be of a repayment is still not proposed for an installment."""
    loan = loan_b(h, account)
    # 1 725,48 a payment. A repayment four days later of the same amount: one charge, two uses.
    put(h, account, date(2025, 2, 1), "-1725.48", "First payment")
    shared = put(h, account, date(2025, 3, 3), "-1725.48", "One of the two")
    url = "/loans/links?from=2025-01-01&to=2025-04-10"
    assert get_json(h, url)["counts"]["proposals"] == 2
    seq = repay(h, loan, "1725.48", on="2025-03-05")
    found = get_json(h, url)
    assert (found["counts"]["proposals"], found["counts"]["ambiguous"]) == (1, 1)
    assert {r["kind"] for r in found["rows"]} == {"installment"}
    assert found["in_events"] == [{"loan_id": 1, "loan_name": "Invented loan", "count": 1}]
    page = h.call("admin", "GET", url)
    check_page(page)
    assert f"{loan}#tab-events" in page.text
    assert states(h, loan)[seq] == "ambiguous"
    choose(h, loan, seq, shared)
    found = get_json(h, f"{url}&section=applied")
    assert found["counts"] == {"proposals": 1, "ambiguous": 0, "applied": 0, "dismissed": 0}
    assert "in_events" not in found
    # that screen does not link a repayment
    key = {"loan_id": 1, "kind": "prepayment", "seq": seq, "movement_id": shared}
    post(h, "/loans/links/apply", {"links": [key]}, status=400)
    post(h, "/loans/links/dismiss", key, status=400)


def test_the_notice_after_an_import(h: Harness, account: int) -> None:
    loan = new_loan(h, account)
    entry = put(h, account, SIGNED, "100000", "Entry")
    with h.services.factory.begin() as s:
        batch = m.ImportBatch(
            source=m.BatchSource.PROFILE, kind=m.BatchKind.TRANSACTIONS, file_sha256="0" * 64,
            file_name="x.csv", file_size=1, status=m.BatchStatus.COMMITTED, counts="{}",
            created_by="test", committed_at="2025-04-09T10:00:00.000Z",
        )  # fmt: skip
        s.add(batch)
        s.flush()
        number = batch.id
    assert get_json(h, f"/import/{number}")["loan_events"] == []
    with h.services.factory.begin() as s:
        s.get_one(m.Movement, entry).import_batch_id = number
    [notice] = get_json(h, f"/import/{number}")["loan_events"]
    assert notice == {
        "loan_id": 1, "loan_name": "Invented loan", "disbursements": 1, "prepayments": 0,
    }  # fmt: skip
    page = h.call("admin", "GET", f"/import/{number}")
    check_page(page)
    assert f"{loan}#tab-events" in page.text
    choose(h, loan, 0, entry)
    assert get_json(h, f"/import/{number}")["loan_events"] == []


# --------------------------------------------------------------------- who, and what is written


def test_a_viewer_sees_the_links_and_changes_nothing(h: Harness, linked: tuple[str, int]) -> None:
    loan, seq = linked
    before = stored(h)
    assert get_json(h, f"{loan}/events.json", who="viewer")["events"]
    page = h.call("viewer", "GET", loan)
    check_page(page)
    assert "/events/" not in page.text and "/undo" not in page.text
    assert h.call("viewer", "GET", f"{loan}/events/0/movements").status_code == 403
    for path, body in (
        (f"{loan}/events/{seq}/link", {"movement_ids": [1]}),
        (f"{loan}/events/{seq}/dismiss", {"movement_ids": [1]}),
        (f"{loan}/disbursements/link", {}),
    ):
        for who in ("viewer", "guest"):
            post(h, path, body, who=who, status=403)
    for path in (f"{loan}/events.json", f"{loan}/events/day.json?date=2025-01-01"):
        assert h.call("guest", "GET", path, headers=JSON).status_code == 403
    assert stored(h) == before


def test_nothing_written_down_says_how_much_or_what(
    h: Harness, account: int, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    loan = new_loan(h, account, principal="70707.07", name="Quillfeather loan")
    entry = put(h, account, SIGNED, "70707.07", "Quillfeather entry")
    choose(h, loan, 0, entry)
    undo(h, loan, 0)
    post(h, f"{loan}/events/0/dismiss", {"movement_ids": [entry]})
    with h.services.factory() as s:
        rows = s.scalars(select(m.AuditLog).where(m.AuditLog.object_type == "loan")).all()
    kinds = [r.action for r in rows]
    assert "loan.link_apply" in kinds and "loan.link_undo" in kinds
    written = " ".join(str(r.detail) for r in rows) + caplog.text
    assert "70707" not in written and "Quillfeather" not in written


def test_linking_clears_what_was_computed(h: Harness, account: int) -> None:
    """The figures in memory follow each change, without waiting."""
    loan = new_loan(h, account)
    entry = put(h, account, SIGNED, "100000", "Entry")
    income: Callable[[], Decimal] = lambda: month(h, "2024-06")[0]  # noqa: E731
    assert income() == 100000
    choose(h, loan, 0, entry)
    assert income() == 0
    undo(h, loan, 0)
    assert income() == 100000


def test_many_events_are_looked_for_in_bounded_queries(h: Harness, account: int) -> None:
    """Hundreds of events years apart: the condition of the query is not one for each of them."""
    start = date(1999, 1, 1)
    loan = new_loan(
        h, account, signed_on=str(start), first_payment_on="1999-02-01", n_payments=600,
        principal="1000000",
    )  # fmt: skip
    with h.services.factory.begin() as s:
        s.add_all(
            m.LoanEvent(
                loan_id=1, kind="disbursement", on_date=add_months(start, k) + timedelta(days=14),
                amount=Decimal(100),
            )
            for k in range(300)
        )  # fmt: skip
    put(h, account, start + timedelta(days=14), "100", "Entry")
    h.services.data_changed()
    assert get_json(h, f"{loan}/events.json")["to_link"] == 1
