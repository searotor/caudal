"""Edge cases of the engine (SPEC 4.3, 5.2-5.4 bis). Invented figures derived by hand."""

from __future__ import annotations

from datetime import date

import pytest

from app.core.calc import Calculator, Flag, FxMissing, NegativeUnits
from app.core.calc.model import Lot
from app.core.calc.numeric import q
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


def acc_scope(account_id: int) -> Scope:
    return Scope(ScopeKind.ACCOUNT, account_id)


def one_day(calc: Calculator, scope: Scope, day: str) -> tuple[D, D, D, int]:
    [p] = calc.daily(scope, d(day), d(day))
    return p.value, p.inflow, p.outflow, p.flags


# --------------------------------------------------------------------------- errors


def test_selling_more_than_held_stops_the_position() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=fund, units="10")
    bad = b.move(acc, T.SELL, "2025-01-05", "150", instrument=fund, units="-15")
    b.move(acc, T.BUY, "2025-01-06", "-100", instrument=fund, units="10")
    calc = Calculator(b.build())
    [err] = calc.errors
    assert isinstance(err, NegativeUnits)
    assert (err.code, err.account_id, err.instrument_id, err.on, err.movement_id) == (
        "E_NEGATIVE_UNITS",
        acc,
        fund,
        d("2025-01-05"),
        bad,
    )
    # Nothing in the message but ids and the date (LCE-I1).
    assert "150" not in str(err)
    assert "15" not in str(err).replace("2025-01-05", "")
    assert calc.lots(acc, fund, d("2025-01-04")) == [Lot(D(10), D(100), d("2025-01-01"))]
    with pytest.raises(NegativeUnits):
        calc.lots(acc, fund, d("2025-01-05"))
    # Units stay frozen at the last valid state and the position is flagged as unreliable.
    assert calc.units(acc, fund, d("2025-01-10")) == D(10)
    [h] = [h for h in calc.holdings(HOUSEHOLD, d("2025-01-10")) if h.instrument_id == fund]
    assert h.flags & Flag.UNRELIABLE
    assert calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-01-10")).flags & Flag.UNRELIABLE


def test_failed_transfer_out_stops_its_peer() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.price(a, "2025-01-01", "10")
    b.price(c, "2025-01-01", "5")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=a, units="10")
    out = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=a, units="-20")
    inn = b.move(acc, T.TRANSFER_IN, "2025-01-03", instrument=c, units="40")
    b.pair(out, inn)
    b.move(acc, T.TRANSFER_OUT, "2025-01-04", instrument=a, units="-1")  # after the error
    calc = Calculator(b.build())
    assert len(calc.errors) == 1
    with pytest.raises(NegativeUnits):
        calc.lots(acc, c, d("2025-01-03"))
    assert calc.units(acc, c, d("2025-01-05")) == 0


def test_invalid_sell_does_not_bring_its_cash() -> None:
    """Buy 1 u for 10.00 from 100.00 of cash; then an invalid sell of 2 u for 20.00. The sell's
    units cannot be applied, so neither is its cash: value stays 90 + 1 x 10 = 100 (not 120),
    a later buy of the stopped position is skipped too, and everything is UNRELIABLE."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "100")
    b.move(acc, T.BUY, "2025-01-01", "-10", instrument=fund, units="1")
    b.move(acc, T.SELL, "2025-01-02", "20", instrument=fund, units="-2")
    b.move(acc, T.BUY, "2025-01-03", "-30", instrument=fund, units="3")
    calc = Calculator(b.build())
    assert calc.cash_balance(acc, "EUR", d("2025-01-03")) == D(90)
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-03"))
    assert (s.value_start, s.value_end, s.net_flows, s.realized) == (D(100), D(100), D(0), D(0))
    assert s.flags & Flag.UNRELIABLE


def test_transfer_without_any_price_is_flagged_unpriced() -> None:
    """A switch of a fund with no price and no implicit price is worth 0: the transit, the
    destination and the summary carry UNPRICED so that the 0 is visible."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.move(acc, T.TRANSFER_IN, "2025-01-01", instrument=a, units="10")  # unpaired, no cost
    b.move(acc, T.ADJUSTMENT, "2025-01-01", instrument=a, units="1")  # no price, no cost
    out = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=a, units="-11")
    inn = b.move(acc, T.TRANSFER_IN, "2025-01-04", instrument=c, units="5")
    b.pair(out, inn)
    calc = Calculator(b.build())
    [transit] = [h for h in calc.holdings(HOUSEHOLD, d("2025-01-03")) if h.units is None]
    assert transit.value_base == 0
    assert transit.flags & Flag.UNPRICED
    [p] = calc.daily(Scope(ScopeKind.INSTRUMENT, c), d("2025-01-02"), d("2025-01-02"))
    assert p.flags & Flag.UNPRICED
    [src] = calc.daily(Scope(ScopeKind.INSTRUMENT, a), d("2025-01-02"), d("2025-01-02"))
    assert src.flags & Flag.UNPRICED  # units left at a value of 0
    assert calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-03")).flags & Flag.UNPRICED


