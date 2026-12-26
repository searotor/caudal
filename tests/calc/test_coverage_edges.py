"""Invalid or unusual inputs that validation normally rejects upstream: the engine must stay
consistent (treat bad pairs as unpaired, skip impossible legs) and never crash."""

from __future__ import annotations

import pytest

from app.core.calc import (
    Calculator,
    Flag,
    FxMissing,
    MappingFxSeries,
    NegativeUnits,
    account_day_rows,
    calc_context,
    flow_rows,
    points_from_cache,
    reconcile,
)
from app.core.calc.model import DeclaredSnapshot, Tolerances
from app.core.calc.pockets import account_weight
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


def test_invalid_pairs_are_unpaired() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=fund, units="10")
    # Peer pointing to itself.
    b.move(acc, T.TRANSFER_OUT, "2025-01-02", "-1", movement_id=10, peer=10)
    # Peer that is not a transfer but points back.
    b.move(acc, T.TRANSFER_OUT, "2025-01-02", "-1", movement_id=11, peer=12)
    b.move(acc, T.CONTRIBUTION, "2025-01-02", "1", movement_id=12, peer=11)
    # Securities out paired with a cash in.
    b.move(acc, T.TRANSFER_OUT, "2025-01-03", instrument=fund, units="-1", movement_id=13, peer=14)
    b.move(acc, T.TRANSFER_IN, "2025-01-03", "10", movement_id=14, peer=13)
    # Securities pair with a wrong sign on the in side.
    b.move(acc, T.TRANSFER_OUT, "2025-01-04", instrument=fund, units="-1", movement_id=15, peer=16)
    b.move(acc, T.TRANSFER_IN, "2025-01-04", instrument=fund, units="-1", movement_id=16, peer=15)
    # Same type on both sides.
    b.move(acc, T.TRANSFER_IN, "2025-01-05", "1", movement_id=17, peer=18)
    b.move(acc, T.TRANSFER_IN, "2025-01-05", "1", movement_id=18, peer=17)
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-05"))
    assert s.flags & Flag.UNPAIRED_TRANSFER
    # Every one of them is an external flow of its own value: -1; -1 + 1; -10 + 10;
    # -10 + 10 (the wrong-sign in still brings its market value, without creating a lot); +2.
    assert s.net_flows == D(1)
    assert calc.units(acc, fund, d("2025-01-05")) == D(8)


def test_paired_out_after_position_error_fails_its_peer() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    a, c = b.instrument(1), b.instrument(2)
    b.price(a, "2025-01-01", "10")
    b.move(acc, T.BUY, "2025-01-01", "-10", instrument=a, units="1")
    b.move(acc, T.SELL, "2025-01-02", "20", instrument=a, units="-2")
    out = b.move(acc, T.TRANSFER_OUT, "2025-01-03", instrument=a, units="-1")
    inn = b.move(acc, T.TRANSFER_IN, "2025-01-04", instrument=c, units="1")
    b.pair(out, inn)
    calc = Calculator(b.build())
    assert len(calc.errors) == 1
    with pytest.raises(NegativeUnits):
        calc.lots(acc, c, d("2025-01-04"))
    # The out of the stopped position and its in are skipped: no value in transit, A stays
    # frozen at 1 u x 10 and the household is flagged UNRELIABLE.
    assert [h for h in calc.holdings(HOUSEHOLD, d("2025-01-03")) if h.units is None] == []
    [p] = calc.daily(HOUSEHOLD, d("2025-01-04"), d("2025-01-04"))
    assert (p.value, p.inflow, p.outflow) == (D(10), D(0), D(0))
    assert p.flags & Flag.UNRELIABLE


def test_rows_without_required_fields_do_not_crash() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="brokerage")
    fund = b.instrument(1)
    b.move(acc, T.SELL, "2025-01-01", "5")  # no instrument: cash -> EXTERIOR... no: leg to cash
    b.move(acc, T.TRANSFER_IN, "2025-01-01", instrument=fund)  # securities without units
    calc = Calculator(b.build())
    assert calc.value(HOUSEHOLD, d("2025-01-01")) == D(5)


