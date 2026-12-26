"""Liquidity and planned expenses of the horizon (SPEC 5.8): one definition for every consumer.

The summary, the liquidity screen and the MQTT sensors all call these functions, so the figures
cannot drift apart (criterion 6: the sensor value equals the summary).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.calc.cashflow import add_months, pending_occurrences, planned_in_base_lenient
from app.core.calc.engine import Calculator
from app.core.calc.model import DepositLink, FxMissing, Ledger, PlannedItemInfo
from app.core.types import Money, Scope, ScopeKind

ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class LiquidityFigures:
    liquidity: Money
    planned_total: Money
    horizon_end: date
    fx_missing: bool  # a balance or a planned expense had no rate: left out of the totals

    @property
    def coverage(self) -> Money:
        return self.liquidity - self.planned_total


def liquidity_total(
    ledger: Ledger, calc: Calculator, today: date, horizon_end: date
) -> tuple[Money, bool]:
    """Cash of the ``counts_as_liquidity`` accounts plus the term deposits that mature within
    the horizon, in the base currency. A currency without a rate is left out and reported.
    A deposit inside a liquid account (0.1.0.dev13) is not in its cash: it counts once it
    matures within the horizon (or if it matured and its entry is still missing)."""
    total = ZERO
    missing = False
    for _deposit, value in open_deposits(ledger, today, horizon_end):
        if value is None:
            missing = True
        else:
            total += value
    for account in ledger.accounts.values():
        if account.counts_as_liquidity:
            for currency in calc.cash_currencies(account.id):
                balance = calc.cash_balance(account.id, currency, today)
                if currency == ledger.base_currency:
                    total += balance
                    continue
                try:
                    total += balance * ledger.fx.to_base(currency, today)[1]
                except FxMissing:
                    missing = True
        elif (
            account.type == "term_deposit"
            and account.maturity_on is not None
            and today < account.maturity_on <= horizon_end
        ):
            total += calc.value(Scope(ScopeKind.ACCOUNT, account.id), today)
    return total, missing


def open_deposits(
    ledger: Ledger, today: date, horizon_end: date
) -> list[tuple[DepositLink, Money | None]]:
    """The deposits of liquid accounts still open on `today` that mature by `horizon_end`,
    with their principal in the base currency (None without a rate)."""
    out: list[tuple[DepositLink, Money | None]] = []
    for d in ledger.deposits:
        account = ledger.accounts.get(d.account_id)
        if (
            d.close_id is not None
            or d.matures_on is None
            or d.matures_on > horizon_end
            or account is None
            or not account.counts_as_liquidity
        ):
            continue
        if d.currency in ("", ledger.base_currency):
            out.append((d, d.principal))
            continue
        try:
            out.append((d, d.principal * ledger.fx.to_base(d.currency, today)[1]))
        except FxMissing:
            out.append((d, None))
    return out


def planned_total(
    planned: Iterable[PlannedItemInfo], ledger: Ledger, today: date, horizon_end: date
) -> tuple[Money, bool]:
    """Occurrences still to pay of the active planned **expenses** in [today, horizon_end], in base
    currency at the latest rate; an expense without a rate is left out and reported. Planned
    income never changes this figure (SPEC 5.8)."""
    expenses = [p for p in planned if p.direction == "expense"]
    converted, skipped = planned_in_base_lenient(expenses, ledger.base_currency, ledger.fx, today)
    total = sum(
        (p.amount * len(pending_occurrences(p, today, horizon_end)) for p in converted), ZERO
    )
    return total, skipped > 0


def liquidity_figures(
    ledger: Ledger,
    calc: Calculator,
    planned: Iterable[PlannedItemInfo],
    today: date,
    horizon_months: int,
) -> LiquidityFigures:
    end = add_months(today, horizon_months)
    liquid, miss_a = liquidity_total(ledger, calc, today, end)
    spent, miss_b = planned_total(planned, ledger, today, end)
    return LiquidityFigures(liquid, spent, end, miss_a or miss_b)
