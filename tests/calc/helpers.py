"""Builders of small invented ledgers for the calculation tests (no real data)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.core.calc import MappingFxSeries, MappingPriceSeries
from app.core.calc.model import AccountInfo, InstrumentInfo, Ledger, MovementRow
from app.core.types import AssetClass, MovementType

D = Decimal


def d(text: str) -> date:
    return date.fromisoformat(text)


@dataclass
class LedgerBuilder:
    base: str = "EUR"
    accounts: dict[int, AccountInfo] = field(default_factory=dict)
    instruments: dict[int, InstrumentInfo] = field(default_factory=dict)
    movements: list[MovementRow] = field(default_factory=list)
    prices: dict[int, list[tuple[date, Decimal]]] = field(default_factory=dict)
    fx: dict[str, list[tuple[date, Decimal]]] = field(default_factory=dict)
    _next_id: int = 1

    def account(
        self,
        account_id: int,
        *,
        institution: int = 1,
        type: str = "current",
        currency: str = "EUR",
        cash: bool = True,
        settlement: int | None = None,
        shares: Mapping[int, Decimal] | None = None,
        track_cashflow: bool | None = None,
    ) -> int:
        if track_cashflow is None:  # SPEC 4.2 default: current, savings and credit_card
            track_cashflow = cash and type in ("current", "savings", "credit_card")
        self.accounts[account_id] = AccountInfo(
            id=account_id,
            institution_id=institution,
            type=type,
            currency=currency,
            cash_tracking=cash,
            settlement_account_id=settlement,
            shares=dict(shares or {}),
            counts_as_liquidity=type in ("current", "savings", "credit_card"),
            maturity_on=None,
            track_cashflow=track_cashflow,
        )
        return account_id

    def instrument(
        self, instrument_id: int, *, currency: str = "EUR", asset_class: AssetClass = "equity"
    ) -> int:
        self.instruments[instrument_id] = InstrumentInfo(
            id=instrument_id, currency=currency, kind="fund", asset_class=asset_class
        )
        return instrument_id

    def price(self, instrument_id: int, on: str | date, value: str | Decimal) -> None:
        day = d(on) if isinstance(on, str) else on
        self.prices.setdefault(instrument_id, []).append((day, D(value)))

    def rate(self, currency: str, on: str | date, per_eur: str) -> None:
        day = d(on) if isinstance(on, str) else on
        self.fx.setdefault(currency, []).append((day, D(per_eur)))

    def move(
        self,
        account_id: int,
        type: MovementType,
        on: str | date,
        amount: str | Decimal = "0",
        *,
        instrument: int | None = None,
        units: str | Decimal | None = None,
        price: str | Decimal | None = None,
        currency: str = "EUR",
        amount_base: str | Decimal | None = None,
        fee: str | Decimal | None = None,
        tax: str | Decimal | None = None,
        cost_override: str | Decimal | None = None,
        cash_account: int | None = None,
        peer: int | None = None,
        seq: int = 0,
        movement_id: int | None = None,
    ) -> int:
        mid = movement_id if movement_id is not None else self._next_id
        self._next_id = max(self._next_id, mid) + 1
        self.movements.append(
            MovementRow(
                id=mid,
                account_id=account_id,
                instrument_id=instrument,
                type=type,
                trade_date=d(on) if isinstance(on, str) else on,
                seq=seq,
                units=None if units is None else D(units),
                price=None if price is None else D(price),
                amount=D(amount),
                currency=currency,
                amount_base=None if amount_base is None else D(amount_base),
                fee=None if fee is None else D(fee),
                tax=None if tax is None else D(tax),
                cost_override=None if cost_override is None else D(cost_override),
                cash_account_id=cash_account,
                transfer_peer_id=peer,
            )
        )
        return mid

    def pair(self, out_id: int, in_id: int) -> None:
        """Link two transfers symmetrically through transfer_peer_id."""
        for i, m in enumerate(self.movements):
            if m.id == out_id:
                self.movements[i] = _with_peer(m, in_id)
            elif m.id == in_id:
                self.movements[i] = _with_peer(m, out_id)

    def build(self, movements: Iterable[MovementRow] | None = None) -> Ledger:
        return Ledger(
            base_currency=self.base,
            accounts=dict(self.accounts),
            instruments=dict(self.instruments),
            movements=list(self.movements if movements is None else movements),
            prices=MappingPriceSeries(self.prices),
            fx=MappingFxSeries(self.base, self.fx),
        )


def _with_peer(m: MovementRow, peer: int) -> MovementRow:
    from dataclasses import replace

    return replace(m, transfer_peer_id=peer)