def test_same_day_transfer_without_price_flags_both_ends() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.move(acc, T.ADJUSTMENT, "2025-01-01", instrument=a, units="2")
    out = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=a, units="-2")
    inn = b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=c, units="2")
    b.pair(out, inn)
    calc = Calculator(b.build())
    for i in (a, c):
        [p] = calc.daily(Scope(ScopeKind.INSTRUMENT, i), d("2025-01-02"), d("2025-01-02"))
        assert p.flags & Flag.UNPRICED


# --------------------------------------------------------------------------- fees and taxes


def _fund_account() -> tuple[LedgerBuilder, int, int]:
    """Fund account without cash; 100 u bought at 10.00 on 2025-01-01, price flat 10.00."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10.00")
    b.move(acc, T.BUY, "2025-01-01", "-1000.00", instrument=fund, units="100")
    return b, acc, fund


def test_fee_in_units_consumes_fifo_and_is_a_result() -> None:
    """Fee of 2 u at 12.00 = 24.00: cost consumed 2 x 10 = 20.00, realized 4.00; no flows."""
    b, acc, fund = _fund_account()
    b.price(fund, "2025-02-01", "12.00")
    b.move(acc, T.FEE, "2025-02-01", "0", instrument=fund, units="-2")
    b.move(acc, T.TAX, "2025-02-02", "0", instrument=fund, units="-1", price="12.00")
    calc = Calculator(b.build())
    assert calc.lots(acc, fund, d("2025-02-02")) == [Lot(D(97), D("970.0000"), d("2025-01-01"))]
    s = calc.summary(acc_scope(acc), d("2025-02-01"), d("2025-02-02"))
    assert (s.fees, s.taxes, s.net_flows) == (D("24.00"), D("12.00"), D(0))
    assert s.realized == D("6.00")  # (24 - 20) + (12 - 10)
    assert s.value_end == D("1164.00")  # 97 x 12


def test_fee_charged_outside_goes_to_the_results_pocket() -> None:
    """Custody fee -10.00 paid outside: EXTERIOR -> R_a 10.00 (inflow) and lost as a result.
    r = (1 000 - 1 000 - 10) / (1 000 + 10) = -0.00990099..."""
    b, acc, _fund = _fund_account()
    b.move(acc, T.FEE, "2025-01-10", "-10.00")
    calc = Calculator(b.build())
    s = calc.summary(acc_scope(acc), d("2025-01-10"), d("2025-01-10"))
    assert (s.net_flows, s.fees, s.gain) == (D("10.00"), D("10.00"), D("-10.00"))
    assert q(s.twr, 10) == q(D(-10) / D(1010), 10)
    # The asset class `cash` holds R_a: it sees the same flow and fee.
    c = calc.summary(Scope(ScopeKind.ASSET_CLASS, "cash"), d("2025-01-10"), d("2025-01-10"))
    assert (c.net_flows, c.fees, c.value_end) == (D("10.00"), D("10.00"), D(0))


def test_fee_refund_and_fee_on_instrument_with_cash() -> None:
    """Instrument fee -3.00 from cash (cash -> position 3) and refund +1.00 (position -> cash)."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "100")
    b.move(acc, T.BUY, "2025-01-01", "-50", instrument=fund, units="5")
    b.move(acc, T.FEE, "2025-01-02", "-3.00", instrument=fund)
    b.move(acc, T.TAX, "2025-01-03", "1.00", instrument=fund)
    calc = Calculator(b.build())
    inst = Scope(ScopeKind.INSTRUMENT, fund)
    assert one_day(calc, inst, "2025-01-02")[1:3] == (D("3.00"), D(0))
    assert one_day(calc, inst, "2025-01-03")[1:3] == (D(0), D("-1.00"))
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-03"))
    assert (s.fees, s.taxes, s.net_flows) == (D("3.00"), D("-1.00"), D(0))
    assert s.value_end == D(98)


