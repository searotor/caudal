"""The same money in something simpler (SPEC 16.4.3, report 2). Hand-calculated, invented."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings

from app.core.calc import Calculator
from app.core.calc.benchmark import NotKnown, compare, fixed_index, mix_index, not_known
from app.core.calc.model import DailyPoint, Ledger
from app.core.calc.numeric import days
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d
from tests.calc.strategies import DAY0, END, ledgers


def _points(start: str, end: str, value: str, flows: dict[str, str]) -> list[DailyPoint]:
    """A portfolio worth `value` every day; an inflow is over 0 and an outflow under 0."""
    out = []
    for on in days(d(start), d(end)):
        f = D(flows.get(on.isoformat(), "0"))
        out.append(DailyPoint(on, D(value), max(f, D(0)), min(f, D(0)), D(0), 0))
    return out


def _builder(**series: dict[str, str]) -> LedgerBuilder:
    """Instruments 1, 2... from a, b..., never held."""
    b = LedgerBuilder()
    for n, prices in enumerate(series.values(), 1):
        b.instrument(n)
        for on, price in prices.items():
            b.price(n, on, price)
    return b


def _index(b: LedgerBuilder, weights: dict[int, str], start: str, end: str) -> dict[date, Decimal]:
    ledger = b.build()
    mix = {i: D(w) for i, w in weights.items()}
    return dict(mix_index(Calculator(ledger), ledger, mix, d(start), d(end)))


def _unknown(b: LedgerBuilder, *needed: str) -> list[NotKnown]:
    ledger = b.build()
    return not_known(Calculator(ledger), ledger, [1], [d(x) for x in needed])


def test_the_example_of_the_specification() -> None:
    """1000 at 10, 500 at 12.5 and -300 at 12: 100 + 40 - 25 = 115 u. At 13, 1495.00.

    Its return, with the money of each day counted from its start (SPEC 5.5):
    1750 / (1000 + 500) x (1380 + 300) / 1750 x 1495 / 1380 = 1.12 x 13 / 12 = 1.21333..."""
    b = _builder(a={"2025-01-02": "10", "2025-02-03": "12.5", "2025-03-03": "12",
                    "2025-04-01": "13"})  # fmt: skip
    flows = {"2025-01-02": "1000", "2025-02-03": "500", "2025-03-03": "-300"}
    index = _index(b, {1: "100"}, "2025-01-02", "2025-04-01")
    found = compare(_points("2025-01-02", "2025-04-01", "1400", flows), D(0), index)
    assert found is not None
    assert found.points[-1] == (d("2025-04-01"), D(1400), D("1495"))
    assert found.stopped_on is None
    assert round(found.reference_twr, 10) == D("0.2133333333")


def test_what_there_was_before_goes_in_at_the_price_of_the_day_before() -> None:
    """1000 at 10 on 31 December: 100 u, 1200 at 12."""
    b = _builder(a={"2024-12-31": "10", "2025-01-01": "11", "2025-01-02": "12"})
    index = _index(b, {1: "100"}, "2024-12-31", "2025-01-02")
    found = compare(_points("2025-01-01", "2025-01-02", "1000", {}), D(1000), index)
    assert found is not None
    assert [(v, r) for _, v, r in found.points] == [(1000, 1000), (1000, 1100), (1000, 1200)]
    assert (found.twr, found.reference_twr) == (0, D("0.2"))


def test_a_mix_is_set_right_on_the_first_day_with_a_price_of_each_year() -> None:
    """Half and half at 10 and 10. The first doubles: 1.5, of which 1.0 is in the first. On 2
    January both have a price of the new year and each goes back to 0.75. Then the first halves
    and the second doubles: 0.375 + 1.5 = 1.875 (1.5 had it been left alone)."""
    b = _builder(
        a={"2024-06-03": "10", "2024-12-31": "20", "2025-01-01": "20", "2025-02-03": "10"},
        b={"2024-06-03": "10", "2024-12-31": "10", "2025-01-02": "10", "2025-02-03": "20"},
    )
    index = _index(b, {1: "50", 2: "50"}, "2024-06-03", "2025-02-03")
    assert index[d("2024-12-31")] == index[d("2025-01-02")] == D("1.5")
    assert index[d("2025-02-03")] == D("1.875")


def test_a_fixed_rate_grows_by_days_over_365() -> None:
    index = dict(fixed_index(D(2), d("2025-01-01"), d("2027-01-01")))
    assert index[d("2025-01-01")] == 1
    assert index[d("2026-01-01")] == D("1.02")
    assert index[d("2027-01-01")] == D("1.0404")
    assert abs(index[d("2025-07-02")] ** 365 - D("1.02") ** 182) < D("1e-20")


def test_a_price_of_more_than_seven_days_before_is_not_enough() -> None:
    b = _builder(a={"2025-01-02": "10", "2025-01-10": "11", "2025-03-03": "12"})
    assert _unknown(b, "2025-01-02", "2025-01-17", "2025-03-03") == []  # 7 days, and 0
    assert _unknown(b, "2025-02-03", "2025-01-02", "2025-01-18") == [
        NotKnown("price", 1, d("2025-01-18"))
    ]
    assert _unknown(b, "2025-01-01") == [NotKnown("price", 1, d("2025-01-01"))]


def test_the_price_of_a_purchase_is_not_a_quoted_price() -> None:
    b = _builder(a={})
    b.account(1, cash=False)
    b.move(1, T.BUY, "2025-01-02", "-100", instrument=1, units="10")
    assert _unknown(b, "2025-01-02") == [NotKnown("price", 1, d("2025-01-02"))]


def test_a_reference_in_another_currency_needs_its_rate() -> None:
    """10 dollars at 0.80 and then 10 dollars at 1.00: a quarter more."""
    b = _builder(a={"2025-01-02": "10", "2025-01-03": "10"})
    b.instrument(1, currency="USD")
    b.rate("USD", "2025-01-03", "1")
    assert _unknown(b, "2025-01-02") == [NotKnown("fx", 1, d("2025-01-02"))]
    b.rate("USD", "2025-01-02", "1.25")
    assert _unknown(b, "2025-01-02", "2025-01-03") == []
    assert _index(b, {1: "100"}, "2025-01-02", "2025-01-03")[d("2025-01-03")] == D("1.25")


def test_a_split_of_the_reference_is_not_a_fall() -> None:
    """One unit at 100 becomes ten at 10."""
    b = _builder(a={"2025-01-02": "100", "2025-01-03": "10", "2025-01-04": "11"})
    b.account(1, cash=False)
    b.move(1, T.BUY, "2025-01-02", "-100", instrument=1, units="1")
    split = b.move(1, T.SPLIT, "2025-01-03", instrument=1)
    b.movements = [
        replace(m, split_from=1, split_to=10) if m.id == split else m for m in b.movements
    ]
    index = _index(b, {1: "100"}, "2025-01-02", "2025-01-04")
    assert list(index.values()) == [1, 1, D("1.1")]


def test_it_stops_before_a_withdrawal_that_the_reference_could_not_pay() -> None:
    """1000 in the reference become 800; the portfolio, still worth 1000, takes out 900."""
    b = _builder(a={"2025-01-02": "10", "2025-01-03": "8", "2025-01-06": "8"})
    index = _index(b, {1: "100"}, "2025-01-02", "2025-01-06")
    flows = {"2025-01-02": "1000", "2025-01-05": "-900"}
    found = compare(_points("2025-01-02", "2025-01-06", "1000", flows), D(0), index)
    assert found is not None
    assert found.stopped_on == d("2025-01-04")
    assert found.points[-1] == (d("2025-01-04"), 1000, 800)
    assert (found.twr, found.reference_twr) == (0, D("-0.2"))
    assert found.reference_worst is not None
    assert found.reference_worst.pct == -20


def test_a_cent_of_rounding_is_not_a_withdrawal_that_cannot_be_paid() -> None:
    b = _builder(a={"2025-01-02": "3", "2025-01-03": "3"})
    index = _index(b, {1: "100"}, "2025-01-02", "2025-01-03")
    points = [
        DailyPoint(d("2025-01-02"), D(100), D(100), D(0), D(0), 0),
        DailyPoint(d("2025-01-03"), D(0), D(0), D("-100.004"), D(0), 0),
    ]
    found = compare(points, D(0), index)
    assert found is not None
    assert (found.stopped_on, found.points[-1][2]) == (None, 0)


def test_days_before_the_first_purchase_are_not_compared() -> None:
    b = _builder(a={"2025-01-10": "10", "2025-01-12": "20"})
    index = _index(b, {1: "100"}, "2025-01-10", "2025-01-12")
    points = [replace(p, value=D(0)) if p.on < d("2025-01-10") else p
              for p in _points("2025-01-01", "2025-01-12", "50", {"2025-01-10": "50"})]  # fmt: skip
    found = compare(points, D(0), index)
    assert found is not None
    assert [on for on, _, _ in found.points] == days(d("2025-01-10"), d("2025-01-12"))
    assert compare([replace(p, value=D(0), inflow=D(0)) for p in points], D(0), index) is None


@settings(max_examples=40, deadline=None)
@given(ledgers())
def test_a_fund_compared_with_itself_gives_what_it_gave(ledger: Ledger) -> None:
    """One fund bought at its price of the day, against that same fund: always the same value."""
    rows = [replace(m, id=k, account_id=3, instrument_id=1, type=T.BUY, units=m.units, amount=
                    -(m.units * _price(ledger, m.trade_date)), fee=None, transfer_peer_id=None)
            for k, m in enumerate(ledger.movements, 1)
            if m.units is not None and m.units > 0 and _price(ledger, m.trade_date)]  # fmt: skip
    if not rows:
        return
    one = replace(ledger, movements=rows)
    calc = Calculator(one)
    first = min(m.trade_date for m in rows)
    index = dict(mix_index(calc, one, {1: D(100)}, first, END))
    points = calc.daily(Scope(ScopeKind.INSTRUMENT, 1), DAY0, END)
    found = compare(points, D(0), index)
    assert found is not None
    assert found.stopped_on is None
    for _, value, reference in found.points:
        assert abs(value - reference) < D("1e-15")
    assert abs(found.twr - found.reference_twr) < D("1e-15")


def _price(ledger: Ledger, on: date) -> Decimal:
    found = ledger.prices.last_on_or_before(1, on)
    return D(0) if found is None or on - found[0] > timedelta(days=7) else found[1]
