"""Buying and rebalancing (SPEC 16.4.4 and 16.4.5), with the cases worked out by hand.

Everything is invented. In the short tables: value today, target, and what each one lacks.
"""

from __future__ import annotations

import time
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from app.core.calc.allocation import (
    CENTS,
    AllocPosition,
    AllocRules,
    BuyPlan,
    FeeRule,
    PositionPart,
    Switch,
    buy_plan,
    order_fee,
    rebalance_plan,
)
from app.core.calc.numeric import q

D = Decimal
ANA = ((1, D(100)),)
BOTH = ((1, D(50)), (2, D(50)))
RULES = AllocRules()
A, B, C, E = 1, 2, 3, 4  # E is the fund D of the specification


def fund(i: int, target: str, value: str = "0", **kw: Any) -> AllocPosition:
    parts = kw.pop("parts", None)
    if parts is None:
        parts = [PositionPart(10, D(value), ANA)] if D(value) else []
    kw = {"price": D(10), "switchable": True, "buy_account_id": 10, "buy_holders": ANA} | kw
    return AllocPosition(i, True, D(target), parts, **kw)


def etf(i: int, target: str, value: str = "0", price: str | None = "62.50", **kw: Any) -> Any:
    parts = [PositionPart(20, D(value), ANA)] if D(value) else []
    kw = {"buy_account_id": 20, "buy_holders": ANA} | kw
    return AllocPosition(i, False, D(target), parts, None if price is None else D(price), **kw)


def amounts(plan: BuyPlan) -> dict[int, Decimal]:
    assert sum(x.amount + x.fee for x in plan.lines) + plan.cash_left == plan.cash
    return {x.instrument_id: x.amount for x in plan.lines}


def test_fee_is_the_larger_of_the_minimum_and_the_rest() -> None:
    # 2 + 0.1 % of 1,000 = 3; of 5,000 = 7. Never under 4, and nothing for no order.
    rule = FeeRule(D(2), D("0.1"), D(4))
    assert order_fee(rule, D(1000)) == 4
    assert order_fee(rule, D(5000)) == 7
    assert order_fee(rule, D(0)) == 0


def test_example_of_the_specification() -> None:
    """2,000 in a portfolio of 10,000: with all of it, 12,000, so A to 6,000 (800), B to 2,400
    (100), C to 2,400 (900) and D to 1,200 (200). C: (900 - 3) / 62.50 = 14.35, 14 units, 875.
    The funds share 2,000 - 878 = 1,122: (8,500 + 1,122) / 80 = 120.275 for each point: A
    6,013.75, B 2,405.50 and D 1,202.75."""
    plan = buy_plan(
        [
            fund(A, "50", "5200"),
            fund(B, "20", "2300"),
            etf(C, "20", "1500", fee=FeeRule(D(3))),
            fund(E, "10", "1000"),
        ],
        D(2000),
        RULES,
    )
    assert amounts(plan) == {A: D("813.75"), B: D("105.50"), C: D(875), E: D("202.75")}
    assert [x.value_after for x in plan.lines] == [
        D("6013.75"),
        D("2405.50"),
        D(2375),
        D("1202.75"),
    ]
    line = plan.lines[2]
    assert (line.units, line.fee, line.price, line.fee_is_large) == (14, 3, D("62.50"), False)
    assert (plan.fees, plan.cash_left) == (3, 0)
    assert plan.lines[0].pct_before == 52
    assert round(plan.lines[0].pct_after, 4) == D("50.1271")  # of 11,997


def test_empty_portfolio_gets_the_exact_shares() -> None:
    plan = buy_plan([fund(A, "60"), fund(B, "40")], D(1000), RULES)
    assert amounts(plan) == {A: 600, B: 400}
    assert [x.pct_before for x in plan.lines] == [0, 0]
    assert plan.cash_left == 0