def test_fee_in_units_with_cash_part() -> None:
    """Fee of 1 u (10.00) plus a cash charge of 0.50."""
    b, acc, fund = _fund_account()
    b.move(acc, T.FEE, "2025-01-05", "-0.50", instrument=fund, units="-1")
    calc = Calculator(b.build())
    s = calc.summary(acc_scope(acc), d("2025-01-05"), d("2025-01-05"))
    assert s.fees == D("10.50")
    assert s.net_flows == D("0.50")  # charged outside: EXTERIOR -> position


def test_interest_without_cash_is_paid_out_through_results_pocket() -> None:
    """Interest 8.10 net (tax 1.90) paid outside: income 10.00 and outflow 8.10."""
    b, acc, _ = _fund_account()
    b.move(acc, T.INTEREST, "2025-01-10", "8.10", tax="1.90")
    calc = Calculator(b.build())
    s = calc.summary(acc_scope(acc), d("2025-01-10"), d("2025-01-10"))
    assert (s.income_gross, s.taxes, s.income_net, s.net_flows) == (
        D("10.00"),
        D("1.90"),
        D("8.10"),
        D("-8.10"),
    )


def test_interest_and_fee_into_cash_pocket() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="savings")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(acc, T.INTEREST, "2025-01-31", "2.00", fee="0.50")
    b.move(acc, T.FEE, "2025-01-31", "-1.00")
    calc = Calculator(b.build())
    s = calc.summary(acc_scope(acc), d("2025-01-31"), d("2025-01-31"))
    assert (s.income_gross, s.fees, s.net_flows, s.value_end) == (
        D("2.50"),
        D("1.50"),
        D(0),
        D("1001.00"),
    )


def test_dividend_paid_outside_is_an_outflow() -> None:
    b, acc, fund = _fund_account()
    b.move(acc, T.DIVIDEND, "2025-01-10", "5.00", instrument=fund)
    calc = Calculator(b.build())
    assert one_day(calc, acc_scope(acc), "2025-01-10")[1:3] == (D(0), D("-5.00"))


# --------------------------------------------------------------------------- transfers


