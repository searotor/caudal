"""Criterion 4.c: nothing negative, all adds up to the amount, whole units, and rebalancing the
result of a rebalancing proposes nothing."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.allocation import (
    AllocPosition,
    AllocRules,
    FeeRule,
    PositionPart,
    RebalancePlan,
    buy_plan,
    order_fee,
    rebalance_plan,
)
from app.core.calc.numeric import q

D = Decimal
ZERO = D(0)
HOLDERS = {1: ((1, D(100)),), 2: ((1, D(50)), (2, D(50))), 3: ((1, D(100)),)}  # by account

# As they come: units x price x rate, with many decimals
value_st = st.one_of(
    st.just(ZERO),
    st.decimals(min_value=0, max_value=50_000, places=2),
    st.decimals(min_value=0, max_value=50_000, places=9),
)
fee_st = st.builds(
    FeeRule,
    st.decimals(min_value=0, max_value=20, places=2),
    st.decimals(min_value=0, max_value=2, places=2),
    st.decimals(min_value=0, max_value=20, places=2),
)
rules_st = st.builds(
    AllocRules,
    st.decimals(min_value=0, max_value=10, places=1),
    st.decimals(min_value=0, max_value=1, places=2),
    st.decimals(min_value=0, max_value=5, places=1),
)


@st.composite
def portfolios(draw: st.DrawFn) -> list[AllocPosition]:
    n = draw(st.integers(1, 7))
    cuts = sorted(draw(st.lists(st.integers(0, 10_000), min_size=n - 1, max_size=n - 1)))
    targets = [D(b - a) / 100 for a, b in zip([0, *cuts], [*cuts, 10_000], strict=True)]
    out: list[AllocPosition] = []
    for i, target in enumerate(targets, 1):
        fund = draw(st.booleans())
        accounts = draw(st.lists(st.sampled_from((1, 2, 3)), max_size=3, unique=True))
        buys = draw(st.sampled_from((None, 1, 2, 3)))
        out.append(
            AllocPosition(
                i,
                fund,
                target,
                [PositionPart(a, draw(value_st), HOLDERS[a]) for a in accounts],
                price=draw(st.decimals(min_value=D("0.01"), max_value=500, places=6)),
                fractional=draw(st.booleans()),
                min_buy=draw(st.sampled_from((ZERO, ZERO, D(150)))),
                fee=FeeRule() if fund else draw(fee_st),
                switchable=fund and draw(st.integers(0, 4)) > 0,
                buy_account_id=buys,
                buy_holders=HOLDERS[buys] if buys else (),
            )
        )
    return out


@settings(max_examples=400)
@given(portfolios(), st.decimals(min_value=0, max_value=20_000, places=2), rules_st)
def test_buying(positions: list[AllocPosition], cash: Decimal, rules: AllocRules) -> None:
    plan = buy_plan(positions, cash, rules)
    assert sum((x.amount + x.fee for x in plan.lines), ZERO) + plan.cash_left == cash
    assert plan.cash_left >= 0
    assert plan.fees == sum((x.fee for x in plan.lines), ZERO)
    funds_bought = False
    for p, x in zip(positions, plan.lines, strict=True):
        assert x.instrument_id == p.instrument_id
        assert x.amount >= 0
        assert x.amount == q(x.amount, 2)
        assert (x.amount == 0) == (x.not_bought is not None)
        assert x.amount == 0 or x.amount >= p.min_buy
        if x.amount == 0:
            assert x.fee == 0
            continue
        assert p.target_pct > 0
        if p.fund:
            funds_bought = True
            assert (x.units, x.fee) == (None, 0)
            continue
        assert x.units is not None
        assert x.price is not None
        assert abs(x.fee - order_fee(p.fee, x.units * x.price)) <= D("0.02")
        if not p.fractional:
            assert x.units == x.units.to_integral_value()
            assert x.amount == q(x.units * x.price, 2)
    if funds_bought:
        assert plan.cash_left == 0


def done(positions: list[AllocPosition], plan: RebalancePlan) -> list[AllocPosition]:
    """The portfolio after the switches, each one from its account to its account."""
    values = {(p.instrument_id, x.account_id): x.value for p in positions for x in p.parts}
    for s in plan.switches:
        values[(s.from_instrument_id, s.from_account_id)] -= s.amount
        key = (s.to_instrument_id, s.to_account_id)
        values[key] = values.get(key, ZERO) + s.amount
    return [
        replace(
            p,
            parts=[
                PositionPart(a, v, HOLDERS[a])
                for (i, a), v in values.items()
                if i == p.instrument_id
            ],
        )
        for p in positions
    ]


@settings(max_examples=400, deadline=None)
@given(portfolios(), rules_st)
def test_rebalancing(positions: list[AllocPosition], rules: AllocRules) -> None:
    plan = rebalance_plan(positions, rules)
    by_id = {p.instrument_id: p for p in positions}
    for s in plan.switches:
        assert s.amount > 0
        assert s.amount == q(s.amount, 2)
        source, target = by_id[s.from_instrument_id], by_id[s.to_instrument_id]
        assert source.switchable
        assert target.switchable
        assert source is not target
        assert HOLDERS[s.from_account_id] == HOLDERS[s.to_account_id]  # criterion 4.f
    after = done(positions, plan)
    assert all(x.value >= 0 for p in after for x in p.parts)
    assert [p.value for p in after] == [x.value for x in plan.after]
    assert sum((x.value for x in plan.after), ZERO) == sum((p.value for p in positions), ZERO)
    assert rebalance_plan(after, rules).switches == []
    # Never past the target: who gives does not end under it, who receives does not end over
    given_, got = (
        {s.from_instrument_id for s in plan.switches},
        {s.to_instrument_id for s in plan.switches},
    )
    assert not given_ & got


@settings(max_examples=150, deadline=None)
@given(portfolios(), rules_st)
def test_the_contribution_is_enough_and_a_cent_less_is_not(
    positions: list[AllocPosition], rules: AllocRules
) -> None:
    contribution = rebalance_plan(positions, rules).contribution
    if not contribution:
        return

    def inside(cash: Decimal) -> bool:
        lines = buy_plan(positions, cash, rules).lines
        bought = [
            replace(p, parts=[PositionPart(1, x.value_after, HOLDERS[1])])
            for p, x in zip(positions, lines, strict=True)
        ]
        return not any(x.outside for x in rebalance_plan(bought, rules).deviations)

    assert inside(contribution)
    assert not inside(contribution - D("0.01"))
