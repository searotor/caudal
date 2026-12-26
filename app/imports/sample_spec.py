"""Text specification of a binary sample (``sample.txt`` of a community profile, COM-I2, D-21).

Binary samples (XLS, XLSX) are never versioned: they carry metadata (author, hidden sheets,
defined names) that a reviewer cannot see in a diff. Instead the folder holds a *text* file that
lists the cells, and the CI builds the workbook in memory. Format (UTF-8, one item per line)::

    @caudal-sample 1          first line, the format version
    @type xlsx                xlsx or xls
    @sheet Statement          starts a sheet (<= 31 characters; xls: exactly one sheet)
    @merge A1:C1              merged range of the current sheet (xlsx only, <= 20)
    Account | Z-000 | n:1     one worksheet row: cells separated by "|"
    @empty                    an entirely empty row
    d:2025-03-14 | n:12.50    typed cells

A cell is plain text, or has a prefix: ``n:`` number (``Decimal``), ``d:`` date (ISO 8601) or
``s:`` text (forces text that would otherwise look like a prefix). An empty cell is empty. Cells
are trimmed; ``|`` cannot appear inside a cell. Rows count towards the 50 rows limit (including
``@empty``). Everything is parsed as data: nothing is evaluated.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Final

from app.imports.types import FileType, ImportError_

SPEC_VERSION: Final = 1
MAX_SHEETS: Final = 50
MAX_MERGES: Final = 20
MAX_CELLS_PER_ROW: Final = 50
MAX_SHEET_NAME: Final = 31

SpecCell = str | Decimal | date | None

_SHEET_NAME_BAD = frozenset("[]:*?/\\")
_MERGE_RE = re.compile(r"[A-Z]{1,2}[1-9][0-9]{0,2}:[A-Z]{1,2}[1-9][0-9]{0,2}")
_NUMBER_RE = re.compile(r"[+-]?[0-9]{1,18}(?:\.[0-9]{1,12})?")


class SampleSpecError(ImportError_):
    """Invalid ``sample.txt``. ``line`` is 1-based; the message never contains the line."""

    def __init__(self, line: int) -> None:
        super().__init__("E_COM_SAMPLE_SPEC", f"line {line}")
        self.line = line


@dataclass(frozen=True, slots=True)
class SpecSheet:
    name: str
    rows: tuple[tuple[SpecCell, ...], ...]
    merges: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SampleSpec:
    file_type: FileType
    sheets: tuple[SpecSheet, ...]

    @property
    def row_count(self) -> int:
        return sum(len(s.rows) for s in self.sheets)


def _clean_text(text: str, line: int) -> str:
    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"} for ch in text):
        raise SampleSpecError(line)
    return text


def _cell(raw: str, line: int) -> SpecCell:
    text = raw.strip()
    if not text:
        return None
    if text.startswith("n:"):
        number = text[2:].strip()
        if not _NUMBER_RE.fullmatch(number):
            raise SampleSpecError(line)
        try:
            return Decimal(number)
        except InvalidOperation:  # pragma: no cover - the regex already guarantees a number
            raise SampleSpecError(line) from None
    if text.startswith("d:"):
        try:
            return date.fromisoformat(text[2:].strip())
        except ValueError:
            raise SampleSpecError(line) from None
    if text.startswith("s:"):
        text = text[2:].strip()
        return _clean_text(text, line) if text else None
    return _clean_text(text, line)


def parse_sample_spec(text: str) -> SampleSpec:
    """Parse ``sample.txt``; raises :class:`SampleSpecError` (line number only)."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    if not lines or lines[0].rstrip("\r") != f"@caudal-sample {SPEC_VERSION}":
        raise SampleSpecError(1)
    file_type: FileType | None = None
    names: list[str] = []
    rows: list[list[tuple[SpecCell, ...]]] = []
    merges: list[list[str]] = []
    for number, raw in enumerate(lines[1:], start=2):
        line = raw.rstrip("\r")
        if not line.strip():
            raise SampleSpecError(number)  # use @empty for an empty row
        if line.startswith("@"):
            directive, _, arg = line.partition(" ")
            arg = arg.strip()
            if directive == "@type" and file_type is None and not names:
                if arg not in ("xls", "xlsx"):
                    raise SampleSpecError(number)
                file_type = FileType(arg)
            elif directive == "@sheet" and file_type is not None:
                if (
                    not arg
                    or len(arg) > MAX_SHEET_NAME
                    or any(ch in _SHEET_NAME_BAD for ch in arg)
                    or arg in names
                    or len(names) >= MAX_SHEETS
                    or (file_type is FileType.XLS and names)
                ):
                    raise SampleSpecError(number)
                names.append(_clean_text(arg, number))
                rows.append([])
                merges.append([])
            elif directive == "@merge" and names and file_type is FileType.XLSX:
                if not _MERGE_RE.fullmatch(arg) or len(merges[-1]) >= MAX_MERGES:
                    raise SampleSpecError(number)
                merges[-1].append(arg)
            elif directive == "@empty" and names and not arg:
                rows[-1].append(())
            else:
                raise SampleSpecError(number)
            continue
        if not names:
            raise SampleSpecError(number)
        cells = line.split("|")
        if len(cells) > MAX_CELLS_PER_ROW:
            raise SampleSpecError(number)
        rows[-1].append(tuple(_cell(c, number) for c in cells))
    if file_type is None or not names:
        raise SampleSpecError(len(lines))
    sheets = tuple(
        SpecSheet(n, tuple(r), tuple(mg)) for n, r, mg in zip(names, rows, merges, strict=True)
    )
    return SampleSpec(file_type, sheets)
