"""The scope of chosen positions (SPEC 16.4.2): only the choice of pockets, nothing else of the
engine. Hand-calculated, invented data."""

from __future__ import annotations

import pytest
from hypothesis import given, settings

from app.core.calc import Calculator
from app.core.calc.model import Ledger
from app.core.calc.numeric import calc_context
from app.core.calc.pockets import validate_scope
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind, positions_scope, scope_positions
from tests.calc.helpers import D, LedgerBuilder, d
from tests.calc.strategies import DAY0, END, INSTRUMENTS, POSITION_ACCOUNTS, ledgers


def _switched() -> Calculator:
    """100 u of fund 1 at 10 leave on 10 January at 12 (1200) and arrive on 13 January as 60 u of
    fund 2, which is at 21 that day (1260)."""
    b = LedgerBuilder()
    b.account(1, cash=False, type="fund_account")
    b.instrument(1)
    b.instrument(2)
    b.price(1, "2025-01-01", "10")
    b.price(1, "2025-01-10", "12")
    b.price(2, "2025-01-01", "20")
    b.price(2, "2025-01-13", "21")
    b.move(1, T.BUY, "2025-01-02", "-1000", instrument=1, units="100")
    out = b.move(1, T.TRANSFER_OUT, "2025-01-10", instrument=1, units="-100")
    b.pair(out, b.move(1, T.TRANSFER_IN, "2025-01-13", instrument=2, units="60"))
    return Calculator(b.build())


def test_a_switch_inside_the_portfolio_is_not_a_flow() -> None:
    both = positions_scope({(1, 1): D(1), (1, 2): D(1)})
    points = _switched().daily(both, d("2025-01-09"), d("2025-01-14"))
    assert [p.value for p in points] == [1000, 1200, 1200, 1200, 1260, 1260]  # never lost or twice
    assert all(p.inflow == p.outflow == 0 for p in points)


def test_the_same_switch_is_a_flow_of_each_position() -> None:
    calc = _switched()
    first = calc.daily(positions_scope({(1, 1): D(1)}), d("2025-01-10"), d("2025-01-10"))[0]
    second = calc.daily(positions_scope({(1, 2): D(1)}), d("2025-01-10"), d("2025-01-10"))[0]
    assert (first.value, first.inflow, first.outflow) == (0, 0, -1200)
    assert (second.value, second.inflow, second.outflow) == (1200, 1200, 0)  # on its way


def test_the_weight_of_the_holder_scales_values_and_flows() -> None:
    point = _switched().daily(
        positions_scope({(1, 1): D("0.25")}), d("2025-01-02"), d("2025-01-02")
    )
    assert (point[0].value, point[0].inflow) == (250, 250)


def test_the_ref_is_canonical_and_checked() -> None:
    scope = positions_scope({(3, 4): D("0.50"), (1, 20): D(1), (1, 3): D(1)})
    assert scope.ref == "1:3:1,1:20:1,3:4:0.5"
    assert scope_positions(scope) == {(1, 3): 1, (1, 20): 1, (3, 4): D("0.5")}
    validate_scope(scope)
    bad = ("", "1:3", "1:3:0", "1:3:1.5", "1:3:0.50", "1:3:1e0", "1:3:-1", "2:1:1,1:1:1",
           "1:1:1,1:1:1", "1:1:NaN", "01:1:1", " 1:1:1", 1, None)  # fmt: skip
    for ref in bad:
        with pytest.raises(ValueError, match="invalid scope"):
            validate_scope(Scope(ScopeKind.PORTFOLIO, ref))


@settings(max_examples=100, deadline=None)
@given(ledgers())
def test_every_account_of_an_instrument_is_the_instrument(ledger: Ledger) -> None:
    calc = Calculator(ledger)
    for instrument in INSTRUMENTS:
        chosen = positions_scope({(a, instrument): D(1) for a in ledger.accounts})
        whole = Scope(ScopeKind.INSTRUMENT, instrument)
        assert calc.daily(chosen, DAY0, END) == calc.daily(whole, DAY0, END)


@settings(max_examples=100, deadline=None)
@given(ledgers())
def test_positions_add_up_to_the_portfolio(ledger: Ledger) -> None:
    calc = Calculator(ledger)
    held = [(a, i) for a in POSITION_ACCOUNTS for i in INSTRUMENTS]
    whole = calc.daily(positions_scope(dict.fromkeys(held, D(1))), DAY0, END)
    parts = [calc.daily(positions_scope({p: D(1)}), DAY0, END) for p in held]
    with calc_context():
        for k, point in enumerate(whole):
            assert abs(point.value - sum(x[k].value for x in parts)) < D("1e-20")
            net = sum(x[k].inflow + x[k].outflow for x in parts)
            assert abs(point.inflow + point.outflow - net) < D("1e-20")
