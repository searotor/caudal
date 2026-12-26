"""Optional check against the figures Portfolio Performance shows for the demo file.

``demo/expected/pp_reference.json`` is written by hand by the maintainer after opening
``demo/output/pp/demo-portfolio.xml`` in the pinned release (see demo/README.md). If the file does
not exist the test is skipped with a warning; it never blocks. Agreement: shares exact, amounts
+-0.01, TTWROR and IRR +-0.01 percentage points.
"""

from __future__ import annotations

import hashlib
import json
import warnings
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.types import Scope, ScopeKind
from tests.imports.pp_support import REPO, make_pp_env
from tests.imports.test_pp_oracle import Imported

pytest_plugins = ["tests.imports.pp_fixtures"]

REFERENCE = REPO / "demo" / "expected" / "pp_reference.json"
MONEY_TOL = Decimal("0.01")
RATE_TOL = Decimal("0.01")  # percentage points


def test_matches_portfolio_performance(demo_dir: Path, tmp_path: Path) -> None:
    if not REFERENCE.exists():
        message = (
            f"{REFERENCE.relative_to(REPO)} not found: the Portfolio Performance check is skipped"
        )
        warnings.warn(message, stacklevel=1)
        pytest.skip(message)
    ref = json.loads(REFERENCE.read_text("utf-8"))
    xml = (demo_dir / "pp" / "demo-portfolio.xml").read_bytes()
    if hashlib.sha256(xml).hexdigest() != ref["xml_sha256"]:
        message = "pp_reference.json was written for another version of the demo file: skipped"
        warnings.warn(message, stacklevel=1)
        pytest.skip(message)
    gen = make_pp_env(tmp_path / "db")
    env = next(gen)
    try:
        imported = Imported(env, demo_dir, 42)
        calc, as_of = imported.calc, imported.until
        bad: list[str] = []
        household = {
            p["period"]: p
            for p in imported.oracle["performance"]
            if p["scope"]["kind"] == "household"
        }
        for period, figures in ref["periods"].items():
            s = calc.summary(
                Scope(ScopeKind.HOUSEHOLD, None),
                date.fromisoformat(household[period]["start"]),
                date.fromisoformat(household[period]["end"]),
            )
            if abs(s.value_end - Decimal(figures["value_end"])) > MONEY_TOL:
                bad.append(f"{period} value")
            for key, mine in (("ttwror", s.twr), ("irr", s.xirr)):
                if mine is None or abs(mine * 100 - Decimal(figures[key])) > RATE_TOL:
                    bad.append(f"{period} {key}")
        by_isin = {i["isin"]: i["id"] for i in imported.book["instruments"]}
        units: dict[str, Decimal] = defaultdict(Decimal)
        value: dict[str, Decimal] = defaultdict(Decimal)
        isin_of = {v: k for k, v in imported.instruments.items()}
        for account_id in imported.account_of:
            for h in calc.holdings(Scope(ScopeKind.ACCOUNT, account_id), as_of):
                if h.instrument_id is None:
                    continue  # the cash line
                isin = isin_of[h.instrument_id]
                units[isin] += calc.units(account_id, h.instrument_id, as_of)
                value[isin] += h.value_base
        for isin, figures in ref["securities"].items():
            if isin not in by_isin or units[isin] != Decimal(figures["shares"]):
                bad.append(f"shares {isin}")
            if abs(value[isin] - Decimal(figures["market_value"])) > MONEY_TOL:
                bad.append(f"market value {isin}")
        for name, figures in ref["accounts"].items():
            account_id = imported.accounts[name]
            account_value = calc.value(Scope(ScopeKind.ACCOUNT, account_id), as_of)
            if abs(account_value - Decimal(figures["value"])) > MONEY_TOL:
                bad.append(f"account {name}")
        assert bad == []
    finally:
        gen.close()
