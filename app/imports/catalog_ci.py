"""CI checks of the community catalog (SPEC 6.5, IMPORT_PROFILES 17 bis, THREAT_MODEL COM-*).

``scripts/check_community_profiles.py`` is a thin command line over :func:`check_catalog`. Every
finding is ``(ref, code, where)``: ``where`` is a file, a key path or a line/row number, **never**
a value from the files (the PR author sees the value in the diff; the CI log must not repeat it).

Checks per folder ``profiles/community/<country>/<institution>/<profile>/``:

* exactly ``profile.yaml``, one sample (``sample.csv`` | ``sample.html`` | ``sample.txt``),
  ``expected.json`` and ``meta.yaml``: no extra files, directories or symlinks;
* the sample is text (UTF-8, no control characters), <= 64 KiB and <= 50 rows; binary formats use
  ``sample.txt`` (``app.imports.sample_spec``) and the workbook is built in memory;
* ``profile.yaml`` and ``meta.yaml``: strict validation, no YAML comments, current schema;
* no cell of the sample is formula-like (:func:`is_formula_cell`): a reviewer may open it in a
  spreadsheet;
* the strict personal-data detector over the profile, ``meta.yaml`` and the sample; every ISIN of
  the sample is ``QZ`` + valid check digit; no valid IBAN; ``match`` is specific (COM-S1);
* the sample imports with 0 errors and its summary equals ``expected.json``;
* across the catalog: the profile is not proposed for the sample of any other profile (nor any
  other profile for its sample) and profile names are unique.

The sample is read in this process with tight limits: the CI job has no secrets and only
``contents: read`` (COM-E1).
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Final

from app.imports.batch import ParsedBatch, parse_records
from app.imports.catalog import (
    COUNTRY_RE,
    MAX_EXPECTED_BYTES,
    MAX_META_BYTES,
    MAX_PROFILE_BYTES,
    SLUG_RE,
    parse_meta,
)
from app.imports.extract import ExtractStats, TableExtractor, file_options
from app.imports.match import profile_matches
from app.imports.matching import match_is_specific
from app.imports.personal import iban_spans, scan_personal_data, scan_text
from app.imports.profile import CURRENT_SCHEMA, ImportProfile, load_profile_yaml
from app.imports.readers import read_workbook, sniff
from app.imports.sample_spec import SampleSpec, SampleSpecError, parse_sample_spec
from app.imports.types import (
    FileType,
    ImportError_,
    Limits,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    ProfileError,
    Workbook,
)
from app.prices.validate import isin_check_digit_ok

MAX_SAMPLE_BYTES: Final = 64 * 1024
MAX_SAMPLE_ROWS: Final = 50
SAMPLE_NAMES: Final = ("sample.csv", "sample.html", "sample.txt")
REQUIRED_FILES: Final = ("profile.yaml", "meta.yaml", "expected.json")
ROOT_FILES: Final = frozenset({"README.md", ".gitkeep", "index.json"})
MAX_LISTED_ROW_ERRORS: Final = 20
COUNT_KEYS: Final = (
    "rows",
    "ignored",
    "skipped",
    "ignored_by_type",
    "duplicates",
    "warnings",
    "opening",
)
SAMPLE_LIMITS: Final = Limits(
    max_bytes=1 << 20,
    max_rows=500,
    max_columns=100,
    max_cell_chars=1_024,
    max_sheets=50,
    max_zip_entries=100,
    max_uncompressed_bytes=8 << 20,
)

_ISIN_SHAPE: Final = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}[A-Z0-9]{9}[0-9](?![A-Za-z0-9])")
_TR_TAG: Final = re.compile(r"<tr[\s>/]", re.IGNORECASE)
_BAD_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_ALLOWED_CONTROLS: Final = frozenset("\t\n\r")
# A signed figure: the only legitimate reason for a cell to start with "+" or "-" ("-25,50",
# "+1.234,56 EUR", "-€ 3"). No operator, letter run of a function call or reference fits in it.
_SIGNED_NUMBER: Final = re.compile(
    "[+-](?:[€$£] ?)?[.,]?[0-9](?:[0-9.,' \u00a0\u202f]*[0-9.,])?-?(?: ?(?:[€$£%]|[A-Z]{3}))?"
)
_CELL_SEPARATORS: Final = ";,|\t"
_HTML_CELL_EDGES: Final = frozenset({"td", "th", "tr", "table"})
# Tags that start another line inside a cell: a spreadsheet may make a cell of each one.
_HTML_LINE_EDGES: Final = frozenset({"br", "p"})
# All an invented table needs. Anything else in ``sample.html`` is refused.
_HTML_TAGS: Final = _HTML_CELL_EDGES | _HTML_LINE_EDGES | {
    "html", "head", "meta", "body", "thead", "tbody", "tfoot", "b", "i", "span",
}  # fmt: skip
# Every "<" of the file must be a whole tag of one of these shapes: a parser skips in silence what
# a closing tag carries and a tag that never ends.
_HTML_WHOLE_TAG: Final = re.compile(
    r"<(?:!doctype html|/[a-z]+\s*"
    r"""|[a-z]+(?:\s+[a-z]+=(?:"[^"<>]*"|'[^'<>]*'|[^\s"'<>=]+))*\s*/?)>""",
    re.IGNORECASE,
)
_HTML_NUMBERED: Final = re.compile(r"&#(?:[xX][0-9a-fA-F]+|[0-9]+);?")
# Another charset could make a formula of what looks like plain text.
_HTML_ATTRS: Final = {
    ("meta", "charset"): re.compile(r"utf-8", re.IGNORECASE),
    ("td", "colspan"): re.compile(r"[0-9]{1,3}"),
    ("th", "colspan"): re.compile(r"[0-9]{1,3}"),
    ("td", "rowspan"): re.compile(r"[0-9]{1,3}"),
    ("th", "rowspan"): re.compile(r"[0-9]{1,3}"),
}
# Every Unicode space (the last one is U+3000) and both quotes.
_CELL_WRAPPING: Final = "\"'" + "".join(ch for ch in map(chr, range(0x3001)) if ch.isspace())
_YAML_VALUE_START: Final = frozenset(":-,[{?")  # a quote after one of these opens a scalar