def test_unpaired_securities_transfers() -> None:
    """transfer_in without peer: lot with cost_override (or market value) and an inflow;
    transfer_out without peer: withdrawn cost and an outflow; both flagged."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.TRANSFER_IN, "2025-01-01", instrument=fund, units="10", cost_override="80")
    b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=fund, units="5")
    b.move(acc, T.TRANSFER_OUT, "2025-01-03", instrument=fund, units="-12")
    calc = Calculator(b.build())
    assert one_day(calc, acc_scope(acc), "2025-01-01") == (
        D(100),
        D(100),
        D(0),
        int(Flag.UNPAIRED_TRANSFER),
    )
    assert calc.lots(acc, fund, d("2025-01-02")) == [
        Lot(D(10), D(80), d("2025-01-01")),
        Lot(D(5), D("50.0000"), d("2025-01-02")),
    ]
    assert one_day(calc, acc_scope(acc), "2025-01-03")[2] == D(-120)
    withdrawn = sum(e.cost_base for e in calc.lot_events if e.category == "withdrawn")
    assert withdrawn == D("100.0000")  # 80 (whole first lot) + 50 x 2/5


def test_unpaired_cash_transfers_and_invalid_pairs() -> None:
    b = LedgerBuilder()
    a1, a2 = b.account(1), b.account(2)
    b.move(a1, T.TRANSFER_IN, "2025-01-01", "100")
    out = b.move(a1, T.TRANSFER_OUT, "2025-01-05", "-30")
    inn = b.move(a2, T.TRANSFER_IN, "2025-01-04", "30")  # arrives before leaving: invalid
    b.pair(out, inn)
    b.move(a2, T.TRANSFER_OUT, "2025-01-06", "-5", peer=999)  # dangling peer
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-01-06"))
    assert s.net_flows == D(95)  # +100 + 30 - 30 - 5, all external
    assert s.flags & Flag.UNPAIRED_TRANSFER


def test_cash_transfer_in_transit_across_days() -> None:
    """A -> B 300.00 leaving on day 1 and arriving on day 3: the household sees no flows and a
    constant value; B owns the 300.00 from day 1."""
    b = LedgerBuilder()
    a1, a2 = b.account(1), b.account(2, type="savings")
    b.move(a1, T.CONTRIBUTION, "2025-01-01", "1000")
    out = b.move(a1, T.TRANSFER_OUT, "2025-01-02", "-300")
    inn = b.move(a2, T.TRANSFER_IN, "2025-01-04", "300")
    b.pair(out, inn)
    calc = Calculator(b.build())
    for day in ("2025-01-02", "2025-01-03", "2025-01-04"):
        assert one_day(calc, HOUSEHOLD, day)[:3] == (D(1000), D(0), D(0))
        assert one_day(calc, acc_scope(a2), day)[0] == D(300)
    assert one_day(calc, acc_scope(a1), "2025-01-02")[:3] == (D(700), D(0), D(-300))
    assert one_day(calc, acc_scope(a2), "2025-01-02")[:3] == (D(300), D(300), D(0))
    assert one_day(calc, acc_scope(a2), "2025-01-04")[1:3] == (D(0), D(0))
    [transit] = [h for h in calc.holdings(acc_scope(a2), d("2025-01-03"))]
    assert (transit.instrument_id, transit.units, transit.value_base) == (None, None, D(300))
    assert calc.first_activity(a2) == d("2025-01-02")


def test_same_day_switch_followed_by_sell_of_the_target() -> None:
    """transfer_in sorts before transfer_out in a day (SPEC 4.3): the engine waits for the
    fragments, so a same-day sell of the target fund does not fail."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.price(a, "2025-01-01", "10")
    b.price(c, "2025-01-01", "20")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=a, units="10")
    out = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=a, units="-10")
    inn = b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=c, units="5")
    b.pair(out, inn)
    b.move(acc, T.SELL, "2025-01-02", "40", instrument=c, units="-2")
    calc = Calculator(b.build())
    assert not calc.errors
    assert calc.lots(acc, c, d("2025-01-02")) == [Lot(D(3), D("60.0000"), d("2025-01-01"))]


