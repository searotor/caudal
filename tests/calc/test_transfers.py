"""Securities transfer groups, one to many and many to one (SPEC 6.8.6, 6.8.7; criteria T3, T4).

Every figure is invented and calculated by hand; the derivation is written next to each case
(the examples T-A, T-B, T-C and T-E of SPEC 6.8.6 and the transit values of 6.8.7). Equalities
are exact: units at 8 decimals, costs at 4, never a tolerance.

Notation (SPEC 6.8.6): fragments F_j = (t_j units, c_j cost, d_j date) of the transfer_out;
weights w_i of the multiple side in ordinal order, W = Σ w, C_i = w_1 + … + w_i.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.calc import Calculator, Fragment, NegativeUnits
from app.core.calc.cashflow import (
    CashflowCalculator,
    add_months,
    cashflow_rows_from_ledger,
    exact_context,
    month_end,
    wealth_bridge,
)
from app.core.calc.model import CategoryInfo, Ledger, Lot
from app.core.calc.numeric import q
from app.core.calc.transfers import (
    W_TRANSFER_GROUP_INVALID,
    TransferGroup,
    insert_by_date,
    merge_many_to_one,
    split_by_weights,
    split_one_to_many,
)
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
ACC, ACC2, BANK = 10, 11, 1
FUND_A, FUND_B, FUND_C, FUND_D = 1, 2, 3, 4


def account(account_id: int) -> Scope:
    return Scope(ScopeKind.ACCOUNT, account_id)


def assert_exact_lots(lots: list[Lot], expected: list[tuple[str, str, str]]) -> None:
    """Same lots, units with at most 8 decimals and cost with at most 4 (SPEC 4.1)."""
    got = [(lot.units, lot.cost_base, lot.acquired_on) for lot in lots]
    assert got == [(D(u), D(c), d(on)) for u, c, on in expected]
    for lot in lots:
        assert q(lot.units, 8) == lot.units
        assert q(lot.cost_base, 4) == lot.cost_base


def with_groups(ledger: Ledger, *groups: TransferGroup) -> Ledger:
    return replace(ledger, transfer_groups=list(groups))


# ------------------------------------------------------------------ pure functions (6.8.6)

# T-A fragments: L1 whole, L2 whole and 20 u of L3 (800 × 20 / 50 = 320.00).
FRAGS_TA = [
    Fragment(D("40"), D("400.00"), d("2023-02-01")),
    Fragment(D("60"), D("900.00"), d("2023-09-01")),
    Fragment(D("20"), D("320.0000"), d("2024-03-01")),
]


def test_split_by_weights_cumulative_rounding() -> None:
    # T-A, F1 (400.00) by weights 1 080 / 630 / 450 (W = 2 160; C = 1 080, 1 710, 2 160):
    # q(400 × 1 080 / 2 160) = 200.0000; q(400 × 1 710 / 2 160) = q(316.666…) = 316.6667,
    # minus 200 = 116.6667; the last takes the rest 400 − 316.6667 = 83.3333.
    weights = [D("1080.00"), D("630.00"), D("450.00")]
    assert split_by_weights(D("400.00"), weights) == [D("200"), D("116.6667"), D("83.3333")]
    # T-E: 900 × 600 / 995 = 542.71356… → 542.7136; the rest 357.2864.
    assert split_by_weights(D("900.00"), [D("600.00"), D("395.00")]) == [
        D("542.7136"),
        D("357.2864"),
    ]
    # A total with more decimals than the scale (an unquantized market value): Σ is the total.
    parts = split_by_weights(D("100.000001"), [D(1), D(1), D(1)])
    assert parts == [D("33.3333"), D("33.3334"), D("33.333301")]
    assert sum(parts) == D("100.000001")
    # Units scale (N to 1): 30 by 150 / 450 → 7.5 and 22.5.
    assert split_by_weights(D("30"), [D(150), D(450)], 8) == [D("7.5"), D("22.5")]
    with pytest.raises(ValueError, match="E_GROUP_WEIGHT"):
        split_by_weights(D(1), [D(1), D(0)])
    with pytest.raises(ValueError, match="E_GROUP_NO_WEIGHTS"):
        split_by_weights(D(1), [])


def test_t_a_split_one_to_many_by_hand() -> None:
    """T-A: B 60 u (1 080.00), C 30 u (630.00), D 45 u (450.00); u_out = 120.

    Costs (table of 6.8.6): B 200.0000 / 450.0000 / 160.0000 = 810.0000; C 116.6667 / 262.5000 /
    93.3333 = 472.5000; D 83.3333 / 187.5000 / 66.6667 = 337.5000. Units: B 60 × 40/120 = 20,
    60 × 60/120 = 30, rest 10; C 10, 15, 5; D 15, 22.5, 7.5.
    """
    ins = [(D(60), D("1080.00")), (D(30), D("630.00")), (D(45), D("450.00"))]
    got = split_one_to_many(FRAGS_TA, ins, D(120))
    f1, f2, f3 = d("2023-02-01"), d("2023-09-01"), d("2024-03-01")
    assert got == [
        [(D(20), D("200.0000"), f1), (D(30), D("450.0000"), f2), (D(10), D("160.0000"), f3)],
        [(D(10), D("116.6667"), f1), (D(15), D("262.5000"), f2), (D(5), D("93.3333"), f3)],
        [(D(15), D("83.3333"), f1), (D("22.5"), D("187.5000"), f2), (D("7.5"), D("66.6667"), f3)],
    ]
    totals = [sum(c for _, c, _ in lots) for lots in got]
    assert totals == [D("810.0000"), D("472.5000"), D("337.5000")]
    assert sum(totals) == D("1620.00")  # = cost consumed; each total is 1 620 × w_i / W


def test_t_b_split_one_to_many_same_fund_by_hand() -> None:
    """T-B: i1 50 u (900.00), i2 40 u (720.00), i3 30 u (540.00); C_1 = 900, C_2 = 1 620.

    i1: q(400 × 900 / 2 160) = 166.6667, q(900 × 900 / 2 160) = 375, q(320 × 900 / 2 160) =
    133.3333. i2: q(400 × 1 620 / 2 160) − i1 = 300 − 166.6667 = 133.3333, 675 − 375 = 300,
    240 − 133.3333 = 106.6667. i3: the rest 100, 225, 80.
    Units: i1 q(50 × 40/120) = 16.66666667, 25, rest 50 − 41.66666667 = 8.33333333;
    i2 13.33333333, 20, 6.66666667; i3 10, 15, 5.
    """
    ins = [(D(50), D("900.00")), (D(40), D("720.00")), (D(30), D("540.00"))]
    got = split_one_to_many(FRAGS_TA, ins, D(120))
    assert [[(u, c) for u, c, _ in lots] for lots in got] == [
        [(D("16.66666667"), D("166.6667")), (D(25), D(375)), (D("8.33333333"), D("133.3333"))],
        [(D("13.33333333"), D("133.3333")), (D(20), D(300)), (D("6.66666667"), D("106.6667"))],
        [(D(10), D(100)), (D(15), D(225)), (D(5), D(80))],
    ]


def test_t_c_merge_many_to_one_by_hand() -> None:
    """T-C: P 10 u / 100.00 / 2022-05-02 (w 150); Q 4 u / 300.00 / 2021-01-04 and 1 u / 80.00 /
    2023-07-03 (w 450); R receives 30 u. u'_P = q(30 × 150 / 600) = 7.5; u'_Q = 30 − 7.5 = 22.5;
    in Q q(22.5 × 4/5) = 18 and the rest 4.5. Ordered by date."""
    p = [Fragment(D(10), D("100.00"), d("2022-05-02"))]
    qf = [
        Fragment(D(4), D("300.00"), d("2021-01-04")),
        Fragment(D(1), D("80.0000"), d("2023-07-03")),
    ]
    got = merge_many_to_one([(D(10), D(150), p), (D(5), D(450), qf)], D(30))
    assert got == [
        (D(18), D("300.00"), d("2021-01-04")),
        (D("7.5"), D("100.00"), d("2022-05-02")),
        (D("4.5"), D("80.0000"), d("2023-07-03")),
    ]
    assert sum(c for _, c, _ in got) == D("480.00")


def test_insert_by_date_is_stable() -> None:
    queue = [Lot(D(1), D(1), d("2023-01-01")), Lot(D(2), D(2), d("2024-01-01"))]
    new = [
        Lot(D(3), D(3), d("2023-01-01")),
        Lot(D(4), D(4), d("2023-06-01")),
        Lot(D(5), D(5), d("2023-01-01")),
        Lot(D(6), D(6), d("2025-01-01")),
    ]
    insert_by_date(queue, new)
    # Behind every lot with a date <= its own: equal dates keep the order (1, 3, 5).
    assert [lot.units for lot in queue] == [D(1), D(3), D(5), D(4), D(2), D(6)]


# ------------------------------------------------------------------ the engine: T-A

OUT_DAY = "2025-04-07"


def _source_a(b: LedgerBuilder) -> None:
    """Fund account without cash (EXTERIOR); lots of A: L1 40 u / 400.00 / 2023-02-01, L2 60 u /
    900.00 / 2023-09-01, L3 50 u / 800.00 / 2024-03-01."""
    b.account(ACC, type="fund_account", cash=False)
    for fund in (FUND_A, FUND_B, FUND_C, FUND_D):
        b.instrument(fund)
    b.move(ACC, T.BUY, "2023-02-01", "-400.00", instrument=FUND_A, units="40", price="10")
    b.move(ACC, T.BUY, "2023-09-01", "-900.00", instrument=FUND_A, units="60", price="15")
    b.move(ACC, T.BUY, "2024-03-01", "-800.00", instrument=FUND_A, units="50", price="16")
    # A at 18.00 on the exit day: m = 120 × 18 = 2 160.00 (SPEC 6.8.7). B, C and D priced so
    # that each arrives with the value of its weight: 60 × 18 = 1 080, 30 × 21 = 630, 45 × 10.
    b.price(FUND_A, "2025-04-01", "18.00")
    b.price(FUND_B, "2025-04-01", "18.00")
    b.price(FUND_C, "2025-04-01", "21.00")
    b.price(FUND_D, "2025-04-01", "10.00")


def _t_a(d_account: int = ACC) -> tuple[Ledger, Ledger, tuple[int, int, int, int]]:
    """T-A ledger with the group, and the reference ledger without the four transfers."""
    b = LedgerBuilder()
    _source_a(b)
    if d_account != ACC:
        b.account(d_account, type="fund_account", cash=False)
    reference = b.build()
    out = b.move(ACC, T.TRANSFER_OUT, OUT_DAY, instrument=FUND_A, units="-120")
    ib = b.move(ACC, T.TRANSFER_IN, "2025-04-08", instrument=FUND_B, units="60")
    ic = b.move(ACC, T.TRANSFER_IN, "2025-04-09", instrument=FUND_C, units="30")
    id_ = b.move(d_account, T.TRANSFER_IN, "2025-04-09", instrument=FUND_D, units="45")
    group = TransferGroup(
        1, "one_to_many", out, ((ib, D("1080.00")), (ic, D("630.00")), (id_, D("450.00")))
    )
    return with_groups(b.build(), group), reference, (out, ib, ic, id_)


def test_t_a_lots_in_the_engine() -> None:
    ledger, _, _ = _t_a()
    calc = Calculator(ledger)
    assert calc.warnings == []
    assert calc.errors == []
    end = d("2025-12-31")
    # A keeps 30 u / 480.00 / 2024-03-01 (800 − 320).
    assert_exact_lots(calc.lots(ACC, FUND_A, end), [("30", "480.0000", "2024-03-01")])
    dates = ("2023-02-01", "2023-09-01", "2024-03-01")
    expected = {
        FUND_B: [("20", "200.0000"), ("30", "450.0000"), ("10", "160.0000")],
        FUND_C: [("10", "116.6667"), ("15", "262.5000"), ("5", "93.3333")],
        FUND_D: [("15", "83.3333"), ("22.5", "187.5000"), ("7.5", "66.6667")],
    }
    for fund, rows in expected.items():
        lots = [(u, c, on) for (u, c), on in zip(rows, dates, strict=True)]
        assert_exact_lots(calc.lots(ACC, fund, end), lots)
    # Cost identity: received 810 + 472.5 + 337.5 = 1 620.00 = consumed; no realized gain.
    received = sum(
        e.cost_base for e in calc.lot_events if e.kind == "create" and e.category == "transfer"
    )
    consumed = sum(
        e.cost_base for e in calc.lot_events if e.kind == "consume" and e.category == "transfer"
    )
    assert received == consumed == D("1620.00")
    assert calc.realized(HOUSEHOLD, d("2023-01-01"), end) == []


def test_t_a_transit_values_and_legs() -> None:
    """SPEC 6.8.7: m = 2 160.00; m_B = q(2 160 × 1 080 / 2 160) = 1 080.00, m_C = q(2 160 ×
    1 710 / 2 160) − 1 080 = 630.00, m_D = 2 160 − 1 710 = 450.00. B is in transit on 04-07; C
    and D on 04-07 and 04-08 (until the day before each arrival)."""
    ledger, _, (out, *_) = _t_a()
    calc = Calculator(ledger)
    legs = calc.legs_on(d(OUT_DAY))
    assert [(leg.dst.instrument_id if leg.dst else None, leg.value) for leg in legs] == [
        (FUND_B, D("1080.00")),
        (FUND_C, D("630.00")),
        (FUND_D, D("450.00")),
    ]
    assert all(leg.movement_id == out for leg in legs)

    def transit(day: str) -> list[tuple[int | None, Decimal, Decimal | None]]:
        rows = [h for h in calc.holdings(HOUSEHOLD, d(day)) if h.units is None]
        return [(h.instrument_id, h.value_base, h.cost_base) for h in rows]

    assert transit("2025-04-07") == [
        (FUND_B, D("1080.00"), D("810.0000")),
        (FUND_C, D("630.00"), D("472.5000")),
        (FUND_D, D("450.00"), D("337.5000")),
    ]
    assert transit("2025-04-08") == [
        (FUND_C, D("630.00"), D("472.5000")),
        (FUND_D, D("450.00"), D("337.5000")),
    ]
    assert transit("2025-04-09") == []


def test_t4_group_creates_no_household_flows() -> None:
    """T4: against the reference without the four transfers, I_d and O_d do not change and the
    value only changes by the value in transit (here 0: the destinations arrive with the value of
    their weights, so V is 2 700.00 = 150 × 18 every day of April in both)."""
    ledger, reference, _ = _t_a()
    calc, ref = Calculator(ledger), Calculator(reference)
    start, end = d("2023-01-01"), d("2025-06-30")
    with_group, without = calc.daily(HOUSEHOLD, start, end), ref.daily(HOUSEHOLD, start, end)
    assert [(p.on, p.inflow, p.outflow) for p in with_group] == [
        (p.on, p.inflow, p.outflow) for p in without
    ]
    assert [p.value for p in with_group] == [p.value for p in without]
    april = calc.daily(HOUSEHOLD, d("2025-04-06"), d("2025-04-10"))
    assert [p.value for p in april] == [D("2700.00")] * 5
    # Same TWR and XIRR as if nothing had moved.
    s1 = calc.summary(HOUSEHOLD, d("2025-01-01"), end)
    s2 = ref.summary(HOUSEHOLD, d("2025-01-01"), end)
    assert (s1.twr, s1.xirr, s1.net_flows, s1.realized) == (s2.twr, s2.xirr, s2.net_flows, D(0))


def test_t4_without_the_group_the_legs_would_be_external() -> None:
    """The same movements without the group are unpaired: 2 160 out and 2 160 back in later."""
    ledger, _, _ = _t_a()
    calc = Calculator(replace(ledger, transfer_groups=[]))
    [p] = calc.daily(HOUSEHOLD, d(OUT_DAY), d(OUT_DAY))
    assert p.outflow == D("-2160.00")


def test_t4_partial_scope_legs_crossing_the_boundary_are_flows() -> None:
    """D lives in another account: for account 10 the leg to D (450.00) is an outflow on the
    exit day, and for account 11 an inflow on the same day (in transit until 04-09)."""
    ledger, _, _ = _t_a(d_account=ACC2)
    calc = Calculator(ledger)
    [a] = calc.daily(account(ACC), d(OUT_DAY), d(OUT_DAY))
    [b] = calc.daily(account(ACC2), d(OUT_DAY), d(OUT_DAY))
    assert (a.inflow, a.outflow) == (D(0), D("-450.00"))
    assert (b.inflow, b.outflow, b.value) == (D("450.00"), D(0), D("450.00"))
    [h] = calc.daily(HOUSEHOLD, d(OUT_DAY), d(OUT_DAY))
    assert (h.inflow, h.outflow) == (D(0), D(0))
    # Instrument scope: an outflow of A and inflows of B, C and D on the exit day.
    [ia] = calc.daily(Scope(ScopeKind.INSTRUMENT, FUND_A), d(OUT_DAY), d(OUT_DAY))
    assert ia.outflow == D("-2160.00")


def test_t4_wealth_bridge_exact_every_month() -> None:
    """ΔV = S + R + X exactly in every month, with the buys paid from a current account."""
    b = LedgerBuilder()
    b.account(BANK)  # current account with its own cash
    b.account(ACC, type="fund_account", cash=False, settlement=BANK)
    for fund in (FUND_A, FUND_B, FUND_C, FUND_D):
        b.instrument(fund)
    b.move(BANK, T.CONTRIBUTION, "2023-01-15", "5000.00")
    b.move(ACC, T.BUY, "2023-02-01", "-400.00", instrument=FUND_A, units="40", price="10")
    b.move(ACC, T.BUY, "2023-09-01", "-900.00", instrument=FUND_A, units="60", price="15")
    b.move(ACC, T.BUY, "2024-03-01", "-800.00", instrument=FUND_A, units="50", price="16")
    b.price(FUND_A, "2025-03-01", "17.00")
    b.price(FUND_A, "2025-04-01", "18.00")
    b.price(FUND_B, "2025-04-30", "18.50")
    b.price(FUND_C, "2025-04-30", "20.00")
    b.price(FUND_D, "2025-04-30", "10.40")
    out = b.move(ACC, T.TRANSFER_OUT, "2025-04-29", instrument=FUND_A, units="-120")
    ib = b.move(ACC, T.TRANSFER_IN, "2025-05-02", instrument=FUND_B, units="60")
    ic = b.move(ACC, T.TRANSFER_IN, "2025-05-02", instrument=FUND_C, units="30")
    id_ = b.move(ACC, T.TRANSFER_IN, "2025-05-06", instrument=FUND_D, units="45")
    group = TransferGroup(
        7, "one_to_many", out, ((ib, D("1080.00")), (ic, D("630.00")), (id_, D("450.00")))
    )
    ledger = with_groups(b.build(), group)
    calc = Calculator(ledger)
    cats = {1: CategoryInfo(1, None, "income")}
    rows = cashflow_rows_from_ledger(ledger, {1: 1})
    cash = CashflowCalculator(rows, cats, [])
    month = date(2023, 1, 1)
    while month <= date(2025, 7, 1):
        stats = cash.month(month)
        perf = calc.summary(HOUSEHOLD, month, month_end(month))
        bridge = wealth_bridge(stats, perf)
        with exact_context():
            assert bridge.delta_value == bridge.savings + bridge.returns + bridge.other
        if month in (date(2025, 4, 1), date(2025, 5, 1)):
            assert perf.net_flows == 0
            assert bridge.other == 0
        month = add_months(month, 1)


# ------------------------------------------------------------------ the engine: T-B


def _t_b(sell: bool = True) -> Calculator:
    b = LedgerBuilder()
    _source_a(b)
    out = b.move(ACC, T.TRANSFER_OUT, OUT_DAY, instrument=FUND_A, units="-120")
    i1 = b.move(ACC, T.TRANSFER_IN, "2025-04-08", instrument=FUND_B, units="50")
    i2 = b.move(ACC, T.TRANSFER_IN, "2025-04-08", instrument=FUND_B, units="40")
    i3 = b.move(ACC, T.TRANSFER_IN, "2025-04-08", instrument=FUND_B, units="30")
    if sell:
        b.move(ACC, T.SELL, "2025-05-02", "1000.00", instrument=FUND_B, units="-50", price="20")
    group = TransferGroup(
        3, "one_to_many", out, ((i1, D("900.00")), (i2, D("720.00")), (i3, D("540.00")))
    )
    return Calculator(with_groups(b.build(), group))


def test_t_b_same_fund_queue_by_date() -> None:
    """T-B: B's FIFO queue by date: 2023-02-01 → 16.66666667 / 166.6667, 13.33333333 / 133.3333,
    10 / 100 (Σ 40 u / 400.00); 2023-09-01 → 25 / 375, 20 / 300, 15 / 225 (Σ 60 u / 900.00);
    2024-03-01 → 8.33333333 / 133.3333, 6.66666667 / 106.6667, 5 / 80 (Σ 20 u / 320.00)."""
    calc = _t_b(sell=False)
    assert_exact_lots(
        calc.lots(ACC, FUND_B, d("2025-04-30")),
        [
            ("16.66666667", "166.6667", "2023-02-01"),
            ("13.33333333", "133.3333", "2023-02-01"),
            ("10", "100.0000", "2023-02-01"),
            ("25", "375.0000", "2023-09-01"),
            ("20", "300.0000", "2023-09-01"),
            ("15", "225.0000", "2023-09-01"),
            ("8.33333333", "133.3333", "2024-03-01"),
            ("6.66666667", "106.6667", "2024-03-01"),
            ("5", "80.0000", "2024-03-01"),
        ],
    )


def test_t_b_later_sale_costs_550() -> None:
    """A sale of 50 u of B takes the three lots of 2023-02-01 (40 u, 400.00) and 10 u of the first
    of 2023-09-01 (375 × 10 / 25 = 150.00): cost 550.00, gain 1 000 − 550 = 450.00. Appending by
    entry would have taken the three lots of i1 (675.00)."""
    calc = _t_b()
    gains = calc.realized(HOUSEHOLD, d("2025-05-01"), d("2025-05-31"))
    assert sum(g.cost_base for g in gains) == D("550.00")
    assert sum(g.gain_base for g in gains) == D("450.00")
    assert [(g.units, g.cost_base, g.acquired_on) for g in gains] == [
        (D("16.66666667"), D("166.6667"), d("2023-02-01")),
        (D("13.33333333"), D("133.3333"), d("2023-02-01")),
        (D("10"), D("100.0000"), d("2023-02-01")),
        (D("10"), D("150.0000"), d("2023-09-01")),
    ]
    assert_exact_lots(
        calc.lots(ACC, FUND_B, d("2025-05-02"))[:2],
        [("15", "225.0000", "2023-09-01"), ("20", "300.0000", "2023-09-01")],
    )


# ------------------------------------------------------------------ the engine: T-C and T-E


def test_t_c_many_to_one_in_the_engine() -> None:
    """T-C: P sells all 10 u (w 150.00); Q sends 5 u (w 450.00) consuming 4 u / 300.00 and 1 u
    of its 6 u / 480.00 lot (480 × 1/6 = 80.00), keeping 5 u / 400.00. R receives 30 u: 18 u /
    300.00 / 2021-01-04; 7.5 u / 100.00 / 2022-05-02; 4.5 u / 80.00 / 2023-07-03 (480.00)."""
    p_fund, q_fund, r_fund = 5, 6, 7
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    for fund in (p_fund, q_fund, r_fund):
        b.instrument(fund)
    b.move(ACC, T.BUY, "2021-01-04", "-300.00", instrument=q_fund, units="4", price="75")
    b.move(ACC, T.BUY, "2022-05-02", "-100.00", instrument=p_fund, units="10", price="10")
    b.move(ACC, T.BUY, "2023-07-03", "-480.00", instrument=q_fund, units="6", price="80")
    out_p = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=p_fund, units="-10")
    out_q = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=q_fund, units="-5")
    inn = b.move(ACC, T.TRANSFER_IN, "2025-06-04", instrument=r_fund, units="30")
    group = TransferGroup(4, "many_to_one", inn, ((out_p, D("150.00")), (out_q, D("450.00"))))
    calc = Calculator(with_groups(b.build(), group))
    assert calc.warnings == []
    assert calc.errors == []
    end = d("2025-12-31")
    assert_exact_lots(calc.lots(ACC, q_fund, end), [("5", "400.0000", "2023-07-03")])
    assert calc.lots(ACC, p_fund, end) == []
    assert_exact_lots(
        calc.lots(ACC, r_fund, end),
        [
            ("18", "300.00", "2021-01-04"),
            ("7.5", "100.00", "2022-05-02"),
            ("4.5", "80.0000", "2023-07-03"),
        ],
    )
    # Legs: each out to R with its own value (implicit price: P 10.00 → 100, Q 80.00 → 400).
    legs = calc.legs_on(d("2025-06-02"))
    assert sorted(
        (leg.movement_id, leg.dst.instrument_id if leg.dst else None) for leg in legs
    ) == [
        (out_p, r_fund),
        (out_q, r_fund),
    ]
    [h] = calc.daily(HOUSEHOLD, d("2025-06-02"), d("2025-06-02"))
    assert (h.inflow, h.outflow) == (D(0), D(0))


def test_t_e_cross_currency_with_residual() -> None:
    """T-E: an out of a USD fund, declared 1 100.00 USD → 1 000.00 EUR at 1.1000; two EUR
    entries of 600.00 and 395.00 (Δ = −5.00 EUR, informative only). Cost moved 900.00 EUR
    (bought for 990.00 USD = 900.00 EUR): first q(900 × 600 / 995) = 542.7136, second 357.2864.
    Nothing is realized. The market value of the out (100 u × 11.00 USD / 1.1 = 1 000.00 EUR)
    splits by the same weights: q(1 000 × 600 / 995) = q(603.0150…) = 603.0151, rest 396.9849."""
    usd_fund, e1, e2 = 8, 9, 10
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(usd_fund, currency="USD")
    b.instrument(e1)
    b.instrument(e2)
    b.rate("USD", "2024-01-10", "1.1000")
    b.price(usd_fund, "2025-09-01", "11.00")
    b.move(
        ACC,
        T.BUY,
        "2024-01-10",
        "-990.00",
        instrument=usd_fund,
        units="100",
        price="9.90",
        currency="USD",
        amount_base="-900.00",
    )
    out = b.move(
        ACC, T.TRANSFER_OUT, "2025-09-01", instrument=usd_fund, units="-100", currency="USD"
    )
    i1 = b.move(ACC, T.TRANSFER_IN, "2025-09-03", instrument=e1, units="60")
    i2 = b.move(ACC, T.TRANSFER_IN, "2025-09-03", instrument=e2, units="39.5")
    group = TransferGroup(5, "one_to_many", out, ((i1, D("600.00")), (i2, D("395.00"))))
    calc = Calculator(with_groups(b.build(), group))
    end = d("2025-12-31")
    assert_exact_lots(calc.lots(ACC, e1, end), [("60", "542.7136", "2024-01-10")])
    assert_exact_lots(calc.lots(ACC, e2, end), [("39.5", "357.2864", "2024-01-10")])
    assert calc.realized(HOUSEHOLD, d("2024-01-01"), end) == []
    legs = calc.legs_on(d("2025-09-01"))
    assert [leg.value for leg in legs] == [D("603.0151"), D("396.9849")]
    assert sum(leg.value for leg in legs) == D("1000.00")


# ------------------------------------------------------------------ pairs: insertion by date


def test_pair_received_lots_go_by_acquisition_date() -> None:
    """A pair into a fund that already holds a newer lot: the received lot (2023-01-10) goes in
    front of it (2024-05-01), so a later sale takes the transferred units first. Hand case:
    A 10 u / 100.00 / 2023-01-10 → B 20 u; B already had 5 u / 150.00 / 2024-05-01. Sale of
    20 u of B takes the 20 received units (100.00), not 5 u of the newer lot (150.00) first."""
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    b.instrument(FUND_A)
    b.instrument(FUND_B)
    b.move(ACC, T.BUY, "2023-01-10", "-100.00", instrument=FUND_A, units="10", price="10")
    b.move(ACC, T.BUY, "2024-05-01", "-150.00", instrument=FUND_B, units="5", price="30")
    out = b.move(ACC, T.TRANSFER_OUT, "2025-01-02", instrument=FUND_A, units="-10")
    inn = b.move(ACC, T.TRANSFER_IN, "2025-01-03", instrument=FUND_B, units="20")
    b.pair(out, inn)
    b.move(ACC, T.SELL, "2025-02-03", "300.00", instrument=FUND_B, units="-20", price="15")
    calc = Calculator(b.build())
    assert_exact_lots(
        calc.lots(ACC, FUND_B, d("2025-01-03")),
        [("20", "100.0000", "2023-01-10"), ("5", "150.00", "2024-05-01")],
    )
    gains = calc.realized(HOUSEHOLD, d("2025-02-01"), d("2025-02-28"))
    assert [(g.units, g.cost_base, g.acquired_on) for g in gains] == [
        (D(20), D("100.0000"), d("2023-01-10"))
    ]
    assert_exact_lots(calc.lots(ACC, FUND_B, d("2025-02-03")), [("5", "150.00", "2024-05-01")])


# ------------------------------------------------------------------ invalid groups and errors


def _simple_group_ledger() -> tuple[LedgerBuilder, int, int, int]:
    b = LedgerBuilder()
    _source_a(b)
    out = b.move(ACC, T.TRANSFER_OUT, OUT_DAY, instrument=FUND_A, units="-120")
    ib = b.move(ACC, T.TRANSFER_IN, "2025-04-08", instrument=FUND_B, units="60")
    ic = b.move(ACC, T.TRANSFER_IN, "2025-04-09", instrument=FUND_C, units="30")
    return b, out, ib, ic


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("many_to_one_of_one", "shape"),
        ("repeated", "shape"),
        ("thirteen", "shape"),
        ("missing", "missing"),
        ("wrong_type", "type"),
        ("wrong_sign", "type"),
        ("peer", "peer"),
        ("weight", "weight"),
        ("before", "dates"),
        ("too_late", "dates"),
        ("overlap", "overlap"),
    ],
)
def test_invalid_group_is_ignored_with_a_warning(case: str, reason: str) -> None:
    b, out, ib, ic = _simple_group_ledger()
    good = TransferGroup(1, "one_to_many", out, ((ib, D("1080.00")), (ic, D("630.00"))))
    groups = [good]
    movements = list(b.movements)

    def edit(mid: int, **changes: object) -> None:
        for k, m in enumerate(movements):
            if m.id == mid:
                movements[k] = replace(m, **changes)  # type: ignore[arg-type]

    if case == "many_to_one_of_one":
        groups = [TransferGroup(1, "many_to_one", ib, ((out, D(1)),))]
    elif case == "repeated":
        groups = [replace(good, many=((ib, D(1)), (ib, D(1))))]
    elif case == "thirteen":
        groups = [replace(good, many=tuple((ib + k, D(1)) for k in range(13)))]
    elif case == "missing":
        groups = [replace(good, many=((ib, D(1)), (9999, D(1))))]
    elif case == "wrong_type":
        edit(ic, type=T.BUY, amount=D("-630.00"))
    elif case == "wrong_sign":
        edit(ic, units=D(-30))
    elif case == "peer":
        edit(ic, transfer_peer_id=out)
    elif case == "weight":
        groups = [replace(good, many=((ib, D(1)), (ic, D(0))))]
    elif case == "before":
        edit(ic, trade_date=d("2025-04-06"))
    elif case == "too_late":
        edit(ic, trade_date=d(OUT_DAY) + timedelta(days=32))
    else:  # overlap: a second group with a leg of the first; the lowest match id wins
        groups = [good, TransferGroup(2, "one_to_many", out, ((ib, D(1)),))]
    calc = Calculator(with_groups(b.build(movements), *groups))
    assert [(w.code, w.reason) for w in calc.warnings] == [(W_TRANSFER_GROUP_INVALID, reason)]
    if case == "overlap":
        assert calc.warnings[0].match_id == 2
        return
    # The legs are unpaired: the out leaves to EXTERIOR (outflow of its market value).
    [p] = calc.daily(HOUSEHOLD, d(OUT_DAY), d(OUT_DAY))
    assert p.outflow == D("-2160.00")


def test_window_edge_31_days_is_valid() -> None:
    b, out, ib, ic = _simple_group_ledger()
    movements = [
        replace(m, trade_date=d(OUT_DAY) + timedelta(days=31)) if m.id == ic else m
        for m in b.movements
    ]
    group = TransferGroup(1, "one_to_many", out, ((ib, D("1080.00")), (ic, D("630.00"))))
    calc = Calculator(with_groups(b.build(movements), group))
    assert calc.warnings == []


def test_failed_out_passes_its_error_to_every_in() -> None:
    """An out of 200 u from a position of 150 u stops A with E_NEGATIVE_UNITS; B and C inherit it
    and their movements are skipped (no lots, no legs)."""
    b, out, ib, ic = _simple_group_ledger()
    movements = [replace(m, units=D(-200)) if m.id == out else m for m in b.movements]
    group = TransferGroup(1, "one_to_many", out, ((ib, D("1080.00")), (ic, D("630.00"))))
    calc = Calculator(with_groups(b.build(movements), group))
    assert [type(e) for e in calc.errors] == [NegativeUnits]
    for fund in (FUND_A, FUND_B, FUND_C):
        with pytest.raises(NegativeUnits):
            calc.lots(ACC, fund, d("2025-12-31"))
    assert not calc.legs_on(d(OUT_DAY))


def test_skipped_in_of_many_to_one_sends_the_other_outs_outside() -> None:
    """N to 1 where one out fails: the in inherits the error and the other out leaves as an
    unpaired outflow of its market value (100.00), like a pair whose in was skipped."""
    p_fund, q_fund, r_fund = 5, 6, 7
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    for fund in (p_fund, q_fund, r_fund):
        b.instrument(fund)
    b.move(ACC, T.BUY, "2022-05-02", "-100.00", instrument=p_fund, units="10", price="10")
    b.move(ACC, T.BUY, "2023-07-03", "-480.00", instrument=q_fund, units="6", price="80")
    out_p = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=p_fund, units="-10")
    out_q = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=q_fund, units="-7")
    inn = b.move(ACC, T.TRANSFER_IN, "2025-06-04", instrument=r_fund, units="30")
    group = TransferGroup(4, "many_to_one", inn, ((out_p, D("150.00")), (out_q, D("450.00"))))
    calc = Calculator(with_groups(b.build(), group))
    assert len(calc.errors) == 1
    with pytest.raises(NegativeUnits):
        calc.lots(ACC, r_fund, d("2025-12-31"))
    [p] = calc.daily(HOUSEHOLD, d("2025-06-02"), d("2025-06-02"))
    assert p.outflow == D("-100.00")


def test_same_day_group_waits_for_every_out() -> None:
    """N to 1 on one day where the in comes first in the day order (transfer_in before
    transfer_out, SPEC 4.3): the in waits for both outs and still gets their lots."""
    p_fund, q_fund, r_fund = 5, 6, 7
    b = LedgerBuilder()
    b.account(ACC, type="fund_account", cash=False)
    for fund in (p_fund, q_fund, r_fund):
        b.instrument(fund)
    b.move(ACC, T.BUY, "2022-05-02", "-100.00", instrument=p_fund, units="10", price="10")
    b.move(ACC, T.BUY, "2023-07-03", "-480.00", instrument=q_fund, units="6", price="80")
    inn = b.move(ACC, T.TRANSFER_IN, "2025-06-02", instrument=r_fund, units="16")
    out_p = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=p_fund, units="-10")
    out_q = b.move(ACC, T.TRANSFER_OUT, "2025-06-02", instrument=q_fund, units="-6")
    # Weights 100 and 480 (W = 580): u'_P = q(16 × 100 / 580, 8) = q(2.758620689…) =
    # 2.75862069; u'_Q = 16 − 2.75862069 = 13.24137931. One fragment each.
    group = TransferGroup(4, "many_to_one", inn, ((out_p, D("100.00")), (out_q, D("480.00"))))
    calc = Calculator(with_groups(b.build(), group))
    assert calc.errors == []
    assert calc.warnings == []
    assert_exact_lots(
        calc.lots(ACC, r_fund, d("2025-06-02")),
        [("2.75862069", "100.00", "2022-05-02"), ("13.24137931", "480.00", "2023-07-03")],
    )


def test_pure_functions_reject_empty_or_non_positive_inputs() -> None:
    frag = [Fragment(D(1), D(1), d("2024-01-01"))]
    with pytest.raises(ValueError, match="E_GROUP_EMPTY"):
        split_one_to_many([], [(D(1), D(1))], D(1))
    with pytest.raises(ValueError, match="E_GROUP_UNITS"):
        split_one_to_many(frag, [(D(1), D(1))], D(0))
    with pytest.raises(ValueError, match="E_GROUP_EMPTY"):
        merge_many_to_one([], D(1))
    with pytest.raises(ValueError, match="E_GROUP_EMPTY"):
        merge_many_to_one([(D(1), D(1), frag), (D(1), D(1), [])], D(1))
    with pytest.raises(ValueError, match="E_GROUP_UNITS"):
        merge_many_to_one([(D(0), D(1), frag), (D(1), D(1), frag)], D(1))
