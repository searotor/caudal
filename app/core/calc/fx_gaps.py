"""Degrading when an exchange rate is missing (SPEC 5.3): compute what can be computed.

The calculator needs the rate of every foreign currency from the date of the first movement that
uses it. When one is missing, the accounts that need it (and the accounts tied to them by a cash
account or a transfer) keep existing but lose their movements, so every other figure is still
right and the caller can say what was left out.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date

from app.core.calc.engine import DEFAULT_STALE_PRICE_DAYS, Calculator
from app.core.calc.model import FxMissing, Ledger, MovementRow


@dataclass(frozen=True)
class FxGaps:
    currencies: tuple[str, ...] = ()
    first_on: date | None = None  # earliest movement that has no rate
    account_ids: frozenset[int] = frozenset()  # left out of the figures

    def __bool__(self) -> bool:
        return bool(self.currencies)


def _needed(ledger: Ledger, row: MovementRow) -> set[str]:
    """Foreign currencies whose rate on `row.trade_date` the calculator will ask for."""
    out: set[str] = set()
    cash = ledger.accounts.get(row.cash_account_id or row.account_id)
    if row.amount_base is None or (cash is not None and cash.cash_tracking):
        out.add(row.currency)
    if row.instrument_id is not None and row.units:
        out.add(ledger.instruments[row.instrument_id].currency)
    out.discard(ledger.base_currency)
    return out


def find_gaps(ledger: Ledger) -> FxGaps:
    known: dict[tuple[str, date], bool] = {}
    currencies: set[str] = set()
    broken: set[int] = set()
    first: date | None = None
    links: dict[int, set[int]] = defaultdict(set)
    account_of = {row.id: row.account_id for row in ledger.movements}
    for row in ledger.movements:
        peer = None if row.transfer_peer_id is None else account_of.get(row.transfer_peer_id)
        for other in (row.cash_account_id, peer):
            if other is not None and other != row.account_id:
                links[row.account_id].add(other)
                links[other].add(row.account_id)
        for currency in _needed(ledger, row):
            key = (currency, row.trade_date)
            if key not in known:
                try:
                    ledger.fx.to_base(currency, row.trade_date)
                    known[key] = True
                except FxMissing:
                    known[key] = False
            if not known[key]:
                currencies.add(currency)
                broken.add(row.account_id)
                first = row.trade_date if first is None else min(first, row.trade_date)
    pending = list(broken)
    while pending:
        for other in links[pending.pop()]:
            if other not in broken:
                broken.add(other)
                pending.append(other)
    return FxGaps(tuple(sorted(currencies)), first, frozenset(broken))


def without_accounts(ledger: Ledger, account_ids: frozenset[int]) -> Ledger:
    """The ledger without the movements of those accounts (the accounts stay, empty)."""
    return replace(
        ledger, movements=[r for r in ledger.movements if r.account_id not in account_ids]
    )


def tolerant_calculator(
    ledger: Ledger, *, stale_price_days: int = DEFAULT_STALE_PRICE_DAYS
) -> tuple[Ledger, Calculator, FxGaps]:
    """A calculator that never raises `FxMissing` for the movements of the ledger."""
    gaps = find_gaps(ledger)
    if gaps:
        ledger = without_accounts(ledger, gaps.account_ids)
    return ledger, Calculator(ledger, stale_price_days=stale_price_days), gaps