def test_same_day_swap_cycle_is_resolved() -> None:
    """Fund A -> B and B -> A on the same day: each transfer_in waits for the other's out."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.price(a, "2025-01-01", "10")
    b.price(c, "2025-01-01", "10")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=a, units="10")
    b.move(acc, T.BUY, "2025-01-01", "-50", instrument=c, units="5")
    o1 = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=a, units="-4")
    i1 = b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=c, units="4")
    o2 = b.move(acc, T.TRANSFER_OUT, "2025-01-02", instrument=c, units="-5")
    i2 = b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=a, units="5")
    b.pair(o1, i1)
    b.pair(o2, i2)
    calc = Calculator(b.build())
    assert not calc.errors
    total = sum(lot.cost_base for i in (a, c) for lot in calc.lots(acc, i, d("2025-01-02")))
    assert total == D(150)
    assert calc.units(acc, a, d("2025-01-02")) + calc.units(acc, c, d("2025-01-02")) == D(15)


def test_same_day_cycle_moves_the_transfer_in_whose_stream_can_go_on() -> None:
    """Cycle between two accounts of one fund where only one resolution order is valid.

    Fund F in accounts X (1) and Y (2). On 2025-01-01: X buys 1 and sells 1 (holds 0), Y buys 1.
    On 2025-01-02: Y → X switch of 0,05 units (X receives 0,015) and X → Y switch of 0,00075
    units (Y receives 0,000225). Each stream has its transfer_in first (SPEC 4.3 order), so both
    wait. Moving X's transfer_in to the end of the day would run X's out of 0,00075 with 0
    units (E_NEGATIVE_UNITS); moving Y's lets Y's out run (it holds 1), which unblocks X.
    By hand: X = 0 + 0,015 − 0,00075 = 0,01425; Y = 1 − 0,05 + 0,000225 = 0,950225.
    Costs: Y's lot costs 10,00; its out of 0,05 takes q(10 × 0,05, 4) = 0,5000, all of which
    goes to X; X's out of 0,00075 of 0,015 takes q(0,5 × 0,00075 / 0,015, 4) = 0,0250 to Y.
    X keeps 0,4750; Y keeps 9,5000 + 0,0250 = 9,5250. Total 10,00 (X's sold lot is gone).
    """
    b = LedgerBuilder()
    x = b.account(1, type="fund_account", cash=False)
    y = b.account(2, type="fund_account", cash=False)
    f = b.instrument(1)
    b.price(f, "2025-01-01", "10")
    b.move(x, T.BUY, "2025-01-01", "-10", instrument=f, units="1")
    b.move(x, T.SELL, "2025-01-01", "10", instrument=f, units="-1")
    b.move(y, T.BUY, "2025-01-01", "-10", instrument=f, units="1")
    y_out = b.move(y, T.TRANSFER_OUT, "2025-01-02", instrument=f, units="-0.05")
    x_in = b.move(x, T.TRANSFER_IN, "2025-01-02", instrument=f, units="0.015")
    x_out = b.move(x, T.TRANSFER_OUT, "2025-01-02", instrument=f, units="-0.00075")
    y_in = b.move(y, T.TRANSFER_IN, "2025-01-02", instrument=f, units="0.000225")
    b.pair(y_out, x_in)
    b.pair(x_out, y_in)
    calc = Calculator(b.build())
    assert not calc.errors
    day = d("2025-01-02")
    assert calc.units(x, f, day) == D("0.01425")
    assert calc.units(y, f, day) == D("0.950225")
    assert sum(lot.cost_base for lot in calc.lots(x, f, day)) == D("0.4750")
    assert sum(lot.cost_base for lot in calc.lots(y, f, day)) == D("9.5250")


# --------------------------------------------------------------------------- cash pockets


def test_cash_account_id_overrides_settlement_account() -> None:
    b = LedgerBuilder()
    c1 = b.account(1)
    c2 = b.account(2, type="savings")
    s = b.account(3, type="brokerage", cash=False, settlement=c1)
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(c1, T.CONTRIBUTION, "2025-01-01", "500")
    b.move(c2, T.CONTRIBUTION, "2025-01-01", "500")
    b.move(s, T.BUY, "2025-01-02", "-100", instrument=fund, units="10")
    b.move(s, T.BUY, "2025-01-02", "-200", instrument=fund, units="20", cash_account=c2, seq=1)
    calc = Calculator(b.build())
    assert calc.cash_balance(c1, "EUR", d("2025-01-02")) == D(400)
    assert calc.cash_balance(c2, "EUR", d("2025-01-02")) == D(300)
    assert calc.cash_balance(s, "EUR", d("2025-01-02")) == D(0)
    assert one_day(calc, acc_scope(s), "2025-01-02")[:2] == (D(300), D(300))
    assert one_day(calc, acc_scope(c2), "2025-01-02")[2] == D(-200)
    assert calc.cash_currencies(c1) == ["EUR"]
    assert calc.has_cash_pocket(c2, "EUR")
    assert not calc.has_cash_pocket(s, "EUR")


def test_negative_cash_flag_but_not_for_credit_cards() -> None:
    b = LedgerBuilder()
    cur = b.account(1)
    card = b.account(2, type="credit_card")
    b.move(cur, T.WITHDRAWAL, "2025-01-01", "-10")
    b.move(card, T.WITHDRAWAL, "2025-01-01", "-10")
    calc = Calculator(b.build())
    assert one_day(calc, acc_scope(cur), "2025-01-01")[3] == Flag.NEGATIVE_CASH
    assert one_day(calc, acc_scope(card), "2025-01-01")[3] == 0
    s = calc.summary(acc_scope(cur), d("2025-01-01"), d("2025-01-02"))
    assert s.value_end == D(-10)


def test_adjustments_cash_and_units() -> None:
    """Opening balance 1 000 (cash adjustment) and opening units at market value; a negative
    units adjustment withdraws cost without realizing a gain."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.ADJUSTMENT, "2025-01-01", "1000")
    b.move(acc, T.ADJUSTMENT, "2025-01-01", instrument=fund, units="10", cost_override="70")
    b.move(acc, T.ADJUSTMENT, "2025-01-02", instrument=fund, units="-4")
    b.move(acc, T.ADJUSTMENT, "2025-01-02", "-100")
    calc = Calculator(b.build())
    assert one_day(calc, HOUSEHOLD, "2025-01-01")[:2] == (D(1100), D(1100))
    assert one_day(calc, HOUSEHOLD, "2025-01-02")[:3] == (D(960), D(0), D(-140))
    assert calc.realized(HOUSEHOLD, d("2025-01-01"), d("2025-01-02")) == []
    assert calc.lots(acc, fund, d("2025-01-02")) == [Lot(D(6), D("42.0000"), d("2025-01-01"))]


def test_invalid_creating_movement_is_ignored() -> None:
    """A buy with negative units is rejected by validation upstream; the engine skips it."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.move(acc, T.BUY, "2025-01-01", "-10", instrument=fund, units="-1")
    calc = Calculator(b.build())
    assert calc.lots(acc, fund, d("2025-01-01")) == []
    assert calc.lots(acc, 99, d("2025-01-01")) == []
    assert calc.units(acc, 99, d("2025-01-01")) == 0


# --------------------------------------------------------------------------- valuation


def test_fx_conversion_and_stale_fx() -> None:
    """USD fund: 10 u at 11.00 USD; EUR base with 1.10 USD per EUR -> 100.00 EUR.
    The buy's amount_base is computed: -110 / 1.10 = -100.0000. The last rate is from
    2025-01-02; on 2025-01-10 it is 8 days old -> stale_fx."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage", currency="USD")
    fund = b.instrument(1, currency="USD")
    b.rate("USD", "2025-01-01", "1.1000000000")
    b.rate("USD", "2025-01-02", "1.2500000000")
    b.price(fund, "2025-01-01", "11.00")
    b.price(fund, "2025-01-10", "11.00")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "110", currency="USD", amount_base="100")
    b.move(
        acc, T.BUY, "2025-01-01", "-110", instrument=fund, units="10", currency="USD", fee="1.10"
    )
    calc = Calculator(b.build())
    assert calc.lots(acc, fund, d("2025-01-01")) == [Lot(D(10), D("100.0000"), d("2025-01-01"))]
    assert one_day(calc, HOUSEHOLD, "2025-01-01")[0] == D(100)
    s = calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-01-01"))
    assert s.trading_costs == D("1.00")
    # 110 / 1.25 = 88.00 on day 2.
    assert one_day(calc, HOUSEHOLD, "2025-01-02")[0] == D(88)
    assert one_day(calc, HOUSEHOLD, "2025-01-09")[3] == Flag.STALE_PRICE  # 6 business days
    assert one_day(calc, HOUSEHOLD, "2025-01-10")[3] & Flag.STALE_FX


