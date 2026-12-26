"""Expected import results and book consistency of the demo (SPEC 13, phase 3 criteria 1, 7, 17;
phase 4 criteria 1 and 5 through tests/demo/test_phase4.py).

The generator runs once per module (seed 42, with --large). Nothing here imports app/: the
expected results are JSON written by the generator from its own rows, and the profiles are read as
plain YAML. The import itself is checked in the integration tests.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
GENERATOR = REPO / "demo" / "generate.py"
PROFILES = REPO / "demo" / "profiles"
LARGE_ROWS = 10_000

IMPORTABLE = {
    "fondos_gestora_operaciones.csv": "fondos_gestora_csv.yaml",
    "banco_cuenta_corriente.csv": "cuenta_bancaria_csv.yaml",
    "banco_cuenta_ahorro.csv": "cuenta_ahorro_csv.yaml",
    "operaciones_broker.xls": "operaciones_broker_html.yaml",
    "tarjeta_credito_extracto.csv": "tarjeta_credito_csv.yaml",
    "extracto_deposito.xlsx": "extracto_deposito_xlsx.yaml",
    "posiciones_2025-12-31.xlsx": "posiciones_xlsx.yaml",
    "precios_historicos.xls": "precios_gestora_xls.yaml",
    "fondos_gestora_operaciones_grande.csv": "fondos_gestora_csv.yaml",
    # Phase 4: cash statements of the accounts whose cash is not in the bank files.
    "fondos_gestora_efectivo.csv": "fondos_gestora_efectivo_csv.yaml",
    "extracto_deposito_efectivo.csv": "extracto_deposito_efectivo_csv.yaml",
    "operaciones_broker_efectivo.xlsx": "operaciones_broker_efectivo_xlsx.yaml",
    # Phase 4: positions at three dates; the 2022-12-30 pair is one snapshot with and without cost.
    "posiciones_2024-12-31.xlsx": "posiciones_xlsx.yaml",
    "posiciones_2022-12-30.xlsx": "posiciones_xlsx.yaml",
    "posiciones_2022-12-30_coste.xlsx": "posiciones_coste_xlsx.yaml",
}


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("demo")
    # Trusted command: this interpreter and the repository's own generator script.
    subprocess.run(  # noqa: S603
        [sys.executable, str(GENERATOR), "--out", str(target), "--seed", "42", "--large"],
        check=True,
        capture_output=True,
        text=True,
    )
    return target


def _expected(out: Path, name: str) -> dict[str, Any]:
    data = json.loads((out / "expected" / "imports" / f"{name}.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_one_expected_result_per_importable_file(out: Path) -> None:
    written = {p.name[: -len(".json")] for p in (out / "expected" / "imports").glob("*.json")}
    assert written == set(IMPORTABLE)
    for name in IMPORTABLE:
        assert (out / name).is_file(), name


# The three phase 4 statements of accounts whose movements come from an operations file.
STATEMENTS_ONLY_BALANCE = {
    "fondos_gestora_efectivo.csv",
    "extracto_deposito_efectivo.csv",
    "operaciones_broker_efectivo.xlsx",
}


@pytest.mark.parametrize("name", sorted(IMPORTABLE))
def test_expected_result_is_well_formed(out: Path, name: str) -> None:
    data = _expected(out, name)
    assert data["schema"] == 1
    assert data["file"] == name
    assert data["profile"] == IMPORTABLE[name]
    profile = yaml.safe_load((PROFILES / IMPORTABLE[name]).read_text(encoding="utf-8"))
    assert data["kind"] == profile["kind"]
    rows = data["rows"]
    assert set(rows) == {"ok", "duplicate", "ignored", "skipped", "error"}
    assert rows["error"] == 0
    assert rows["duplicate"] == 0
    if name in STATEMENTS_ONLY_BALANCE:  # every row is `ignore`: only the balance is stored
        assert rows["ok"] == 0
        assert rows["ignored"] > 0
        assert data["last_balance"] is not None
        assert data["totals"] == []
    else:
        assert rows["ok"] > 0
    for field in ("totals", "units", "transfers", "prices", "positions", "cash"):
        assert field in data


def test_totals_and_units_follow_the_book_signs(out: Path) -> None:
    broker = _expected(out, "operaciones_broker.xls")
    types = {t["type"]: t for t in broker["totals"]}
    assert {"buy", "sell", "dividend", "fee", "fee_refund", "transfer_in"} <= set(types)
    assert Decimal(types["buy"]["amount"]) < 0 < Decimal(types["dividend"]["amount"])
    assert types["fee_refund"]["count"] >= 1
    for row in broker["units"]:
        assert Decimal(row["units"]) > 0 or row["isin"].startswith("QZ")


def test_cash_statement_has_a_paired_transfer_across_files(out: Path) -> None:
    current = _expected(out, "banco_cuenta_corriente.csv")
    assert current["transfers"]["paired_with_other_files"] >= 100
    assert current["balance_check"] == {"rows": current["rows"]["ok"], "mismatches": 0}
    fund = _expected(out, "fondos_gestora_operaciones.csv")
    assert fund["transfers"]["paired_in_file"] >= 1, "the fund switch pairs inside the file"


def test_prices_expected_count_matches_the_book(out: Path) -> None:
    data = _expected(out, "precios_historicos.xls")
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
    # Instruments 1 to 8 are the bank instruments; 9 to 14 exist only in the ledger (LEDGER_FORMAT).
    days = {
        instrument_id: len(series)
        for instrument_id, series in ledger["prices"].items()
        if int(instrument_id) <= 8
    }
    assert len(days) == 8
    assert data["rows"]["ok"] + data["rows"]["ignored"] + data["rows"]["skipped"] == sum(
        days.values()
    )
    assert data["prices"]["count"] == data["rows"]["ok"]
    assert len(data["prices"]["by_instrument"]) == 8


def test_large_file_has_ten_thousand_rows(out: Path) -> None:
    data = _expected(out, "fondos_gestora_operaciones_grande.csv")
    assert data["rows"]["ok"] == LARGE_ROWS
    text = (out / "fondos_gestora_operaciones_grande.csv").read_text(encoding="utf-8")
    assert text.count("\n") >= LARGE_ROWS + 2  # header, rows, footer


def test_current_account_has_counterparties_for_the_rule_concepts(out: Path) -> None:
    """SPEC 5.10 concepts: salary, rent, groceries with a refund, fund purchase, fee, interest,
    and a movement with no rule."""
    with (out / "banco_cuenta_corriente.csv").open(encoding="iso-8859-1", newline="") as fh:
        rows = list(csv.reader(fh, delimiter=";"))
    header = next(i for i, row in enumerate(rows) if row[:2] == ["Fecha", "Fecha valor"])
    columns = rows[header]
    concept = columns.index("Concepto")
    party = columns.index("Contraparte")
    seen = {row[concept]: row[party] for row in rows[header + 1 :] if len(row) > concept}
    assert seen["Nomina mensual ficticia"] == "Empresa Ficticia SL"
    assert seen["Recibo alquiler piso demo"] == "Inmobiliaria Ficticia SA"
    assert seen["Compra QZ MARKET"] == "QZ Market Demo"
    assert seen["Devolucion QZ MARKET"] == "QZ Market Demo"
    assert seen["Compra de fondos (traspaso a la gestora)"] == "Gestora Inventada"
    assert seen["Comision de mantenimiento"] == "Banco Ficticio"
    assert seen["Intereses cuenta corriente"] == "Banco Ficticio"
    assert seen["Movimiento sin clasificar ficticio"] == "Entidad Muestra"


def test_binary_containers_are_well_formed(out: Path) -> None:
    xls = (out / "precios_historicos.xls").read_bytes()
    assert xls[:8] == bytes.fromhex("D0CF11E0A1B11AE1"), "OLE2 signature"
    assert b"\x09\x08\x10\x00\x00\x06" in xls, "BIFF8 BOF record of the workbook"
    xlsx = (out / "posiciones_2025-12-31.xlsx").read_bytes()
    assert xlsx[:2] == b"PK"
    assert b"[Content_Types].xml" in xlsx


def test_demo_splits_keep_units_proportional(out: Path) -> None:
    """Walk the book in SPEC 4.3 order (a split first in its day): at each split the units of the
    account and instrument are the units before, times to / from, and they are never zero."""
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
    ordered = sorted(
        ledger["movements"],
        key=lambda m: (m["trade_date"], m["type"] != "split", m["seq"], m["id"]),
    )
    units: dict[tuple[int, int], Decimal] = defaultdict(lambda: Decimal(0))
    seen: set[tuple[int, int]] = set()
    as_of = json.loads((out / "expected" / "oracle.json").read_text(encoding="utf-8"))["as_of"]
    for movement in ordered:
        if movement["trade_date"] > as_of:
            break
        key = (movement["account_id"], movement["instrument_id"])
        if movement["type"] == "split":
            assert units[key] > 0, "the account holds the instrument on the split day"
            units[key] = (
                units[key] * Decimal(movement["split_to"]) / Decimal(movement["split_from"])
            )
            seen.add((movement["split_from"], movement["split_to"]))
        elif movement["units"] is not None:
            units[key] += Decimal(movement["units"])
    assert seen == {(1, 10), (10, 1)}
    # The walk, with every split applied, ends where the independent oracle says (8 decimals).
    oracle = json.loads((out / "expected" / "oracle.json").read_text(encoding="utf-8"))
    held = {(h["account_id"], h["instrument_id"]): Decimal(h["units"]) for h in oracle["holdings"]}
    tolerance = Decimal("0.000001")
    assert {k for k, v in units.items() if abs(v) > tolerance} == set(held)
    for key in held:
        assert abs(units[key] - held[key]) <= tolerance, key


def test_demo_splits_change_the_quote_scale_on_their_day(out: Path) -> None:
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text(encoding="utf-8"))
    for movement in ledger["movements"]:
        if movement["type"] != "split":
            continue
        series = ledger["prices"][str(movement["instrument_id"])]
        index = next(i for i, (day, _) in enumerate(series) if day == movement["trade_date"])
        before = Decimal(series[index - 1][1])
        on_day = Decimal(series[index][1])
        factor = Decimal(movement["split_to"]) / Decimal(movement["split_from"])
        assert abs(on_day / before - 1 / factor) < Decimal("0.2"), movement["trade_date"]


def test_generation_is_deterministic_for_the_large_mode(out: Path, tmp_path: Path) -> None:
    subprocess.run(  # noqa: S603
        [sys.executable, str(GENERATOR), "--out", str(tmp_path), "--seed", "42", "--large"],
        check=True,
        capture_output=True,
    )
    left = hashlib.sha256((out / "fondos_gestora_operaciones_grande.csv").read_bytes())
    right = hashlib.sha256((tmp_path / "fondos_gestora_operaciones_grande.csv").read_bytes())
    assert left.hexdigest() == right.hexdigest()


def test_quote_file_and_fixed_format_csv_come_from_the_same_book(out: Path) -> None:
    fixed = (out / "precios_diarios.csv").read_text(encoding="utf-8").splitlines()
    assert fixed[0] == "instrument;date;price;currency"
    assert len(fixed) - 1 == 8 * 1304
    assert date.fromisoformat(fixed[1].split(";")[1]) == date(2021, 1, 1)
