"""Term deposits inside a savings account, end to end (0.1.0.dev13). Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.cashflow.counted import load_counted
from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from app.db.repository import SqlLedgerRepository
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import JSON, get, post

OPEN_MEMO = "IMPOSICION PLAZO INVENTADO"


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def book(h: Harness) -> dict[str, int]:
    inst = post(h, "/institutions", {"name": "Invented Bank"}, status=201)["id"]
    account = post(h, "/accounts", {"institution_id": inst, "name": "Savings", "type": "savings",
                                    "currency": "EUR"}, status=201)["id"]  # fmt: skip

    def move(kind: str, on: str, amount: str, memo: str) -> int:
        body = {"account_id": account, "type": kind, "trade_date": on, "amount": amount,
                "currency": "EUR", "description": memo}  # fmt: skip
        return int(post(h, "/movements", body, status=201)["id"])

    return {
        "account": account,
        "salary": move("contribution", "2025-01-02", "10000", "Invented transfer in"),
        "open": move("withdrawal", "2025-03-03", "-6000", OPEN_MEMO),
        "close": move("contribution", "2025-06-03", "6060", "VENCIMIENTO PLAZO INVENTADO"),
        "other": move("contribution", "2025-06-05", "6500", "Invented refund"),
    }


def value(h: Harness, account: int, day: str) -> tuple[Decimal, Decimal]:
    """(value of the account, cash balance) on `day`."""
    on = date.fromisoformat(day)
    calc = Calculator(SqlLedgerRepository(h.services.factory).load(on))
    return calc.value(Scope(ScopeKind.ACCOUNT, account), on), calc.cash_balance(account, "EUR", on)


def counted(h: Harness) -> list[Any]:
    with h.services.factory() as session:
        return load_counted(session, None).rows


def test_a_deposit_has_no_step_and_only_its_interest_is_income(h: Harness) -> None:
    ids = book(h)
    assert value(h, ids["account"], "2025-04-01") == (Decimal("4000"), Decimal("4000"))
    assert any(r.movement_id == ids["open"] for r in counted(h))  # an expense until marked

    found = get(h, "/deposits/candidates?q=imposicion")["candidates"]
    assert [c["id"] for c in found] == [ids["open"]]
    deposit = post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)["id"]

    assert value(h, ids["account"], "2025-04-01") == (Decimal("10000"), Decimal("4000"))
    page = get(h, "/deposits")
    [proposal] = page["proposals"]
    assert proposal["status"] == "proposal"  # 6500 is above any interest it could earn
    assert [e["id"] for e in proposal["entries"]] == [ids["close"]]
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["close"]})

    assert value(h, ids["account"], "2025-06-02") == (Decimal("10000"), Decimal("4000"))
    assert value(h, ids["account"], "2025-06-03")[0] == Decimal("10060")
    rows = {r.movement_id: r for r in counted(h)}
    assert ids["open"] not in rows
    interest = rows[ids["close"]]
    assert (interest.side, interest.value, interest.part) == (
        "income",
        Decimal("60.00"),
        "interest",
    )

    year = get(h, "/interest?year=2025")
    assert year["total"] == "60.00" and year["months"][5] == "60.00"
    [d] = year["deposits"]
    assert (d["net"], d["withholding"], d["gross"], d["days"]) == ("60.00", "0.00", "60.00", 92)
    assert d["annual_pct"] == "3.97"  # 60 / 6000 × 365 / 92

    post(h, "/settings", {"deposit_withholding_pct": "19"})  # only for new deposits
    [d] = get(h, "/interest?year=2025")["deposits"]
    assert (d["withholding"], d["gross"]) == ("0.00", "60.00")
    post(h, f"/deposits/{deposit}", {"matures_on": "2025-06-03", "withholding_pct": "19"})
    [d] = get(h, "/interest?year=2025")["deposits"]
    assert (d["withholding"], d["gross"]) == ("14.07", "74.07")


def test_the_movements_of_a_deposit_are_locked_and_the_mark_can_be_undone(h: Harness) -> None:
    ids = book(h)
    deposit = post(h, "/deposits", {"movement_id": ids["open"], "matures_on": "2025-06-03"},
                   status=201)["id"]  # fmt: skip
    post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=409)
    body = {"account_id": ids["account"], "type": "withdrawal", "trade_date": "2025-03-03",
            "amount": "-5000", "currency": "EUR", "description": OPEN_MEMO}  # fmt: skip
    answer = h.call("admin", "POST", f"/movements/{ids['open']}", json_body=body, headers=JSON)
    assert answer.status_code == 409 and answer.json()["error"] == "E_MOVEMENT_HAS_DEPOSIT"
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["salary"]}, status=400)
    post(h, f"/deposits/{deposit}/delete")
    assert value(h, ids["account"], "2025-04-01") == (Decimal("4000"), Decimal("4000"))
    assert any(r.movement_id == ids["open"] for r in counted(h))


def test_the_concept_suggests_the_next_one_and_a_renewal_is_chained(h: Harness) -> None:
    ids = book(h)
    first = post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)["id"]
    post(h, f"/deposits/{first}/close", {"movement_id": ids["close"]})
    again = int(post(h, "/movements", {"account_id": ids["account"], "type": "withdrawal",
                                       "trade_date": "2025-06-04", "amount": "-6060",
                                       "currency": "EUR", "description": OPEN_MEMO},
                     status=201)["id"])  # fmt: skip
    assert [x["id"] for x in get(h, "/deposits")["suggested"]] == [again]
    post(h, "/deposits/bulk", {"movement_ids": [again], "term_months": 6})
    deposits = {d["id"]: d for d in get(h, "/deposits")["deposits"]}
    [new] = [d for d in deposits.values() if d["id"] != first]
    assert new["renewed_from_id"] == first and deposits[first]["renewed_by_id"] == new["id"]
    assert get(h, "/deposits")["suggested"] == []
    # 10 060 after the first one, plus the refund; the cash is 4 000 + 6 060 + 6 500 − 6 060
    assert value(h, ids["account"], "2025-07-01") == (Decimal("16560"), Decimal("10500"))


def test_the_interest_export_is_protected(h: Harness) -> None:
    ids = book(h)
    deposit = post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)["id"]
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["close"]})
    answer = h.call("admin", "GET", "/interest/export?year=2025&format=csv")
    assert answer.status_code == 200
    text = answer.content.decode("utf-8-sig")
    assert "60.00" in text or "60" in text
    assert "\n=" not in text and ',"=' not in text


def test_the_pages_render(h: Harness) -> None:
    ids = book(h)
    deposit = post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)["id"]
    account = h.call("admin", "GET", f"/accounts/{ids['account']}").text
    assert '/deposits">' in account  # the money in deposit, apart from the cash
    for path in ("/deposits", "/deposits/candidates", "/deposits/candidates?q=plazo",
                 "/interest", "/interest?year=2025", "/settings", "/movements"):  # fmt: skip
        answer = h.call("admin", "GET", path)
        assert answer.status_code == 200, (path, answer.text[:300])
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["close"]})
    page = h.call("admin", "GET", "/deposits").text
    assert "Vencimientos por confirmar" not in page and f'id="deposit-{deposit}"' in page
    listing = h.call("admin", "GET", "/movements").text
    assert f"/deposits#deposit-{deposit}" in listing


def test_a_deposit_movement_cannot_become_a_transfer(h: Harness) -> None:
    ids = book(h)
    deposit = post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)["id"]
    inst = post(h, "/institutions", {"name": "Other Invented Bank"}, status=201)["id"]
    other = post(h, "/accounts", {"institution_id": inst, "name": "Current", "type": "current",
                                  "currency": "EUR"}, status=201)["id"]  # fmt: skip
    entry = post(h, "/movements", {"account_id": other, "type": "contribution",
                                   "trade_date": "2025-03-03", "amount": "6000",
                                   "currency": "EUR"}, status=201)["id"]  # fmt: skip
    answer = h.call("admin", "POST", "/transfers/pair",
                    json_body={"first_id": ids["open"], "second_id": entry}, headers=JSON)  # fmt: skip
    assert answer.status_code in (400, 409)
    assert [d["id"] for d in get(h, "/deposits")["deposits"]] == [deposit]
    assert value(h, ids["account"], "2025-04-01") == (Decimal("10000"), Decimal("4000"))


def test_the_ledger_leaves_out_a_deposit_opened_after_its_end(h: Harness) -> None:
    ids = book(h)
    post(h, "/deposits", {"movement_id": ids["open"], "term_months": 3}, status=201)
    repo = SqlLedgerRepository(h.services.factory)
    assert repo.load(date(2025, 3, 2)).deposits == ()
    assert len(repo.load(date(2025, 3, 3)).deposits) == 1


def test_the_dates_and_percentages_are_shown_as_text(h: Harness) -> None:
    """0.1.0.dev14: the maturity date was escaped as markup and the percentages, which are
    already points, were multiplied by 100 again. Invented figures."""
    ids = book(h)
    body = {"movement_id": ids["open"], "term_months": 3, "rate_pct": "4"}
    deposit = post(h, "/deposits", body, status=201)["id"]
    page = h.call("admin", "GET", "/deposits").text
    assert "&lt;time" not in page and "03/06/2025" in page
    assert "4,00\u00a0%" in page or "4,00&nbsp;%" in page
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["close"]})
    for path in ("/deposits", "/interest?year=2025"):
        text = h.call("admin", "GET", path).text
        assert "3,97&nbsp;%" in text and "397," not in text, path  # 60 / 6000 × 365 / 92
        assert "Rentabilidad anual neta" in text, path
