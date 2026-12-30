"""Recurring expenses (SPEC 16.3.6) and the observations (16.3.7) over HTTP: the right answer,
invalid input, denied access and the effect of each answer. Every name and amount is invented."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc.cashflow import add_months
from app.core.types import SYSTEM_ACTOR, Actor, MovementType, Role
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.extra_book import JSON, get_json
from tests.web.pagecheck import check_page

APRIL = date(2025, 4, 1)
URL = "/budget/recurring"


@pytest.fixture
def clock() -> list[date]:
    return [date(2025, 4, 10)]


@pytest.fixture
def h(tmp_path: Path, clock: list[date]) -> Harness:
    from app.auth.modes import Mode

    return build_harness(tmp_path, Mode.INGRESS, app_options={"today": lambda: clock[0]})


def add(h: Harness, on: date, amount: str, party: str, category: int | None = None) -> int:
    value = Decimal(amount)
    with h.services.factory.begin() as s:
        row = m.Movement(
            account_id=1,
            type=MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL,
            trade_date=on,
            seq=len(s.scalars(select(m.Movement.id)).all()) + 1,
            amount=value,
            currency="EUR",
            origin=m.MovementOrigin.MANUAL,
            counterparty=party,
            category_id=category,
            category_source=None if category is None else m.CategorySource.MANUAL,
        )
        s.add(row)
        s.flush()
        ident = row.id
    h.services.data_changed()
    return ident


@pytest.fixture
def book(h: Harness) -> dict[str, int]:
    """A year up to March 2025: a gym of 35 and a music service that went from 9.99 to 10.99 in
    March, both monthly, and a bank fee in April."""
    with h.services.factory.begin() as s:
        s.add(m.Institution(id=1, name="Invented"))
        s.flush()
        s.add(
            m.Account(
                id=1,
                institution_id=1,
                name="Current",
                type=m.AccountType.CURRENT,
                currency="EUR",
                cash_tracking=True,
                counts_as_liquidity=True,
                track_cashflow=True,
            )
        )
        fees = s.scalar(select(m.Category.id).where(m.Category.system_key == "expense.bank_fees"))
    assert fees is not None
    for k in range(12, 0, -1):
        month = add_months(APRIL, -k)
        add(h, month.replace(day=3), "-35", "Gym Wave Demo")
        add(h, month.replace(day=8), "-10.99" if k == 1 else "-9.99", "Music Lantern Demo")
    add(h, date(2025, 4, 2), "-6", "Invented Bank fee", fees)
    return {"fees": fees}


def items(h: Harness) -> dict[str, dict[str, Any]]:
    return {x["label"]: x for x in get_json(h, URL)["items"]}


def ident(x: dict[str, Any]) -> dict[str, str]:
    return {k: x[k] for k in ("group_kind", "group_key", "currency")}


def post(h: Harness, path: str, body: dict[str, Any], who: str = "admin", status: int = 200) -> Any:
    r = h.call(who, "POST", path, json_body=body, headers=JSON)
    assert r.status_code == status, (path, r.text)
    return r.json()


def answer(h: Harness, name: str, reply: str) -> dict[str, str]:
    body = ident(items(h)[name])
    post(h, f"{URL}/answer", {**body, "answer": reply})
    return body


def test_the_report_dearest_first(h: Harness, book: dict[str, int]) -> None:
    found = get_json(h, URL)["items"]
    assert [x["label"] for x in found] == ["Gym Wave Demo", "Music Lantern Demo"]
    music = found[1]
    assert (music["periodicity"], music["per_year"]) == ("monthly", 12)
    assert Decimal(music["yearly"]) == Decimal("131.88")  # 10.99 x 12
    assert music["last_on"] == "2025-03-08"
    assert Decimal(music["price_change"]["before"]) == Decimal("9.99")
    page = h.call("admin", "GET", URL)
    check_page(page)
    assert "Gym Wave Demo" in page.text and "/budget/recurring/answer" in page.text


def test_keep_is_quiet_until_the_price_changes(
    h: Harness, book: dict[str, int], clock: list[date]
) -> None:
    body = answer(h, "Music Lantern Demo", "keep")
    x = items(h)["Music Lantern Demo"]
    assert (x["answer"], x["changed"], x["price_change"]) == ("keep", False, None)
    assert [o.kind for o in top(h)] == ["bank_fees"]  # the rise is quiet too
    clock[0] = date(2025, 5, 10)
    add(h, date(2025, 4, 8), "-12.99", "Music Lantern Demo")
    x = items(h)["Music Lantern Demo"]
    assert (x["answer"], x["changed"]) == ("keep", True)
    post(h, f"{URL}/answer/undo", body)
    assert items(h)["Music Lantern Demo"]["answer"] is None


def test_cancel_warns_only_of_a_later_charge(
    h: Harness, book: dict[str, int], clock: list[date]
) -> None:
    body = answer(h, "Gym Wave Demo", "cancel")
    data = get_json(h, URL)
    assert data["charged"] == [] and items(h)["Gym Wave Demo"]["charged_again"] is False
    clock[0] = date(2025, 5, 5)
    add(h, date(2025, 5, 3), "-35", "Gym Wave Demo")
    [charged] = get_json(h, URL)["charged"]
    assert (charged["on"], Decimal(charged["amount"])) == ("2025-05-03", Decimal(35))
    assert items(h)["Gym Wave Demo"]["charged_again"] is True
    check_page(h.call("admin", "GET", URL))
    post(h, f"{URL}/answer/undo", body)
    assert get_json(h, URL)["charged"] == []


def test_a_cancelled_one_no_longer_on_the_list_is_still_warned_about(
    h: Harness, book: dict[str, int], clock: list[date]
) -> None:
    answer(h, "Gym Wave Demo", "cancel")
    clock[0] = date(2025, 12, 5)  # long dead, and charged once again
    add(h, date(2025, 12, 1), "-35", "Gym Wave Demo")
    data = get_json(h, URL)
    assert [x["label"] for x in data["charged"]] == ["Gym Wave Demo"]


def test_not_recurring_leaves_the_estimate_too(h: Harness, book: dict[str, int]) -> None:
    """End to end: it is no longer a receipt, and what was paid counts once, as usual spending."""
    viewer = Actor("user", "2", Role.VIEWER)
    before = h.services.estimates.estimate(viewer)
    assert any(r.amount == Decimal(35) for r in before.receipts)
    total = before.total(before.months[1], "expense")
    body = answer(h, "Gym Wave Demo", "not_recurring")
    after = h.services.estimates.estimate(viewer)
    assert not any(r.amount == Decimal(35) for r in after.receipts)
    assert after.total(after.months[1], "expense") == total
    assert "Gym Wave Demo" not in items(h)
    [other] = get_json(h, URL)["others"]
    assert (other["label"], other["answer"]) == ("Gym Wave Demo", "not_recurring")
    page = h.call("admin", "GET", URL)
    check_page(page)
    assert "Gym Wave Demo" in page.text
    post(h, f"{URL}/answer/undo", body)
    assert "Gym Wave Demo" in items(h)


def top(h: Harness, month: date = APRIL) -> list[Any]:
    return h.services.observations.top(SYSTEM_ACTOR, month)


def test_observations_of_the_month_and_their_dismissal(h: Harness, book: dict[str, int]) -> None:
    found = {o.kind: o for o in top(h)}
    assert set(found) == {"price_rise", "bank_fees"}
    rise, fees = found["price_rise"], found["bank_fees"]
    assert (rise.figure, rise.label, rise.base) == (Decimal(12), "Music Lantern Demo", "EUR")
    assert rise.href.startswith("/movements?cpt=") and "Music" not in rise.href
    assert fees.href == (
        f"/movements?category={book['fees']}&children=1&counted=1&from=2025-01-01&to=2025-04-30"
    )
    assert h.call("viewer", "GET", rise.href).status_code == 200
    body = {"kind": "price_rise", "subject": rise.subject, "month": "2025-04"}
    post(h, "/budget/observations/dismiss", body)
    assert [o.kind for o in top(h)] == ["bank_fees"]
    post(h, "/budget/observations/dismiss", body)  # twice is the same
    assert top(h, date(2025, 5, 1)) == []  # a month to come


def test_a_double_charge_links_to_both(h: Harness, book: dict[str, int]) -> None:
    add(h, date(2025, 4, 3), "-35", "Gym Wave Demo")
    add(h, date(2025, 4, 5), "-35", "Gym Wave Demo")
    [x] = [o for o in top(h) if o.kind == "double_charge"]
    assert x.href.endswith("&from=2025-04-03&to=2025-04-05")
    shown = h.call("admin", "GET", x.href, headers=JSON).json()
    assert shown["total"] == 2


@pytest.mark.parametrize("locale", ["es", "en"])
def test_the_fragment_of_the_observations(h: Harness, book: dict[str, int], locale: str) -> None:
    add(h, date(2025, 4, 3), "-35", "Gym Wave Demo")
    add(h, date(2025, 4, 5), "-35", "<b>Gym</b> Wave Demo")
    add(h, date(2025, 4, 5), "-35", "Gym Wave Demo")
    for _ in range(3):
        add(h, date(2025, 4, 6), "-2", "Kiosk Demo")
    env = h.services.templates
    catalog = h.services.translations(locale)
    template = env.get_template("budget/_observations.html")
    html = template.render(
        observations=top(h), locale=locale, base_path="/base", is_admin=True, mode="ingress",
        csrf_token="t", _=catalog.gettext, gettext=catalog.gettext, ngettext=catalog.ngettext,
    )  # fmt: skip
    assert "<b>Gym</b>" not in html and "&lt;span" not in html
    assert html.count('action="/base/budget/observations/dismiss"') == 4
    assert 'href="/base/movements?' in html and "Music Lantern Demo" in html


def test_the_export(h: Harness, book: dict[str, int]) -> None:
    add(h, date(2025, 4, 1), "-1", "=Formula Demo")
    r = h.call("viewer", "GET", f"{URL}/export?format=csv")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    assert [row[0] for row in rows[1:]] == ["Gym Wave Demo", "Music Lantern Demo"]
    assert rows[1][6].replace(",", ".") == "420.00"
    for fmt in ("xlsx", "ods"):
        r = h.call("admin", "GET", f"{URL}/export?format={fmt}")
        assert r.status_code == 200 and r.content.startswith(b"PK"), fmt


@pytest.mark.parametrize(
    ("path", "change"),
    [
        (f"{URL}/answer", {"answer": "forget"}),
        (f"{URL}/answer", {}),
        (f"{URL}/answer", {"answer": "keep", "group_key": "Gym Wave Demo"}),
        (f"{URL}/answer", {"answer": "keep", "group_kind": "category"}),
        (f"{URL}/answer", {"answer": "keep", "currency": "euros"}),
        (f"{URL}/answer", {"answer": "keep", "amount": "1"}),
        (f"{URL}/answer/undo", {"other": 1}),
        ("/budget/observations/dismiss", {}),
    ],
)
def test_invalid_input(h: Harness, book: dict[str, int], path: str, change: dict[str, Any]) -> None:
    body = {**ident(items(h)["Gym Wave Demo"]), **change}
    post(h, path, body, status=400)
    assert items(h)["Gym Wave Demo"]["answer"] is None


def test_what_does_not_exist(h: Harness, book: dict[str, int]) -> None:
    body = {"group_kind": "text", "group_key": "0" * 64, "currency": "EUR"}
    for path, sent in ((f"{URL}/answer", {**body, "answer": "keep"}), (f"{URL}/answer/undo", body)):
        assert post(h, path, sent, status=404)["error"] == "E_RECURRING_NOT_FOUND"
    sent = {"kind": "growth", "subject": "1", "month": "2025-04"}
    r = post(h, "/budget/observations/dismiss", sent, status=404)
    assert r["error"] == "E_OBSERVATION_NOT_FOUND"
    assert post(h, "/budget/observations/dismiss", {**sent, "month": "x"}, status=400)
    assert h.call("admin", "GET", f"{URL}/export?format=exe", headers=JSON).status_code == 400


def test_a_viewer_reads_and_changes_nothing(h: Harness, book: dict[str, int]) -> None:
    body = ident(items(h)["Gym Wave Demo"])
    page = h.call("viewer", "GET", URL)
    check_page(page)
    assert "/budget/recurring/answer" not in page.text
    for path, sent in (
        (f"{URL}/answer", {**body, "answer": "keep"}),
        (f"{URL}/answer/undo", body),
        ("/budget/observations/dismiss", {"kind": "growth", "subject": "1", "month": "2025-04"}),
    ):
        post(h, path, sent, who="viewer", status=403)
    for path in (URL, f"{URL}/export"):
        assert h.call("guest", "GET", path, headers=JSON).status_code == 403, path
    assert h.call("admin", "POST", f"{URL}/answer", json_body=body, csrf=False).status_code == 403


def test_the_route_comes_before_the_one_of_a_month() -> None:
    from app.api.routes import load_all
    from app.api.routing import ROUTES

    load_all()
    gets = [r.path for r in ROUTES if r.method == "GET" and r.path.startswith("/budget")]
    assert gets[0] == URL


# ------------------------------------------------- one bill with several texts (SPEC 16.3.15)

CODES = ("ABKQ", "TRMN", "PLOW", "XEDA")


def changing(h: Harness, codes: tuple[str, ...] = CODES, day: int = 6) -> list[int]:
    insurance = h.services.factory
    with insurance() as s:
        category = s.scalar(
            select(m.Category.id).where(m.Category.system_key == "expense.insurance")
        )
    return [
        add(h, add_months(APRIL, k - len(codes)).replace(day=day), "-61.20",
            f"Recibo Seguros Quimera {code}", category)
        for k, code in enumerate(codes)
    ]  # fmt: skip


def monthly(h: Harness, status: int = 200, reply: str = "yes", who: str = "admin") -> None:
    [question] = get_json(h, URL)["monthly"]
    post(h, f"{URL}/monthly/{question['id']}", {"answer": reply}, who, status)


def test_a_changing_text_is_asked_and_yes_is_learned(
    h: Harness, book: dict[str, int], clock: list[date]
) -> None:
    changing(h)
    [question] = get_json(h, URL)["monthly"]
    assert (question["count"], question["name"]) == (4, "Recibo Seguros Quimera XEDA")
    assert Decimal(question["amount"]) == Decimal("61.20")
    assert get_json(h, URL)["possible"] == []  # none of them is asked as a yearly one
    page = h.call("admin", "GET", URL)
    check_page(page)
    assert f"{URL}/monthly/{question['id']}" in page.text
    assert "#budget-monthly" in h.call("admin", "GET", "/budget/2025-04").text
    assert f"{URL}/monthly/" not in h.call("viewer", "GET", URL).text

    monthly(h, 403, who="viewer")
    monthly(h, 400, reply="perhaps")
    post(h, f"{URL}/monthly/1", {"answer": "yes"}, status=404)
    post(h, f"{URL}/monthly/{2**63}", {"answer": "yes"}, status=404)
    monthly(h)
    assert get_json(h, URL)["monthly"] == []
    found = items(h)["Recibo Seguros Quimera XEDA"]
    assert (found["periodicity"], found["group_kind"], found["possible"]) == (
        "monthly", "group", False,
    )  # fmt: skip

    # the next one has yet another text: it goes with them, and the daily job keeps it there
    add(h, date(2025, 4, 6), "-61.20", "Recibo Seguros Quimera WOZU")
    assert items(h)["Recibo Seguros Quimera XEDA"]["last_on"] == "2025-04-06"
    assert h.services.recurring.follow_bills() == 1
    h.services.data_changed()
    assert h.services.recurring.follow_bills() == 0
    [group] = get_json(h, "/counterparties")["groups"]
    assert len(group["texts"]) == 5
    # and it can be taken out: it is not added again
    out = next(t["key"] for t in group["texts"] if "WOZU" in t["label"])
    post(h, f"/counterparties/{group['id']}/split", {"keys": [out]})
    assert h.services.recurring.follow_bills() == 0
    assert items(h)["Recibo Seguros Quimera XEDA"]["last_on"] == "2025-03-06"


def test_no_is_not_asked_again(h: Harness, book: dict[str, int], clock: list[date]) -> None:
    changing(h)
    monthly(h, reply="no")
    clock[0] = date(2025, 5, 10)
    add(h, date(2025, 4, 6), "-61.20", "Recibo Seguros Quimera WOZU")
    found = get_json(h, URL)
    assert (found["monthly"], found["possible"]) == ([], [])
    assert "Recibo Seguros Quimera WOZU" not in items(h)


def test_only_an_admin_answers(h: Harness) -> None:
    service = h.services.recurring
    guest = Actor("user", "9", Role.GUEST)
    with pytest.raises(PermissionError):
        service.answer_monthly(guest, 1, True)
    with pytest.raises(PermissionError):
        service.monthly_questions(guest)
    with pytest.raises(PermissionError):
        service.follow_bills(Actor("user", "2", Role.VIEWER))


def test_yes_keeps_what_was_said_of_one_of_the_texts(
    h: Harness, book: dict[str, int], clock: list[date]
) -> None:
    """«I am going to cancel it» of the old text still warns when the bill is charged again."""
    old = "Recibo Seguros Quimera"
    for k in range(6, 3, -1):
        add(h, add_months(APRIL, -k).replace(day=6), "-61.20", old, None)
    clock[0] = date(2025, 1, 15)
    h.services.data_changed()
    answer(h, old, "cancel")
    clock[0] = date(2025, 4, 10)
    changing(h, CODES[:3])
    monthly(h)
    found = items(h)["Recibo Seguros Quimera PLOW"]
    assert (found["group_kind"], found["answer"]) == ("group", "cancel")
    assert len(get_json(h, URL)["charged"]) == 1
