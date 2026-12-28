"""What a sale would do, without doing it, and how a loss is used in Spain (SPEC 16.4.5 and
16.4.6). Pure: the lots are read, never changed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import chain

from app.core.calc.model import Lot
from app.core.calc.numeric import MONEY_SCALE, ZERO, in_calc_context, q
from app.core.types import Money, Units

INCOME_PARTS = 4  # a loss takes up to one of these parts, 25 %, of interest and dividends


@dataclass(frozen=True)
class SaleOutcome:
    """The same gain the engine would give if the sale were recorded."""

    units: Units
    proceeds: Money  # what is received, with the fee taken off
    cost_base: Money
    gain: Money
    lots: Sequence[Lot]  # what each lot gave, oldest first


@dataclass(frozen=True)
class LossUse:
    """Where a loss goes, in this order. against_gains + against_income + left = the loss.
    The losses of earlier years go after it, against what it leaves of the same two."""

    against_gains: Money
    against_income: Money  # up to 25 % of interest and dividends
    left: Money  # for the next four years
    prior_against_gains: Money = ZERO
    prior_against_income: Money = ZERO
    prior_left: Money = ZERO


@in_calc_context
def simulate_sale(lots: Sequence[Lot], units: Units, proceeds: Money) -> SaleOutcome:
    """The FIFO rule of `Calculator._consume` (SPEC 5.4), also in its rounding: part of a lot
    costs q(cost x taken / units, 4), and lots left with 0 units go with what is before them.

    Raises ValueError when there are not so many units."""
    if units <= 0 or units > sum((x.units for x in lots), ZERO):
        raise ValueError("a sale needs some units and no more than there are")
    taken: list[Lot] = []
    left = units
    for lot in lots:
        if lot.units <= left:
            taken.append(lot)
            left -= lot.units
        elif left > 0:
            part = q(lot.cost_base * left / lot.units, MONEY_SCALE)
            taken.append(Lot(left, part, lot.acquired_on))
            left = ZERO
        else:
            break
    cost = sum((x.cost_base for x in taken), ZERO)
    return SaleOutcome(units, proceeds, cost, proceeds - cost, taken)


def merged_lots(by_account: Sequence[Sequence[Lot]]) -> list[Lot]:
    """The lots of several accounts of the same holders in one queue, by date. On the same day,
    in the order of the accounts."""
    return sorted(chain.from_iterable(by_account), key=lambda x: x.acquired_on)


@in_calc_context
def offset_losses(loss: Money, gains: Money, income: Money, prior: Money) -> LossUse:
    """`loss` and `prior` are positive; `gains` and `income` count when they are."""
    if loss < 0 or prior < 0:
        raise ValueError("losses are positive")
    gains, limit = max(gains, ZERO), max(income, ZERO) / INCOME_PARTS
    first = min(loss, gains)
    second = min(loss - first, limit)
    prior_first = min(prior, gains - first)
    prior_second = min(prior - prior_first, limit - second)
    return LossUse(
        first,
        second,
        loss - first - second,
        prior_first,
        prior_second,
        prior - prior_first - prior_second,
    )