BinaryWriter = Callable[[SampleSpec], bytes]


@dataclass(frozen=True, slots=True)
class Finding:
    ref: str
    code: str
    where: str = ""

    def __str__(self) -> str:
        return f"{self.ref}: {self.code}" + (f" ({self.where})" if self.where else "")


@dataclass(frozen=True, slots=True)
class ImportSummary:
    """What a sample produces: counts by state and totals by currency and type."""

    counts: Mapping[str, int]
    totals: Mapping[str, Mapping[str, tuple[int, Decimal]]]

    def to_json(self) -> str:
        """``expected.json`` text for this summary (contributors: ``--print-expected``)."""
        data = {
            "counts": dict(self.counts),
            "totals": {
                cur: {
                    typ: {"count": n, "amount": format(total, "f")}
                    for typ, (n, total) in sorted(by_type.items())
                }
                for cur, by_type in sorted(self.totals.items())
            },
        }
        return json.dumps(data, indent=2, sort_keys=True) + "\n"


@dataclass(slots=True)
class FolderResult:
    ref: str
    findings: list[Finding] = field(default_factory=list)
    profile: ImportProfile | None = None
    sample: bytes | None = None  # the sample as the profile would read it (binary built)
    summary: ImportSummary | None = None

    def add(self, code: str, where: str = "") -> None:
        self.findings.append(Finding(self.ref, code, where))


# --------------------------------------------------------------------------- text helpers


def has_yaml_comment(text: str) -> bool:
    """True if ``text`` has a ``#`` outside a quoted string that starts a comment.

    A ``#`` counts when it is at the start of a line or after whitespace. Quotes open only where
    a YAML scalar can start. Block scalars are not special-cased (a ``#`` inside one is reported:
    conservative; canonical profiles never use them).
    """
    quote = ""
    prev = "\n"
    can_open = True  # a quote here would start a scalar
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 2
                prev = "x"
                continue
            if ch == quote:
                if quote == "'" and text[i + 1 : i + 2] == "'":
                    i += 2
                    continue
                quote = ""
            prev = ch
            i += 1
            continue
        if ch == "#" and prev.isspace():
            return True
        if ch.isspace():
            if ch == "\n":
                can_open = True
        elif ch in "\"'" and can_open:
            quote = ch
            can_open = False
        else:
            can_open = ch in _YAML_VALUE_START
        prev = ch
        i += 1
    return False


