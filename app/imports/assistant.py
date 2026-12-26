"""Mapping assistant (SPEC 6, criterion 2 of phase 3): logic without a user interface.

Two halves:

* :meth:`ProfileAssistant.propose` looks at a :class:`Workbook` that has already been read and
  *proposes*: the header row, the columns with the kind of data they hold (date, number, text,
  ISIN...) and candidate canonical fields, the decimal and thousands separators, the date formats
  and the negative forms observed. It decides nothing.
* The setters (``set_kind``, ``set_table``, ``map_column``, ``set_formats``, ``set_amount``,
  ``add_type_rule``, ``set_dedupe``, ``set_match``...) record the user's explicit answers one step
  at a time. Each one validates its fragment with the real profile models (errors are
  :class:`ProfileError` with the key path, never the value) and checks it against the workbook
  (a referenced header must exist, once). :meth:`build` validates the whole profile and returns it
  with its canonical YAML. The UI (phase 5) only drives these calls.

The assistant covers plain tables (header row or none, columns by name or index, ``const``,
``join``, indicators, type rules, ``ignore_rows``, ``dedupe``, ``transfers``, ``match``). Metadata
blocks, ``blocks`` and ``sections`` are written by hand as YAML (the profile then enters as
``unverified``; a profile built here is verified, IMPORT_PROFILES 17 bis). Nothing is read from the
file system and no cell value is logged.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Final, Literal, cast

from pydantic import BaseModel, ValidationError

from app.imports.cells import cell_text, find_isin
from app.imports.extract import _find_header, _header_names, merge_header_rows
from app.imports.matching import GENERIC_HEADERS
from app.imports.profile import (
    ALLOWED_FIELDS,
    AmountSpec,
    ColumnRef,
    FileSpec,
    FormatsSpec,
    ImportProfile,
    MatchSpec,
    RowCondition,
    TableSpec,
    Text80,
    Text500,
    TransfersSpec,
    TypeRule,
    TypesSpec,
    UnitsSpec,
    _join_path,
    _to_profile_error,
)
from app.imports.textnorm import normalize_text
from app.imports.types import CellValue, FileType, ImportError_, ProfileError, Sheet, Workbook
from app.imports.values import CellError, DateFmt, NumFmt, read_date, read_number

Kind = Literal["transactions", "positions", "cash", "prices"]
DataType = Literal["date", "number", "text", "empty"]

HEADER_SCAN_ROWS: Final = 50
SAMPLE_ROWS: Final = 200
DOMINANT: Final = 0.7  # tolerates a footer or a few stray rows

DATE_CANDIDATES: Final[tuple[str, ...]] = (
    "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%d-%m-%y",
    "%d.%m.%y", "%Y%m%d", "%d %b %Y", "%d-%b-%Y", "%d/%b/%Y", "%d %B %Y", "%d %b %y",
    "%m/%d/%Y",
)  # fmt: skip
NUMBER_CANDIDATES: Final[tuple[tuple[str, str], ...]] = (
    (".", "none"), (",", "none"), (",", "."), (".", ","), (",", " "), (".", " "), (".", "'"),
)  # fmt: skip
DELIMITERS: Final = (";", "\t", "|", ",")

# Generic vocabulary (es/en) that hints at a field; matched as substrings of the normalised header.
FIELD_HINTS: Final[Mapping[str, tuple[str, ...]]] = {
    "value_date": ("fecha valor", "value date", "settlement", "liquidaci"),
    "date": ("fecha", "date", "dia", "day"),
    "as_of": ("as of", "a fecha", "valoracion", "valuation"),
    "price_date": ("fecha precio", "price date", "fecha cotiz"),
    "isin": ("isin",),
    "ticker": ("ticker", "symbol", "simbolo", "símbolo"),
    "name": ("fondo", "fund", "producto", "product", "nombre", "name", "valor", "security"),
    "units": ("unidades", "units", "participaciones", "quantity", "cantidad", "titulos", "títulos"),
    "price": ("precio", "price", "nav", "liquidativo", "cotiz"),
    "amount": ("importe", "amount", "efectivo", "neto", "net"),
    "debit": ("debe", "debit", "cargo", "charge"),
    "credit": ("haber", "credit", "abono", "payment"),
    "balance": ("saldo", "balance"),
    "currency": ("divisa", "currency", "moneda", "ccy"),
    "type": ("tipo", "type", "operaci", "operation", "movimiento"),
    "description": ("concepto", "description", "detalle", "detail", "descripci"),
    "counterparty": ("beneficiario", "ordenante", "payee", "payer", "counterparty"),
    "external_id": ("referencia", "reference", "ref."),
    "account_ref": ("cuenta", "account", "contrato", "contract"),
    "fee": ("comisi", "fee", "commission"),
    "tax": ("retenci", "impuesto", "tax", "withholding"),
    "value": ("valor de mercado", "market value", "valor total", "value"),
    "cost": ("coste", "cost"),
}  # fmt: skip
_DATE_FIELDS: Final = frozenset({"date", "value_date", "as_of", "price_date"})
_NUMBER_FIELDS: Final = frozenset(
    {"units", "price", "amount", "debit", "credit", "balance", "amount_base", "fee", "tax",
     "value", "cost"}
)  # fmt: skip
# Linear: every character class below is disjoint from its neighbours, so there is nothing to
# backtrack over. The text is capped at _NUM_LIKE_MAX_CHARS before matching.
_NUM_LIKE = re.compile(r"[+\-\u2212(]?[ \t]{0,8}[0-9][0-9.,' \u00a0]*[)]?[ \t]{0,8}[\-)]?")
_NUM_LIKE_MAX_CHARS: Final = 64


class AssistantOrderError(ImportError_):
    """A step was answered before the steps it depends on."""

    def __init__(self, step: str) -> None:
        super().__init__("E_ASSISTANT_ORDER", step)


# --------------------------------------------------------------------------- proposals


@dataclass(frozen=True, slots=True)
class ColumnCandidate:
    index: int  # 1-based
    header: str | None  # as written; several rows merged (None without a header)
    data_type: DataType
    suggested_fields: tuple[str, ...]  # best first; only fields the kind admits
    occurrence: int | None = None  # 1-based, only when several columns share the name


@dataclass(frozen=True, slots=True)
class Proposal:
    file_type: FileType
    header_row: int | None  # 1-based first header row, None without a header
    columns: tuple[ColumnCandidate, ...]
    date_formats: tuple[str, ...]  # formats that read every text date observed (<= 4)
    month_names: Literal["en", "es"] | None
    decimal: Literal[".", ","] | None  # None: no text number shows a separator
    thousands: Literal["none", ".", ",", " ", "'"] | None
    negative: tuple[Literal["leading_minus", "trailing_minus", "parentheses"], ...]
    delimiter_hint: str | None  # CSV that looks read with the wrong delimiter
    delimiter: str | None = None  # CSV: the delimiter the sample was read with
    encoding: str | None = None  # CSV: the encoding the sample was read with
    header_rows: int = 0  # number of header rows the columns were named from (0: none)


@dataclass(frozen=True, slots=True)
class BuiltProfile:
    profile: ImportProfile
    yaml: str
    sha256: str


def _is_numberish(text: str) -> bool:
    text = text.strip()
    return len(text) <= _NUM_LIKE_MAX_CHARS and _NUM_LIKE.fullmatch(text) is not None


def _native_kind(value: CellValue) -> DataType | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return "empty"
    if isinstance(value, datetime | date):
        return "date"
    if isinstance(value, Decimal):
        return "number"
    return None  # text: needs the formats to be told apart


class _Reader:
    """Reads observed text with candidate formats (the real readers; never ``strptime``)."""

    def __init__(self, today: date) -> None:
        self.today = today
        self._dates: dict[tuple[str, str], DateFmt] = {}
        self._numbers: dict[tuple[str, str, tuple[str, ...]], NumFmt] = {}

    def date_ok(self, text: str, fmt: str, months: str = "en") -> bool:
        key = (fmt, months)
        compiled = self._dates.get(key)
        if compiled is None:
            spec = FormatsSpec.model_validate({"date": [fmt], "month_names": months})
            compiled = self._dates[key] = DateFmt.of(spec, self.today)
        try:
            return read_date(text, compiled) is not None
        except CellError:
            return False

    def any_date(self, text: str) -> bool:
        return any(self.date_ok(text, f, m) for f in DATE_CANDIDATES for m in ("en", "es"))

    def number_ok(self, text: str, decimal: str, thousands: str, negative: Sequence[str]) -> bool:
        key = (decimal, thousands, tuple(negative))
        compiled = self._numbers.get(key)
        if compiled is None:
            spec = FormatsSpec.model_validate(
                {"decimal": decimal, "thousands": thousands, "negative": list(negative)}
            )
            compiled = self._numbers[key] = NumFmt.of(spec)
        try:
            return read_number(text, compiled, 8) is not None
        except CellError:
            return False


def _written(value: CellValue) -> str:
    """A header cell as written, with the whitespace the profile text does not admit collapsed."""
    return "" if value is None else " ".join(cell_text(value).replace("\ufeff", "").split())


def _column_names(sheet: Sheet, header_row: int, header_rows: int, width: int) -> list[str]:
    start = header_row - 1
    names = merge_header_rows(sheet.rows[start : start + header_rows], True, _written)
    return names + [""] * (width - len(names))


def _is_two_row_header(sheet: Sheet, header_row: int, reader: _Reader) -> bool:
    """``header_row`` is the second of two header rows.

    Conservative: the row above holds only text in two or more cells, and it alone titles some
    column that has data below (a lone report title or a ``label: value`` line does not).
    """
    if header_row < 2:
        return False
    upper = [_written(v) for v in sheet.rows[header_row - 2]]
    titles = [t for t in upper if t]
    if len(titles) < 2 or any(_is_numberish(t) or reader.any_date(t) for t in titles):
        return False
    lower = sheet.rows[header_row - 1]
    data = sheet.rows[header_row : header_row + 5]
    return any(
        title
        and (c >= len(lower) or not _written(lower[c]))
        and any(c < len(row) and _written(row[c]) for row in data)
        for c, title in enumerate(upper)
    )


def _sample(sheet: Sheet, data_start: int, columns: int) -> list[list[CellValue]]:
    start = data_start
    rows = [list(r) + [None] * (columns - len(r)) for r in sheet.rows[start : start + SAMPLE_ROWS]]
    return [r for r in rows if any(c is not None and cell_text(c).strip() for c in r)]


def _detect_header(sheet: Sheet, reader: _Reader) -> int | None:
    """First text-only row (>= 2 cells) followed by a row that holds a number or a date."""
    rows = sheet.rows

    def kinds(row: Sequence[CellValue]) -> list[DataType]:
        out: list[DataType] = []
        for cell in row:
            native = _native_kind(cell)
            if native is not None:
                out.append(native)
                continue
            text = cell_text(cell).strip()
            if _is_numberish(text) or reader.any_date(text):
                out.append("number")
            else:
                out.append("text")
        return out

    limit = min(len(rows), HEADER_SCAN_ROWS)
    for i in range(limit):
        cur = [k for k in kinds(rows[i]) if k != "empty"]
        if len(cur) < 2 or any(k != "text" for k in cur):
            continue
        for j in range(i + 1, min(len(rows), i + 4)):
            nxt = [k for k in kinds(rows[j]) if k != "empty"]
            if nxt:
                if any(k in ("number", "date") for k in nxt):
                    return i + 1
                break
    return None


_TEXT_FIELDS: Final = (
    "description", "type", "name", "counterparty", "external_id", "currency", "account_ref",
    "ticker", "other_code", "transfer_ref", "price_currency",
)  # fmt: skip


def _type_fits(field: str, data_type: DataType) -> bool:
    if data_type == "date":
        return field in _DATE_FIELDS
    if data_type == "number":
        return field in _NUMBER_FIELDS
    if data_type == "text":
        return field not in _DATE_FIELDS and field not in _NUMBER_FIELDS
    return True


def _hint_fields(header: str | None, data_type: DataType, kind: Kind) -> tuple[str, ...]:
    """Fields suggested for a column: by header vocabulary first, then by the kind of data."""
    allowed = ALLOWED_FIELDS[kind]
    out: list[str] = []
    if header:
        text = normalize_text(header)
        for field, tokens in FIELD_HINTS.items():
            if field in allowed and _type_fits(field, data_type) and any(t in text for t in tokens):
                out.append(field)
    by_type: tuple[str, ...] = ()
    if data_type == "date":
        by_type = tuple(sorted(_DATE_FIELDS))
    elif data_type == "number":
        by_type = tuple(sorted(_NUMBER_FIELDS))
    elif data_type == "text":
        by_type = _TEXT_FIELDS
    out.extend(f for f in by_type if f in allowed and f not in out)
    return tuple(out)


# --------------------------------------------------------------------------- the assistant


class ProfileAssistant:
    """Builds an :class:`ImportProfile` from explicit answers (see the module docstring)."""

    def __init__(self, workbook: Workbook, *, sheet: int = 1, today: date | None = None) -> None:
        if workbook.file_type is FileType.PP_XML or not workbook.sheets:
            raise ImportError_("E_ASSISTANT_FILE")
        if not 1 <= sheet <= len(workbook.sheets):
            raise ImportError_("E_SHEET_NOT_FOUND")
        self._wb = workbook
        self._sheet = workbook.sheets[sheet - 1]
        self._sheet_no = sheet
        self._reader = _Reader(today or datetime.now(UTC).date())
        self._d: dict[str, Any] = {"schema": 1}
        self._kind: Kind | None = None
        self._width = max((len(r) for r in self._sheet.rows), default=0)
        self._names: list[str] | None = None
        self._header_none = False

    # ------------------------------------------------------------------ proposals

    def _header_choice(
        self, header_row: int | None, header_rows: int | None
    ) -> tuple[int | None, int]:
        """The header to read the sheet with: what the user says, else what is detected."""
        if header_rows == 0:
            return None, 0
        if header_row is None:
            header_row = _detect_header(self._sheet, self._reader)
            if header_row is None:
                return None, 0
            if header_rows is None and _is_two_row_header(self._sheet, header_row, self._reader):
                return header_row - 1, 2
        rows = header_rows or 1
        if header_row < 1 or header_row - 1 + rows > len(self._sheet.rows):
            raise ProfileError("E_HEADER_NOT_FOUND", "table.header")
        return header_row, rows

    def propose(
        self,
        kind: Kind = "transactions",
        *,
        header_row: int | None = None,
        header_rows: int | None = None,
    ) -> Proposal:
        """Observations about the sheet; nothing is applied.

        ``header_row`` (first header row, 1-based) and ``header_rows`` (0: no header) are the
        user's choice; absent, they are detected.
        """
        sheet = self._sheet
        header_row, header_rows = self._header_choice(header_row, header_rows)
        data_start = 0 if header_row is None else header_row - 1 + header_rows
        sample = _sample(sheet, data_start, self._width)
        names = (
            [""] * self._width
            if header_row is None
            else _column_names(sheet, header_row, header_rows, self._width)
        )
        normalized = [normalize_text(n) for n in names]
        repeated = Counter(n for n in normalized if n)
        seen: Counter[str] = Counter()
        texts: list[list[str]] = [[] for _ in range(self._width)]
        data_types: list[DataType] = []
        date_cells: list[str] = []
        number_cells: list[str] = []
        for c in range(self._width):
            counts: Counter[str] = Counter()
            col_dates: list[str] = []
            col_numbers: list[str] = []
            for row in sample:
                cell = row[c]
                native = _native_kind(cell)
                if native == "empty":
                    continue
                if native is not None:
                    counts[native] += 1
                    continue
                text = cell_text(cell).strip()
                texts[c].append(text)
                if self._reader.any_date(text):
                    counts["date"] += 1
                    col_dates.append(text)
                elif _is_numberish(text):
                    counts["number"] += 1
                    col_numbers.append(text)
                else:
                    counts["text"] += 1
            total = sum(counts.values())
            kind_c: DataType = "empty"
            if total:
                best = counts.most_common(1)[0]
                kind_c = cast(DataType, best[0]) if best[1] / total >= DOMINANT else "text"
            data_types.append(kind_c)
            if kind_c == "date":
                date_cells.extend(col_dates)
            elif kind_c == "number":
                number_cells.extend(col_numbers)
        formats, months = self._date_formats(date_cells)
        decimal, thousands, negative = self._number_format(number_cells)
        columns = []
        for c in range(self._width):
            header = names[c] or None
            occurrence = None
            if repeated[normalized[c]] > 1:
                seen[normalized[c]] += 1
                occurrence = seen[normalized[c]]
            suggested = list(_hint_fields(header, data_types[c], kind))
            if data_types[c] == "text" and any(find_isin(t) for t in texts[c][:20]):
                suggested.insert(0, "isin")
            columns.append(
                ColumnCandidate(c + 1, header, data_types[c], tuple(suggested), occurrence)
            )
        return Proposal(
            file_type=self._wb.file_type,
            header_row=header_row,
            header_rows=header_rows,
            columns=tuple(columns),
            date_formats=formats,
            month_names=months,
            decimal=decimal,
            thousands=thousands,
            negative=negative,
            delimiter_hint=self._delimiter_hint(),
        )

    def _delimiter_hint(self) -> str | None:
        if self._wb.file_type is not FileType.CSV or self._width != 1:
            return None
        votes: Counter[str] = Counter()
        for row in self._sheet.rows[:SAMPLE_ROWS]:
            text = cell_text(row[0]) if row else ""
            for d in DELIMITERS:
                votes[d] += text.count(d)
        best = votes.most_common(1)
        return best[0][0] if best and best[0][1] > 0 else None

    def _date_formats(
        self, cells: Sequence[str]
    ) -> tuple[tuple[str, ...], Literal["en", "es"] | None]:
        if not cells:
            return (), None
        month_sets: tuple[Literal["en", "es"], ...] = ("en", "es")
        for months in month_sets:
            remaining = list(cells)
            chosen: list[str] = []
            while remaining and len(chosen) < 4:
                best = max(
                    DATE_CANDIDATES,
                    key=lambda f: sum(self._reader.date_ok(t, f, months) for t in remaining),
                )
                covered = [t for t in remaining if self._reader.date_ok(t, best, months)]
                if not covered:
                    break
                chosen.append(best)
                remaining = [t for t in remaining if t not in covered]
            if not remaining:
                uses_names = any("%b" in f or "%B" in f for f in chosen)
                return tuple(chosen), (months if uses_names else None)
        return (), None

    def _number_format(
        self, cells: Sequence[str]
    ) -> tuple[
        Literal[".", ","] | None,
        Literal["none", ".", ",", " ", "'"] | None,
        tuple[Literal["leading_minus", "trailing_minus", "parentheses"], ...],
    ]:
        negative: list[Literal["leading_minus", "trailing_minus", "parentheses"]] = [
            "leading_minus"
        ]
        if any(t.startswith("(") and t.endswith(")") for t in cells):
            negative.append("parentheses")
        if any(t.endswith(("-", "\u2212")) for t in cells):
            negative.append("trailing_minus")
        if not any("," in t or "." in t for t in cells):
            return None, None, tuple(negative)
        for decimal, thousands in NUMBER_CANDIDATES:
            if all(self._reader.number_ok(t, decimal, thousands, negative) for t in cells):
                return cast(Any, decimal), cast(Any, thousands), tuple(negative)
        return None, None, tuple(negative)

    def distinct_values(self, column: int, limit: int = 200) -> list[str]:
        """Distinct texts of a data column (for the type rules step; shown on screen only)."""
        if not 1 <= column <= self._width:
            raise ProfileError("E_COLUMN_NOT_FOUND", "column")
        self._need("table")
        start = self._data_start()
        seen: dict[str, None] = {}
        for row in self._sheet.rows[start:]:
            text = cell_text(row[column - 1]).strip() if column - 1 < len(row) else ""
            if text and text not in seen:
                seen[text] = None
                if len(seen) >= limit:
                    break
        return list(seen)

    def suggest_match_headers(self, limit: int = 4) -> list[str]:
        """Up to ``limit`` distinct non generic header names (normalised) for ``match``."""
        self._need("table")
        out: list[str] = []
        for name in self._names or []:
            if name and name not in GENERIC_HEADERS and name not in out:
                out.append(name)
        return out[:limit]

    # ------------------------------------------------------------------ helpers

    def _require_kind(self) -> Kind:
        if self._kind is None:
            raise AssistantOrderError("kind")
        return self._kind

    def _need(self, *keys: str) -> None:
        for key in keys:
            if key == "table" and "table" not in self._d:
                raise AssistantOrderError("table")

    def _fragment[T: BaseModel](self, cls: type[T], data: Mapping[str, Any], path: str) -> T:
        try:
            return cls.model_validate(_listify(data))
        except ValidationError as exc:
            err = _to_profile_error(exc)
            raise ProfileError(err.code, _join_path(path, err.path or "")) from None

    def _data_start(self) -> int:
        """0-based index of the first data row, as the table spec says."""
        table = self._d["table"]
        header = table["header"]
        if header == "none":
            return int(table.get("data_offset", 0))
        rows = int(header.get("rows", 1))
        if "row" in header:
            return int(header["row"]) - 1 + rows + int(table.get("data_offset", 0))
        return self._header_row_found(header) + rows + int(table.get("data_offset", 0))

    def _header_row_found(self, header: Mapping[str, Any]) -> int:
        find = header["find"]
        found = _find_header(self._sheet.rows, find["contains_all"], find.get("within_rows", 50))
        if found is None:
            raise ProfileError("E_HEADER_NOT_FOUND", "table.header.find")
        return found

    def _resolve_header_names(self) -> None:
        table = self._d["table"]
        header = table["header"]
        if header == "none":
            self._names = None
            self._header_none = True
            return
        start = int(header["row"]) - 1 if "row" in header else self._header_row_found(header)
        rows = int(header.get("rows", 1))
        if start + rows > len(self._sheet.rows):
            raise ProfileError("E_HEADER_NOT_FOUND", "table.header")
        self._names = _header_names(
            self._sheet.rows[start : start + rows], header.get("fill", "right") == "right"
        )
        self._header_none = False

    def _check_locator(self, ref: ColumnRef, path: str) -> None:
        """The referenced columns exist in the sheet, and exactly once when named."""
        if ref.join is not None:
            for i, part in enumerate(ref.join):
                self._check_locator(part, f"{path}.join[{i}]")
            return
        if ref.const is not None:
            return
        if ref.index is not None:
            if ref.index > max(self._width, 1):
                raise ProfileError("E_COLUMN_NOT_FOUND", path)
            return
        if self._names is None:  # header: none
            raise ProfileError("E_PROFILE_INCONSISTENT", path)
        if ref.header is not None:
            count = self._names.count(normalize_text(ref.header))
            if count == 0 or (ref.occurrence is not None and ref.occurrence > count):
                raise ProfileError("E_COLUMN_NOT_FOUND", path)
            if count > 1 and ref.occurrence is None:
                raise ProfileError("E_COLUMN_AMBIGUOUS", path)
        elif ref.header_starts_with is not None:
            prefix = normalize_text(ref.header_starts_with)
            found = sum(1 for n in self._names if n.startswith(prefix))
            if found == 0:
                raise ProfileError("E_COLUMN_NOT_FOUND", path)
            if found > 1:
                raise ProfileError("E_COLUMN_AMBIGUOUS", path)

    # ------------------------------------------------------------------ steps

    def set_kind(self, kind: Kind) -> None:
        if kind not in ALLOWED_FIELDS:
            raise ProfileError("E_PROFILE_VALUE", "kind")
        self._kind = kind
        self._d["kind"] = kind
        # Fields the new kind does not admit are dropped from the mapping.
        cols = self._d.get("columns", {})
        for field in [f for f in cols if f not in ALLOWED_FIELDS[kind]]:
            del cols[field]

    def set_name(self, name: str) -> None:
        self._fragment(_NameBox, {"name": name}, "")
        self._d["name"] = name

    def set_description(self, description: str | None) -> None:
        if description is None:
            self._d.pop("description", None)
            return
        self._fragment(_DescriptionBox, {"description": description}, "")
        self._d["description"] = description

    def set_file(
        self,
        *,
        encoding: str | None = None,
        delimiter: str | None = None,
        quote: str | None = None,
        sheets: Mapping[str, Any] | None = None,
    ) -> None:
        """File options. ``type`` is the workbook's; ``sheets`` is one of ``{index: n}``,
        ``{name: s}``, ``{name_starts_with: s}`` or ``{all: True}``."""
        data: dict[str, Any] = {"type": self._wb.file_type.value}
        for key, value in (("encoding", encoding), ("delimiter", delimiter), ("quote", quote)):
            if value is not None:
                data[key] = value
        if sheets is not None:
            data["sheets"] = dict(sheets)
        spec = self._fragment(FileSpec, data, "file")
        self._d["file"] = _dump(spec)

    def set_table(
        self,
        *,
        header_row: int | None = None,
        header_find: Sequence[str] | None = None,
        within_rows: int | None = None,
        header_rows: int | None = None,
        fill: str | None = None,
        no_header: bool = False,
        data_offset: int | None = None,
        order: str | None = None,
        end_at: str | None = None,
        end_before: Mapping[str, Any] | None = None,
        skip_footer_rows: int | None = None,
    ) -> None:
        """Where the table is: a header row, a header found by content, or ``no_header``."""
        data: dict[str, Any] = {}
        if no_header:
            if header_row is not None or header_find is not None:
                raise ProfileError("E_PROFILE_INCONSISTENT", "table.header")
            data["header"] = "none"
        else:
            header: dict[str, Any] = {}
            if header_row is not None:
                header["row"] = header_row
            if header_find is not None:
                find: dict[str, Any] = {"contains_all": list(header_find)}
                if within_rows is not None:
                    find["within_rows"] = within_rows
                header["find"] = find
            if header_rows is not None:
                header["rows"] = header_rows
            if fill is not None:
                header["fill"] = fill
            data["header"] = header
        if data_offset is not None:
            data["data_offset"] = data_offset
        if order is not None:
            data["order"] = order
        end: dict[str, Any] = {}
        if end_at is not None:
            end["at"] = end_at
        if end_before is not None:
            end["before"] = dict(end_before)
        if skip_footer_rows is not None:
            end["skip_footer_rows"] = skip_footer_rows
        if end:
            data["end"] = end
        spec = self._fragment(TableSpec, data, "table")
        self._d["table"] = _dump(spec)
        try:
            self._resolve_header_names()
        except ProfileError:
            del self._d["table"]
            raise

    def map_column(self, field: str, **locator: Any) -> None:
        """Map a canonical field. ``locator``: ``header``, ``occurrence``, ``header_starts_with``,
        ``index``, ``const``, ``join`` (+ ``separator``), ``strip_prefix``, ``strip_suffix``,
        ``extract``. Replaces a previous mapping of the same field."""
        self._need("table")
        if field not in ALLOWED_FIELDS[self._require_kind()]:
            raise ProfileError("E_PROFILE_INCONSISTENT", f"columns.{field}")
        path = f"columns.{field}"
        ref = self._fragment(ColumnRef, locator, path)
        self._check_locator(ref, path)
        self._d.setdefault("columns", {})[field] = _dump(ref)

    def unmap_column(self, field: str) -> None:
        self._d.get("columns", {}).pop(field, None)

    def set_formats(self, **formats: Any) -> None:
        """``date`` (list), ``month_names``, ``excel_serial_dates``, ``decimal``, ``thousands``,
        ``negative``, ``strip``, ``empty_values`` (only what the user chose)."""
        spec = self._fragment(FormatsSpec, formats, "formats")
        self._d["formats"] = _dump(spec)

    def set_amount(
        self,
        mode: str,
        *,
        invert: bool = False,
        indicator_column: Mapping[str, Any] | None = None,
        positive: Sequence[str] = (),
        negative: Sequence[str] = (),
    ) -> None:
        if self._require_kind() not in ("transactions", "cash"):
            raise ProfileError("E_PROFILE_INCONSISTENT", "amount")
        if (mode == "indicator") != (indicator_column is not None):
            raise ProfileError("E_PROFILE_INCONSISTENT", "amount.indicator")
        if invert and mode != "signed":
            raise ProfileError("E_PROFILE_INCONSISTENT", "amount.invert")
        data: dict[str, Any] = {"mode": mode}
        if invert:
            data["invert"] = True
        if indicator_column is not None:
            data["indicator"] = {
                "column": dict(indicator_column),
                "positive": list(positive),
                "negative": list(negative),
            }
            self._check_locator(
                self._fragment(ColumnRef, indicator_column, "amount.indicator.column"),
                "amount.indicator.column",
            )
        self._fragment(AmountSpec, data, "amount")
        self._d["amount"] = data

    def set_units(
        self,
        mode: str,
        *,
        invert: bool = False,
        indicator_column: Mapping[str, Any] | None = None,
        positive: Sequence[str] = (),
        negative: Sequence[str] = (),
    ) -> None:
        if self._require_kind() != "transactions":
            raise ProfileError("E_PROFILE_INCONSISTENT", "units")
        data: dict[str, Any] = {"mode": mode}
        if invert:
            data["invert"] = True
        if indicator_column is not None:
            data["indicator"] = {
                "column": dict(indicator_column),
                "positive": list(positive),
                "negative": list(negative),
            }
            self._check_locator(
                self._fragment(ColumnRef, indicator_column, "units.indicator.column"),
                "units.indicator.column",
            )
        self._fragment(UnitsSpec, data, "units")
        self._d["units"] = data

    def add_type_rule(
        self,
        how: Literal["equals", "starts_with", "contains"],
        text: str,
        type: str,
        *,
        source: str | None = None,
    ) -> None:
        """Append a rule (they are evaluated in order; the first that fits wins)."""
        if self._require_kind() not in ("transactions", "cash"):
            raise ProfileError("E_PROFILE_INCONSISTENT", "types")
        rules = self._d.setdefault("types", {}).setdefault("rules", [])
        rule: dict[str, Any] = {how: text, "type": type}
        if source is not None:
            rule["source"] = source
        self._fragment(TypeRule, rule, f"types.rules[{len(rules)}]")
        if len(rules) >= 500:
            raise ProfileError("E_PROFILE_VALUE", "types.rules")
        rules.append(rule)

    def set_types(self, *, source: str | None = None, otherwise: str | None = None) -> None:
        self._require_kind()
        types = self._d.setdefault("types", {})
        if source is not None:
            types["source"] = source
        if otherwise is not None:
            types["otherwise"] = otherwise
        self._fragment(TypesSpec, types, "types")

    def add_ignore_row(self, **condition: Any) -> None:
        """``field`` or ``column`` plus one of equals, starts_with, contains or empty."""
        rows = self._d.setdefault("ignore_rows", [])
        if len(rows) >= 50:
            raise ProfileError("E_PROFILE_VALUE", "ignore_rows")
        self._fragment(RowCondition, condition, f"ignore_rows[{len(rows)}]")
        if "column" in condition:
            self._check_locator(
                self._fragment(ColumnRef, condition["column"], "ignore_rows.column"),
                f"ignore_rows[{len(rows)}].column",
            )
        rows.append(dict(condition))

    def set_dedupe(self, fields: Sequence[str]) -> None:
        if not fields:
            raise ProfileError("E_PROFILE_VALUE", "dedupe")
        if len(set(fields)) != len(fields):
            raise ProfileError("E_PROFILE_INCONSISTENT", "dedupe")
        self._d["dedupe"] = list(fields)

    def set_list_option(
        self, key: Literal["skip_if_empty", "fill_down"], fields: Sequence[str]
    ) -> None:
        if len(set(fields)) != len(fields):
            raise ProfileError("E_PROFILE_INCONSISTENT", key)
        self._d[key] = list(fields)

    def set_transfers(
        self,
        *,
        pair_by: str | None = None,
        max_days: int | None = None,
        amount_tolerance_pct: Decimal | None = None,
    ) -> None:
        data: dict[str, Any] = {}
        if pair_by is not None:
            data["pair_by"] = pair_by
        if max_days is not None:
            data["max_days"] = max_days
        if amount_tolerance_pct is not None:
            data["amount_tolerance_pct"] = amount_tolerance_pct
        self._fragment(TransfersSpec, data, "transfers")
        self._d["transfers"] = data

    def set_options(
        self, kind_options: Literal["positions", "cash", "prices"], **options: Any
    ) -> None:
        """Options of ``positions``, ``cash`` or ``prices`` (validated at :meth:`build`)."""
        self._d[kind_options] = dict(options)

    def set_match(
        self, headers: Sequence[str] = (), cells: Sequence[Mapping[str, Any]] = ()
    ) -> None:
        """Criteria to *propose* the profile. Headers must exist in the detected header."""
        data = {"headers": list(headers), "cells": [dict(c) for c in cells]}
        self._fragment(MatchSpec, data, "match")
        if self._names is not None:
            for i, header in enumerate(headers):
                if normalize_text(header) not in self._names:
                    raise ProfileError("E_COLUMN_NOT_FOUND", f"match.headers[{i}]")
        self._d["match"] = {k: v for k, v in data.items() if v}

    # ------------------------------------------------------------------ result

    def draft(self) -> dict[str, Any]:
        """A copy of the answers so far (the UI shows it; it is not a valid profile yet)."""
        return cast(dict[str, Any], _listify(self._d))

    def build(self) -> BuiltProfile:
        """Validate the whole profile; raises :class:`ProfileError` with the first problem."""
        self._require_kind()
        if "name" not in self._d:
            raise ProfileError("E_PROFILE_VALUE", "name")
        if "file" not in self._d:
            self.set_file()
        profile = ImportProfile.from_mapping(self.draft())
        return BuiltProfile(profile, profile.storable_yaml(), profile.sha256())


class _NameBox(BaseModel):
    name: Text80


class _DescriptionBox(BaseModel):
    description: Text500


def _dump(model: BaseModel) -> Any:
    """Plain data of a validated fragment.

    The canonical YAML is built by the profile model anyway, so the fragment is stored as the
    validated model dumps it (defaults included).
    """
    data = model.model_dump(mode="python", by_alias=True, exclude_none=True)
    return _listify(data)


def _listify(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _listify(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_listify(v) for v in value]
    return value
