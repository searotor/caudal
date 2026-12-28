"""Where the gain of a period comes from (SPEC 16.4.3, report 1). Hand-calculated, invented."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc import Calculator, MappingFxSeries
from app.core.calc.attribution import Attribution, attribute, fees_without_instrument, unknowns
from app.core.calc.model import Ledger, PerformanceSummary
from app.core.calc.numeric import calc_context
from app.core.calc.transfers import TransferGroup
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind, positions_scope
from tests.calc.helpers import D, LedgerBuilder, d
from tests.calc.strategies import DAY0, END, INSTRUMENTS, POSITION_ACCOUNTS, ledgers

HELD = tuple((a, i) for a in POSITION_ACCOUNTS for i in INSTRUMENTS)
TINY = D("1e-20")


def _attribute(
    b: LedgerBuilder, positions: Mapping[tuple[int, int], Decimal], start: str, end: str
) -> Attribution:
    ledger = b.build()
    return attribute(Calculator(ledger), ledger, positions_scope(positions), d(start), d(end))


def _fund(*prices: tuple[str, str]) -> LedgerBuilder:
    b = LedgerBuilder()
    b.account(1, cash=False, type="fund_account")
    b.instrument(1)
    for on, value in prices:
        b.price(1, on, value)
    return b


def test_the_gain_is_what_is_left_after_what_came_in_and_went_out() -> None:
    """100 u at 10 (1000) before the year. In it: 50 u bought for 600 (12 each), a dividend of 30,
    20 u sold for 260 (13 each). 130 u at 14 = 1820 at the end.
    1820 - 1000 - 600 + (260 + 30) = 510.

    TWR: 1000 -> 1200 at 12 (the purchase of 600 comes in at the start of its day: 1800 / 1700,
    with 1100 the day before at 11); then 12 -> 13 with the dividend, and 13 -> 14.
    1100/1000 x 1800/1700 x (1950 + 30)/1800 x 1950/1950 x 1820/1690."""
    b = _fund(
        ("2024-12-31", "10"), ("2025-02-01", "11"), ("2025-03-03", "12"), ("2025-06-02", "13"),
        ("2025-12-31", "14"),
    )  # fmt: skip
    b.move(1, T.BUY, "2024-12-31", "-1000", instrument=1, units="100")
    b.move(1, T.BUY, "2025-03-03", "-600", instrument=1, units="50")
    b.move(1, T.DIVIDEND, "2025-06-02", "30", instrument=1)
    b.move(1, T.SELL, "2025-09-01", "260", instrument=1, units="-20")
    found = _attribute(b, {(1, 1): D(1)}, "2025-01-01", "2025-12-31")
    line = found.lines[(1, 1)]
    assert (line.value_start, line.value_end) == (1000, 1820)
    assert (line.inflow, line.outflow, line.income) == (600, 290, 30)
    assert line.gain == found.gain == 510
    assert (line.gain_currency, line.gain_instrument) == (0, 510)
    with calc_context():
        twr = D(1100) / 1000 * D(1800) / 1700 * D(1980) / 1800 * D(1820) / 1690 - 1
        assert line.twr is not None
        assert abs(line.twr - twr) < TINY


def test_the_effect_of_the_currency_goes_day_by_day() -> None:
    """10 u of a share in dollars. A dollar is worth 0.80, then 1.00 and then 0.50 euros; the
    price is 100, 100 and 110 dollars.
    Currency: 1000 x (1.00 - 0.80) + 1000 x (0.50 - 1.00) = 200 - 500 = -300.
    Total: 10 x 110 x 0.50 - 800 = -250, so the share itself gave +50 (100 dollars at 0.50)."""
    b = _fund(("2025-01-01", "100"), ("2025-01-03", "110"))
    b.instrument(1, currency="USD")
    for on, per_eur in (("2025-01-01", "1.25"), ("2025-01-02", "1"), ("2025-01-03", "2")):
        b.rate("USD", on, per_eur)
    b.move(1, T.BUY, "2025-01-01", "-1000", instrument=1, units="10", currency="USD")
    line = _attribute(b, {(1, 1): D(1)}, "2025-01-02", "2025-01-03").lines[(1, 1)]
    assert (line.value_start, line.value_end, line.gain) == (800, 550, -250)
    assert (line.gain_currency, line.gain_instrument) == (-300, 50)


def test_a_split_creates_no_gain() -> None:
    """10 u at 100 become 100 u at 10."""
    b = _fund(("2025-01-01", "100"), ("2025-02-03", "10"))
    b.move(1, T.BUY, "2025-01-01", "-1000", instrument=1, units="10")
    split = b.move(1, T.SPLIT, "2025-02-03", instrument=1)
    b.movements = [
        replace(m, split_from=1, split_to=10) if m.id == split else m for m in b.movements
    ]
    line = _attribute(b, {(1, 1): D(1)}, "2025-01-02", "2025-03-01").lines[(1, 1)]
    assert (line.value_end, line.gain, line.twr) == (1000, 0, 0)


def test_a_switch_goes_from_one_position_to_the_other_and_not_through_the_portfolio() -> None:
    """100 u of fund 1 bought for 1000 leave at 12 (1200) and arrive three days later as 60 u of
    fund 2 at 21 (1260): 200 of gain in the first, 60 in the second, 260 in both."""
    b = _fund(("2025-01-02", "10"), ("2025-01-10", "12"))
    b.instrument(2)
    b.price(2, "2025-01-13", "21")
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-10", instrument=1, units="-100")
    b.pair(out, b.move(1, T.TRANSFER_IN, "2025-01-13", instrument=2, units="60"))
    held = {(1, 1): D(1), (1, 2): D(1)}
    for end, second in (("2025-01-11", 0), ("2025-01-13", 60)):  # on its way, and arrived
        found = _attribute(b, held, "2025-01-01", end)
        assert found.lines[(1, 1)].gain == 200
        assert found.lines[(1, 2)].gain == second
        assert found.lines[(1, 2)].inflow == 1200
        assert found.gain == 200 + second
    with calc_context():
        assert found.twr is not None
        assert abs(found.twr - D("0.26")) < TINY


def test_a_switch_to_two_funds_is_shared_out_between_them() -> None:
    """100 u at 12 leave (1200): a third goes to fund 2 and two thirds to fund 3. The next day
    fund 2 has 40 u at 10 and fund 3 has 80 u at 11: 0 and 80 of gain."""
    b = _fund(("2025-01-01", "12"))
    for instrument, price in ((2, "10"), (3, "11")):
        b.instrument(instrument)
        b.price(instrument, "2025-01-11", price)
    b.move(1, T.BUY, "2025-01-01", "-1200", instrument=1, units="100")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-10", instrument=1, units="-100")
    second = b.move(1, T.TRANSFER_IN, "2025-01-11", instrument=2, units="40")
    third = b.move(1, T.TRANSFER_IN, "2025-01-11", instrument=3, units="80")
    group = TransferGroup(1, "one_to_many", out, ((second, D(1)), (third, D(2))))
    ledger = replace(b.build(), transfer_groups=(group,))
    scope = positions_scope({(1, i): D(1) for i in (1, 2, 3)})
    found = attribute(Calculator(ledger), ledger, scope, d("2025-01-02"), d("2025-01-31"))
    assert {i: x.gain for (_, i), x in found.lines.items()} == {1: 0, 2: 0, 3: 80}
    assert [found.lines[(1, i)].inflow for i in (2, 3)] == [400, 800]
    with calc_context():
        assert found.twr is not None
        assert abs(found.twr - D(80) / 1200) < TINY


def test_a_fee_with_its_instrument_is_in_the_position_and_one_without_it_is_not() -> None:
    b = _fund(("2025-01-01", "10"))
    b.move(1, T.BUY, "2025-01-01", "-1000", instrument=1, units="100")
    b.move(1, T.FEE, "2025-02-03", "-7", instrument=1)
    b.move(1, T.FEE, "2025-03-03", "-12")  # custody
    b.move(1, T.FEE, "2025-04-01", "2")  # part of it back
    b.move(1, T.FEE, "2026-01-01", "-50")  # after the period
    found = _attribute(b, {(1, 1): D(1)}, "2025-01-02", "2025-12-31")
    assert found.lines[(1, 1)].gain == -7
    span = d("2025-01-02"), d("2025-12-31")
    assert fees_without_instrument(b.build(), {1: D(1)}, *span) == 10
    assert fees_without_instrument(b.build(), {1: D("0.5")}, *span) == 5
    assert fees_without_instrument(b.build(), {}, *span) == 0


def test_a_return_that_does_not_exist_is_not_a_zero() -> None:
    """Bought and sold on the same day: there is no time over which to earn a yearly rate."""
    b = _fund(("2025-01-02", "10"))
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    b.move(1, T.SELL, "2025-01-02", "1010", instrument=1, units="-100")
    line = _attribute(b, {(1, 1): D(1)}, "2025-01-01", "2025-01-31").lines[(1, 1)]
    assert (line.gain, line.xirr, line.twr) == (10, None, D("0.01"))


def test_a_position_that_did_nothing_in_the_period_has_no_line() -> None:
    b = _fund(("2025-01-02", "10"))
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    b.move(1, T.SELL, "2025-02-03", "1010", instrument=1, units="-100")
    found = _attribute(b, {(1, 1): D(1)}, "2025-03-01", "2025-03-31")
    assert (dict(found.lines), found.gain, found.twr, found.xirr) == ({}, 0, None, None)


# ------------------------------------------------------------------ what is not known


def test_no_price_on_the_first_or_the_last_day_is_said() -> None:
    b = _fund()
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    ledger = b.build()
    found = unknowns(Calculator(ledger), ledger, [(1, 1)], d("2025-01-01"), d("2025-12-31"))
    assert [(x.code, x.positions, x.on) for x in found] == [
        ("price", {(1, 1)}, d("2025-12-31")),
    ]
    b.price(1, "2025-12-01", "11")
    ledger = b.build()
    calc = Calculator(ledger)
    assert unknowns(calc, ledger, [(1, 1)], d("2025-01-01"), d("2025-12-31")) == []
    later = unknowns(calc, ledger, [(1, 1)], d("2025-02-01"), d("2025-12-31"))
    assert [x.on for x in later] == [d("2025-01-31")]  # the value before the first day


def test_units_that_came_in_without_any_value_are_said() -> None:
    """A price from March does not say what 100 u received in January were worth: the whole of
    their value would look like a gain. The fund they were switched to has the same problem."""
    b = _fund(("2025-03-03", "10"))
    b.instrument(2)
    b.price(2, "2025-01-01", "20")
    b.move(1, T.TRANSFER_IN, "2025-01-02", instrument=1, units="100")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-10", instrument=1, units="-40")
    b.pair(out, b.move(1, T.TRANSFER_IN, "2025-01-13", instrument=2, units="20"))
    ledger = b.build()
    found = unknowns(Calculator(ledger), ledger, [(1, 1), (1, 2)], d("2025-01-01"), d("2025-12-31"))
    assert [(x.instrument_id, x.on, x.positions) for x in found] == [
        (1, d("2025-01-02"), {(1, 1)}),
        (1, d("2025-01-10"), {(1, 1), (1, 2)}),
    ]


def test_a_position_that_sold_more_than_it_had_is_said() -> None:
    """And so is the one that was to receive those units, with the same movement to correct."""
    b = _fund(("2025-01-01", "10"))
    b.instrument(2)
    b.price(2, "2025-01-01", "20")
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-10", instrument=1, units="-101")
    b.pair(out, b.move(1, T.TRANSFER_IN, "2025-01-13", instrument=2, units="50"))
    ledger = b.build()
    found = unknowns(Calculator(ledger), ledger, [(1, 1), (1, 2)], d("2025-01-01"), d("2025-12-31"))
    assert [(x.code, x.account_id, x.instrument_id, x.on, x.positions) for x in found] == [
        ("negative_units", 1, 1, d("2025-01-10"), {(1, 1), (1, 2)}),
    ]
    assert unknowns(Calculator(ledger), ledger, [(1, 1)], d("2025-01-01"), d("2025-01-09")) == []


# ------------------------------------------------------------------ any ledger


@st.composite
def dollar_ledgers(draw: st.DrawFn) -> Ledger:
    """A ledger of the common strategy with instrument 2 in dollars and a rate for some days."""
    ledger = draw(ledgers())
    rate = st.decimals(min_value=D("0.5"), max_value=2, places=4)
    rates = [(DAY0 - timedelta(days=1), draw(rate))]
    for k in range((END - DAY0).days + 1):
        if draw(st.booleans()):
            rates.append((DAY0 + timedelta(days=k), draw(rate)))
    second = replace(ledger.instruments[2], currency="USD")
    return replace(
        ledger,
        instruments={**ledger.instruments, 2: second},
        fx=MappingFxSeries("EUR", {"USD": rates}),
    )


span_st = st.tuples(st.integers(0, 6), st.integers(0, 7)).map(
    lambda t: (DAY0 + timedelta(days=t[0]), DAY0 + timedelta(days=t[0] + t[1]))
)


def _same(a: Decimal | None, b: Decimal | None) -> bool:
    if a is None or b is None:
        return a is b
    with calc_context():
        return abs(a - b) < D("1e-15") * max(D(1), abs(a))


@settings(max_examples=60, deadline=None)
@given(dollar_ledgers(), span_st, st.sampled_from((D(1), D("0.3"))))
def test_the_lines_add_up_to_what_the_engine_says(
    ledger: Ledger, span: tuple[date, date], weight: Decimal
) -> None:
    start, end = span
    calc = Calculator(ledger)
    # one account by its weight, as in the report of a holder
    held = {p: weight if p[0] == 1 else D(1) for p in HELD}
    scope = positions_scope(held)
    found = attribute(calc, ledger, scope, start, end)
    whole = calc.summary(scope, start, end)
    with calc_context():
        assert _same(sum((x.gain for x in found.lines.values()), D(0)), whole.gain)
        assert _same(found.gain, whole.gain)
        for line in found.lines.values():
            assert _same(line.gain_currency + line.gain_instrument, line.gain)
            assert _same(line.value_end - line.value_start - line.inflow + line.outflow, line.gain)
    _same_returns(found.twr, found.xirr, whole)
    for position, w in held.items():
        alone: PerformanceSummary = calc.summary(positions_scope({position: w}), start, end)
        line_ = found.lines.get(position)
        if line_ is None:
            assert (alone.gain, alone.value_end) == (0, 0)
            continue
        assert _same(line_.gain, alone.gain)
        _same_returns(line_.twr, line_.xirr, alone)
        if ledger.instruments[position[1]].currency == ledger.base_currency:
            assert line_.gain_currency == 0


def _same_returns(twr: Decimal | None, xirr: Decimal | None, engine: PerformanceSummary) -> None:
    assert _same(twr or D(0), engine.twr)  # None: nothing was invested, 0 for the engine
    if xirr is not None and engine.xirr is not None:
        assert abs(xirr - engine.xirr) < D("1e-9") * max(D(1), abs(xirr))
    else:
        assert xirr is engine.xirr


@settings(max_examples=60, deadline=None)
@given(dollar_ledgers(), span_st)
def test_positions_less_fees_are_the_household_without_its_cash(
    ledger: Ledger, span: tuple[date, date]
) -> None:
    """The gain of the household is that of its positions, less the fees without an instrument,
    plus the interest without an instrument: its cash is all in the base currency."""
    start, end = span
    calc = Calculator(ledger)
    # also a fee that names an instrument its account never had
    named = {(m.account_id, m.instrument_id) for m in ledger.movements if m.instrument_id}
    scope = positions_scope(dict.fromkeys(named, D(1)))
    found = attribute(calc, ledger, scope, start, end)
    fees = fees_without_instrument(ledger, dict.fromkeys(ledger.accounts, D(1)), start, end)
    with calc_context():
        interest = sum(
            (m.amount for m in ledger.movements
             if m.type == T.INTEREST and m.instrument_id is None
             and start <= m.trade_date <= end),
            D(0),
        )  # fmt: skip
        household = calc.summary(Scope(ScopeKind.HOUSEHOLD), start, end)
        assert _same(found.gain - fees + interest, household.gain)
