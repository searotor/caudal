"""Header rows in the mapping assistant: it names columns as the extractor resolves them."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.imports.assistant import ColumnCandidate, ProfileAssistant, Proposal
from app.imports.batch import ParsedBatch, parse_records
from app.imports.extract import TableExtractor, _header_names, file_options
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.textnorm import normalize_text
from app.imports.types import FileType, Limits, ProfileError, Sheet, Workbook
from tests.imports.builders import inline, make_xlsx, row, sheet_xml

TODAY = date(2026, 12, 20)

# Titled only in row 2, only in row 1, in both (merged group) and only in row 1.
TOP = ["", "Detail", "Movement", "", "Balance"]
BOTTOM = ["Date", "", "Charge", "Payment", ""]
DATA = [
    ["03/03/2025", "Invented shop", "12,50", "", "987,50"],
    ["04/03/2025", "Invented income", "", "100,00", "1.087,50"],
]
NAMES = ["Date", "Detail", "Movement / Charge", "Movement / Payment", "Balance"]
FIELDS = ["date", "description", "debit", "credit", "balance"]


def _csv(lines: list[list[str]]) -> bytes:
    return "".join(";".join(line) + "\n" for line in lines).encode()


def _xlsx(lines: list[list[str]], merges: tuple[str, ...]) -> bytes:
    body = "".join(
        row(n, *[inline(f"{'ABCDE'[i]}{n}", v) for i, v in enumerate(line) if v])
        for n, line in enumerate(lines, 1)
    )
    return make_xlsx({"Statement": sheet_xml(body, merges)})


def _book(file_type: FileType, preamble: tuple[list[str], ...] = ()) -> tuple[bytes, Workbook]:
    lines = [*preamble, TOP, BOTTOM, *DATA]
    if file_type is FileType.CSV:
        data = _csv(lines)
        options: dict[str, Any] = {"type": "csv", "delimiter": ";"}
    else:
        data = _xlsx(lines, ("C1:D1",))
        options = {"type": "xlsx"}
    profile = _profile(options, [], 1, 2)
    return data, read_workbook(data, file_type, file_options(profile), Limits())


def _profile(
    file: dict[str, Any], columns: list[tuple[str, ColumnCandidate]], start: int, rows: int
) -> ImportProfile:
    """What profiles.js builds from the proposal (names, or name and occurrence)."""
    mapped: dict[str, Any] = {
        field: {"header": c.header, **({"occurrence": c.occurrence} if c.occurrence else {})}
        for field, c in columns
    } or {"date": {"index": 1}, "amount": {"index": 3}}
    data: dict[str, Any] = {
        "schema": 1, "name": "Invented two rows", "kind": "cash", "file": file,
        "table": {"header": {"row": start, "rows": rows}},
        "columns": mapped,
        "formats": {"date": ["%d/%m/%Y"], "decimal": ",", "thousands": "."},
        "amount": {"mode": "debit_credit" if "debit" in mapped else "signed"},
        "types": {"otherwise": "by_sign"},
    }  # fmt: skip
    return ImportProfile.from_mapping(data)


def _trial(data: bytes, profile: ImportProfile) -> ParsedBatch:
    wb = read_workbook(data, FileType(profile.file.type), file_options(profile), Limits())
    return parse_records(list(TableExtractor().extract(wb, profile)), profile, today=TODAY)


@pytest.mark.parametrize("file_type", [FileType.CSV, FileType.XLSX])
@pytest.mark.parametrize("preamble", [(), (["Invented statement"],)])
def test_the_profile_of_a_two_row_header_passes_its_own_trial(
    file_type: FileType, preamble: tuple[list[str], ...]
) -> None:
    data, wb = _book(file_type, preamble)
    proposal: Proposal = ProfileAssistant(wb, today=TODAY).propose("cash")
    first = len(preamble) + 1
    assert (proposal.header_row, proposal.header_rows) == (first, 2)  # detected
    assert [c.header for c in proposal.columns] == NAMES
    assert [c.occurrence for c in proposal.columns] == [None] * 5
    file = {"type": file_type.value, **({"delimiter": ";"} if file_type is FileType.CSV else {})}
    batch = _trial(data, _profile(file, list(zip(FIELDS, proposal.columns, strict=True)), first, 2))
    assert not batch.errors
    assert [i.code for i in batch.issues] == ["W_BALANCE_CHECK_SKIPPED"]  # order unknown
    assert [r.amount for r in batch.rows] == [Decimal("-12.50"), Decimal("100.00")]


def test_the_user_choice_of_header_rows_wins() -> None:
    _, wb = _book(FileType.CSV)
    assistant = ProfileAssistant(wb, today=TODAY)
    one = assistant.propose("cash", header_row=2, header_rows=1)
    assert [c.header for c in one.columns] == ["Date", None, "Charge", "Payment", None]
    two = assistant.propose("cash", header_row=1, header_rows=2)
    assert [c.header for c in two.columns] == NAMES
    none = assistant.propose("cash", header_rows=0)
    assert (none.header_row, none.header_rows) == (None, 0)
    assert all(c.header is None for c in none.columns)
    for start, rows in ((4, 2), (99, 1)):
        with pytest.raises(ProfileError) as err:
            assistant.propose("cash", header_row=start, header_rows=rows)
        assert err.value.code == "E_HEADER_NOT_FOUND"


@pytest.mark.parametrize("above", [["Invented statement"], ["Account", "Invented one", "", "", ""]])
def test_a_title_line_above_a_full_header_is_not_a_second_row(above: list[str]) -> None:
    sheet = Sheet("s", (tuple(above), ("Date", "Detail", "Amount"), ("03/03/2025", "x", "1,00")))
    proposal = ProfileAssistant(Workbook(FileType.CSV, (sheet,)), today=TODAY).propose("cash")
    assert (proposal.header_row, proposal.header_rows) == (2, 1)


def test_repeated_names_get_their_occurrence() -> None:
    sheet = Sheet("s", (("Value", "value", "Other"), ("1", "2", "3")))
    assistant = ProfileAssistant(Workbook(FileType.CSV, (sheet,)), today=TODAY)
    proposal = assistant.propose("cash", header_row=1, header_rows=1)
    assert [c.occurrence for c in proposal.columns] == [1, 2, None]


_cell = st.sampled_from(["", " ", "A", "a", "B b", " B  b ", "Ñu", "ß", "\u00a0", "C\nd"])


@given(rows=st.lists(st.lists(_cell, max_size=5), min_size=1, max_size=4))
@settings(max_examples=300, deadline=None)
def test_assistant_and_extractor_name_columns_alike(rows: list[list[str]]) -> None:
    sheet = Sheet("s", tuple(tuple(r) for r in rows))
    proposal = ProfileAssistant(Workbook(FileType.CSV, (sheet,)), today=TODAY).propose(
        "cash", header_row=1, header_rows=len(rows)
    )
    expected = _header_names(sheet.rows, True)
    got = [normalize_text(c.header or "") for c in proposal.columns]
    assert got[: len(expected)] == expected
    assert not any(got[len(expected) :])


def test_type_rules_tell_accents_apart() -> None:
    """IMPORT_PROFILES 2: case does not matter, accents do (the screens say so)."""
    profile = ImportProfile.from_mapping(
        {
            "schema": 1, "name": "Invented accents", "kind": "cash",
            "file": {"type": "csv", "delimiter": ";"}, "table": {"header": {"row": 1}},
            "columns": {"date": "Date", "type": "Op", "amount": "Amount"},
            "formats": {"date": ["%d/%m/%Y"]},
            "types": {"rules": [{"equals": "Suscripción", "type": "contribution"}]},
        }
    )  # fmt: skip
    data = _csv(
        [
            ["Date", "Op", "Amount"],
            ["03/03/2025", "SUSCRIPCIÓN", "1"],
            ["04/03/2025", "SUSCRIPCION", "1"],
        ]
    )
    batch = _trial(data, profile)
    assert len(batch.rows) == 1
    assert batch.unknown_type_texts == ["SUSCRIPCION"]
