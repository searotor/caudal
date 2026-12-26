"""Property tests of SPEC 13 phase 1 criterion 3 (hypothesis, 1 000 examples each)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st

from app.core.calc import (
    Calculator,
    account_day_rows,
    flow_rows,
    points_from_cache,
    value_from_cache,
)
from app.core.calc.model import Ledger, MovementRow
from app.core.calc.numeric import q
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.strategies import (
    DAY0,
    END,
    INSTRUMENTS,
    N_DAYS,
    ledgers,
    no_flow_ledgers,
)

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
ACCOUNT_SCOPES = [
    HOUSEHOLD,
    *(Scope(ScopeKind.ACCOUNT, a) for a in (1, 2, 3, 4)),
    Scope(ScopeKind.HOLDER, 1),
    Scope(ScopeKind.HOLDER, 2),
    Scope(ScopeKind.INSTITUTION, 1),
    Scope(ScopeKind.INSTITUTION, 2),
]
LOT_TYPES = {T.BUY, T.SELL, T.TRANSFER_IN, T.TRANSFER_OUT, T.FEE, T.TAX, T.ADJUSTMENT}


@PROPERTY
@given(ledgers())
def test_lot_units_equal_position_units(ledger: Ledger) -> None:
    """Σ units of the live lots = Σ signed units of the position's movements, every day."""
    calc = Calculator(ledger)
    assert not calc.errors
    for day in (DAY0 + timedelta(days=k) for k in range(0, N_DAYS + 4, 3)):
        expected: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
        for m in ledger.movements:
            if m.type in LOT_TYPES and m.instrument_id and m.units and m.trade_date <= day:
                expected[(m.account_id, m.instrument_id)] += m.units
        for (account_id, instrument_id), units in expected.items():
            lots = calc.lots(account_id, instrument_id, day)
            assert sum((lot.units for lot in lots), Decimal(0)) == units
            assert calc.units(account_id, instrument_id, day) == units


@PROPERTY
@given(ledgers())
def test_paired_switch_conserves_total_cost(ledger: Ledger) -> None:
    calc = Calculator(ledger)
    by_movement: dict[tuple[int, str], Decimal] = defaultdict(Decimal)
    for e in calc.lot_events:
        if e.category == "transfer":
            by_movement[(e.movement_id, e.kind)] += e.cost_base
    for m in ledger.movements:
        if m.type == T.TRANSFER_OUT and m.instrument_id and m.transfer_peer_id is not None:
            assert by_movement[(m.id, "consume")] == by_movement[(m.transfer_peer_id, "create")]


@PROPERTY
@given(ledgers())
def test_cost_identity(ledger: Ledger) -> None:
    """contributed = realized + withdrawn + live (SPEC 5.4)."""
    calc = Calculator(ledger)
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for e in calc.lot_events:
        if e.category != "transfer":
            totals[e.category] += e.cost_base
    live = sum(
        (
            lot.cost_base
            for a in calc.account_ids()
            for i in calc.position_instruments(a)
            for lot in calc.lots(a, i, END)
        ),
        Decimal(0),
    )
    assert totals["contributed"] == totals["realized"] + totals["withdrawn"] + live


@PROPERTY
@given(no_flow_ledgers(), st.integers(1, N_DAYS))
def test_twr_without_flows_is_value_ratio(ledger: Ledger, length: int) -> None:
    calc = Calculator(ledger)
    start, end = DAY0 + timedelta(days=1), DAY0 + timedelta(days=length)
    s = calc.summary(HOUSEHOLD, start, end)
    assert s.net_flows == 0
    assert s.value_start > 0
    expected = s.value_end / s.value_start - 1
    assert abs(s.twr - expected) < Decimal("1e-25")


def _flows(calc: Calculator, scope: Scope) -> list[tuple[Decimal, Decimal]]:
    return [(p.inflow, p.outflow) for p in calc.daily(scope, DAY0, END)]