def test_missing_fx_rate_raises() -> None:
    b = LedgerBuilder()
    acc = b.account(1, currency="USD")
    b.rate("USD", "2025-02-01", "1.1")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "10", currency="USD")
    with pytest.raises(FxMissing) as info:
        Calculator(b.build())
    # Only a closed code and the date (LCE-I1), whatever the FxSeries put in its message.
    assert str(info.value) == "E_FX_MISSING on=2025-01-01"


def test_stale_and_implicit_prices() -> None:
    """No price before 2025-01-06: the buy's implicit price |amount|/|units| = 10.50 is used
    and flagged `unpriced`. The 2025-01-06 (Mon) price is stale after 5 business days."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    fund = b.instrument(1)
    other = b.instrument(2)
    b.price(fund, "2025-01-06", "11")
    b.move(acc, T.BUY, "2025-01-02", "-105", instrument=fund, units="10")
    b.move(acc, T.TRANSFER_IN, "2025-01-02", instrument=other, units="1")  # no price at all
    calc = Calculator(b.build())
    h = {x.instrument_id: x for x in calc.holdings(HOUSEHOLD, d("2025-01-03"))}
    assert (h[fund].price, h[fund].price_date, h[fund].value_base) == (
        D("10.5"),
        d("2025-01-02"),
        D(105),
    )
    assert h[fund].flags & Flag.UNPRICED
    assert h[other].value_base == 0
    assert h[other].flags & Flag.UNPRICED
    assert calc.price_on(fund, d("2025-01-13"))[2] == 0  # 5 business days: not yet stale
    assert calc.price_on(fund, d("2025-01-14"))[2] == Flag.STALE_PRICE
    assert Calculator(b.build(), stale_price_days=10).price_on(fund, d("2025-01-14"))[2] == 0


def test_implicit_price_fallbacks() -> None:
    """Implicit price from the movement price, from cost_override and in another currency."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    f1, f2, f3 = b.instrument(1), b.instrument(2), b.instrument(3, currency="USD")
    b.rate("USD", "2025-01-01", "2")
    b.move(acc, T.TRANSFER_IN, "2025-01-01", instrument=f1, units="2", price="7")
    b.move(acc, T.ADJUSTMENT, "2025-01-01", instrument=f2, units="4", cost_override="20")
    b.move(acc, T.BUY, "2025-01-01", "-30", instrument=f3, units="3")  # 30 EUR = 60 USD
    calc = Calculator(b.build())
    prices = {h.instrument_id: h.price for h in calc.holdings(HOUSEHOLD, d("2025-01-01"))}
    assert prices == {f1: D(7), f2: D(5), f3: D(20)}


