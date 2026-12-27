"""The routes of the advances to justify (SPEC 16.3.10): the right answer, invalid input and
denied access, and the locks with transfers, loans, deposits and planned items."""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.wealth.links import excluded_movements
from tests.api.conftest import Harness
from tests.api.extra_book import JSON, book, get_json, harness_at_today
from tests.golden.households import ADMIN
from tests.web.pagecheck import check_page

NAME = "Invented association trip"
ENTITY = "Imaginary Association"


@pytest.fixture
def h(tmp_path: Path) -> Harness:
    return harness_at_today(tmp_path)


@pytest.fixture
def ids(h: Harness) -> dict[str, int]:
    """The 1,000 advance of the SPEC: received, 950 spent in two purchases and 50 given back."""
    found = book(h)
    found["in"] = put(h, found["account"], date(2025, 3, 1), "1000", "Trip money")
    found["buy"] = put(h, found["account"], date(2025, 3, 10), "-900", "Trip hotel")
    found["buy2"] = put(h, found["account"], date(2025, 3, 11), "-50", "Trip lunch")
    found["back"] = put(h, found["account"], date(2025, 4, 2), "-50", "Trip leftovers")
    return found


def put(h: Harness, account: int, on: date, amount: str, text: str, **more: Any) -> int:
    value = Decimal(amount)
    with h.services.factory.begin() as s:
        row = m.Movement(
            account_id=account,
            trade_date=on,
            seq=500,
            amount=value,
            currency=more.pop("currency", "EUR"),
            origin=m.MovementOrigin.MANUAL,
            description=text,
            type=more.pop(
                "type", MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL
            ),
            **more,
        )
        s.add(row)
        s.flush()
        new = row.id
    h.services.data_changed()
    return new


def post(h: Harness, path: str, body: Any = None, who: str = "admin", status: int = 200) -> Any:
    r = h.call(who, "POST", path, json_body=body or {}, headers=JSON)
    assert r.status_code == status, (path, r.status_code, r.text)
    return r.json()


def create(h: Harness, *movements: int) -> str:
    body = {"name": NAME, "entity": ENTITY, "ids": list(movements)}
    return f"/advances/{post(h, '/advances', body, status=201)['id']}"


# --------------------------------------------------------------------- the example of the SPEC