def test_the_cent_left_goes_to_the_largest() -> None:
    # 100 at 33.33, 33.33 and 33.34 % is 33.33, 33.33 and 33.34; 0.05 at 50, 25 and 25 % is
    # 0.025, 0.0125 and 0.0125: a cent for each of the small ones and what is left, 0.03.
    thirds = [fund(A, "33.34"), fund(B, "33.33"), fund(C, "33.33")]
    assert amounts(buy_plan(thirds, D(100), RULES)) == {A: D("33.34"), B: D("33.33"), C: D("33.33")}
    small = buy_plan([fund(A, "50"), fund(B, "25"), fund(C, "25")], D("0.05"), RULES)
    assert amounts(small) == {A: D("0.03"), B: D("0.01"), C: D("0.01")}
    assert small.cash_left == 0


def test_only_etf_keeps_what_is_left_in_cash() -> None:
    """1,000 at 50 and 50 %: 500 each. At 62.50 with 3 of fee, (500 - 3) / 62.50 = 7.95: 7
    units, 437.50. At 120, 497 / 120 = 4.14: 4 units, 480. Left: 1,000 - 440.50 - 483."""
    fee = FeeRule(D(3))
    plan = buy_plan([etf(A, "50", fee=fee), etf(B, "50", price="120", fee=fee)], D(1000), RULES)
    assert amounts(plan) == {A: D("437.50"), B: D(480)}
    assert plan.cash_left == D("76.50")


def test_target_of_zero_buys_nothing() -> None:
    plan = buy_plan([fund(A, "100", "100"), fund(B, "0", "900")], D(50), RULES)
    assert amounts(plan) == {A: 50, B: 0}
    assert plan.lines[1].not_bought == "at_target"


def test_less_than_a_unit() -> None:
    # 100 at 50 and 50 %: the ETF gets 50, not enough for a unit of 62.50. The fund, all.
    plan = buy_plan([fund(A, "50"), etf(B, "50")], D(100), RULES)
    assert amounts(plan) == {A: 100, B: 0}
    assert plan.lines[1].not_bought == "under_a_unit"
    assert plan.lines[1].units is None


def test_the_fee_is_inside_what_it_gets() -> None:
    # 125 for two units of 62.50: without a fee they fit, with one of 0.01 only one does.
    assert amounts(buy_plan([etf(A, "100")], D(125), RULES)) == {A: 125}
    plan = buy_plan([etf(A, "100", fee=FeeRule(D("0.01")))], D(125), RULES)
    assert amounts(plan) == {A: D("62.50")}
    assert plan.cash_left == D("62.49")


def test_fee_in_percentage_and_minimum() -> None:
    """1,000 at 100 % with 1 + 0.5 % and at least 4. Units of 10: 99 cost 990 + 5.95 = 995.95;
    100 do not fit. With 300: 29 units, 290 + max(4, 2.45) = 294."""
    rule = FeeRule(D(1), D("0.5"), D(4))
    big = buy_plan([etf(A, "100", price="10", fee=rule)], D(1000), RULES)
    assert (big.lines[0].units, big.fees, big.cash_left) == (99, D("5.95"), D("4.05"))
    small = buy_plan([etf(A, "100", price="10", fee=rule)], D(300), RULES)
    assert (small.lines[0].units, small.fees, small.cash_left) == (29, 4, 6)


def test_large_fee_is_told() -> None:
    # 1 % of 500 is 5: with 5 it is not over; with 5.01 it is.
    exact = buy_plan([etf(A, "100", price="100", fee=FeeRule(D(5)))], D(505), RULES)
    over = buy_plan([etf(A, "100", price="100", fee=FeeRule(D("5.01")))], D("505.01"), RULES)
    assert [exact.lines[0].units, over.lines[0].units] == [5, 5]
    assert [exact.lines[0].fee_is_large, over.lines[0].fee_is_large] == [False, True]


def test_the_buffer_raises_the_price() -> None:
    # 1,000 at 100: 10 units; with 1 % on the price, 101: 9 units, 909.
    rules = AllocRules(price_buffer_pct=D(1))
    plan = buy_plan([etf(A, "100", price="100")], D(1000), rules)
    assert (plan.lines[0].units, plan.lines[0].price) == (9, 101)
    assert plan.cash_left == 91


