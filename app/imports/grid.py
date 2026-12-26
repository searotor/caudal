"""Editing the grid of a preview (SPEC 6.7, 8.2): the pure core.

No database, no network, no logging. Nothing here evaluates a cell: a cell is text (or the native
value the reader gave) and stays data, whatever it starts with. No exception message and no error
object ever carries a cell value.

Every request is bounded: the limits of SPEC 6.7.2 plus a budget of *work* (rows visited and cells
scanned), so that no combination of operations is quadratic in the size of the grid.
"""

from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left
from collections.abc import Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, Strict, StringConstraints, ValidationError

from app.imports.cells import cell_text
from app.imports.textnorm import normalize_text
from app.imports.types import (
    CellValue,
    FileType,
    ImportError_,
    RawRecord,
    Sheet,
    SourceRef,
    Workbook,
)

POSITION_STEP: Final = 1024
MAX_DIFF_GROUP: Final = 500

Cells = tuple[CellValue, ...]
GridCellJSON = None | str | list[str]


@dataclass(frozen=True, slots=True)
class GridLimits:
    max_rows: int = 50_000  # all sheets, inserted and deleted rows included (F10-M2)
    max_bytes: int = 32 * 2**20  # sum of the JSON of orig_cells and cells
    max_columns: int = 200
    max_cell_chars: int = 500  # per cell written by an edit
    max_ops: int = 5_000
    max_cells: int = 50_000
    max_new_rows: int = 2_000
    max_insert: int = 1_000
    max_paste_bytes: int = 2 * 2**20
    max_paste_lines: int = 2_000
    max_body_bytes: int = 4 * 2**20
    max_page: int = 200
    max_find_chars: int = 100
    max_work: int = 5_000_000  # rows visited and cells scanned by one request
    max_replace_ops: int = 20  # «find and replace» operations in one request
    max_scan_chars: int = 64 * 2**20  # characters «find and replace» may read in one request


class GridOpError(ImportError_):
    """An edit request that cannot be applied. Never carries a value."""

    def __init__(self, code: str, op_index: int | None = None, reason: str | None = None) -> None:
        super().__init__(code, reason)
        self.op_index = op_index
        self.reason = reason


# --------------------------------------------------------------------------- request models

RowRef = int | Annotated[str, StringConstraints(pattern=r"^\+[0-9]{1,4}$")]
_Col = Annotated[int, Field(ge=1, le=200)]
_Value = Annotated[str, Field(max_length=500)] | None


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)

    sheet: Annotated[int, Field(ge=1, le=50)]


class SetCells(_Op):
    op: Literal["set_cells"]
    cells: list[Annotated[tuple[RowRef, _Col, _Value], Strict(False)]]


class Paste(_Op):
    op: Literal["paste"]
    row: RowRef
    col: _Col
    text: Annotated[str, Field(max_length=2 * 2**20)]


class InsertRows(_Op):
    op: Literal["insert_rows"]
    before: RowRef | None = None
    after: RowRef | None = None
    count: Annotated[int, Field(ge=1, le=1000)]  # exactly one of before / after


class AppendRows(_Op):
    op: Literal["append_rows"]
    count: Annotated[int, Field(ge=1, le=1000)]


class DeleteRows(_Op):
    op: Literal["delete_rows"]
    rows: Annotated[list[RowRef], Field(min_length=1, max_length=5000)]


class RestoreRows(_Op):
    op: Literal["restore_rows"]
    rows: Annotated[list[int], Field(min_length=1, max_length=5000)]


class Replace(_Op):
    op: Literal["replace"]
    col: _Col | None
    find: Annotated[str, Field(min_length=1, max_length=100)]
    replace: Annotated[str, Field(max_length=500)]


GridOp = Annotated[
    SetCells | Paste | InsertRows | AppendRows | DeleteRows | RestoreRows | Replace,
    Field(discriminator="op"),
]


class GridEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, hide_input_in_errors=True)

    version: Annotated[int, Field(ge=0)]
    ops: Annotated[list[GridOp], Field(min_length=1, max_length=5000)]


_LIMIT_REASONS: Final = {
    "ops": "ops",
    "cells": "cell",
    "text": "paste",
    "count": "rows",
    "rows": "rows",
    "col": "columns",
    "find": "cell",
    "replace": "cell",
}


