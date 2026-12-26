"""Fuzzing of extractor + parser with hypothesis, and the 10 000 row timing (criteria 6 and 7).

Only the importer's own coded errors (``ImportError_``) may escape; row problems are issues.
The quick variant runs by default; the 10 000 example variant is marked ``slow``.
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.batch import parse_records
from app.imports.extract import TableExtractor, file_options
from app.imports.readers import read_workbook
from app.imports.types import (
    CellValue,
    FileType,
    ImportError_,
    Limits,
    ParsedMovement,
    RowIssue,
    Sheet,
    Workbook,
)
from tests.imports.pipeline import TODAY, prof
from tests.imports.profile_examples import EXAMPLES

PROFILES = [prof(text) for text in EXAMPLES.values()]
NO_DEADLINE = {"deadline": None, "suppress_health_check": list(HealthCheck)}

VOCAB = [
    "Trade date", "Settlement date", "Reference", "Operation", "ISIN", "Fund", "Units", "NAV",
    "Net amount", "Currency", "SUBSCRIPTION", "REDEMPTION", "SWITCH IN", "SWITCH OUT",
    "CUSTODY FEE", "OPENING BALANCE", "Account", "Movement", "Charge", "Payment", "Balance",
    "Date", "Value date", "Concept", "Detail", "Payee", "Total", "interest", "maintenance fee",
    "Product", "Price", "Price date", "Value (EUR)", "Ccy", "Cash", "Valuation as of 14 Mar 2025",
    "Contract: C-1", "Symbol", "Description", "Quantity", "Last price", "Market value",
    "Grand total", "NAV history", "ISIN: QZ0000000017", "QZ0000000017", "QZ0000000018",
    "03/03/2025", "14 Mar 2025", "20250103", "2025-03-03", "1.440,00", "(5,5)", "-", "n/a", "",
    "0", "1", "-1", "1e5", "NaN", "9" * 30, "C", "D", "BUY", "SEL", "DIV", "COM", " ", "\u202e",
    "\x00", "ES00" + "0" * 19 + "1", "\u00e9\u00f1",
]  # fmt: skip

cells = st.one_of(
    st.none(),
    st.sampled_from(VOCAB),
    st.text(max_size=12),
    st.decimals(allow_nan=True, allow_infinity=True, places=None),
    st.dates(min_value=date(1, 1, 1), max_value=date(9999, 12, 31)),
    st.datetimes(),
    st.booleans(),
)
rows = st.lists(st.lists(cells, max_size=10), max_size=14)
workbooks = st.builds(
    lambda file_type, sheets: Workbook(
        file_type,
        tuple(Sheet(f"Sheet {i}", tuple(tuple(r) for r in rs)) for i, rs in enumerate(sheets)),
    ),
    st.sampled_from([FileType.CSV, FileType.XLSX, FileType.HTML_TABLE]),
    st.lists(rows, min_size=1, max_size=3),
)


def exercise(wb: Workbook, index: int) -> None:
    profile = PROFILES[index]
    try:
        batch = parse_records(
            TableExtractor().extract(wb, profile), profile, today=TODAY, default_as_of=TODAY
        )
    except ImportError_:
        return
    for row in batch.rows:
        if isinstance(row, ParsedMovement):
            assert len(row.dedupe_key) == 64
    for item in batch.issues:
        assert isinstance(item, RowIssue) and item.code[:2] in ("E_", "W_")


@settings(max_examples=150, **NO_DEADLINE)
@given(wb=workbooks, index=st.integers(0, len(PROFILES) - 1))
def test_fuzz_extract_and_parse_quick(wb: Workbook, index: int) -> None:
    exercise(wb, index)


@pytest.mark.slow
@settings(max_examples=10_000, **NO_DEADLINE)
@given(wb=workbooks, index=st.integers(0, len(PROFILES) - 1))
def test_fuzz_extract_and_parse_10000(wb: Workbook, index: int) -> None:
    exercise(wb, index)


def _structured_cell(kind: int, text: str) -> CellValue:
    return [None, text, Decimal(len(text)), date(2025, 3, 3), datetime(2025, 3, 3, 1)][kind % 5]


@settings(max_examples=100, **NO_DEADLINE)
@given(
    data=st.lists(
        st.lists(st.tuples(st.integers(0, 4), st.sampled_from(VOCAB)), max_size=11), max_size=30
    ),
    index=st.integers(0, len(PROFILES) - 1),
)
def test_fuzz_with_vocabulary_rows_reaches_the_row_parser(
    data: list[list[tuple[int, str]]], index: int
) -> None:
    base = [[t for _, t in row] for row in data]
    typed = [[_structured_cell(k, t) for k, t in row] for row in data]
    for rows_ in (base, typed):
        exercise(Workbook(FileType.XLSX, (Sheet("S", tuple(tuple(r) for r in rows_)),)), index)


def test_ten_thousand_csv_rows_extract_and_parse_well_under_five_seconds() -> None:
    p = prof(EXAMPLES["21.1"])
    head = "Trade date;Settlement date;Reference;Operation;ISIN;Fund;Units;NAV;Net amount;Currency"
    kinds = ["SUBSCRIPTION", "REDEMPTION", "CUSTODY FEE Q1", "SWITCH OUT", "SWITCH IN"]
    lines = [head]
    for i in range(10_000):
        day = 1 + i % 28
        kind = kinds[i % 5]
        isin = "" if kind.startswith("CUSTODY") else "QZ0000000017"
        units = "" if kind.startswith("CUSTODY") else f"{10 + i % 90},500000"
        lines.append(
            f"{day:02d}/{1 + i % 12:02d}/2025;;R-{i};{kind};{isin};Alpha Index Fund;{units};"
            f"16,{i % 100:02d};{1 + i % 5}.{i % 1000:03d},{i % 100:02d};EUR"
        )
    data = ("\n".join(lines) + "\n").encode()
    start = time.perf_counter()
    wb = read_workbook(data, FileType.CSV, file_options(p), Limits())
    read_done = time.perf_counter()
    batch = parse_records(TableExtractor().extract(wb, p), p, today=TODAY)
    total = time.perf_counter() - start
    assert batch.errors == [] and len(batch.rows) == 10_000
    # Budgets are for the reference machine; CI (shared runners, coverage tracing) widens them
    # with CAUDAL_PERF_SLACK (see DECISIONS).
    slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    assert total < 5.0 * slack
    assert (total - (read_done - start)) < 2.5 * slack  # "well under" the criterion