def _is_text(data: bytes) -> str | None:
    """The decoded sample if it is plain UTF-8 text (no control or format characters)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if _has_bad_character(text) else text


def _has_bad_character(text: str) -> bool:
    return any(
        ch not in _ALLOWED_CONTROLS and unicodedata.category(ch) in _BAD_CATEGORIES for ch in text
    )


def _read_file(path: Path, limit: int) -> bytes | None:
    try:
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    return data if len(data) <= limit else None


# --------------------------------------------------------------------------- formula cells


def is_formula_cell(cell: str) -> bool:
    """Would a spreadsheet run ``cell``? (CSV/XLSX formula injection, CLAUDE.md.)

    True if it starts with TAB or CR, or with ``=`` or ``@``, or with ``+`` or ``-`` and is not
    a signed figure (a lone ``-``, the usual "no value" mark, is allowed). The same is asked of
    what follows each ``;``, ``,``, ``|``, TAB or line break inside the cell: a spreadsheet with
    another separator or quote splits the cell there. Spaces and quotes around the text do not
    count: a profile whose quote is ``'`` or none writes ``"=1+1"`` as it is, and a spreadsheet
    takes the double quotes for its own. A sample cannot be neutralised with a leading
    apostrophe (it would stop matching its profile), so such a cell is refused instead.
    """
    if cell.startswith(("\t", "\r")):
        return True
    # A spreadsheet splits at one separator, so each is tried by itself: in "a;-1,2*A1" the piece
    # after ";" is a formula, while its own pieces look harmless.
    pieces = [cell]
    for text in (cell, *re.split(r"[\r\n]", cell)):  # a line break may be kept or start a row
        for separator in _CELL_SEPARATORS:
            pieces += text.split(separator)
    return any(_starts_a_formula(piece) for piece in pieces)


def _starts_a_formula(text: str) -> bool:
    text = text.strip(_CELL_WRAPPING)
    first = unicodedata.normalize("NFKC", text[:1])  # full-width signs count as the plain ones
    if first in ("+", "-"):
        return text != "-" and not _SIGNED_NUMBER.fullmatch(text)
    return first in ("=", "@")


def has_loose_quote(cell: str, quote: str | None) -> bool:
    """In a CSV whose quote is not ``"``, a ``"`` that does not simply wrap the cell can make a
    spreadsheet join it with its neighbours into a formula that no cell holds by itself."""
    if (quote or '"') == '"' or '"' not in cell:
        return False
    return len(cell) < 2 or cell[0] != '"' or cell[-1] != '"' or cell.count('"') != 2


class _HtmlText(HTMLParser):
    """Every run of visible text with its line: a spreadsheet may turn any of them into a cell.
    Also the whole text of each table cell and of each of its lines, which tags may split into
    several runs. ``markup`` holds the lines of what a plain table does not need: other tags and
    attributes, comments, declarations and invisible characters written as entities."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.chunks: list[tuple[int, str]] = []
        self.markup: list[int] = []
        self._cell: list[str] = []
        self._piece: list[str] = []  # the current line of the cell
        self._line = 0

    def _refuse(self) -> None:
        self.markup.append(self.getpos()[0])

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _HTML_TAGS or any(
            (tag, name) not in _HTML_ATTRS or not _HTML_ATTRS[tag, name].fullmatch(value or "")
            for name, value in attrs
        ):
            self._refuse()
        self._edge(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag not in _HTML_TAGS:
            self._refuse()
        self._edge(tag)

    def handle_comment(self, data: str) -> None:
        self._refuse()

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower() != "doctype html":
            self._refuse()

    def unknown_decl(self, data: str) -> None:
        self._refuse()

    def handle_pi(self, data: str) -> None:
        self._refuse()

    def _edge(self, tag: str) -> None:
        if tag in _HTML_CELL_EDGES:
            self._end_cell()
        elif tag in _HTML_LINE_EDGES:
            self._end_piece()

    def handle_data(self, data: str) -> None:
        # The text is checked again once the entities are decoded: "&#8203;" is not in the file.
        # U+FFFD is what the parser makes of "&#0;" and of other impossible characters.
        if _has_bad_character(data) or "\ufffd" in data:
            self._refuse()
        if not self._cell:
            self._line = self.getpos()[0]
        self._cell.append(data)
        self._piece.append(data)
        text = data.strip()
        if text:
            self.chunks.append((self.getpos()[0], text))

    def close(self) -> None:
        super().close()
        self._end_cell()

    def _end_piece(self) -> None:
        text = "".join(self._piece).strip()
        if len(self._piece) > 1 and text:
            self.chunks.append((self._line, text))
        self._piece = []

    def _end_cell(self) -> None:
        self._end_piece()
        text = "".join(self._cell).strip()
        if len(self._cell) > 1 and text:
            self.chunks.append((self._line, text))
        self._cell = []


def _sample_cells(text: str, name: str, profile: ImportProfile | None) -> Iterator[tuple[int, str]]:
    """``(line, cell)`` of the text of a sample."""
    if name == "sample.html":
        parser = _HtmlText()
        parser.feed(text)
        parser.close()
        yield from parser.chunks
    elif name == "sample.txt":
        for number, line in enumerate(text.split("\n"), start=1):
            line = line.rstrip("\r")
            if line.startswith("@"):  # a directive; only a sheet name is shown by a spreadsheet
                directive, _, arg = line.partition(" ")
                if directive == "@sheet":
                    yield number, arg.strip()
                continue
            for raw in line.split("|"):
                cell = raw.strip(" ")
                yield number, cell[2:].strip(" ") if cell.startswith("s:") else cell
    else:
        options = None if profile is None else profile.file
        delimiter = (options.delimiter if options else None) or ","
        quote = (options.quote if options else None) or '"'
        reader = csv.reader(
            io.StringIO(text, newline=""),
            delimiter=delimiter,
            quotechar='"' if quote == "none" else quote,
            quoting=csv.QUOTE_NONE if quote == "none" else csv.QUOTE_MINIMAL,
        )
        for row in reader:
            for cell in row:
                yield reader.line_num, cell


def _scan_formulas(text: str, name: str, profile: ImportProfile | None, res: FolderResult) -> None:
    try:
        quote = profile.file.quote if profile is not None and name == "sample.csv" else None
        lines = [
            n
            for n, cell in _sample_cells(text, name, profile)
            if is_formula_cell(cell) or has_loose_quote(cell, quote)
        ]
    except (csv.Error, ValueError, TypeError, AssertionError):  # unreadable: refuse, not skip
        res.add("E_COM_SAMPLE_FORMULA", name)
        return
    for number in dict.fromkeys(lines):
        res.add("E_COM_SAMPLE_FORMULA", f"{name}:{number}")


def _is_control_reference(entity: str) -> bool:
    digits = entity.strip("&#;")
    if len(digits) > 8:
        return True
    code = int(digits[1:], 16) if digits[0] in "xX" else int(digits)
    return code > 0x10FFFF or _has_bad_character(chr(code))


def _scan_markup(text: str, name: str, res: FolderResult) -> None:
    """``sample.html`` is a plain table: nothing hidden and nothing that a browser would run."""
    parser = _HtmlText()
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, TypeError, AssertionError):
        res.add("E_COM_SAMPLE_HTML", name)
        return
    found = set(parser.markup)
    for match in re.finditer("<", text):
        if not _HTML_WHOLE_TAG.match(text, match.start()):
            found.add(text.count("\n", 0, match.start()) + 1)
    for match in _HTML_NUMBERED.finditer(text):  # the parser drops "&#1;" without a trace
        if _is_control_reference(match[0]):
            found.add(text.count("\n", 0, match.start()) + 1)
    for number in sorted(found):
        res.add("E_COM_SAMPLE_HTML", f"{name}:{number}")