def request_error(exc: ValidationError) -> GridOpError:
    """The closed code of an invalid request body: an exceeded limit is ``E_GRID_LIMIT``, a lone
    surrogate ``E_GRID_CELL_CHARS``, everything else ``E_BODY_INVALID``. Values are never read."""
    for err in exc.errors(include_input=False, include_url=False, include_context=False):
        loc = err["loc"]
        kind = err["type"]
        index = loc[1] if len(loc) > 1 and loc[0] == "ops" and isinstance(loc[1], int) else None
        names = [p for p in loc if isinstance(p, str)]
        if kind == "string_unicode":
            return GridOpError("E_GRID_CELL_CHARS", index)
        if kind in ("too_long", "string_too_long", "less_than_equal"):
            if names == ["ops"]:
                return GridOpError("E_GRID_LIMIT", index, "ops")
            if "sheet" in names:
                return GridOpError("E_GRID_ROW_INVALID", index)
            if "version" in names:
                continue
            if "cells" in names and kind == "less_than_equal":
                return GridOpError("E_GRID_LIMIT", index, "columns")
            for name in reversed(names):
                if name in _LIMIT_REASONS:
                    return GridOpError("E_GRID_LIMIT", index, _LIMIT_REASONS[name])
    return GridOpError("E_BODY_INVALID")


# --------------------------------------------------------------------------- cells


def encode_cell(value: CellValue) -> GridCellJSON:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return ["b", "true" if value else "false"]
    if isinstance(value, Decimal):
        return ["n", format(value, "f")]
    if isinstance(value, datetime):  # before date: datetime is a date subclass
        return ["t", value.isoformat()]
    return ["d", value.isoformat()]


def decode_cell(raw: Any) -> CellValue:
    if raw is None or isinstance(raw, str):
        return raw
    if isinstance(raw, list) and len(raw) == 2 and isinstance(raw[1], str):
        tag, text = raw
        try:
            if tag == "n":
                number = Decimal(text)
                if number.is_finite():
                    return number
            elif tag == "d":
                return date.fromisoformat(text)
            elif tag == "t":
                return datetime.fromisoformat(text)
            elif tag == "b" and text in ("true", "false"):
                return bool(text == "true")
        except (InvalidOperation, ValueError):
            pass
    raise ValueError("grid cell")


def trim(cells: Sequence[CellValue]) -> Cells:
    """Without the empty (``None``) cells at the end."""
    end = len(cells)
    while end and cells[end - 1] is None:
        end -= 1
    return tuple(cells[:end])


def _dumps(value: Any) -> str:
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    try:
        text.encode()
    except UnicodeEncodeError:  # a lone surrogate from the file: keep it escaped
        text = json.dumps(value, separators=(",", ":"))
    return text


def encode_cells(cells: Sequence[CellValue]) -> str:
    return _dumps([encode_cell(c) for c in trim(cells)])


def decode_cells(text: str) -> Cells:
    return tuple(decode_cell(c) for c in json.loads(text))


def _same(a: CellValue, b: CellValue) -> bool:
    """Same cell for the user: same type and digits; an empty text is an empty cell."""
    a = None if a == "" else a
    b = None if b == "" else b
    if type(a) is not type(b):
        return False
    if isinstance(a, Decimal):
        return str(a) == str(b)
    return a == b


def _same_cells(a: Sequence[CellValue], b: Sequence[CellValue]) -> bool:
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else None
        y = b[i] if i < len(b) else None
        if x is not y and not _same(x, y):
            return False
    return True


# --------------------------------------------------------------------------- text of an edit


_FORBIDDEN: Final = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\u2028\u2029]")
_BREAKS: Final = re.compile("\r\n|[\t\r\n]")


def clean_edit_text(text: str) -> str:
    """Text a user writes in a cell: control characters are refused, tabs and line breaks become
    one space. Nothing else changes (a leading ``=`` is just text)."""
    if _FORBIDDEN.search(text):
        raise GridOpError("E_GRID_CELL_CHARS")
    return _BREAKS.sub(" ", text)


