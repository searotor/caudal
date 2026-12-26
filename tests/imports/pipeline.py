"""Helpers of the extractor and parser tests: invented workbooks and profiles."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from app.imports.extract import ExtractStats, TableExtractor
from app.imports.profile import ImportProfile
from app.imports.types import CellValue, FileType, RawRecord, RowIssue, Sheet, Workbook

TODAY = date(2026, 12, 20)


def sheet(rows: Sequence[Sequence[CellValue]], name: str = "S") -> Sheet:
    return Sheet(name, tuple(tuple(r) for r in rows))


def book(
    *sheets: Sequence[Sequence[CellValue]] | Sheet, file_type: FileType = FileType.XLSX
) -> Workbook:
    built = tuple(
        s if isinstance(s, Sheet) else sheet(s, f"S{i + 1}") for i, s in enumerate(sheets)
    )
    return Workbook(file_type, built)


def csv_book(rows: Sequence[Sequence[CellValue]]) -> Workbook:
    return Workbook(FileType.CSV, (sheet(rows, "csv"),))


def prof(text: str) -> ImportProfile:
    return ImportProfile.from_yaml(text)


def records(wb: Workbook, profile: ImportProfile) -> tuple[list[RawRecord], ExtractStats]:
    stats = ExtractStats()
    out: list[RawRecord] = []
    for item in TableExtractor().extract(wb, profile, stats):
        assert not isinstance(item, RowIssue)
        out.append(item)
    return out, stats


CSV_TXN = """\
schema: 1
name: Invented
kind: transactions
file: {type: csv}
table: {header: {row: 1}}
columns:
  date: "Date"
  type: "Kind"
  isin: "ISIN"
  units: "Units"
  amount: "Amount"
formats: {date: ["%Y-%m-%d"]}
types:
  rules:
    - {equals: "B", type: buy}
"""
