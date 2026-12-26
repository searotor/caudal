"""Properties of the transfer groups (SPEC 6.8.6, criterion T3; hypothesis, 1 000 cases each).

Invented ledgers: a fund account without cash, source lots bought on random dates, one
transfer_out split into 1-12 transfer_ins (into different funds or the same one, which may
already hold older or newer lots), or 2-12 transfer_outs merged into one transfer_in, with
random units and weights. Checked, exactly (no tolerance):

- Σ cost received = Σ cost consumed by the outs; and by acquisition date;
- Σ units of the lots of each transfer_in = its units;
- no realized gain; the queue of every position is ordered by acquisition date;
- the legs of the group never cross the household boundary (f = 0, SPEC 6.8.7).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator, Fragment
from app.core.calc.model import Ledger
from app.core.calc.transfers import (
    GROUP_MAX_LEGS,
    TransferGroup,
    merge_many_to_one,
    split_one_to_many,
)
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
D = Decimal
ACC = 1
OUT_DAY = date(2025, 3, 3)
DEST_FUNDS = (2, 3, 4)

units_st = st.decimals(min_value=D("0.0001"), max_value=500, places=4)
cost_st = st.decimals(min_value=D("0.01"), max_value=5000, places=2)
weight_st = st.decimals(min_value=D("0.01"), max_value=10000, places=2)
lot_day_st = st.integers(0, 5 * 365)  # days after 2020-01-01
fraction_st = st.decimals(min_value=D("0.01"), max_value=1, places=2)


def _day(k: int) -> date:
    return date(2020, 1, 1) + timedelta(days=k)


@dataclass(frozen=True)
class Case:
    ledger: Ledger
    group: TransferGroup


def _buy_lots(b: LedgerBuilder, fund: int, lots: list[tuple[int, Decimal, Decimal]]) -> Decimal:
    """Buy the lots in date order; returns the units held."""
    held = D(0)
    for k, units, cost in sorted(lots):
        b.move(ACC, T.BUY, _day(k), -cost, instrument=fund, units=units)
        held += units
    return held


def _out_units(held: Decimal, fraction: Decimal) -> Decimal:
    return max(D("0.0001"), (held * fraction).quantize(D("0.0001"), rounding=ROUND_DOWN))


lots_st = st.lists(st.tuples(lot_day_st, units_st, cost_st), min_size=1, max_size=5)
dest_lot_st = st.none() | st.tuples(
    st.integers(0, (OUT_DAY - date(2020, 1, 1)).days), units_st, cost_st
)


@st.composite
def one_to_many_cases(draw: st.DrawFn) -> Case:
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    for fund in (1, *DEST_FUNDS):
        b.instrument(fund)
    held = _buy_lots(b, 1, draw(lots_st))
    for fund in DEST_FUNDS:  # a destination may already hold an older or a newer lot
        pre = draw(dest_lot_st)
        if pre is not None:
            _buy_lots(b, fund, [pre])
    out = b.move(
        ACC, T.TRANSFER_OUT, OUT_DAY, instrument=1, units=-_out_units(held, draw(fraction_st))
    )
    n = draw(st.integers(1, GROUP_MAX_LEGS))
    many: list[tuple[int, Decimal]] = []
    for _ in range(n):
        lag = draw(st.integers(0, 10))
        fund = draw(st.sampled_from(DEST_FUNDS))
        mid = b.move(
            ACC,
            T.TRANSFER_IN,
            OUT_DAY + timedelta(days=lag),
            instrument=fund,
            units=draw(units_st),
            seq=draw(st.integers(0, 3)),
        )
        many.append((mid, draw(weight_st)))
    group = TransferGroup(1, "one_to_many", out, tuple(many))
    return Case(replace(b.build(), transfer_groups=[group]), group)


@st.composite
def many_to_one_cases(draw: st.DrawFn) -> Case:
    n = draw(st.integers(2, GROUP_MAX_LEGS))
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(2)
    sources = [100 + k for k in range(n)]
    for fund in sources:
        b.instrument(fund)
    pre = draw(dest_lot_st)
    if pre is not None:
        _buy_lots(b, 2, [pre])
    many: list[tuple[int, Decimal]] = []
    lags = [draw(st.integers(0, 6)) for _ in sources]
    for fund, lag in zip(sources, lags, strict=True):
        held = _buy_lots(b, fund, draw(lots_st))
        units = _out_units(held, draw(fraction_st))
        mid = b.move(
            ACC, T.TRANSFER_OUT, OUT_DAY + timedelta(days=lag), instrument=fund, units=-units
        )
        many.append((mid, draw(weight_st)))
    inn = b.move(
        ACC,
        T.TRANSFER_IN,
        OUT_DAY + timedelta(days=max(lags) + draw(st.integers(0, 4))),
        instrument=2,
        units=draw(units_st),
    )
    group = TransferGroup(1, "many_to_one", inn, tuple(many))
    return Case(replace(b.build(), transfer_groups=[group]), group)


def _check(case: Case) -> None:
    calc = Calculator(case.ledger)
    assert calc.warnings == []
    assert calc.errors == []
    ids = {case.group.single_id, *(mid for mid, _ in case.group.many)}
    events = [e for e in calc.lot_events if e.movement_id in ids]
    assert all(e.category == "transfer" for e in events)
    created = [e for e in events if e.kind == "create"]
    consumed = [e for e in events if e.kind == "consume"]
    # Σ cost received = Σ cost consumed, exactly, and also date by date.
    assert sum(e.cost_base for e in created) == sum(e.cost_base for e in consumed)
    by_date: dict[date, Decimal] = defaultdict(Decimal)
    for e in created:
        by_date[e.acquired_on] += e.cost_base
    for e in consumed:
        by_date[e.acquired_on] -= e.cost_base
    assert all(v == 0 for v in by_date.values())
    # Units of each transfer_in = Σ units of its lots; dates are those of the fragments.
    movements = {m.id: m for m in case.ledger.movements}
    units_in: dict[int, Decimal] = defaultdict(Decimal)
    for e in created:
        units_in[e.movement_id] += e.units
    for mid, total in units_in.items():
        assert total == movements[mid].units
    assert {e.acquired_on for e in created} <= {e.acquired_on for e in consumed}
    # No realized gain; every FIFO queue ordered by acquisition date.
    end = OUT_DAY + timedelta(days=40)
    assert calc.realized(HOUSEHOLD, date(2019, 1, 1), end) == []
    for account_id, instrument_id in {(m.account_id, m.instrument_id) for m in movements.values()}:
        lots = calc.lots(account_id, instrument_id or 0, end)
        assert [lot.acquired_on for lot in lots] == sorted(lot.acquired_on for lot in lots)
    # The group's legs stay inside the household: no external flow.
    d = OUT_DAY
    while d <= end:
        for leg in calc.legs_on(d):
            if leg.movement_id in ids:
                assert leg.src is not None
                assert leg.dst is not None
        d += timedelta(days=1)


@PROPERTY
@given(one_to_many_cases())
def test_one_to_many_conserves_cost_units_and_dates(case: Case) -> None:
    _check(case)


@PROPERTY
@given(many_to_one_cases())
def test_many_to_one_conserves_cost_units_and_dates(case: Case) -> None:
    _check(case)


# ------------------------------------------------------------------ pure functions

fragment_st = st.builds(
    Fragment,
    units=st.decimals(min_value=0, max_value=500, places=8),
    cost_base=st.decimals(min_value=0, max_value=5000, places=4),
    acquired_on=st.dates(date(2015, 1, 1), date(2025, 1, 1)),
)
fragments_st = st.lists(fragment_st, min_size=1, max_size=8).filter(
    lambda fs: sum(f.units for f in fs) > 0
)
ins_st = st.lists(
    st.tuples(st.decimals(min_value=D("0.00000001"), max_value=10**6, places=8), weight_st),
    min_size=1,
    max_size=GROUP_MAX_LEGS,
)


@PROPERTY
@given(fragments_st, ins_st)
def test_split_one_to_many_is_exact(
    fragments: list[Fragment], ins: list[tuple[Decimal, Decimal]]
) -> None:
    units_out = sum((f.units for f in fragments), D(0))
    got = split_one_to_many(fragments, ins, units_out)
    assert len(got) == len(ins)
    for (u_i, _), lots in zip(ins, got, strict=True):
        assert sum(u for u, _, _ in lots) == u_i
        assert [on for _, _, on in lots] == [f.acquired_on for f in fragments]
    for j, f in enumerate(fragments):
        assert sum(lots[j][1] for lots in got) == f.cost_base
        assert all(lots[j][1].as_tuple().exponent >= -4 for lots in got)  # type: ignore[operator]


@PROPERTY
@given(
    st.lists(st.tuples(fragments_st, weight_st), min_size=2, max_size=GROUP_MAX_LEGS),
    st.decimals(min_value=D("0.00000001"), max_value=10**6, places=8),
)
def test_merge_many_to_one_is_exact(
    outs: list[tuple[list[Fragment], Decimal]], units_in: Decimal
) -> None:
    args = [(sum((f.units for f in fs), D(0)), w, fs) for fs, w in outs]
    got = merge_many_to_one(args, units_in)
    assert sum(u for u, _, _ in got) == units_in
    assert [on for _, _, on in got] == sorted(on for _, _, on in got)
    cost_by_date: dict[date, Decimal] = defaultdict(Decimal)
    for fs, _ in outs:
        for f in fs:
            cost_by_date[f.acquired_on] += f.cost_base
    for _, c, on in got:
        cost_by_date[on] -= c
    assert all(v == 0 for v in cost_by_date.values())