def test_the_example_from_beginning_to_end(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"], ids["buy2"])
    data = get_json(h, url)
    assert (data["received"], data["spent"], data["own"]) == ("1000.00", "950.00", "0.00")
    assert (data["pending"], data["state"]) == ("50.00", "open")

    assert post(h, f"{url}/close", {"choice": "later", "pending": "50.00"})["state"] == "settling"
    assert post(h, f"{url}/items", {"ids": [ids["back"]]})["changed"] == 1
    data = get_json(h, url)
    assert (data["state"], data["pending"]) == ("closed", "0.00")
    assert data["closed_on"] == "2025-04-10"
    assert get_json(h, "/advances")["advances"][0]["state"] == "closed"


def test_keeping_the_difference_says_before_what_changes(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"], ids["buy2"])
    (row,) = get_json(h, url)["assume"]
    assert (row["id"], row["month"], row["side"]) == (ids["in"], "2025-03-01", "income")
    assert row["part"] == "50.00"
    assert post(h, f"{url}/close", {"choice": "assume", "pending": "50.00"})["state"] == "closed"
    data = get_json(h, url)
    assert (data["own"], data["received"], data["pending"]) == ("50.00", "950.00", "0.00")
    post(h, f"{url}/reopen")
    data = get_json(h, url)
    assert (data["own"], data["pending"], data["state"]) == ("0.00", "50.00", "open")


def test_an_own_part_and_taking_a_movement_out(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"], ids["buy2"])
    post(h, f"{url}/items/{ids['buy']}/own", {"own": "30"})
    data = get_json(h, url)
    assert (data["own"], data["spent"], data["pending"]) == ("30.00", "920.00", "80.00")
    post(h, f"{url}/items/{ids['buy']}/own", {})
    assert get_json(h, url)["own"] == "0.00"
    assert post(h, f"{url}/items/remove", {"ids": [ids["buy2"]]})["changed"] == 1
    assert get_json(h, url)["pending"] == "100.00"
    assert post(h, f"{url}/delete")["released"] == 2
    assert h.call("admin", "GET", url, headers=JSON).status_code == 404


def test_a_refund_of_a_purchase_increases_what_is_pending(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"])
    refund = put(h, ids["account"], date(2025, 3, 15), "200", "Hotel refund")
    post(h, f"{url}/items", {"ids": [refund]})
    assert get_json(h, url)["pending"] == "300.00"


def test_the_name_and_the_entity_can_be_changed(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"])
    post(h, url, {"name": "Another trip"})
    data = get_json(h, url)
    assert (data["name"], data["entity"]) == ("Another trip", None)


# --------------------------------------------------------------------- after it was closed


def test_a_closed_one_that_no_longer_adds_up_opens_again(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"], ids["buy2"], ids["back"])
    post(h, f"{url}/close")
    assert "advances_reopened" not in get_json(h, "/")["warnings"]
    with h.services.factory.begin() as s:
        s.delete(s.get_one(m.Movement, ids["back"]))
    h.services.data_changed()
    data = get_json(h, url)
    assert (data["state"], data["reopened"], data["pending"]) == ("open", True, "50.00")
    assert data["closed_on"] is None
    assert get_json(h, "/")["warnings"]["advances_reopened"] == 1
    for path in (url, "/advances", "/"):
        page = h.call("admin", "GET", path)
        check_page(page)
        assert re.search("adds up to zero|suma cero", page.text), path
    # the next change stores it as open
    post(h, f"{url}/items/{ids['buy']}/own", {"own": "0"})
    assert get_json(h, url)["reopened"] is False


def test_a_closed_one_takes_no_changes_until_it_is_reopened(
    h: Harness, ids: dict[str, int]
) -> None:
    url = create(h, ids["in"], ids["buy"], ids["buy2"], ids["back"])
    post(h, f"{url}/close")
    for path, body in (
        ("items", {"ids": [ids["open"]]}),
        ("items/remove", {"ids": [ids["buy"]]}),
        (f"items/{ids['buy']}/own", {"own": "1"}),
        ("close", {}),
    ):
        assert post(h, f"{url}/{path}", body, status=409)["error"] == "E_ADVANCE_CLOSED", path


def test_the_difference_shown_has_to_be_the_one_there_is(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"])
    for body in ({}, {"choice": "assume"}, {"choice": "assume", "pending": "50"}):
        assert post(h, f"{url}/close", body, status=409)["error"] == "E_ADVANCE_STALE"
    assert get_json(h, url)["state"] == "open"


# --------------------------------------------------------------------- invalid input


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/advances", {}),
        ("/advances", {"name": "x" * 121}),
        ("/advances", {"name": "ok", "other": 1}),
        ("/advances", {"name": "ok", "ids": [0]}),
        ("/advances", {"name": "ok", "ids": list(range(1, 502))}),
        ("{url}", {"name": ""}),
        ("{url}/items", {"ids": []}),
        ("{url}/items/remove", {"ids": ["a"]}),
        ("{url}/items/{buy}/own", {"own": "-1"}),
        ("{url}/items/{buy}/own", {"own": "NaN"}),
        ("{url}/items/{buy}/own", {"own": "900.01"}),
        ("{url}/close", {"choice": "forget", "pending": "50"}),
        ("{url}/reopen", {"x": 1}),
        ("{url}/delete", {"x": 1}),
    ],
)
def test_invalid_input(h: Harness, ids: dict[str, int], path: str, body: dict[str, Any]) -> None:
    url = create(h, ids["in"], ids["buy"])
    before = get_json(h, url)
    r = h.call(
        "admin", "POST", path.format(url=url, **ids), json_body=body, headers=JSON
    )  # fmt: skip
    assert r.status_code in (400, 422), r.text
    assert get_json(h, url) == before


def test_what_does_not_exist(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"])
    assert post(h, "/advances/999/delete", status=404)["error"] == "E_ADVANCE_NOT_FOUND"
    assert h.call("admin", "GET", "/advances/999/export", headers=JSON).status_code == 404
    r = post(h, f"{url}/items/{ids['buy']}/own", {"own": "1"}, status=404)
    assert r["error"] == "E_MOVEMENT_NOT_FOUND"
    # all or nothing
    post(h, f"{url}/items", {"ids": [ids["buy"], 99999]}, status=404)
    assert get_json(h, url)["count"] == 1
    bad = h.call("admin", "GET", f"{url}/export?format=exe", headers=JSON)
    assert bad.status_code in (400, 422)


# --------------------------------------------------------------------- who can do what


def test_a_viewer_reads_and_changes_nothing(h: Harness, ids: dict[str, int]) -> None:
    url = create(h, ids["in"], ids["buy"])
    for path in ("/advances", url, f"{url}/export"):
        assert h.call("viewer", "GET", path, headers=JSON).status_code == 200, path
    page = h.call("viewer", "GET", url)
    check_page(page)
    assert "advance-close" not in page.text and "advance-delete" not in page.text
    before = get_json(h, url)
    for path in (
        "/advances", url, f"{url}/items", f"{url}/items/remove", f"{url}/items/{ids['buy']}/own",
        f"{url}/close", f"{url}/reopen", f"{url}/delete",
    ):  # fmt: skip
        post(h, path, {"name": "x", "ids": [ids["buy2"]]}, who="viewer", status=403)
    assert get_json(h, url) == before


# --------------------------------------------------------------------- locks, both ways


def _reason(h: Harness, url: str, movement: int) -> str:
    r = post(h, f"{url}/items", {"ids": [movement]}, status=409)
    assert r["error"] == "E_ADVANCE_MOVEMENT"
    assert r["problems"] and r["detail"]["movement"] == movement
    return str(r["detail"]["reason"])


def test_what_cannot_go_into_an_advance(h: Harness, ids: dict[str, int]) -> None:
    url, acc = create(h, ids["in"]), ids["account"]
    on = date(2025, 3, 5)
    assert _reason(h, url, ids["in"]) == "taken"
    moved = put(h, acc, on, "-5", "Own transfer", type=MovementType.TRANSFER_OUT)
    assert _reason(h, url, moved) == "transfer"
    dollars = put(h, acc, on, "-5", "Dollars", currency="USD")
    assert _reason(h, url, dollars) == "currency"
    paired, other, planned, opening, paid = (put(h, acc, on, "-7", f"Row {i}") for i in range(5))
    with h.services.factory.begin() as s:
        s.add(
            m.MovementMatch(
                kind=m.MatchKind.TRANSFER, first_id=min(paired, other),
                second_id=max(paired, other), status=m.MatchStatus.APPLIED,
                original="{}", created_by="test",
            )
        )  # fmt: skip
        s.add(
            m.Deposit(
                account_id=acc, currency="EUR", principal=Decimal(7), opened_on=on,
                matures_on=date(2026, 3, 5), open_movement_id=opening, created_by="test",
            )
        )  # fmt: skip
        item = m.PlannedItem(
            direction="expense", name="Invented plan", amount=Decimal(7), currency="EUR",
            account_id=acc, first_due=on, recurrence="monthly", tracked_from=on, active=True,
            amount_kind="fixed", origin="manual",
        )  # fmt: skip
        loan = m.Loan(
            name="Invented loan", purpose="mortgage", currency="EUR", principal=Decimal(500),
            signed_on=on, first_payment_on=on, n_payments=12, frequency="monthly",
            system="french", day_count="30_360", rate_type="fixed", initial_rate_pct=Decimal(2),
        )  # fmt: skip
        s.add_all([item, loan])
        s.flush()
        s.add(
            m.LoanPaymentLink(
                loan_id=loan.id, kind="installment", seq=1, due_on=on, movement_id=paid,
                status="applied", created_by="test",
                principal=Decimal(5), interest=Decimal(2), fee=Decimal(0),
            )
        )  # fmt: skip
        s.add(
            m.PlannedLink(
                item_id=item.id, movement_id=planned, due_on=on, status="applied", created_by="test"
            )
        )
    h.services.data_changed()
    assert _reason(h, url, paired) == "transfer"
    assert _reason(h, url, opening) == "deposit"
    assert _reason(h, url, planned) == "planned"
    assert _reason(h, url, paid) == "loan"


def test_nothing_else_takes_a_movement_of_an_advance(h: Harness, ids: dict[str, int]) -> None:
    on = date(2025, 3, 10)
    with h.services.factory.begin() as s:
        first = s.get_one(m.Account, ids["account"])
        savings = m.Account(
            institution_id=first.institution_id, name="Savings", type=m.AccountType.SAVINGS,
            currency="EUR", cash_tracking=True, counts_as_liquidity=True, track_cashflow=True,
        )  # fmt: skip
        item = m.PlannedItem(
            direction="expense", name="Invented plan", amount=Decimal(900), currency="EUR",
            account_id=first.id, first_due=on, recurrence="monthly", tracked_from=on, active=True,
            amount_kind="fixed", origin="manual",
        )  # fmt: skip
        s.add_all([savings, item])
        s.flush()
        other, plan = savings.id, item.id
    entry = put(h, other, on, "900", "Arrives in savings")
    url = create(h, ids["buy"])
    attempts = (
        ("/transfers/pair", {"first_id": ids["buy"], "second_id": entry}),
        ("/deposits", {"movement_id": ids["buy"], "matures_on": "2026-03-10", "rate_pct": "2"}),
        (
            "/forecast/links/apply",
            {"links": [{"item_id": plan, "due": on.isoformat(), "movement_id": ids["buy"]}]},
        ),
    )
    for path, body in attempts:
        r = h.call("admin", "POST", path, json_body=body, headers=JSON)
        assert 400 <= r.status_code < 500, (path, r.text)
    with h.services.factory() as s:
        assert excluded_movements(s, [ids["buy"], entry]) == {ids["buy"]}
        assert s.scalars(select(m.Deposit)).all() == []
        assert s.scalars(select(m.PlannedLink)).all() == []
        assert s.scalars(select(m.MovementMatch)).all() == []
    assert proposed(h) == 0
    post(h, f"{url}/items/remove", {"ids": [ids["buy"]]})
    assert proposed(h) == 1
    post(h, f"{url}/items", {"ids": [ids["buy"]]})
    # out of the advance, each of them takes it: the advance was the reason
    for path, body in attempts:
        post(h, f"{url}/items/remove", {"ids": [ids["buy"]]})
        r = h.call("admin", "POST", path, json_body=body, headers=JSON)
        assert r.status_code in (200, 201), (path, r.text)
        _undo_all(h)
        post(h, f"{url}/items", {"ids": [ids["buy"]]})


def proposed(h: Harness) -> int | None:
    """The transfers that the application proposes."""
    span = {"start": date(2025, 3, 1), "end": date(2025, 4, 10)}
    _page, counts = h.services.matches.page_with_counts(ADMIN, **span)
    return counts["proposals"]


def _undo_all(h: Harness) -> None:
    with h.services.factory() as s:
        matches = list(
            s.scalars(select(m.MovementMatch.id).where(m.MovementMatch.status == "applied"))
        )
        deposits = list(s.scalars(select(m.Deposit.id)))
        links = list(s.scalars(select(m.PlannedLink.id).where(m.PlannedLink.status == "applied")))
    for i in matches:
        post(h, f"/transfers/matches/{i}/undo")
    for i in deposits:
        post(h, f"/deposits/{i}/delete")
    for i in links:
        post(h, f"/forecast/links/{i}/undo")


def test_a_movement_of_an_advance_keeps_its_currency_and_its_kind(
    h: Harness, ids: dict[str, int]
) -> None:
    """Its amount can be corrected, and then what is pending is another."""
    url = create(h, ids["in"], ids["buy"])
    form = {
        "account_id": ids["account"], "type": "withdrawal", "trade_date": "2025-03-10",
        "amount": "-880", "currency": "EUR",
    }  # fmt: skip
    path = f"/movements/{ids['buy']}"
    for change in ({"currency": "USD"}, {"type": "transfer_out"}):
        r = h.call("admin", "POST", path, json_body=form | change, headers=JSON)
        assert r.json()["error"] == "E_ADVANCE_MOVEMENT", r.text
    post(h, path, form)
    assert get_json(h, url)["pending"] == "120.00"


# --------------------------------------------------------------------- the movements screen


def test_the_movements_say_in_which_advance_they_are(h: Harness, ids: dict[str, int]) -> None:
    clean = get_json(h, "/movements")
    assert "advances" not in clean
    url = create(h, ids["in"], ids["buy"])
    data = get_json(h, "/movements?search=Trip")
    rows = {r["id"]: r for r in data["items"]}
    assert rows[ids["in"]]["advance"]["name"] == NAME
    assert rows[ids["in"]]["categorizable"] is False
    assert "advance" not in rows[ids["buy2"]]
    part = data["totals"][0]["advances"]
    assert (part["count"], part["income"], part["outflow"]) == (2, "1000.0000", "-900.0000")
    assert [a["name"] for a in data["advances"]] == [NAME]
    page = h.call("admin", "GET", "/movements")
    check_page(page)
    assert url in page.text and "advance-form" in page.text
    assert "advance-form" not in h.call("viewer", "GET", "/movements").text


def test_a_movement_with_an_own_part_and_no_category_is_pending_of_one(
    h: Harness, ids: dict[str, int]
) -> None:
    def pending() -> int:
        return int(get_json(h, "/")["warnings"]["uncategorized_last_month"])

    before = pending()
    url = create(h, ids["buy"])
    assert pending() == before - 1
    post(h, f"{url}/items/{ids['buy']}/own", {"own": "10"})
    assert pending() == before


# --------------------------------------------------------------------- pages, export, privacy


def test_the_pages(h: Harness, ids: dict[str, int]) -> None:
    check_page(h.call("admin", "GET", "/advances"))
    urls = [create(h), create(h, ids["in"], ids["buy"]), create(h, ids["buy2"])]
    settled = create(h, ids["back"])
    post(h, f"{settled}/close", {"choice": "assume", "pending": "-50"})
    for path in ("/advances", *urls, settled, "/", "/networth"):
        page = h.call("admin", "GET", path)
        check_page(page)
        if path != "/":
            assert "dvance" in page.text


def test_the_export_is_safe_and_audited_without_names(h: Harness, ids: dict[str, int]) -> None:
    trap = put(h, ids["account"], date(2025, 3, 3), "-1", "=HYPERLINK(1)")
    url = create(h, ids["in"], trap)
    for fmt in ("csv", "xlsx", "ods"):
        r = h.call("admin", "GET", f"{url}/export?format={fmt}")
        assert r.status_code == 200 and r.content
        assert "Invented" not in r.headers["content-disposition"]
    text = h.call("admin", "GET", f"{url}/export").content.decode("utf-8-sig")
    assert "'=HYPERLINK(1)" in text and ",=HYPERLINK" not in text and ";=HYPERLINK" not in text
    assert "1000" in text


def test_nothing_personal_in_the_audit_or_the_logs(
    h: Harness, ids: dict[str, int], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    url = create(h, ids["in"], ids["buy"])
    post(h, url, {"name": "Another secret trip", "entity": ENTITY})
    post(h, f"{url}/items/{ids['buy']}/own", {"own": "123.45"})
    h.call("admin", "GET", f"{url}/export")
    post(h, f"{url}/close", {"choice": "assume", "pending": "223.45"})
    post(h, f"{url}/delete")
    with h.services.factory() as s:
        rows = s.scalars(select(m.AuditLog)).all()
        audit = " ".join(str({c.key: getattr(r, c.key) for c in r.__table__.columns}) for r in rows)
    assert "advance" in audit
    for secret in (NAME, "Another secret trip", ENTITY, "123.45", "223.45"):
        assert secret not in audit, secret
        assert secret not in caplog.text, secret
