"""Splits: the engine agrees with the independent oracle of demo/reference.py (criterion 17).

A small invented ledger, written by hand in the demo JSON format (demo/LEDGER_FORMAT.md), isolates
the split cases: a 1:10 split with two accounts holding the fund (one event, two rows), a split
after a partial sale and a 10:1 reverse split with a fractional result. The generator's own demo
ledger (which has its 1:10 split and 10:1 reverse split) goes through the same oracle in
`test_oracle.py`. Tolerances as there (units exact).
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from tests.integration.demo_ledger import build_ledger
from tests.integration.test_oracle import _mismatches

REFERENCE = Path(__file__).resolve().parents[2] / "demo" / "reference.py"


def _load_reference() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_reference_split", REFERENCE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ref = _load_reference()


def _account(ident: int, kind: str, tracking: bool, settlement: int | None) -> dict[str, Any]:
    return {
        "id": ident,
        "institution_id": 1,
        "name": f"Cuenta {ident}",
        "type": kind,
        "currency": "EUR",
        "cash_tracking": tracking,
        "settlement_account_id": settlement,
        "counts_as_liquidity": kind == "current",
        "maturity_on": None,
        "holders": [],
    }


def _mv(
    ident: int,
    account: int,
    instrument: int | None,
    kind: str,
    day: str,
    units: str | None,
    amount: str,
    *,
    old: int | None = None,
    new: int | None = None,
    price: str | None = None,
) -> dict[str, Any]:
    return {
        "id": ident,
        "account_id": account,
        "instrument_id": instrument,
        "type": kind,
        "trade_date": day,
        "seq": 0,
        "units": units,
        "price": price,
        "amount": amount,
        "currency": "EUR",
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "transfer_peer_id": None,
        "description": "caso de prueba",
        "split_from": old,
        "split_to": new,
    }


def _weekday_prices(start: date, end: date, price_of: Any) -> list[list[str]]:
    rows: list[list[str]] = []
    day = start
    while day <= end:
        p = price_of(day)
        if day.weekday() < 5 and p is not None:
            rows.append([day.isoformat(), p])
        day += timedelta(days=1)
    return rows


def _ledger() -> dict[str, Any]:
    split_a, split_b = date(2024, 9, 2), date(2024, 5, 6)

    def price_a(day: date) -> str | None:
        if day == split_a:
            return None  # Monday without price: Friday's price must be rescaled 1/10
        return "1.52000000" if day > split_a else "15.10000000"

    def price_b(day: date) -> str:
        return "21.00000000" if day >= split_b else "2.05000000"

    return {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2024-01-01", "end": "2024-12-31"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [
            _account(1, "current", True, None),
            _account(2, "brokerage", False, 1),
            _account(3, "fund_account", False, None),
        ],
        "instruments": [
            {
                "id": i,
                "isin": f"QZ000000001{i}",
                "ticker": None,
                "name": f"Fondo {i}",
                "kind": "fund",
                "asset_class": "equity",
                "currency": "EUR",
            }
            for i in (1, 2)
        ],
        "movements": [
            _mv(1, 1, None, "adjustment", "2024-01-01", None, "10000.0000"),
            _mv(2, 2, 1, "buy", "2024-01-10", "100.00000000", "-1510.0000"),
            _mv(3, 2, 1, "buy", "2024-06-10", "50.00000000", "-755.0000"),
            _mv(4, 3, 1, "buy", "2024-02-12", "20.00000000", "-302.0000"),
            _mv(5, 2, 2, "buy", "2024-02-01", "1000.00000000", "-2050.0000"),
            _mv(6, 2, 2, "buy", "2024-03-01", "505.00000000", "-1035.2500"),
            _split(7, 2, 2, "2024-05-06", 10, 1),
            _split(8, 2, 1, "2024-09-02", 1, 10),
            _split(9, 3, 1, "2024-09-02", 1, 10),
            _mv(10, 2, 1, "sell", "2024-10-01", "-1200.00000000", "1824.0000"),
            _mv(11, 2, 2, "sell", "2024-07-01", "-120.00000000", "2520.0000"),
            _mv(12, 2, 2, "buy", "2024-05-06", "10.00000000", "-210.0000"),
        ],
        "prices": {
            "1": _weekday_prices(date(2024, 1, 1), date(2024, 12, 31), price_a),
            "2": _weekday_prices(date(2024, 1, 1), date(2024, 12, 31), price_b),
        },
        "fx_rates": {},
    }


def _split(
    ident: int, account: int, instrument: int, day: str, old: int, new: int
) -> dict[str, Any]:
    return _mv(ident, account, instrument, "split", day, None, "0.0000", old=old, new=new)


def test_engine_matches_oracle_with_splits() -> None:
    ledger = _ledger()
    oracle = ref.compute_oracle(ledger)
    assert _mismatches(ledger, oracle) == []
    holdings = {(h["account_id"], h["instrument_id"]): h for h in oracle["holdings"]}
    # 150 u x 10 - 1 200 = 300 u; 20 u x 10 = 200 u; (1 505 / 10) + 10 - 120 = 40.5 u.
    assert holdings[(2, 1)]["units"] == "300.00000000"
    assert holdings[(3, 1)]["units"] == "200.00000000"
    assert holdings[(2, 2)]["units"] == "40.50000000"


def test_split_day_is_flat_in_engine_and_oracle() -> None:
    """No flows and no value change on the split days (prices move only with the ratio)."""
    ledger = _ledger()
    calc = Calculator(build_ledger(ledger))
    assert calc.errors == []
    household = Scope(ScopeKind.HOUSEHOLD)
    monday = date(2024, 9, 2)
    assert calc.value(household, monday) == calc.value(household, monday - timedelta(days=3))
    [point] = calc.daily(household, monday, monday)
    assert (point.inflow, point.outflow) == (0, 0)
    window = ref.compute_oracle(ledger, as_of=monday)
    household_value = next(
        row["value_end"]
        for row in window["performance"]
        if row["scope"]["kind"] == "household" and row["period"] == "full"
    )
    assert abs(calc.value(household, monday) - Decimal(household_value)) <= Decimal("0.01")
