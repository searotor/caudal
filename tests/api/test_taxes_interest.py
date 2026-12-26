"""Withholding per deposit, rules by country and account, and the charge of each interest.
Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_interest_withholding import account, interest, move, rows
from tests.api.test_loan_previews import JSON, get, post


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def spain(h: Harness) -> None:
    post(h, "/settings", {"default_country": "ES"})


def entries(h: Harness, year: int = 2026) -> dict[int, dict[str, Any]]:
    return {e["id"]: e for e in get(h, f"/interest/list?year={year}")["entries"]}


def told(e: dict[str, Any]) -> tuple[Any, ...]:
    return e["source"], e["gross"], e["withholding"], e["net"], e["pct"], e["warning"]


def rule(h: Harness, rate: str, **more: Any) -> None:
    body = {"kind": "interest", "effective_from": "2026-01-01",
            "brackets": [{"from_amount": "0", "rate_pct": rate}], **more}  # fmt: skip
    post(h, "/settings/taxes", body)


def deposit(h: Harness, a: int, on: str, **more: Any) -> int:
    opened = move(h, a, "withdrawal", on, "-1000")
    body = {"movement_id": opened, "term_months": 3, **more}
    return int(post(h, "/deposits", body, status=201)["id"])


def pct_of(h: Harness, deposit_id: int) -> str | None:
    found = {d["id"]: d for d in get(h, "/deposits")["deposits"]}
    value = found[deposit_id]["withholding_pct"]
    return None if value is None else str(value)


def test_each_deposit_keeps_its_percentage(h: Harness) -> None:
    a = account(h)
    none = deposit(h, a, "2026-01-05")
    post(h, "/settings", {"deposit_withholding_pct": "19"})
    standard = deposit(h, a, "2026-01-06")
    zero = deposit(h, a, "2026-01-07", withholding_pct="0")
    post(h, "/settings", {"deposit_withholding_pct": "25"})
    later = deposit(h, a, "2026-01-08")
    assert [pct_of(h, x) for x in (none, standard, zero, later)] == [
        None, "19.0000", "0.0000", "25.0000",
    ]  # fmt: skip
    body = {"matures_on": "2026-04-06", "withholding_pct": "7.6"}
    post(h, f"/deposits/{standard}", body)
    assert pct_of(h, standard) == "7.6000"
    post(h, f"/deposits/{standard}", {"matures_on": "2026-04-06", "withholding_pct": "101"},
         status=400)  # fmt: skip


def test_the_default_comes_from_the_account_and_the_country(h: Harness) -> None:
    spain(h)
    a, own = account(h, "A"), account(h, "B")
    rule(h, "7.6", account_id=own)
    assert pct_of(h, deposit(h, a, "2026-01-05")) == "19.0000"
    assert pct_of(h, deposit(h, own, "2026-01-05")) == "7.6000"
    assert pct_of(h, deposit(h, a, "2025-01-05")) is None  # before the rule


def test_a_foreign_institution_needs_its_own_rule(h: Harness) -> None:
    spain(h)
    a = account(h)
    with h.services.factory.begin() as s:
        found = s.scalar(select(m.Institution).join(m.Account).where(m.Account.id == a))
        assert found is not None
        found.country = "FR"
    iid = interest(h, a, "2026-02-01", "100")
    move(h, a, "tax", "2026-02-02", "-30")
    e = entries(h)[iid]
    assert (e["expected"], e["warning"], e["no_rule"]) == (None, False, "foreign")
    assert pct_of(h, deposit(h, a, "2026-01-05")) is None
    rule(h, "30", account_id=a)
    e = entries(h)[iid]
    assert (e["expected"], e["warning"], e["no_rule"]) == ("30.00", False, None)


def test_each_interest_with_its_withholding_and_warnings(h: Harness) -> None:
    spain(h)
    a = account(h)
    odd = interest(h, a, "2026-02-01", "100")
    move(h, a, "tax", "2026-02-02", "-25")
    carried = interest(h, a, "2026-03-01", "81", tax="19")
    plain = interest(h, a, "2026-04-01", "200")
    charge = move(h, a, "withdrawal", "2026-04-03", "-38")  # no category, but 19 %
    found = entries(h)
    assert told(found[odd]) == ("auto", "100.00", "25.00", "75.00", "25.00", True)
    assert told(found[carried]) == ("carried", "100.00", "19.00", "81.00", "19.00", False)
    assert told(found[plain]) == ("auto", "200.00", "38.00", "162.00", "19.00", False)
    assert found[plain]["charge"]["id"] == charge
    assert found[plain]["charge"]["uncategorized"] is True
    assert rows(h, 2026)[a]["withholding"] == "82.00"
    page = h.call("admin", "GET", "/interest/list?year=2026")
    assert page.status_code == 200
    for text in ("badge-warn", f"/movements/{charge}/category", f"/interest/links/{odd}"):
        assert text in page.text
    post(h, f"/movements/{charge}/category",
         {"category_id": get(h, "/interest/list?year=2026")["taxes_category_id"]})  # fmt: skip
    assert entries(h)[plain]["charge"]["uncategorized"] is False


def test_the_choice_by_hand_is_kept(h: Harness) -> None:
    spain(h)
    a = account(h)
    iid = interest(h, a, "2026-02-01", "100")
    right = move(h, a, "tax", "2026-02-02", "-19")
    late = move(h, a, "tax", "2026-02-20", "-21")
    link = f"/interest/links/{iid}"

    post(h, link, {})  # it has none
    assert told(entries(h)[iid])[:3] == ("removed", None, None)
    move(h, a, "tax", "2026-02-03", "-19")  # a new charge does not undo the choice
    assert entries(h)[iid]["source"] == "removed"

    post(h, link, {"charge_id": late})
    assert told(entries(h)[iid]) == ("manual", "100.00", "21.00", "79.00", "21.00", False)
    other = interest(h, a, "2026-02-19", "100")
    assert entries(h)[other]["source"] == "none"  # the chosen charge is taken
    post(h, f"/interest/links/{other}", {"charge_id": late}, status=409)

    post(h, f"{link}/reset", {})
    found = entries(h)
    assert found[iid]["charge"]["id"] == right
    assert found[other]["charge"]["id"] == late
    with h.services.factory() as s:
        actions = set(s.scalars(select(m.AuditLog.action)))
    assert {"interest_link.create", "interest_link.update", "interest_link.delete"} <= actions


def test_what_cannot_be_chosen(h: Harness) -> None:
    a, b = account(h, "A"), account(h, "B")
    iid = interest(h, a, "2026-02-01", "100")
    for charge in (
        move(h, b, "tax", "2026-02-02", "-19"),  # another account
        move(h, a, "tax", "2026-02-02", "-101"),  # larger than the interest
        move(h, a, "tax", "2026-05-02", "-19"),  # too far
        move(h, a, "contribution", "2026-02-02", "19"),  # not a charge
    ):
        post(h, f"/interest/links/{iid}", {"charge_id": charge}, status=400)
    post(h, "/interest/links/999999", {}, status=404)
    post(h, f"/interest/links/{iid}", {"charge_id": "x"}, status=400)
    post(h, f"/interest/links/{iid}", {"other": 1}, status=400)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/interest/links/1", {}),
        ("/interest/links/1/reset", {}),
        ("/settings/taxes",
         {"kind": "interest", "effective_from": "2026-01-01",
          "brackets": [{"from_amount": "0", "rate_pct": "19"}]}),
        ("/settings/taxes/delete",
         {"kind": "interest", "country": "ES", "effective_from": "2026-01-01"}),
    ],
)  # fmt: skip
def test_only_an_administrator_writes_and_with_the_token(
    h: Harness, path: str, body: dict[str, Any]
) -> None:
    for who, csrf in (("viewer", True), ("admin", False)):
        answer = h.call(who, "POST", path, json_body=body, headers=dict(JSON), csrf=csrf)
        assert answer.status_code == 403, (who, answer.text)


def test_a_viewer_reads_the_list_without_controls(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2026-02-01", "100")
    move(h, a, "tax", "2026-02-02", "-19")
    page = h.call("viewer", "GET", "/interest/list?year=2026")
    assert page.status_code == 200 and "/interest/links/" not in page.text
    assert h.call("guest", "GET", "/interest/list?year=2026").status_code == 403


def test_the_rules_of_the_settings(h: Harness) -> None:
    rules = get(h, "/settings")["taxes"]["rules"]
    assert [(r["country"], r["kind"], r["effective_from"], r["brackets"][0]["rate_pct"])
            for r in rules] == [
        ("ES", k, "2026-01-01", "19.0000") for k in ("dividend", "fund", "interest")
    ]  # fmt: skip
    # without a country there is nowhere to write a general rule
    body = {"kind": "interest", "effective_from": "2027-01-01",
            "brackets": [{"from_amount": "0", "rate_pct": "20"}]}  # fmt: skip
    post(h, "/settings/taxes", body, status=400)
    spain(h)
    post(h, "/settings/taxes", body)
    post(h, "/settings/taxes", {**body, "basis": "year", "brackets": [
        {"from_amount": "0", "rate_pct": "0"}, {"from_amount": "1020", "rate_pct": "30"}]})  # fmt: skip
    assert len(get(h, "/settings")["taxes"]["rules"]) == 4  # replaced, not added
    for brackets in (
        [{"from_amount": "5", "rate_pct": "19"}],
        [{"from_amount": "0", "rate_pct": "19"}, {"from_amount": "0", "rate_pct": "20"}],
        [{"from_amount": "0", "rate_pct": "101"}],
        [],
    ):
        post(h, "/settings/taxes", {**body, "brackets": brackets}, status=400)
    key = {"kind": "interest", "country": "ES", "effective_from": "2027-01-01"}
    post(h, "/settings/taxes/delete", key)
    post(h, "/settings/taxes/delete", key, status=404)
    page = h.call("admin", "GET", "/settings").text
    assert 'id="taxes"' in page and "/settings/taxes/delete" in page
