"""XLSX reader (SPEC 6 step 2; THREAT_MODEL SUB-D1, SUB-T1, SUB-T2).

The ZIP is inspected before anything is decompressed and every part is then read in a bounded
stream, so the sizes declared in the headers are never trusted. All XML goes through
``defusedxml``. Numbers are taken from the literal text of ``<v>`` and converted straight to
``Decimal``. Formulas are never evaluated: the stored value is used, or the cell stays empty,
and ``W_FORMULA_NOT_EVALUATED`` is reported once.
"""

from __future__ import annotations

import io
import posixpath
import re
import zipfile
import zlib
from collections.abc import Iterator
from datetime import datetime
from typing import IO, Any, ClassVar

import defusedxml.ElementTree as DET
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError

from app.imports.readers._common import (
    W_FORMULA_NOT_EVALUATED,
    check_text,
    limit_error,
    parse_number,
    select_sheets,
    serial_to_value,
    trim_row,
    unsupported,
)
from app.imports.types import (
    CellValue,
    FileOptions,
    FileType,
    Limits,
    Sheet,
    Workbook,
)

Element = Any  # xml.etree is banned by the project; elements come from defusedxml
_CHUNK = 64 * 1024
_REL_NS = "relationships"
_BUILTIN_DATE_IDS = frozenset({*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)})
_CELL_REF = re.compile(r"([A-Za-z]{1,3})(\d{1,9})")
_QUOTED = re.compile(r'"[^"]*"|\\.|\[[^\]]*\]|_.|\*.')
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?Z?")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


class _Budget:
    """Tracks the decompressed bytes of the whole archive while parts are read."""

    def __init__(self, limits: Limits) -> None:
        self.left = limits.max_uncompressed_bytes
        self.limits = limits

    def consume(self, n: int) -> None:
        self.left -= n
        if self.left < 0:
            raise limit_error("uncompressed")


class _BoundedStream:
    """Read-only stream over a ZIP member that enforces the declared size and the budget."""

    def __init__(self, raw: IO[bytes], info: zipfile.ZipInfo, budget: _Budget) -> None:
        self._raw = raw
        self._budget = budget
        self._read = 0
        self._cap = info.file_size
        self._ratio_cap = max(info.compress_size, 1) * budget.limits.max_compression_ratio

    def read(self, size: int = -1) -> bytes:
        want = _CHUNK if size is None or size < 0 else min(size, _CHUNK)
        try:
            chunk = self._raw.read(want)
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError):
            raise unsupported("zip") from None
        self._read += len(chunk)
        if self._read > self._cap or self._read > self._ratio_cap:
            raise limit_error("zip_ratio")
        self._budget.consume(len(chunk))
        return chunk


class _Archive:
    def __init__(self, data: bytes, limits: Limits) -> None:
        self.limits = limits
        try:
            self.zf = zipfile.ZipFile(io.BytesIO(data))
            infos = self.zf.infolist()
        except (
            zipfile.BadZipFile,
            OSError,
            EOFError,
            NotImplementedError,
            ValueError,
            OverflowError,
        ):
            raise unsupported("zip") from None
        if len(infos) > limits.max_zip_entries:
            raise limit_error("zip_entries")
        self.infos: dict[str, zipfile.ZipInfo] = {}
        total = 0
        for info in infos:
            name = info.filename
            parts = name.replace("\\", "/").split("/")
            if (
                name.startswith(("/", "\\"))
                or ".." in parts
                or "\x00" in name
                or re.match(r"[A-Za-z]:", name)
            ):
                raise unsupported("zip_name")
            if info.flag_bits & 0x1:
                raise unsupported("zip_encrypted")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise unsupported("zip_method")
            if name in self.infos:
                raise unsupported("zip_duplicate")
            if info.file_size > limits.max_uncompressed_bytes:
                raise limit_error("uncompressed")
            if info.file_size > max(info.compress_size, 1) * limits.max_compression_ratio:
                raise limit_error("zip_ratio")
            total += info.file_size
            if total > limits.max_uncompressed_bytes:
                raise limit_error("uncompressed")
            self.infos[name] = info
        self.budget = _Budget(limits)

    def has(self, name: str) -> bool:
        return name in self.infos

    def stream(self, name: str) -> _BoundedStream:
        info = self.infos.get(name)
        if info is None:
            raise unsupported("zip_part")
        try:
            raw = self.zf.open(info)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
            raise unsupported("zip") from None
        return _BoundedStream(raw, info, self.budget)

    def root(self, name: str) -> Element:
        try:
            root: Element = DET.parse(self.stream(name), forbid_dtd=True).getroot()
            return root
        except (ParseError, DefusedXmlException, ValueError, OverflowError, RecursionError):
            raise unsupported("xml") from None

    def events(self, name: str) -> Iterator[tuple[str, Element]]:
        try:
            yield from DET.iterparse(self.stream(name), events=("start", "end"), forbid_dtd=True)
        except (ParseError, DefusedXmlException, ValueError, OverflowError, RecursionError):
            raise unsupported("xml") from None


