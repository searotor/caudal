"""A managed portfolio together with the cash account it is paid from (0.1.0.dev10).

Hand-calculated, invented data. The portfolio's fee is paid from the cash account: alone, the
cash account (almost empty once the money is invested) shows a large loss; together with the
portfolio the return is that of the money the household put in."""

from __future__ import annotations

import pytest

from app.core.calc import Calculator
from app.core.calc.pockets import validate_scope
from app.core.types import MovementType as T
from app.core.types import Scope, ScopeKind, accounts_scope, scope_account_ids
from tests.calc.helpers import D, LedgerBuilder, d


def _ledger() -> Calculator:
    b = LedgerBuilder()
    cash = b.account(2, type="savings")
    pf = b.account(1, type="managed_portfolio", cash=False, settlement=cash)
    fund = b.instrument(1)
    b.price(fund, "2025-01-01", "10")
    b.price(fund, "2025-12-31", "11")
    b.move(cash, T.CONTRIBUTION, "2025-01-01", "6050")
    b.move(pf, T.BUY, "2025-02-01", "-6000", instrument=fund, units="600")
    b.move(pf, T.FEE, "2025-09-30", "-25")  # paid from the cash account
    return Calculator(b.build())


def test_the_cash_account_alone_shows_the_fee_as_a_large_loss() -> None:
    s = _ledger().summary(Scope(ScopeKind.ACCOUNT, 2), d("2025-01-01"), d("2025-12-31"))
    # 6050 -> 50 after the purchase (an outflow), 50 -> 25 with the fee: -50 %
    assert s.twr == D("-0.5")
    assert s.fees == D("25")


def test_together_the_return_is_that_of_the_money_put_in() -> None:
    calc = _ledger()
    s = calc.summary(accounts_scope([2, 1]), d("2025-01-01"), d("2025-12-31"))
    # 6050 in on 1 Jan; 6600 in the fund + 25 cash on 31 Dec; no other flow
    assert s.value_end == D("6625")
    assert s.net_flows == D("6050")
    assert s.twr.quantize(D("1e-10")) == (D(6625) / D(6050) - 1).quantize(D("1e-10"))
    household = calc.summary(Scope(ScopeKind.HOUSEHOLD), d("2025-01-01"), d("2025-12-31"))
    assert s.twr == household.twr  # the household has only these two accounts


def test_the_scope_ref_is_canonical_and_checked() -> None:
    scope = accounts_scope([7, 2, 7])
    assert scope.ref == "2,7"
    assert scope_account_ids(scope) == {2, 7}
    for bad in ("", "2,,7", "a", "2;7", 2):
        with pytest.raises(ValueError):
            validate_scope(Scope(ScopeKind.ACCOUNTS, bad))
    with pytest.raises(ValueError):
        accounts_scope([])


def test_an_accounts_scope_must_be_canonical() -> None:
    from app.core.calc.pockets import validate_scope
    from app.core.types import Scope, ScopeKind

    validate_scope(Scope(ScopeKind.ACCOUNTS, "2,7"))
    for ref in ("7,2", "2,2", ",".join(str(i) for i in range(1, 52))):
        with pytest.raises(ValueError):
            validate_scope(Scope(ScopeKind.ACCOUNTS, ref))
