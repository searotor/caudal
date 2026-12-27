"""Last complete month's savings, the same for the summary and the MQTT sensors (SPEC 5.10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.cashflow.errors import CashflowDomainError
from app.cashflow.service import CashflowService, MonthReport
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.model import Ledger
from app.core.types import SYSTEM_ACTOR, Money


@dataclass(frozen=True, slots=True)
class LastMonthSavings:
    month: date
    savings: Money | None  # None: no categorizable movement yet (or not computable)
    rate_12m: Decimal | None  # a fraction (0.25 = 25 %); None when not computable


def last_month_savings(
    service: CashflowService, today: date, *, ledger: Ledger | None = None
) -> LastMonthSavings:
    """``ledger``: the caller's ledger up to ``today`` (or later), reused instead of reloaded."""
    last = add_months(month_start(today), -1)
    try:
        report = service.month(last, SYSTEM_ACTOR, ledger=ledger)
    except CashflowDomainError:
        return LastMonthSavings(last, None, None)
    return headline_of(last, report)


def headline_of(last: date, report: MonthReport) -> LastMonthSavings:
    """The headline of the month ``last`` from its report."""
    if report.first_month is None or report.first_month > month_end(last):
        return LastMonthSavings(last, None, None)
    return LastMonthSavings(last, report.stats.savings, report.rolling12.period_rate)