# --------------------------------------------------------------------------- one folder


def _folder_files(folder: Path, res: FolderResult) -> str | None:
    """Check the file list. Returns the name of the sample file, if there is exactly one."""
    extras = 0
    present: set[str] = set()
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name)
    except OSError:
        res.add("E_COM_STRUCTURE", "folder unreadable")
        return None
    for entry in entries:
        name = entry.name
        if entry.is_symlink() or not entry.is_file():
            extras += 1
        elif name in REQUIRED_FILES or name in SAMPLE_NAMES:
            present.add(name)
        else:
            extras += 1
    if extras:
        res.add("E_COM_EXTRA_FILE", f"{extras} unexpected entries")
    for name in REQUIRED_FILES:
        if name not in present:
            res.add("E_COM_MISSING_FILE", name)
    samples = [n for n in SAMPLE_NAMES if n in present]
    if not samples:
        res.add("E_COM_MISSING_FILE", "sample")
        return None
    if len(samples) > 1:
        res.add("E_COM_EXTRA_FILE", "more than one sample")
        return None
    return samples[0]


def _load_profile(folder: Path, res: FolderResult) -> ImportProfile | None:
    raw = _read_file(folder / "profile.yaml", MAX_PROFILE_BYTES)
    if raw is None:
        res.add("E_PROFILE_TOO_LARGE", "profile.yaml")
        return None
    text = _is_text(raw)
    if text is None:
        res.add("E_PROFILE_YAML", "profile.yaml")
        return None
    if has_yaml_comment(text):
        res.add("E_COM_YAML_COMMENT", "profile.yaml")
    try:
        data = load_profile_yaml(text)
        if data.get("schema") != CURRENT_SCHEMA:
            res.add("E_COM_SCHEMA", "profile.yaml")
            return None
        profile = ImportProfile.from_yaml(text)
    except ProfileError as exc:
        res.add(exc.code, f"profile.yaml:{exc.path}" if exc.path else "profile.yaml")
        return None
    for hit in scan_personal_data(profile, [], strict=True):
        res.add("E_COM_PERSONAL_DATA", f"profile.yaml:{hit.key_path} ({hit.kind})")
    return profile


