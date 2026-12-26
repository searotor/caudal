"""The «Interest and fees» table of a cash account counts interest, withholdings and fees by
category as well as by type, the same as the interest screen and the Summary (1.0.0rc7).

The bug (1.0.0rc6): the table took its figures from the engine, which only sees movements of type
interest, dividend, fee and tax and the closing entry of a deposit. An institution whose file has
no type column imports its interest as `contribution` in «Intereses de cuentas» and its
withholding as a `withdrawal`, which the engine counts as external flows, not results. So the
table showed only the matured deposit and every monthly interest was missing; the interest screen,
which goes by category, had them all.

Invented data only. Hand calculation of the main book (today 2025-12-15, base EUR):

| Date | Movement | Counts as |
| --- | --- | --- |
| 2024-12-31 | contribution +10.00 «Intereses de cuentas» (the first movement) | interest 10.00 |
| 2024-12-31 | withdrawal −1.90 «Impuestos» | its withholding 1.90 |
| 2025-01-02 | contribution +20 000.00, no category | a flow, not a result |
| 2025-mm-28, mm = 01..11 | contribution +10.00 «Intereses de cuentas» | interest 10.00 each |
| same days | withdrawal −1.90 «Impuestos» | withholding 1.90 each |
| 2025-03-03 | withdrawal −6 000.00, opens a deposit (19 % withholding) | not a result |
| 2025-09-03 | contribution +6 081.00, closes it, also in «Intereses de cuentas» | gross 100.00 = 81.00 + 19.00; tax 19.00 (once) |
| 2025-06-30 | withdrawal −500.00 «Impuestos» (the household's income tax) | not a cost of the account |
| 2025-07-10 | fee −2.00 (type fee) | fee 2.00 |
| 2025-10-01 | withdrawal −1 000.00 «Patrimonio propio» (internal) | not a result |
| 2025-11-20 | withdrawal −3.00 «Comisiones bancarias» | fee 3.00 |
| 2025-11-25 | contribution +1.00 «Comisiones bancarias» (refund) | fee −1.00 |

- Last month [2025-11-15, 2025-12-15]: interest 10.00 (Nov 28); taxes 1.90; fees 3.00 − 1.00 =
  2.00; net 10.00 − 1.90 − 2.00 = 6.10.
- Last 6 months [2025-06-16, 2025-12-15]: interest 6 × 10.00 (June to November) + 100.00 = 160.00;
  taxes 6 × 1.90 + 19.00 = 30.40; fees 2.00 + 2.00 = 4.00; net 160.00 − 30.40 − 4.00 = 125.60.
- This year: interest 11 × 10.00 + 100.00 = 210.00; taxes 11 × 1.90 + 19.00 = 39.90; fees 4.00;
  net 166.10.
- Since the start (2024-12-31, the first movement, included): 220.00; 41.80; 4.00; 174.20.

Interest screen of 2025 for the account: gross 210.00, withholding 39.90, received = net =
11 × 8.10 + 81.00 = 170.10 (= the table's net of the year 166.10 + its fees 4.00). Summary: year
170.10 = accounts 89.10 + deposits 81.00.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import get, post

TODAY = date(2025, 12, 15)


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: TODAY}
    )
    yield harness
    harness.services.engine.dispose()


def account(h: Harness, name: str = "Invented savings", currency: str = "EUR") -> int:
    inst = post(h, "/institutions", {"name": f"Invented Bank {name}"}, status=201)["id"]
    body = {"institution_id": inst, "name": name, "type": "savings", "currency": currency}
    return int(post(h, "/accounts", body, status=201)["id"])


def categorize(h: Harness, movement: int, category: str) -> None:
    with h.services.factory.begin() as s:
        found = s.scalar(select(m.Category.id).where(m.Category.system_key == category))
        s.execute(
            update(m.Movement)
            .where(m.Movement.id == movement)
            .values(category_id=found, category_source="manual")
        )
    h.services.summary.invalidate()


def move(
    h: Harness,
    account_id: int,
    kind: str,
    on: str,
    amount: str,
    category: str | None = None,
    **extra: str,
) -> int:
    body = {"account_id": account_id, "type": kind, "trade_date": on, "amount": amount,
            "currency": "EUR", "description": "Invented", **extra}  # fmt: skip
    movement = int(post(h, "/movements", body, status=201)["id"])
    if category is not None:
        categorize(h, movement, category)
    return movement


def table(h: Harness, account_id: int) -> dict[str, tuple[Any, ...]]:
    data = get(h, f"/accounts/{account_id}")
    assert data["cash_account"] is True
    return {
        key: tuple(
            None if p[k] is None else Decimal(str(p[k])) for k in ("income", "fees", "taxes", "net")
        )
        for key, p in data["cash_periods"].items()
    }


def book(h: Harness) -> int:
    a = account(h)
    move(h, a, "contribution", "2024-12-31", "10.00", "income.interest")
    move(h, a, "withdrawal", "2024-12-31", "-1.90", "expense.taxes")
    move(h, a, "contribution", "2025-01-02", "20000")
    for month in range(1, 12):
        move(h, a, "contribution", f"2025-{month:02d}-28", "10.00", "income.interest")
        move(h, a, "withdrawal", f"2025-{month:02d}-28", "-1.90", "expense.taxes")
    opened = move(h, a, "withdrawal", "2025-03-03", "-6000")
    closed = move(h, a, "contribution", "2025-09-03", "6081.00")
    body = {"movement_id": opened, "term_months": 6, "withholding_pct": "19"}
    deposit = post(h, "/deposits", body, status=201)["id"]
    post(h, f"/deposits/{deposit}/close", {"movement_id": closed})
    categorize(h, closed, "income.interest")  # the closing counts once all the same
    move(h, a, "withdrawal", "2025-06-30", "-500", "expense.taxes")
    move(h, a, "fee", "2025-07-10", "-2.00")
    move(h, a, "withdrawal", "2025-10-01", "-1000", "internal.own_assets")
    move(h, a, "withdrawal", "2025-11-20", "-3.00", "expense.bank_fees")
    move(h, a, "contribution", "2025-11-25", "1.00", "expense.bank_fees")
    return a


def d(*values: str) -> tuple[Decimal, ...]:
    return tuple(Decimal(v) for v in values)


def test_interest_by_category_withholdings_deposit_and_fees_by_period(h: Harness) -> None:
    a = book(h)
    found = table(h, a)
    # (income, fees, taxes, net), signed as money moves
    assert found["1m"] == d("10.00", "-2.00", "-1.90", "6.10")
    assert found["6m"] == d("160.00", "-4.00", "-30.40", "125.60")
    assert found["ytd"] == d("210.00", "-4.00", "-39.90", "166.10")
    assert found["all"] == d("220.00", "-4.00", "-41.80", "174.20")  # 2024-12-31 included
    page = h.call("admin", "GET", f"/accounts/{a}")
    assert (
        page.status_code == 200
        and "Estado de la retención" not in page.text
        and "No se sabe" not in page.text
    )


def test_the_account_agrees_with_the_interest_screen_and_the_summary(h: Harness) -> None:
    a = book(h)
    ytd = dict(zip(("income", "fees", "taxes", "net"), table(h, a)["ytd"], strict=True))
    [row] = get(h, "/interest?year=2025")["by_account"]
    assert row["state"] == "detected"
    assert Decimal(row["gross"]) == ytd["income"] == Decimal("210.00")
    assert Decimal(row["withholding"]) == -ytd["taxes"] == Decimal("39.90")
    assert Decimal(row["net"]) == ytd["net"] - ytd["fees"] == Decimal("170.10")  # fees < 0
    summary = get(h, "/")["interest"]
    assert (summary["total"], summary["accounts"], summary["deposits"]) == (
        "170.10",
        "89.10",
        "81.00",
    )
    assert Decimal(summary["total"]) == Decimal(row["received"])


def test_interest_by_type_is_counted_once(h: Harness) -> None:
    """Movements of type interest, tax and fee were already right; a type interest in the
    interest category is not counted again. Interest 50.00 with 9.50 carried; a tax refund of
    +2.00 (type tax); a fee −4.00 and its refund +1.50 (type fee). Income 50.00; taxes 9.50 −
    2.00 = 7.50; fees 2.50; net 40.00."""
    a = account(h)
    move(h, a, "interest", "2025-12-01", "40.50", "income.interest", tax="9.50")
    move(h, a, "tax", "2025-12-02", "2.00")
    move(h, a, "fee", "2025-12-03", "-4.00")
    move(h, a, "fee", "2025-12-04", "1.50")
    assert table(h, a)["1m"] == d("50.00", "-2.50", "-7.50", "40.00")


@pytest.mark.parametrize(
    ("answer", "expected", "state"),
    [
        # arrives net: what came in is the net; the gross and the withholding are not known
        ("net", (None, Decimal("-1.00"), None, Decimal("19.00")), "Llega neto"),
        # arrives gross: the tax is due later, so the net is not known
        ("gross", (Decimal("20.00"), Decimal("-1.00"), Decimal("0"), None), "Llega en bruto"),
        # nobody said: only the fees are known
        ("unknown", (None, Decimal("-1.00"), None, None), "Responder en la pantalla de intereses"),
    ],
)
def test_interest_without_a_withholding_is_not_shown_as_gross(
    h: Harness, answer: str, expected: tuple[Any, ...], state: str
) -> None:
    """The page is in Spanish (the default locale). Two interests of 10.00 by category with no withholding anywhere, and a fee of 1.00."""
    a = account(h)
    post(h, f"/accounts/{a}", {"interest_withholding": answer})
    move(h, a, "contribution", "2025-11-28", "10.00", "income.interest")
    move(h, a, "contribution", "2025-12-01", "10.00", "income.interest")
    move(h, a, "withdrawal", "2025-12-02", "-1.00", "expense.bank_fees")
    assert table(h, a)["1m"] == expected
    [row] = get(h, "/interest?year=2025")["by_account"]
    assert row["state"] == answer
    page = h.call("admin", "GET", f"/accounts/{a}")
    assert page.status_code == 200 and "Estado de la retención" in page.text and state in page.text


def test_a_deposit_alone_keeps_its_figures(h: Harness) -> None:
    """The case that was right before: only a matured deposit. Net 81.00, 19 % → tax 19.00,
    gross 100.00."""
    a = account(h)
    move(h, a, "contribution", "2025-01-02", "20000")
    opened = move(h, a, "withdrawal", "2025-03-03", "-6000")
    closed = move(h, a, "contribution", "2025-09-03", "6081.00")
    body = {"movement_id": opened, "term_months": 6, "withholding_pct": "19"}
    deposit = post(h, "/deposits", body, status=201)["id"]
    post(h, f"/deposits/{deposit}/close", {"movement_id": closed})
    assert table(h, a)["ytd"] == d("100.00", "0", "-19.00", "81.00")
    assert table(h, a)["1m"] == d("0", "0", "0", "0")


@pytest.mark.parametrize("kind", ["withdrawal", "tax", "fee"])
def test_a_withholding_counts_on_the_date_of_its_interest_whatever_its_type(
    h: Harness, kind: str
) -> None:
    """Interest 100.00 on 2024-12-31 with its −19.00 on 2025-01-02, and 100.00 with −19.00 on
    2025-06-01. This year (2025): 100.00 − 19.00 = 81.00, as on the Interest screen; since the
    start: 200.00 − 38.00. The engine counts a charge of type tax or fee on its own date."""
    post(h, "/settings", {"default_country": "ES"})
    a = account(h)
    paid = {}
    for on, charged in (("2024-12-31", "2025-01-02"), ("2025-06-01", "2025-06-01")):
        interest = move(h, a, "contribution", on, "100", "income.interest")
        paid[interest] = move(h, a, kind, charged, "-19", "expense.taxes")
    for interest, charge in paid.items():
        post(h, f"/interest/links/{interest}", {"charge_id": charge})
    rows = table(h, a)
    assert rows["ytd"] == (Decimal(100), Decimal(0), Decimal(-19), Decimal(81))
    assert rows["all"] == (Decimal(200), Decimal(0), Decimal(-38), Decimal(162))
    [row] = [r for r in get(h, "/interest?year=2025")["by_account"] if r["account_id"] == a]
    assert (row["withholding"], row["net"]) == ("19.00", "81.00")
