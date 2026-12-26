"""Invented community-catalog folders for the tests (nothing here is a real format)."""

from __future__ import annotations

import json
from pathlib import Path

from app.prices.validate import isin_check_digit_ok

META = """\
institution: Invented Bank A
country: es
document: Invented ledger download
contributed: "2026-12-01"
tested_with: "2026-11"
"""


def make_isin(prefix: str, body: str) -> str:
    """An ISIN-shaped code with a valid check digit (``body`` has 9 characters)."""
    for digit in "0123456789":
        code = f"{prefix}{body}{digit}"
        if isin_check_digit_ok(code):
            return code
    raise AssertionError("no check digit")  # pragma: no cover


def make_iban(country: str, bban: str) -> str:
    rearranged = bban + country + "00"
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return f"{country}{98 - int(digits) % 97:02d}{bban}"


QZ_ISIN = make_isin("QZ", "A1B2C3D4E")  # letters inside: no run of 8 digits
OTHER_ISIN = make_isin("DE", "ABCDEFGHI")

PROFILE_A = """\
schema: 1
name: Invented Bank A - ledger
kind: cash
match:
  headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns:
  date: "Quuxmove date"
  external_id: "Zorbland ref"
  description: "Memo"
  amount: "Blargo amount"
  currency: "Ccy"
formats: {date: ["%Y-%m-%d"], decimal: ","}
amount: {mode: signed}
types: {otherwise: by_sign}
"""

SAMPLE_A = f"""\
Zorbland ref;Quuxmove date;Memo;Blargo amount;Ccy
A-1;2025-03-03;Invented deposit;100,00;EUR
A-2;2025-03-04;Invented charge;-25,50;EUR
A-3;2025-03-05;Buy {QZ_ISIN};-10,00;EUR
"""

EXPECTED_A = {
    "counts": {
        "rows": 3,
        "ignored": 0,
        "skipped": 0,
        "ignored_by_type": 0,
        "duplicates": 0,
        "warnings": 0,
        "opening": 0,
    },
    "totals": {
        "EUR": {
            "contribution": {"count": 1, "amount": "100.00"},
            "withdrawal": {"count": 2, "amount": "-35.50"},
        }
    },
}

PROFILE_B = """\
schema: 1
name: Invented Bank B - holdings
kind: positions
match:
  headers: ["Frobnic asset", "Wibble units", "Plugh valuation"]
file: {type: xlsx}
table: {header: {row: 1}}
columns:
  as_of: "Plugh date"
  name: "Frobnic asset"
  units: "Wibble units"
  value: "Plugh valuation"
  currency: "Ccy"
formats: {date: ["%Y-%m-%d"]}
"""

SAMPLE_B = """\
@caudal-sample 1
@type xlsx
@sheet Holdings
Frobnic asset | Wibble units | Plugh valuation | Plugh date | Ccy
Invented Fund One | n:10.5 | n:105.25 | d:2025-03-14 | EUR
Invented Fund Two | n:2 | n:40 | d:2025-03-14 | EUR
"""

EXPECTED_B = {
    "counts": {
        "rows": 2,
        "ignored": 0,
        "skipped": 0,
        "ignored_by_type": 0,
        "duplicates": 0,
        "warnings": 0,
        "opening": 0,
    },
    "totals": {"EUR": {"position": {"count": 2, "amount": "145.25"}}},
}


def write_folder(
    root: Path,
    ref: str,
    *,
    profile: str,
    sample: str,
    sample_name: str,
    expected: dict[str, object],
    meta: str = META,
) -> Path:
    folder = root / ref
    folder.mkdir(parents=True)
    (folder / "profile.yaml").write_text(profile, encoding="utf-8")
    (folder / sample_name).write_text(sample, encoding="utf-8")
    (folder / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
    (folder / "meta.yaml").write_text(meta, encoding="utf-8")
    return folder


def write_a(root: Path, ref: str = "es/bank-a/ledger") -> Path:
    return write_folder(
        root, ref, profile=PROFILE_A, sample=SAMPLE_A, sample_name="sample.csv", expected=EXPECTED_A
    )


def write_b(root: Path, ref: str = "es/bank-b/holdings") -> Path:
    meta = META.replace("Invented Bank A", "Invented Bank B")
    return write_folder(
        root,
        ref,
        profile=PROFILE_B,
        sample=SAMPLE_B,
        sample_name="sample.txt",
        expected=EXPECTED_B,
        meta=meta,
    )
