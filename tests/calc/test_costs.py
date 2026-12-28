"""What a portfolio costs (SPEC 16.4.3, report 5). Hand-calculated, invented data."""

from __future__ import annotations

from app.core.calc import Calculator
from app.core.calc.costs import projected, recorded_fees, yearly_cost
from app.core.types import MovementType as T
from tests.calc.helpers import D, LedgerBuilder, d


def test_every_kind_of_fee_that_names_an_instrument() -> None:
    """Fund 1: 5 of buying, 1 of a dividend, 7 charged and 2 given back, and 0.5 u at 10 = 5: 16.
    Share 2, in dollars at 0.80: 10 dollars of buying are 8. Not the tax, nor the custody, nor
    what is out of the period."""
    b = LedgerBuilder()
    b.account(1, cash=False)
    b.instrument(1)
    b.instrument(2, currency="USD")
    b.price(1, "2025-01-01", "10")
    b.rate("USD", "2025-01-01", "1.25")
    b.move(1, T.BUY, "2024-12-31", "-105", instrument=1, units="10", fee="50")
    b.move(1, T.BUY, "2025-01-01", "-105", instrument=1, units="10", fee="5")
    b.move(1, T.DIVIDEND, "2025-02-01", "8", instrument=1, fee="1", tax="2")
    b.move(1, T.FEE, "2025-03-01", "-7", instrument=1)
    b.move(1, T.FEE, "2025-03-02", "2", instrument=1)
    b.move(1, T.FEE, "2025-03-03", instrument=1, units="-0.5")
    b.move(1, T.TAX, "2025-03-04", "-3", instrument=1)
    b.move(1, T.FEE, "2025-03-05", "-9")
    b.move(1, T.BUY, "2025-04-01", "-1010", instrument=2, units="10", fee="10", currency="USD")
    ledger = b.build()
    found = recorded_fees(Calculator(ledger), ledger, d("2025-01-01"), d("2025-12-31"))
    assert found == {(1, 1): 16, (1, 2): 8}


def test_the_yearly_cost_is_a_part_of_the_value() -> None:
    assert yearly_cost(D(12000), D("1.65")) == 198


def test_the_projection_takes_the_cost_off_the_return_of_each_year() -> None:
    """1000 at 10 % less 1 % and 500 at 10 % without costs, two years:
    1000 x 1.09^2 + 500 x 1.10^2 = 1188.10 + 605; without costs, 1500 x 1.21."""
    assert projected([(D(1000), D(1)), (D(500), D(0))], D(10), 2) == (D("1793.10"), D(1815))


def test_a_cost_larger_than_everything_leaves_nothing() -> None:
    assert projected([(D(1000), D(20))], D(-90), 3)[0] == 0
