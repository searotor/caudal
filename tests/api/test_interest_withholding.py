"""Whether the interest of an account is net: what the movements say and what the user answers.
Invented data only."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import JSON, get, post


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def account(h: Harness, name: str = "Savings") -> int:
    inst = post(h, "/institutions", {"name": f"Invented Bank {name}"}, status=201)["id"]
    body = {"institution_id": inst, "name": name, "type": "savings", "currency": "EUR"}
    return int(post(h, "/accounts", body, status=201)["id"])


def move(
    h: Harness,
    account_id: int,
    kind: str,
    on: str,
    amount: str,
    *,
    category: str | None = None,
    tax: str | None = None,
) -> int:
    body = {"account_id": account_id, "type": kind, "trade_date": on, "amount": amount,
            "currency": "EUR"}  # fmt: skip
    if tax is not None:
        body["tax"] = tax
    movement = int(post(h, "/movements", body, status=201)["id"])
    if category is not None:
        with h.services.factory.begin() as s:
            found = s.scalar(select(m.Category.id).where(m.Category.system_key == category))
            s.execute(
                update(m.Movement)
                .where(m.Movement.id == movement)
                .values(category_id=found, category_source="manual")
            )
    return movement


def interest(h: Harness, account_id: int, on: str, amount: str, **kw: Any) -> int:
    return move(h, account_id, "interest", on, amount, category="income.interest", **kw)


def rows(h: Harness, year: int = 2025) -> dict[int, dict[str, Any]]:
    return {r["account_id"]: r for r in get(h, f"/interest?year={year}")["by_account"]}


def figures(row: dict[str, Any]) -> tuple[Any, ...]:
    return row["state"], row["received"], row["gross"], row["withholding"], row["net"]


def test_the_tax_of_the_movement_and_the_charges_found_apart(h: Harness) -> None:
    carried, by_type, by_category = account(h, "A"), account(h, "B"), account(h, "C")
    interest(h, carried, "2025-02-01", "81", tax="19")
    interest(h, by_type, "2025-02-01", "100")
    move(h, by_type, "tax", "2025-02-08", "-19")  # the last day of the window
    interest(h, by_category, "2025-02-01", "50")
    move(h, by_category, "withdrawal", "2025-02-01", "-9.50", category="expense.taxes")

    found = rows(h)
    assert figures(found[carried]) == ("detected", "81.00", "100.00", "19.00", "81.00")
    assert figures(found[by_type]) == ("detected", "81.00", "100.00", "19.00", "81.00")
    assert figures(found[by_category]) == ("detected", "40.50", "50.00", "9.50", "40.50")
    data = get(h, "/interest?year=2025")
    assert (data["kind"], data["total"], data["months"][1]) == ("net", "202.50", "202.50")
    assert data["account_withheld"] == data["withheld_total"] == "47.50"
    assert not any(r["answerable"] for r in found.values())


def test_the_subcategories_of_account_interest_count_too(h: Harness) -> None:
    a = account(h)
    root = next(
        c["id"] for c in get(h, "/categories")["categories"] if c["system_key"] == "income.interest"
    )
    body = {"name": "Remunerada", "kind": "income", "parent_id": root}
    child = int(post(h, "/categories", body, status=201)["id"])
    paid = move(h, a, "contribution", "2025-02-01", "100")
    post(h, "/movements/category", {"ids": [paid], "category_id": child}, status=200)
    charge = move(h, a, "withdrawal", "2025-02-05", "-19")
    assert figures(rows(h)[a]) == ("unknown", "100.00", None, None, None)
    [listed] = get(h, "/interest/list?year=2025")["entries"]
    assert listed["id"] == paid
    post(h, f"/interest/links/{paid}", {"charge_id": charge}, status=200)
    assert figures(rows(h)[a]) == ("detected", "81.00", "100.00", "19.00", "81.00")


@pytest.mark.parametrize(
    ("kind", "on", "amount"),
    [
        ("tax", "2025-02-09", "-19"),  # eight days later
        ("tax", "2025-01-31", "-19"),  # before the interest
        ("tax", "2025-02-02", "-300"),  # some other tax: more than half of the interest
        ("tax", "2025-02-02", "19"),  # a refund
        ("withdrawal", "2025-02-02", "-19"),  # not of the tax kind
    ],
)
def test_what_is_not_a_withholding(h: Harness, kind: str, on: str, amount: str) -> None:
    a = account(h)
    interest(h, a, "2025-02-01", "100")
    move(h, a, kind, on, amount)
    assert figures(rows(h)[a]) == ("unknown", "100.00", None, None, None)


def test_a_charge_of_another_account_is_not_taken_and_a_charge_answers_once(h: Harness) -> None:
    a, other = account(h, "A"), account(h, "B")
    interest(h, a, "2025-02-01", "100")
    interest(h, a, "2025-02-02", "100")
    move(h, a, "tax", "2025-02-03", "-19")
    move(h, other, "tax", "2025-02-03", "-19")
    assert figures(rows(h)[a]) == ("detected", "181.00", "200.00", "19.00", "181.00")


def test_the_charge_of_an_interest_at_the_end_of_the_year(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2024-12-30", "100")
    interest(h, a, "2025-01-02", "100")
    move(h, a, "tax", "2025-01-03", "-19")  # answers for the one of December, the oldest
    assert figures(rows(h, 2024)[a])[:2] == ("detected", "81.00")
    assert figures(rows(h, 2025)[a])[:2] == ("unknown", "100.00")


def test_the_answer_is_kept_can_be_changed_and_is_audited(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2025-02-01", "100")
    page = h.call("admin", "GET", "/interest?year=2025").text
    assert "¿Estos intereses llegan ya netos" in page and "Intereses del año" in page

    post(h, f"/accounts/{a}", {"interest_withholding": "net"})
    assert figures(rows(h)[a]) == ("net", "100.00", None, None, "100.00")
    page = h.call("admin", "GET", "/interest?year=2025").text
    assert "Intereses netos del año" in page and "Cambiar" in page
    assert "¿Estos intereses llegan ya netos" not in page

    post(h, f"/accounts/{a}", {"interest_withholding": "gross"})
    assert figures(rows(h)[a]) == ("gross", "100.00", "100.00", "0.00", None)
    assert "Intereses brutos del año" in h.call("admin", "GET", "/interest?year=2025").text

    with h.services.factory() as s:
        audited = s.scalars(
            select(m.AuditLog.detail).where(
                m.AuditLog.object_type == "account", m.AuditLog.object_id == a
            )
        )
        assert any("interest_withholding" in (d or "") for d in audited)


def test_only_an_administrator_answers_and_with_the_token(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2025-02-01", "100")
    body = {"interest_withholding": "net"}
    path = f"/accounts/{a}"
    for who, csrf in (("viewer", True), ("admin", False)):
        answer = h.call(who, "POST", path, json_body=body, headers=dict(JSON), csrf=csrf)
        assert answer.status_code == 403, (who, answer.text)
    post(h, path, {"interest_withholding": "perhaps"}, status=400)
    assert rows(h)[a]["state"] == "unknown"
    seen = h.call("viewer", "GET", "/interest?year=2025").text
    assert "¿Estos intereses llegan ya netos" in seen and 'name="interest_withholding"' not in seen


def test_the_summary_never_says_net_without_knowing(h: Harness) -> None:
    on = h.services.today().isoformat()
    a, b = account(h, "A"), account(h, "B")
    interest(h, a, on, "100")

    def home() -> str:
        answer = h.call("admin", "GET", "/")
        assert answer.status_code == 200
        return str(answer.text)

    text = home()
    assert "no sé si ya llevan la retención en 1 cuenta." in text
    assert "Intereses netos" not in text and "Responder en la pantalla de intereses" in text
    interest(h, b, on, "10")
    assert "en 2 cuentas." in home()

    post(h, f"/accounts/{a}", {"interest_withholding": "gross"})
    post(h, f"/accounts/{b}", {"interest_withholding": "gross"})
    assert "Intereses brutos: no se les ha descontado" in home()
    post(h, f"/accounts/{b}", {"interest_withholding": "net"})
    text = home()
    assert "de intereses netos, después de la retención, y" in text
    post(h, f"/accounts/{a}", {"interest_withholding": "net"})
    assert "Intereses netos, después de la retención." in home()


def test_the_export_says_the_state_of_each_account(h: Harness) -> None:
    a, b = account(h, "Alpha"), account(h, "Beta")
    interest(h, a, "2025-02-01", "81", tax="19")
    interest(h, b, "2025-02-01", "7")
    answer = h.call("admin", "GET", "/interest/export?year=2025&format=csv")
    assert answer.status_code == 200
    table = list(csv.reader(io.StringIO(answer.content.decode("utf-8-sig")), delimiter=";"))
    head = table[0]
    found = {r[head.index("Cuenta")]: r for r in table if r[0] == "Intereses por cuenta"}
    columns = ("Bruto", "Retención", "Neto", "Cobrado", "Estado de la retención")
    assert [found["Alpha"][head.index(c)] for c in columns] == [
        "100,00", "19,00", "81,00", "81,00", "Retención localizada en los movimientos",
    ]  # fmt: skip
    assert [found["Beta"][head.index(c)] for c in columns] == ["", "", "", "7,00", "No se sabe"]
    month = table[2]
    assert (month[head.index("Neto")], month[head.index("Cobrado")]) == ("", "88,00")


def test_a_deposit_keeps_its_figures_and_its_close_takes_no_charge(h: Harness) -> None:
    a = account(h)
    move(h, a, "contribution", "2025-01-02", "10000")
    opened = move(h, a, "withdrawal", "2025-03-03", "-6000")
    closed = move(h, a, "contribution", "2025-06-03", "6081")
    deposit = post(h, "/deposits", {"movement_id": opened, "term_months": 3}, status=201)["id"]
    post(h, f"/deposits/{deposit}/close", {"movement_id": closed})
    post(h, f"/deposits/{deposit}", {"matures_on": "2025-06-03", "gross_interest": "100"})
    move(h, a, "tax", "2025-06-03", "-19")

    row = rows(h)[a]
    assert figures(row) == ("net", "81.00", "100.00", "19.00", "81.00")
    assert not row["answerable"]
    interest(h, a, "2025-07-01", "5")  # its own interest is another matter
    assert figures(rows(h)[a]) == ("unknown", "86.00", None, None, None)
    assert get(h, "/interest?year=2025")["withheld_total"] == "19.00"
