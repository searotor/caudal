"""Degrading without an exchange rate (`app.core.calc.fx_gaps`). Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.calc import Calculator
from app.core.calc.fx_gaps import find_gaps, tolerant_calculator
from app.core.calc.model import AccountInfo, Ledger, MovementRow
from app.core.calc.series import MappingFxSeries, MappingPriceSeries
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

D = Decimal
ON = date(2026, 3, 2)


def account(account_id: int) -> AccountInfo:
    return AccountInfo(account_id, 1, "current", "EUR", True, None, {}, True, None)


def row(
    row_id: int, account_id: int, currency: str, amount: str, cash: int | None = None
) -> MovementRow:
    return MovementRow(
        row_id, account_id, None, MovementType.CONTRIBUTION, ON, row_id, None, None,
        D(amount), currency, None, None, None, None, cash, None,
    )  # fmt: skip


def ledger(rates: dict[str, list[tuple[date, Decimal]]]) -> Ledger:
    return Ledger(
        "EUR",
        {i: account(i) for i in (1, 2, 3)},
        {},
        [row(1, 1, "EUR", "100"), row(2, 2, "USD", "50"), row(3, 3, "EUR", "10", cash=2)],
        MappingPriceSeries({}),
        MappingFxSeries("EUR", rates),
    )


def test_the_accounts_that_need_the_missing_rate_and_their_links_are_left_out() -> None:
    kept, calc, gaps = tolerant_calculator(ledger({}))
    assert gaps.currencies == ("USD",)
    assert gaps.first_on == ON
    assert gaps.account_ids == frozenset({2, 3})
    assert set(kept.accounts) == {1, 2, 3}
    assert calc.value(Scope(ScopeKind.HOUSEHOLD), ON) == 100


def test_nothing_is_left_out_when_every_rate_is_there() -> None:
    assert not find_gaps(ledger({"USD": [(ON, D("1.25"))]}))


# ------------------------------------------------------------------ transitive closure (crit. 23)


def _chain(broken_at: str) -> tuple[LedgerBuilder, int, int]:
    """Accounts 1–3 linked A→B→C: B pays through A's cash and C is paired by a cash transfer with
    B. Only one account of the chain needs USD (A or C). Accounts 4 and 5 are unrelated: 4 buys a
    fund from its own cash and moves cash to 5 (a pair between them).

    Returns the builder and the ids of the 4→5 transfer pair."""
    b = LedgerBuilder()
    for account_id in (1, 2, 3, 4, 5):
        b.account(account_id)
    b.instrument(7)
    usd_account = 1 if broken_at == "start" else 3
    for account_id in (1, 2, 3):
        currency = "USD" if account_id == usd_account else "EUR"
        b.move(account_id, MovementType.CONTRIBUTION, "2026-01-05", "1000.00", currency=currency)
    # B → A: a buy of B settled in A's cash (cash_account_id links them).
    b.move(2, MovementType.BUY, "2026-01-12", "-300.00", instrument=7, units="30", cash_account=1)
    # B ↔ C: a paired cash transfer.
    out = b.move(2, MovementType.TRANSFER_OUT, "2026-01-20", "-100.00")
    inn = b.move(3, MovementType.TRANSFER_IN, "2026-01-21", "100.00")
    b.pair(out, inn)
    # Unrelated accounts 4 and 5 (the figures that must stay right).
    b.move(4, MovementType.CONTRIBUTION, "2026-01-05", "5000.00")
    b.move(4, MovementType.BUY, "2026-01-12", "-2000.00", instrument=7, units="200")
    b.move(4, MovementType.WITHDRAWAL, "2026-02-02", "-150.00")
    out45 = b.move(4, MovementType.TRANSFER_OUT, "2026-02-10", "-500.00")
    in45 = b.move(5, MovementType.TRANSFER_IN, "2026-02-11", "500.00")
    b.pair(out45, in45)
    b.price(7, "2026-01-12", "10.00")
    b.price(7, "2026-01-30", "10.50")
    b.price(7, "2026-02-27", "9.80")
    return b, out45, in45


@pytest.mark.parametrize("broken_at", ["start", "end"])
def test_three_account_chain_is_left_out_transitively(broken_at: str) -> None:
    """A missing USD rate on A (or on C) leaves out A, B and C through two links, whichever end
    of the chain needs it; 4 and 5 stay."""
    b, _, _ = _chain(broken_at)
    gaps = find_gaps(b.build())
    assert gaps.currencies == ("USD",)
    assert gaps.first_on == date(2026, 1, 5)
    assert gaps.account_ids == frozenset({1, 2, 3})


def test_the_rest_equals_the_calculation_without_those_accounts() -> None:
    """The figures of accounts 4 and 5 and of the household equal those of a ledger built from
    scratch with only their movements (not via `without_accounts`)."""
    b, out45, in45 = _chain("start")
    kept, calc, gaps = tolerant_calculator(b.build())
    assert gaps.account_ids == frozenset({1, 2, 3})
    ref = LedgerBuilder()
    for account_id in (1, 2, 3, 4, 5):
        ref.account(account_id)
    ref.instrument(7)
    ref.move(4, MovementType.CONTRIBUTION, "2026-01-05", "5000.00")
    ref.move(4, MovementType.BUY, "2026-01-12", "-2000.00", instrument=7, units="200")
    ref.move(4, MovementType.WITHDRAWAL, "2026-02-02", "-150.00")
    ref.move(4, MovementType.TRANSFER_OUT, "2026-02-10", "-500.00", movement_id=out45)
    ref.move(5, MovementType.TRANSFER_IN, "2026-02-11", "500.00", movement_id=in45)
    ref.pair(out45, in45)
    ref.prices = dict(b.prices)
    expected = Calculator(ref.build())
    start, end = date(2026, 1, 1), date(2026, 3, 31)
    scopes = [Scope(ScopeKind.HOUSEHOLD), *(Scope(ScopeKind.ACCOUNT, a) for a in (1, 2, 3, 4, 5))]
    for scope in scopes:
        assert calc.daily(scope, start, end) == expected.daily(scope, start, end)
        got, want = calc.summary(scope, start, end), expected.summary(scope, start, end)
        assert (got.twr, got.xirr, got.value_end, got.net_flows) == (
            want.twr,
            want.xirr,
            want.value_end,
            want.net_flows,
        )
    assert calc.lots(4, 7, end) == expected.lots(4, 7, end)
    # The household holds only 4 and 5: 5 000 − 150 cash − 2 000 + 200 × 9.80 = 4 810.00.
    assert calc.value(Scope(ScopeKind.HOUSEHOLD), end) == D("4810.00")
    assert set(kept.accounts) == {1, 2, 3, 4, 5}
