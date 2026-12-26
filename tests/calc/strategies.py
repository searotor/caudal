"""Hypothesis strategies: small invented ledgers that are valid by construction.

Fixed structure (all invented):

| account | type | cash | settlement | institution | holders (share %) |
| --- | --- | --- | --- | --- | --- |
| 1 | current | own | - | 1 | 1: 50, 2: 50 |
| 2 | brokerage | - | 1 | 1 | 1: 100 |
| 3 | fund_account | - (EXTERIOR) | - | 2 | 1: 100 |
| 4 | savings | own | - | 2 | 1: 30, 2: 70 |

Instruments 1 and 2 (equity) and 3 (fixed_income), EUR. Prices for some days of a short
window (missing days exercise "last price <= d" and the implicit price).

Every ledger opens on day 0 with contributions and a buy in each (account, instrument), so all
later operations have something to work on: account 2 buys through its settlement account and
account 3 through EXTERIOR. Each ledger then always contains a same-day paired switch, a paired
switch across days, a sell, a fee/tax in units or a negative adjustment and an unpaired transfer,
plus random operations. Operations are drawn as specs and resolved by a small simulation in the
SPEC 4.3 order, so that sells, fees in units, negative adjustments and transfers draw their units
from what is held and never exceed it. `test_strategies_exercise_the_properties` measures how
often each feature really appears.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from hypothesis import strategies as st

from app.core.calc import movement_order_key
from app.core.calc.model import Ledger, MovementRow
from app.core.types import MovementType as T
from tests.calc.helpers import LedgerBuilder

DAY0 = date(2024, 1, 1)
N_DAYS = 10
MAX_LAG = 3
END = DAY0 + timedelta(days=N_DAYS + MAX_LAG)
CASH_ACCOUNTS = (1, 4)
POSITION_ACCOUNTS = (1, 2, 3)
INSTRUMENTS = (1, 2, 3)

days_st = st.integers(0, N_DAYS - 1)
money_st = st.decimals(min_value=1, max_value=5000, places=2)
small_money_st = st.decimals(min_value=0, max_value=20, places=2)
units_st = st.decimals(min_value=Decimal("0.0001"), max_value=200, places=4)
fraction_st = st.decimals(min_value=Decimal("0.05"), max_value=1, places=2)
ratio_st = st.decimals(min_value=Decimal("0.3"), max_value=3, places=3)
price_st = st.decimals(min_value=1, max_value=200, places=2)

op_st = st.one_of(
    st.tuples(st.just("contribution"), st.sampled_from(CASH_ACCOUNTS), days_st, money_st),
    st.tuples(st.just("withdrawal"), st.sampled_from(CASH_ACCOUNTS), days_st, money_st),
    st.tuples(
        st.just("buy"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        units_st,
        small_money_st,
    ),
    st.tuples(
        st.just("sell"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        fraction_st,
        small_money_st,
    ),
    st.tuples(
        st.just("switch"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        st.integers(0, MAX_LAG),
        fraction_st,
        ratio_st,
    ),
    st.tuples(
        st.just("cash_transfer"),
        st.sampled_from(CASH_ACCOUNTS),
        days_st,
        st.integers(0, MAX_LAG),
        money_st,
    ),
    st.tuples(
        st.just("dividend"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        money_st,
        small_money_st,
    ),
    st.tuples(
        st.just("interest"), st.sampled_from((1, 2, 3, 4)), days_st, money_st, small_money_st
    ),
    st.tuples(
        st.just("fee"),
        st.sampled_from((1, 2, 3, 4)),
        st.sampled_from((None, *INSTRUMENTS)),
        days_st,
        st.decimals(min_value=-20, max_value=20, places=2),
    ),
    st.tuples(
        st.just("fee_units"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        fraction_st,
        st.booleans(),
    ),
    st.tuples(
        st.just("adjust_units"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        units_st,
        st.booleans(),
    ),
    st.tuples(
        st.just("adjust_out"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        fraction_st,
    ),
    st.tuples(
        st.just("unpaired_in"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        units_st,
        st.booleans(),
    ),
    st.tuples(
        st.just("unpaired_out"),
        st.sampled_from(POSITION_ACCOUNTS),
        st.sampled_from(INSTRUMENTS),
        days_st,
        fraction_st,
    ),
    st.tuples(
        st.just("unpaired_cash"),
        st.sampled_from(CASH_ACCOUNTS),
        days_st,
        st.decimals(min_value=-500, max_value=500, places=2).filter(lambda x: x != 0),
    ),
)


def base_builder() -> LedgerBuilder:
    b = LedgerBuilder()
    b.account(1, institution=1, type="current", shares={1: Decimal(50), 2: Decimal(50)})
    b.account(
        2, institution=1, type="brokerage", cash=False, settlement=1, shares={1: Decimal(100)}
    )
    b.account(3, institution=2, type="fund_account", cash=False, shares={1: Decimal(100)})
    b.account(4, institution=2, type="savings", shares={1: Decimal(30), 2: Decimal(70)})
    b.instrument(1)
    b.instrument(2)
    b.instrument(3, asset_class="fixed_income")
    return b


@dataclass
class _Spec:
    """A movement whose units may depend on the simulated holding (`fraction`)."""

    row: MovementRow
    fraction: Decimal | None = None
    in_of: int | None = None  # for a paired transfer_in: id of its transfer_out
    ratio: Decimal | None = None


def _q8_down(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)


def _resolve(specs: list[_Spec]) -> list[MovementRow]:
    """Fix the units of fraction-based movements by simulating holdings in SPEC 4.3 order."""
    order = sorted(specs, key=lambda s: movement_order_key(s.row))
    held: dict[tuple[int, int | None], Decimal] = defaultdict(Decimal)
    resolved: dict[int, MovementRow] = {}
    dropped: set[int] = set()
    waiting: dict[int, _Spec] = {}

    def process(s: _Spec) -> None:
        row = s.row
        key = (row.account_id, row.instrument_id)
        if s.in_of is not None:
            out = resolved.get(s.in_of)
            if out is None:
                dropped.add(row.id)
                return
            assert out.units is not None
            assert s.ratio is not None
            units = _q8_down(-out.units * s.ratio)
            if units <= 0:
                units = Decimal("0.00000001")
            row = replace(row, units=units)
        elif s.fraction is not None:
            units = _q8_down(held[key] * s.fraction)
            if units <= 0:
                dropped.add(row.id)
                return
            row = replace(row, units=-units)
            if row.type == T.SELL:
                row = replace(row, amount=(units * Decimal(10)).quantize(Decimal("0.01")))
        if row.units is not None:
            held[key] += row.units
        resolved[row.id] = row
        if row.id in waiting:
            process(waiting.pop(row.id))

    for s in order:
        if s.in_of is not None and s.in_of not in resolved:
            if s.in_of in dropped:
                dropped.add(s.row.id)
            else:
                waiting[s.in_of] = s
            continue
        process(s)
    rows = []
    for s in specs:
        row = resolved.get(s.row.id)
        if row is None:
            continue
        peer = row.transfer_peer_id
        if peer is not None and (peer in dropped or peer not in resolved):
            row = replace(row, transfer_peer_id=None)
        rows.append(row)
    return rows


def _row(
    mid: int, account: int, kind: T, offset: int, amount: Decimal = Decimal(0), **kw: Any
) -> MovementRow:
    fields: dict[str, Any] = {
        "instrument_id": None,
        "units": None,
        "price": None,
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "transfer_peer_id": None,
    }
    fields.update(kw)
    return MovementRow(
        id=mid,
        account_id=account,
        type=kind,
        trade_date=DAY0 + timedelta(days=offset),
        seq=0,
        amount=amount,
        currency="EUR",
        **fields,
    )


def build_specs(ops: list[tuple[Any, ...]]) -> list[_Spec]:
    specs: list[_Spec] = []
    mid = 0

    def new_id() -> int:
        nonlocal mid
        mid += 1
        return mid

    for op in ops:
        kind = op[0]
        if kind == "contribution":
            _, acc, day, amount = op
            specs.append(_Spec(_row(new_id(), acc, T.CONTRIBUTION, day, amount)))
        elif kind == "withdrawal":
            _, acc, day, amount = op
            specs.append(_Spec(_row(new_id(), acc, T.WITHDRAWAL, day, -amount)))
        elif kind == "buy":
            _, acc, ins, day, units, fee = op
            amount = -((units * Decimal(10)).quantize(Decimal("0.01")) + fee)
            specs.append(
                _Spec(
                    _row(
                        new_id(),
                        acc,
                        T.BUY,
                        day,
                        amount,
                        instrument_id=ins,
                        units=units,
                        fee=fee or None,
                    )
                )
            )
        elif kind == "sell":
            _, acc, ins, day, fraction, fee = op
            specs.append(
                _Spec(
                    _row(
                        new_id(),
                        acc,
                        T.SELL,
                        day,
                        Decimal(0),
                        instrument_id=ins,
                        units=Decimal(-1),
                        fee=fee or None,
                    ),
                    fraction=fraction,
                )
            )
        elif kind == "switch":
            _, acc_from, ins_from, acc_to, ins_to, day, lag, fraction, ratio = op
            if (acc_from, ins_from) == (acc_to, ins_to):
                continue
            out_id, in_id = new_id(), new_id()
            specs.append(
                _Spec(
                    _row(
                        out_id,
                        acc_from,
                        T.TRANSFER_OUT,
                        day,
                        instrument_id=ins_from,
                        units=Decimal(-1),
                        transfer_peer_id=in_id,
                    ),
                    fraction=fraction,
                )
            )
            specs.append(
                _Spec(
                    _row(
                        in_id,
                        acc_to,
                        T.TRANSFER_IN,
                        day + lag,
                        instrument_id=ins_to,
                        units=Decimal(1),
                        transfer_peer_id=out_id,
                    ),
                    in_of=out_id,
                    ratio=ratio,
                )
            )
        elif kind == "cash_transfer":
            _, acc_from, day, lag, amount = op
            acc_to = 4 if acc_from == 1 else 1
            out_id, in_id = new_id(), new_id()
            specs.append(
                _Spec(_row(out_id, acc_from, T.TRANSFER_OUT, day, -amount, transfer_peer_id=in_id))
            )
            specs.append(
                _Spec(
                    _row(in_id, acc_to, T.TRANSFER_IN, day + lag, amount, transfer_peer_id=out_id)
                )
            )
        elif kind == "dividend":
            _, acc, ins, day, amount, tax = op
            specs.append(
                _Spec(
                    _row(new_id(), acc, T.DIVIDEND, day, amount, instrument_id=ins, tax=tax or None)
                )
            )
        elif kind == "interest":
            _, acc, day, amount, fee = op
            specs.append(_Spec(_row(new_id(), acc, T.INTEREST, day, amount, fee=fee or None)))
        elif kind == "fee":
            _, acc, ins, day, amount = op
            if amount != 0:
                specs.append(_Spec(_row(new_id(), acc, T.FEE, day, amount, instrument_id=ins)))
        elif kind == "fee_units":
            _, acc, ins, day, fraction, is_tax = op
            specs.append(
                _Spec(
                    _row(
                        new_id(),
                        acc,
                        T.TAX if is_tax else T.FEE,
                        day,
                        instrument_id=ins,
                        units=Decimal(-1),
                    ),
                    fraction=fraction,
                )
            )
        elif kind == "adjust_units":
            _, acc, ins, day, units, with_cost = op
            specs.append(
                _Spec(
                    _row(
                        new_id(),
                        acc,
                        T.ADJUSTMENT,
                        day,
                        instrument_id=ins,
                        units=units,
                        cost_override=units * 9 if with_cost else None,
                    )
                )
            )
        elif kind == "adjust_out":
            _, acc, ins, day, fraction = op
            specs.append(
                _Spec(
                    _row(new_id(), acc, T.ADJUSTMENT, day, instrument_id=ins, units=Decimal(-1)),
                    fraction=fraction,
                )
            )
        elif kind == "unpaired_in":
            _, acc, ins, day, units, with_cost = op
            specs.append(
                _Spec(
                    _row(
                        new_id(),
                        acc,
                        T.TRANSFER_IN,
                        day,
                        instrument_id=ins,
                        units=units,
                        cost_override=units * 8 if with_cost else None,
                    )
                )
            )
        elif kind == "unpaired_out":
            _, acc, ins, day, fraction = op
            specs.append(
                _Spec(
                    _row(new_id(), acc, T.TRANSFER_OUT, day, instrument_id=ins, units=Decimal(-1)),
                    fraction=fraction,
                )
            )
        else:  # unpaired_cash
            _, acc, day, amount = op
            kind_t = T.TRANSFER_IN if amount > 0 else T.TRANSFER_OUT
            specs.append(_Spec(_row(new_id(), acc, kind_t, day, amount)))
    return specs


PAIRS = tuple((a, i) for a in POSITION_ACCOUNTS for i in INSTRUMENTS)
opening_units_st = st.decimals(min_value=1, max_value=200, places=4)


def _distinct_pairs(
    pairs: tuple[tuple[int, int], ...],
) -> st.SearchStrategy[tuple[tuple[int, int], tuple[int, int]]]:
    return st.sampled_from(pairs).flatmap(
        lambda src: st.tuples(st.just(src), st.sampled_from([p for p in pairs if p != src]))
    )


def _switch_st(
    pairs: tuple[tuple[int, int], ...], lag: st.SearchStrategy[int]
) -> st.SearchStrategy[tuple[Any, ...]]:
    return st.tuples(_distinct_pairs(pairs), days_st, lag, fraction_st, ratio_st).map(
        lambda t: ("switch", t[0][0][0], t[0][0][1], t[0][1][0], t[0][1][1], *t[1:])
    )


def _opening(draw: st.DrawFn, pairs: tuple[tuple[int, int], ...]) -> list[tuple[Any, ...]]:
    ops: list[tuple[Any, ...]] = [
        ("contribution", 1, 0, Decimal(100000)),
        ("contribution", 4, 0, Decimal(20000)),
    ]
    for account, instrument in pairs:
        ops.append(("buy", account, instrument, 0, draw(opening_units_st), draw(small_money_st)))
    return ops


def _prices(draw: st.DrawFn, b: LedgerBuilder, allow_gaps: bool) -> None:
    item = st.one_of(st.none(), price_st) if allow_gaps else price_st
    for instrument in INSTRUMENTS:
        series = draw(st.lists(item, min_size=N_DAYS + MAX_LAG + 1, max_size=N_DAYS + MAX_LAG + 1))
        for k, price in enumerate(series):
            if price is not None:
                b.price(instrument, DAY0 + timedelta(days=k), price)


_pos_st = st.sampled_from(PAIRS)
mandatory_st = st.tuples(
    _switch_st(PAIRS, st.just(0)),
    _switch_st(PAIRS, st.integers(1, MAX_LAG)),
    st.tuples(_pos_st, days_st, fraction_st, small_money_st).map(
        lambda t: ("sell", t[0][0], t[0][1], *t[1:])
    ),
    st.one_of(
        st.tuples(_pos_st, days_st, fraction_st, st.booleans()).map(
            lambda t: ("fee_units", t[0][0], t[0][1], *t[1:])
        ),
        st.tuples(_pos_st, days_st, fraction_st).map(
            lambda t: ("adjust_out", t[0][0], t[0][1], *t[1:])
        ),
    ),
    st.one_of(
        st.tuples(_pos_st, days_st, units_st, st.booleans()).map(
            lambda t: ("unpaired_in", t[0][0], t[0][1], *t[1:])
        ),
        st.tuples(_pos_st, days_st, fraction_st).map(
            lambda t: ("unpaired_out", t[0][0], t[0][1], *t[1:])
        ),
        st.tuples(
            st.sampled_from(CASH_ACCOUNTS),
            days_st,
            st.decimals(min_value=-500, max_value=500, places=2).filter(lambda x: x != 0),
        ).map(lambda t: ("unpaired_cash", *t)),
    ),
)


@st.composite
def ledgers(draw: st.DrawFn, max_ops: int = 8) -> Ledger:
    b = base_builder()
    _prices(draw, b, allow_gaps=True)
    ops = [
        *_opening(draw, PAIRS),
        *draw(mandatory_st),
        *draw(st.lists(op_st, min_size=0, max_size=max_ops)),
    ]
    return b.build(_resolve(build_specs(ops)))


# Household ledgers without external flows after day 0: accounts 1, 2 (settled in 1) and 4.
_HH_PAIRS = tuple((a, i) for a in (1, 2) for i in INSTRUMENTS)
_HH_POS = st.sampled_from((1, 2))
_HH_ANY = st.sampled_from((1, 2, 4))
_INS = st.sampled_from(INSTRUMENTS)
no_flow_op_st = st.one_of(
    st.tuples(st.just("buy"), _HH_POS, _INS, days_st, units_st, small_money_st),
    st.tuples(st.just("sell"), _HH_POS, _INS, days_st, fraction_st, small_money_st),
    _switch_st(_HH_PAIRS, st.integers(0, MAX_LAG)),
    st.tuples(
        st.just("cash_transfer"),
        st.sampled_from(CASH_ACCOUNTS),
        days_st,
        st.integers(0, MAX_LAG),
        money_st,
    ),
    st.tuples(st.just("dividend"), _HH_POS, _INS, days_st, money_st, small_money_st),
    st.tuples(st.just("interest"), _HH_ANY, days_st, money_st, small_money_st),
    st.tuples(
        st.just("fee"),
        _HH_ANY,
        st.sampled_from((None, *INSTRUMENTS)),
        days_st,
        st.decimals(min_value=-20, max_value=20, places=2),
    ),
    st.tuples(st.just("fee_units"), _HH_POS, _INS, days_st, fraction_st, st.booleans()),
)


@st.composite
def no_flow_ledgers(draw: st.DrawFn) -> Ledger:
    """Household ledgers whose only external flows are the day-0 contributions."""
    b = base_builder()
    _prices(draw, b, allow_gaps=False)
    ops = [
        *_opening(draw, _HH_PAIRS),
        draw(_switch_st(_HH_PAIRS, st.integers(0, MAX_LAG))),
        *draw(st.lists(no_flow_op_st, min_size=0, max_size=10)),
    ]
    return b.build(_resolve(build_specs(ops)))
