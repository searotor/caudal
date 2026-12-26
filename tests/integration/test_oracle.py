"""Phase 1, criterion 4: the engine agrees with the generator's independent oracle.

Tolerances (SPEC 13): units exact, money ±0.01, TWR and XIRR ±0.0001.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from tests.integration.demo_ledger import build_ledger, generate

MONEY_TOL = Decimal("0.01")
RATE_TOL = Decimal("0.0001")
MONEY_FIELDS = (
    "value_start",
    "value_end",
    "net_flows",
    "gain",
    "income_gross",
    "taxes",
    "fees",
    "income_net",
    "trading_costs",
    "realized",
)
RATE_FIELDS = ("twr", "twr_annualized", "xirr")


def _mismatches(ledger_json: dict[str, Any], oracle: dict[str, Any]) -> list[str]:
    calc = Calculator(build_ledger(ledger_json))
    assert calc.errors == []
    as_of = date.fromisoformat(oracle["as_of"])
    bad: list[str] = []
    for h in oracle["holdings"]:
        acc, ins = h["account_id"], h["instrument_id"]
        if calc.units(acc, ins, as_of) != Decimal(h["units"]):
            bad.append(f"units {acc}/{ins}")
        cost = sum((lot.cost_base for lot in calc.lots(acc, ins, as_of)), Decimal(0))
        if abs(cost - Decimal(h["cost"])) > MONEY_TOL:
            bad.append(f"cost {acc}/{ins}")
        holding = next(
            x for x in calc.holdings(Scope(ScopeKind.ACCOUNT, acc), as_of) if x.instrument_id == ins
        )
        if abs(holding.value_base - Decimal(h["value"])) > MONEY_TOL:
            bad.append(f"value {acc}/{ins}")
    for c in oracle["cash"]:
        balance = calc.cash_balance(c["account_id"], c["currency"], as_of)
        if abs(balance - Decimal(c["balance"])) > MONEY_TOL:
            bad.append(f"cash {c['account_id']}")
    for a in oracle["account_values"]:
        value = calc.value(Scope(ScopeKind.ACCOUNT, a["account_id"]), as_of)
        if abs(value - Decimal(a["value"])) > MONEY_TOL:
            bad.append(f"account value {a['account_id']}")
    for p in oracle["performance"]:
        scope = Scope(ScopeKind(p["scope"]["kind"]), p["scope"]["ref"])
        s = calc.summary(scope, date.fromisoformat(p["start"]), date.fromisoformat(p["end"]))
        tag = f"{p['scope']['kind']}:{p['scope']['ref']}:{p['period']}"
        for field in MONEY_FIELDS:
            if abs(getattr(s, field) - Decimal(p[field])) > MONEY_TOL:
                bad.append(f"{tag} {field}")
        for field in RATE_FIELDS:
            mine, ref = getattr(s, field), p[field]
            if (mine is None) != (ref is None):
                bad.append(f"{tag} {field} computability")
            elif mine is not None and abs(mine - Decimal(ref)) > RATE_TOL:
                bad.append(f"{tag} {field}")
    return bad


def test_oracle_seed_42(tmp_path: Path) -> None:
    ledger_json, oracle = generate(tmp_path, 42)
    kinds = {p["scope"]["kind"] for p in oracle["performance"]}
    assert kinds == {"household", "account", "instrument"}
    assert {p["period"] for p in oracle["performance"]} >= {"2021", "2025", "full"}
    assert _mismatches(ledger_json, oracle) == []


@pytest.mark.slow
@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_oracle_agreement_holds_for_other_seeds(tmp_path: Path, seed: int) -> None:
    ledger_json, oracle = generate(tmp_path, seed)
    assert _mismatches(ledger_json, oracle) == []
