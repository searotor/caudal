"""Builds small invented books in the database for the tests of the portfolios."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.api.services import Services
from app.auth.modes import Mode
from app.core.types import Actor, MovementType, Role
from app.db import models as m
from tests.api.conftest import build_harness

D = Decimal
TODAY = date(2026, 6, 15)
PRICED = date(2026, 6, 12)
ADMIN = Actor("user", "1", Role.ADMIN)
VIEWER = Actor("user", "2", Role.VIEWER)
GUEST = Actor("user", "3", Role.GUEST)


def day(text: str) -> date:
    return date.fromisoformat(text)


class Book:
    def __init__(self, tmp: Path) -> None:
        h = build_harness(tmp, Mode.INGRESS, app_options={"today": lambda: TODAY})
        self.services: Services = h.services
        self.portfolios = h.services.portfolios
        self.planning = h.services.planning
        self._n = 0
        with self.services.factory.begin() as s:
            bank = m.Institution(name="Invented Broker")
            people = [m.Holder(display_name=f"Holder {x}", sensor_slug=x) for x in ("one", "two")]
            s.add_all([bank, *people])
            s.flush()
            self.bank = bank.id
            self.one, self.two = (x.id for x in people)
        self.settings(default_country="ES")

    def _add(self, row: Any) -> int:
        with self.services.factory.begin() as s:
            s.add(row)
            s.flush()
            return int(getattr(row, "id", 0) or 0)

    def settings(self, **values: Any) -> None:
        with self.services.factory.begin() as s:
            for key, value in values.items():
                s.merge(m.Setting(key=key, value=json.dumps(value)))

    def account(
        self, name: str, shares: Mapping[int, str] | None = None, currency: str = "EUR"
    ) -> int:
        account = self._add(
            m.Account(
                institution_id=self.bank,
                name=name,
                type=m.AccountType.BROKERAGE,
                currency=currency,
                cash_tracking=False,
                counts_as_liquidity=False,
            )
        )
        for holder, pct in (shares or {self.one: "100"}).items():
            self._add(m.AccountHolder(account_id=account, holder_id=holder, share_pct=D(pct)))
        return account

    def instrument(
        self, kind: str = "fund", price: str | None = None, currency: str = "EUR"
    ) -> int:
        self._n += 1
        found = self._add(
            m.Instrument(
                isin=f"QZ{self._n:010d}",
                name=f"Invented {kind} {self._n}",
                kind=kind,
                asset_class="equity",
                currency=currency,
            )
        )
        if price is not None:
            self.price(found, price, currency=currency)
        return found

    def price(self, instrument: int, price: str, on: date = PRICED, currency: str = "EUR") -> None:
        self._add(
            m.Price(
                instrument_id=instrument,
                on_date=on,
                price=D(price),
                currency=currency,
                source=m.PriceSourceKind.MANUAL,
            )
        )

    def rate(self, currency: str, per_eur: str, on: str) -> None:
        self._add(
            m.FxRate(
                currency=currency, on_date=day(on), per_eur=D(per_eur), source=m.FxSource.MANUAL
            )
        )

    def move(
        self,
        account: int,
        kind: MovementType,
        on: str,
        amount: str,
        instrument: int | None = None,
        units: str | None = None,
        currency: str = "EUR",
        **kw: Any,
    ) -> int:
        return self._add(
            m.Movement(
                account_id=account,
                type=kind,
                trade_date=day(on),
                amount=D(amount),
                currency=currency,
                instrument_id=instrument,
                units=None if units is None else D(units),
                origin=m.MovementOrigin.MANUAL,
                **kw,
            )
        )

    def buy(self, account: int, instrument: int, units: str, cost: str, on: str) -> int:
        return self.move(account, MovementType.BUY, on, f"-{cost}", instrument, units)

    def sell(self, account: int, instrument: int, units: str, amount: str, on: str) -> int:
        return self.move(account, MovementType.SELL, on, amount, instrument, f"-{units}")