def test_paired_cash_transfer_to_account_without_cash() -> None:
    """The destination pocket is EXTERIOR: an outflow, no value in transit."""
    b = LedgerBuilder()
    cur = b.account(1)
    funds = b.account(2, type="fund_account", cash=False)
    b.move(cur, T.CONTRIBUTION, "2025-01-01", "100")
    out = b.move(cur, T.TRANSFER_OUT, "2025-01-02", "-40")
    inn = b.move(funds, T.TRANSFER_IN, "2025-01-03", "40")
    b.pair(out, inn)
    calc = Calculator(b.build())
    [p] = calc.daily(HOUSEHOLD, d("2025-01-02"), d("2025-01-02"))
    assert (p.value, p.outflow) == (D(60), D(-40))
    # Holdings of account 1 during a transit towards another account do not include it.
    assert [h.value_base for h in calc.holdings(Scope(ScopeKind.ACCOUNT, 1), d("2025-01-02"))] == [
        D(60)
    ]


def test_dividend_in_foreign_currency_uses_its_amount_base() -> None:
    """Dividend 90 USD net (tax 10 USD) with amount_base 72 EUR: rate 0.8 -> gross 80 EUR."""
    b = LedgerBuilder()
    acc = b.account(1, type="fund_account", cash=False)
    fund = b.instrument(1, currency="USD")
    b.rate("USD", "2025-01-01", "1.25")
    b.price(fund, "2025-01-01", "10")
    b.move(acc, T.BUY, "2025-01-01", "-100", instrument=fund, units="10", currency="USD")
    b.move(
        acc,
        T.DIVIDEND,
        "2025-01-02",
        "90",
        instrument=fund,
        currency="USD",
        amount_base="72",
        tax="10",
    )
    calc = Calculator(b.build())
    s = calc.summary(HOUSEHOLD, d("2025-01-02"), d("2025-01-02"))
    assert (s.income_gross, s.taxes, s.net_flows) == (D(80), D(8), D(-72))


def test_cache_helpers_reject_and_skip() -> None:
    b = LedgerBuilder()
    b.account(1)
    b.account(2)
    b.move(1, T.CONTRIBUTION, "2025-01-01", "1")
    calc = Calculator(b.build())
    rows = account_day_rows(calc, d("2025-01-01"), d("2025-01-02"))
    assert {r.account_id for r in rows} == {1}  # account 2 has no activity
    assert account_day_rows(calc, d("2025-01-01"), d("2025-01-01"), [2]) == []
    with pytest.raises(ValueError, match="cache series"):
        points_from_cache(
            b.accounts,
            Scope(ScopeKind.INSTRUMENT, 1),
            rows,
            flow_rows(calc, d("2025-01-01"), d("2025-01-01")),
            d("2025-01-01"),
            d("2025-01-01"),
        )
    assert account_weight(b.accounts, Scope(ScopeKind.HOLDER, 1), 99) == 0
    with pytest.raises(ValueError, match="not account-based"):
        account_weight(b.accounts, Scope(ScopeKind.INSTRUMENT, 1), 1)


def test_reconcile_ignores_undeclared_zero_cash() -> None:
    b = LedgerBuilder()
    acc = b.account(1)
    b.move(acc, T.CONTRIBUTION, "2025-01-01", "5", currency="USD", amount_base="5")
    b.move(acc, T.WITHDRAWAL, "2025-01-02", "-5", currency="USD", amount_base="-5")
    calc = Calculator(b.build())
    report = reconcile(DeclaredSnapshot(1, acc, d("2025-01-03"), True, []), calc, Tolerances())
    assert report.ok
    assert report.lines == []


def test_fx_series_cross_rates_and_missing() -> None:
    fx = MappingFxSeries(
        "USD",
        {
            "USD": [(d("2025-01-01"), D("1.2")), (d("2025-01-03"), D("1.1"))],
            "GBP": [(d("2025-01-02"), D("0.8")), (d("2025-01-03"), D("0.9"))],
        },
    )
    assert fx.to_base("USD", d("2025-01-01")) == (d("2025-01-01"), D(1))
    assert fx.to_base("EUR", d("2025-01-02")) == (d("2025-01-01"), D("1.2"))
    # USD per GBP on the last common date (2025-01-03): 1.1 / 0.9.
    with calc_context():
        expected = D("1.1") / D("0.9")
    assert fx.to_base("GBP", d("2025-01-05")) == (d("2025-01-03"), expected)
    with pytest.raises(FxMissing):
        fx.to_base("GBP", d("2025-01-02"))  # no common date yet
    with pytest.raises(FxMissing):
        fx.to_base("JPY", d("2025-01-05"))
    eur = MappingFxSeries("EUR", {})
    assert eur.to_base("EUR", d("2025-01-01")) == (d("2025-01-01"), D(1))
    usd_only = MappingFxSeries("USD", {"USD": [(d("2025-01-01"), D("1.2"))]})
    assert usd_only.to_base("EUR", d("2025-01-01"))[1] == D("1.2")
