"""Splits and reverse splits (SPEC 4.3, 5.3 and 5.4; phase 3 criterion 17; decision 8).

Every figure is invented and calculated by hand; the derivation is written next to each case.
Equalities are exact: a split never needs a tolerance.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator, Flag, InvalidSplit, NegativeUnits, SplitWithoutUnits
from app.core.calc.model import Lot, MovementRow
from app.core.calc.numeric import q
from app.core.types import MOVEMENT_DAY_ORDER, Scope, ScopeKind
from app.core.types import MovementType as T
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
ACC, FUND = 1, 1


def _with_split(
    b: LedgerBuilder,
    on: str,
    split_from: int,
    split_to: int,
    *,
    account: int = ACC,
    instrument: int = FUND,
) -> int:
    """Append a split movement (units, price and cash empty, amount 0) to the builder."""
    mid = b.move(account, T.SPLIT, on, "0", instrument=instrument)
    b.movements[-1] = replace(b.movements[-1], split_from=split_from, split_to=split_to)
    return mid


def _two_lots() -> LedgerBuilder:
    """Fund account without cash.

    L1 100 u / 1 000.00 / 2024-01-10 and L2 50 u / 600.00 / 2024-06-10.
    """
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.price(FUND, "2024-01-10", "10.00")
    b.price(FUND, "2024-06-10", "12.00")
    b.price(FUND, "2024-08-30", "15.00")  # Friday before the split; no price on Monday 09-02
    b.move(ACC, T.BUY, "2024-01-10", "-1000.00", instrument=FUND, units="100", price="10.00")
    b.move(ACC, T.BUY, "2024-06-10", "-600.00", instrument=FUND, units="50", price="12.00")
    return b


# --------------------------------------------------------------------------- 1:10 split


def test_split_1_to_10_keeps_cost_and_dates_then_fifo_sale() -> None:
    """SPEC 5.4 example.

    Split 1:10 on 2024-09-02 (a = 1, b = 10):
      C_1 = 100 -> q(100 x 10 / 1, 8) = 1 000; L1 = 1 000 - 0     = 1 000 u / 1 000.00 / 2024-01-10
      C_2 = 150 -> 1 500;                      L2 = 1 500 - 1 000 =   500 u /   600.00 / 2024-06-10
    Sell 1 200 u at 1.50 = 1 800.00 on 2024-10-01:
      L1 whole: 1 000 u, cost 1 000.00
      L2 part:    200 u, cost q(600 x 200 / 500, 4) = 240.00; L2 keeps 300 u / 360.00
      realized = 1 800.00 - 1 240.00 = 560.00
    Coste aportado 1 600.00 = realizado 1 240.00 + vivo 360.00.
    """
    b = _two_lots()
    _with_split(b, "2024-09-02", 1, 10)
    b.price(FUND, "2024-10-01", "1.50")
    b.move(ACC, T.SELL, "2024-10-01", "1800.00", instrument=FUND, units="-1200", price="1.50")
    calc = Calculator(b.build())
    assert calc.errors == []

    assert calc.lots(ACC, FUND, d("2024-09-01")) == [
        Lot(D("100"), D("1000.00"), d("2024-01-10")),
        Lot(D("50"), D("600.00"), d("2024-06-10")),
    ]
    assert calc.lots(ACC, FUND, d("2024-09-02")) == [
        Lot(D("1000"), D("1000.00"), d("2024-01-10")),
        Lot(D("500"), D("600.00"), d("2024-06-10")),
    ]
    assert calc.units(ACC, FUND, d("2024-09-02")) == D("1500")

    gains = calc.realized(HOUSEHOLD, d("2024-10-01"), d("2024-10-01"))
    assert [(g.units, g.cost_base, g.proceeds_base, g.gain_base, g.acquired_on) for g in gains] == [
        (D("1000"), D("1000.00"), D("1500.00"), D("500.00"), d("2024-01-10")),
        (D("200"), D("240.00"), D("300.00"), D("60.00"), d("2024-06-10")),
    ]
    assert sum((g.gain_base for g in gains), D(0)) == D("560.00")
    assert calc.lots(ACC, FUND, d("2024-10-01")) == [Lot(D("300"), D("360.00"), d("2024-06-10"))]


def test_split_moves_no_value_and_price_is_rescaled() -> None:
    """SPEC 5.2 / 5.3: no legs, and the Friday price 15.00 values Monday as 15.00 x 1/10 = 1.50.

    V(08-31) = 150 u x 15.00 = 2 250.00; V(09-02) = 1 500 u x 1.50 = 2 250.00; I = O = 0, so
    the daily return on the split day is 0 and the TWR of [09-01, 09-02] is exactly 0.
    """
    b = _two_lots()
    _with_split(b, "2024-09-02", 1, 10)
    calc = Calculator(b.build())
    before, on = d("2024-08-31"), d("2024-09-02")
    assert calc.value(HOUSEHOLD, before) == D("2250.00")
    assert calc.value(HOUSEHOLD, on) == D("2250.00")
    [point] = calc.daily(HOUSEHOLD, on, on)
    assert (point.inflow, point.outflow, point.cost) == (D(0), D(0), D("1600.00"))
    assert calc.legs_on(on) == ()
    summary = calc.summary(HOUSEHOLD, d("2024-09-01"), on)
    assert summary.twr == 0
    assert summary.net_flows == 0
    assert summary.realized == 0
    price, price_on, flags = calc.price_on(FUND, on)
    assert (price, price_on, flags & Flag.UNPRICED) == (D("1.5"), d("2024-08-30"), 0)
    # A price dated on the split day is already post-split: it is used as is.
    b.price(FUND, "2024-09-02", "1.49")
    assert Calculator(b.build()).price_on(FUND, on)[0] == D("1.49")


# --------------------------------------------------------------------------- 10:1 reverse split


def test_reverse_split_10_to_1_then_fifo_sale() -> None:
    """Lots 1 000 u / 1 000.00 / 2024-01-10 and 505 u / 600.00 / 2024-06-10; split 10:1.

      C_1 = 1 000 -> q(1 000 x 1 / 10, 8) = 100;   L1 = 100 u  / 1 000.00 / 2024-01-10
      C_2 = 1 505 -> q(1 505 / 10, 8)     = 150.5; L2 = 50.5 u /   600.00 / 2024-06-10
    Sell 120 u at 20.00 = 2 400.00 on 2024-10-01:
      L1 whole: 100 u, cost 1 000.00
      L2 part:   20 u, cost q(600 x 20 / 50.5, 4) = q(237.62376237..., 4) = 237.6238
      realized = 2 400.00 - 1 237.6238 = 1 162.3762; L2 keeps 30.5 u / 362.3762
    """
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.price(FUND, "2024-01-10", "1.00")
    b.price(FUND, "2024-06-10", "1.20")
    b.move(ACC, T.BUY, "2024-01-10", "-1000.00", instrument=FUND, units="1000")
    b.move(ACC, T.BUY, "2024-06-10", "-600.00", instrument=FUND, units="505")
    _with_split(b, "2024-09-02", 10, 1)
    b.move(ACC, T.SELL, "2024-10-01", "2400.00", instrument=FUND, units="-120", price="20.00")
    calc = Calculator(b.build())
    assert calc.errors == []
    assert calc.lots(ACC, FUND, d("2024-09-02")) == [
        Lot(D("100"), D("1000.00"), d("2024-01-10")),
        Lot(D("50.5"), D("600.00"), d("2024-06-10")),
    ]
    gains = calc.realized(HOUSEHOLD, d("2024-10-01"), d("2024-10-01"))
    assert [(g.units, g.cost_base, g.acquired_on) for g in gains] == [
        (D("100"), D("1000.00"), d("2024-01-10")),
        (D("20"), D("237.6238"), d("2024-06-10")),
    ]
    assert sum((g.gain_base for g in gains), D(0)) == D("1162.3762")
    assert calc.lots(ACC, FUND, d("2024-10-01")) == [Lot(D("30.5"), D("362.3762"), d("2024-06-10"))]
    # Price 1.20 of 06-10 values 09-02 as 1.20 x 10 / 1 = 12.00:
    # 150.5 x 12 = 1 806.00 = 1 505 x 1.20.
    assert calc.value(HOUSEHOLD, d("2024-09-01")) == D("1806.00")
    assert calc.value(HOUSEHOLD, d("2024-09-02")) == D("1806.00")


def test_reverse_split_3_to_1_uses_cumulative_rounding() -> None:
    """Three lots of 100 u (costs 10, 20, 30), split 3:1: U = 300 -> exactly 100 u.

      C_1 = 100 -> q(100 / 3, 8) = 33.33333333; L1 = 33.33333333
      C_2 = 200 -> q(200 / 3, 8) = 66.66666667; L2 = 33.33333334
      C_3 = 300 -> q(300 / 3, 8) = 100;         L3 = 33.33333333
    A decimal factor q(1/3, 8) = 0.33333333 would give 99.999999 u instead.
    """
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    for k, day in enumerate(("2024-01-02", "2024-01-03", "2024-01-04"), start=1):
        b.move(ACC, T.BUY, day, f"-{10 * k}.00", instrument=FUND, units="100")
    _with_split(b, "2024-02-01", 3, 1)
    calc = Calculator(b.build())
    lots = calc.lots(ACC, FUND, d("2024-02-01"))
    assert [x.units for x in lots] == [D("33.33333333"), D("33.33333334"), D("33.33333333")]
    assert [x.cost_base for x in lots] == [D("10.00"), D("20.00"), D("30.00")]
    assert sum((x.units for x in lots), D(0)) == D("100")
    assert D("300") * q(D(1) / D(3), 8) == D("99.99999900")


def test_reverse_split_lot_left_without_units_is_consumed_with_its_cost() -> None:
    """L1 0.00000004 u / 1.00, L2 10 u / 100.00; split 10:1.

      C_1 = 0.00000004 -> q(0.000000004, 8) = 0          -> L1 = 0 u / 1.00
      C_2 = 10.00000004 -> q(1.000000004, 8) = 1.00000000 -> L2 = 1 u / 100.00
    Selling the whole position (1 u) takes L1 (0 u, 1.00) and L2 (1 u, 100.00): cost 101.00, and
    no cost is left without units.
    """
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.move(ACC, T.BUY, "2024-01-02", "-1.00", instrument=FUND, units="0.00000004")
    b.move(ACC, T.BUY, "2024-01-03", "-100.00", instrument=FUND, units="10")
    _with_split(b, "2024-02-01", 10, 1)
    b.move(ACC, T.SELL, "2024-03-01", "120.00", instrument=FUND, units="-1", price="120.00")
    calc = Calculator(b.build())
    assert calc.lots(ACC, FUND, d("2024-02-01")) == [
        Lot(D("0"), D("1.00"), d("2024-01-02")),
        Lot(D("1"), D("100.00"), d("2024-01-03")),
    ]
    gains = calc.realized(HOUSEHOLD, d("2024-03-01"), d("2024-03-01"))
    assert sum((g.cost_base for g in gains), D(0)) == D("101.00")
    assert sum((g.proceeds_base for g in gains), D(0)) == D("120.00")
    assert calc.lots(ACC, FUND, d("2024-03-01")) == []


# --------------------------------------------------------------------------- order, prices


def test_split_is_first_in_its_day() -> None:
    """Buy 100 u on 01-02; on 02-01 a buy of 10 u (seq 0) and a split 1:2 (seq 5).

    The split goes first (SPEC 4.3): 100 x 2 + 10 = 210 u, not (100 + 10) x 2 = 220.
    """
    assert min(MOVEMENT_DAY_ORDER, key=MOVEMENT_DAY_ORDER.__getitem__) == T.SPLIT
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.move(ACC, T.BUY, "2024-01-02", "-1000.00", instrument=FUND, units="100")
    b.move(ACC, T.BUY, "2024-02-01", "-50.00", instrument=FUND, units="10")
    _with_split(b, "2024-02-01", 1, 2)
    b.movements[-1] = replace(b.movements[-1], seq=5)
    calc = Calculator(b.build())
    assert calc.lots(ACC, FUND, d("2024-02-01")) == [
        Lot(D("200"), D("1000.00"), d("2024-01-02")),
        Lot(D("10"), D("50.00"), d("2024-02-01")),
    ]


def test_implicit_price_is_rescaled_and_counted_once_per_instrument_and_day() -> None:
    """No price series: the implicit price of the buy (1 000 / 100 = 10.00) after a split 1:10
    recorded by two accounts on the same day is 10.00 x 1/10 = 1.00 (not 0.10)."""
    b = LedgerBuilder()
    b.account(1, type="fund_account", cash=False)
    b.account(2, type="fund_account", cash=False)
    b.instrument(FUND)
    b.move(1, T.BUY, "2024-01-02", "-1000.00", instrument=FUND, units="100")
    b.move(2, T.BUY, "2024-01-02", "-500.00", instrument=FUND, units="50")
    _with_split(b, "2024-02-01", 1, 10, account=1)
    _with_split(b, "2024-02-01", 1, 10, account=2)
    calc = Calculator(b.build())
    price, _, flags = calc.price_on(FUND, d("2024-02-01"))
    assert price == D("1")
    assert flags & Flag.UNPRICED
    assert calc.value(HOUSEHOLD, d("2024-01-31")) == D("1500.00")
    assert calc.value(HOUSEHOLD, d("2024-02-01")) == D("1500.00")


def test_paired_transfer_after_split_keeps_cost_and_dates() -> None:
    """Split 1:10 of 150 u (1 000 u + 500 u), then a switch of 1 100 u to fund B for 550 u.

    Fragments: 1 000 u / 1 000.00 / 2024-01-10 and 100 u / q(600 x 100/500, 4) = 120.00 /
    2024-06-10. Destination: 550 x 1 000 / 1 100 = 500 u and 550 - 500 = 50 u.
    """
    b = _two_lots()
    fund_b = b.instrument(2)
    b.price(fund_b, "2024-09-03", "3.00")
    _with_split(b, "2024-09-02", 1, 10)
    out = b.move(ACC, T.TRANSFER_OUT, "2024-09-03", instrument=FUND, units="-1100", price="1.50")
    inn = b.move(ACC, T.TRANSFER_IN, "2024-09-03", instrument=fund_b, units="550")
    b.pair(out, inn)
    calc = Calculator(b.build())
    assert calc.errors == []
    assert calc.lots(ACC, fund_b, d("2024-09-03")) == [
        Lot(D("500"), D("1000.00"), d("2024-01-10")),
        Lot(D("50"), D("120.00"), d("2024-06-10")),
    ]
    assert calc.lots(ACC, FUND, d("2024-09-03")) == [Lot(D("400"), D("480.00"), d("2024-06-10"))]


# --------------------------------------------------------------------------- validation


def test_split_without_units_stops_the_position() -> None:
    """E_SPLIT_NO_UNITS: a split on a position that holds nothing (sold out before)."""
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.move(ACC, T.BUY, "2024-01-02", "-100.00", instrument=FUND, units="10")
    b.move(ACC, T.SELL, "2024-01-03", "110.00", instrument=FUND, units="-10", price="11.00")
    split = _with_split(b, "2024-02-01", 1, 10)
    later = b.move(ACC, T.BUY, "2024-03-01", "-100.00", instrument=FUND, units="100")
    calc = Calculator(b.build())
    [err] = calc.errors
    assert isinstance(err, SplitWithoutUnits)
    assert (err.code, err.movement_id, err.on) == ("E_SPLIT_NO_UNITS", split, d("2024-02-01"))
    assert later in calc._skipped
    with pytest.raises(SplitWithoutUnits):
        calc.lots(ACC, FUND, d("2024-03-01"))
    assert calc.holdings(HOUSEHOLD, d("2024-03-01")) == []
    assert calc.daily(HOUSEHOLD, d("2024-03-01"), d("2024-03-01"))[0].flags & Flag.UNRELIABLE


def test_split_on_a_position_never_held_is_an_error() -> None:
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    _with_split(b, "2024-02-01", 2, 1)
    [err] = Calculator(b.build()).errors
    assert isinstance(err, SplitWithoutUnits)


@pytest.mark.parametrize(
    "change",
    [
        {"split_from": None},
        {"split_to": None},
        {"split_from": 0},
        {"split_to": 1_000_001},
        {"split_from": 4, "split_to": 4},
        {"split_from": True},
        {"units": Decimal("10")},
        {"price": Decimal("1")},
        {"amount": Decimal("-1")},
        {"amount_base": Decimal("1")},
        {"fee": Decimal("0")},
        {"tax": Decimal("0")},
        {"cost_override": Decimal("0")},
        {"cash_account_id": 2},
        {"transfer_peer_id": 1},
    ],
)
def test_invalid_split_stops_the_position(change: dict[str, object]) -> None:
    """E_SPLIT_INVALID (SPEC 4.3): the units are never multiplied by a wrong factor."""
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.account(2)
    b.instrument(FUND)
    b.move(ACC, T.BUY, "2024-01-02", "-100.00", instrument=FUND, units="10")
    _with_split(b, "2024-02-01", 1, 10)
    b.movements[-1] = replace(b.movements[-1], **change)  # type: ignore[arg-type]
    calc = Calculator(b.build())
    assert [type(e) for e in calc.errors] == [InvalidSplit]
    assert calc.errors[0].code == "E_SPLIT_INVALID"
    assert calc.units(ACC, FUND, d("2024-02-01")) == D("10")


def test_split_without_instrument_is_reported_and_ignored() -> None:
    b = LedgerBuilder()
    b.account(ACC)
    b.move(ACC, T.CONTRIBUTION, "2024-01-02", "100.00")
    _with_split(b, "2024-02-01", 1, 10, instrument=None)  # type: ignore[arg-type]
    calc = Calculator(b.build())
    [err] = calc.errors
    assert isinstance(err, InvalidSplit)
    assert err.instrument_id is None
    assert calc.value(HOUSEHOLD, d("2024-02-01")) == D("100.00")


def test_selling_more_than_the_split_units_is_negative_units() -> None:
    """After a 10:1 reverse split of 100 u there are 10 u: selling 11 is E_NEGATIVE_UNITS."""
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    b.move(ACC, T.BUY, "2024-01-02", "-100.00", instrument=FUND, units="100")
    _with_split(b, "2024-02-01", 10, 1)
    b.move(ACC, T.SELL, "2024-03-01", "110.00", instrument=FUND, units="-11", price="10.00")
    [err] = Calculator(b.build()).errors
    assert isinstance(err, NegativeUnits)


# --------------------------------------------------------------------------- property

UNITS = st.decimals(min_value=Decimal("0.00000001"), max_value=Decimal("1000000"), places=8)
COSTS = st.decimals(min_value=Decimal("0"), max_value=Decimal("10000000"), places=4)
RATIO = st.tuples(st.integers(1, 1000), st.integers(1, 1000)).filter(lambda r: r[0] != r[1])
DAY0 = date(2024, 1, 1)


@settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.lists(st.tuples(UNITS, COSTS), min_size=1, max_size=8), RATIO)
def test_property_split_keeps_cost_and_dates_and_scales_units(
    lots: list[tuple[Decimal, Decimal]], ratio: tuple[int, int]
) -> None:
    """For any live lots and any ratio a:b: Σ cost and every (cost, acquired_on) are unchanged,
    Σ units = q(U x b / a, 8), no lot is negative, an integer factor is exact lot by lot, and
    selling everything afterwards realizes exactly the original Σ cost (no cost left behind)."""
    split_from, split_to = ratio
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND)
    for k, (units, cost) in enumerate(lots):
        b.move(ACC, T.BUY, DAY0 + timedelta(days=k), -cost, instrument=FUND, units=units)
    split_day = DAY0 + timedelta(days=len(lots))
    sell_day = split_day + timedelta(days=1)
    split = b.move(ACC, T.SPLIT, split_day, "0", instrument=FUND)
    b.movements[-1] = replace(b.movements[-1], split_from=split_from, split_to=split_to)
    before = Calculator(b.build()).lots(ACC, FUND, split_day - timedelta(days=1))

    total_units = sum((u for u, _ in lots), Decimal(0))
    expected_units = q(total_units * split_to / split_from, 8)
    if expected_units > 0:
        b.move(ACC, T.SELL, sell_day, "1.00", instrument=FUND, units=-expected_units, price="1")
    calc = Calculator(b.build())
    assert calc.errors == []
    after = calc.lots(ACC, FUND, split_day)

    assert [(x.cost_base, x.acquired_on) for x in after] == [
        (x.cost_base, x.acquired_on) for x in before
    ]
    assert sum((x.cost_base for x in after), Decimal(0)) == sum((c for _, c in lots), Decimal(0))
    assert sum((x.units for x in after), Decimal(0)) == expected_units
    assert all(x.units >= 0 for x in after)
    if split_to % split_from == 0:
        assert [x.units for x in after] == [x.units * (split_to // split_from) for x in before]
    assert split not in calc._skipped
    if expected_units > 0:
        assert calc.lots(ACC, FUND, sell_day) == []
        realized = calc.realized(HOUSEHOLD, sell_day, sell_day)
        assert sum((g.cost_base for g in realized), Decimal(0)) == sum(
            (c for _, c in lots), Decimal(0)
        )


def test_movement_row_defaults_keep_positional_construction() -> None:
    """The two split fields are optional, after the SPEC 8.4 fields."""
    row = MovementRow(
        1,
        1,
        None,
        T.CONTRIBUTION,
        d("2024-01-01"),
        0,
        None,
        None,
        D(1),
        "EUR",
        None,
        None,
        None,
        None,
        None,
        None,
    )
    assert (row.split_from, row.split_to) == (None, None)


def test_same_day_splits_with_different_proportions_are_a_conflict() -> None:
    """Two accounts record the split of one fund on one day with different proportions.

    Hand calculation: 1:10 on one account and 1:5 on the other cannot both be the event of the
    instrument, so both rows give E_SPLIT_INVALID and neither rescales units or prices.
    """
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.account(2, type="fund_account", cash=False)
    b.instrument(FUND)
    b.price(FUND, "2024-01-10", "10.00")
    b.move(ACC, T.BUY, "2024-01-10", "-100.00", instrument=FUND, units="10", price="10.00")
    b.move(2, T.BUY, "2024-01-10", "-100.00", instrument=FUND, units="10", price="10.00")
    _with_split(b, "2024-02-01", 1, 10)
    _with_split(b, "2024-02-01", 1, 5, account=2)
    calc = Calculator(b.build())
    assert sorted((type(e).__name__, e.account_id) for e in calc.errors) == [
        ("InvalidSplit", ACC),
        ("InvalidSplit", 2),
    ]
    assert calc.units(ACC, FUND, d("2024-02-01")) == D("10")
    assert calc.units(2, FUND, d("2024-02-01")) == D("10")


def test_same_day_splits_with_the_same_proportion_are_one_event() -> None:
    """1:10 and 2:20 are the same proportion: both accounts scale by 10, the price by 1/10."""
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.account(2, type="fund_account", cash=False)
    b.instrument(FUND)
    b.price(FUND, "2024-01-10", "10.00")
    b.move(ACC, T.BUY, "2024-01-10", "-100.00", instrument=FUND, units="10", price="10.00")
    b.move(2, T.BUY, "2024-01-10", "-100.00", instrument=FUND, units="10", price="10.00")
    _with_split(b, "2024-02-01", 1, 10)
    _with_split(b, "2024-02-01", 2, 20, account=2)
    calc = Calculator(b.build())
    assert calc.errors == []
    assert calc.units(ACC, FUND, d("2024-02-01")) == D("100")
    assert calc.units(2, FUND, d("2024-02-01")) == D("100")
    assert calc.value(HOUSEHOLD, d("2024-02-01")) == D("200.00")
