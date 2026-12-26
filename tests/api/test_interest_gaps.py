"""Interest and withholdings that do not match (1.0.0rc7): the accounts whose withholding is
charged apart and is not the usual one, with the interests that cause it, on the Interest screen
and as one line of the Summary. Invented data only; country ES, so the usual one is 19 %.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.core.calc.withholding import agrees
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_cash_account_interest import account, move
from tests.api.test_loan_previews import get, post

TODAY = date(2026, 12, 15)
LINE = "que no cuadran en 2026"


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


def taxed(h: Harness, a: int, on: str, amount: str) -> int:
    return move(h, a, "withdrawal", on, amount, "expense.taxes")


def fx(h: Harness, on: str, rate: str) -> None:
    with h.services.factory.begin() as s:
        s.add(
            m.FxRate(
                currency="USD",
                on_date=date.fromisoformat(on),
                per_eur=Decimal(rate),
                source=m.FxSource.MANUAL,
            )
        )


def gaps(h: Harness, year: int = 2026) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = get(h, f"/interest?year={year}")["gaps"]
    return found


def pending(h: Harness) -> list[tuple[int, int]]:
    return [(y, n) for y, n in get(h, "/")["attention"]["withholdings"]]


def text(h: Harness, path: str, who: str = "admin") -> str:
    reply = h.call(who, "GET", path)
    assert reply.status_code == 200
    return str(reply.text)


def book(h: Harness) -> tuple[int, int]:
    """February: 100.00 with its 19.00. March: 200.00 (usual 38.00) with none."""
    a = account(h)
    interest(h, a, "2026-02-01", "100")
    taxed(h, a, "2026-02-01", "-19")
    return a, interest(h, a, "2026-03-01", "200")


def test_a_missing_withholding_is_shown_with_its_cause(h: Harness) -> None:
    """Expected 19.00 + 38.00 = 57.00; found 19.00; difference 38.00, all of it of March."""
    a, march = book(h)
    [gap] = gaps(h)
    assert (gap["account_id"], gap["expected"], gap["located"], gap["difference"]) == (
        a,
        "57.00",
        "19.00",
        "38.00",
    )
    [cause] = gap["entries"]
    assert (cause["id"], cause["received"], cause["expected"], cause["located"]) == (
        march,
        "200.00",
        "38.00",
        "0.00",
    )
    assert pending(h) == [(2026, 1)]
    page = text(h, "/interest?year=2026")
    assert 'id="interest-gaps"' in page
    assert f"/interest/list?year=2026#interest-{march}" in page
    summary = text(h, "/")
    assert LINE in summary and "/interest?year=2026#interest-gaps" in summary


def test_saying_that_it_had_no_withholding_settles_it_for_good(h: Harness) -> None:
    a, march = book(h)
    assert "No llevó retención" in text(h, "/interest/list?year=2026")
    post(h, f"/interest/links/{march}", {"charge_id": None})
    assert gaps(h) == [] and pending(h) == []
    assert LINE not in text(h, "/") and 'id="interest-gaps"' not in text(h, "/interest?year=2026")
    # and another movement does not bring it back
    interest(h, a, "2026-04-01", "100")
    taxed(h, a, "2026-04-01", "-19")
    assert gaps(h) == []
    post(h, f"/interest/links/{march}/reset", {})  # until the answer is taken back
    assert [e["id"] for e in gaps(h)[0]["entries"]] == [march]


def test_choosing_the_charge_settles_it(h: Harness) -> None:
    """The charge came 20 days later: out of the automatic window, but it can be chosen."""
    a, march = book(h)
    late = move(h, a, "withdrawal", "2026-03-21", "-38")
    assert len(gaps(h)) == 1
    post(h, f"/interest/links/{march}", {"charge_id": late})
    assert gaps(h) == []


def test_putting_a_misfiled_charge_under_taxes_settles_it(h: Harness) -> None:
    """The withholding was filed under the interest, in an account nobody has answered for and
    with nothing else found: only the interest it belongs to is listed, not the other one."""
    a = account(h)
    other = interest(h, a, "2026-02-01", "50")
    march = interest(h, a, "2026-03-01", "200")
    charge = move(h, a, "withdrawal", "2026-03-01", "-38", "income.interest")
    [gap] = gaps(h)
    assert [(e["id"], e["elsewhere"]) for e in gap["entries"]] == [(march, charge)]
    assert (gap["expected"], gap["located"], gap["difference"]) == ("38.00", "0.00", "38.00")
    assert "Un cargo parece su retención" in text(h, "/interest?year=2026")
    taxes = get(h, "/interest/list?year=2026")["taxes_category_id"]
    post(h, f"/movements/{charge}/category", {"category_id": taxes})
    # now the account is known to have its withholdings apart, so the other one is missing
    assert [e["id"] for e in gaps(h)[0]["entries"]] == [other]


def test_a_charge_of_another_amount_can_be_accepted(h: Harness) -> None:
    """−30.00 in «Impuestos» for an interest of 200.00 (usual 38.00): found by itself, 8.00
    short. «Este cargo es correcto» settles it. A larger one shows a negative difference."""
    a = account(h)
    paid = interest(h, a, "2026-03-01", "200")
    charge = taxed(h, a, "2026-03-01", "-30")
    assert (gaps(h)[0]["located"], gaps(h)[0]["difference"]) == ("30.00", "8.00")
    assert "Este cargo es correcto" in text(h, "/interest/list?year=2026")
    post(h, f"/interest/links/{paid}", {"charge_id": charge})
    assert gaps(h) == []
    interest(h, a, "2026-05-01", "100")
    taxed(h, a, "2026-05-01", "-25")
    # the accepted one counts as found on both sides: 30 + 19 against 30 + 25
    [gap] = gaps(h)
    assert (gap["expected"], gap["located"], gap["difference"]) == ("49.00", "55.00", "-6.00")


@pytest.mark.parametrize("answer", ["net", "gross", "unknown"])
def test_accounts_without_withholdings_apart_never_warn(h: Harness, answer: str) -> None:
    a = account(h)
    post(h, f"/accounts/{a}", {"interest_withholding": answer})
    interest(h, a, "2026-03-01", "200")
    assert gaps(h) == [] and pending(h) == []


@pytest.mark.parametrize("answer", ["net", "gross"])
def test_a_charge_under_the_interest_does_not_warn_in_an_answered_account(
    h: Harness, answer: str
) -> None:
    a = account(h)
    post(h, f"/accounts/{a}", {"interest_withholding": answer})
    interest(h, a, "2026-03-01", "200")
    move(h, a, "withdrawal", "2026-03-01", "-38", "income.interest")
    assert gaps(h) == []


@pytest.mark.parametrize("answer", ["net", "gross"])
def test_a_tax_paid_from_an_answered_account_does_not_warn(h: Harness, answer: str) -> None:
    """−40.00 in «Impuestos» near an interest is taken as its withholding, so the account shows
    one as found; the user had said how its interest arrives, so there is no warning."""
    a = account(h)
    post(h, f"/accounts/{a}", {"interest_withholding": answer})
    interest(h, a, "2026-02-01", "100")
    interest(h, a, "2026-03-01", "100")
    taxed(h, a, "2026-03-04", "-40")
    assert gaps(h) == [] and pending(h) == []


def test_one_charge_for_two_interests_of_a_day_matches(h: Harness) -> None:
    """100.00 + 100.00 and a single charge of −38.00: nothing is missing. With −30.00, 8.00."""
    a = account(h)
    interest(h, a, "2026-03-01", "100")
    interest(h, a, "2026-03-01", "100")
    taxed(h, a, "2026-03-01", "-38")
    assert gaps(h) == []
    assert "Retención inusual" not in text(h, "/interest/list?year=2026")
    interest(h, a, "2026-05-01", "100")
    interest(h, a, "2026-05-01", "100")
    taxed(h, a, "2026-05-01", "-30")
    [gap] = gaps(h)
    assert (gap["expected"], gap["located"], gap["difference"]) == ("76.00", "68.00", "8.00")


def test_a_charge_that_adds_withholdings_already_rounded_matches(h: Harness) -> None:
    """33.33 twice: 6.3327 each, rounded to 6.33 and charged as 12.66, 0.0054 from the exact."""
    a = account(h)
    interest(h, a, "2026-03-01", "33.33")
    interest(h, a, "2026-03-01", "33.33")
    taxed(h, a, "2026-03-01", "-12.66")
    assert gaps(h) == []


def test_two_wrong_charges_of_a_day_do_not_hide_each_other(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2026-03-01", "100")
    interest(h, a, "2026-03-01", "100")
    taxed(h, a, "2026-03-01", "-21")
    taxed(h, a, "2026-03-01", "-17")
    assert len(gaps(h)[0]["entries"]) == 2


def test_an_accepted_charge_is_not_marked_as_unusual(h: Harness) -> None:
    a = account(h)
    paid = interest(h, a, "2026-03-01", "200")
    charge = taxed(h, a, "2026-03-01", "-30")
    post(h, f"/interest/links/{paid}", {"charge_id": charge})
    assert "Retención inusual" not in text(h, "/interest/list?year=2026")


@pytest.mark.parametrize(("charge", "warns"), [("-19", False), ("-18", True)])
def test_the_exchange_rate_of_another_day_is_not_a_mismatch(
    h: Harness, charge: str, warns: bool
) -> None:
    """100 USD at 1.10 and 19 USD two days later at 1.12: exactly 19 %."""
    fx(h, "2026-03-01", "1.10")
    fx(h, "2026-03-03", "1.12")
    a = account(h, currency="USD")
    move(h, a, "contribution", "2026-03-01", "100", "income.interest", currency="USD")
    move(h, a, "withdrawal", "2026-03-03", charge, "expense.taxes", currency="USD")
    assert bool(gaps(h)) is warns


@pytest.mark.parametrize("year", ["2025", "2026"])
def test_a_missing_exchange_rate_never_closes_the_summary(h: Harness, year: str) -> None:
    a = account(h, currency="GBP")
    move(h, a, "withdrawal", f"{year}-02-01", "-10", currency="GBP")
    assert h.call("admin", "GET", "/").status_code == 200
    assert pending(h) == []


@pytest.mark.parametrize(
    ("paid", "charge", "warns"),
    [
        ("10.50", "-1.99", False),  # exactly 1.995: rounded down
        ("10.50", "-2.00", False),  # rounded up
        ("10.50", "-2.01", True),  # 0.015 off
        ("10.51", "-2.00", False),  # 1.9969
        ("10.51", "-1.99", True),  # 0.0069 off
    ],
)
def test_the_rounding_to_cents_is_not_a_mismatch(
    h: Harness, paid: str, charge: str, warns: bool
) -> None:
    a = account(h)
    interest(h, a, "2026-03-01", paid)
    taxed(h, a, "2026-03-01", charge)
    assert bool(gaps(h)) is warns


def test_the_tolerance_follows_the_exchange_rate() -> None:
    assert agrees(Decimal("2.005"), Decimal("2.000")) and not agrees(Decimal("2.006"), Decimal(2))
    assert agrees(Decimal("2.009"), Decimal("2.000"), Decimal(2))
    assert not agrees(Decimal("2.006"), Decimal(2), Decimal("0.5"))


def test_a_tax_written_in_the_movement_is_taken_as_it_is(h: Harness) -> None:
    a = account(h)
    move(h, a, "contribution", "2026-03-01", "90", "income.interest", tax="10")
    assert gaps(h) == []


def test_without_a_usual_percentage_nothing_is_expected(tmp_path: Path) -> None:
    harness = build_harness(tmp_path / "x", Mode.STANDALONE, app_options={"today": lambda: TODAY})
    a = account(harness)
    interest(harness, a, "2026-02-01", "100")
    taxed(harness, a, "2026-02-01", "-19")
    interest(harness, a, "2026-03-01", "200")
    assert gaps(harness) == []
    harness.services.engine.dispose()


def test_the_previous_year_is_still_pending_but_not_older_ones(h: Harness) -> None:
    """The rules of the country start in 2026: older years need one of their own."""
    rule = {"kind": "interest", "effective_from": "2024-01-01",
            "brackets": [{"from_amount": "0", "rate_pct": "19"}]}  # fmt: skip
    post(h, "/settings/taxes", rule)
    a = account(h)
    for year in ("2024", "2025"):
        interest(h, a, f"{year}-02-01", "100")
        taxed(h, a, f"{year}-02-01", "-19")
        interest(h, a, f"{year}-03-01", "100")
    assert len(gaps(h, 2024)) == len(gaps(h, 2025)) == 1
    assert pending(h) == [(2025, 1)]


def test_a_viewer_sees_it_but_has_nothing_to_press(h: Harness) -> None:
    _a, march = book(h)
    assert 'id="interest-gaps"' in text(h, "/interest?year=2026", "viewer")
    page = text(h, "/interest/list?year=2026", "viewer")
    assert "No cuadra con la retención habitual" in page and "No llevó retención" not in page
    reply = h.call("viewer", "POST", f"/interest/links/{march}", json_body={"charge_id": None})
    assert reply.status_code == 403