# --------------------------------------------------------------------------- scopes


def _two_holders() -> Calculator:
    b = LedgerBuilder()
    joint = b.account(1, institution=1, shares={1: D("50.0000"), 2: D("50.0000")})
    own = b.account(2, institution=2, type="brokerage", shares={1: D("100.0000")})
    b.account(3, institution=2)  # no holder, no movements
    bond = b.instrument(1, asset_class="fixed_income")
    b.price(bond, "2025-01-01", "100")
    b.price(bond, "2025-01-02", "110")
    b.move(joint, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(own, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(own, T.BUY, "2025-01-01", "-1000", instrument=bond, units="10")
    b.move(own, T.SELL, "2025-01-02", "550", instrument=bond, units="-5")
    b.move(joint, T.TRANSFER_OUT, "2025-01-02", "-200", movement_id=50, peer=51)
    b.move(own, T.TRANSFER_IN, "2025-01-02", "200", movement_id=51, peer=50)
    return Calculator(b.build())


def test_holder_institution_and_asset_class_scopes() -> None:
    calc = _two_holders()
    h1, h2 = Scope(ScopeKind.HOLDER, 1), Scope(ScopeKind.HOLDER, 2)
    # Day 2 values: joint 800; own 200 + 550 + 5 x 110 = 1 300.
    assert one_day(calc, h1, "2025-01-02")[:3] == (D(1700), D(100), D(0))  # 0.5 x 800 + 1 300
    assert one_day(calc, h2, "2025-01-02")[:3] == (D(400), D(0), D(-100))
    inst2 = Scope(ScopeKind.INSTITUTION, 2)
    assert one_day(calc, inst2, "2025-01-02")[:3] == (D(1300), D(200), D(0))
    fixed = Scope(ScopeKind.ASSET_CLASS, "fixed_income")
    assert one_day(calc, fixed, "2025-01-02")[:3] == (D(550), D(0), D(-550))
    cash = Scope(ScopeKind.ASSET_CLASS, "cash")
    assert one_day(calc, cash, "2025-01-02")[:3] == (D(1550), D(550), D(0))
    # Realized gains weighted by the holder share: 550 - 500 = 50 for holder 1 only.
    [g] = calc.realized(h1, d("2025-01-01"), d("2025-01-31"))
    assert g.gain_base == D(50)
    assert calc.realized(h2, d("2025-01-01"), d("2025-01-31")) == []
    joint_half = [h for h in calc.holdings(h2, d("2025-01-02"))]
    assert [(h.account_id, h.value_base) for h in joint_half] == [(1, D(400))]
    assert calc.summary(h1, d("2025-01-02"), d("2025-01-02")).realized == D(50)
    half = calc.realized(Scope(ScopeKind.INSTITUTION, 2), d("2025-01-01"), d("2025-01-31"))
    assert len(half) == 1


def test_holder_share_scales_realized_gain() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage", shares={1: D("25.0000"), 2: D("75.0000")})
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "100")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=fund, units="10")
    b.move(acc, T.SELL, "2025-01-02", "120", instrument=fund, units="-10")
    calc = Calculator(b.build())
    [g] = calc.realized(Scope(ScopeKind.HOLDER, 1), d("2025-01-01"), d("2025-01-02"))
    assert (g.units, g.proceeds_base, g.cost_base, g.gain_base) == (D("2.5"), D(30), D(25), D(5))