_NUMBER: Final = re.compile(r"-?[0-9]{1,18}(\.[0-9]{1,12})?")
_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def retype(text: str, reference: CellValue) -> CellValue:
    """``text`` with the native type of the reference cell if it is its canonical form (6.7.1)."""
    if isinstance(reference, bool):
        return text == "true" if text in ("true", "false") else text
    if isinstance(reference, Decimal):
        return Decimal(text) if _NUMBER.fullmatch(text) else text
    # datetime included: it is compared as a date
    if isinstance(reference, date) and _DATE.fullmatch(text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return text
    return text


def parse_tsv(text: str, limits: GridLimits) -> list[list[str]]:
    """Tab separated text as Excel and LibreOffice copy it (6.7.2). Linear in the input."""
    too_big = GridOpError("E_GRID_LIMIT", reason="paste")
    if len(text) > limits.max_paste_bytes or (
        len(text.encode("utf-8", "surrogatepass")) > limits.max_paste_bytes
    ):
        raise too_big
    lines: list[list[str]] = []
    row: list[str] = []
    pos, size = 0, len(text)
    plain = re.compile(r"[^\t\r\n]*")
    while pos < size:
        value = ""
        if text[pos] == '"':
            parts: list[str] = []
            pos += 1
            while True:
                end = text.find('"', pos)
                if end < 0:  # unterminated: the rest is the content
                    parts.append(text[pos:])
                    pos = size
                    break
                parts.append(text[pos:end])
                if end + 1 < size and text[end + 1] == '"':
                    parts.append('"')
                    pos = end + 2
                    continue
                pos = end + 1
                break
            value = "".join(parts)
        match = plain.match(text, pos)
        tail = match.group(0) if match else ""
        value += tail
        pos += len(tail)
        row.append(value)
        if len(row) > limits.max_columns:
            raise GridOpError("E_GRID_LIMIT", reason="columns")
        if pos < size and text[pos] == "\t":
            pos += 1
            if pos == size:
                row.append("")
            continue
        if pos < size:
            pos += 2 if text.startswith("\r\n", pos) else 1
        lines.append(row)
        row = []
        if len(lines) > limits.max_paste_lines:
            raise GridOpError("E_GRID_LIMIT", reason="paste")
    if row:
        if len(row) > limits.max_columns:
            raise GridOpError("E_GRID_LIMIT", reason="columns")
        lines.append(row)
        if len(lines) > limits.max_paste_lines:
            raise GridOpError("E_GRID_LIMIT", reason="paste")
    return lines


_COPY_PREFIX: Final = ("=", "+", "@")
_COPY_CONTROL: Final = ("\t", "\r", "\n")
_NEGATIVE_NUMBER: Final = re.compile(r"-(?:[0-9]|[.,][0-9])[0-9.,]*")


def copy_guard(text: str) -> str:
    """Prefix ``'`` when a spreadsheet would run the copied cell (6.7.7). Same rule as
    ``import_grid.js``; both are tested with ``tests/fixtures/grid_data.py``."""
    body = text.lstrip()  # a spreadsheet may ignore leading spaces
    if (
        text.startswith(_COPY_CONTROL)
        or body.startswith(_COPY_PREFIX)
        or (body.startswith("-") and _NEGATIVE_NUMBER.fullmatch(body) is None)
    ):
        return "'" + text
    return text


# --------------------------------------------------------------------------- rows and operations


@dataclass(frozen=True, slots=True)
class GridRowState:
    """One row of ``import_grid_row`` in memory."""

    sheet: int
    row_key: int
    position: int
    origin: Literal["file", "inserted"]
    deleted: bool
    orig: Cells | None
    cells: Cells | None
    # Length of the stored JSON, if the caller knows it (saves encoding every row again).
    size: int | None = field(default=None, compare=False)

    @property
    def current(self) -> Cells:
        return self.cells if self.cells is not None else (self.orig or ())


def row_size(row: GridRowState) -> int:
    total = 0 if row.orig is None else len(encode_cells(row.orig))
    return total + (0 if row.cells is None else len(encode_cells(row.cells)))


@dataclass(frozen=True, slots=True)
class AppliedOps:
    rows: Sequence[GridRowState]  # only the rows that change (new state)
    created: Sequence[tuple[int, int]]  # (sheet, row_key) in creation order ("+k" = k-th)
    undo: Sequence[GridOp]
    redo: Sequence[GridOp]
    cells_written: int
    rows_deleted: int
    rows_restored: int
    changed: bool


@dataclass(slots=True)
class _Row:
    sheet: int
    key: int
    position: int
    origin: Literal["file", "inserted"]
    deleted: bool
    orig: Cells | None
    cells: list[CellValue] | None
    before: GridRowState | None  # None: created by this request

    def current(self) -> Sequence[CellValue]:
        return self.cells if self.cells is not None else (self.orig or ())


@dataclass(slots=True)
class _SheetRows:
    rows: dict[int, _Row] = field(default_factory=dict)
    order: list[tuple[int, int]] = field(default_factory=list)  # (position, key), deleted too
    visible: list[tuple[int, int]] = field(default_factory=list)
    last_key: int = 0


# History of one request, for undo and redo.
@dataclass(frozen=True, slots=True)
class _Write:
    sheet: int
    key: int
    col: int
    previous: str | None
    value: str | None
    independent: bool  # its type does not depend on a neighbour row


@dataclass(frozen=True, slots=True)
class _Struct:
    kind: Literal["insert", "delete", "restore"]
    sheet: int
    keys: tuple[int, ...]


class _Apply:
    def __init__(
        self, state: Sequence[GridRowState], sheets: Collection[int] | None, limits: GridLimits
    ) -> None:
        self.limits = limits
        self.sheets: dict[int, _SheetRows] = {s: _SheetRows() for s in (sheets or ())}
        self.native = False
        self.total_rows = len(state)
        for st in state:
            sheet = self.sheets.setdefault(st.sheet, _SheetRows())
            cells = None if st.cells is None else list(st.cells)
            sheet.rows[st.row_key] = _Row(
                st.sheet, st.row_key, st.position, st.origin, st.deleted, st.orig, cells, st
            )
            if not self.native:
                self.native = any(
                    c is not None and not isinstance(c, str)
                    for c in (*(st.orig or ()), *st.current)
                )
        for sheet in self.sheets.values():
            sheet.order = sorted((r.position, r.key) for r in sheet.rows.values())
            sheet.visible = [(p, k) for p, k in sheet.order if not sheet.rows[k].deleted]
            sheet.last_key = max(sheet.rows, default=0)
        self.created: list[tuple[int, int]] = []
        self.history: list[_Write | _Struct] = []
        self.touched: dict[tuple[int, int], _Row] = {}
        self.cells_written = 0
        self.rows_deleted = 0
        self.rows_restored = 0
        self.work = 0
        self.scanned = 0
        self.replaces = 0
        self.index = 0

    # ---------------------------------------------------------------- helpers

    def fail(self, code: str, reason: str | None = None) -> GridOpError:
        return GridOpError(code, self.index, reason)

    def charge(self, n: int) -> None:
        self.work += n
        if self.work > self.limits.max_work:
            raise self.fail("E_GRID_LIMIT", "cells")

    def sheet(self, number: int) -> _SheetRows:
        found = self.sheets.get(number)
        if found is None:
            raise self.fail("E_GRID_ROW_INVALID")
        return found

    def row(self, sheet_no: int, ref: int | str, *, deleted: bool | None = False) -> _Row:
        sheet = self.sheet(sheet_no)
        if isinstance(ref, str):
            k = int(ref[1:])
            if not 1 <= k <= len(self.created) or self.created[k - 1][0] != sheet_no:
                raise self.fail("E_GRID_ROW_INVALID")
            ref = self.created[k - 1][1]
        row = sheet.rows.get(ref)
        if row is None or (deleted is not None and row.deleted is not deleted):
            raise self.fail("E_GRID_ROW_INVALID")
        return row

    # ---------------------------------------------------------------- cells

    def _reference(self, row: _Row, col: int) -> tuple[CellValue, bool]:
        """The reference cell of 6.7.1 and whether it is the row's own original."""
        if row.orig is not None and col <= len(row.orig):
            own = row.orig[col - 1]
            if own is not None and own != "":
                return own, True
        sheet = self.sheets[row.sheet]
        i = bisect_left(sheet.visible, (row.position, row.key))
        if i == 0:
            return None, False
        above = sheet.rows[sheet.visible[i - 1][1]].current()
        return (above[col - 1] if col <= len(above) else None), False

    def write(self, row: _Row, col: int, value: str | None) -> None:
        if not 1 <= col <= self.limits.max_columns:
            raise self.fail("E_GRID_LIMIT", "columns")
        self.cells_written += 1
        if self.cells_written > self.limits.max_cells:
            raise self.fail("E_GRID_LIMIT", "cells")
        current = row.current()
        old = current[col - 1] if col <= len(current) else None
        original = row.orig[col - 1] if row.orig is not None and col <= len(row.orig) else None
        independent = True
        new: CellValue
        if value is None:
            new = original
        else:
            if len(value) > self.limits.max_cell_chars:
                raise self.fail("E_GRID_LIMIT", "cell")
            try:
                value = clean_edit_text(value)
            except GridOpError as exc:
                raise self.fail(exc.code) from None
            if value == "":
                new = None
            else:
                reference, own = self._reference(row, col)
                independent = own or not self.native
                new = retype(value, reference)
        previous = None if _same(old, original) else cell_text(old)
        if row.cells is None:
            row.cells = list(row.orig or ())
        if col > len(row.cells):
            row.cells.extend([None] * (col - len(row.cells)))
        row.cells[col - 1] = original if _same(new, original) else new
        self.touched[(row.sheet, row.key)] = row
        self.history.append(_Write(row.sheet, row.key, col, previous, value, independent))

    # ---------------------------------------------------------------- structure

    def insert(self, sheet_no: int, anchor: _Row | None, after: bool, count: int) -> list[_Row]:
        """``count`` empty rows after (or before) ``anchor``; no anchor = at the end."""
        sheet = self.sheet(sheet_no)
        if count > self.limits.max_insert:
            raise self.fail("E_GRID_LIMIT", "rows")
        if len(self.created) + count > self.limits.max_new_rows:
            raise self.fail("E_GRID_LIMIT", "rows")
        if self.total_rows + count > self.limits.max_rows:
            raise self.fail("E_GRID_LIMIT", "rows")
        at = len(sheet.order)
        if anchor is not None:
            at = bisect_left(sheet.order, (anchor.position, anchor.key)) + (1 if after else 0)
        low = sheet.order[at - 1][0] if at else 0
        if at == len(sheet.order):
            positions = [low + k * POSITION_STEP for k in range(1, count + 1)]
        else:
            step = (sheet.order[at][0] - low) // (count + 1)
            if step <= 0:
                self._renumber(sheet)
                low = sheet.order[at - 1][0] if at else 0
                step = (sheet.order[at][0] - low) // (count + 1)
                if step <= 0:  # pragma: no cover - max_insert < POSITION_STEP
                    raise self.fail("E_GRID_LIMIT", "rows")
            positions = [low + k * step for k in range(1, count + 1)]
        new: list[_Row] = []
        for position in positions:
            sheet.last_key += 1
            row = _Row(sheet_no, sheet.last_key, position, "inserted", False, None, [], None)
            sheet.rows[row.key] = row
            new.append(row)
            self.created.append((sheet_no, row.key))
            self.touched[(sheet_no, row.key)] = row
        entries = [(r.position, r.key) for r in new]
        sheet.order[at:at] = entries
        v = bisect_left(sheet.visible, entries[0])
        sheet.visible[v:v] = entries
        self.total_rows += count
        self.history.append(_Struct("insert", sheet_no, tuple(r.key for r in new)))
        return new

    def _renumber(self, sheet: _SheetRows) -> None:
        self.charge(len(sheet.order))
        for rank, (_position, key) in enumerate(sheet.order, start=1):
            row = sheet.rows[key]
            row.position = rank * POSITION_STEP
            self.touched[(row.sheet, row.key)] = row
        sheet.order = [(sheet.rows[k].position, k) for _p, k in sheet.order]
        sheet.visible = [(p, k) for p, k in sheet.order if not sheet.rows[k].deleted]

    def mark(self, sheet_no: int, refs: Sequence[int | str], *, deleted: bool) -> None:
        sheet = self.sheet(sheet_no)
        keys: list[int] = []
        for ref in refs:
            row = self.row(sheet_no, ref, deleted=not deleted)
            row.deleted = deleted
            keys.append(row.key)
            self.touched[(sheet_no, row.key)] = row
        self.charge(len(keys))
        if len(keys) > 64:
            self.charge(len(sheet.order))
            sheet.visible = [(p, k) for p, k in sheet.order if not sheet.rows[k].deleted]
        else:
            for key in keys:
                entry = (sheet.rows[key].position, key)
                i = bisect_left(sheet.visible, entry)
                if deleted:
                    del sheet.visible[i]
                else:
                    sheet.visible.insert(i, entry)
        if deleted:
            self.rows_deleted += len(keys)
        else:
            self.rows_restored += len(keys)
        self.history.append(_Struct("delete" if deleted else "restore", sheet_no, tuple(keys)))

    # ---------------------------------------------------------------- operations

    def paste(self, op: Paste) -> None:
        try:
            lines = parse_tsv(op.text, self.limits)
        except GridOpError as exc:
            raise self.fail(exc.code, exc.reason) from None
        anchor = self.row(op.sheet, op.row)
        if not lines:
            return
        if op.col - 1 + max(len(line) for line in lines) > self.limits.max_columns:
            raise self.fail("E_GRID_LIMIT", "columns")
        sheet = self.sheet(op.sheet)
        start = bisect_left(sheet.visible, (anchor.position, anchor.key))
        missing = len(lines) - (len(sheet.visible) - start)
        while missing > 0:
            step = min(missing, self.limits.max_insert)
            self.insert(op.sheet, None, True, step)
            missing -= step
        self.charge(len(lines))
        keys = [k for _p, k in sheet.visible[start : start + len(lines)]]
        for key, line in zip(keys, lines, strict=True):
            row = sheet.rows[key]
            for offset, value in enumerate(line):
                self.write(row, op.col + offset, value)

    def replace(self, op: Replace) -> None:
        sheet = self.sheet(op.sheet)
        self.replaces += 1
        if self.replaces > self.limits.max_replace_ops:
            raise self.fail("E_GRID_LIMIT", "ops")
        self.charge(len(sheet.visible))
        for _position, key in list(sheet.visible):
            row = sheet.rows[key]
            width = len(row.current())
            columns = range(1, width + 1) if op.col is None else range(op.col, op.col + 1)
            self.charge(len(columns))
            for col in columns:
                current = row.current()
                if col > len(current):
                    continue
                text = cell_text(current[col - 1])
                self.scanned += len(text)  # the cost of a search is its length, not one cell
                if self.scanned > self.limits.max_scan_chars:
                    raise self.fail("E_GRID_LIMIT", "cells")
                found = text.count(op.find)
                if not found:
                    continue
                if (
                    len(text) + found * (len(op.replace) - len(op.find))
                    > self.limits.max_cell_chars
                ):
                    raise self.fail("E_GRID_LIMIT", "cell")
                self.write(row, col, text.replace(op.find, op.replace))

    def run(self, ops: Sequence[GridOp]) -> None:
        if len(ops) > self.limits.max_ops:
            raise self.fail("E_GRID_LIMIT", "ops")
        for index, op in enumerate(ops):
            self.index = index
            if isinstance(op, SetCells):
                self.sheet(op.sheet)
                for ref, col, value in op.cells:
                    self.write(self.row(op.sheet, ref), col, value)
            elif isinstance(op, Paste):
                self.paste(op)
            elif isinstance(op, InsertRows):
                if (op.before is None) == (op.after is None):
                    raise self.fail("E_GRID_ROW_INVALID")
                near = op.after if op.after is not None else op.before
                anchor = self.row(op.sheet, near if near is not None else 0)
                self.insert(op.sheet, anchor, op.after is not None, op.count)
            elif isinstance(op, AppendRows):
                self.insert(op.sheet, None, True, op.count)
            elif isinstance(op, DeleteRows):
                self.mark(op.sheet, op.rows, deleted=True)
            elif isinstance(op, RestoreRows):
                self.mark(op.sheet, op.rows, deleted=False)
            else:
                self.replace(op)

    # ---------------------------------------------------------------- result

    def states(self) -> list[GridRowState]:
        out: list[GridRowState] = []
        for row in self.touched.values():
            cells: Cells | None = None
            if row.cells is not None:
                cells = trim(row.cells)
                if row.orig is not None and _same_cells(cells, row.orig):
                    cells = None
            before = row.before
            same = before is not None and (
                before.position == row.position
                and before.deleted == row.deleted
                and (before.cells is None) == (cells is None)
                and (cells is None or _same_cells(cells, before.cells or ()))
            )
            if not same:
                out.append(
                    GridRowState(
                        row.sheet, row.key, row.position, row.origin, row.deleted, row.orig, cells
                    )
                )
        return out


_Step = tuple[str, int, list[Any], bool]  # (kind, sheet, items, independent)


def _ops_of(steps: Sequence[_Step], limits: GridLimits, index: int) -> list[GridOp]:
    """Adjacent steps of the same kind and sheet become one operation."""
    merged: list[tuple[str, int, list[Any]]] = []
    for kind, sheet, items, _independent in steps:
        last = merged[-1] if merged else None
        if (
            last is not None
            and last[0] == kind
            and last[1] == sheet
            and (kind == "set" or len(last[2]) + len(items) <= 5000)
        ):
            last[2].extend(items)
        else:
            merged.append((kind, sheet, list(items)))
    out: list[GridOp] = []
    for kind, sheet, items in merged:
        if kind == "set":
            out.append(SetCells.model_construct(op="set_cells", sheet=sheet, cells=items))
            continue
        for start in range(0, len(items), 5000):
            chunk = items[start : start + 5000]
            if kind == "delete":
                out.append(DeleteRows.model_construct(op="delete_rows", sheet=sheet, rows=chunk))
            else:
                out.append(RestoreRows.model_construct(op="restore_rows", sheet=sheet, rows=chunk))
    if len(out) > limits.max_ops:
        raise GridOpError("E_GRID_LIMIT", index, "ops")
    return out


def _undo_redo(run: _Apply) -> tuple[list[GridOp], list[GridOp]]:
    created = set(run.created)
    undo: list[_Step] = []
    for entry in reversed(run.history):
        if isinstance(entry, _Write):
            if (entry.sheet, entry.key) in created:
                continue  # the row goes away with the undo of its insertion
            item = (entry.key, entry.col, entry.previous)
            if undo and undo[-1][0] == "set" and undo[-1][1] == entry.sheet:
                undo[-1][2].append(item)
            else:
                undo.append(("set", entry.sheet, [item], True))
        else:
            kind = "restore" if entry.kind == "delete" else "delete"
            undo.append((kind, entry.sheet, list(entry.keys), True))
    redo: list[_Step] = []
    for entry in run.history:
        if isinstance(entry, _Write):
            written = (entry.key, entry.col, entry.value)
            if (
                redo
                and redo[-1][0] == "set"
                and redo[-1][1] == entry.sheet
                and redo[-1][3] == entry.independent
            ):
                redo[-1][2].append(written)
            else:
                redo.append(("set", entry.sheet, [written], entry.independent))
        elif entry.kind == "insert":
            # An insertion is redone by restoring the same rows. It goes before the writes whose
            # type does not depend on the rows around them (they give the same result).
            at = len(redo)
            while at and redo[at - 1][0] == "set" and redo[at - 1][3]:
                at -= 1
            redo.insert(at, ("restore", entry.sheet, list(entry.keys), True))
        else:
            redo.append((entry.kind, entry.sheet, list(entry.keys), True))
    return _ops_of(undo, run.limits, run.index), _ops_of(redo, run.limits, run.index)


def _encoded_size(ops: Sequence[GridOp]) -> int:
    return len(_dumps([op.model_dump(mode="json") for op in ops]).encode())


def apply_ops(
    state: Sequence[GridRowState],
    ops: Sequence[GridOp],
    limits: GridLimits,
    *,
    sheets: Collection[int] | None = None,
) -> AppliedOps:
    """Apply ``ops`` in order, all or nothing (:class:`GridOpError`). ``state`` holds every row of
    the grid; ``sheets`` names the sheets that exist (also those without rows)."""
    run = _Apply(state, sheets, limits)
    run.run(ops)
    changed = run.states()
    if changed:
        by_key = {(r.sheet, r.key): r for r in run.touched.values() if r.before is not None}
        total = sum(r.size if r.size is not None else row_size(r) for r in state)
        grown = False
        for new in changed:
            before = by_key.get((new.sheet, new.row_key))
            old = before.before if before is not None else None
            delta = row_size(new)
            if old is not None:
                delta -= old.size if old.size is not None else row_size(old)
            total += delta
            grown = grown or delta > 0
        if grown and total > limits.max_bytes:
            raise GridOpError("E_GRID_LIMIT", len(ops) - 1, "bytes")
    undo, redo = _undo_redo(run) if changed else ([], [])
    # What the browser sends back to undo or redo must fit in a request (6.7.2).
    for steps in (undo, redo):
        if _encoded_size(steps) > limits.max_body_bytes - 64:  # 64: {"version":…,"ops":…}
            raise GridOpError("E_GRID_LIMIT", len(ops) - 1, "body")
    return AppliedOps(
        changed,
        tuple(run.created),
        undo,
        redo,
        run.cells_written,
        run.rows_deleted,
        run.rows_restored,
        bool(changed),
    )


# --------------------------------------------------------------------------- workbook and records


def to_workbook(
    file_type: FileType, sheets: Sequence[tuple[str, Sequence[GridRowState]]]
) -> Workbook:
    """The rows that are not deleted, in ``position`` order, with their ``row_keys``."""
    out: list[Sheet] = []
    for name, rows in sheets:
        live = sorted((r for r in rows if not r.deleted), key=lambda r: (r.position, r.row_key))
        out.append(
            Sheet(name, tuple(r.current for r in live), row_keys=tuple(r.row_key for r in live))
        )
    return Workbook(file_type, tuple(out))


def record_sha(record: RawRecord) -> str:
    """SHA-256 of the canonical JSON of a record (SPEC 6.7.1)."""

    def pairs(values: Mapping[str, CellValue]) -> list[list[str]]:
        return [[k, normalize_text(cell_text(v))] for k, v in sorted(values.items())]

    text = json.dumps(
        ["record", pairs(record.fields), pairs(record.metadata)],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def record_ordinals(records: Iterable[RawRecord]) -> dict[SourceRef, tuple[str, int]]:
    """``(record_sha, record_ord)`` of each record, given in file order."""
    seen: dict[str, int] = {}
    out: dict[SourceRef, tuple[str, int]] = {}
    for record in records:
        sha = record_sha(record)
        seen[sha] = seen.get(sha, 0) + 1
        out[record.ref] = (sha, seen[sha])
    return out


def tombstone_fp(kind: str, account_id: int | None, sha: str, ordinal: int) -> str:
    text = json.dumps(["edit", kind, account_id or 0, sha, ordinal], separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


# --------------------------------------------------------------------------- diff and counts


@dataclass(frozen=True, slots=True)
class GridDiffItem:
    sheet: int
    row_key: int | None  # None: an error of the whole batch
    label: str
    code: str
    field: str | None
    columns: tuple[int, ...]
    changed: bool = False
    new_code: str | None = None
    new_field: str | None = None


@dataclass(frozen=True, slots=True)
class GridDiff:
    fixed: Sequence[GridDiffItem]
    persisting: Sequence[GridDiffItem]
    new: Sequence[GridDiffItem]
    removed: Sequence[GridDiffItem]
    omitted: Mapping[str, int]
    warnings_before: int = 0
    warnings_after: int = 0

    def count(self, group: Literal["fixed", "persisting", "new", "removed"]) -> int:
        return len(getattr(self, group)) + self.omitted.get(group, 0)


def diff_errors(
    before: Mapping[tuple[int, int], tuple[str, str | None]],
    after: Mapping[tuple[int, int], tuple[str, str | None]],
    deleted: Set[tuple[int, int]],
    batch_before: Set[tuple[str, str | None]],
    batch_after: Set[tuple[str, str | None]],
) -> GridDiff:
    """The four groups of 6.7.4 by row identity (``deleted``: rows deleted by this request)."""
    groups: dict[str, list[GridDiffItem]] = {
        "fixed": [],
        "persisting": [],
        "new": [],
        "removed": [],
    }

    def item(
        key: tuple[int, int] | None,
        error: tuple[str, str | None],
        now: tuple[str, str | None] | None = None,
    ) -> GridDiffItem:
        sheet, row = key if key is not None else (0, None)
        changed = now is not None and now != error
        return GridDiffItem(
            sheet,
            row,
            "" if row is None else str(row),
            error[0],
            error[1],
            (),
            changed,
            now[0] if changed and now is not None else None,
            now[1] if changed and now is not None else None,
        )

    for key in sorted(before):
        if key in deleted:
            groups["removed"].append(item(key, before[key]))
        elif key in after:
            groups["persisting"].append(item(key, before[key], after[key]))
        else:
            groups["fixed"].append(item(key, before[key]))
    for key in sorted(after):
        if key not in before:
            groups["new"].append(item(key, after[key]))

    def order(error: tuple[str, str | None]) -> tuple[str, str]:
        return (error[0], error[1] or "")

    for error in sorted(batch_before, key=order):
        groups["persisting" if error in batch_after else "fixed"].append(item(None, error))
    for error in sorted(batch_after - batch_before, key=order):
        groups["new"].append(item(None, error))
    omitted = {k: max(0, len(v) - MAX_DIFF_GROUP) for k, v in groups.items()}
    return GridDiff(
        groups["fixed"][:MAX_DIFF_GROUP],
        groups["persisting"][:MAX_DIFF_GROUP],
        groups["new"][:MAX_DIFF_GROUP],
        groups["removed"][:MAX_DIFF_GROUP],
        omitted,
    )


_CountKey = Annotated[str, StringConstraints(pattern=r"^E_[A-Z0-9_]{1,40}:[a-z_]{0,40}$")]


class EditCounts(BaseModel):
    """``import_batch.edit_counts`` (JSON of at most 2 KiB): counts and closed codes only."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    edited: int
    inserted: int
    deleted: int
    requests: int
    tombstones: int = 0
    fixed: dict[_CountKey, int] = Field(default_factory=dict)

    def dump(self) -> str:
        fixed = dict(self.fixed)
        while True:
            text = self.model_copy(update={"fixed": fixed}).model_dump_json()
            if len(text.encode()) <= 2048 or not fixed:
                return text
            del fixed[min(fixed, key=lambda k: (fixed[k], k))]


_FIELD: Final = re.compile(r"[a-z_]{1,40}")


def safe_field(name: str | None) -> str | None:
    """A field name usable in codes and counts (the last part of a profile path), or None."""
    if not name:
        return None
    last = name.rsplit(" ", 1)[-1].rsplit(".", 1)[-1]
    return last if _FIELD.fullmatch(last) else None


def count_key(code: str, field_: str | None) -> str:
    return f"{code}:{safe_field(field_) or ''}"
