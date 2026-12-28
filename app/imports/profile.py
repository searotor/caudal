"""Import profile model, YAML loader and canonical export (IMPORT_PROFILES v1, SPEC 8.2).

A profile is declarative data: no code, expressions, regular expressions, paths or URLs.
Every validation failure is a :class:`ProfileError` with a stable ``E_PROFILE_*`` code and the
key path of the offending key (never its value).
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
import unicodedata
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from app.imports.types import ProfileError

CURRENT_SCHEMA = 1
MAX_YAML_BYTES = 64 * 1024
MAX_YAML_DEPTH = 10
MAX_YAML_SCALARS = 2_000

# --------------------------------------------------------------------------- text types

# Categories rejected in every profile text: controls, format (bidi, zero width, BOM),
# surrogates, private use, unassigned and the line/paragraph separators.
_BAD_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


def _nfc(value: object) -> object:
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def _clean(value: str) -> str:
    for ch in value:
        if unicodedata.category(ch) in _BAD_CATEGORIES:
            raise ValueError("control characters are not allowed")
    return value


Text256 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=256),
    AfterValidator(_clean),
]
Text200 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=200),
    AfterValidator(_clean),
]
Text100 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=100),
    AfterValidator(_clean),
]
Text80 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=80),
    AfterValidator(_clean),
]
Text50 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=50),
    AfterValidator(_clean),
]
Text10 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=10),
    AfterValidator(_clean),
]
Text5 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=5),
    AfterValidator(_clean),
]
Text3 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=3),
    AfterValidator(_clean),
]
Text500 = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=0, max_length=500),
    AfterValidator(_clean),
]

_DATE_DIRECTIVES = frozenset("dmYybBHMS")
_DATE_LITERALS = frozenset(" /-.,:T")


def _check_date_format(value: str) -> str:
    """Only ``%d %m %Y %y %b %B %H %M %S`` and the literals ``space / - . , : T``."""
    seen: list[str] = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "%":
            if i + 1 >= len(value) or value[i + 1] not in _DATE_DIRECTIVES:
                raise ValueError("unsupported date directive")
            seen.append(value[i + 1])
            i += 2
        elif ch in _DATE_LITERALS:
            i += 1
        else:
            raise ValueError("unsupported character in date format")
    if len(set(seen)) != len(seen):
        raise ValueError("repeated date directive")
    year = [d for d in seen if d in "Yy"]
    month = [d for d in seen if d in "mbB"]
    if "d" not in seen or len(year) != 1 or len(month) != 1:
        raise ValueError("a date format needs exactly one day, month and year")
    return value


DateFormat = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=40),
    AfterValidator(_clean),
    AfterValidator(_check_date_format),
]


def _to_decimal(value: object) -> object:
    if isinstance(value, bool):
        return value  # left to strict validation, which rejects it
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("not a finite number")
        return Decimal(repr(value))
    return value


Pct05 = Annotated[Decimal, BeforeValidator(_to_decimal), Field(ge=0, le=5, decimal_places=4)]

FieldName = Literal[
    "date", "value_date", "as_of", "type", "description", "counterparty", "external_id",
    "account_ref", "isin", "ticker", "other_code", "name", "units", "price", "price_currency",
    "price_date", "amount", "debit", "credit", "currency", "amount_base", "fee", "tax",
    "transfer_ref", "value", "cost", "balance",
]  # fmt: skip
ColIndex = Annotated[int, Field(ge=1, le=200)]
RowIndex = Annotated[int, Field(ge=1, le=200)]
Kind = Literal["transactions", "positions", "cash", "prices"]
SignMode = Literal["signed", "indicator", "by_type"]
AmountMode = Literal["signed", "debit_credit", "indicator", "by_type"]
RuleType = Literal[
    "contribution", "withdrawal", "buy", "sell", "transfer_in", "transfer_out", "dividend",
    "interest", "fee", "tax", "adjustment", "fee_refund", "tax_refund", "ignore",
]  # fmt: skip
Otherwise = Literal[
    "error", "ignore", "by_sign", "contribution", "withdrawal", "buy", "sell", "transfer_in",
    "transfer_out", "dividend", "interest", "fee", "tax", "adjustment", "fee_refund", "tax_refund",
]  # fmt: skip

_ALL_TYPES = frozenset(
    {
        "contribution", "withdrawal", "buy", "sell", "transfer_in", "transfer_out", "dividend",
        "interest", "fee", "tax", "adjustment", "fee_refund", "tax_refund",
    }
)  # fmt: skip
_CASH_TYPES = frozenset(
    {
        "contribution", "withdrawal", "interest", "fee", "tax", "adjustment", "fee_refund",
        "tax_refund", "transfer_in", "transfer_out",
    }
)  # fmt: skip

# Canonical fields each kind admits (IMPORT_PROFILES 9).
_COMMON_ID = ("isin", "ticker", "other_code", "name")
ALLOWED_FIELDS: Mapping[str, frozenset[str]] = {
    "transactions": frozenset(
        ("date", "value_date", "type", "description", "counterparty", "external_id", "account_ref",
         *_COMMON_ID, "units", "price", "price_currency", "amount", "debit", "credit", "currency",
         "amount_base", "fee", "tax", "transfer_ref")
    ),
    "positions": frozenset(
        ("as_of", "description", "account_ref", *_COMMON_ID, "units", "price", "price_currency",
         "price_date", "currency", "value", "cost")
    ),
    "cash": frozenset(
        ("date", "value_date", "type", "description", "counterparty", "external_id", "account_ref",
         "amount", "debit", "credit", "currency", "balance")
    ),
    "prices": frozenset(("date", *_COMMON_ID, "price", "currency")),
}  # fmt: skip
_METADATA_FIELDS = ("as_of", "account_ref", "currency", *_COMMON_ID)
_TEXT_DATE_FIELDS = frozenset(
    {
        "date", "value_date", "as_of", "type", "description", "counterparty", "external_id",
        "account_ref", "isin", "ticker", "other_code", "name", "currency", "price_currency",
        "price_date", "transfer_ref",
    }
)  # fmt: skip
_CONST_FIELDS = frozenset({"currency", "price_currency", "type", "account_ref"})
_JOIN_FIELDS = frozenset({"description", "name", "counterparty"})
_SECTION_FIELDS: Mapping[str, frozenset[str]] = {
    "transactions": frozenset({"account_ref", "isin", "name", "description"}),
    "positions": frozenset({"account_ref", "isin", "name", "description"}),
    "cash": frozenset({"account_ref", "description"}),
    "prices": frozenset({"isin", "name"}),
}
_CURRENCY_SYMBOLS = frozenset({"€", "$", "£"})


# --------------------------------------------------------------------------- errors


class _Bad(ValueError):
    """Raised by validators: carries the ``E_PROFILE_*`` code and a sub-path (no values)."""

    def __init__(self, code: str, sub: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.sub = sub


def _inconsistent(path: str) -> _Bad:
    return _Bad("E_PROFILE_INCONSISTENT", path)


_IDENT = re.compile(r"[a-z_][a-z0-9_]*")


def _path_from_loc(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif _IDENT.fullmatch(part):  # union branch tags (class names, "literal[...]") are skipped
            out += f".{part}" if out else part
    return out


def _join_path(base: str, sub: str) -> str:
    if not sub:
        return base
    return f"{base}.{sub}" if base else sub


def _to_profile_error(exc: ValidationError) -> ProfileError:
    errors = exc.errors(include_url=False, include_context=True, include_input=False)
    err = errors[0]
    path = _path_from_loc(tuple(err["loc"]))
    kind = err["type"]
    if kind == "extra_forbidden":
        return ProfileError("E_PROFILE_UNKNOWN_KEY", path or None)
    if kind == "value_error":
        cause = (err.get("ctx") or {}).get("error")
        if isinstance(cause, _Bad):
            return ProfileError(cause.code, _join_path(path, cause.sub) or None)
    if path == "schema":
        return ProfileError("E_SCHEMA_FUTURE", path)
    return ProfileError("E_PROFILE_VALUE", path or None)


# --------------------------------------------------------------------------- base model


class _M(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, hide_input_in_errors=True, populate_by_name=False
    )

    @model_validator(mode="before")
    @classmethod
    def _prepare(cls, data: Any) -> Any:
        """Lists become tuples (strict mode) and explicit nulls are rejected."""
        if not isinstance(data, dict):
            return data
        out: dict[Any, Any] = {}
        for key, val in data.items():
            if val is None:
                raise _Bad("E_PROFILE_VALUE", str(key) if isinstance(key, str) else "")
            out[key] = tuple(val) if isinstance(val, list) else val
        return out


def _one_of(model: _M, names: tuple[str, ...], path: str = "") -> str:
    present = [n for n in names if getattr(model, n) is not None]
    if len(present) != 1:
        raise _inconsistent(path)
    return present[0]


# --------------------------------------------------------------------------- locators


class ColumnRef(_M):
    """Column locator (IMPORT_PROFILES 8). A plain string is shorthand for ``{header: ...}``."""

    header: Text256 | None = None
    occurrence: Annotated[int, Field(ge=1, le=10)] | None = None
    header_starts_with: Text256 | None = None
    index: ColIndex | None = None
    const: Text256 | None = None
    join: Annotated[tuple[ColumnRef, ...], Field(min_length=2, max_length=5)] | None = None
    separator: Text3 | None = None
    strip_prefix: Text50 | None = None
    strip_suffix: Text50 | None = None
    extract: Literal["isin"] | None = None

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"header": data}
        if isinstance(data, dict) and data.get("join") is not None and "separator" not in data:
            return {**data, "separator": " "}
        return data

    @model_validator(mode="after")
    def _check(self) -> Self:
        form = _one_of(self, ("header", "header_starts_with", "index", "const", "join"))
        if self.occurrence is not None and form != "header":
            raise _inconsistent("occurrence")
        if self.separator is not None and form != "join":
            raise _inconsistent("separator")
        for i, part in enumerate(self.join or ()):
            if part.const is not None or part.join is not None or part.extract is not None:
                raise _inconsistent(f"join[{i}]")
        return self


class CellRef(_M):
    row: RowIndex
    column: ColIndex


class LabelCond(_M):
    equals: Text256 | None = None
    starts_with: Text256 | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("equals", "starts_with"))
        return self


class MetaRef(_M):
    """Metadata locator (IMPORT_PROFILES 7)."""

    cell: CellRef | None = None
    label: LabelCond | None = None
    take: Literal["right", "below", "same"] | None = None
    distance: Annotated[int, Field(ge=1, le=10)] | None = None
    within_rows: Annotated[int, Field(ge=1, le=200)] | None = None
    sheet_name: Literal[True] | None = None
    const: Text256 | None = None
    strip_prefix: Text50 | None = None
    strip_suffix: Text50 | None = None
    extract: Literal["isin"] | None = None

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("label") is not None:
            out = {"take": "right", "within_rows": 50, **data}
            if out["take"] != "same":
                out.setdefault("distance", 1)
            return out
        return data

    @model_validator(mode="after")
    def _check(self) -> Self:
        form = _one_of(self, ("cell", "label", "sheet_name", "const"))
        if form != "label":
            for extra in ("take", "distance", "within_rows"):
                if getattr(self, extra) is not None:
                    raise _inconsistent(extra)
        elif self.take == "same":
            if self.label is None or self.label.starts_with is None:
                raise _inconsistent("take")
            if self.distance is not None:
                raise _inconsistent("distance")
        return self


class CaptureRef(_M):
    column: ColIndex
    strip_prefix: Text50 | None = None
    strip_suffix: Text50 | None = None


class _MetaFieldsMixin:
    """Mixin: the fields shared by ``metadata`` and ``blocks.capture``."""

    def present(self) -> dict[str, Any]:
        return {f: getattr(self, f) for f in _METADATA_FIELDS if getattr(self, f) is not None}


class MetadataSpec(_MetaFieldsMixin, _M):
    as_of: MetaRef | None = None
    account_ref: MetaRef | None = None
    currency: MetaRef | None = None
    isin: MetaRef | None = None
    ticker: MetaRef | None = None
    other_code: MetaRef | None = None
    name: MetaRef | None = None


class CaptureSpec(_MetaFieldsMixin, _M):
    as_of: CaptureRef | None = None
    account_ref: CaptureRef | None = None
    currency: CaptureRef | None = None
    isin: CaptureRef | None = None
    ticker: CaptureRef | None = None
    other_code: CaptureRef | None = None
    name: CaptureRef | None = None


class ColumnsSpec(_M):
    date: ColumnRef | None = None
    value_date: ColumnRef | None = None
    as_of: ColumnRef | None = None
    type: ColumnRef | None = None
    description: ColumnRef | None = None
    counterparty: ColumnRef | None = None
    external_id: ColumnRef | None = None
    account_ref: ColumnRef | None = None
    isin: ColumnRef | None = None
    ticker: ColumnRef | None = None
    other_code: ColumnRef | None = None
    name: ColumnRef | None = None
    units: ColumnRef | None = None
    price: ColumnRef | None = None
    price_currency: ColumnRef | None = None
    price_date: ColumnRef | None = None
    amount: ColumnRef | None = None
    debit: ColumnRef | None = None
    credit: ColumnRef | None = None
    currency: ColumnRef | None = None
    amount_base: ColumnRef | None = None
    fee: ColumnRef | None = None
    tax: ColumnRef | None = None
    transfer_ref: ColumnRef | None = None
    value: ColumnRef | None = None
    cost: ColumnRef | None = None
    balance: ColumnRef | None = None

    def mapped(self) -> dict[str, ColumnRef]:
        """Canonical field -> locator, for the mapped fields only (declaration order)."""
        return {
            name: val
            for name in type(self).model_fields
            if (val := getattr(self, name)) is not None
        }


# --------------------------------------------------------------------------- conditions


class StructCondition(_M):
    """Structural condition (``end.before``, ``blocks.start``)."""

    column: ColIndex | Literal["any"]
    equals: Text200 | None = None
    starts_with: Text200 | None = None
    contains: Text200 | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("equals", "starts_with", "contains"))
        return self


class RowCondition(_M):
    """``ignore_rows`` entry and ``positions.cash_rows``."""

    field: FieldName | None = None
    column: ColumnRef | None = None
    equals: Text256 | None = None
    starts_with: Text256 | None = None
    contains: Text256 | None = None
    empty: Literal[True] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("field", "column"))
        _one_of(self, ("equals", "starts_with", "contains", "empty"))
        return self


# --------------------------------------------------------------------------- sections


class MatchCell(_M):
    row: RowIndex
    column: ColIndex
    equals: Text256 | None = None
    starts_with: Text256 | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("equals", "starts_with"))
        return self


class MatchSpec(_M):
    headers: Annotated[tuple[Text200, ...], Field(max_length=30)] = ()
    cells: Annotated[tuple[MatchCell, ...], Field(max_length=5)] = ()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.headers and not self.cells:
            raise _inconsistent("")  # an empty match would propose the profile for any file
        return self


class SheetsSpec(_M):
    index: Annotated[int, Field(ge=1, le=50)] | None = None
    name: Text256 | None = None
    name_starts_with: Text256 | None = None
    all: Literal[True] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("index", "name", "name_starts_with", "all"))
        return self


class FileSpec(_M):
    type: Literal["csv", "xls", "xlsx", "html_table"]
    encoding: (
        Literal["utf-8", "utf-8-sig", "utf-16", "cp1252", "iso-8859-1", "iso-8859-15"] | None
    ) = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    quote: Literal['"', "'", "none"] | None = None
    sheets: SheetsSpec = Field(default_factory=lambda: SheetsSpec(index=1))

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.type != "csv":
            for key in ("delimiter", "quote"):
                if getattr(self, key) is not None:
                    raise _inconsistent(key)
        if self.type not in ("csv", "html_table") and self.encoding is not None:
            raise _inconsistent("encoding")
        by_name = self.sheets.name is not None or self.sheets.name_starts_with is not None
        if by_name and self.type not in ("xls", "xlsx"):
            raise _inconsistent("sheets")
        if self.type == "csv" and self.sheets.index not in (None, 1):
            raise _inconsistent("sheets.index")
        return self


class FindSpec(_M):
    contains_all: Annotated[tuple[Text256, ...], Field(min_length=1, max_length=10)]
    within_rows: Annotated[int, Field(ge=1, le=200)] = 50


class HeaderSpec(_M):
    row: RowIndex | None = None
    find: FindSpec | None = None
    rows: Annotated[int, Field(ge=1, le=4)] = 1
    fill: Literal["right", "none"] = "right"

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.row is not None and self.find is not None:
            raise _inconsistent("find")
        return self


class EndSpec(_M):
    at: Literal["last_row", "first_empty_row"] = "last_row"
    before: StructCondition | None = None
    skip_footer_rows: Annotated[int, Field(ge=0, le=50)] = 0


class BlocksSpec(_M):
    start: StructCondition
    header_offset: Annotated[int, Field(ge=0, le=10)]
    capture: CaptureSpec | None = None


class TableSpec(_M):
    header: HeaderSpec | Literal["none"]
    data_offset: Annotated[int, Field(ge=0, le=20)] = 0
    end: EndSpec = Field(default_factory=EndSpec)
    order: Literal["ascending", "descending", "unknown"] = "unknown"
    blocks: BlocksSpec | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        header = self.header
        if isinstance(header, str):  # "none"
            if self.blocks is not None:
                raise _inconsistent("blocks")
            return self
        located = header.row is not None or header.find is not None
        if self.blocks is not None and located:
            raise _inconsistent("header")
        if self.blocks is None and not located:
            raise _inconsistent("header")
        return self


# --------------------------------------------------------------------------- formats, signs


class FormatsSpec(_M):
    date: Annotated[tuple[DateFormat, ...], Field(min_length=1, max_length=4)] = ("%Y-%m-%d",)
    month_names: Literal["en", "es"] = "en"
    excel_serial_dates: bool = False
    decimal: Literal[".", ","] = "."
    thousands: Literal["none", ".", ",", " ", "'"] = "none"
    negative: Annotated[
        tuple[Literal["leading_minus", "trailing_minus", "parentheses"], ...],
        Field(min_length=1, max_length=3),
    ] = ("leading_minus",)
    strip: Annotated[tuple[Text5, ...], Field(max_length=5)] = ()
    empty_values: Annotated[tuple[Text10, ...], Field(max_length=5)] = ()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.thousands == self.decimal:
            raise _inconsistent("thousands")
        for key in ("date", "negative", "strip", "empty_values"):
            values = getattr(self, key)
            if len(set(values)) != len(values):
                raise _inconsistent(key)
        return self


class IndicatorSpec(_M):
    column: ColumnRef
    positive: Annotated[tuple[Text50, ...], Field(min_length=1, max_length=10)]
    negative: Annotated[tuple[Text50, ...], Field(min_length=1, max_length=10)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        col = self.column
        if col.const is not None or col.join is not None:
            raise _inconsistent("column")
        from app.imports.textnorm import normalize_text  # local: keeps import order simple

        pos = {normalize_text(v) for v in self.positive}
        neg = {normalize_text(v) for v in self.negative}
        if pos & neg:
            raise _inconsistent("negative")
        return self


class AmountSpec(_M):
    mode: AmountMode | None = None
    invert: bool = False
    indicator: IndicatorSpec | None = None


class UnitsSpec(_M):
    mode: SignMode = "by_type"
    invert: bool = False
    indicator: IndicatorSpec | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.mode == "indicator") != (self.indicator is not None):
            raise _inconsistent("indicator")
        if self.invert and self.mode != "signed":
            raise _inconsistent("invert")
        return self


class TypeRule(_M):
    equals: Text100 | None = None
    starts_with: Text100 | None = None
    contains: Text100 | None = None
    type: RuleType
    source: Literal["type", "description"] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        _one_of(self, ("equals", "starts_with", "contains"))
        return self


class TypesSpec(_M):
    source: Literal["type", "description"] = "type"
    rules: Annotated[tuple[TypeRule, ...], Field(max_length=500)] = ()
    otherwise: Otherwise = "error"


class SectionSpec(_M):
    column: ColIndex
    field: Literal["account_ref", "isin", "name", "description"]
    strip_prefix: Text50 | None = None
    strip_suffix: Text50 | None = None


class TransfersSpec(_M):
    pair_by: Literal["amount", "transfer_ref"] = "amount"
    max_days: Annotated[int, Field(ge=0, le=31)] = 10  # SPEC 6.8.5 (transactions only)
    amount_tolerance_pct: Pct05 = Decimal("0.5")


class PositionsOptions(_M):
    complete: bool = False
    cash_rows: RowCondition | None = None
    prices: Literal["store", "ignore"] = "store"


class CashOptions(_M):
    opening_balance: Literal["none", "from_first_row"] = "none"
    balance_check: bool | None = None


class PricesOptions(_M):
    on_conflict: Literal["keep", "replace"] = "replace"


FieldList = Annotated[tuple[FieldName, ...], Field(max_length=200)]


# --------------------------------------------------------------------------- the profile


class ImportProfile(_M):
    """Import profile, schema version 1 (IMPORT_PROFILES)."""

    schema_version: Literal[1] = Field(alias="schema")
    name: Text80
    kind: Kind
    description: Text500 | None = None
    match: MatchSpec | None = None
    file: FileSpec
    table: TableSpec
    metadata: MetadataSpec | None = None
    columns: ColumnsSpec
    formats: FormatsSpec = Field(default_factory=FormatsSpec)
    amount: AmountSpec | None = None
    units: UnitsSpec | None = None
    types: TypesSpec | None = None
    ignore_rows: Annotated[tuple[RowCondition, ...], Field(max_length=50)] = ()
    skip_if_empty: FieldList = ()
    fill_down: FieldList = ()
    sections: SectionSpec | None = None
    dedupe: Annotated[tuple[FieldName, ...], Field(min_length=1, max_length=200)] | None = None
    transfers: TransfersSpec | None = None
    positions: PositionsOptions | None = None
    cash: CashOptions | None = None
    prices: PricesOptions | None = None

    # ------------------------------------------------------------------ derived views

    def mapped_columns(self) -> dict[str, ColumnRef]:
        return self.columns.mapped()

    def available_fields(self) -> frozenset[str]:
        """Fields with a source: columns, metadata, block captures and the section field."""
        out = set(self.columns.mapped())
        if self.metadata is not None:
            out |= set(self.metadata.present())
        if self.table.blocks is not None and self.table.blocks.capture is not None:
            out |= set(self.table.blocks.capture.present())
        if self.sections is not None:
            out.add(self.sections.field)
        return frozenset(out)

    @property
    def names_instrument(self) -> bool:
        """Whether the file says which instrument each row is about. A ``prices`` profile that
        does not is only used from the screen of an instrument (SPEC 16.4.9)."""
        return bool(self.available_fields() & set(_COMMON_ID))

    @property
    def amount_mode(self) -> AmountMode | None:
        """Effective ``amount.mode`` (``None`` for positions and prices)."""
        if self.kind not in ("transactions", "cash"):
            return None
        if self.amount is not None and self.amount.mode is not None:
            return self.amount.mode
        return "by_type" if self.kind == "transactions" else "signed"

    @property
    def units_mode(self) -> SignMode:
        return self.units.mode if self.units is not None else "by_type"

    @property
    def balance_check(self) -> bool:
        """Effective ``cash.balance_check`` (default: true when ``balance`` is mapped)."""
        if self.cash is not None and self.cash.balance_check is not None:
            return self.cash.balance_check
        return self.columns.balance is not None

    # ------------------------------------------------------------------ validation

    @model_validator(mode="after")
    def _cross_validate(self) -> Self:
        _validate_profile(self)
        return self

    # ------------------------------------------------------------------ I/O

    @classmethod
    def from_mapping(cls, data: Mapping[str, object]) -> ImportProfile:
        """Migrate and validate an already parsed mapping; raises :class:`ProfileError`."""
        migrated = migrate_profile(data)
        try:
            return cls.model_validate(migrated)
        except ValidationError as exc:
            raise _to_profile_error(exc) from None

    @classmethod
    def from_yaml(cls, text: str | bytes) -> ImportProfile:
        """Parse a profile from YAML (<= 64 KiB, safe loader); raises :class:`ProfileError`."""
        data = load_profile_yaml(text)
        return cls.from_mapping(data)

    def to_canonical_data(self) -> dict[str, Any]:
        """Plain dict (aliases, no nulls, defaults included) that the canonical YAML encodes."""
        dumped = self.model_dump(mode="python", by_alias=True, exclude_none=True)
        result: dict[str, Any] = _canon_dict(dumped)
        return result

    def renamed(self, name: str) -> ImportProfile:
        """The same profile under another name, validated again. Built from the plain dump, not
        from :meth:`to_canonical_data`, whose decimals are YAML wrappers the schema rejects."""
        data = self.model_dump(mode="python", by_alias=True, exclude_none=True)
        data["name"] = name
        return ImportProfile.from_mapping(data)

    def to_yaml(self) -> str:
        """Canonical YAML: sorted keys, current schema version, no comments, stable."""
        return yaml.dump(
            self.to_canonical_data(),
            Dumper=_CanonicalDumper,
            sort_keys=True,
            default_flow_style=False,
            allow_unicode=True,
            indent=2,
            width=1_000_000,
        )

    def storable_yaml(self) -> str:
        """The canonical YAML, checked to load again with the YAML loader's limits (size,
        scalars, depth): a profile is stored only if it can be read back. Raises
        :class:`ProfileError` otherwise."""
        text = self.to_yaml()
        ImportProfile.from_yaml(text)
        return text

    def sha256(self) -> str:
        """SHA-256 (hex) of the canonical YAML: the identity of the profile."""
        return hashlib.sha256(self.to_yaml().encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- cross validation


def _validate_profile(p: ImportProfile) -> None:
    kind = p.kind
    allowed = ALLOWED_FIELDS[kind]
    cols = p.columns.mapped()

    # Blocks that belong to a single kind, and keys forbidden for a kind (3, 9, 16).
    for key, owner in (("positions", "positions"), ("cash", "cash"), ("prices", "prices")):
        if getattr(p, key) is not None and kind != owner:
            raise _inconsistent(key)
    forbidden = {
        "transactions": (),
        "cash": ("units", "transfers"),
        "positions": ("amount", "types", "dedupe", "transfers"),
        "prices": ("amount", "units", "types", "dedupe", "transfers"),
    }[kind]
    for key in forbidden:
        if getattr(p, key) is not None:
            raise _inconsistent(key)
    if kind == "transactions" and p.types is None:
        raise _inconsistent("types")

    # Header none: only index or const locators, match.headers impossible.
    no_header = isinstance(p.table.header, str)
    if no_header:
        if p.match is not None and p.match.headers:
            raise _inconsistent("match.headers")
        for name, ref in cols.items():
            if not _index_only(ref):
                raise _inconsistent(f"columns.{name}")

    # Columns: kind fields, locator forms.
    for name, ref in cols.items():
        if name not in allowed:
            raise _inconsistent(f"columns.{name}")
        if ref.const is not None and name not in _CONST_FIELDS:
            raise _inconsistent(f"columns.{name}.const")
        if ref.const is not None and name in ("currency", "price_currency"):
            _check_currency_const(ref.const, f"columns.{name}.const")
        if ref.join is not None and name not in _JOIN_FIELDS:
            raise _inconsistent(f"columns.{name}.join")
        if ref.extract is not None and name != "isin":
            raise _inconsistent(f"columns.{name}.extract")

    # Metadata.
    if p.metadata is not None:
        for name, mref in p.metadata.present().items():
            if name not in allowed:
                raise _inconsistent(f"metadata.{name}")
            if mref.sheet_name is not None and p.file.type not in ("xls", "xlsx"):
                raise _inconsistent(f"metadata.{name}.sheet_name")
            if mref.extract is not None and name != "isin":
                raise _inconsistent(f"metadata.{name}.extract")
            if mref.const is not None and name == "currency":
                _check_currency_const(mref.const, f"metadata.{name}.const")

    # Blocks capture.
    if p.table.blocks is not None and p.table.blocks.capture is not None:
        for name in p.table.blocks.capture.present():
            if name not in allowed:
                raise _inconsistent(f"table.blocks.capture.{name}")

    # Sections.
    if p.sections is not None:
        if p.sections.field not in _SECTION_FIELDS[kind]:
            raise _inconsistent("sections.field")
        if p.sections.field in cols:
            raise _inconsistent("sections.field")

    available = p.available_fields()

    # Required fields per kind (9).
    if kind in ("transactions", "cash", "prices") and "date" not in cols:
        raise _inconsistent("columns.date")
    if kind == "prices" and "price" not in cols:
        raise _inconsistent("columns.price")
    if kind == "positions" and not (available & set(_COMMON_ID)):
        raise _inconsistent("columns")  # prices may lack it: see names_instrument
    if kind == "positions" and "units" not in cols and "value" not in cols:
        raise _inconsistent("columns.units")

    _validate_amount_units(p, cols)
    _validate_types(p, cols)

    # Field lists must refer to fields with a source.
    for key in ("skip_if_empty", "fill_down"):
        values: tuple[str, ...] = getattr(p, key)
        if len(set(values)) != len(values):
            raise _inconsistent(key)
        for i, name in enumerate(values):
            if name not in available:
                raise _inconsistent(f"{key}[{i}]")
            if key == "fill_down" and name not in _TEXT_DATE_FIELDS:
                raise _inconsistent(f"{key}[{i}]")
    if p.dedupe is not None:
        if len(set(p.dedupe)) != len(p.dedupe):
            raise _inconsistent("dedupe")
        for i, name in enumerate(p.dedupe):
            if name not in available:
                raise _inconsistent(f"dedupe[{i}]")
    for i, cond in enumerate(p.ignore_rows):
        _check_row_condition(p, cond, f"ignore_rows[{i}]", available, no_header)
    if p.positions is not None and p.positions.cash_rows is not None:
        _check_row_condition(p, p.positions.cash_rows, "positions.cash_rows", available, no_header)

    # Kind options.
    if p.cash is not None:
        if p.cash.opening_balance == "from_first_row" and (
            "balance" not in cols or p.table.order == "unknown"
        ):
            raise _inconsistent("cash.opening_balance")
        if p.cash.balance_check is True and "balance" not in cols:
            raise _inconsistent("cash.balance_check")
    if (
        p.transfers is not None
        and p.transfers.pair_by == "transfer_ref"
        and "transfer_ref" not in cols
    ):
        raise _inconsistent("transfers.pair_by")


def _index_only(ref: ColumnRef) -> bool:
    if ref.index is not None or ref.const is not None:
        return True
    return ref.join is not None and all(part.index is not None for part in ref.join)


def _check_currency_const(value: str, path: str) -> None:
    iso = len(value) == 3 and value.isascii() and value.isalpha() and value.isupper()
    if not (iso or value in _CURRENCY_SYMBOLS):
        raise _inconsistent(path)


def _check_row_condition(
    p: ImportProfile, cond: RowCondition, path: str, available: frozenset[str], no_header: bool
) -> None:
    if cond.field is not None:
        if cond.field not in available:
            raise _inconsistent(f"{path}.field")
    elif cond.column is not None and no_header and not _index_only(cond.column):
        raise _inconsistent(f"{path}.column")


def _validate_amount_units(p: ImportProfile, cols: Mapping[str, ColumnRef]) -> None:
    no_header = isinstance(p.table.header, str)
    mode = p.amount_mode
    if mode is not None:
        has_dc = "debit" in cols or "credit" in cols
        if mode == "debit_credit":
            if "debit" not in cols or "credit" not in cols or "amount" in cols:
                raise _inconsistent("amount.mode")
        elif has_dc:
            raise _inconsistent("amount.mode")
        elif "amount" not in cols and (
            # Only transactions can compute units x price (note 6 of section 9).
            p.kind == "cash" or "units" not in cols or "price" not in cols
        ):
            raise _inconsistent("columns.amount")
        amount = p.amount
        if amount is not None:
            if amount.invert and mode != "signed":
                raise _inconsistent("amount.invert")
            if (mode == "indicator") != (amount.indicator is not None):
                raise _inconsistent("amount.indicator")
            if (
                amount.indicator is not None
                and no_header
                and not _index_only(amount.indicator.column)
            ):
                raise _inconsistent("amount.indicator.column")
        if mode == "by_type" and p.kind == "cash" and p.types is None:
            raise _inconsistent("types")
    units = p.units
    if units is not None:
        if "units" not in cols:
            raise _inconsistent("units")
        if units.indicator is not None and no_header and not _index_only(units.indicator.column):
            raise _inconsistent("units.indicator.column")


def _validate_types(p: ImportProfile, cols: Mapping[str, ColumnRef]) -> None:
    types = p.types
    if types is None:
        return
    allowed_types = _ALL_TYPES if p.kind == "transactions" else _CASH_TYPES
    for i, rule in enumerate(types.rules):
        if rule.type != "ignore" and rule.type not in allowed_types:
            raise _inconsistent(f"types.rules[{i}].type")
        source = rule.source or types.source
        if source not in cols:
            raise _inconsistent(f"types.rules[{i}].source")
    other = types.otherwise
    if other == "by_sign":
        if p.kind != "cash" or p.amount_mode == "by_type":
            raise _inconsistent("types.otherwise")
    elif other not in ("error", "ignore") and other not in allowed_types:
        raise _inconsistent("types.otherwise")


# --------------------------------------------------------------------------- migration


# version N -> function producing version N + 1 (pure). Empty while v1 is the only version.
_MIGRATIONS: dict[int, Callable[[dict[str, object]], dict[str, object]]] = {}


def migrate_profile(data: Mapping[str, object]) -> dict[str, object]:
    """Chain pure migrations from the profile's version to the current one (v1 -> v1 today)."""
    out: dict[str, object] = copy.deepcopy(dict(data))
    if "schema" not in out:
        raise ProfileError("E_PROFILE_VALUE", "schema")
    version = out["schema"]
    if isinstance(version, bool) or not isinstance(version, int) or version > CURRENT_SCHEMA:
        raise ProfileError("E_SCHEMA_FUTURE", "schema")
    if version < 1:
        raise ProfileError("E_SCHEMA_MIGRATION", "schema")
    while version < CURRENT_SCHEMA:
        step = _MIGRATIONS.get(version)
        if step is None:
            raise ProfileError("E_SCHEMA_MIGRATION", "schema")
        out = step(out)
        version += 1
        out["schema"] = version
    return out


