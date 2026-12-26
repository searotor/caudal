"""Tests of the invented-data demo generator (demo/generate.py).

The generator runs as a script into a temporary directory. These tests never import app/:
they check reproducibility (SPEC 13, phase 0 criterion 4 and phase 1 criterion 4) and that the
ledger and the oracle files exist and parse.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GENERATOR = REPO / "demo" / "generate.py"


def _run(out: Path, seed: int) -> None:
    # Trusted command: this interpreter and the repository's own generator script.
    subprocess.run(  # noqa: S603
        [sys.executable, str(GENERATOR), "--out", str(out), "--seed", str(seed)],
        check=True,
        capture_output=True,
        text=True,
    )


def _hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_seed_42_is_byte_identical_across_runs(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    _run(first, 42)
    _run(second, 42)
    hashes = _hashes(first)
    assert hashes == _hashes(second)
    assert "ledger/demo-ledger.json" in hashes
    assert "expected/oracle.json" in hashes


def test_ledger_and_oracle_exist_and_parse(tmp_path: Path) -> None:
    _run(tmp_path, 42)
    ledger = json.loads((tmp_path / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
    oracle = json.loads((tmp_path / "expected" / "oracle.json").read_text(encoding="utf-8"))

    assert ledger["schema"] == 1
    assert set(ledger["fx_rates"]) == {"USD"}  # the only foreign currency of the demo
    assert len(ledger["accounts"]) == 11  # 6 bank accounts (credit card included) + 5 ledger-only
    assert len(ledger["instruments"]) == 14  # 8 bank instruments + 6 ledger-only
    assert ledger["movements"]
    assert {row["currency"] for row in ledger["movements"]} == {"EUR", "USD"}
    usd_accounts = {acc["id"] for acc in ledger["accounts"] if acc["currency"] == "USD"}
    usd_rows = [row for row in ledger["movements"] if row["currency"] == "USD"]
    assert all(row["account_id"] in usd_accounts for row in usd_rows)
    # Own-account transfers are paired on both sides; an unpaired transfer_in has cost_override.
    ids = {row["id"]: row for row in ledger["movements"]}
    for row in ledger["movements"]:
        if row["type"] in ("transfer_out", "transfer_in") and row["cost_override"] is None:
            assert ids[row["transfer_peer_id"]]["transfer_peer_id"] == row["id"]

    assert oracle["schema"] == 1
    assert oracle["as_of"] == "2025-12-31"
    household_full = [
        row
        for row in oracle["performance"]
        if row["scope"] == {"kind": "household", "ref": None} and row["period"] == "full"
    ]
    assert len(household_full) == 1
    assert household_full[0]["twr"] is not None
    assert len(oracle["performance"]) == (1 + 11 + 14) * 6  # household, accounts, instruments


@pytest.mark.slow
@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_other_seeds_generate_without_errors(tmp_path: Path, seed: int) -> None:
    _run(tmp_path, seed)
    assert (tmp_path / "ledger" / "demo-ledger.json").is_file()
    assert (tmp_path / "expected" / "oracle.json").is_file()


def _assert_ledger_only_coverage(ledger: dict[str, object]) -> None:
    """The ledger-only scenario exercises the SPEC cases the bank files do not reach."""
    accounts = {row["id"]: row for row in ledger["accounts"]}  # type: ignore[index]
    rows = ledger["movements"]  # type: ignore[index]
    outside = {key for key, acc in accounts.items() if not acc["cash_tracking"]}
    assert outside, "an account without cash (EXTERIOR pocket)"
    assert any(acc["settlement_account_id"] for acc in accounts.values())
    assert any(
        row["account_id"] in outside and row["type"] == "fee" and row["instrument_id"] is None
        for row in rows
    ), "custody fee charged outside"
    assert any(row["type"] == "fee" and (row["units"] or "").startswith("-") for row in rows)
    assert any(row["type"] == "adjustment" and (row["units"] or "").startswith("-") for row in rows)
    assert any(
        row["type"] == "transfer_in" and row["transfer_peer_id"] is None and row["cost_override"]
        for row in rows
    ), "unpaired transfer_in with cost_override"
    by_id = {row["id"]: row for row in rows}
    in_transit = [
        date.fromisoformat(by_id[row["transfer_peer_id"]]["trade_date"])
        - date.fromisoformat(row["trade_date"])
        for row in rows
        if row["type"] == "transfer_out"
        and by_id[row["transfer_peer_id"]]["trade_date"] != row["trade_date"]
    ]
    assert in_transit, "a paired transfer in transit"
    assert all(1 <= gap.days <= 5 for gap in in_transit)
    assert "USD" in ledger["fx_rates"]  # type: ignore[operator]
    assert any(row["currency"] == "USD" for row in rows)
    _assert_listed_instruments(ledger)


def _assert_listed_instruments(ledger: dict[str, object]) -> None:
    """An ETC (EUR) and a stock (USD) with QZ tickers, bought at least a year before the end."""
    instruments = {
        row["kind"]: row
        for row in ledger["instruments"]  # type: ignore[index]
        if row["kind"] in ("etc", "stock")
    }  # type: ignore[index]
    assert set(instruments) == {"etc", "stock"}
    etc, stock = instruments["etc"], instruments["stock"]
    assert (etc["asset_class"], etc["currency"]) == ("commodity", "EUR")
    assert (stock["asset_class"], stock["currency"]) == ("equity", "USD")
    tickers = [row["ticker"] for row in ledger["instruments"] if row["ticker"] is not None]  # type: ignore[index]
    assert len(set(tickers)) == len(tickers)
    for row in (etc, stock):
        assert row["isin"].startswith("QZ")
        assert row["ticker"].startswith("QZ")
        assert re.fullmatch(r"[A-Z0-9.^=-]{1,20}", row["ticker"])
    rows = ledger["movements"]  # type: ignore[index]
    for ins in (etc, stock):
        mine = sorted(
            (r for r in rows if r["instrument_id"] == ins["id"]),  # type: ignore[index]
            key=lambda r: r["trade_date"],
        )
        assert mine[0]["type"] == "buy"
        assert mine[0]["trade_date"] <= "2024-12-31", "first movement a year before the end"
    assert any(r["type"] == "sell" and r["instrument_id"] == etc["id"] for r in rows)  # type: ignore[index]


@pytest.mark.slow
def test_seeds_differ_in_movements_and_cover_the_ledger_only_scenario(tmp_path: Path) -> None:
    movement_lists: dict[int, str] = {}
    for seed in (1, 2, 3, 4, 5):
        out = tmp_path / str(seed)
        _run(out, seed)
        ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
        movement_lists[seed] = json.dumps(ledger["movements"], sort_keys=True)
        _assert_ledger_only_coverage(ledger)
    assert len(set(movement_lists.values())) == len(movement_lists), "seeds must differ pairwise"


def test_seed_42_covers_the_ledger_only_scenario(tmp_path: Path) -> None:
    _run(tmp_path, 42)
    ledger = json.loads((tmp_path / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
    _assert_ledger_only_coverage(ledger)