def test_the_units_are_the_most_that_fit() -> None:
    """Against trying every number of units. The price is so low that a cent is many units."""
    for price in ("0.0007", "0.004", "0.013", "0.37", "1.115"):
        for cash in ("0.01", "0.05", "1.07", "3.33", "9.99"):
            for fee in (FeeRule(), FeeRule(D("0.02"), D("0.7"), D("0.04"))):
                (x,) = buy_plan([etf(C, "100", price=price, fee=fee)], D(cash), RULES).lines
                best = D(0)
                for n in range(1, int(D(cash) / D(price)) + 2):
                    amount = n * D(price)
                    paid = q(amount, CENTS) + q(order_fee(fee, amount), CENTS)
                    exact = amount + order_fee(fee, amount)
                    best = D(n) if max(paid, exact) <= D(cash) else best
                assert (x.units or 0) == best, (price, cash, fee)


def test_a_price_of_almost_nothing_costs_little() -> None:
    """Going down one unit at a time took seconds for each position."""
    positions = [etf(i, "2", "100", price="0.00000001") for i in range(1, 51)]
    start = time.process_time()
    rebalance_plan([replace(positions[0], target_pct=D(1)), *positions[1:], fund(99, "1")], RULES)
    assert time.process_time() - start < 5


def test_fractional_shares_take_all() -> None:
    # 100 - 1 of fee = 99, at 62.50: 1.584 units.
    plan = buy_plan([etf(A, "100", fractional=True, fee=FeeRule(D(1)))], D(100), RULES)
    assert (plan.lines[0].amount, plan.lines[0].units) == (99, D("1.584"))
    assert plan.cash_left == 0


def test_under_the_minimum_the_rest_is_worked_out_again() -> None:
    """300 at 50, 30 and 20 %: 150, 90 and 60. B takes no less than 100 and C no less than 70:
    without C, the smaller, 300 at 50 and 30: 187.50 and 112.50, and B gets to its minimum."""
    plan = buy_plan(
        [fund(A, "50"), fund(B, "30", min_buy=D(100)), fund(C, "20", min_buy=D(70))],
        D(300),
        RULES,
    )
    assert amounts(plan) == {A: D("187.50"), B: D("112.50"), C: 0}
    assert plan.lines[2].not_bought == "under_minimum"


def test_exactly_the_minimum_is_bought() -> None:
    plan = buy_plan([fund(A, "50", min_buy=D(50)), fund(B, "50")], D(100), RULES)
    assert amounts(plan) == {A: 50, B: 50}


def test_nobody_gets_to_the_minimum() -> None:
    plan = buy_plan([fund(A, "100", min_buy=D(500))], D(100), RULES)
    assert amounts(plan) == {A: 0}
    assert plan.cash_left == 100


def test_without_a_price_it_is_left_out() -> None:
    plan = buy_plan([fund(A, "50"), etf(B, "50", price=None)], D(100), RULES)
    assert amounts(plan) == {A: 100, B: 0}
    assert plan.lines[1].not_bought == "no_price"


def test_cash_in_cents() -> None:
    for cash in ("-1", "1.005"):
        with pytest.raises(ValueError, match="whole cents"):
            buy_plan([fund(A, "100")], D(cash), RULES)


# --------------------------------------------------------------------------- rebalancing


def test_rebalance_example_of_the_specification() -> None:
    """A 7,000 (50), B 1,000 (20), ETF 1,500 (20), D 500 (10). A is off by 20 points with a
    margin of 5; B by 10; D by 5 with 2.5; the ETF by 5, exactly its margin. The funds share
    8,500 at 50, 20 and 10 of 80: 5,312.50, 2,125 and 1,062.50."""
    plan = rebalance_plan(
        [
            fund(A, "50", "7000"),
            fund(B, "20", "1000"),
            etf(C, "20", "1500"),
            fund(E, "10", "500"),
        ],
        RULES,
    )
    assert [(x.pct, x.band, x.outside) for x in plan.deviations] == [
        (70, 5, True),
        (10, 5, True),
        (15, 5, False),
        (5, D("2.5"), True),
    ]
    assert plan.switches == [
        Switch(A, 10, B, 10, D(1125)),
        Switch(A, 10, E, 10, D("562.50")),
    ]
    assert [x.value for x in plan.after] == [D("5312.50"), 2125, 1500, D("1062.50")]
    assert plan.listed_over == []


