"""The Interest screen (1.0.0rc7): the rows add up to the total, a charge in «Intereses de
cuentas» is a negative row of its own, with a hint when it looks like a withholding filed there,
and every row follows the state of its account. Invented data only;
country ES, so the usual withholding is 19 %.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.api.test_cash_account_interest import account, move, table
from tests.api.test_loan_previews import get, post

TODAY = date(2026, 12, 15)


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: TODAY}
    )
    post(harness, "/settings", {"default_country": "ES"})
    yield harness
    harness.services.engine.dispose()


def interest(h: Harness, a: int, on: str, amount: str) -> int:
    return move(h, a, "contribution", on, amount, "income.interest")


def entries(h: Harness) -> dict[int, dict[str, Any]]:
    return {e["id"]: e for e in get(h, "/interest/list?year=2026")["entries"]}


def told(e: dict[str, Any]) -> tuple[Any, ...]:
    return e["source"], e["gross"], e["withholding"], e["net"]


def by_account(h: Harness, a: int) -> tuple[Any, ...]:
    [row] = [r for r in get(h, "/interest?year=2026")["by_account"] if r["account_id"] == a]
    return row["state"], row["received"], row["gross"], row["withholding"], row["net"]


def test_the_rows_add_up_to_the_total(h: Harness) -> None:
    """Two interests of 100.00, each with its 19.00 in «Impuestos», and a correction of −5.00
    in «Intereses de cuentas» nine days later (no withholding: 5.00 is not 19 % and it is out of
    the window). Rows: 81.00 + 81.00 − 5.00 = 157.00 = the total. By account: gross 100 + 100 − 5
    = 195.00, withholding 38.00, received 157.00."""
    a = account(h)
    first = interest(h, a, "2026-02-01", "100")
    move(h, a, "withdrawal", "2026-02-01", "-19", "expense.taxes")
    second = interest(h, a, "2026-03-01", "100")
    move(h, a, "withdrawal", "2026-03-01", "-19", "expense.taxes")
    fix = move(h, a, "withdrawal", "2026-03-10", "-5", "income.interest")
    found = entries(h)
    assert told(found[first]) == told(found[second]) == ("auto", "100.00", "19.00", "81.00")
    assert told(found[fix]) == ("charge", "-5.00", None, "-5.00")
    total = get(h, "/interest?year=2026")["total"]
    assert sum(Decimal(e["net"]) for e in found.values()) == Decimal(total) == Decimal("157.00")
    assert by_account(h, a) == ("detected", "157.00", "195.00", "38.00", "157.00")
    page = h.call("admin", "GET", "/interest/list?year=2026")
    assert page.status_code == 200 and "Interés devuelto o corregido" in page.text
    assert f"/interest/links/{fix}" not in page.text  # a charge row has nothing to choose


def test_a_withholding_filed_under_the_interest_is_only_a_hint(h: Harness) -> None:
    """Interest 200.00 and, the same day, −38.00 (19 %) put by hand in «Intereses de cuentas».
    Before: never matched by itself; a negative row with the hint and the button to move it to
    «Impuestos». Rows 200.00 − 38.00 = 162.00 = the total; by account gross 162.00 (the correction
    lowers it), withholding not found. After moving it to «Impuestos»: the usual matching takes
    it; gross 200.00, withholding 38.00, net 162.00, also on the page of the account."""
    a = account(h)
    paid = interest(h, a, "2026-04-01", "200")
    charge = move(h, a, "withdrawal", "2026-04-01", "-38", "income.interest")
    found = entries(h)
    assert told(found[paid]) == ("none", None, None, None)  # nobody said how it arrives
    assert told(found[charge]) == ("charge", "-38.00", None, "-38.00")
    assert found[charge]["looks_withheld"] is True
    assert get(h, "/interest?year=2026")["total"] == "162.00"
    assert by_account(h, a) == ("unknown", "162.00", None, None, None)
    page = h.call("admin", "GET", "/interest/list?year=2026").text
    assert (
        "Parece la retención de un interés, pero está en otra categoría." in page
        and f"/movements/{charge}/category" in page
    )
    # «Taxes» has subcategories: one is chosen, and «Taxes» itself comes chosen
    default = get(h, "/interest/list?year=2026")["taxes_default_id"]
    assert "Poner el cargo en esta categoría" in page
    assert f'<option value="{default}" selected>' in page

    taxes = get(h, "/interest/list?year=2026")["taxes_default_id"]
    post(h, f"/movements/{charge}/category", {"category_id": taxes})
    found = entries(h)
    assert told(found[paid]) == ("auto", "200.00", "38.00", "162.00")
    assert found[paid]["charge"]["id"] == charge and charge not in found
    assert get(h, "/interest?year=2026")["total"] == "162.00"
    assert by_account(h, a) == ("detected", "162.00", "200.00", "38.00", "162.00")
    assert table(h, a)["ytd"] == (
        Decimal("200.00"),
        Decimal(0),
        Decimal("-38.00"),
        Decimal("162.00"),
    )


def test_a_charge_in_the_interest_category_that_does_not_agree_has_no_hint(h: Harness) -> None:
    """−30.00 is not 19 % of 100.00 (19.00), and −19.00 the next day is not of the same day:
    corrections, without the hint."""
    a = account(h)
    interest(h, a, "2026-04-01", "100")
    odd = move(h, a, "withdrawal", "2026-04-01", "-30", "income.interest")
    late = move(h, a, "withdrawal", "2026-04-02", "-19", "income.interest")
    found = entries(h)
    assert told(found[odd]) == ("charge", "-30.00", None, "-30.00")
    assert found[odd]["looks_withheld"] is found[late]["looks_withheld"] is False
    assert get(h, "/interest?year=2026")["total"] == "51.00"


def test_an_unmatched_interest_in_an_account_with_its_withholdings_apart(h: Harness) -> None:
    """February has its −19.00 in «Impuestos»; March has none: in that account the withholdings
    are found apart, so March shows 0.00 withheld (as «By account» counts it), not «Not known»."""
    a = account(h)
    interest(h, a, "2026-02-01", "100")
    move(h, a, "withdrawal", "2026-02-01", "-19", "expense.taxes")
    march = interest(h, a, "2026-03-01", "100")
    assert told(entries(h)[march]) == ("none", "100.00", "0.00", "100.00")
    assert by_account(h, a) == ("detected", "181.00", "200.00", "19.00", "181.00")


@pytest.mark.parametrize(
    ("answer", "row", "account_row"),
    [
        ("unknown", ("none", None, None, None), ("unknown", "10.00", None, None, None)),
        ("net", ("none", None, None, "10.00"), ("net", "10.00", None, None, "10.00")),
        ("gross", ("none", "10.00", "0.00", None), ("gross", "10.00", "10.00", "0.00", None)),
    ],
)
def test_each_row_follows_the_answer_of_its_account(
    h: Harness, answer: str, row: tuple[Any, ...], account_row: tuple[Any, ...]
) -> None:
    """An interest of 10.00 with no withholding anywhere: the row says what «By account» says."""
    a = account(h)
    post(h, f"/accounts/{a}", {"interest_withholding": answer})
    paid = interest(h, a, "2026-08-01", "10")
    e = entries(h)[paid]
    assert told(e) == row and e["received"] == "10.00"
    assert by_account(h, a) == account_row


def test_the_list_by_account_the_summary_and_the_account_page_agree(h: Harness) -> None:
    """One book, four screens. Account with its withholdings apart (February is matched):

    | Date | Movement | Row of the list (gross / withholding / net) |
    | --- | --- | --- |
    | 02-01 | interest +100.00 and −19.00 in «Impuestos» | 100.00 / 19.00 / 81.00 |
    | 03-01 | interest +100.00 | 100.00 / 0.00 / 100.00 (none found) |
    | 03-01 | −19.00 in «Intereses de cuentas» (19 %, same day) | −19.00, «looks like withholding» |
    | 04-01, 05-01 | interest +10.00 and +12.00 | 10.00 / 0.00 / 10.00 and 12.00 / 0.00 / 12.00 |
    | 05-20 | −22.00 in «Intereses de cuentas»: the bank takes both back | −22.00, no hint |
    | 06-01 | −3.00 in «Comisiones bancarias» | (not interest) |

    Rows: net 81 + 100 − 19 + 10 + 12 − 22 = 162.00; gross 100 + 100 − 19 + 10 + 12 − 22 =
    181.00; withholding 19.00. By account: received 162.00, gross 181.00, withholding 19.00, net
    162.00. Summary: year 162.00, all of it accounts. Page of the account, this year: interest
    181.00, taxes −19.00, fees −3.00, net 181.00 − 19.00 − 3.00 = 159.00 (+ 3.00 = 162.00)."""
    a = account(h)
    interest(h, a, "2026-02-01", "100")
    move(h, a, "withdrawal", "2026-02-01", "-19", "expense.taxes")
    interest(h, a, "2026-03-01", "100")
    filed = move(h, a, "withdrawal", "2026-03-01", "-19", "income.interest")
    interest(h, a, "2026-04-01", "10")
    interest(h, a, "2026-05-01", "12")
    back = move(h, a, "withdrawal", "2026-05-20", "-22", "income.interest")
    move(h, a, "withdrawal", "2026-06-01", "-3", "expense.bank_fees")

    found = entries(h)
    assert len(found) == 6
    assert (found[filed]["looks_withheld"], found[back]["looks_withheld"]) == (True, False)
    assert told(found[back]) == ("charge", "-22.00", None, "-22.00")

    def total(key: str) -> Decimal:
        return sum((Decimal(e[key] or 0) for e in found.values()), Decimal(0))

    assert (total("gross"), total("withholding"), total("net")) == d("181.00", "19.00", "162.00")
    assert by_account(h, a) == ("detected", "162.00", "181.00", "19.00", "162.00")
    summary = get(h, "/")["interest"]
    assert (summary["total"], summary["accounts"], summary["deposits"]) == (
        "162.00",
        "162.00",
        "0.00",
    )
    assert table(h, a)["ytd"] == d("181.00", "-3.00", "-19.00", "159.00")


def d(*values: str) -> tuple[Decimal, ...]:
    return tuple(Decimal(v) for v in values)


def test_a_tax_or_a_withholding_is_not_offered_as_a_deposit(h: Harness) -> None:
    """In the movements list «¿Es un depósito?» is not offered on a charge in «Impuestos», nor on
    a charge taken as a withholding (here −19.00 without a category, 19 % of 100.00, the day after
    its interest). A plain withdrawal keeps it."""
    a = account(h)
    taxed = move(h, a, "withdrawal", "2026-02-01", "-300", "expense.taxes")
    interest(h, a, "2026-03-01", "100")
    withheld = move(h, a, "withdrawal", "2026-03-02", "-19")
    plain = move(h, a, "withdrawal", "2026-04-01", "-5000")
    items = {i["id"]: i for i in get(h, f"/movements?account_id={a}")["items"]}
    assert [items[i]["not_deposit"] for i in (taxed, withheld, plain)] == [True, True, False]
    page = h.call("admin", "GET", f"/movements?account_id={a}").text
    assert page.count("¿Es un depósito?") == 1