def _workbook_sheets(archive: _Archive) -> tuple[list[tuple[str, str]], bool]:
    """Return ``[(sheet name, part path)]`` and the date1904 flag."""
    root = archive.root("xl/workbook.xml")
    date1904 = False
    refs: list[tuple[str, str]] = []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "workbookPr":
            date1904 = el.get("date1904", "0").lower() in ("1", "true")
        elif tag == "sheet":
            rid = next(
                (v for k, v in el.attrib.items() if _local(k) == "id" and _REL_NS in k), None
            )
            if rid is None:
                raise unsupported("sheet_rel")
            refs.append((el.get("name") or "", rid))
    if not archive.has("xl/_rels/workbook.xml.rels"):
        raise unsupported("rels")
    targets: dict[str, str] = {}
    for el in archive.root("xl/_rels/workbook.xml.rels").iter():
        if _local(el.tag) == "Relationship" and el.get("TargetMode") != "External":
            rid, target = el.get("Id"), el.get("Target")
            if rid and target:
                targets[rid] = target
    sheets: list[tuple[str, str]] = []
    for name, rid in refs:
        target = targets.get(rid)
        if target is None:
            raise unsupported("sheet_target")
        path = posixpath.normpath(
            target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
        )
        if path.startswith("..") or not archive.has(path):
            raise unsupported("sheet_target")
        sheets.append((name, path))
    return sheets, date1904


def _shared_strings(archive: _Archive, limits: Limits) -> list[str]:
    if not archive.has("xl/sharedStrings.xml"):
        return []
    out: list[str] = []
    stack: list[str] = []
    parts: list[str] = []
    for event, el in archive.events("xl/sharedStrings.xml"):
        tag = _local(el.tag)
        if event == "start":
            stack.append(tag)
            continue
        stack.pop()
        if tag == "t" and "rPh" not in stack:
            parts.append(el.text or "")
        elif tag == "si":
            if len(out) >= limits.max_xml_elements:
                raise limit_error("shared_strings")
            out.append(check_text("".join(parts), limits))
            parts = []
        if tag in ("t", "si"):
            el.clear()
    return out


def _is_date_format(code: str) -> bool:
    cleaned = _QUOTED.sub("", code).lower()
    cleaned = cleaned.split(";")[0]
    return any(ch in cleaned for ch in "ymdhs")


def _date_styles(archive: _Archive) -> set[int]:
    """Indexes of ``cellXfs`` whose number format is a date/time format."""
    if not archive.has("xl/styles.xml"):
        return set()
    root = archive.root("xl/styles.xml")
    custom: dict[int, str] = {}
    xfs: list[int] = []
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "numFmt":
            try:
                custom[int(el.get("numFmtId", ""))] = el.get("formatCode", "")
            except ValueError:
                continue
    for el in root:
        if _local(el.tag) == "cellXfs":
            for xf in el:
                if _local(xf.tag) == "xf":
                    try:
                        xfs.append(int(xf.get("numFmtId", "0")))
                    except ValueError:
                        xfs.append(0)
    result = set()
    for i, fmt_id in enumerate(xfs):
        if fmt_id in custom:
            if _is_date_format(custom[fmt_id]):
                result.add(i)
        elif fmt_id in _BUILTIN_DATE_IDS:
            result.add(i)
    return result


def _parse_ref(ref: str) -> tuple[int, int] | None:
    m = _CELL_REF.fullmatch(ref.strip())
    if not m:
        return None
    row = int(m.group(2)) - 1
    return (row, _col_index(m.group(1))) if row >= 0 else None


