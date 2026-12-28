"""What to buy with some money and what to switch to get back to the targets (SPEC 16.4.4 and
16.4.5). Pure. Money in the base currency.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_FLOOR, Decimal
from typing import Literal

from app.core.calc.numeric import HUNDRED, ONE, UNITS_SCALE, ZERO, in_calc_context, q
from app.core.calc.transfers import split_by_weights
from app.core.types import Money, Pct, Price, Units

FEE_WARNING_PCT = Decimal(1)  # a fee over this part of the order: better to wait
CENTS = 2
CENT = ONE.scaleb(-CENTS)
_CONTRIBUTION_STEPS = 21  # the search of a contribution gives up over 1,000 times the portfolio

Holders = tuple[tuple[int, Pct], ...]  # sorted: equal holders and shares compare equal


@dataclass(frozen=True)
class FeeRule:
    """The larger of `minimum` and `fixed` + `pct` % of the order. All 0 for a fund."""

    fixed: Money = Decimal(0)
    pct: Pct = Decimal(0)
    minimum: Money = Decimal(0)


@dataclass(frozen=True)
class PositionPart:
    """The units of an instrument in one account."""

    account_id: int
    value: Money
    holders: Holders


@dataclass(frozen=True)
class AllocPosition:
    """An instrument of the portfolio, held or only wanted."""

    instrument_id: int
    fund: bool  # any amount; the others in whole units unless `fractional`
    target_pct: Pct
    parts: Sequence[PositionPart] = ()
    price: Price | None = None  # of a unit; None: not known, and then nothing is bought of it
    fractional: bool = False
    min_buy: Money = Decimal(0)
    fee: FeeRule = FeeRule()
    switchable: bool = False  # to another fund without being taxed then
    buy_account_id: int | None = None  # None: the account that has most of it
    buy_holders: Holders = ()

    @property
    def value(self) -> Money:
        return sum((x.value for x in self.parts), ZERO)

    @property
    def order_account_id(self) -> int | None:
        if self.buy_account_id is not None or not self.parts:
            return self.buy_account_id
        return max(self.parts, key=lambda x: (x.value, -x.account_id)).account_id


@dataclass(frozen=True)
class AllocRules:
    band_points: Pct = Decimal(5)
    band_ratio: Decimal = Decimal("0.25")
    price_buffer_pct: Pct = Decimal(0)


NotBought = Literal["no_price", "under_minimum", "under_a_unit", "at_target"]


@dataclass(frozen=True)
class BuyLine:
    instrument_id: int
    account_id: int | None
    amount: Money  # without the fee
    fee: Money
    units: Units | None  # None for a fund
    price: Price | None  # with the buffer, what the units were worked out with; None for a fund
    value_after: Money  # with what is paid for it, so with the buffer
    pct_before: Pct
    pct_after: Pct
    not_bought: NotBought | None = None
    fee_is_large: bool = False  # over FEE_WARNING_PCT of the order


@dataclass(frozen=True)
class BuyPlan:
    """Sum of `amount` and `fee` of the lines + cash_left = cash, to the cent."""

    cash: Money
    lines: Sequence[BuyLine]
    fees: Money
    cash_left: Money


@dataclass(frozen=True)
class Deviation:
    instrument_id: int
    value: Money
    pct: Pct
    target_pct: Pct
    band: Pct
    outside: bool  # by a cent or more: exactly at the band is inside


@dataclass(frozen=True)
class Switch:
    from_instrument_id: int
    from_account_id: int
    to_instrument_id: int
    to_account_id: int
    amount: Money


@dataclass(frozen=True)
class RebalancePlan:
    deviations: Sequence[Deviation]
    # Bought as `buy_plan` says, it brings all inside, and a cent less does not. 0: they already
    # are. None: no contribution does.
    contribution: Money | None
    switches: Sequence[Switch]
    after: Sequence[Deviation]  # with the switches done
    listed_over: Sequence[int]  # outside their band, above it, and only a sale lowers them


@in_calc_context
def order_fee(rule: FeeRule, amount: Money) -> Money:
    """Of an order of `amount`, without rounding. Nothing is ordered, nothing is paid."""
    if amount <= 0:
        return ZERO
    return max(rule.minimum, rule.fixed + rule.pct * amount / HUNDRED)


# --------------------------------------------------------------------------- buying


@dataclass(frozen=True)
class _Order:
    amount: Money
    fee: Money = ZERO
    units: Units | None = None
    price: Price | None = None


def _level(positions: Sequence[AllocPosition], cash: Money) -> dict[int, Money]:
    """What each one lacks to get to the level L where all that is lacking adds up to `cash`:
    max(0, L x target - value). Every target is over 0. Not rounded."""
    order = sorted(positions, key=lambda p: (p.value / p.target_pct, p.instrument_id))
    out = {p.instrument_id: ZERO for p in order}
    total, targets = cash, ZERO
    for k, p in enumerate(order, 1):
        total += p.value
        targets += p.target_pct
        # L = total / targets: the next one is already there
        if k == len(order) or total * order[k].target_pct <= order[k].value * targets:
            for x in order[:k]:
                # multiplied first: an exact amount stays exact
                out[x.instrument_id] = max(ZERO, total * x.target_pct / targets - x.value)
            break
    return out


def _listed_order(p: AllocPosition, price: Price, wanted: Money, rules: AllocRules) -> _Order:
    """The most that fits in `wanted` with its fee."""
    rule, rate = p.fee, ONE + p.fee.pct / HUNDRED
    if not p.fractional:
        price *= ONE + rules.price_buffer_pct / HUNDRED
    room = min(wanted - rule.minimum, (wanted - rule.fixed) / rate)
    step = CENT if p.fractional else price

    def order(n: Decimal) -> _Order | None:
        exact = n * step
        amount, fee = q(exact, CENTS), q(order_fee(rule, exact), CENTS)
        if amount + fee > wanted:
            return None  # rounding to the cent took it over
        return _Order(amount, fee, q(amount / price, UNITS_SCALE) if p.fractional else n, price)

    high = (room / step).to_integral_value(ROUND_FLOOR)
    if high <= 0:
        return _Order(ZERO)
    if best := order(high):
        return best
    # The two roundings take a cent at most, which is many units when one is worth almost nothing
    low = max(ZERO, ((room - CENT) / step).to_integral_value(ROUND_FLOOR))
    best = order(low) or _Order(ZERO)
    while high - low > 1:
        middle = ((low + high) / 2).to_integral_value(ROUND_FLOOR)
        if found := order(middle):
            low, best = middle, found
        else:
            high = middle
    return best


def _orders(
    positions: Sequence[AllocPosition], cash: Money, rules: AllocRules, left_out: Collection[int]
) -> tuple[dict[int, _Order], dict[int, Money]]:
    """The orders, and what each one lacked before rounding to units (SPEC 16.4.4, 1 to 3)."""
    usable = [
        p for p in positions if p.target_pct > 0 and p.price and p.instrument_id not in left_out
    ]
    wanted = _level(usable, cash)
    orders: dict[int, _Order] = {}
    left = cash
    for p in usable:
        if not p.fund and p.price:
            order = _listed_order(p, p.price, wanted[p.instrument_id], rules)
            orders[p.instrument_id] = order
            left -= order.amount + order.fee
    funds = _level([p for p in usable if p.fund], left)
    # The largest goes last: it takes the cents that rounding leaves
    shares = sorted(((x, i) for i, x in funds.items() if x > 0), key=lambda s: (s[0], -s[1]))
    if shares:
        cents = split_by_weights(left, [x for x, _ in shares], CENTS)
        orders |= {i: _Order(x) for (_, i), x in zip(shares, cents, strict=True)}
    return orders, wanted


@in_calc_context
def buy_plan(positions: Sequence[AllocPosition], cash: Money, rules: AllocRules) -> BuyPlan:
    """SPEC 16.4.4. `cash` in whole cents."""
    if cash < 0 or cash != q(cash, CENTS):
        raise ValueError("the money to share is in whole cents")
    under: set[int] = set()
    while True:
        orders, wanted = _orders(positions, cash, rules, under)
        short = [
            (orders[p.instrument_id].amount, p.instrument_id)
            for p in positions
            if p.instrument_id in orders and 0 < orders[p.instrument_id].amount < p.min_buy
        ]
        if not short:
            break
        under.add(min(short)[1])  # one at a time: without it, the others may get to theirs

    none = _Order(ZERO)
    before = sum((p.value for p in positions), ZERO)
    after = before + sum((x.amount for x in orders.values()), ZERO)
    lines: list[BuyLine] = []
    for p in positions:
        order = orders.get(p.instrument_id, none)
        reason: NotBought | None = None
        if order.amount == 0:
            if p.target_pct > 0 and not p.price:
                reason = "no_price"
            elif p.instrument_id in under:
                reason = "under_minimum"
            elif not p.fund and wanted.get(p.instrument_id, ZERO) > 0:
                reason = "under_a_unit"
            else:
                reason = "at_target"
        value_after = p.value + order.amount
        lines.append(
            BuyLine(
                p.instrument_id,
                p.order_account_id,
                order.amount,
                order.fee,
                order.units,
                order.price,
                value_after,
                _pct(p.value, before),
                _pct(value_after, after),
                reason,
                order.fee * HUNDRED > order.amount * FEE_WARNING_PCT,
            )
        )
    fees = sum((x.fee for x in lines), ZERO)
    return BuyPlan(cash, lines, fees, cash - fees - sum((x.amount for x in lines), ZERO))


# --------------------------------------------------------------------------- rebalancing


def _pct(value: Money, total: Money) -> Pct:
    return value * HUNDRED / total if total else ZERO


def _deviations(
    positions: Sequence[AllocPosition], values: Mapping[int, Money], rules: AllocRules
) -> list[Deviation]:
    total = sum(values.values(), ZERO)
    out: list[Deviation] = []
    for p in positions:
        value = values[p.instrument_id]
        band = min(rules.band_points, rules.band_ratio * p.target_pct)
        over = abs(value - p.target_pct * total / HUNDRED) - band * total / HUNDRED
        out.append(
            Deviation(p.instrument_id, value, _pct(value, total), p.target_pct, band, over >= CENT)
        )
    return out


def _contribution(
    positions: Sequence[AllocPosition], deviations: Sequence[Deviation], rules: AllocRules
) -> Money | None:
    if not any(x.outside for x in deviations):
        return ZERO

    def enough(cash: Money) -> bool:
        lines = buy_plan(positions, cash, rules).lines
        after = _deviations(positions, {x.instrument_id: x.value_after for x in lines}, rules)
        return not any(x.outside for x in after)

    total = sum((x.value for x in deviations), ZERO)
    # What is over only gets inside by the rest growing: no less than this does it
    least = ZERO
    for x in deviations:
        if x.value < CENT:
            continue
        most = x.target_pct + x.band
        if most == 0:
            return None
        least = max(least, (x.value - CENT) * HUNDRED / most - total)
    low = q(least, CENTS)
    if enough(low):
        while low > 0 and enough(low - CENT):
            low -= CENT
        return low
    step = max(CENT, q(total / 1000, CENTS))
    for _ in range(_CONTRIBUTION_STEPS):
        high = low + step
        if enough(high):
            break
        low, step = high, step * 2
    else:
        return None
    while high - low > CENT:
        middle = q((low + high) / 2, CENTS)
        if enough(middle):
            high = middle
        else:
            low = middle
    return high


def _to_cents(value: Money) -> Money:
    """Down: a switch never takes more than there is."""
    return value.quantize(CENT, rounding=ROUND_FLOOR)


def _switches(pool: Sequence[AllocPosition]) -> list[Switch]:
    """The largest surplus with the largest gap, again and again, between funds of the same
    holders. What is left of a cent stays where it is, so that doing it twice changes nothing."""
    total = sum((p.value for p in pool), ZERO)
    targets = sum((p.target_pct for p in pool), ZERO)
    if targets == 0:
        return []  # nowhere to go
    over: dict[int, Money] = {}
    gap: dict[int, Money] = {}
    for p in pool:
        off = p.value - total * p.target_pct / targets
        (over if off > 0 else gap)[p.instrument_id] = _to_cents(abs(off))
    parts = {p.instrument_id: {x: _to_cents(x.value) for x in p.parts} for p in pool}
    accounts: dict[int, dict[Holders, int]] = {}  # where each one is received, by its holders
    for p in pool:
        by_size = sorted(p.parts, key=lambda x: (x.value, -x.account_id))
        accounts[p.instrument_id] = {x.holders: x.account_id for x in by_size}
        if p.buy_account_id is not None:
            accounts[p.instrument_id][p.buy_holders] = p.buy_account_id

    def largest(amounts: Mapping[int, Money]) -> list[int]:
        return sorted((i for i, x in amounts.items() if x > 0), key=lambda i: (-amounts[i], i))

    def following() -> Switch | None:
        for source in largest(over):
            for target in largest(gap):
                fit = [
                    (left, -x.account_id, x)
                    for x, left in parts[source].items()
                    if left > 0 and x.holders in accounts[target]
                ]
                if fit:
                    left, _, part = max(fit, key=lambda f: f[:2])
                    amount = min(over[source], gap[target], left)
                    parts[source][part] -= amount
                    over[source] -= amount
                    gap[target] -= amount
                    receives = accounts[target][part.holders]
                    return Switch(source, part.account_id, target, receives, amount)
        return None

    out: list[Switch] = []
    while (switch := following()) is not None:
        out.append(switch)
    return out


@in_calc_context
def rebalance_plan(positions: Sequence[AllocPosition], rules: AllocRules) -> RebalancePlan:
    """SPEC 16.4.5. What is not a fund that can be switched stays as it is."""
    values = {p.instrument_id: p.value for p in positions}
    deviations = _deviations(positions, values, rules)
    outside = {x.instrument_id for x in deviations if x.outside}
    pool = [p for p in positions if p.fund and p.switchable and p.price]
    movable = {p.instrument_id for p in pool}
    switches = _switches(pool) if outside & movable else []
    for x in switches:
        values[x.from_instrument_id] -= x.amount
        values[x.to_instrument_id] += x.amount
    return RebalancePlan(
        deviations,
        _contribution(positions, deviations, rules),
        switches,
        _deviations(positions, values, rules),
        [
            x.instrument_id
            for x in deviations
            if x.outside and x.pct > x.target_pct and x.instrument_id not in movable
        ],
    )
