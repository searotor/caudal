"""The one rule that gives a movement its amount in the base currency (SPEC 4.1, 4.2)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from app.core.calc.model import MovementRow
from app.core.calc.numeric import MONEY_SCALE, ONE, q
from app.core.types import Money


def movement_amount_base(m: MovementRow, rate_of: Callable[[str, date], Decimal]) -> Money:
    """`amount_base` if given; else amount x rate(trade_date), quantized to the money scale.

    ``rate_of(currency, day)`` is the rate currency -> base (1 for the base currency) and raises
    ``FxMissing`` when there is none. The computed value plays the role of the persisted column
    (SPEC 4.1), so it is rounded like it. Must run inside a calculation context.
    """
    if m.amount_base is not None:
        return m.amount_base
    rate = rate_of(m.currency, m.trade_date)
    return m.amount if rate == ONE else q(m.amount * rate, MONEY_SCALE)
