"""Hand-calculated examples of SPEC 5.2, 5.4, 5.4 bis, 5.5 and 5.6, as exact-equality tests.

Every figure is invented and derived by hand in the SPEC; the derivation is repeated here.
"""

from __future__ import annotations

from datetime import date

from app.core.calc import Calculator, Flag, twr, xirr
from app.core.calc.model import DailyPoint, Lot
from app.core.calc.numeric import q
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


def scope_account(account_id: int) -> Scope:
    return Scope(ScopeKind.ACCOUNT, account_id)


# --------------------------------------------------------------------------- SPEC 5.2


def test_spec_5_2_purchase_from_settlement_account() -> None:
    """Current account C (own cash) and securities account S settled in C.

    Close of day 0: C = 1 000.00, S = 0. Day 1: buy 10 u at 50.00 in S (amount -500.00 charged
    to C's cash); the ETF closes day 1 at 51.00. Transfer C -> S, v = 500.00.

    Household: f = (1 - 1) x 500 = 0; V_0 = 1 000; V_1 = 500 + 510 = 1 010;
               r_1 = (1 010 - 1 000) / 1 000 = 1.00 %.
    S:         f = (1 - 0) x 500 = +500 (I_1); V_0 = 0; V_1 = 510;
               r_1 = (510 - 0 - 500) / (0 + 500) = 2.00 %.
    C:         f = (0 - 1) x 500 = -500 (O_1); V_0 = 1 000; V_1 = 500;
               r_1 = (500 - 1 000 + 500) / 1 000 = 0.00 %.
    """
    b = LedgerBuilder()
    c = b.account(1, type="current")
    s = b.account(2, type="brokerage", cash=False, settlement=c)
    etf = b.instrument(1)
    b.price(etf, "2025-01-01", "50.00")
    b.price(etf, "2025-01-02", "51.00")
    b.move(c, T.CONTRIBUTION, "2025-01-01", "1000.00")
    b.move(s, T.BUY, "2025-01-02", "-500.00", instrument=etf, units="10", price="50.00")
    calc = Calculator(b.build())
    day0, day1 = d("2025-01-01"), d("2025-01-02")

    expected = {
        HOUSEHOLD: (D("1000.00"), D("1010.00"), D(0), D(0), D("0.0100")),
        scope_account(s): (D(0), D("510.00"), D("500.00"), D(0), D("0.0200")),
        scope_account(c): (D("1000.00"), D("500.00"), D(0), D("-500.00"), D("0.0000")),
    }
    for scope, (v0, v1, inflow, outflow, r1) in expected.items():
        assert calc.value(scope, day0) == v0
        [point] = calc.daily(scope, day1, day1)
        assert (point.value, point.inflow, point.outflow) == (v1, inflow, outflow)
        assert q(twr([point], v0), 4) == r1


def test_spec_5_2_wrong_way_would_give_0_67_percent() -> None:
    """Summing S's inflow and C's outflow separately would give (1 010 - 1 000 - 500 + 500) /
    (1 000 + 500) = 0.67 %; the counterparty method gives 1.00 % because I_1 = O_1 = 0."""
    wrong = (D(1010) - D(1000) - D(500) + D(500)) / (D(1000) + D(500))
    assert q(wrong, 4) == D("0.0067")
    right = twr([DailyPoint(d("2025-01-02"), D(1010), D(0), D(0), D(0), 0)], D(1000))
    assert right == D("0.01")


# --------------------------------------------------------------------------- SPEC 5.4

FUND_A, FUND_B = 1, 2


