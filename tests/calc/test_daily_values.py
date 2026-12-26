"""Cached daily values (SPEC 5.9) in the calculator, and the linear lot history (SPEC 5.4).

Every figure is invented. The hand-calculated example is derived in its docstring; the property
tests compare the calculator that reads the rows of `daily_account_value` (as stored: money scale
4) with the one that values every pocket on every day.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings

from app.core.calc import Calculator, account_day_rows
from app.core.calc.cache import AccountDayRow
from app.core.calc.engine import IncompleteDailyValues
from app.core.calc.model import DailyPoint, Ledger, Lot
from app.core.calc.numeric import q
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from app.db.value_cache import plan_refresh
from tests.calc.helpers import D, LedgerBuilder, d
from tests.calc.strategies import DAY0, END, ledgers

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
ACCOUNT_SCOPES = [
    HOUSEHOLD,
    *(Scope(ScopeKind.ACCOUNT, a) for a in (1, 2, 3, 4)),
    Scope(ScopeKind.HOLDER, 1),
    Scope(ScopeKind.HOLDER, 2),
    Scope(ScopeKind.INSTITUTION, 1),
    Scope(ScopeKind.INSTITUTION, 2),
]
PROPERTY = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def _stored(rows: list[AccountDayRow]) -> list[AccountDayRow]:
    """The rows as `daily_account_value` keeps them: value and cost at the money scale (4)."""
    return [replace(r, value_base=q(r.value_base, 4), cost_base=q(r.cost_base, 4)) for r in rows]


# --------------------------------------------------------------------------- hand-calculated


def _three_days() -> LedgerBuilder:
    """Current account C (own cash) and brokerage S settled in C; one ETF.

    Day 1: contribution 1 000.00 into C.          C = 1 000.00, S = (no activity yet)
    Day 2: buy 10 u at 50.00 in S, cash from C.   ETF closes 51.00: C = 500.00, S = 510.00
    Day 3: nothing.                               ETF closes 49.00: C = 500.00, S = 490.00

    Household [day 1, day 3], V before = 0:
      day 1: I = 1 000 (EXTERIOR -> C): r1 = (1 000 - 0 - 1 000) / (0 + 1 000) = 0
      day 2: the C -> S leg is internal:   r2 = (1 010 - 1 000) / 1 000 = 0.01
      day 3:                               r3 = (990 - 1 010) / 1 010
      TWR = 1.01 x 990 / 1 010 - 1 = 0.99 - 1 = -0.01
    Account S [day 2, day 3], V before = 0:
      day 2: I = 500 (C -> S):             r2 = (510 - 0 - 500) / (0 + 500) = 0.02
      day 3:                               r3 = (490 - 510) / 510
      TWR = 1.02 x 490 / 510 - 1 = 0.98 - 1 = -0.02
    """
    b = LedgerBuilder()
    b.account(1, type="current")
    b.account(2, type="brokerage", cash=False, settlement=1)
    b.instrument(1)
    b.price(1, "2025-01-02", "51.00")
    b.price(1, "2025-01-03", "49.00")
    b.move(1, T.CONTRIBUTION, "2025-01-01", "1000.00")
    b.move(2, T.BUY, "2025-01-02", "-500.00", instrument=1, units="10", price="50.00")
    return b


def _hand_rows() -> list[AccountDayRow]:
    """The `daily_account_value` rows of `_three_days`, written by hand (value, cost, flags)."""
    return [
        AccountDayRow(1, d("2025-01-01"), D("1000.0000"), D("1000.0000"), 0),
        AccountDayRow(1, d("2025-01-02"), D("500.0000"), D("500.0000"), 0),
        AccountDayRow(1, d("2025-01-03"), D("500.0000"), D("500.0000"), 0),
        AccountDayRow(2, d("2025-01-02"), D("510.0000"), D("500.0000"), 0),
        AccountDayRow(2, d("2025-01-03"), D("490.0000"), D("500.0000"), 0),
    ]


def test_hand_example_from_the_cached_rows() -> None:
    day1, day2, day3 = d("2025-01-01"), d("2025-01-02"), d("2025-01-03")
    ledger = _three_days().build()
    plain = Calculator(ledger)
    assert _stored(account_day_rows(plain, day1, day3)) == _hand_rows()

    cached = Calculator(ledger)
    cached.use_daily_values(_hand_rows(), day3)
    household = cached.summary(HOUSEHOLD, day1, day3)
    assert (household.value_start, household.value_end) == (D(0), D("990.00"))
    assert household.net_flows == D("1000.00")
    assert q(household.twr, 10) == D("-0.0100000000")
    s = cached.summary(Scope(ScopeKind.ACCOUNT, 2), day2, day3)
    assert q(s.twr, 10) == D("-0.0200000000")
    for scope in (HOUSEHOLD, Scope(ScopeKind.ACCOUNT, 1), Scope(ScopeKind.ACCOUNT, 2)):
        assert cached.daily(scope, day1, day3) == plain.daily(scope, day1, day3)
        assert cached.summary(scope, day1, day3) == plain.summary(scope, day1, day3)


def test_the_daily_series_really_comes_from_the_rows() -> None:
    """Rows that disagree with the ledger prove what is read: with S at 510.00 on day 3 (not
    490.00) the household TWR is 1.01 x 1 010 / 1 010 - 1 = 0.01. Point-in-time figures (the
    start and end values of a summary, `value`) still come from the ledger: 990.00."""
    day1, day3 = d("2025-01-01"), d("2025-01-03")
    rows = _hand_rows()
    rows[-1] = replace(rows[-1], value_base=D("510.0000"))
    calc = Calculator(_three_days().build())
    calc.use_daily_values(rows, day3)
    s = calc.summary(HOUSEHOLD, day1, day3)
    assert q(s.twr, 10) == D("0.0100000000")
    assert s.value_end == calc.value(HOUSEHOLD, day3) == D("990.00")
    assert calc.daily(HOUSEHOLD, day3, day3)[0].value == D("1010.0000")
    # Instrument and asset-class scopes are never served from the account rows.
    etf = Scope(ScopeKind.INSTRUMENT, 1)
    assert calc.daily(etf, day3, day3)[0].value == D("490.00")
    # After `through`, the pockets are valued again.
    calc.use_daily_values(rows[:2] + rows[3:4], d("2025-01-02"))
    assert calc.daily(HOUSEHOLD, day3, day3)[0].value == D("990.00")


@pytest.mark.parametrize(
    ("rows", "through"),
    [
        (_hand_rows()[:3], "2025-01-03"),  # account 2 missing
        (_hand_rows()[:4], "2025-01-03"),  # account 2 stops a day early
        ([r for r in _hand_rows() if r.on_date.day != 2], "2025-01-03"),  # a gap
        (_hand_rows()[:4] + _hand_rows()[3:4], "2025-01-03"),  # a duplicate day, a day missing
        (_hand_rows()[1:], "2025-01-03"),  # account 1 starts after its first activity
        (_hand_rows(), "2025-01-04"),  # through after the last row
        ([*_hand_rows(), AccountDayRow(9, d("2025-01-01"), D(0), D(0), 0)], "2025-01-03"),
    ],
)
def test_incomplete_rows_are_refused(rows: list[AccountDayRow], through: str) -> None:
    calc = Calculator(_three_days().build())
    with pytest.raises(IncompleteDailyValues):
        calc.use_daily_values(rows, d(through))
    # The calculator is unchanged: it still values every pocket.
    assert calc.daily(HOUSEHOLD, d("2025-01-03"), d("2025-01-03"))[0].value == D("990.00")


# --------------------------------------------------------------------------- properties


def _twr_rounding_bound(
    points: list[DailyPoint], v_before: Decimal, eps: Decimal
) -> Decimal | None:
    """First-order bound of the TWR change when every daily value moves by at most `eps`.

    1 + r_d = (V_d - O_d) / (V_{d-1} + I_d) (SPEC 5.5). With V_d and V_{d-1} off by e1, e2
    (|e| <= eps; the value before the period comes from the same rows as the points, so it is
    rounded too) the factor moves by at most
    eps x (|V_{d-1} + I_d| + |V_d - O_d|) / (den x (den - eps)), den = V_{d-1} + I_d, and the
    product by at most prod(|f_d| + delta_d) - prod(|f_d|). None when a denominator is within
    `eps` of zero (or negative): rounding to 4 decimals may then change that daily return
    materially (see docs/DECISIONS.md, I4), so no bound is claimed.
    """
    growth = bound = Decimal(1)
    v_prev = v_before
    for p in points:
        den = v_prev + p.inflow
        if den <= eps * 2:
            return None
        num = p.value - p.outflow
        e_prev = eps
        delta = (eps * abs(den) + abs(num) * e_prev) / (den * (den - e_prev))
        factor = abs(num / den)
        growth *= factor
        bound *= factor + delta
        v_prev = p.value
    return bound - growth


@PROPERTY
@given(ledgers())
def test_cached_and_uncached_agree(ledger: Ledger) -> None:
    """Flows, flags, XIRR and every amount of a summary are identical; daily values differ by
    the money-scale rounding of each stored row only (4 accounts x 0.00005); the TWR stays
    within the first-order bound of that rounding (`_twr_rounding_bound`)."""
    plain = Calculator(ledger)
    cached = Calculator(ledger)
    rows = _stored(account_day_rows(plain, DAY0, END))
    cached.use_daily_values(rows, END)
    eps = D("0.0002")
    for scope in ACCOUNT_SCOPES:
        for x, c in zip(plain.daily(scope, DAY0, END), cached.daily(scope, DAY0, END), strict=True):
            assert (c.on, c.inflow, c.outflow, c.flags) == (x.on, x.inflow, x.outflow, x.flags)
            assert abs(c.value - x.value) <= eps
            assert abs(c.cost - x.cost) <= eps
        start = DAY0 + timedelta(days=1)
        a, b = plain.summary(scope, start, END), cached.summary(scope, start, END)
        assert replace(a, twr=b.twr, twr_annualized=b.twr_annualized, flags=b.flags) == b
        bound = _twr_rounding_bound(plain.daily(scope, start, END), a.value_start, eps)
        if bound is not None:
            assert a.flags == b.flags
            assert abs(a.twr - b.twr) <= bound * 2, scope  # x 2: second-order terms


@PROPERTY
@given(ledgers())
def test_unrounded_rows_give_the_same_twr(ledger: Ledger) -> None:
    """Without the storage rounding the two paths add the same terms per account, then
    weighted: the TWR agrees to 1e-20 (34 significant digits, different order of addition)."""
    plain = Calculator(ledger)
    cached = Calculator(ledger)
    cached.use_daily_values(account_day_rows(plain, DAY0, END), END)
    for scope in ACCOUNT_SCOPES:
        a, b = plain.summary(scope, DAY0, END), cached.summary(scope, DAY0, END)
        assert abs(a.twr - b.twr) <= D("1e-20")


# --------------------------------------------------------------------------- refresh plan


def _rows_until(rows: list[AccountDayRow], last: date) -> list[AccountDayRow]:
    return [r for r in rows if r.on_date <= last]


def test_plan_fills_from_the_first_activity_and_extends_to_today() -> None:
    ledger = _three_days().build()
    calc = Calculator(ledger)
    today = d("2025-01-05")
    plan = plan_refresh(calc, ledger, [], today)
    assert plan.ranges == {1: (d("2025-01-01"), today), 2: (d("2025-01-02"), today)}
    assert plan.flows_from == d("2025-01-01")
    rows = account_day_rows(calc, d("2025-01-01"), today)
    assert plan_refresh(calc, ledger, rows, today).empty
    # A new day: only the missing days.
    later = plan_refresh(calc, ledger, rows, d("2025-01-06"))
    assert later.ranges == {1: (d("2025-01-06"),) * 2, 2: (d("2025-01-06"),) * 2}
    assert not later.drop
    assert not later.cut
    # An invalidation deleted account 2 from day 3: recomputed from there.
    cut = [r for r in rows if not (r.account_id == 2 and r.on_date >= d("2025-01-03"))]
    assert plan_refresh(calc, ledger, cut, today).ranges == {2: (d("2025-01-03"), today)}


def test_plan_rebuilds_an_account_whose_rows_are_not_a_prefix() -> None:
    ledger = _three_days().build()
    calc = Calculator(ledger)
    today = d("2025-01-05")
    rows = account_day_rows(calc, d("2025-01-01"), today)
    holed = [r for r in rows if not (r.account_id == 1 and r.on_date == d("2025-01-03"))]
    plan = plan_refresh(calc, ledger, holed, today)
    assert plan.drop == {1}
    assert plan.ranges == {1: (d("2025-01-01"), today)}
    # Rows of an account without activity any more (its movements deleted): dropped.
    no_activity = replace(ledger, movements=[m for m in ledger.movements if m.account_id == 1])
    plan = plan_refresh(Calculator(no_activity), no_activity, rows, today)
    assert 2 in plan.drop
    assert 2 not in plan.ranges
    # Rows after today (the clock went back): rebuilt.
    plan = plan_refresh(calc, ledger, rows, d("2025-01-04"))
    assert plan.drop == {1, 2}


def test_plan_recomputes_a_transit_that_appears_with_a_later_today() -> None:
    """Cash transfer C -> savings V paired, out on day 3 and in on day 6. Cached up to day 4
    (the in leg was in the future, so the out leg was unpaired), the rows of both accounts from
    day 3 on must be recomputed once today reaches day 6: the value was in transit to V."""
    b = _three_days()
    b.account(3, type="savings")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-03", "-100.00")
    inn = b.move(3, T.TRANSFER_IN, "2025-01-06", "100.00")
    b.pair(out, inn)
    day4, day6 = d("2025-01-04"), d("2025-01-06")
    then = b.build([m for m in b.build().movements if m.trade_date <= day4])
    then_calc = Calculator(then)
    rows = account_day_rows(then_calc, d("2025-01-01"), day4)
    ledger = b.build()
    calc = Calculator(ledger)
    plan = plan_refresh(calc, ledger, rows, day6)
    assert plan.cut == {1: d("2025-01-03"), 2: d("2025-01-03")}
    assert plan.ranges[1] == (d("2025-01-03"), day6)
    assert plan.ranges[3] == (d("2025-01-03"), day6)  # V: first activity = departure
    assert plan.flows_from == d("2025-01-03")
    # What the rows held for C on day 3 (unpaired: the 100 left to EXTERIOR, flagged) differs
    # from the fresh computation (paired: in transit, no flag).
    stale = next(r for r in rows if (r.account_id, r.on_date) == (1, d("2025-01-03")))
    fresh = account_day_rows(calc, d("2025-01-03"), d("2025-01-03"), [1])[0]
    assert stale.flags != fresh.flags


# --------------------------------------------------------------------------- lot history


def test_lot_history_keeps_every_close() -> None:
    """Fund account without cash; FIFO with a partial head, an exact head and a 1:2 split.

    d1 buy 10 u for 100.00     lots [10 @ 100.00 (d1)]
    d2 buy  5 u for  60.00     lots [10 @ 100.00 (d1), 5 @ 60.00 (d2)]
    d3 sell 4 u                part = 100 x 4 / 10 = 40.00 -> [6 @ 60.00 (d1), 5 @ 60.00 (d2)]
    d4 sell 6 u                the head is taken whole     -> [5 @ 60.00 (d2)]
    d5 split 1 -> 2            units x 2, cost unchanged   -> [10 @ 60.00 (d2)]
    d6 sell 1 u                part = 60 x 1 / 10 = 6.00   -> [9 @ 54.00 (d2)]
    Each close is still answered after the later movements changed the queue.
    """
    b = LedgerBuilder()
    b.account(1, type="fund_account", cash=False)
    b.instrument(1)
    b.move(1, T.BUY, "2025-02-01", "-100.00", instrument=1, units="10")
    b.move(1, T.BUY, "2025-02-02", "-60.00", instrument=1, units="5")
    b.move(1, T.SELL, "2025-02-03", "44.00", instrument=1, units="-4")
    b.move(1, T.SELL, "2025-02-04", "66.00", instrument=1, units="-6")
    b.move(1, T.SPLIT, "2025-02-05", "0", instrument=1)
    b.movements[-1] = replace(b.movements[-1], split_from=1, split_to=2)
    b.move(1, T.SELL, "2025-02-06", "5.50", instrument=1, units="-1")
    calc = Calculator(b.build())
    d1, d2 = d("2025-02-01"), d("2025-02-02")
    expected = {
        "2025-01-31": [],
        "2025-02-01": [Lot(D(10), D("100.00"), d1)],
        "2025-02-02": [Lot(D(10), D("100.00"), d1), Lot(D(5), D("60.00"), d2)],
        "2025-02-03": [Lot(D(6), D("60.00"), d1), Lot(D(5), D("60.00"), d2)],
        "2025-02-04": [Lot(D(5), D("60.00"), d2)],
        "2025-02-05": [Lot(D(10), D("60.00"), d2)],
        "2025-02-06": [Lot(D(9), D("54.00"), d2)],
        "2025-03-01": [Lot(D(9), D("54.00"), d2)],
    }
    assert not calc.errors
    for day, lots in expected.items():
        got = calc.lots(1, 1, d(day))
        assert got == lots, day
        assert calc.units(1, 1, d(day)) == sum((x.units for x in lots), D(0))
        held = calc.holdings(Scope(ScopeKind.ACCOUNT, 1), d(day))
        assert sum((h.cost_base or D(0) for h in held), D(0)) == sum(
            (x.cost_base for x in lots), D(0)
        )


@PROPERTY
@given(ledgers())
def test_lot_snapshots_add_up_to_the_position(ledger: Ledger) -> None:
    """Every recorded close: the lots add up to the units and the cost of the position."""
    calc = Calculator(ledger)
    for day in (DAY0 + timedelta(days=k) for k in range((END - DAY0).days + 1)):
        for a in calc.account_ids():
            held = {
                h.instrument_id: h
                for h in calc.holdings(Scope(ScopeKind.ACCOUNT, a), day)
                if h.units is not None and h.instrument_id is not None
            }
            for i in calc.position_instruments(a):
                lots = calc.lots(a, i, day)
                units = sum((x.units for x in lots), Decimal(0))
                assert units == calc.units(a, i, day)
                if i in held:
                    assert sum((x.cost_base for x in lots), Decimal(0)) == held[i].cost_base
