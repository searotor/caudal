"""Table extraction (SPEC 6 step 3, IMPORT_PROFILES 5 to 8 and 13).

Pure: turns a :class:`Workbook` and an :class:`ImportProfile` into located data rows
(:class:`RawRecord`). It does not read numbers, dates or types (that is :mod:`app.imports.parse`).

Conventions
-----------
* ``SourceRef.sheet`` is the 1-based position of the sheet in the workbook that is extracted and
  ``SourceRef.row`` the 1-based physical row, so messages say "sheet 2, row 17". A sheet with
  ``row_keys`` (the edited grid of a preview, SPEC 6.7) gives the key of the row instead.
* The reader already applies ``file.sheets`` (use :func:`file_options`; the profile's 1-based sheet
  index becomes the 0-based ``SheetSelector.index``). If a caller hands over an unselected
  multi-sheet workbook, :func:`select_profile_sheets` is applied here too (idempotent).
* File level problems (no header, column missing or ambiguous, metadata missing, too many blocks)
  raise :class:`ImportError_` with a code and a detail such as ``sheet 2: columns.units``. The
  detail never contains cell contents. Rows never raise: they are skipped, ignored or yielded.
* Counts (ignored, skipped, sections) go to the optional :class:`ExtractStats`.
* Besides the canonical fields, a record carries ``amount_indicator`` / ``units_indicator`` (the
  cell of ``amount.indicator.column`` / ``units.indicator.column``) and, for positions, a
  ``cash_row`` flag (``True``) when the row matches ``positions.cash_rows``.
* Cells equal to a profile ``empty_values`` text, and blank strings, become ``None`` in the record.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from app.imports.cells import cell_text, find_isin, is_blank, need, strip_affixes
from app.imports.profile import (
    ColumnRef,
    ImportProfile,
    MetaRef,
    RowCondition,
    StructCondition,
)
from app.imports.readers._common import select_sheets as _select_sheet_indexes
from app.imports.textnorm import normalize_text
from app.imports.types import (
    CellValue,
    FileOptions,
    ImportError_,
    Limits,
    RawRecord,
    RowIssue,
    SheetSelector,
    SourceRef,
    Workbook,
)

MAX_BLOCKS_PER_SHEET: Final = 500
AMOUNT_INDICATOR: Final = "amount_indicator"
UNITS_INDICATOR: Final = "units_indicator"
CASH_ROW: Final = "cash_row"

Row = Sequence[CellValue]
Getter = Callable[[Row], CellValue]


@dataclass(slots=True)
class ExtractStats:
    """Counters of one extraction (filled while the iterator is consumed)."""

    sheets: int = 0
    records: int = 0
    ignored: int = 0  # rows dropped by ``ignore_rows``
    skipped: int = 0  # rows dropped by ``skip_if_empty``
    sections: int = 0  # section rows (not data)
    blocks: int = 0
    notes: list[str] = field(default_factory=list)
    # Phase 8b (SPEC 6.7): which rows were ignored or skipped, and the columns each canonical
    # field reads (1-based), per sheet; the grid of the preview marks them.
    ignored_rows: list[tuple[int, int]] = field(default_factory=list)  # (sheet, row key)
    skipped_rows: list[tuple[int, int]] = field(default_factory=list)
    field_columns: dict[int, dict[str, set[int]]] = field(default_factory=dict)


# --------------------------------------------------------------------------- options


def file_options(profile: ImportProfile) -> FileOptions:
    """Reader options of a profile. The 1-based ``sheets.index`` becomes 0-based."""
    spec = profile.file
    sheets = spec.sheets
    selector: SheetSelector
    if sheets.all:
        selector = SheetSelector(all=True)
    elif sheets.name is not None:
        selector = SheetSelector(name=sheets.name)
    elif sheets.name_starts_with is not None:
        selector = SheetSelector(name_starts_with=sheets.name_starts_with)
    else:
        selector = SheetSelector(index=(sheets.index or 1) - 1)
    return FileOptions(
        encoding=spec.encoding, delimiter=spec.delimiter, quote=spec.quote, sheets=selector
    )


def select_profile_sheets(wb: Workbook, profile: ImportProfile) -> Workbook:
    """Apply ``file.sheets`` to a workbook that still holds every sheet.

    A workbook with a single sheet is taken as already selected by the reader.
    """
    selector = file_options(profile).sheets
    if selector.all or len(wb.sheets) <= 1:
        return wb
    chosen = _select_sheet_indexes([s.name for s in wb.sheets], selector, Limits())
    return Workbook(wb.file_type, tuple(wb.sheets[i] for i in chosen), wb.warnings)


# --------------------------------------------------------------------------- errors


def _fail(code: str, sheet_no: int, path: str) -> ImportError_:
    return ImportError_(code, f"sheet {sheet_no}: {path}")


# --------------------------------------------------------------------------- row helpers


def _cell(row: Row, index: int) -> CellValue:
    return row[index] if 0 <= index < len(row) else None


def _row_empty(row: Row) -> bool:
    for v in row:
        if v is None:
            continue
        if isinstance(v, str) and not v.strip():
            continue
        return False
    return True


def _norm_cell(value: CellValue) -> str:
    return normalize_text(cell_text(value))


@dataclass(frozen=True, slots=True)
class _Cond:
    """Compiled literal comparison on normalised text."""

    op: str  # equals | starts_with | contains | empty
    text: str

    def test(self, text: str) -> bool:
        if self.op == "equals":
            return text == self.text
        if self.op == "starts_with":
            return text.startswith(self.text)
        if self.op == "contains":
            return self.text in text
        return not text


def _compile_struct(cond: StructCondition) -> tuple[int | None, _Cond]:
    column = None if cond.column == "any" else int(cond.column) - 1
    for op in ("equals", "starts_with", "contains"):
        value = getattr(cond, op)
        if value is not None:
            return column, _Cond(op, normalize_text(value))
    raise AssertionError("validated by the profile")  # pragma: no cover


def _struct_match(compiled: tuple[int | None, _Cond], row: Row) -> bool:
    column, cond = compiled
    if column is not None:
        return cond.test(_norm_cell(_cell(row, column)))
    return any(v is not None and cond.test(_norm_cell(v)) for v in row)


# --------------------------------------------------------------------------- header


def _header_names(rows: Sequence[Row], fill_right: bool) -> list[str]:
    """Normalised column names; several rows are merged with ``" / "`` (IMPORT_PROFILES 6)."""
    return merge_header_rows(rows, fill_right, _norm_cell)


def merge_header_rows(
    rows: Sequence[Row], fill_right: bool, show: Callable[[CellValue], str]
) -> list[str]:
    """One name per column from 1-4 header rows, each part written with ``show``.

    The single merging rule of the schema: the extractor uses it with normalised parts and the
    assistant with the parts as written, so that both always name the columns alike.
    """
    width = max((len(r) for r in rows), default=0)
    parts: list[list[str]] = [[] for _ in range(width)]
    for ri, row in enumerate(rows):
        last = ri == len(rows) - 1
        carry = ""
        for c in range(width):
            text = show(_cell(row, c))
            if text:
                carry = text
            elif not last and fill_right:
                text = carry
            if text and (not parts[c] or normalize_text(parts[c][-1]) != normalize_text(text)):
                parts[c].append(text)
    return [" / ".join(p) for p in parts]


def _find_header(rows: Sequence[Row], wanted: Sequence[str], within: int) -> int | None:
    targets = [normalize_text(w) for w in wanted]
    for i in range(min(within, len(rows))):
        names = {_norm_cell(v) for v in rows[i] if v is not None}
        if all(t in names for t in targets):
            return i
    return None


# --------------------------------------------------------------------------- locators


def _post(ref: object, value: CellValue) -> CellValue:
    """``strip_prefix`` / ``strip_suffix`` / ``extract: isin`` on one located value."""
    prefix = getattr(ref, "strip_prefix", None)
    suffix = getattr(ref, "strip_suffix", None)
    extract = getattr(ref, "extract", None)
    if prefix is None and suffix is None and extract is None:
        return value
    if value is None:
        return None
    text = strip_affixes(cell_text(value), prefix, suffix)
    if extract == "isin":
        return find_isin(text)
    return text or None


def _column_index(ref: ColumnRef, names: Sequence[str] | None, sheet_no: int, path: str) -> int:
    """0-based column of a non-composite locator. Raises the E_COLUMN_* errors."""
    if ref.index is not None:
        return ref.index - 1
    if names is None:  # header: none; the profile validation already forbids names
        raise _fail("E_COLUMN_NOT_FOUND", sheet_no, path)
    if ref.header_starts_with is not None:
        prefix = normalize_text(ref.header_starts_with)
        hits = [i for i, n in enumerate(names) if n.startswith(prefix)]
        if not hits:
            raise _fail("E_COLUMN_NOT_FOUND", sheet_no, path)
        if len(hits) > 1:
            raise _fail("E_COLUMN_AMBIGUOUS", sheet_no, path)
        idx = hits[0]
    else:
        wanted = normalize_text(need(ref.header))
        hits = [i for i, n in enumerate(names) if n == wanted]
        if ref.occurrence is not None:
            if ref.occurrence > len(hits):
                raise _fail("E_COLUMN_NOT_FOUND", sheet_no, path)
            idx = hits[ref.occurrence - 1]
        else:
            if not hits:
                raise _fail("E_COLUMN_NOT_FOUND", sheet_no, path)
            if len(hits) > 1:
                raise _fail("E_COLUMN_AMBIGUOUS", sheet_no, path)
            idx = hits[0]
    return idx


def _single_getter(ref: ColumnRef, names: Sequence[str] | None, sheet_no: int, path: str) -> Getter:
    idx = _column_index(ref, names, sheet_no, path)
    return lambda row: _cell(row, idx)


def column_numbers(ref: ColumnRef, names: Sequence[str] | None, sheet_no: int) -> list[int]:
    """1-based columns a locator reads (none for a constant)."""
    if ref.const is not None:
        return []
    parts = ref.join if ref.join is not None else [ref]
    return [_column_index(p, names, sheet_no, "columns") + 1 for p in parts]


def make_getter(ref: ColumnRef, names: Sequence[str] | None, sheet_no: int, path: str) -> Getter:
    """Compile a column locator (IMPORT_PROFILES 8) against the header names of a table."""
    if ref.const is not None:
        const = _post(ref, ref.const)
        return lambda row: const
    if ref.join is not None:
        parts = [
            _single_getter(p, names, sheet_no, f"{path}.join[{i}]") for i, p in enumerate(ref.join)
        ]
        separator = ref.separator if ref.separator is not None else " "

        def joined(row: Row) -> CellValue:
            texts = []
            for part in parts:
                t = cell_text(part(row)).strip()
                if t:
                    texts.append(t)
            return _post(ref, separator.join(texts)) if texts else None

        return joined
    base = _single_getter(ref, names, sheet_no, path)
    if ref.strip_prefix is None and ref.strip_suffix is None and ref.extract is None:
        return base
    return lambda row: _post(ref, base(row))


# --------------------------------------------------------------------------- metadata


def _label_remainder(text: str, label: str) -> str:
    want = normalize_text(label)
    for cut in range(1, len(text) + 1):
        if normalize_text(text[:cut]) == want:
            return text[cut:].strip()
    return text.strip()


def _metadata_value(
    ref: MetaRef, rows: Sequence[Row], sheet_name: str, sheet_no: int, path: str
) -> CellValue:
    value: CellValue = None
    if ref.const is not None:
        value = ref.const
    elif ref.sheet_name is not None:
        value = sheet_name
    elif ref.cell is not None:
        row = rows[ref.cell.row - 1] if ref.cell.row <= len(rows) else ()
        value = _cell(row, ref.cell.column - 1)
    else:
        label = need(ref.label)
        cond = (
            _Cond("equals", normalize_text(label.equals))
            if label.equals is not None
            else _Cond("starts_with", normalize_text(label.starts_with or ""))
        )
        distance = ref.distance or 1
        found = False
        for r in range(min(ref.within_rows or 50, len(rows))):
            for c, v in enumerate(rows[r]):
                if v is None or not cond.test(_norm_cell(v)):
                    continue
                found = True
                if ref.take == "same":
                    value = _label_remainder(cell_text(v), label.starts_with or "")
                elif ref.take == "below":
                    value = _cell(rows[r + distance], c) if r + distance < len(rows) else None
                else:
                    value = _cell(rows[r], c + distance)
                break
            if found:
                break
    value = _post(ref, value)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise _fail("E_METADATA_NOT_FOUND", sheet_no, path)
    return value


# --------------------------------------------------------------------------- the extractor


@dataclass(slots=True)
class _Segment:
    """One table (the whole sheet, or one block) ready to be read."""

    header_rows: Sequence[Row]
    start: int  # first data row (0-based)
    end: int  # exclusive
    capture: dict[str, CellValue]


class TableExtractor:
    """Locates the data rows of every selected sheet (stateless; safe to reuse)."""

    def extract(
        self, wb: Workbook, profile: ImportProfile, stats: ExtractStats | None = None
    ) -> Iterator[RawRecord | RowIssue]:
        """Yield :class:`RawRecord` s in file order (and :class:`RowIssue` s, none today).

        The iterator is lazy: file level errors (:class:`ImportError_`) surface when it is consumed.
        """
        stats = stats if stats is not None else ExtractStats()
        wb = select_profile_sheets(wb, profile)
        plan = _Plan(profile)
        for sheet_idx, sheet in enumerate(wb.sheets):
            stats.sheets += 1
            yield from plan.sheet(
                sheet_idx + 1, sheet.name, sheet.rows, stats, row_keys=sheet.row_keys
            )


def detect_header_names(profile: ImportProfile, rows: Sequence[Row]) -> list[str] | None:
    """Normalised column names of the first table of a sheet, for ``match.headers``.

    ``None`` if the profile has no header or the header is not found in the sheet.
    """
    plan = _Plan(profile)
    try:
        for seg in plan._segments(1, rows, ExtractStats()):
            header = profile.table.header
            if isinstance(header, str):
                return None
            return _header_names(seg.header_rows, header.fill == "right")
    except ImportError_:
        return None
    return None


class _Plan:
    """The profile compiled once per extraction."""

    def __init__(self, profile: ImportProfile) -> None:
        self.p = profile
        self.empties = frozenset(normalize_text(v) for v in profile.formats.empty_values)
        self.columns = profile.mapped_columns()
        self.fill_down = profile.fill_down
        self.skip_if_empty = profile.skip_if_empty
        table = profile.table
        self.header_none = isinstance(table.header, str)
        self.blocks = table.blocks
        self.block_start = _compile_struct(table.blocks.start) if table.blocks else None
        self.end_before = _compile_struct(table.end.before) if table.end.before else None
        self.sections = profile.sections
        self.metadata = profile.metadata.present() if profile.metadata is not None else {}
        self.cash_rows: RowCondition | None = (
            profile.positions.cash_rows if profile.positions is not None else None
        )
        self.indicators: dict[str, ColumnRef] = {}
        if profile.amount is not None and profile.amount.indicator is not None:
            self.indicators[AMOUNT_INDICATOR] = profile.amount.indicator.column
        if profile.units is not None and profile.units.indicator is not None:
            self.indicators[UNITS_INDICATOR] = profile.units.indicator.column

    # ------------------------------------------------------------------ sheet level

    def sheet(
        self,
        sheet_no: int,
        name: str,
        rows: Sequence[Row],
        stats: ExtractStats,
        *,
        row_keys: Sequence[int] | None = None,
    ) -> Iterator[RawRecord | RowIssue]:
        meta = {
            f: _metadata_value(ref, rows, name, sheet_no, f"metadata.{f}")
            for f, ref in self.metadata.items()
        }
        for seg in self._segments(sheet_no, rows, stats):
            yield from self._segment(sheet_no, rows, seg, meta, stats, row_keys)

    def _segments(
        self, sheet_no: int, rows: Sequence[Row], stats: ExtractStats
    ) -> Iterator[_Segment]:
        table = self.p.table
        header = table.header
        k = 1 if isinstance(header, str) else header.rows
        if self.blocks is not None and self.block_start is not None:
            starts = [i for i, r in enumerate(rows) if _struct_match(self.block_start, r)]
            if not starts:
                raise _fail("E_HEADER_NOT_FOUND", sheet_no, "table.blocks.start")
            if len(starts) > MAX_BLOCKS_PER_SHEET:
                raise ImportError_("E_FILE_LIMIT", "blocks")
            for n, s in enumerate(starts):
                hdr = s + self.blocks.header_offset
                if hdr + k > len(rows):
                    raise _fail("E_HEADER_NOT_FOUND", sheet_no, "table.blocks.header_offset")
                limit = starts[n + 1] if n + 1 < len(starts) else len(rows)
                capture: dict[str, CellValue] = {}
                if self.blocks.capture is not None:
                    for f, cap in self.blocks.capture.present().items():
                        value = _post(cap, _cell(rows[s], cap.column - 1))
                        if value is not None and not (isinstance(value, str) and not value.strip()):
                            capture[f] = value
                stats.blocks += 1
                yield self._cut(rows, rows[hdr : hdr + k], hdr + k, limit, capture)
            return
        if isinstance(header, str):  # "none"
            yield self._cut(rows, [], 0, len(rows), {})
            return
        if header.row is not None:
            hdr = header.row - 1
        else:
            find = need(header.find)
            found = _find_header(rows, find.contains_all, find.within_rows)
            if found is None:
                raise _fail("E_HEADER_NOT_FOUND", sheet_no, "table.header.find")
            hdr = found
        if hdr + k > len(rows):
            raise _fail("E_HEADER_NOT_FOUND", sheet_no, "table.header")
        yield self._cut(rows, rows[hdr : hdr + k], hdr + k, len(rows), {})

    def _cut(
        self,
        rows: Sequence[Row],
        header_rows: Sequence[Row],
        header_end: int,
        limit: int,
        capture: dict[str, CellValue],
    ) -> _Segment:
        """Start and end of the data rows of one table (IMPORT_PROFILES 6 ``end``)."""
        table = self.p.table
        start = header_end + table.data_offset
        end = limit
        if self.end_before is not None:
            for i in range(start, end):
                if _struct_match(self.end_before, rows[i]):
                    end = i
                    break
        if table.end.at == "first_empty_row":
            for i in range(start, end):
                if _row_empty(rows[i]):
                    end = i
                    break
        elif self.end_before is None:
            while end > start and _row_empty(rows[end - 1]):
                end -= 1
        end = max(start, end - table.end.skip_footer_rows)
        return _Segment(header_rows, start, end, capture)

    # ------------------------------------------------------------------ segment level

    def _segment(
        self,
        sheet_no: int,
        rows: Sequence[Row],
        seg: _Segment,
        sheet_meta: Mapping[str, CellValue],
        stats: ExtractStats,
        row_keys: Sequence[int] | None,
    ) -> Iterator[RawRecord | RowIssue]:
        p = self.p
        names: list[str] | None = None
        if not self.header_none:
            header = p.table.header
            if isinstance(header, str):  # pragma: no cover - header_none is False
                raise AssertionError("header")
            names = _header_names(seg.header_rows, header.fill == "right")
        getters: dict[str, Getter] = {
            f: make_getter(ref, names, sheet_no, f"columns.{f}") for f, ref in self.columns.items()
        }
        for key, ref in self.indicators.items():
            getters[key] = make_getter(ref, names, sheet_no, key.replace("_", "."))
        found_columns = stats.field_columns.setdefault(sheet_no, {})
        for name_, ref in (*self.columns.items(), *self.indicators.items()):
            found_columns.setdefault(name_, set()).update(column_numbers(ref, names, sheet_no))
        ignore = [
            self._condition(c, names, sheet_no, f"ignore_rows[{i}]")
            for i, c in enumerate(p.ignore_rows)
        ]
        cash = (
            self._condition(self.cash_rows, names, sheet_no, "positions.cash_rows")
            if self.cash_rows is not None
            else None
        )
        meta = dict(sheet_meta)
        meta.update(seg.capture)
        section_col = self.sections.column - 1 if self.sections is not None else -1
        section_value: CellValue = None
        memory: dict[str, CellValue] = {}
        empties = self.empties

        def lookup(fields: Mapping[str, CellValue], name: str) -> CellValue:
            v = fields.get(name)
            if is_blank(v, empties):
                v = meta.get(name)
            return None if is_blank(v, empties) else v

        for i in range(seg.start, seg.end):
            row = rows[i]
            if _row_empty(row):
                continue
            if self.sections is not None and self._is_section(row, section_col):
                section_value = _post(self.sections, _cell(row, section_col))
                stats.sections += 1
                continue
            fields: dict[str, CellValue] = {}
            for f, getter in getters.items():
                v = getter(row)
                fields[f] = None if is_blank(v, empties) else v
            if self.sections is not None and section_value is not None:
                fields[self.sections.field] = section_value
            if ignore and any(self._row_matches(c, row, fields, meta) for c in ignore):
                stats.ignored += 1
                stats.ignored_rows.append((sheet_no, row_keys[i] if row_keys else i + 1))
                continue
            for f in self.fill_down:
                if f not in fields:
                    continue
                if fields[f] is None and f in memory:
                    fields[f] = memory[f]
                elif fields[f] is not None:
                    memory[f] = fields[f]
            if any(lookup(fields, f) is None for f in self.skip_if_empty):
                stats.skipped += 1
                stats.skipped_rows.append((sheet_no, row_keys[i] if row_keys else i + 1))
                continue
            if cash is not None and self._row_matches(cash, row, fields, meta):
                fields[CASH_ROW] = True
            stats.records += 1
            yield RawRecord(
                SourceRef(sheet_no, row_keys[i] if row_keys else i + 1, None), fields, meta
            )

    def _is_section(self, row: Row, column: int) -> bool:
        """A section row has exactly one non-empty cell, in the section column."""
        if is_blank(_cell(row, column)):
            return False
        return all(c == column or is_blank(v) for c, v in enumerate(row))

    def _condition(
        self, cond: RowCondition, names: Sequence[str] | None, sheet_no: int, path: str
    ) -> tuple[str | None, Getter | None, _Cond]:
        if cond.empty:
            test = _Cond("empty", "")
        else:
            for op in ("equals", "starts_with", "contains"):
                value = getattr(cond, op)
                if value is not None:
                    test = _Cond(op, normalize_text(value))
                    break
            else:  # pragma: no cover - validated by the profile
                raise AssertionError("condition")
        if cond.field is not None:
            return cond.field, None, test
        return None, make_getter(need(cond.column), names, sheet_no, f"{path}.column"), test

    def _row_matches(
        self,
        compiled: tuple[str | None, Getter | None, _Cond],
        row: Row,
        fields: Mapping[str, CellValue],
        meta: Mapping[str, CellValue],
    ) -> bool:
        name, getter, test = compiled
        if name is not None:
            value = fields.get(name)
            if is_blank(value, self.empties):
                value = meta.get(name)
        else:
            value = need(getter)(row)
        if is_blank(value, self.empties):
            return test.op == "empty"
        return test.test(_norm_cell(value))
