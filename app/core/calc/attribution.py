"""Where the gain of a period comes from, position by position (SPEC 16.4.3, report 1).

    gain = value at the end - value at the start - what came in + what went out

and, apart, the part of it that the exchange rate made, day by day:

    currency = sum of V(t - 1) x (c(t) - c(t - 1)),  V in the currency of the instrument

What is on its way between two funds is a fixed amount in the base currency: no rate moves it.

The returns are those of ``Calculator.summary`` without valuing every day: between two days with
flows the daily returns multiply up to (value at the end / value at the start), so only the days
with flows and the days before them are looked at.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from app.core.calc.amounts import movement_amount_base
from app.core.calc.engine import Calculator
from app.core.calc.flags import CalcError, Flag, XirrNoSolution
from app.core.calc.model import FxMissing, Ledger, MovementRow
from app.core.calc.numeric import ONE, ZERO, days, in_calc_context
from app.core.calc.pockets import Pocket
from app.core.calc.returns import daily_return, xirr
from app.core.types import Money, MovementType, Rate, Scope, scope_positions

ONE_DAY = timedelta(days=1)
Position = tuple[int, int]  # account, instrument
Flow = tuple[Money, Money]  # in and out, both 0 or more


@dataclass(frozen=True, slots=True)
class PositionGain:
    value_start: Money
    value_end: Money
    inflow: Money
    outflow: Money  # sold, switched to another fund or paid as a dividend
    income: Money  # the dividends and interest in `outflow`
    gain: Money
    gain_currency: Money
    gain_instrument: Money
    twr: Rate | None  # None: nothing was invested
    xirr: Rate | None  # None: it has no solution
    flags: int  # of the days looked at


@dataclass(frozen=True, slots=True)
class Attribution:
    lines: Mapping[Position, PositionGain]  # without those that had and did nothing
    gain: Money
    twr: Rate | None
    xirr: Rate | None


@dataclass(frozen=True, slots=True)
class Unknown:
    """What has to be put right before `positions` can have figures."""

    code: Literal["price", "negative_units"]
    account_id: int
    instrument_id: int
    on: date
    positions: frozenset[Position]


def _key(pocket: Pocket | None) -> Position | None:
    if pocket is None or pocket.kind != "pos" or pocket.instrument_id is None:
        return None
    return pocket.account_id, pocket.instrument_id


def _in_units(ledger: Ledger, start: date, end: date) -> Iterable[tuple[Position, MovementRow]]:
    """The movements of the period that change the units of a position."""
    for m in ledger.movements:
        if m.instrument_id is not None and m.units and start <= m.trade_date <= end:
            yield (m.account_id, m.instrument_id), m


# ------------------------------------------------------------------ what is not known


def _destinations(ledger: Ledger) -> Mapping[int, frozenset[int]]:
    """Each transfer that leaves, with the movements where it arrives."""
    out: dict[int, frozenset[int]] = {
        m.id: frozenset({m.transfer_peer_id})
        for m in ledger.movements
        if m.type == MovementType.TRANSFER_OUT and m.transfer_peer_id is not None
    }
    for g in ledger.transfer_groups:
        many = frozenset(i for i, _ in g.many)
        if g.shape == "one_to_many":
            out[g.single_id] = many
        else:
            out |= dict.fromkeys(many, frozenset({g.single_id}))
    return out


@in_calc_context
def unknowns(
    calc: Calculator, ledger: Ledger, positions: Iterable[Position], start: date, end: date
) -> list[Unknown]:
    """Why some positions cannot have figures in [start, end], by date.

    A position that stopped at a wrong movement; one with units and without a price on the day
    before `start` or on `end`; and units that came or went when nothing said what they were
    worth, not even their own movement: all of their value would look like a gain, also in the
    fund they were switched to.
    """
    wanted = frozenset(positions)
    found: dict[tuple[Literal["price", "negative_units"], int, int, date], set[Position]] = (
        defaultdict(set)
    )
    for account_id, instrument_id in wanted:
        try:
            calc.lots(account_id, instrument_id, end)
        except CalcError as error:  # of this position or of the one its units come from
            source = instrument_id if error.instrument_id is None else error.instrument_id
            found[("negative_units", error.account_id, source, error.on)].add(
                (account_id, instrument_id)
            )
            continue
        for on in (start - ONE_DAY, end):
            if (
                calc.units(account_id, instrument_id, on) != 0
                and calc.price_on(instrument_id, on)[2] & Flag.UNPRICED
            ):
                found[("price", account_id, instrument_id, on)].add((account_id, instrument_id))
                break
    destinations: Mapping[int, frozenset[int]] | None = None
    owner: dict[int, Position] = {}
    for position, m in _in_units(ledger, start, end):
        if calc.price_on(position[1], m.trade_date)[0] != 0:
            continue
        if destinations is None:  # hardly ever needed
            destinations = _destinations(ledger)
            owner = {
                x.id: (x.account_id, x.instrument_id)
                for x in ledger.movements
                if x.instrument_id is not None
            }
        touched = {position, *(owner[i] for i in destinations.get(m.id, ()) if i in owner)}
        if touched & wanted:
            found[("price", *position, m.trade_date)] |= touched & wanted
    return [
        Unknown(code, account_id, instrument_id, on, frozenset(who))
        for (code, account_id, instrument_id, on), who in sorted(
            found.items(), key=lambda x: (x[0][3], x[0])
        )
    ]


# ------------------------------------------------------------------ the gain


def _returns(
    start: date,
    end: date,
    values: Mapping[date, Money],
    flows: Mapping[date, Flow],
    turns: Iterable[date],
) -> tuple[Rate | None, Rate | None]:
    """(TWR, XIRR) as `Calculator.summary` gives them. `turns` has every day with flows or with a
    change of units; `values`, the value of those days, of the days before them, of `end` and of
    the day before `start`."""
    v_start = last = values[start - ONE_DAY]
    growth = ONE
    invested = last > 0
    for on in sorted(turns):
        before = values[on - ONE_DAY]
        inflow, outflow = flows.get(on, (ZERO, ZERO))
        invested = invested or inflow > 0
        if last != 0:
            growth *= before / last
        last = values[on]
        growth *= ONE + daily_return(before, inflow, -outflow, last)[0]
    if last != 0:
        growth *= values[end] / last
    cash = [(start, -v_start), *((on, o - i) for on, (i, o) in sorted(flows.items()))]
    try:
        rate: Rate | None = xirr([*cash, (end, values[end])])
    except XirrNoSolution:
        rate = None
    return (growth - ONE if invested else None), rate


def _currency_effect(
    calc: Calculator,
    position: Position,
    weight: Decimal,
    rates: Sequence[Rate | None],
    start: date,
) -> Money:
    """`rates` starts on the day before `start`; None: there was no rate yet, nor any units."""
    account_id, instrument_id = position
    total = ZERO
    for k in range(1, len(rates)):
        old, new = rates[k - 1], rates[k]
        if old is None or new is None or old == new:
            continue
        before = start + timedelta(days=k - 2)
        units = calc.units(account_id, instrument_id, before)
        if units != 0:
            total += units * calc.price_on(instrument_id, before)[0] * (new - old)
    return weight * total


def _rates(ledger: Ledger, currency: str, start: date, end: date) -> list[Rate | None]:
    out: list[Rate | None] = []
    for on in days(start, end):
        try:
            out.append(ledger.fx.to_base(currency, on)[1])
        except FxMissing:
            out.append(None)
    return out


def _income(
    ledger: Ledger, weights: Mapping[Position, Decimal], start: date, end: date
) -> Mapping[Position, Money]:
    out: dict[Position, Money] = defaultdict(lambda: ZERO)
    for m in ledger.movements:
        if m.type not in (MovementType.DIVIDEND, MovementType.INTEREST) or m.instrument_id is None:
            continue
        position = (m.account_id, m.instrument_id)
        if position in weights and start <= m.trade_date <= end:
            out[position] += weights[position] * _amount_base(ledger, m)
    return out


def _amount_base(ledger: Ledger, m: MovementRow) -> Money:
    return movement_amount_base(m, lambda currency, on: ledger.fx.to_base(currency, on)[1])


@in_calc_context
def attribute(
    calc: Calculator, ledger: Ledger, scope: Scope, start: date, end: date
) -> Attribution:
    """The gain in [start, end] of each position of a ``PORTFOLIO`` scope and of all together,
    by their weights. `unknowns` says which ones must not be asked for."""
    weights = scope_positions(scope)
    flows: dict[Position, dict[date, Flow]] = {p: {} for p in weights}
    together: dict[date, Flow] = {}  # a switch between two of the positions is not in it
    turns: dict[Position, set[date]] = {p: set() for p in weights}
    for on in days(start, end):
        for leg in calc.legs_on(on):
            source, target = _key(leg.src), _key(leg.dst)
            out = weights.get(source, ZERO) * leg.value if source else ZERO
            into = weights.get(target, ZERO) * leg.value if target else ZERO
            if out:
                _add(flows[source], on, -out)  # type: ignore[index]
            if into:
                _add(flows[target], on, into)  # type: ignore[index]
            if into != out:
                _add(together, on, into - out)
    for position, m in _in_units(ledger, start, end):
        if position in turns:
            turns[position].add(m.trade_date)
    for position, found in flows.items():
        turns[position] |= found.keys()
    all_turns = set().union(*turns.values())
    looked_at = {start - ONE_DAY, end} | all_turns | {on - ONE_DAY for on in all_turns}
    values, flags = _values(calc, scope, looked_at)

    rates: dict[str, list[Rate | None]] = {}
    income = _income(ledger, weights, start, end)
    lines: dict[Position, PositionGain] = {}
    for position, weight in weights.items():
        own = {on: values[on].get(position, ZERO) for on in looked_at}
        v_start, v_end = own[start - ONE_DAY], own[end]
        moved = flows[position]
        if v_start == 0 and v_end == 0 and not moved:
            continue
        inflow = sum((i for i, _ in moved.values()), ZERO)
        outflow = sum((o for _, o in moved.values()), ZERO)
        gain = v_end - v_start - inflow + outflow
        currency = calc.instruments[position[1]].currency
        effect = ZERO
        if currency != ledger.base_currency:
            if currency not in rates:
                rates[currency] = _rates(ledger, currency, start - ONE_DAY, end)
            effect = _currency_effect(calc, position, weight, rates[currency], start)
        twr, irr = _returns(start, end, own, moved, turns[position])
        lines[position] = PositionGain(
            v_start, v_end, inflow, outflow, income.get(position, ZERO), gain, effect,
            gain - effect, twr, irr, flags[position],
        )  # fmt: skip
    totals = {on: sum(found.values(), ZERO) for on, found in values.items()}
    twr, irr = _returns(start, end, totals, together, all_turns)
    return Attribution(lines, sum((x.gain for x in lines.values()), ZERO), twr, irr)


def _add(flows: dict[date, Flow], on: date, value: Money) -> None:
    inflow, outflow = flows.get(on, (ZERO, ZERO))
    flows[on] = (inflow + value, outflow) if value > 0 else (inflow, outflow - value)


def _values(
    calc: Calculator, scope: Scope, looked_at: Iterable[date]
) -> tuple[dict[date, dict[Position, Money]], dict[Position, int]]:
    """The value of each position on each day, with what is on its way to it."""
    values: dict[date, dict[Position, Money]] = {}
    flags: dict[Position, int] = defaultdict(int)
    for on in looked_at:
        found: dict[Position, Money] = defaultdict(lambda: ZERO)
        for h in calc.holdings(scope, on):
            if h.instrument_id is not None:
                position = (h.account_id, h.instrument_id)
                found[position] += h.value_base
                flags[position] |= h.flags
        values[on] = found
    return values, flags


@in_calc_context
def fees_without_instrument(
    ledger: Ledger, accounts: Mapping[int, Decimal], start: date, end: date
) -> Money:
    """What those accounts paid, by their weight, in fees that name no instrument; what was given
    back takes off."""
    return sum(
        (
            -accounts[m.account_id] * _amount_base(ledger, m)
            for m in ledger.movements
            if m.type == MovementType.FEE
            and m.instrument_id is None
            and m.account_id in accounts
            and start <= m.trade_date <= end
        ),
        ZERO,
    )