@pytest.mark.parametrize(
    "scope",
    [
        Scope(ScopeKind.HOUSEHOLD, 1),
        Scope(ScopeKind.ACCOUNT, None),
        Scope(ScopeKind.ACCOUNT, True),
        Scope(ScopeKind.ASSET_CLASS, "crypto"),
        Scope(ScopeKind.INSTRUMENT, "1"),
    ],
)
def test_invalid_scopes_are_rejected(scope: Scope) -> None:
    calc = _two_holders()
    with pytest.raises(ValueError, match="invalid scope"):
        calc.daily(scope, d("2025-01-01"), d("2025-01-01"))


def test_summary_rejects_reversed_period_and_handles_empty_scope() -> None:
    calc = _two_holders()
    with pytest.raises(ValueError, match="end before start"):
        calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-01"))
    s = calc.summary(Scope(ScopeKind.ACCOUNT, 3), d("2025-01-01"), d("2025-12-31"))
    assert (s.value_end, s.twr, s.xirr, s.twr_annualized) == (D(0), D(0), None, D(0))
    assert calc.account_ids() == [1, 2, 3]
    assert calc.position_instruments(2) == [1]
    assert calc.lots(2, 1, date(2024, 12, 31)) == []


def test_calc_does_not_log(caplog: pytest.LogCaptureFixture) -> None:
    """LCE-I1: the engine emits no log records at all."""
    caplog.set_level("DEBUG")
    calc = _two_holders()
    calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-01-31"))
    assert caplog.records == []


@pytest.mark.parametrize(("in_day", "paired"), [("2025-01-08", True), ("2025-01-07", True),
                                                ("2025-01-06", False)])  # fmt: skip
def test_a_cash_entry_booked_before_its_exit_stays_paired(in_day: str, paired: bool) -> None:
    """0.1.0.dev10: the entry of a cash transfer up to 3 days before its exit is still a pair;
    the cash reaches the destination on the exit date."""
    b = LedgerBuilder()
    src, dst = b.account(1), b.account(2)
    b.move(src, T.CONTRIBUTION, "2025-01-01", "1000")
    b.move(src, T.TRANSFER_OUT, "2025-01-10", "-400", movement_id=20, peer=21)
    b.move(dst, T.TRANSFER_IN, in_day, "400", movement_id=21, peer=20)
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-20"))
    assert bool(s.flags & Flag.UNPAIRED_TRANSFER) is not paired
    if paired:
        assert s.net_flows == 0
        assert s.value_end == D("1000")
        assert one_day(calc, acc_scope(2), "2025-01-09")[0] == 0  # arrives with the exit
        assert one_day(calc, HOUSEHOLD, "2025-01-09")[0] == D("1000")  # not counted twice
        assert one_day(calc, acc_scope(2), "2025-01-10")[0] == D("400")