def test_inside_the_margin_nothing_is_proposed() -> None:
    # 55 and 45 with 50 and 50: exactly in the margin of 5.
    plan = rebalance_plan([fund(A, "50", "55"), fund(B, "50", "45")], RULES)
    assert not any(x.outside for x in plan.deviations)
    assert (plan.switches, plan.contribution) == ([], 0)
    out = rebalance_plan([fund(A, "50", "55.01"), fund(B, "50", "44.99")], RULES)
    assert out.switches == [Switch(A, 10, B, 10, D("5.01"))]


def test_contribution_that_is_enough() -> None:
    """A 600 and B 400 with 50 and 50 and a margin of 5: with all in B, A is at most 55 % when
    the total is 600 / 0.55 = 1,090.909..., so 90.91. With a cent less, 600 - 0.55 x 1,090.90 =
    0.005 over, less than a cent, and that is inside. Two less, 0.0105: outside."""
    plan = rebalance_plan([fund(A, "50", "600"), fund(B, "50", "400")], RULES)
    assert plan.contribution == D("90.90")


def test_no_contribution_brings_down_what_is_not_wanted() -> None:
    plan = rebalance_plan([fund(A, "100", "900"), fund(B, "0", "100")], RULES)
    assert plan.contribution is None
    assert plan.switches == [Switch(B, 10, A, 10, D(100))]


def test_etf_is_never_switched() -> None:
    # The ETF is over and the funds are what they should be between them: only a sale lowers it.
    plan = rebalance_plan([fund(A, "80", "400"), etf(B, "20", "600")], RULES)
    assert plan.switches == []
    assert plan.listed_over == [B]


def test_fund_that_would_be_taxed_stays() -> None:
    plan = rebalance_plan(
        [fund(A, "50", "800", switchable=False), fund(B, "30", "100"), fund(C, "20", "100")],
        RULES,
    )
    # B and C share 200 at 30 and 20: 120 and 80
    assert plan.switches == [Switch(C, 10, B, 10, D(20))]
    assert plan.listed_over == [A]


def test_only_between_the_same_holders() -> None:
    """A has 300 of Ana alone and 700 of both; B is bought by Ana, C by both. A has to give 500:
    the largest gap is B (300), and only the 300 of Ana can go there; then C, 200, of both."""
    parts = [PositionPart(10, D(300), ANA), PositionPart(11, D(700), BOTH)]
    plan = rebalance_plan(
        [
            fund(A, "50", parts=parts),
            fund(B, "30"),
            fund(C, "20", buy_account_id=11, buy_holders=BOTH),
        ],
        RULES,
    )
    assert plan.switches == [Switch(A, 10, B, 10, D(300)), Switch(A, 11, C, 11, D(200))]


def test_other_holders_or_shares_are_not_joined() -> None:
    unequal = ((1, D(60)), (2, D(40)))
    parts = [PositionPart(11, D(1000), BOTH)]
    plan = rebalance_plan(
        [fund(A, "50", parts=parts), fund(B, "50", buy_account_id=12, buy_holders=unequal)], RULES
    )
    assert plan.switches == []
    assert plan.deviations[0].outside


def test_empty_portfolio_has_nothing_to_rebalance() -> None:
    plan = rebalance_plan([fund(A, "60"), etf(B, "40")], RULES)
    assert (plan.switches, plan.contribution, plan.listed_over) == ([], 0, [])
    assert not any(x.outside for x in plan.deviations)
