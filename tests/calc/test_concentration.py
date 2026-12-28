"""How much depends on one thing (SPEC 16.4.3, report 7). Hand-calculated, invented data."""

from __future__ import annotations

from app.core.calc.concentration import Weight, guaranteed_money, weights
from tests.calc.helpers import D, LedgerBuilder


def test_the_weights_and_the_limit() -> None:
    """600, 300 and 100 of 1000. Exactly at the limit is not over it."""
    found = weights({"b": D(300), "a": D(600), "c": D(100), "sold": D(0)}, D(30))
    assert found == [
        Weight("a", D(600), D(60), True),
        Weight("b", D(300), D(30), False),
        Weight("c", D(100), D(10), False),
    ]
    assert not any(x.over for x in weights({"a": D(1)}, None))
    assert weights({}, D(30)) == []


def test_the_money_of_each_holder_in_each_institution() -> None:
    """Shared account of 1000 (60/40) and own deposit of 500 in institution 1; 200 in another.
    The card with 50 in favour and the overdrawn account do not count."""
    b = LedgerBuilder()
    b.account(1, institution=1, shares={1: D(60), 2: D(40)})
    b.account(2, institution=1, type="term_deposit", shares={1: D(100)})
    b.account(3, institution=2, shares={2: D(100)})
    b.account(4, institution=1, type="credit_card", shares={1: D(100)})
    b.account(5, institution=1, shares={1: D(100)})
    cash = {1: D(1000), 2: D(500), 3: D(200), 4: D(50), 5: D(-70)}
    assert guaranteed_money(cash, b.accounts) == {(1, 1): 1100, (2, 1): 400, (2, 2): 200}
