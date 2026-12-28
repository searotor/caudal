"""A sale that is not made (SPEC 16.4.3, 16.4.6), by hand and against the engine."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator
from app.core.calc.flags import CalcError
from app.core.calc.model import Ledger, Lot, MovementRow
from app.core.calc.sale import LossUse, merged_lots, offset_losses, simulate_sale
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import d
from tests.calc.strategies import END, PAIRS, ledgers

D = Decimal


def lot(units: str, cost: str, on: str) -> Lot:
    return Lot(D(units), D(cost), d(on))


def test_oldest_first_and_part_of_a_lot() -> None:
    """The sale of the example of 5.4: 120 of 112 for 700 and 32 for 240, at 11. All of the
    first and 8 of the second, 240 x 8 / 32 = 60: 1,320 - 760 = 560."""
    lots = [lot("112", "700", "2024-01-10"), lot("32", "240", "2024-06-10")]
    out = simulate_sale(lots, D(120), D(1320))
    assert (out.cost_base, out.gain) == (760, 560)
    assert out.lots == [lots[0], lot("8", "60", "2024-06-10")]


def test_example_of_two_accounts() -> None:
    """10 bought at 10 in account 1 and later 10 at 20 in account 2. Selling 10 at 30 from the
    second: 300 - 200 = 100 by account, 300 - 100 = 200 with all of them in one queue."""
    first, second = [lot("10", "100", "2024-01-10")], [lot("10", "200", "2024-06-10")]
    assert simulate_sale(second, D(10), D(300)).gain == 100
    assert simulate_sale(merged_lots([second, first]), D(10), D(300)).gain == 200
    assert second == [lot("10", "200", "2024-06-10")]


def test_no_more_than_there_is() -> None:
    lots = [lot("10", "100", "2024-01-10")]
    for units in ("10.00000001", "0", "-1"):
        with pytest.raises(ValueError, match="no more than there are"):
            simulate_sale(lots, D(units), D(100))
    with pytest.raises(ValueError, match="no more than there are"):
        simulate_sale([], D(1), D(100))


def test_loss_example_of_the_specification() -> None:
    # Loss 800, gains 300, interest and dividends 400: 300, then 25 % of 400, and 400 left.
    assert offset_losses(D(800), D(300), D(400), D(0)) == LossUse(D(300), D(100), D(400))


def test_small_loss_and_no_income() -> None:
    assert offset_losses(D(200), D(300), D(400), D(0)) == LossUse(D(200), D(0), D(0))
    assert offset_losses(D(200), D(-50), D(-10), D(0)) == LossUse(D(0), D(0), D(200))


def test_earlier_losses_go_after_this_one() -> None:
    """Loss 200, gains 300, income 400 and 500 of earlier years: 200 against gains; of the
    earlier ones, the 100 of gains that are left and 100 of income; 300 wait."""
    use = offset_losses(D(200), D(300), D(400), D(500))
    assert (use.against_gains, use.against_income, use.left) == (200, 0, 0)
    assert (use.prior_against_gains, use.prior_against_income, use.prior_left) == (100, 100, 300)
    with pytest.raises(ValueError, match="positive"):
        offset_losses(D(-1), D(0), D(0), D(0))


def _with_sale(ledger: Ledger, key: tuple[int, int], units: Decimal, amount: Decimal) -> Ledger:
    sale = MovementRow(
        id=max(x.id for x in ledger.movements) + 1,
        account_id=key[0],
        instrument_id=key[1],
        type=MovementType.SELL,
        trade_date=END + timedelta(days=1),
        seq=0,
        units=-units,
        price=None,
        amount=amount,
        currency="EUR",
        amount_base=None,
        fee=None,
        tax=None,
        cost_override=None,
        cash_account_id=None,
        transfer_peer_id=None,
    )
    return replace(ledger, movements=[*ledger.movements, sale])


@settings(max_examples=150, deadline=None)
@given(
    ledgers(),
    st.sampled_from(PAIRS),
    st.decimals(min_value=D("0.01"), max_value=1, places=2),
    st.decimals(min_value=D("0.01"), max_value=5000, places=2),
)
def test_same_as_recording_the_sale(
    ledger: Ledger, key: tuple[int, int], part: Decimal, amount: Decimal
) -> None:
    """Criterion 4.d, lot by lot, with any ledger."""
    on = END + timedelta(days=1)
    try:
        lots = Calculator(ledger).lots(*key, on)
    except CalcError:
        return
    units = (sum((x.units for x in lots), D(0)) * part).quantize(D("0.00000001"))
    if units <= 0:
        return
    kept = list(lots)
    out = simulate_sale(lots, units, amount)
    after = Calculator(_with_sale(ledger, key, units, amount))
    recorded = after.realized(Scope(ScopeKind.HOUSEHOLD), on, on)
    assert [Lot(x.units, x.cost_base, x.acquired_on) for x in recorded] == out.lots
    assert sum((x.gain_base for x in recorded), D(0)) == out.gain
    assert lots == kept
