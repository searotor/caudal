"""What a portfolio costs in a year (SPEC 16.4.3, report 5). The cost of a product is already
taken off its price, so nothing here is ever taken off a return again."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from datetime import date

from app.core.calc.amounts import movement_amount_base
from app.core.calc.engine import Calculator
from app.core.calc.model import Ledger, MovementRow
from app.core.calc.numeric import HUNDRED, ONE, ZERO, in_calc_context
from app.core.types import InstrumentKind, Money, MovementType, Pct

# Shares and bonds have no manager to pay: without a written cost, theirs is 0
NO_MANAGER: Collection[InstrumentKind] = frozenset({"stock", "bond"})
_WITH_FEE = frozenset(
    {MovementType.BUY, MovementType.SELL, MovementType.DIVIDEND, MovementType.INTEREST}
)
Position = tuple[int, int]  # account, instrument


def _fee_of(calc: Calculator, ledger: Ledger, m: MovementRow) -> Money:
    amount = movement_amount_base(m, lambda c, on: ledger.fx.to_base(c, on)[1])
    if m.type in _WITH_FEE:
        if not m.fee:
            return ZERO
        if m.amount != 0:
            return m.fee * amount / m.amount
        return m.fee * ledger.fx.to_base(m.currency, m.trade_date)[1]
    if m.type != MovementType.FEE:
        return ZERO
    in_units = ZERO
    if m.units and m.instrument_id is not None:
        price = calc.price_on(m.instrument_id, m.trade_date)[0] if m.price is None else m.price
        currency = calc.instruments[m.instrument_id].currency
        in_units = abs(m.units) * price * ledger.fx.to_base(currency, m.trade_date)[1]
    return in_units - amount


@in_calc_context
def recorded_fees(
    calc: Calculator, ledger: Ledger, start: date, end: date
) -> Mapping[Position, Money]:
    """The fees in [start, end] that name an instrument, in the base currency: those of buying,
    selling and dividends, and the fees by themselves, in money or in units. What was given back
    takes off. Taxes are not fees."""
    out: dict[Position, Money] = defaultdict(lambda: ZERO)
    for m in ledger.movements:
        if m.instrument_id is not None and start <= m.trade_date <= end:
            fee = _fee_of(calc, ledger, m)
            if fee:
                out[(m.account_id, m.instrument_id)] += fee
    return dict(out)


@in_calc_context
def yearly_cost(value: Money, annual_cost_pct: Pct) -> Money:
    return value * annual_cost_pct / HUNDRED


@in_calc_context
def projected(
    holdings: Iterable[tuple[Money, Pct]], return_pct: Pct, years: int
) -> tuple[Money, Money]:
    """What `holdings` (value, yearly cost in %) would be worth in some years, with their costs
    and without them. The return is the one before costs: each year it is that less the cost."""
    with_costs = without = ZERO
    for value, cost in holdings:
        with_costs += value * max(ZERO, ONE + (return_pct - cost) / HUNDRED) ** years
        without += value * (ONE + return_pct / HUNDRED) ** years
    return with_costs, without
