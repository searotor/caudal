"""Which charge is the withholding of which interest. Invented figures."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.calc.interest import Entry, match_withholdings


def entry(i: int, day: int, amount: str, account: int = 1) -> Entry:
    return Entry(i, account, date(2025, 2, day), Decimal(amount))


def test_the_oldest_interest_takes_the_oldest_free_charge_of_its_account() -> None:
    interests = [entry(2, 2, "10"), entry(1, 1, "10"), entry(3, 1, "10", account=2)]
    charges = [entry(12, 4, "1.90"), entry(11, 3, "1.90")]
    found = match_withholdings(interests, charges)
    assert {i: c.id for i, c in found.items()} == {1: 11, 2: 12}


def test_the_window_and_the_share() -> None:
    interests = [entry(1, 1, "10")]
    assert match_withholdings(interests, [entry(9, 8, "5")])[1].id == 9
    for charge in (entry(9, 9, "1"), entry(9, 1, "5.01"), entry(9, 1, "0")):
        assert match_withholdings(interests, [charge]) == {}
