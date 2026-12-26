"""Account page: a portfolio measured together with the cash account it is paid from, and the
interest and fees of a cash account in money (0.1.0.dev10). Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.core.types import MovementType as T
from app.db import models as m
from app.db.models import MovementOrigin
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 6, 30)
JSON = {"Accept": "application/json"}


@pytest.fixture(scope="module")
def h(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Harness]:
    tmp: Path = tmp_path_factory.mktemp("group")
    harness = build_harness(tmp / "data", Mode.INGRESS, app_options={"today": lambda: TODAY})
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Banco Inventado")
        s.add(inst)
        s.flush()
        cash = m.Account(
            institution_id=inst.id,
            name="Efectivo inventado",
            type=m.AccountType.SAVINGS,
            currency="EUR",
            cash_tracking=True,
            counts_as_liquidity=True,
            track_cashflow=True,
        )
        s.add(cash)
        s.flush()
        portfolios = [
            m.Account(
                institution_id=inst.id,
                name=name,
                type=m.AccountType.MANAGED_PORTFOLIO,
                currency="EUR",
                cash_tracking=False,
                counts_as_liquidity=False,
                track_cashflow=False,
                settlement_account_id=cash.id,
            )
            for name in ("Cartera A", "Cartera B")
        ]
        alone = m.Account(
            institution_id=inst.id,
            name="Cuenta suelta",
            type=m.AccountType.CURRENT,
            currency="EUR",
            cash_tracking=True,
            counts_as_liquidity=True,
            track_cashflow=True,
        )
        fund = m.Instrument(
            name="Fondo Inventado", kind="fund", asset_class="equity", currency="EUR",
            isin="QZ0000000017",
        )  # fmt: skip
        s.add_all([*portfolios, alone, fund])
        s.flush()
        s.add(m.Price(instrument_id=fund.id, on_date=date(2026, 1, 2), price=Decimal(10),
                      currency="EUR", source=m.PriceSourceKind.MANUAL))  # fmt: skip
        rows: list[tuple[int, T, str, int | None, Decimal | None]] = [
            (cash.id, T.CONTRIBUTION, "6050", None, None),
            (alone.id, T.CONTRIBUTION, "100", None, None),
            (portfolios[0].id, T.BUY, "-3000", fund.id, Decimal(300)),
            (portfolios[1].id, T.BUY, "-3000", fund.id, Decimal(300)),
            (portfolios[0].id, T.FEE, "-25", None, None),
            (cash.id, T.INTEREST, "2", None, None),
        ]
        for i, (account_id, kind, amount, instrument_id, units) in enumerate(rows):
            s.add(
                m.Movement(
                    account_id=account_id, instrument_id=instrument_id, units=units, type=kind,
                    trade_date=date(2026, 1, 2 + i), amount=Decimal(amount), currency="EUR",
                    origin=MovementOrigin.MANUAL,
                )
            )  # fmt: skip
        ids = {"cash": cash.id, "a": portfolios[0].id, "b": portfolios[1].id, "alone": alone.id}
    harness.services.summary.invalidate()
    harness.ids = ids  # type: ignore[attr-defined]
    yield harness
    harness.services.engine.dispose()


def _get(h: Harness, key: str) -> Any:
    r = h.call("admin", "GET", f"/accounts/{h.ids[key]}", headers=JSON)  # type: ignore[attr-defined]
    assert r.status_code == 200, r.text
    return r.json()


def test_each_account_of_the_group_shows_the_returns_together(h: Harness) -> None:
    ids = h.ids  # type: ignore[attr-defined]
    group = sorted([ids["cash"], ids["a"], ids["b"]])
    for key in ("cash", "a", "b"):
        data = _get(h, key)
        assert [g["id"] for g in data["group"]] == group
        together = data["group_periods"]["all"]
        # 6050 in; 6000 in the fund (price unchanged), 6050 - 6000 - 25 + 2 = 27 in cash
        assert Decimal(str(together["value_end"])) == Decimal("6027")
        assert Decimal(str(together["net_flows"])) == Decimal("6050")
    alone = _get(h, "alone")
    assert alone["group"] == [] and alone["group_periods"] == {}


def test_a_cash_account_shows_interest_and_fees_in_money(h: Harness) -> None:
    data = _get(h, "cash")
    assert data["cash_account"] is True
    since = data["periods"]["all"]
    assert Decimal(str(since["income_gross"])) == 2
    assert Decimal(str(since["fees"])) == 25  # the fee of portfolio A, charged here
    page = h.call("admin", "GET", f"/accounts/{h.ids['cash']}")  # type: ignore[attr-defined]
    assert 'id="group-returns"' in page.text and "Intereses y comisiones" in page.text
    portfolio = h.call("admin", "GET", f"/accounts/{h.ids['a']}")  # type: ignore[attr-defined]
    assert _get(h, "a")["cash_account"] is False
    assert "TWR" in portfolio.text and 'id="group-returns"' in portfolio.text
