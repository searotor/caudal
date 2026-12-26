""" "Prepare for the community": a catalog folder built from a profile alone (SPEC 6.5).

The four files of ``profiles/community/<country>/<institution>/<profile>/``: ``profile.yaml``
(canonical), ``meta.yaml``, an **invented** sample that fits the profile and ``expected.json``.
Nothing is read from an imported file or from a stored movement: every value of the sample comes
from the fixed vocabulary below or from the profile itself (its header names and rule texts), and
the profile goes through the strict personal-data detector. The folder is checked with the same
:func:`~app.imports.catalog_ci.check_folder` as the catalog CI and is handed out only if it passes.

A structure that cannot be built reliably, or whose sample would hold a formula-like cell
(:func:`~app.imports.catalog_ci.is_formula_cell`), is refused (:class:`ManualSample`): the sample of
that profile has to be written by hand. Nothing here is sent anywhere or logged.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import tempfile
import unicodedata
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Final

from app.imports import binfmt
from app.imports.catalog_ci import MAX_SAMPLE_ROWS, check_folder, is_formula_cell, leaves_quote_open
from app.imports.cells import cell_text
from app.imports.extract import AMOUNT_INDICATOR, UNITS_INDICATOR, make_getter
from app.imports.personal import scan_personal_data, scan_text
from app.imports.profile import ColumnRef, ImportProfile, TypeRule
from app.imports.sample_spec import MAX_CELLS_PER_ROW, SampleSpec
from app.imports.textnorm import fold_accents, normalize_text
from app.imports.types import FileType, ImportError_
from app.imports.values import MONTH_NAMES
from app.prices.validate import isin_check_digit_ok

MIN_ROWS: Final = 5
MAX_ROWS: Final = 10
MAX_RULE_ROWS: Final = 8
MAX_HEADER_ROW: Final = 30
FOLDER_FILES: Final = ("profile.yaml", "meta.yaml", "expected.json")

_FIRST_DAY: Final = date(2025, 1, 7)
_OPENING: Final = Decimal("5000.00")
_AMOUNTS: Final = tuple(
    Decimal(a) for a in ("150.00", "42.50", "1250.00", "18.90", "75.00", "205.40", "12.35", "99.99")
)
_UNITS: Final = (Decimal(10), Decimal(4), Decimal(25), Decimal(8))
_PRICES: Final = (Decimal("12.50"), Decimal("20.00"), Decimal("31.25"), Decimal("16.40"))
_NEUTRAL: Final = ("DEMO OPERATION", "INVENTED ENTRY", "EXAMPLE LINE", "SAMPLE ITEM")
_IDENTIFIERS: Final = ("isin", "ticker", "other_code", "name")
_UNIT_TYPES: Final = frozenset({"buy", "sell", "transfer_in", "transfer_out"})
_OUT_TYPES: Final = frozenset({"withdrawal", "buy", "fee", "tax", "transfer_out"})
_UNITS_DOWN: Final = frozenset({"sell", "transfer_out", "fee", "tax"})
# When two fields read the same column, the first one in this order writes it.
_PRIORITY: Final = (
    "date", "value_date", "as_of", "price_date", "amount", "debit", "credit", "balance", "units",
    "price", "value", "cost", "fee", "tax", "amount_base", AMOUNT_INDICATOR, UNITS_INDICATOR,
    "type", "isin", "ticker", "other_code", "name", "currency", "price_currency", "account_ref",
    "external_id", "transfer_ref", "description", "counterparty",
)  # fmt: skip


class ManualSample(Exception):
    """The sample of this profile has to be written by hand. ``reasons`` are stable keys."""

    def __init__(self, *reasons: str) -> None:
        super().__init__("E_COMMUNITY_MANUAL")
        self.reasons = reasons


class CheckFailed(Exception):
    """The generated folder does not pass the catalog checks. ``problems``: ``(code, where)``."""

    def __init__(self, problems: Sequence[tuple[str, str]]) -> None:
        super().__init__("E_COMMUNITY_CHECKS")
        self.problems = tuple(dict.fromkeys(problems))


@dataclass(frozen=True, slots=True)
class Submission:
    """What the person types for ``meta.yaml``."""

    institution: str
    country: str
    document: str
    tested_with: str  # "YYYY-MM"


@dataclass(frozen=True, slots=True)
class Prepared:
    ref: str
    files: Mapping[str, bytes]

    def zip_name(self) -> str:
        return f"caudal-profile-{self.ref.replace('/', '-')}"[:76] + ".zip"

    def zip_bytes(self) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in self.files.items():
                archive.writestr(zipfile.ZipInfo(name, date_time=binfmt.FIXED_ZIP_TIME), data)
        return out.getvalue()


def build_binary(spec: SampleSpec) -> bytes:
    """The XLS or XLSX file described by a ``sample.txt``, built in memory."""
    if spec.file_type is FileType.XLS:
        sheet = spec.sheets[0]
        return binfmt.xls_bytes(sheet.rows, sheet_name=sheet.name)
    parts = [(s.name, binfmt.xlsx_sheet_xml(s.rows, s.merges)) for s in spec.sheets]
    return binfmt.xlsx_package(parts)


# --------------------------------------------------------------------------- what is refused


def manual_reasons(profile: ImportProfile) -> list[str]:
    """Structures that are never built automatically (stable keys; empty: supported)."""
    table = profile.table
    header = table.header
    metadata = profile.metadata.present().values() if profile.metadata is not None else []
    checks = (
        ("blocks", table.blocks is not None),
        ("sections", profile.sections is not None),
        ("metadata", any(r.cell is not None or r.label is not None for r in metadata)),
        ("match_cells", profile.match is not None and bool(profile.match.cells)),
        ("end_before", table.end.before is not None),
        ("footer", table.end.skip_footer_rows > 0),
        ("ignore_rows", bool(profile.ignore_rows)),
        ("sheets_all", profile.file.sheets.all is True),
        ("header_rows", not isinstance(header, str) and header.rows > 1),
        ("cash_rows", profile.positions is not None and profile.positions.cash_rows is not None),
        ("layout", not isinstance(header, str) and (header.row or 1) > MAX_HEADER_ROW),
        (
            "sheet",
            profile.file.type == "xls" and (profile.file.sheets.index or 1) > 1,
        ),
    )
    return [key for key, found in checks if found]


# --------------------------------------------------------------------------- columns


def _locators(profile: ImportProfile) -> dict[str, ColumnRef]:
    refs = dict(profile.mapped_columns())
    if profile.amount is not None and profile.amount.indicator is not None:
        refs[AMOUNT_INDICATOR] = profile.amount.indicator.column
    if profile.units is not None and profile.units.indicator is not None:
        refs[UNITS_INDICATOR] = profile.units.indicator.column
    return refs


def _parts(ref: ColumnRef) -> Sequence[ColumnRef]:
    if ref.const is not None:
        return ()
    return ref.join if ref.join is not None else (ref,)


class _Layout:
    """Where each locator lands and the header row that makes them all resolve."""

    def __init__(self, profile: ImportProfile) -> None:
        refs = [p for ref in _locators(profile).values() for p in _parts(ref)]
        fixed = {r.index - 1 for r in refs if r.index is not None}
        texts: dict[int, str] = {}
        self._named: dict[str, list[int]] = {}
        self._prefixed: dict[str, int] = {}

        def free() -> int:
            pos = 0
            while pos in fixed or pos in texts:
                pos += 1
            return pos

        wanted: dict[str, tuple[str, int]] = {}
        for ref in refs:
            if ref.header is not None:
                key = normalize_text(ref.header)
                _, count = wanted.get(key, (ref.header, 0))
                wanted[key] = (ref.header, max(count, ref.occurrence or 1))
        for key, (text, count) in wanted.items():
            for _ in range(count):
                pos = free()
                texts[pos] = text
                self._named.setdefault(key, []).append(pos)

        required: list[str] = []
        header = profile.table.header
        if not isinstance(header, str):
            required += profile.match.headers if profile.match is not None else ()
            required += header.find.contains_all if header.find is not None else ()
        for ref in refs:
            if ref.header_starts_with is None:
                continue
            prefix = normalize_text(ref.header_starts_with)
            if prefix in self._prefixed:
                continue
            pos = free()
            texts[pos] = next(
                (t for t in required if normalize_text(t).startswith(prefix)),
                ref.header_starts_with,
            )
            self._prefixed[prefix] = pos
        present = {normalize_text(t) for t in texts.values()}
        for text in required:
            if normalize_text(text) in present:
                continue
            present.add(normalize_text(text))
            # a column located by number can carry any name
            spare = next((p for p in sorted(fixed) if p not in texts), None)
            texts[free() if spare is None else spare] = text
        self.width = max([*fixed, *texts], default=0) + 1
        if self.width > MAX_CELLS_PER_ROW:
            raise ManualSample("layout")
        self.headers = [texts.get(i, f"Col {i + 1}") for i in range(self.width)]

    def position(self, ref: ColumnRef) -> int:
        if ref.index is not None:
            return ref.index - 1
        if ref.header_starts_with is not None:
            return self._prefixed[normalize_text(ref.header_starts_with)]
        return self._named[normalize_text(ref.header or "")][(ref.occurrence or 1) - 1]


# --------------------------------------------------------------------------- formatting


def _isin(body: str) -> str:
    """An invented ISIN: ``QZ`` (never assigned to a country) with a valid check digit."""
    return next(c for c in (f"QZ{body}{d}" for d in "0123456789") if isin_check_digit_ok(c))


_FUNDS: Final = (
    (_isin("DEMOFUNDA"), "DEMO FUND ALPHA", "QZDA", "DEMO-A"),
    (_isin("DEMOFUNDB"), "DEMO FUND BETA", "QZDB", "DEMO-B"),
)


def _date_text(day: date, fmt: str, months: str) -> str:
    names = MONTH_NAMES[months]
    values = {
        "d": f"{day.day:02d}",
        "m": f"{day.month:02d}",
        "Y": f"{day.year:04d}",
        "y": f"{day.year % 100:02d}",
        "b": names["b"][day.month - 1].title(),
        "B": names["B"][day.month - 1].title(),
        "H": "00",
        "M": "00",
        "S": "00",
    }
    return re.sub(r"%([dmYybBHMS])", lambda m: values[m.group(1)], fmt)


class _Formats:
    def __init__(self, profile: ImportProfile) -> None:
        spec = profile.formats
        self.spec = spec
        # a date and a time side by side look like a phone number to the strict detector
        clean = (
            f
            for f in spec.date
            if not scan_text(_date_text(_FIRST_DAY, f, spec.month_names), "", strict=True)
        )
        self.date_format = next(clean, spec.date[0])

    def day(self, day: date) -> str:
        return _date_text(day, self.date_format, self.spec.month_names)

    def number(self, value: Decimal, places: int = 2) -> str:
        spec = self.spec
        whole, _, fraction = f"{abs(value):.{places}f}".partition(".")
        if spec.thousands != "none":
            whole = f"{int(whole):,}".replace(",", spec.thousands)
        text = whole + (spec.decimal + fraction if fraction else "")
        if value >= 0:
            return text
        if "leading_minus" in spec.negative:
            return f"-{text}"
        if "trailing_minus" in spec.negative:
            return f"{text}-"
        return f"({text})"


# --------------------------------------------------------------------------- rows


@dataclass(frozen=True, slots=True)
class _Want:
    target: str  # a movement type, "ignore" or "by_sign"
    rule: int | None = None  # index in ``types.rules``; None: no rule may match


def _wants(profile: ImportProfile) -> list[_Want]:
    """The rows to try, the most telling first."""
    if profile.kind not in ("transactions", "cash"):
        return []
    types = profile.types
    if types is None:
        return [_Want("by_sign")] * 6
    first: list[_Want] = []
    more: list[_Want] = []
    seen: set[str] = set()
    for i, rule in enumerate(types.rules):
        (more if rule.type in seen else first).append(_Want(rule.type, i))
        seen.add(rule.type)
    other = [] if types.otherwise == "error" else [_Want(types.otherwise)] * 2
    return (first + more)[: MAX_RULE_ROWS - len(other)] + other


def _rule_text(rule: TypeRule) -> tuple[str, str]:
    for op in ("equals", "starts_with", "contains"):
        value: str | None = getattr(rule, op)
        if value is not None:
            return op, value
    raise AssertionError("validated by the profile")  # pragma: no cover


def _rule_matches(rule: TypeRule, text: str) -> bool:
    op, value = _rule_text(rule)
    wanted = normalize_text(value)
    if op == "equals":
        return text == wanted
    return text.startswith(wanted) if op == "starts_with" else wanted in text


class _Builder:
    def __init__(self, profile: ImportProfile) -> None:
        self.p = profile
        self.layout = _Layout(profile)
        self.fmt = _Formats(profile)
        self.refs = _locators(profile)
        self.available = profile.available_fields()
        self.rows: list[list[str]] = []
        self.balance = _OPENING
        headers = [normalize_text(h) for h in self.layout.headers]
        names = None if isinstance(profile.table.header, str) else headers
        try:
            self.getters = {f: make_getter(ref, names, 1, f) for f, ref in self.refs.items()}
        except ImportError_:  # e.g. a prefix that two columns of the header start with
            raise ManualSample("layout") from None

    def cells(self, values: Mapping[str, str]) -> list[str]:
        row = [""] * self.layout.width
        for name in _PRIORITY:
            ref = self.refs.get(name)
            text = values.get(name, "")
            if ref is None or not text:
                continue
            # a joined text goes whole in its first column, so that it reads back as written
            for part in _parts(ref)[:1]:
                pos = self.layout.position(part)
                row[pos] = row[pos] or text
        return row

    def read(self, row: Sequence[str], name: str) -> str:
        getter = self.getters.get(name)
        cells: list[str | None] = [c or None for c in row]
        return normalize_text(cell_text(getter(cells))) if getter is not None else ""

    def _classified(self, row: Sequence[str], want: _Want) -> bool:
        types = self.p.types
        if types is None:
            return True
        hits = []
        for i, rule in enumerate(types.rules):
            text = self.read(row, rule.source or types.source)
            if text and _rule_matches(rule, text):
                hits.append(i)
        if want.rule is None:
            return not hits
        # a "contains" text must fall into its rule and into no other
        if types.rules[want.rule].contains is not None:
            return hits == [want.rule]
        return bool(hits) and hits[0] == want.rule

    def classify(self, values: dict[str, str], want: _Want) -> list[str] | None:
        """The row for ``values`` with type and description texts that fall where ``want`` says."""
        types = self.p.types
        if types is None:
            return self.cells(values)
        rule = None if want.rule is None else types.rules[want.rule]
        source = types.source if rule is None else rule.source or types.source
        if rule is None:
            candidates = list(_NEUTRAL)
        else:
            _, text = _rule_text(rule)
            candidates = [text, f"{text} DEMO", f"DEMO {text}", f"{text} X"]
        other = "description" if source == "type" else "type"
        for neutral in (values.get(other, ""), *_NEUTRAL):
            for candidate in candidates:
                row = self.cells({**values, other: neutral, source: candidate})
                if self._classified(row, want):
                    return row
        return None

    # -- the values of one row

    def movement(self, want: _Want, n: int) -> list[str] | None:
        p = self.p
        kind = want.target
        refund = kind in ("fee_refund", "tax_refund")
        kind = {"fee_refund": "fee", "tax_refund": "tax"}.get(kind, kind)
        mode = p.amount_mode
        if kind == "by_sign":
            sign = 1 if n % 2 == 0 else -1
        elif kind == "adjustment" and (mode == "by_type" or "description" not in self.refs):
            return None
        else:
            sign = -1 if kind in _OUT_TYPES and not refund else 1
        if kind == "ignore":
            sign = -1
        has_instrument = bool(self.available & set(_IDENTIFIERS))
        securities = (
            p.kind == "transactions"
            and kind in ("transfer_in", "transfer_out")
            and has_instrument
            and "units" in self.refs
        )
        if kind in ("buy", "sell", "dividend") and not has_instrument:
            return None
        if kind in ("buy", "sell") and "units" not in self.refs:
            return None
        units = _UNITS[n % len(_UNITS)] if kind in ("buy", "sell") or securities else None
        price = _PRICES[n % len(_PRICES)]
        amount = units * price if units is not None else _AMOUNTS[n % len(_AMOUNTS)]
        values = self._common(n)
        if kind in ("buy", "sell", "dividend", "ignore") or securities:
            values.update(self._instrument(n))
        if units is not None:
            values["price"] = self.fmt.number(price)
            down = -1 if kind in _UNITS_DOWN else 1
            values["units"] = self.fmt.number(self._signed_units(units, down), 0)
            if p.units is not None and p.units.indicator is not None:
                marks = p.units.indicator
                values[UNITS_INDICATOR] = (marks.positive if down > 0 else marks.negative)[0]
        signed = amount * sign
        if mode == "debit_credit":
            values["credit" if sign > 0 else "debit"] = self.fmt.number(amount)
        elif mode == "indicator" and p.amount is not None and p.amount.indicator is not None:
            marks = p.amount.indicator
            values["amount"] = self.fmt.number(amount)
            values[AMOUNT_INDICATOR] = (marks.positive if sign > 0 else marks.negative)[0]
        elif mode == "signed":
            invert = p.amount is not None and p.amount.invert
            values["amount"] = self.fmt.number(-signed if invert else signed)
        else:
            values["amount"] = self.fmt.number(amount)
        if "amount_base" in self.refs:
            values["amount_base"] = self.fmt.number(amount)
        if "balance" in self.refs:
            values["balance"] = self.fmt.number(self.balance + signed)
        row = self.classify(values, want)
        if row is not None:
            self.balance += signed
        return row

    def _signed_units(self, units: Decimal, down: int) -> Decimal:
        if self.p.units_mode != "signed":
            return units
        return units * down * (-1 if self.p.units is not None and self.p.units.invert else 1)

    def _common(self, n: int) -> dict[str, str]:
        day = _FIRST_DAY + timedelta(days=6 * n)
        return {
            "date": self.fmt.day(day),
            "value_date": self.fmt.day(day + timedelta(days=1)),
            "currency": "EUR",
            "price_currency": "EUR",
            "account_ref": "DEMO ACCOUNT",
            "external_id": f"DEMO-{n + 1:03d}",
            "transfer_ref": f"DEMO-T{n + 1:02d}",
            "description": f"DEMO PAYMENT {'ABCDEFGHIJ'[n % 10]}",
            "counterparty": "DEMO SHOP",
            "type": _NEUTRAL[0],
        }

    def _instrument(self, n: int) -> dict[str, str]:
        isin, name, ticker, code = _FUNDS[n % len(_FUNDS)]
        ref = self.refs.get("isin")
        if ref is not None and ref.extract == "isin":
            isin = f"{name} {isin}"
        return {"isin": isin, "name": name, "ticker": ticker, "other_code": code}

    def position(self, n: int) -> list[str]:
        day = date(2025, 6, 30)
        units, price = _UNITS[n % len(_UNITS)], _PRICES[n % len(_PRICES)]
        _, name, ticker, code = _FUNDS[n % len(_FUNDS)]
        values = self._common(n)
        values.update(self._instrument(n))
        values.update(
            {
                "name": f"{name} {'ABCDEFGHIJ'[n]}",
                "isin": values["isin"] if n < len(_FUNDS) else _isin(f"DEMOFUND{'CDEFG'[n % 5]}"),
                "ticker": f"{ticker}{'ABCDEFGHIJ'[n]}",
                "other_code": f"{code}{n}",
                "as_of": self.fmt.day(day),
                "price_date": self.fmt.day(day),
                "units": self.fmt.number(units),
                "price": self.fmt.number(price),
                "value": self.fmt.number(units * price),
                "cost": self.fmt.number(units * price - 5),
            }
        )
        return self.cells(values)

    def price(self, n: int) -> list[str]:
        values = self._common(n)
        values.update(self._instrument(0))
        values["price"] = self.fmt.number(_PRICES[0] + Decimal(n) / 10)
        return self.cells(values)

    def build(self) -> list[list[str]]:
        if self.p.kind in ("positions", "prices"):
            make = self.position if self.p.kind == "positions" else self.price
            rows = [make(n) for n in range(MIN_ROWS)]
        else:
            rows = []
            usable: list[_Want] = []
            for want in _wants(self.p):
                row = self.movement(want, len(rows))
                if row is not None:
                    rows.append(row)
                    usable.append(want)
            if not any(w.target != "ignore" for w in usable):
                raise ManualSample("types")
            usable = [w for w in usable if w.target != "ignore"]
            tries = 0
            while len(rows) < MIN_ROWS and tries < MAX_ROWS:
                row = self.movement(usable[tries % len(usable)], len(rows))
                tries += 1
                if row is not None:
                    rows.append(row)
        if self.p.table.order == "descending":
            rows.reverse()
        return rows


# --------------------------------------------------------------------------- files


def _sheet_name(profile: ImportProfile) -> str:
    sheets = profile.file.sheets
    name = (sheets.name or sheets.name_starts_with or "Demo").strip()
    if not name or len(name) > 31 or any(ch in "[]:*?/\\" for ch in name):
        raise ManualSample("sheet")
    return name


def _spec_cell(text: str) -> str:
    if "|" in text or any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text):
        raise ManualSample("layout")
    return f"s:{text}" if text.lstrip().startswith(("n:", "d:", "s:", "@")) else text


def _spec_text(profile: ImportProfile, table: Sequence[Sequence[str]]) -> str:
    lines = ["@caudal-sample 1", f"@type {profile.file.type}"]
    name = _sheet_name(profile)
    if profile.file.type == "xls":  # the .xls writer is Windows-1252
        try:
            "".join([name, *(c for row in table for c in row)]).encode("cp1252")
        except UnicodeEncodeError:
            raise ManualSample("layout") from None
    for n in range((profile.file.sheets.index or 1) - 1):
        lines += [f"@sheet Other {n + 1}", "DEMO"]
    lines.append(f"@sheet {name}")
    for row in table:
        lines.append(" | ".join(_spec_cell(c) for c in row).rstrip() if any(row) else "@empty")
    return "\n".join(lines) + "\n"


def _html_text(profile: ImportProfile, table: Sequence[Sequence[str]]) -> str:
    before = "<table><tr><td>DEMO</td></tr></table>\n" * ((profile.file.sheets.index or 1) - 1)
    rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>\n" for row in table
    )
    return f"<html><body>\n{before}<table>\n{rows}</table>\n</body></html>\n"


def _csv_text(profile: ImportProfile, table: Sequence[Sequence[str]]) -> str:
    delimiter = profile.file.delimiter or ","
    quote = profile.file.quote or '"'
    out = io.StringIO()
    if quote == "none":
        if any(delimiter in c or "\n" in c for row in table for c in row):
            raise ManualSample("layout")
        out.writelines(delimiter.join(row) + "\n" for row in table)
    else:
        # build_sample refuses formula-like cells (is_formula_cell) before it calls this function;
        # a prefix, as defusedcsv adds, would stop the sample from matching its profile.
        # nosemgrep: python.lang.security.use-defusedcsv.use-defusedcsv
        writer = csv.writer(out, delimiter=delimiter, quotechar=quote, lineterminator="\n")
        for row in table:
            if any(row):
                writer.writerow(row)
            else:
                out.write("\n")
    return out.getvalue()


def build_sample(profile: ImportProfile) -> tuple[str, str]:
    """``(file name, text)`` of an invented sample for ``profile``; :class:`ManualSample` if it
    has to be written by hand."""
    reasons = manual_reasons(profile)
    if reasons:
        raise ManualSample(*reasons)
    builder = _Builder(profile)
    rows = builder.build()
    header = profile.table.header
    table: list[list[str]] = []
    if not isinstance(header, str):
        table = [[] for _ in range((header.row or 1) - 1)]
        table.append(builder.layout.headers)
    table += [[] for _ in range(profile.table.data_offset)]
    table += rows
    if len(table) > MAX_SAMPLE_ROWS:
        raise ManualSample("layout")
    # Header names, rule texts and the sheet name come from the profile, maybe somebody else's:
    # none of them may run when the person opens the sample in a spreadsheet to check it.
    names = [] if profile.file.type in ("csv", "html_table") else [_sheet_name(profile)]
    if any(is_formula_cell(c) for row in (names, *table) for c in row):
        raise ManualSample("formula")
    if profile.file.type == "csv":
        if any(leaves_quote_open(c, profile.file.quote) for row in table for c in row):
            raise ManualSample("formula")
        return "sample.csv", _csv_text(profile, table)
    if profile.file.type == "html_table":
        return "sample.html", _html_text(profile, table)
    return "sample.txt", _spec_text(profile, table)


# --------------------------------------------------------------------------- the folder


def _slug(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", fold_accents(text)).strip("-")[:40].strip("-")
    return slug or fallback


def _meta_text(submission: Submission, today: date) -> str:
    fields = {
        "institution": submission.institution,
        "country": submission.country.upper(),
        "document": submission.document,
        "contributed": today.isoformat(),
        "tested_with": submission.tested_with,
    }
    return "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in fields.items())


def prepare(
    profile: ImportProfile,
    submission: Submission,
    *,
    today: date,
    workdir: Path,
    holder_names: Sequence[str] = (),
) -> Prepared:
    """The catalog folder of ``profile``, only if it passes every check of the catalog CI.

    ``holder_names`` (the installation's holders) are one more thing that must not appear: the
    CI cannot know them. Raises :class:`ManualSample` or :class:`CheckFailed`.
    """
    sample_name, sample = build_sample(profile)
    ref = "/".join(
        (
            submission.country.lower(),
            _slug(submission.institution, "institution"),
            _slug(profile.name, "profile"),
        )
    )
    files = {
        "profile.yaml": profile.to_yaml().encode("utf-8"),
        "meta.yaml": _meta_text(submission, today).encode("utf-8"),
        sample_name: sample.encode("utf-8"),
        "expected.json": b"{}\n",
    }
    found = [
        ("E_COM_PERSONAL_DATA", f"profile.yaml:{h.key_path} ({h.kind})")
        for h in scan_personal_data(profile, holder_names, strict=True)
    ]
    for key in ("institution", "document"):
        found += [
            ("E_COM_PERSONAL_DATA", f"meta.yaml:{key} ({h.kind})")
            for h in scan_text(getattr(submission, key), key, holder_names, strict=True)
        ]
    workdir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=workdir) as tmp:
        folder = Path(tmp)
        for name, data in files.items():
            (folder / name).write_bytes(data)
        summary = check_folder(folder, ref, build_binary).summary
        if summary is not None:
            files["expected.json"] = summary.to_json().encode("utf-8")
            (folder / "expected.json").write_bytes(files["expected.json"])
        result = check_folder(folder, ref, build_binary)
    found += [(f.code, f.where) for f in result.findings]
    if not found and (result.summary is None or not result.summary.counts["rows"]):
        raise ManualSample("types")
    if found:
        raise CheckFailed(found)
    return Prepared(ref, files)


__all__ = [
    "CheckFailed",
    "ManualSample",
    "Prepared",
    "Submission",
    "build_binary",
    "build_sample",
    "manual_reasons",
    "prepare",
]