@PROPERTY
@given(
    ledgers(),
    st.integers(0, N_DAYS - 1),
    st.integers(0, 3),
    st.decimals(min_value=1, max_value=1000, places=2),
    st.sampled_from(INSTRUMENTS),
    st.sampled_from(INSTRUMENTS),
)
def test_transfer_between_scope_accounts_keeps_flows(
    ledger: Ledger, day: int, lag: int, amount: Decimal, ins_from: int, ins_to: int
) -> None:
    """A paired cash transfer 1 -> 4 (both in the household) and a paired switch 2 -> 3 (both
    100 % of holder 1) after every other movement change neither I_d nor O_d."""
    calc = Calculator(ledger)
    base_household = _flows(calc, HOUSEHOLD)
    holder = Scope(ScopeKind.HOLDER, 1)
    base_holder = _flows(calc, holder)
    next_id = max((m.id for m in ledger.movements), default=0) + 1
    out_day = DAY0 + timedelta(days=day)
    extra = [
        _move(next_id, 1, T.TRANSFER_OUT, out_day, -amount, peer=next_id + 1),
        _move(next_id + 1, 4, T.TRANSFER_IN, out_day + timedelta(days=lag), amount, peer=next_id),
    ]
    # Take the first instrument (rotating from the drawn one) still held in account 2.
    rotation = [i for i in INSTRUMENTS if i >= ins_from] + [i for i in INSTRUMENTS if i < ins_from]
    held, ins_from = next(
        ((h, i) for i in rotation if (h := calc.units(2, i, END)) > 0), (Decimal(0), ins_from)
    )
    switch = []
    if held > 0:
        switch = [
            _move(
                next_id + 2,
                2,
                T.TRANSFER_OUT,
                END,
                Decimal(0),
                instrument=ins_from,
                units=-held,
                peer=next_id + 3,
            ),
            _move(
                next_id + 3,
                3,
                T.TRANSFER_IN,
                END,
                Decimal(0),
                instrument=ins_to,
                units=held * 2,
                peer=next_id + 2,
            ),
        ]
    changed = Calculator(replace(ledger, movements=[*ledger.movements, *extra, *switch]))
    assert not changed.errors
    assert _flows(changed, HOUSEHOLD) == base_household
    if switch:
        # Holder 1 owns 50 % of account 1 and 30 % of account 4: only the switch is internal.
        only_switch = Calculator(replace(ledger, movements=[*ledger.movements, *switch]))
        assert _flows(only_switch, holder) == base_holder


def _move(
    mid: int,
    account: int,
    kind: T,
    on: Any,
    amount: Decimal,
    *,
    peer: int,
    instrument: int | None = None,
    units: Decimal | None = None,
) -> MovementRow:
    return MovementRow(
        id=mid,
        account_id=account,
        instrument_id=instrument,
        type=kind,
        trade_date=on,
        seq=0,
        units=units,
        price=None,
        amount=amount,
        currency="EUR",
        amount_base=None,
        fee=None,
        tax=None,
        cost_override=None,
        cash_account_id=None,
        transfer_peer_id=peer,
    )


@PROPERTY
@given(ledgers())
def test_cache_equals_on_the_fly(ledger: Ledger) -> None:
    """Values, costs, flags and flows rebuilt from daily_account_value / daily_flow rows match
    the on-the-fly computation from the legs, for every account-based scope and day."""
    calc = Calculator(ledger)
    values = account_day_rows(calc, DAY0, END)
    flows = flow_rows(calc, DAY0, END)
    assert all(f.value_base > 0 and f.from_account_id != f.to_account_id for f in flows)
    for scope in ACCOUNT_SCOPES:
        cached = points_from_cache(ledger.accounts, scope, values, flows, DAY0, END)
        direct = calc.daily(scope, DAY0, END)
        assert [(p.on, p.flags) for p in cached] == [(p.on, p.flags) for p in direct]
        for c, x in zip(cached, direct, strict=True):
            for name in ("value", "inflow", "outflow", "cost"):
                assert _close(getattr(c, name), getattr(x, name)), (scope, c.on, name)
        assert _close(value_from_cache(ledger.accounts, scope, values, END), calc.value(scope, END))
    # As persisted (money scale 4): each row is off by at most 0.00005.
    stored_values = [
        replace(r, value_base=q(r.value_base, 4), cost_base=q(r.cost_base, 4)) for r in values
    ]
    stored_flows = [replace(f, value_base=q(f.value_base, 4)) for f in flows]
    stored = points_from_cache(ledger.accounts, HOUSEHOLD, stored_values, stored_flows, DAY0, END)
    for c, x in zip(stored, calc.daily(HOUSEHOLD, DAY0, END), strict=True):
        assert abs(c.value - x.value) <= Decimal("0.0002")  # 4 accounts
        assert abs(c.inflow + c.outflow - x.inflow - x.outflow) <= Decimal("0.001")