class _SheetParser:
    def __init__(
        self,
        archive: _Archive,
        shared: list[str],
        date_styles: set[int],
        date1904: bool,
        limits: Limits,
    ) -> None:
        self.archive = archive
        self.shared = shared
        self.date_styles = date_styles
        self.date1904 = date1904
        self.limits = limits
        self.formula_seen = False

    def parse(self, part: str, name: str) -> Sheet:
        limits = self.limits
        rows: dict[int, list[CellValue]] = {}
        merged: list[tuple[int, int, int, int]] = []
        stack: list[str] = []
        row_idx = -1
        col_idx = -1
        cell_type = ""
        cell_style = 0
        v_text: str | None = None
        inline: list[str] = []
        has_formula = False
        for event, el in self.archive.events(part):
            tag = _local(el.tag)
            if event == "start":
                stack.append(tag)
                if tag == "row":
                    r = el.get("r")
                    row_idx = (
                        int(r) - 1
                        if r and r.isascii() and r.isdigit() and len(r) <= 9 and int(r) > 0
                        else row_idx + 1
                    )
                    col_idx = -1
                elif tag == "c":
                    ref = _parse_ref(el.get("r", "")) if el.get("r") else None
                    col_idx = ref[1] if ref else col_idx + 1
                    if ref and ref[0] != row_idx:
                        row_idx = ref[0]
                    cell_type = el.get("t", "n")
                    try:
                        cell_style = int(el.get("s", "0"))
                    except ValueError:
                        cell_style = 0
                    v_text = None
                    inline = []
                    has_formula = False
                continue
            stack.pop()
            if tag == "v":
                v_text = el.text or ""
            elif tag == "f":
                has_formula = True
            elif tag == "t" and "is" in stack and "rPh" not in stack:
                inline.append(el.text or "")
            elif tag == "c":
                value = self._cell_value(cell_type, cell_style, v_text, inline, has_formula)
                if value is not None:
                    if col_idx >= limits.max_columns:
                        raise limit_error("columns")
                    if row_idx >= limits.max_rows:
                        raise limit_error("rows")
                    row = rows.setdefault(row_idx, [])
                    if len(row) <= col_idx:
                        row.extend([None] * (col_idx + 1 - len(row)))
                    row[col_idx] = value
                el.clear()
            elif tag == "row":
                el.clear()
            elif tag == "mergeCell":
                if len(merged) >= limits.max_rows:
                    raise limit_error("merged")
                ref = el.get("ref", "")
                a, _, b = ref.partition(":")
                first, last = _parse_ref(a), _parse_ref(b or a)
                if first and last:
                    merged.append(
                        (
                            first[0],
                            first[1],
                            min(last[0], limits.max_rows - 1),
                            min(last[1], limits.max_columns - 1),
                        )
                    )
        height = max(rows) + 1 if rows else 0
        table = tuple(trim_row(rows[i]) if i in rows else () for i in range(height))
        return Sheet(name, table, tuple(merged))

    def _cell_value(
        self, cell_type: str, style: int, v_text: str | None, inline: list[str], has_formula: bool
    ) -> CellValue:
        if has_formula:
            self.formula_seen = True
            if v_text is None:
                return None
        limits = self.limits
        if cell_type == "inlineStr":
            return check_text("".join(inline), limits) or None
        if v_text is None:
            return None
        if cell_type == "s":
            try:
                return self.shared[int(v_text)] or None
            except (ValueError, IndexError):
                raise unsupported("shared_string_index") from None
        if cell_type in ("str", "e"):
            if cell_type == "e":
                return None
            return check_text(v_text, limits) or None
        if cell_type == "b":
            return v_text.strip() in ("1", "true")
        if cell_type == "d":
            return self._iso(v_text)
        number = parse_number(v_text, limits)
        if isinstance(number, str):
            return number or None
        if style in self.date_styles:
            return serial_to_value(number, date1904=self.date1904)
        return number

    def _iso(self, text: str) -> CellValue:
        text = check_text(text.strip(), self.limits)
        if _ISO_DATE.fullmatch(text):
            try:
                moment = datetime.fromisoformat(text.rstrip("Z"))
            except ValueError:
                return text
            return moment if len(text) > 10 else moment.date()
        return text or None


class XlsxReader:
    file_type: ClassVar[FileType] = FileType.XLSX

    def read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook:
        archive = _Archive(data, limits)
        if not archive.has("[Content_Types].xml") or not archive.has("xl/workbook.xml"):
            raise unsupported("xlsx_structure")
        sheets, date1904 = _workbook_sheets(archive)
        chosen = select_sheets([n for n, _ in sheets], options.sheets, limits)
        shared = _shared_strings(archive, limits)
        parser = _SheetParser(archive, shared, _date_styles(archive), date1904, limits)
        out = [parser.parse(sheets[i][1], sheets[i][0]) for i in chosen]
        warnings = (W_FORMULA_NOT_EVALUATED,) if parser.formula_seen else ()
        return Workbook(FileType.XLSX, tuple(out), warnings)