# --------------------------------------------------------------------------- YAML loader

_STR_TAG = "tag:yaml.org,2002:str"
_SCALAR_TAGS = frozenset(
    {_STR_TAG, "tag:yaml.org,2002:int", "tag:yaml.org,2002:float", "tag:yaml.org,2002:bool"}
)


class _LoaderReject(Exception):
    """The YAML uses a construct that profiles never allow."""


class _ProfileLoader(yaml.SafeLoader):
    """``SafeLoader`` that refuses anchors, aliases, tags, merge keys, duplicate keys, nulls,
    non-scalar-typed values, nesting deeper than 10 and more than 2 000 scalars."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._depth = 0
        self._scalars = 0

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node | None:
        event = self.peek_event()  # type: ignore[no-untyped-call]
        if isinstance(event, yaml.AliasEvent):
            raise _LoaderReject("alias")
        if getattr(event, "anchor", None) is not None or getattr(event, "tag", None) is not None:
            raise _LoaderReject("anchor or tag")
        collection = isinstance(event, yaml.SequenceStartEvent | yaml.MappingStartEvent)
        if collection:
            self._depth += 1
            if self._depth > MAX_YAML_DEPTH:
                raise _LoaderReject("depth")
        try:
            node = super().compose_node(parent, index)
        finally:
            if collection:
                self._depth -= 1
        if isinstance(node, yaml.ScalarNode):
            self._scalars += 1
            if self._scalars > MAX_YAML_SCALARS:
                raise _LoaderReject("too many scalars")
            if node.tag not in _SCALAR_TAGS:  # null, timestamp, merge, binary...
                raise _LoaderReject("scalar type")
        elif isinstance(node, yaml.MappingNode):
            seen: set[str] = set()
            for key, _value in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.tag != _STR_TAG:
                    raise _LoaderReject("key type")
                if key.value in seen:
                    raise _LoaderReject("duplicate key")
                seen.add(key.value)
        return node


def load_profile_yaml(text: str | bytes) -> dict[str, object]:
    """Safely parse a profile document into a plain dict; raises :class:`ProfileError`."""
    if isinstance(text, bytes):
        if len(text) > MAX_YAML_BYTES:
            raise ProfileError("E_PROFILE_TOO_LARGE")
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            raise ProfileError("E_PROFILE_YAML") from None
    try:
        size = len(text.encode("utf-8"))
    except UnicodeEncodeError:
        raise ProfileError("E_PROFILE_YAML") from None
    if size > MAX_YAML_BYTES:
        raise ProfileError("E_PROFILE_TOO_LARGE")
    loader: _ProfileLoader | None = None
    try:
        loader = _ProfileLoader(text)  # the reader validates the characters here
        data = loader.get_single_data()
    except (yaml.YAMLError, _LoaderReject, ValueError, OverflowError, RecursionError):
        # Never chain: YAML error messages quote the source.
        raise ProfileError("E_PROFILE_YAML") from None
    finally:
        if loader is not None:
            loader.dispose()
    if not isinstance(data, dict):
        raise ProfileError("E_PROFILE_YAML")
    return data


# --------------------------------------------------------------------------- canonical YAML


class _Num:
    """A finite decimal that the canonical dumper writes as a YAML float (``0.5``, ``1.0``)."""

    def __init__(self, value: Decimal) -> None:
        text = format(value.normalize(), "f")
        self.text = text if "." in text else f"{text}.0"


class _CanonicalDumper(yaml.SafeDumper):
    def ignore_aliases(self, data: object) -> bool:
        return True


def _represent_num(dumper: yaml.SafeDumper, data: _Num) -> yaml.ScalarNode:
    return dumper.represent_scalar("tag:yaml.org,2002:float", data.text)


_CanonicalDumper.add_representer(_Num, _represent_num)


def _canon_dict(value: dict[str, Any]) -> dict[str, Any]:
    return {k: _canon(v) for k, v in value.items()}


def _canon(value: object) -> object:
    if isinstance(value, dict):
        return {k: _canon(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_canon(v) for v in value]
    if isinstance(value, Decimal):
        return _Num(value)
    return value