def _spec_5_4_calculator() -> Calculator:
    """Fund A (QZ0000000017) and fund B (QZ0000000025), base EUR, fund account without cash."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    b.instrument(FUND_A)
    b.instrument(FUND_B)
    b.price(FUND_A, "2024-01-10", "10.00")
    b.price(FUND_B, "2024-01-10", "10.00")
    b.move(acc, T.BUY, "2024-01-10", "-1000.00", instrument=FUND_A, units="100", price="10.00")
    b.move(acc, T.BUY, "2024-06-10", "-600.00", instrument=FUND_A, units="50", price="12.00")
    b.move(acc, T.SELL, "2025-02-03", "450.00", instrument=FUND_A, units="-30", price="15.00")
    out = b.move(acc, T.TRANSFER_OUT, "2025-03-03", instrument=FUND_A, units="-90", price="16.00")
    inn = b.move(acc, T.TRANSFER_IN, "2025-03-05", instrument=FUND_B, units="144", price="10.00")
    b.pair(out, inn)
    b.move(acc, T.SELL, "2025-05-02", "1320.00", instrument=FUND_B, units="-120", price="11.00")
    return Calculator(b.build())


def test_spec_5_4_fifo_and_switch_lots() -> None:
    calc = _spec_5_4_calculator()
    acc = 1
    # 1: buy A 100 u at 10.00 -> L1 100 u / 1 000.00 / 2024-01-10
    assert calc.lots(acc, FUND_A, d("2024-01-10")) == [Lot(D("100"), D("1000.00"), d("2024-01-10"))]
    # 2: buy A 50 u at 12.00 -> L2 50 u / 600.00 / 2024-06-10
    assert calc.lots(acc, FUND_A, d("2024-06-10")) == [
        Lot(D("100"), D("1000.00"), d("2024-01-10")),
        Lot(D("50"), D("600.00"), d("2024-06-10")),
    ]
    # 3: sell A 30 u -> 30 u of L1, cost 1 000 x 30/100 = 300.00 -> L1 70 u / 700.00
    assert calc.lots(acc, FUND_A, d("2025-02-03")) == [
        Lot(D("70"), D("700.0000"), d("2024-01-10")),
        Lot(D("50"), D("600.00"), d("2024-06-10")),
    ]
    # 4: transfer_out A 90 u -> all of L1 and 20 u of L2 (600 x 20/50 = 240.00) -> L2 30 u / 360
    assert calc.lots(acc, FUND_A, d("2025-03-03")) == [Lot(D("30"), D("360.0000"), d("2024-06-10"))]
    assert calc.lots(acc, FUND_B, d("2025-03-04")) == []
    # 5: transfer_in B 144 u -> 144 x 70/90 = 112 u with 700.00; last 144 - 112 = 32 u, 240.00
    assert calc.lots(acc, FUND_B, d("2025-03-05")) == [
        Lot(D("112.00000000"), D("700.0000"), d("2024-01-10")),
        Lot(D("32.00000000"), D("240.0000"), d("2024-06-10")),
    ]
    # 6: sell B 120 u at 11.00 = 1 320.00 -> 112 u of L1' (700.00) + 8 u of L2' (240 x 8/32 =
    #    60.00) = 760.00; gain 560.00 -> L2' 24 u / 180.00 / 2024-06-10
    assert calc.lots(acc, FUND_B, d("2025-05-02")) == [
        Lot(D("24.00000000"), D("180.0000"), d("2024-06-10"))
    ]


def test_spec_5_4_realized_gains_and_cost_identity() -> None:
    calc = _spec_5_4_calculator()
    gains = calc.realized(HOUSEHOLD, d("2024-01-01"), d("2025-12-31"))
    sell_a = [g for g in gains if g.instrument_id == FUND_A]
    sell_b = [g for g in gains if g.instrument_id == FUND_B]
    assert [(g.units, g.cost_base, g.proceeds_base, g.gain_base) for g in sell_a] == [
        (D("30"), D("300.0000"), D("450.00"), D("150.0000"))
    ]
    assert sum(g.cost_base for g in sell_b) == D("760.00")
    assert sum(g.gain_base for g in sell_b) == D("560.00")
    # Proceeds split pro rata by units: 1 320 x 112/120 = 1 232.00; the rest 88.00.
    assert [(g.units, g.proceeds_base, g.acquired_on) for g in sell_b] == [
        (D("112"), D("1232.0000"), d("2024-01-10")),
        (D("8"), D("88.0000"), d("2024-06-10")),
    ]
    # The switch realizes nothing and B keeps the 2024 acquisition dates.
    summary = calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-12-31"))
    assert summary.realized == D("710.00")  # 150 + 560
    # Cost identity: contributed 1 600.00 = realized (300 + 760) + withdrawn 0 + live (360 + 180)
    events = calc.lot_events
    contributed = sum(e.cost_base for e in events if e.category == "contributed")
    realized = sum(e.cost_base for e in events if e.category == "realized")
    withdrawn = sum(e.cost_base for e in events if e.category == "withdrawn")
    end = d("2025-12-31")
    live = sum(lot.cost_base for i in (FUND_A, FUND_B) for lot in calc.lots(1, i, end))
    assert (contributed, realized, withdrawn, live) == (D(1600), D(1060), D(0), D(540))
    assert contributed == realized + withdrawn + live


def test_spec_5_4_switch_in_transit_value() -> None:
    """Between 2025-03-03 and 2025-03-04 the 1 440.00 (90 u x 16.00) belong to B, in transit."""
    calc = _spec_5_4_calculator()
    for day in ("2025-03-03", "2025-03-04"):
        rows = [h for h in calc.holdings(HOUSEHOLD, d(day)) if h.units is None]
        assert [(h.instrument_id, h.value_base, h.cost_base) for h in rows] == [
            (FUND_B, D("1440.00"), D("940.0000"))
        ]
    assert not [h for h in calc.holdings(HOUSEHOLD, d("2025-03-05")) if h.units is None]
    # The switch is internal to the household and to the account: no flows on any day.
    for scope in (HOUSEHOLD, scope_account(1)):
        points = calc.daily(scope, d("2025-03-01"), d("2025-03-06"))
        assert all(p.inflow == 0 and p.outflow == 0 for p in points)
    # For the instrument scopes it is an outflow of A and an inflow of B on the exit day.
    [a] = calc.daily(Scope(ScopeKind.INSTRUMENT, FUND_A), d("2025-03-03"), d("2025-03-03"))
    [b] = calc.daily(Scope(ScopeKind.INSTRUMENT, FUND_B), d("2025-03-03"), d("2025-03-03"))
    assert (a.outflow, b.inflow, b.value) == (D("-1440.00"), D("1440.00"), D("1440.00"))


# --------------------------------------------------------------------------- SPEC 5.4 bis


def test_spec_5_4_bis_income_taxes_fees() -> None:
    """Dividend gross 100.00 with withholding 19.00 (amount 81.00, tax 19.00), custody fee
    -5.00, fee refund +2.00, buy with amount -1 001.50 and fee 1.50.

    income_gross = 100.00; taxes = 19.00; fees = 5.00 - 2.00 = 3.00;
    income_net = 100.00 - 19.00 - 3.00 = 78.00; trading_costs = 1.50.
    """
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    etf = b.instrument(1)
    b.price(etf, "2025-01-01", "10.00")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "2000.00")
    b.move(
        acc, T.BUY, "2025-01-02", "-1001.50", instrument=etf, units="100", price="10.00", fee="1.50"
    )
    b.move(acc, T.DIVIDEND, "2025-03-01", "81.00", instrument=etf, tax="19.00")
    b.move(acc, T.FEE, "2025-04-01", "-5.00")
    b.move(acc, T.FEE, "2025-05-01", "2.00")
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-01"), d("2025-12-31"))
    assert (s.income_gross, s.taxes, s.fees, s.income_net, s.trading_costs) == (
        D("100.00"),
        D("19.00"),
        D("3.00"),
        D("78.00"),
        D("1.50"),
    )
    # The same figures for the account scope; the instrument only sees its dividend and buy.
    a = calc.summary(scope_account(acc), d("2025-01-01"), d("2025-12-31"))
    assert (a.income_gross, a.taxes, a.fees, a.trading_costs) == (
        D("100.00"),
        D("19.00"),
        D("3.00"),
        D("1.50"),
    )
    i = calc.summary(Scope(ScopeKind.INSTRUMENT, etf), d("2025-01-01"), d("2025-12-31"))
    assert (i.income_gross, i.taxes, i.fees, i.trading_costs) == (
        D("100.00"),
        D("19.00"),
        D(0),
        D("1.50"),
    )


# --------------------------------------------------------------------------- SPEC 5.5


def test_spec_5_5_twr_points() -> None:
    """Day 1: V_0 1 000, I 500, V 1 560 -> r = (1 560 - 1 000 - 500) / 1 500 = 0.04.
    Day 2: V_1 1 560, O -200, V 1 340 -> r = (1 340 - 1 560 + 200) / 1 560 = -0.0128205128...
    TWR = 1.04 x (1 540 / 1 560) - 1 = 1 601.6 / 1 560 - 1 = 0.0266666667 (2.67 %)."""
    points = [
        DailyPoint(d("2025-01-02"), D("1560.00"), D("500.00"), D(0), D(0), 0),
        DailyPoint(d("2025-01-03"), D("1340.00"), D(0), D("-200.00"), D(0), 0),
    ]
    assert q(twr(points, D("1000.00")), 10) == D("0.0266666667")


def test_spec_5_5_twr_from_a_ledger() -> None:
    """The same days produced by movements: 100 u bought at 10.00 with 1 000.00 on day 0;
    day 1: contribution 500.00 and price 10.60 (V = 500 + 1 060 = 1 560); day 2: withdrawal
    200.00 and price 10.40 (V = 300 + 1 040 = 1 340)."""
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    etf = b.instrument(1)
    b.price(etf, "2025-01-01", "10.00")
    b.price(etf, "2025-01-02", "10.60")
    b.price(etf, "2025-01-03", "10.40")
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "1000.00")
    b.move(acc, T.BUY, "2025-01-01", "-1000.00", instrument=etf, units="100", price="10.00")
    b.move(acc, T.CONTRIBUTION, "2025-01-02", "500.00")
    b.move(acc, T.WITHDRAWAL, "2025-01-03", "-200.00")
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-03"))
    assert (s.value_start, s.value_end, s.net_flows) == (D("1000.00"), D("1340.00"), D("300.00"))
    assert s.gain == D("40.00")
    assert q(s.twr, 10) == D("0.0266666667")
    assert s.twr_annualized is None
    assert s.flags == 0


# --------------------------------------------------------------------------- SPEC 5.6


def test_spec_5_6_xirr() -> None:
    """-1 000.00 on 2025-01-01, -1 000.00 on 2026-01-01 (365 days) and +2 310.00 on 2027-01-01
    (730 days). With v = 1/(1+x): 2 310 v^2 - 1 000 v - 1 000 = 0 -> v = 4 200 / 4 620 = 1/1.1
    -> x = 0.10. Check: 1 000 x 1.1^2 + 1 000 x 1.1 = 1 210 + 1 100 = 2 310."""
    flows = [
        (date(2025, 1, 1), D("-1000.00")),
        (date(2026, 1, 1), D("-1000.00")),
        (date(2027, 1, 1), D("2310.00")),
    ]
    assert q(xirr(flows), 10) == D("0.1000000000")


def test_flags_are_stable_bits() -> None:
    """The bit values are part of the daily_account_value cache format."""
    assert [int(f) for f in Flag if f] == [1, 2, 4, 8, 16, 32]