# Both sides are computed with 34 significant digits but add the same terms in a different
# order (per account, then weighted, versus per pocket, weighted): with inexact divisions
# (implicit prices, holder shares) the last digit can differ. 1e-20 is 16 orders of magnitude
# below the 4-decimal scale of the cache columns.
TOLERANCE = Decimal("1e-20")


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= TOLERANCE


def _features(ledger: Ledger) -> set[str]:
    """Which property-relevant operations a generated ledger really contains."""
    calc = Calculator(ledger)
    by_id = {m.id: m for m in ledger.movements}
    found: set[str] = set()
    for m in ledger.movements:
        peer = by_id.get(m.transfer_peer_id) if m.transfer_peer_id is not None else None
        if m.type == T.TRANSFER_OUT and peer is not None:
            found.add("paired_transfer")
            if m.instrument_id is not None:
                found.add("paired_switch")
                found.add(
                    "same_day_switch" if peer.trade_date == m.trade_date else "cross_day_switch"
                )
            if m.account_id != peer.account_id:
                found.add("inter_account_transfer")
        if m.type in (T.TRANSFER_IN, T.TRANSFER_OUT) and m.transfer_peer_id is None:
            found.add("unpaired_transfer")
        if m.account_id == 2 and m.instrument_id is not None:
            found.add("settlement_pocket")
        if m.account_id == 3 and m.amount != 0:
            found.add("exterior_pocket")
        in_units = m.type in (T.FEE, T.TAX) and bool(m.units)
        if in_units or (m.type == T.ADJUSTMENT and m.units is not None and m.units < 0):
            found.add("units_out_without_sale")
    categories = {e.category for e in calc.lot_events if e.kind == "consume" and e.cost_base}
    found |= {f"{c}_cost" for c in categories}
    if any(h.units for h in calc.holdings(HOUSEHOLD, DAY0)):
        found.add("positions")
    if any(calc.units(2, i, END) > 0 for i in INSTRUMENTS):
        found.add("switch_2_to_3_possible")  # the I_d / O_d property adds that switch
    return found


SAMPLES = 200


def _sample_rates(strategy: st.SearchStrategy[Ledger]) -> dict[str, float]:
    counts: dict[str, int] = defaultdict(int)
    seen = [0]

    @settings(
        max_examples=SAMPLES,
        deadline=None,
        database=None,
        derandomize=True,  # a fixed sample: the rate guard must not flake
        phases=[Phase.generate],
        suppress_health_check=[HealthCheck.too_slow],
    )
    @given(strategy)
    def sample(ledger: Ledger) -> None:
        seen[0] += 1
        for feature in _features(ledger):
            counts[feature] += 1

    sample()
    return {k: v / seen[0] for k, v in counts.items()}


def test_strategies_exercise_the_properties() -> None:
    """Guard against vacuous properties: in at least half of the generated ledgers, each
    property finds the operation it is about."""
    rates = _sample_rates(ledgers())
    for feature in (
        "paired_switch",  # cost conservation of switches
        "same_day_switch",
        "cross_day_switch",
        "realized_cost",  # cost identity
        "withdrawn_cost",
        "transfer_cost",
        "unpaired_transfer",
        "units_out_without_sale",
        "settlement_pocket",
        "exterior_pocket",
        "positions",
        "switch_2_to_3_possible",
    ):
        assert rates.get(feature, 0) >= 0.5, (feature, rates)
    no_flow = _sample_rates(no_flow_ledgers())
    for feature in ("positions", "paired_switch", "settlement_pocket"):
        assert no_flow.get(feature, 0) >= 0.5, (feature, no_flow)
