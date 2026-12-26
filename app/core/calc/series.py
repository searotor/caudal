"""In-memory `PriceSeries` and `FxSeries` (SPEC 8.4) for tests, the demo and `app/db`."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import date

from app.core.calc.model import FxMissing
from app.core.calc.numeric import ONE, in_calc_context
from app.core.types import Price, Rate


class MappingPriceSeries:
    """Prices per instrument id; `needs_review` prices must already be excluded."""

    def __init__(self, prices: Mapping[int, Iterable[tuple[date, Price]]]) -> None:
        self._dates: dict[int, list[date]] = {}
        self._values: dict[int, list[Price]] = {}
        for instrument_id, rows in prices.items():
            ordered = sorted(rows)
            self._dates[instrument_id] = [d for d, _ in ordered]
            self._values[instrument_id] = [p for _, p in ordered]

    def last_on_or_before(self, instrument_id: int, d: date) -> tuple[date, Price] | None:
        dates = self._dates.get(instrument_id)
        if not dates:
            return None
        i = bisect_right(dates, d) - 1
        if i < 0:
            return None
        return dates[i], self._values[instrument_id][i]


class MappingFxSeries:
    """ECB-style rates: `per_eur[currency]` = units of currency per 1 EUR (SPEC 4.2 fx_rate).

    The rate from X to the base B on d is per_eur(B, d') / per_eur(X, d'), with d' the latest
    date <= d with data for both; per_eur(EUR) = 1. Raises `FxMissing` if there is no such d'.
    """

    def __init__(self, base: str, per_eur: Mapping[str, Iterable[tuple[date, Rate]]]) -> None:
        self.base = base
        self._rates: dict[str, dict[date, Rate]] = {
            cur: dict(rows) for cur, rows in per_eur.items() if cur != "EUR"
        }
        self._dates: dict[str, list[date]] = {
            cur: sorted(rows) for cur, rows in self._rates.items()
        }

    def _common_dates(self, currency: str) -> list[date] | None:
        currencies = [c for c in (currency, self.base) if c != "EUR"]
        if not currencies:
            return None  # EUR -> EUR
        if any(c not in self._dates for c in currencies):
            raise FxMissing(currency)
        if len(currencies) == 1:
            return self._dates[currencies[0]]
        both = set(self._dates[currencies[0]]) & set(self._dates[currencies[1]])
        return sorted(both)

    @in_calc_context
    def to_base(self, currency: str, d: date) -> tuple[date, Rate]:
        if currency == self.base:
            return d, ONE
        dates = self._common_dates(currency)
        if dates is None:
            return d, ONE
        i = bisect_right(dates, d) - 1
        if i < 0:
            raise FxMissing(currency)
        on = dates[i]
        base_per_eur = ONE if self.base == "EUR" else self._rates[self.base][on]
        cur_per_eur = ONE if currency == "EUR" else self._rates[currency][on]
        return on, base_per_eur / cur_per_eur
