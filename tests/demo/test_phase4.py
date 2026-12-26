"""Phase 4 demo fixtures (SPEC 13, phase 4, criteria 1 and 5): cash statements with a balance,
positions at three dates, and the initial-load fixture (trimmed ledger and opening oracle).

The generator runs once per module (seed 42) and once more for the determinism check. Nothing here
imports app/: the expectations are JSON written by the generator, and the figures are checked
against demo/reference.py only (loaded by path, like tests/demo/test_reference.py).
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
GENERATOR = REPO / "demo" / "generate.py"
REFERENCE = REPO / "demo" / "reference.py"
PROFILES = REPO / "demo" / "profiles"
END = date(2025, 12, 31)
CUTOFF = date(2022, 12, 30)
LATE = date(2024, 12, 31)
UNITS_TOLERANCE = Decimal("0.001")
CASH_TOLERANCE = Decimal("0.01")
DECIMAL_TEXT = re.compile(r"-?\d+(\.\d+)?")

# Account id -> (code, sheet name in the positions files, cash statement, its profile).
BANK = {
    1: (
        "CC01",
        "Cuenta corriente conjunta",
        "banco_cuenta_corriente.csv",
        "cuenta_bancaria_csv.yaml",
    ),
    2: ("AH01", "Cuenta ahorro privativa", "banco_cuenta_ahorro.csv", "cuenta_ahorro_csv.yaml"),
    3: (
        "DP01",
        "Deposito a plazo privativo",
        "extracto_deposito_efectivo.csv",
        "extracto_deposito_efectivo_csv.yaml",
    ),
    4: (
        "FD01",
        "Fondos conjunta",
        "fondos_gestora_efectivo.csv",
        "fondos_gestora_efectivo_csv.yaml",
    ),
    5: (
        "BR01",
        "Valores conjunta",
        "operaciones_broker_efectivo.xlsx",
        "operaciones_broker_efectivo_xlsx.yaml",
    ),
    6: (
        "TC01",
        "Tarjeta de crédito",
        "tarjeta_credito_extracto.csv",
        "tarjeta_credito_csv.yaml",
    ),
}
POSITION_FILES = {
    date(2022, 12, 30): "posiciones_2022-12-30.xlsx",
    LATE: "posiciones_2024-12-31.xlsx",
    END: "posiciones_2025-12-31.xlsx",
}
COST_FILE = "posiciones_2022-12-30_coste.xlsx"
NEW_FILES = [
    "ledger/demo-ledger-trimmed.json",
    "expected/opening_trimmed.json",
    "fondos_gestora_efectivo.csv",
    "extracto_deposito_efectivo.csv",
    "operaciones_broker_efectivo.xlsx",
    "posiciones_2022-12-30.xlsx",
    "posiciones_2022-12-30_coste.xlsx",
    "posiciones_2024-12-31.xlsx",
    "posiciones_2025-12-31.xlsx",
    "expected/imports/fondos_gestora_efectivo.csv.json",
    "expected/imports/extracto_deposito_efectivo.csv.json",
    "expected/imports/operaciones_broker_efectivo.xlsx.json",
    "expected/imports/posiciones_2022-12-30.xlsx.json",
    "expected/imports/posiciones_2022-12-30_coste.xlsx.json",
    "expected/imports/posiciones_2024-12-31.xlsx.json",
    "expected/imports/posiciones_2025-12-31.xlsx.json",
    "tarjeta_credito_extracto.csv",
    "expected/imports/tarjeta_credito_extracto.csv.json",
]


def _load_reference() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_reference", REFERENCE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ref = _load_reference()


def _run(out: Path) -> None:
    # Trusted command: this interpreter and the repository's own generator script.
    subprocess.run(  # noqa: S603
        [sys.executable, str(GENERATOR), "--out", str(out), "--seed", "42"],
        check=True,
        capture_output=True,
        text=True,
    )


def _read(out: Path, name: str) -> Any:
    return json.loads((out / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("phase4")
    _run(target)
    return target


@pytest.fixture(scope="module")
def full(out: Path) -> dict[str, Any]:
    result: dict[str, Any] = _read(out, "ledger/demo-ledger.json")
    return result


@pytest.fixture(scope="module")
def oracle_at(full: dict[str, Any]) -> dict[date, dict[str, Any]]:
    """Reference oracle of the full book at each date the fixtures use (reference only)."""
    return {day: ref.compute_oracle(full, as_of=day) for day in (CUTOFF, LATE, END)}


def _expect(out: Path, name: str) -> dict[str, Any]:
    result: dict[str, Any] = _read(out, f"expected/imports/{name}.json")
    return result


def _cash_of(oracle: dict[str, Any], account: int) -> Decimal:
    rows = [row for row in oracle["cash"] if row["account_id"] == account]
    assert len(rows) == 1, account
    return Decimal(rows[0]["balance"])


def _holdings_of(oracle: dict[str, Any], account: int) -> dict[int, dict[str, Any]]:
    return {row["instrument_id"]: row for row in oracle["holdings"] if row["account_id"] == account}


def _isin_ids(full: dict[str, Any]) -> dict[int, str]:
    return {row["id"]: row["isin"] for row in full["instruments"]}


# ---------------------------------------------------------------- criterion 1: files and statements


def test_phase_4_files_are_written(out: Path) -> None:
    for name in NEW_FILES:
        assert (out / name).is_file(), name


def test_every_account_with_cash_has_a_statement_with_a_balance(
    out: Path, full: dict[str, Any]
) -> None:
    # The ledger-only scenario (accounts 7 to 11) has cash too, but it never reaches a file.
    bank_cash = {acc["id"] for acc in full["accounts"] if acc["cash_tracking"] and acc["id"] <= 6}
    assert bank_cash == set(BANK)
    for account, (code, _sheet, file_name, profile_name) in BANK.items():
        expect = _expect(out, file_name)
        profile = yaml.safe_load((PROFILES / profile_name).read_text(encoding="utf-8"))
        assert profile["kind"] == "cash", code
        assert profile["cash"]["balance_check"] is True, code
        assert "balance" in profile["columns"], code
        assert expect["kind"] == "cash"
        assert expect["profile"] == profile_name, code
        rows = expect["rows"]
        balance = expect["balance_check"]
        assert balance["rows"] == rows["ok"] + rows["ignored"], code
        assert balance["mismatches"] == 0, code
        assert expect["last_balance"]["account_id"] == account, code


def test_last_balance_of_each_statement_is_the_cash_at_the_end(
    out: Path, oracle_at: dict[date, dict[str, Any]]
) -> None:
    end = oracle_at[END]
    for account, (_code, _sheet, file_name, _profile) in BANK.items():
        last = _expect(out, file_name)["last_balance"]
        assert date.fromisoformat(last["date"]) <= END
        assert Decimal(last["amount"]) == _cash_of(end, account), file_name


def _rows(path: Path, delimiter: str, encoding: str) -> list[list[str]]:
    with path.open(encoding=encoding, newline="") as handle:
        return list(csv.reader(handle, delimiter=delimiter))


def _coherence_breaks(rows: list[list[str]]) -> list[int]:
    """Rows where saldo_i - saldo_{i-1} != importe_i (SPEC 5.7), first row against its own
    opening: its saldo minus its importe. Returns the indexes of the breaking rows."""
    header = rows[0]
    amount_at, balance_at = header.index("Importe"), header.index("Saldo")
    previous = Decimal(rows[1][balance_at]) - Decimal(rows[1][amount_at])
    breaks: list[int] = []
    for index, row in enumerate(rows[1:], start=1):
        if Decimal(row[balance_at]) - previous != Decimal(row[amount_at]):
            breaks.append(index)
        previous = Decimal(row[balance_at])
    return breaks


@pytest.mark.parametrize(
    ("file_name", "delimiter"),
    [("fondos_gestora_efectivo.csv", ";"), ("extracto_deposito_efectivo.csv", ",")],
)
def test_csv_statements_are_coherent_and_a_sign_flip_is_seen(
    out: Path, file_name: str, delimiter: str
) -> None:
    rows = _rows(out / file_name, delimiter, "utf-8")
    assert _coherence_breaks(rows) == []
    flipped = [list(row) for row in rows]
    amount_at = flipped[0].index("Importe")
    target = len(flipped) // 2
    flipped[target][amount_at] = str(-Decimal(flipped[target][amount_at]))
    assert _coherence_breaks(flipped) != []


# ---------------------------------------------------------------- criterion 1: positions


def test_positions_cover_every_account_with_cash_at_three_dates(out: Path) -> None:
    sheets = {sheet for _code, sheet, _f, _p in BANK.values()}
    for day, file_name in [*POSITION_FILES.items(), (CUTOFF, COST_FILE)]:
        expect = _expect(out, file_name)
        assert date.fromisoformat(expect["as_of"]) == day
        assert {row["sheet"] for row in expect["cash"]} == sheets, file_name
        assert {row["sheet"] for row in expect["positions"]} <= sheets, file_name
        assert expect["rows"]["ok"] == len(expect["positions"]) + len(expect["cash"])


def test_declared_positions_are_the_reference_values_and_reconcile(
    out: Path, full: dict[str, Any], oracle_at: dict[date, dict[str, Any]]
) -> None:
    isins = _isin_ids(full)
    for day, file_name in [*POSITION_FILES.items(), (CUTOFF, COST_FILE)]:
        expect = _expect(out, file_name)
        oracle = oracle_at[day]
        declared = {
            (row["sheet"], row["isin"]): (Decimal(row["units"]), Decimal(row["value"]))
            for row in expect["positions"]
        }
        expected_keys = set()
        for account, (_code, sheet, _f, _p) in BANK.items():
            for instrument_id, held in _holdings_of(oracle, account).items():
                key = (sheet, isins[instrument_id])
                expected_keys.add(key)
                units, value = declared[key]
                assert units == Decimal(held["units"]), (file_name, key)
                assert value == _cents(Decimal(held["value"])), (file_name, key)
        assert set(declared) == expected_keys, file_name
        cash = {row["sheet"]: Decimal(row["value"]) for row in expect["cash"]}
        for account, (_code, sheet, _f, _p) in BANK.items():
            assert cash[sheet] == _cents(_cash_of(oracle, account)), (file_name, sheet)

        tolerance = expect["reconciliation"]["tolerance"]
        assert Decimal(tolerance["units"]) == UNITS_TOLERANCE
        assert Decimal(tolerance["cash"]) == CASH_TOLERANCE
        accounts = {row["account_id"]: row for row in expect["reconciliation"]["accounts"]}
        assert set(accounts) == set(BANK), file_name
        for account, row in accounts.items():
            assert abs(Decimal(row["cash"]["delta"])) <= CASH_TOLERANCE, (file_name, account)
            assert row["cash"]["ok"] is True
            assert Decimal(row["cash"]["calculated"]) == _cash_of(oracle, account)
            for unit_row in row["units"]:
                delta = Decimal(unit_row["delta"])
                assert abs(delta) <= UNITS_TOLERANCE, (file_name, unit_row["isin"])
                assert unit_row["ok"] is True


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def test_cost_file_and_no_cost_file_describe_the_same_snapshot(
    out: Path, full: dict[str, Any], oracle_at: dict[date, dict[str, Any]]
) -> None:
    plain = _expect(out, POSITION_FILES[date(2022, 12, 30)])
    coste = _expect(out, COST_FILE)
    assert plain["cash"] == coste["cash"]
    assert [
        (row["sheet"], row["isin"], row["units"], row["value"]) for row in plain["positions"]
    ] == [(row["sheet"], row["isin"], row["units"], row["value"]) for row in coste["positions"]]
    assert all("cost" not in row for row in plain["positions"])
    isins = _isin_ids(full)
    at_cutoff = oracle_at[CUTOFF]
    for row in coste["positions"]:
        account = next(a for a, (_c, s, _f, _p) in BANK.items() if s == row["sheet"])
        instrument = next(i for i, isin in isins.items() if isin == row["isin"])
        assert Decimal(row["cost"]) == Decimal(_holdings_of(at_cutoff, account)[instrument]["cost"])


# ---------------------------------------------------------------- criterion 5: initial load


def test_trimmed_ledger_is_the_bank_book_after_the_cutoff(out: Path, full: dict[str, Any]) -> None:
    trimmed = _read(out, "ledger/demo-ledger-trimmed.json")
    assert {acc["id"] for acc in trimmed["accounts"]} == set(BANK)
    assert {ins["id"] for ins in trimmed["instruments"]} == set(range(1, 9))
    assert {inst["id"] for inst in trimmed["institutions"]} <= {1, 2, 3}
    assert trimmed["period"]["start"] == "2023-01-01"
    assert trimmed["fx_rates"] == {}
    assert set(trimmed["prices"]) == {str(i) for i in range(1, 9)}
    assert trimmed["prices"] == {k: v for k, v in full["prices"].items() if int(k) <= 8}

    def kept_by_rule(row: dict[str, Any]) -> bool:
        first = date(2022, 12, 1) if row["account_id"] == 2 else date(2023, 1, 1)
        return row["account_id"] in BANK and date.fromisoformat(row["trade_date"]) >= first

    expected_ids = {row["id"] for row in full["movements"] if kept_by_rule(row)}
    kept = {row["id"]: row for row in trimmed["movements"]}
    assert set(kept) == expected_ids
    by_id = {row["id"]: row for row in full["movements"]}
    for movement_id, row in kept.items():
        assert row == by_id[movement_id], movement_id
        if row["transfer_peer_id"] is not None:
            assert kept[row["transfer_peer_id"]]["transfer_peer_id"] == movement_id
    assert all(row["type"] != "split" for row in kept.values())


def test_only_accounts_without_earlier_movements_get_an_opening(out: Path) -> None:
    opening = _read(out, "expected/opening_trimmed.json")
    trimmed = _read(out, "ledger/demo-ledger-trimmed.json")
    assert opening["cutoff"] == CUTOFF.isoformat()
    eligible = set()
    for account in opening["accounts"]:
        on_or_before = [
            row
            for row in trimmed["movements"]
            if row["account_id"] == account["account_id"]
            and date.fromisoformat(row["trade_date"]) <= CUTOFF
        ]
        assert account["movements_on_or_before_cutoff"] == len(on_or_before)
        assert account["eligible"] == (len(on_or_before) == 0)
        if account["eligible"]:
            eligible.add(account["account_id"])
    # One account keeps a movement on or before the cutoff: the rule must leave it out. The credit
    # card has no movement before the cutoff in the trimmed book and owes nothing then (its last
    # settlement is on 2022-12-26), so it is eligible with a zero opening: no line is proposed.
    assert eligible == {1, 3, 4, 5, 6}
    ah01 = next(a for a in opening["accounts"] if a["code"] == "AH01")
    assert ah01["movements_on_or_before_cutoff"] == 2
    assert ah01["eligible"] is False
    for variant in opening["variants"].values():
        assert {line["account_id"] for line in variant["opening"]} <= eligible


def test_opening_lines_match_the_reference_at_the_cutoff(
    out: Path, full: dict[str, Any], oracle_at: dict[date, dict[str, Any]]
) -> None:
    opening = _read(out, "expected/opening_trimmed.json")
    at_cutoff = oracle_at[CUTOFF]
    isins = _isin_ids(full)
    for name, variant in opening["variants"].items():
        cash_lines = {
            line["account_id"]: Decimal(line["amount"])
            for line in variant["opening"]
            if line["kind"] == "cash"
        }
        for account in (1, 3, 4, 5):
            balance = _cash_of(at_cutoff, account)
            if balance == 0:
                assert account not in cash_lines
            else:
                assert cash_lines[account] == balance, (name, account)
        lines = {
            (line["account_id"], line["instrument_id"]): line
            for line in variant["opening"]
            if line["kind"] == "position"
        }
        wanted = {
            (account, instrument)
            for account in (1, 3, 4, 5)
            for instrument in _holdings_of(at_cutoff, account)
        }
        assert set(lines) == wanted, name
        for (account, instrument), line in lines.items():
            held = _holdings_of(at_cutoff, account)[instrument]
            assert line["isin"] == isins[instrument]
            assert Decimal(line["units"]) == Decimal(held["units"])
            assert Decimal(line["price"]) == Decimal(held["price"])
            assert Decimal(line["value"]) == _cents(Decimal(held["value"]))
            if name == "con_coste":
                assert Decimal(line["cost"]) == Decimal(held["cost"]), (account, instrument)
            else:
                assert Decimal(line["cost"]) == Decimal(line["value"]), (account, instrument)
                gap = abs(Decimal(line["value"]) - Decimal(line["units"]) * Decimal(line["price"]))
                # Cents of the declared value against units x price (money has 4 decimals).
                assert gap <= Decimal("0.006"), (account, instrument)
    assert opening["variants"]["con_coste"]["warning"] is None
    assert opening["variants"]["sin_coste"]["warning"] == "W_OPENING_COST_ESTIMATED"
    assert opening["variants"]["con_coste"]["file"] == COST_FILE
    assert opening["variants"]["sin_coste"]["file"] == POSITION_FILES[date(2022, 12, 30)]


def test_final_state_of_eligible_accounts_equals_the_full_book(out: Path) -> None:
    """Units, cash and values after the opening and the trimmed movements equal the full book's
    at the end: the opening and the movements after it are the whole history of those accounts."""
    opening = _read(out, "expected/opening_trimmed.json")
    end = _read(out, "expected/oracle.json")
    eligible = {a["account_id"] for a in opening["accounts"] if a["eligible"]}
    for name, variant in opening["variants"].items():
        final = variant["final"]
        for account in final["accounts"]:
            if account["account_id"] not in eligible:
                continue
            full_row = next(
                a for a in end["account_values"] if a["account_id"] == account["account_id"]
            )
            assert Decimal(account["value"]) == Decimal(full_row["value"]), (name, account)
            full_cash = next(
                c["balance"] for c in end["cash"] if c["account_id"] == account["account_id"]
            )
            assert Decimal(account["cash"]) == Decimal(full_cash), (name, account)
        for held in final["holdings"]:
            if held["account_id"] not in eligible:
                continue
            twin = next(
                h
                for h in end["holdings"]
                if h["account_id"] == held["account_id"]
                and h["instrument_id"] == held["instrument_id"]
            )
            assert Decimal(held["units"]) == Decimal(twin["units"]), (name, held["isin"])
            assert Decimal(held["value"]) == Decimal(twin["value"]), (name, held["isin"])
        assert {
            (h["account_id"], h["instrument_id"])
            for h in final["holdings"]
            if h["account_id"] in eligible
        } == {
            (h["account_id"], h["instrument_id"])
            for h in end["holdings"]
            if h["account_id"] in eligible
        }


def test_fifo_cost_without_sales_is_the_opening_cost_plus_the_purchases(out: Path) -> None:
    """Hand check of the live cost: a holding with no sale after the cutoff costs its opening cost
    plus what was paid for its purchases (the FIFO lots keep the cost of their purchases)."""
    opening = _read(out, "expected/opening_trimmed.json")
    trimmed = _read(out, "ledger/demo-ledger-trimmed.json")
    checked = 0
    for name, variant in opening["variants"].items():
        ids = {ins["id"]: ins["isin"] for ins in trimmed["instruments"]}
        sold = {
            (row["account_id"], row["instrument_id"])
            for row in trimmed["movements"]
            if row["instrument_id"] is not None
            and (
                row["type"] in ("sell", "transfer_out", "fee")
                or (row["units"] or "").startswith("-")
            )
        }
        for held in variant["final"]["holdings"]:
            key = (held["account_id"], held["instrument_id"])
            if key in sold:
                continue
            opened = next(
                line
                for line in variant["opening"]
                if line["kind"] == "position" and (line["account_id"], line["instrument_id"]) == key
            )
            paid = sum(
                (
                    -Decimal(row["amount"])
                    for row in trimmed["movements"]
                    if (row["account_id"], row["instrument_id"]) == key and row["type"] == "buy"
                ),
                Decimal(0),
            )
            assert Decimal(held["cost"]) == Decimal(opened["cost"]) + paid, (name, ids[key[1]])
            checked += 1
    assert checked >= 3  # e.g. the bank fund F1 and the two broker ETFs E1 and E2


def test_fixed_scale_decimal_text_only(out: Path) -> None:
    """Every amount, price and unit of the initial-load and positions fixtures is decimal text."""

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")
        elif isinstance(value, float):
            raise AssertionError(f"float at {path}")
        elif isinstance(value, str) and path.rsplit(".", 1)[-1] in {
            "amount",
            "cost",
            "value",
            "units",
            "price",
            "cash",
            "balance",
            "declared",
            "calculated",
            "delta",
        }:
            assert DECIMAL_TEXT.fullmatch(value), path

    walk(_read(out, "expected/opening_trimmed.json"), "opening")
    for file_name in (*POSITION_FILES.values(), COST_FILE):
        walk(_expect(out, file_name), file_name)


@pytest.mark.slow
def test_phase_4_files_are_byte_identical_across_runs(out: Path, tmp_path: Path) -> None:
    second = tmp_path / "second"
    _run(second)

    def digest(root: Path, name: str) -> str:
        return hashlib.sha256((root / name).read_bytes()).hexdigest()

    for name in NEW_FILES:
        assert digest(out, name) == digest(second, name), name
