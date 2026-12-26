"""Term deposits inside a cash account in the engine (0.1.0.dev13). Hand-computed, invented."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from app.core.calc import Calculator
from app.core.calc.deposits import (
    DepositTerms,
    Entry,
    ceiling,
    close_proposals,
    figures,
    withholding,
)
from app.core.calc.liquidity import liquidity_total
from app.core.calc.model import DepositLink
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind
from tests.calc.helpers import D, LedgerBuilder, d

HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


def book(close: bool = True, withholding: str = "0.00") -> Calculator:
    """10 000 in a savings account; 6 000 to a deposit on 1 March, back on 1 June with
    60,00 of net interest (6 060,00 in one entry)."""
    b = LedgerBuilder()
    acc = b.account(1)
    b.move(acc, T.CONTRIBUTION, "2025-01-02", "10000", movement_id=1)
    b.move(acc, T.WITHDRAWAL, "2025-03-01", "-6000", movement_id=2)
    if close:
        b.move(acc, T.CONTRIBUTION, "2025-06-01", "6060", movement_id=3)
    link = DepositLink(2, 3 if close else None, D("6000.00"),
                       d("2025-06-01") if close else d("2025-07-01"), D(withholding))  # fmt: skip
    return Calculator(replace(b.build(), deposits=(link,)))


def value(calc: Calculator, day: str, scope: Scope = HOUSEHOLD) -> D:
    [p] = calc.daily(scope, d(day), d(day))
    return p.value


def test_no_step_while_the_deposit_lasts_and_the_interest_is_income() -> None:
    calc = book()
    assert [value(calc, x) for x in ("2025-02-28", "2025-03-01", "2025-05-31")] == [D("10000")] * 3
    assert value(calc, "2025-06-01") == D("10060")
    s = calc.summary(HOUSEHOLD, d("2025-02-01"), d("2025-06-30"))
    assert s.net_flows == 0  # neither the withdrawal nor the entry is a flow
    assert s.gain == D("60")
    assert s.income_gross == D("60")
    assert s.twr == D("60") / D("10000")
    account = calc.summary(Scope(ScopeKind.ACCOUNT, 1), d("2025-02-01"), d("2025-06-30"))
    assert account.net_flows == 0
    assert account.gain == D("60")


def test_the_cash_balance_stays_the_real_one() -> None:
    """Reconciliation uses the real balance: the deposit is seen apart, as value in transit."""
    calc = book()
    assert calc.cash_balance(1, "EUR", d("2025-03-15")) == D("4000")
    assert calc.value(Scope(ScopeKind.ACCOUNT, 1), d("2025-03-15")) == D("10000")
    held = calc.holdings(Scope(ScopeKind.ACCOUNT, 1), d("2025-03-15"))
    assert sorted(h.value_base for h in held) == [D("4000"), D("6000")]


def test_an_open_deposit_counts_until_the_end_of_the_ledger() -> None:
    calc = book(close=False)
    assert value(calc, "2025-06-30") == D("10000")


def test_the_withholding_makes_the_gross_interest() -> None:
    calc = book(withholding="14.08")
    s = calc.summary(HOUSEHOLD, d("2025-02-01"), d("2025-06-30"))
    assert (s.income_gross, s.taxes, s.gain) == (D("74.08"), D("14.08"), D("60"))


def test_a_link_that_does_not_fit_is_ignored() -> None:
    b = LedgerBuilder()
    acc = b.account(1)
    b.move(acc, T.CONTRIBUTION, "2025-01-02", "10000", movement_id=1)
    b.move(acc, T.WITHDRAWAL, "2025-03-01", "-5999", movement_id=2)
    link = DepositLink(2, None, D("6000.00"), date(2025, 7, 1))
    calc = Calculator(replace(b.build(), deposits=(link,)))
    assert value(calc, "2025-03-15") == D("4001")  # a plain withdrawal


# --------------------------------------------------------------------------- closing proposals

TERMS = DepositTerms(1, 7, "EUR", D("6000.00"), d("2025-03-03"), d("2025-06-03"), D("2.50"))


def entry(i: int, on: str, amount: str, account: int = 7, currency: str = "EUR") -> Entry:
    return Entry(i, account, currency, d(on), D(amount))


def test_the_ceiling_follows_the_rate_or_ten_percent() -> None:
    # 6000 × 2.5 % × 92 / 365 = 37.81 (+1.00 of margin)
    assert ceiling(TERMS, d("2025-06-03")) == D("6038.8082")
    loose = replace(TERMS, rate_pct=None)
    assert ceiling(loose, d("2025-06-03")) == D("6152.2329")  # 6000 × 10 % × 92 / 365 + 1


def test_one_fitting_entry_is_a_proposal_and_two_are_ambiguous() -> None:
    near = entry(10, "2025-06-03", "6030.00")
    assert (
        close_proposals(
            [TERMS],
            [
                near,
                entry(11, "2025-06-04", "6100.00"),
                entry(12, "2025-06-03", "6030.00", account=8),
                entry(13, "2025-05-20", "6030.00"),
                entry(14, "2025-06-03", "5999.99"),
            ],
        )[0].status
        == "proposal"
    )
    [p] = close_proposals([TERMS], [entry(15, "2025-06-06", "6030.00"), near])
    assert p.status == "ambiguous"
    assert [e.id for e in p.entries] == [10, 15]


def test_an_entry_that_fits_two_deposits_is_ambiguous_for_both() -> None:
    other = replace(TERMS, id=2)
    found = close_proposals([TERMS, other], [entry(10, "2025-06-03", "6030.00")])
    assert [p.status for p in found] == ["ambiguous", "ambiguous"]


def test_the_figures_of_a_deposit() -> None:
    f = figures(D("6000.00"), D("6060.00"), d("2025-03-03"), d("2025-06-03"), None, None)
    assert (f.net, f.withholding, f.gross, f.days, f.annual_pct) == (
        D("60.00"), D("0.00"), D("60.00"), 92, D("3.97"))  # fmt: skip
    assert withholding(D("60.00"), D("74.07"), D("19")) == D("14.07")  # the gross wins
    assert withholding(D("60.00"), None, D("19")) == D("14.07")  # 60 × 19 / 81
    assert withholding(D("60.00"), D("50.00"), None) == D("0.00")  # never below zero
    assert withholding(D("0.00"), None, D("19")) == D("0.00")


def test_an_open_deposit_is_liquid_only_once_it_matures_within_the_horizon() -> None:
    b = LedgerBuilder()
    acc = b.account(1, type="savings")
    b.move(acc, T.CONTRIBUTION, "2025-01-02", "10000", movement_id=1)
    b.move(acc, T.WITHDRAWAL, "2025-03-01", "-6000", movement_id=2)
    link = DepositLink(2, None, D("6000.00"), d("2025-04-01"), matures_on=d("2025-06-01"),
                       account_id=1, currency="EUR")  # fmt: skip
    ledger = replace(b.build(), deposits=(link,))
    calc = Calculator(ledger)
    assert liquidity_total(ledger, calc, d("2025-03-31"), d("2025-05-31"))[0] == D("4000")
    assert liquidity_total(ledger, calc, d("2025-03-31"), d("2025-06-30"))[0] == D("10000")