def _check_meta(folder: Path, ref: str, res: FolderResult) -> None:
    raw = _read_file(folder / "meta.yaml", MAX_META_BYTES)
    text = _is_text(raw) if raw is not None else None
    if text is None:
        res.add("E_PROFILE_YAML", "meta.yaml")
        return
    if has_yaml_comment(text):
        res.add("E_COM_YAML_COMMENT", "meta.yaml")
    try:
        meta = parse_meta(text)
    except ProfileError as exc:
        res.add(exc.code, f"meta.yaml:{exc.path}" if exc.path else "meta.yaml")
        return
    if meta.country.lower() != ref.split("/", 1)[0]:
        res.add("E_COM_META_COUNTRY", "meta.yaml:country")
    for key in ("institution", "document"):
        for kind in {h.kind for h in scan_text(getattr(meta, key), key, strict=True)}:
            res.add("E_COM_PERSONAL_DATA", f"meta.yaml:{key} ({kind})")


def _mask_isins(line: str, res: FolderResult, where: str) -> str:
    """Check every ISIN-shaped token (``QZ`` + valid check digit) and mask the valid ones."""

    def check(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith("QZ") and isin_check_digit_ok(token):
            return "ISIN"
        res.add("E_COM_SAMPLE_ISIN", where)
        return "ISIN"

    return _ISIN_SHAPE.sub(check, line)


def _scan_sample_text(text: str, name: str, res: FolderResult) -> None:
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{name}:{number}"
        if iban_spans(line):
            res.add("E_COM_SAMPLE_IBAN", where)
        masked = _mask_isins(line, res, where)
        for hit in {h.kind for h in scan_text(masked, "", strict=True)} - {"iban"}:
            res.add("E_COM_PERSONAL_DATA", f"{where} ({hit})")


def _sample_rows(text: str, name: str) -> int:
    if name == "sample.html":
        return len(_TR_TAG.findall(text))
    return len(text.splitlines())


def _sample_bytes(
    profile: ImportProfile, name: str, text: str, writer: BinaryWriter | None, res: FolderResult
) -> bytes | None:
    """The sample as a file: text re-encoded as the profile reads it, or the built binary."""
    ftype = FileType(profile.file.type)
    expected_name = {
        FileType.CSV: "sample.csv",
        FileType.HTML_TABLE: "sample.html",
        FileType.XLS: "sample.txt",
        FileType.XLSX: "sample.txt",
    }[ftype]
    if name != expected_name:
        res.add("E_COM_SAMPLE_TYPE", name)
        return None
    if ftype in (FileType.XLS, FileType.XLSX):
        try:
            spec = parse_sample_spec(text)
        except SampleSpecError as exc:
            res.add(exc.code, f"{name}:{exc.line}")
            return None
        if spec.file_type is not ftype:
            res.add("E_COM_SAMPLE_TYPE", name)
            return None
        if spec.row_count > MAX_SAMPLE_ROWS:
            res.add("E_COM_SAMPLE_ROWS", name)
            return None
        if writer is None:
            res.add("E_COM_NO_WRITER", name)
            return None
        try:
            return writer(spec)
        except (ValueError, OverflowError):
            res.add("E_COM_SAMPLE_SPEC", name)
            return None
    try:
        return text.encode(profile.file.encoding or "utf-8")
    except (UnicodeEncodeError, LookupError):
        res.add("E_COM_SAMPLE_ENCODING", name)
        return None


def read_sample(profile: ImportProfile, data: bytes) -> Workbook:
    """Read sample bytes with the options of ``profile`` (type detected from the content)."""
    detected = sniff(data[:8192], data[-65_536:])
    if detected is not FileType(profile.file.type):
        raise ImportError_("E_FILE_PROFILE_TYPE")
    return read_workbook(data, detected, file_options(profile), SAMPLE_LIMITS)


def summarize(profile: ImportProfile, workbook: Workbook) -> tuple[ImportSummary, ParsedBatch]:
    """Import ``workbook`` with ``profile`` in memory and summarise the result."""
    stats = ExtractStats()
    items = list(TableExtractor().extract(workbook, profile, stats))
    batch = parse_records(items, profile)
    counts = {
        "rows": len(batch.rows),
        "ignored": stats.ignored,
        "skipped": stats.skipped,
        "ignored_by_type": len(batch.ignored),
        "duplicates": len(batch.duplicates),
        "warnings": sum(1 for i in batch.issues if i.severity == "warning"),
        "opening": len(batch.opening),
    }
    sums: dict[str, dict[str, tuple[int, Decimal]]] = {}
    for row in batch.rows:
        if isinstance(row, ParsedMovement | ParsedCashLine):
            currency, kind, amount = row.currency, str(row.type), row.amount
        elif isinstance(row, ParsedPosition):
            currency, kind, amount = row.currency, "position", row.value or Decimal(0)
        elif isinstance(row, ParsedPrice):
            currency, kind, amount = row.currency or "", "price", row.price
        else:  # pragma: no cover - ParsedRow is closed
            continue
        by_type = sums.setdefault(currency or "-", {})
        n, total = by_type.get(kind, (0, Decimal(0)))
        by_type[kind] = (n + 1, total + Decimal(amount))
    return ImportSummary(counts, sums), batch


def _expected_totals(data: Mapping[str, Any]) -> dict[str, dict[str, tuple[int, Decimal]]] | None:
    totals = data.get("totals")
    if not isinstance(totals, dict):
        return None
    out: dict[str, dict[str, tuple[int, Decimal]]] = {}
    for cur, by_type in totals.items():
        if not isinstance(by_type, dict):
            return None
        out[cur] = {}
        for kind, item in by_type.items():
            if (
                not isinstance(item, dict)
                or set(item) != {"count", "amount"}
                or not isinstance(item["count"], int)
                or isinstance(item["count"], bool)
                or not isinstance(item["amount"], str)
            ):
                return None
            try:
                amount = Decimal(item["amount"])
            except InvalidOperation:
                return None
            if not amount.is_finite():
                return None
            out[cur][kind] = (item["count"], amount)
    return out


def compare_expected(raw: bytes, summary: ImportSummary) -> list[str]:
    """Key paths where ``expected.json`` differs from ``summary`` (``["format"]`` if malformed)."""

    def refuse(_: str) -> Any:
        raise ValueError("float")

    try:
        data = json.loads(raw.decode("utf-8"), parse_float=refuse, parse_constant=refuse)
    except (ValueError, RecursionError):
        return ["format"]
    if not isinstance(data, dict) or set(data) != {"counts", "totals"}:
        return ["format"]
    counts = data["counts"]
    if (
        not isinstance(counts, dict)
        or set(counts) != set(COUNT_KEYS)
        or any(not isinstance(v, int) or isinstance(v, bool) for v in counts.values())
    ):
        return ["format"]
    totals = _expected_totals(data)
    if totals is None:
        return ["format"]
    diffs = [f"counts.{k}" for k in COUNT_KEYS if counts[k] != summary.counts[k]]
    for cur in sorted(set(totals) | set(summary.totals)):
        have = summary.totals.get(cur, {})
        want = totals.get(cur, {})
        diffs.extend(
            f"totals.{cur}.{kind}"
            for kind in sorted(set(have) | set(want))
            if have.get(kind) != want.get(kind)
        )
    return diffs


def _import_sample(
    folder: Path, profile: ImportProfile, data: bytes, res: FolderResult
) -> Workbook | None:
    try:
        workbook = read_sample(profile, data)
        summary, batch = summarize(profile, workbook)
    except ImportError_ as exc:
        res.add(exc.code, "sample import" + (f": {exc.detail}" if exc.detail else ""))
        return None
    res.summary = summary
    errors = batch.errors
    for issue in errors[:MAX_LISTED_ROW_ERRORS]:
        ref = issue.ref
        res.add(
            "E_COM_IMPORT_ERRORS",
            f"sheet {ref.sheet} row {ref.row} field {issue.field or '-'}: {issue.code}",
        )
    if len(errors) > MAX_LISTED_ROW_ERRORS:
        res.add("E_COM_IMPORT_ERRORS", f"{len(errors) - MAX_LISTED_ROW_ERRORS} more")
    if errors:
        return workbook
    raw = _read_file(folder / "expected.json", MAX_EXPECTED_BYTES)
    if raw is None:
        res.add("E_COM_EXPECTED_FORMAT", "expected.json")
    else:
        for path in compare_expected(raw, summary):
            res.add(
                "E_COM_EXPECTED_MISMATCH" if path != "format" else "E_COM_EXPECTED_FORMAT", path
            )
    return workbook


def check_folder(folder: Path, ref: str, writer: BinaryWriter | None = None) -> FolderResult:
    """Every per-folder check (the cross checks need the whole catalog: :func:`check_catalog`)."""
    res = FolderResult(ref)
    sample_name = _folder_files(folder, res)
    profile = _load_profile(folder, res) if (folder / "profile.yaml").is_file() else None
    if (folder / "meta.yaml").is_file():
        _check_meta(folder, ref, res)
    if profile is not None:
        res.profile = profile
        if profile.match is None or not match_is_specific(profile):
            res.add("E_COM_MATCH_WEAK", "match")
    if sample_name is None:
        return res
    raw = _read_file(folder / sample_name, MAX_SAMPLE_BYTES)
    if raw is None:
        res.add("E_COM_SAMPLE_SIZE", sample_name)
        return res
    text = _is_text(raw)
    if text is None:
        res.add("E_COM_SAMPLE_BINARY", sample_name)
        return res
    if _sample_rows(text, sample_name) > MAX_SAMPLE_ROWS:
        res.add("E_COM_SAMPLE_ROWS", sample_name)
        return res
    _scan_sample_text(text, sample_name, res)
    if sample_name == "sample.html":
        _scan_markup(text, sample_name, res)
    _scan_formulas(text, sample_name, profile, res)
    if profile is None:
        return res
    data = _sample_bytes(profile, sample_name, text, writer, res)
    if data is None:
        return res
    res.sample = data
    workbook = _import_sample(folder, profile, data, res)
    if (
        workbook is not None
        and profile.match is not None
        and not profile_matches(workbook, profile)
    ):
        res.add("E_COM_MATCH_SELF", "match")
    return res


# --------------------------------------------------------------------------- the catalog


def discover(root: Path) -> tuple[list[tuple[str, Path]], list[Finding]]:
    """Leaf folders ``(ref, path)`` and structure findings of the whole tree."""
    leaves: list[tuple[str, Path]] = []
    findings: list[Finding] = []

    def bad(where: str) -> None:
        findings.append(Finding("(catalog)", "E_COM_STRUCTURE", where))

    def children(parent: Path) -> list[Path]:
        try:
            return sorted(parent.iterdir(), key=lambda p: p.name)
        except OSError:
            bad("unreadable folder")
            return []

    for country in children(root):
        if country.name in ROOT_FILES and country.is_file():
            continue
        if not COUNTRY_RE.fullmatch(country.name) or not country.is_dir() or country.is_symlink():
            bad("root entry")
            continue
        for entity in children(country):
            if not SLUG_RE.fullmatch(entity.name) or not entity.is_dir() or entity.is_symlink():
                bad(f"{country.name}: entry")
                continue
            for leaf in children(entity):
                if not SLUG_RE.fullmatch(leaf.name) or not leaf.is_dir() or leaf.is_symlink():
                    bad(f"{country.name}/{entity.name}: entry")
                    continue
                leaves.append((f"{country.name}/{entity.name}/{leaf.name}", leaf))
    return leaves, findings


def sample_of(folder: Path, profile: ImportProfile, writer: BinaryWriter) -> bytes | None:
    """The sample of ``folder`` as the file its profile reads, or ``None``. No checks."""
    for name in SAMPLE_NAMES:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            continue
        raw = _read_file(path, MAX_SAMPLE_BYTES)
        text = None if raw is None else _is_text(raw)
        if text is None:
            return None
        return _sample_bytes(profile, name, text, writer, FolderResult(""))
    return None


def proposes(profile: ImportProfile, sample: bytes) -> bool:
    """Would ``profile`` be proposed for the file ``sample``?"""
    try:
        return profile_matches(read_sample(profile, sample), profile)
    except ImportError_:
        return False


def _proposes(profile: ImportProfile, other: FolderResult) -> bool:
    """Would ``profile`` be proposed for the sample of ``other``?"""
    return other.sample is not None and proposes(profile, other.sample)


def check_catalog(
    root: Path,
    only: Sequence[Path] | None = None,
    writer: BinaryWriter | None = None,
) -> list[Finding]:
    """All findings for ``root`` (or only for the folders ``only``, still crossed with all)."""
    root = root.resolve()
    leaves, findings = discover(root)
    wanted: set[str] | None = None
    if only is not None:
        wanted = set()
        by_path = {path.resolve(): ref for ref, path in leaves}
        for path in only:
            ref = by_path.get(path.resolve())
            if ref is not None:
                wanted.add(ref)
            elif path.exists():
                findings.append(Finding("(catalog)", "E_COM_STRUCTURE", "not a profile folder"))
    results = {ref: check_folder(path, ref, writer) for ref, path in leaves}
    targets = [r for ref, r in results.items() if wanted is None or ref in wanted]
    for res in targets:
        findings.extend(res.findings)
    # Unique names and cross matches (both directions) between every target and the catalog.
    names: dict[str, str] = {}
    for ref, res in results.items():
        if res.profile is None:
            continue
        first = names.setdefault(res.profile.name, ref)
        if first != ref and (wanted is None or ref in wanted or first in wanted):
            findings.append(Finding(ref, "E_COM_NAME_DUPLICATE", "name"))
    for res in targets:
        for ref, other in results.items():
            if ref == res.ref:
                continue
            if res.profile is not None and _proposes(res.profile, other):
                findings.append(Finding(res.ref, "E_COM_CROSS_MATCH", f"proposed for {ref}"))
            if other.profile is not None and _proposes(other.profile, res):
                findings.append(Finding(res.ref, "E_COM_CROSS_MATCH", f"{ref} proposed for it"))
    return findings


__all__ = [
    "BinaryWriter",
    "Finding",
    "FolderResult",
    "ImportSummary",
    "check_catalog",
    "check_folder",
    "compare_expected",
    "discover",
    "has_loose_quote",
    "has_yaml_comment",
    "is_formula_cell",
    "proposes",
    "read_sample",
    "sample_of",
    "summarize",
]
