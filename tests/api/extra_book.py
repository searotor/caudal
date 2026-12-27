"""An invented book for the tests of the extraordinary movements and the counterparties: a year
of rent and shopping up to March 2025 (today is 2025-04-10), one repair of 900 set apart and one
of 600 not yet decided."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from app.core.types import MovementType
from app.db import models as m
from tests.api.conftest import Harness, build_harness

TODAY = date(2025, 4, 10)
JSON = {"Accept": "application/json"}


def harness_at_today(tmp: Path, mode: Mode = Mode.INGRESS) -> Harness:
    return build_harness(tmp, mode, app_options={"today": lambda: TODAY})


def book(h: Harness) -> dict[str, int]:
    ids: dict[str, int] = {}
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Invented Bank")
        s.add(inst)
        s.flush()
        account = m.Account(
            institution_id=inst.id, name="Current", type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True, track_cashflow=True,
        )  # fmt: skip
        home = m.Category(kind=m.CategoryKindEnum.EXPENSE, name="Invented home")
        pay = m.Category(kind=m.CategoryKindEnum.INCOME, name="Invented pay")
        s.add_all([account, home, pay])
        s.flush()
        ids = {"account": account.id, "home": home.id, "pay": pay.id}
        seq = 0

        def add(
            on: date, amount: str, category: int | None, party: str | None, mark: str | None = None
        ) -> int:
            nonlocal seq
            seq += 1
            value = Decimal(amount)
            row = m.Movement(
                account_id=account.id,
                type=MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL,
                trade_date=on,
                seq=seq,
                amount=value,
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
                counterparty=party,
                category_id=category,
                category_source=None if category is None else m.CategorySource.MANUAL,
                extraordinary=mark,
            )
            s.add(row)
            s.flush()
            return row.id

        first = date(2024, 4, 5)
        for k in range(12):
            on = add_months(first, k)
            add(on, "2000", pay.id, "Invented Employer")
            add(on, "-100", home.id, f"SUPERMARKET TULIP {1000 + k}")
            add(on, "-100", home.id, "Supermarket Tulip online")
        ids["marked"] = add(date(2025, 3, 20), "-900", home.id, "Roof Repairs Imaginary", "yes")
        ids["open"] = add(date(2025, 2, 20), "-600", home.id, "=HYPERLINK Fake Fridge")
        ids["said_no"] = add(date(2025, 1, 20), "-500", home.id, "Fake Sofa", "no")
        ids["bonus"] = add(date(2025, 3, 25), "1000", pay.id, "Invented Bonus", "yes")
    h.services.data_changed()
    return ids


def get_json(h: Harness, path: str, who: str = "admin") -> Any:
    r = h.call(who, "GET", path, headers=JSON)
    assert r.status_code == 200, (path, r.text)
    return r.json()
