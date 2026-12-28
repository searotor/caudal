"""Row interpretation (SPEC 6 step 4, IMPORT_PROFILES 9 to 14).

``RowParser.parse(record, profile)`` turns one :class:`RawRecord` into a ``ParsedMovement``,
``ParsedPosition``, ``ParsedCashLine`` or ``ParsedPrice``; a row that the profile classifies as
``ignore`` gives a :class:`ParsedIgnored` (its amount and balance still count for balance checks)
and an invalid row gives a :class:`RowIssue` (code, sheet and row, field) that never contains cell
contents. ``RowParser.parse_row`` additionally returns the row's warnings.

Pure: no database, no network and nothing is logged. An unknown type text is carried only by
:class:`TypeIssue.text` (``repr=False``) so that the preview can list it; callers must not log it.

Conventions that the shared dataclasses cannot express:

* ``currency == ""`` means "not in the file": the importer uses the account's currency.
* ``dedupe_key`` is a *fingerprint* (SHA-256 hex of the canonical JSON ``[kind, *values]``); the
  final key adds the account and the ordinal (``batch.final_dedupe_key``).
* ``amount_base`` is stored with the sign of ``amount`` (the file gives it as a magnitude).
* ``price_currency`` is validated but not carried (``ParsedMovement`` has no field for it).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final

from app.core.types import MovementType
from app.imports.cells import cell_text, is_blank, need, valid_isin
from app.imports.extract import AMOUNT_INDICATOR, CASH_ROW, UNITS_INDICATOR
from app.imports.profile import ImportProfile
from app.imports.textnorm import normalize_text
from app.imports.types import (
    CellValue,
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    ParsedRow,
    RawRecord,
    RowIssue,
    SourceRef,
)
from app.imports.values import (
    SCALE_MONEY,
    SCALE_PRICE,
    SCALE_UNITS,
    CellError,
    DateFmt,
    NumFmt,
    clean_text,
    read_currency,
    read_date,
    read_number,
)

ZERO: Final = Decimal(0)
MAX_DESCRIPTION: Final = 500
MAX_COUNTERPARTY: Final = 120
MAX_EXTERNAL_ID: Final = 100
MAX_NAME: Final = 120
MAX_CODE: Final = 20
MAX_REF: Final = 100
_Q4: Final = Decimal(1).scaleb(-SCALE_MONEY)
_Q8: Final = Decimal(1).scaleb(-SCALE_UNITS)

MT = MovementType
_ID_FIELDS: Final = ("isin", "ticker", "other_code", "name")


# --------------------------------------------------------------------------- result types


@dataclass(frozen=True, slots=True)
class TypeIssue(RowIssue):
    """``E_UNKNOWN_TYPE``: also carries the unmatched text for the preview (never log it)."""

    text: str = field(default="", repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class ParsedIgnored:
    """A row classified ``ignore`` by ``types``. Amount and balance are kept for balance checks."""

    ref: SourceRef
    account_ref: str | None = None
    trade_date: date | None = None
    amount: Decimal | None = None
    balance: Decimal | None = None
    currency: str = ""  # from the currency column or constant; "" = the account's (N5)


@dataclass(frozen=True, slots=True)
class ParseOutcome:
    row: ParsedRow | ParsedIgnored | RowIssue
    warnings: tuple[RowIssue, ...] = ()


class _RowError(Exception):
    def __init__(self, code: str, field_: str | None) -> None:
        super().__init__(code)
        self.code = code
        self.field = field_


class _UnknownType(Exception):
    def __init__(self, source: str, text: str) -> None:
        super().__init__("E_UNKNOWN_TYPE")
        self.source = source
        self.text = text


# --------------------------------------------------------------------------- compiled profile

_ALIASES: Final[Mapping[str, tuple[MovementType, bool]]] = {
    **{t.value: (t, False) for t in MovementType},
    "fee_refund": (MT.FEE, True),
    "tax_refund": (MT.TAX, True),
}


@dataclass(frozen=True, slots=True)
class _Rule:
    source: str
    op: str
    text: str
    target: str


@dataclass(frozen=True, slots=True)
class _Indicator:
    positive: frozenset[str]
    negative: frozenset[str]


def _indicator(spec: object) -> _Indicator | None:
    if spec is None:
        return None
    return _Indicator(
        frozenset(normalize_text(v) for v in getattr(spec, "positive", ())),
        frozenset(normalize_text(v) for v in getattr(spec, "negative", ())),
    )


class _Compiled:
    """Everything of a profile that the parser needs, built once."""

    def __init__(self, p: ImportProfile, today: date) -> None:
        self.p = p
        self.kind = p.kind
        self.num = NumFmt.of(p.formats)
        self.dates = DateFmt.of(p.formats, today)
        self.amount_mode = p.amount_mode
        self.amount_invert = bool(p.amount and p.amount.invert)
        self.units_mode = p.units_mode
        self.units_invert = bool(p.units and p.units.invert)
        self.amount_ind = _indicator(p.amount.indicator if p.amount else None)
        self.units_ind = _indicator(p.units.indicator if p.units else None)
        self.types = p.types
        self.rules: tuple[_Rule, ...] = ()
        if p.types is not None:
            self.rules = tuple(
                _Rule(
                    r.source or p.types.source,
                    *next(
                        (op, normalize_text(getattr(r, op)))
                        for op in ("equals", "starts_with", "contains")
                        if getattr(r, op) is not None
                    ),
                    r.type,
                )
                for r in p.types.rules
            )
        self.mapped = frozenset(p.available_fields())
        self.dedupe: tuple[str, ...] | None = p.dedupe
        self.default_dedupe: tuple[str, ...]
        if p.kind == "cash":
            self.default_dedupe = ("date", "amount", "balance", "description")
        else:
            self.default_dedupe = (
                "date", "type", "isin", "ticker", "other_code", "name", "units", "amount",
                "description",
            )  # fmt: skip
        self.use_external_id = p.dedupe is None and "external_id" in self.mapped


# --------------------------------------------------------------------------- row context


class _Ctx:
    """Reads the fields of one record and collects its warnings."""

    def __init__(self, rec: RawRecord, comp: _Compiled) -> None:
        self.rec = rec
        self.c = comp
        self.warnings: list[RowIssue] = []
        self._cache: dict[str, object] = {}

    # -- raw access
    def raw(self, name: str) -> CellValue:
        v = self.rec.fields.get(name)
        if is_blank(v):
            v = self.rec.metadata.get(name)
            if is_blank(v):
                return None
        return v

    def in_record(self, name: str) -> bool:
        return not is_blank(self.rec.fields.get(name))

    def warn(self, code: str, name: str | None) -> None:
        self.warnings.append(RowIssue(self.rec.ref, code, name, "warning"))

    # -- typed readers (cached: dedupe values reuse them)
    def _read[T](self, name: str, reader: Callable[[CellValue], T]) -> T:
        if name in self._cache:
            return self._cache[name]  # type: ignore[return-value]
        try:
            value = reader(self.raw(name))
        except CellError as exc:
            raise _RowError(exc.code, name) from None
        self._cache[name] = value
        return value

    def number(self, name: str, scale: int = SCALE_MONEY) -> Decimal | None:
        return self._read(name, lambda v: read_number(v, self.c.num, scale))

    def day(self, name: str, limit: str = "general") -> date | None:
        return self._read(name, lambda v: read_date(v, self.c.dates, limit=limit))

    def currency(self, name: str) -> str | None:
        return self._read(name, read_currency)

    def text(self, name: str, max_len: int, *, mask: bool = False) -> str | None:
        def reader(v: CellValue) -> str | None:
            cleaned = clean_text(v, max_len, mask_iban=mask)
            if cleaned is None:
                return None
            if cleaned.truncated:
                self.warn("W_TEXT_TRUNCATED", name)
            if cleaned.bidi:
                self.warn("W_BIDI_CHARS", name)
            return cleaned.text

        return self._read(name, reader)

    def instrument(self) -> InstrumentKey | None:
        def reader(_: CellValue) -> InstrumentKey | None:
            isin = self._code("isin")
            ticker = self._code("ticker")
            other = self._code("other_code")
            name = self.text("name", MAX_NAME)
            if not (isin or ticker or other or name):
                return None
            return InstrumentKey(isin, ticker, other, name)

        return self._read("$instrument", reader)

    def _code(self, name: str) -> str | None:
        raw = cell_text(self.raw(name)).strip()
        if not raw:
            return None
        if name == "isin":
            code = raw.upper()
            if not valid_isin(code):
                raise _RowError("E_ISIN", name)
            return code
        cleaned = clean_text(raw, MAX_CODE + 1)
        if cleaned is None or len(cleaned.text) > MAX_CODE:
            raise _RowError("E_RANGE", name)
        return cleaned.text


# --------------------------------------------------------------------------- type classification


def _match_rule(rule: _Rule, text: str) -> bool:
    if rule.op == "equals":
        return text == rule.text
    if rule.op == "starts_with":
        return text.startswith(rule.text)
    return rule.text in text


@dataclass(frozen=True, slots=True)
class _Class:
    kind: str  # "type" | "ignore" | "by_sign"
    mtype: MovementType | None = None
    refund: bool = False


def _target(name: str) -> _Class:
    if name == "ignore":
        return _Class("ignore")
    if name == "by_sign":
        return _Class("by_sign")
    mtype, refund = _ALIASES[name]
    return _Class("type", mtype, refund)


def _classify(ctx: _Ctx) -> _Class:
    comp = ctx.c
    types = comp.types
    if types is None:
        return _Class("by_sign")  # cash without ``types``
    cache: dict[str, str] = {}
    for rule in comp.rules:
        if rule.source not in cache:
            cache[rule.source] = normalize_text(cell_text(ctx.raw(rule.source)))
        if cache[rule.source] and _match_rule(rule, cache[rule.source]):
            return _target(rule.target)
    source = types.source
    if source not in cache:
        cache[source] = normalize_text(cell_text(ctx.raw(source)))
    if types.otherwise == "error":
        if not cache[source]:
            raise _RowError("E_REQUIRED", source)
        shown = clean_text(ctx.raw(source), 200)
        raise _UnknownType(source, shown.text if shown else "")
    return _target(types.otherwise)


# --------------------------------------------------------------------------- amounts and units


def _sign_of(text: str, ind: _Indicator, name: str) -> int:
    norm = normalize_text(text)
    if norm in ind.positive:
        return 1
    if norm in ind.negative:
        return -1
    raise _RowError("E_INDICATOR", name)


def _raw_amount(ctx: _Ctx) -> Decimal | None:
    """The file amount as the profile mode reads it: signed unless mode ``by_type``.

    ``by_type`` gives a magnitude; the other modes give the signed amount from the account's
    point of view. ``None`` if the cells are empty.
    """
    comp = ctx.c
    mode = comp.amount_mode
    if mode == "debit_credit":
        debit = ctx.number("debit")
        credit = ctx.number("credit")
        if debit is None and credit is None:
            return None
        if (debit is not None and debit < 0) or (credit is not None and credit < 0):
            raise _RowError("E_SIGN", "debit" if debit is not None and debit < 0 else "credit")
        if debit and credit:
            raise _RowError("E_DEBIT_CREDIT_BOTH", "debit")
        return (credit or ZERO) - (debit or ZERO)
    value = ctx.number("amount")
    if value is None:
        return None
    if mode == "signed":
        return -value if comp.amount_invert else value
    if mode == "indicator":
        text = cell_text(ctx.rec.fields.get(AMOUNT_INDICATOR))
        return abs(value) * _sign_of(text, need(comp.amount_ind), "amount")
    return abs(value)  # by_type


def _amount_for_type(
    value: Decimal, *, by_type: bool, mtype: MovementType, refund: bool, has_units: bool
) -> Decimal:
    """Apply the sign rules of IMPORT_PROFILES 11 / SPEC 4.3 to a cash amount."""
    mag = abs(value)
    if mtype is MT.ADJUSTMENT:
        if by_type:
            raise _RowError("E_SIGN_REQUIRED", "amount")
        return value
    if mtype in (MT.BUY, MT.SELL):
        want = -mag if mtype is MT.BUY else mag
        if by_type:
            return want
        if (value > 0) if mtype is MT.BUY else (value < 0):
            raise _RowError("E_SIGN_MISMATCH", "amount")
        return value
    if mtype in (MT.FEE, MT.TAX) and not refund:
        if by_type:
            return -mag
        if has_units:
            if value > 0:
                raise _RowError("E_SIGN_MISMATCH", "amount")
            return value
        if value == 0:
            raise _RowError("E_ZERO_AMOUNT", "amount")
        return value  # positive = refund (SPEC 4.3)
    positive = mtype in (MT.CONTRIBUTION, MT.DIVIDEND, MT.INTEREST, MT.TRANSFER_IN) or refund
    want = mag if positive else -mag
    if by_type:
        if want == 0:
            raise _RowError("E_ZERO_AMOUNT", "amount")
        return want
    if value == 0:
        raise _RowError("E_ZERO_AMOUNT", "amount")
    if (value > 0) != positive:
        raise _RowError("E_SIGN_MISMATCH", "amount")
    return value


_UNIT_SIGN: Final[Mapping[MovementType, int]] = {
    MT.BUY: 1, MT.TRANSFER_IN: 1, MT.SELL: -1, MT.TRANSFER_OUT: -1, MT.FEE: -1, MT.TAX: -1,
}  # fmt: skip
_NO_UNITS: Final = frozenset({MT.CONTRIBUTION, MT.WITHDRAWAL, MT.DIVIDEND, MT.INTEREST})
_NEEDS_UNITS: Final = frozenset({MT.BUY, MT.SELL})


def _units(ctx: _Ctx, mtype: MovementType) -> Decimal | None:
    """Signed units for a movement of ``mtype`` (``None`` if the type admits none or empty)."""
    comp = ctx.c
    raw = ctx.number("units", SCALE_UNITS)
    if raw is None:
        return None
    if mtype in _NO_UNITS:
        if ctx.in_record("units"):
            ctx.warn("W_FIELD_IGNORED", "units")
        return None
    mode = comp.units_mode
    if mode == "by_type":
        if mtype is MT.ADJUSTMENT:
            if raw:
                raise _RowError("E_SIGN_REQUIRED", "units")
            return None
        return abs(raw) * _UNIT_SIGN[mtype]
    if mode == "indicator":
        text = cell_text(ctx.rec.fields.get(UNITS_INDICATOR))
        value = abs(raw) * _sign_of(text, need(comp.units_ind), "units")
    else:
        value = -raw if comp.units_invert else raw
    if mtype is MT.ADJUSTMENT:
        return value or None
    if value == 0:
        if mtype in (MT.FEE, MT.TAX):
            return None
        raise _RowError("E_SIGN_MISMATCH", "units")
    if (value > 0) != (_UNIT_SIGN[mtype] > 0):
        raise _RowError("E_SIGN_MISMATCH", "units")
    return value


# --------------------------------------------------------------------------- dedupe


def _norm_value(value: object, scale: int | None) -> object:
    if value is None:
        return None
    if isinstance(value, Decimal):
        step = Decimal(1).scaleb(-(scale or SCALE_MONEY))
        return format(value.quantize(step, ROUND_HALF_EVEN), "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, MovementType):
        return value.value
    if isinstance(value, str):
        return normalize_text(value) or None
    return str(value)


_DEDUPE_NUMERIC: Final[Mapping[str, int]] = {
    "units": SCALE_UNITS, "price": SCALE_PRICE, "amount": SCALE_MONEY, "debit": SCALE_MONEY,
    "credit": SCALE_MONEY, "amount_base": SCALE_MONEY, "fee": SCALE_MONEY, "tax": SCALE_MONEY,
    "value": SCALE_MONEY, "cost": SCALE_MONEY, "balance": SCALE_MONEY,
}  # fmt: skip
_DEDUPE_DATES: Final = frozenset({"date", "value_date", "as_of", "price_date"})


def fingerprint(kind: str, values: list[object]) -> str:
    """SHA-256 (hex, 64 characters) of the canonical JSON ``[kind, *values]``."""
    payload = json.dumps([kind, *values], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _dedupe_key(ctx: _Ctx, final: Mapping[str, object]) -> str:
    comp = ctx.c
    names: tuple[str, ...]
    if comp.dedupe is not None:
        names = comp.dedupe
    elif comp.use_external_id and ctx.raw("external_id") is not None:
        names = ("external_id",)
    else:
        names = comp.default_dedupe
    values: list[object] = []
    for name in names:
        if name in final:
            value = final[name]
        elif name in _DEDUPE_DATES:
            value = ctx.day(name) if name in comp.mapped else None
        elif name in _DEDUPE_NUMERIC:
            value = ctx.number(name, _DEDUPE_NUMERIC[name]) if name in comp.mapped else None
        elif name in comp.mapped:
            value = cell_text(ctx.raw(name))
        else:
            value = None
        values.append(_norm_value(value, _DEDUPE_NUMERIC.get(name)))
    return fingerprint(comp.kind, values)


# --------------------------------------------------------------------------- the parser


class RowParser:
    """Interprets rows. ``today`` fixes "today" (the configured time zone's date) for ranges.

    ``default_as_of`` is the user's date for ``positions`` files that carry none. Instances cache
    the compiled profile (one entry), so reuse one parser for a whole file.
    """

    def __init__(self, today: date | None = None, default_as_of: date | None = None) -> None:
        self.today = today if today is not None else date.today()  # noqa: DTZ011
        self.default_as_of = default_as_of
        self._compiled: _Compiled | None = None

    def _comp(self, profile: ImportProfile) -> _Compiled:
        if self._compiled is None or self._compiled.p is not profile:
            self._compiled = _Compiled(profile, self.today)
        return self._compiled

    def parse(
        self, record: RawRecord, profile: ImportProfile
    ) -> ParsedMovement | ParsedPosition | ParsedCashLine | ParsedPrice | ParsedIgnored | RowIssue:
        return self.parse_row(record, profile).row

    def parse_row(self, record: RawRecord, profile: ImportProfile) -> ParseOutcome:
        comp = self._comp(profile)
        ctx = _Ctx(record, comp)
        try:
            if comp.kind == "positions":
                row: ParsedRow | ParsedIgnored = self._position(ctx)
            elif comp.kind == "prices":
                row = self._price(ctx)
            else:
                row = self._line(ctx)
        except _UnknownType as exc:
            return ParseOutcome(
                TypeIssue(record.ref, "E_UNKNOWN_TYPE", exc.source, "error", exc.text),
                tuple(ctx.warnings),
            )
        except _RowError as exc:
            return ParseOutcome(
                RowIssue(record.ref, exc.code, exc.field, "error"), tuple(ctx.warnings)
            )
        return ParseOutcome(row, tuple(ctx.warnings))

    # ------------------------------------------------------------------ prices and positions

    def _price(self, ctx: _Ctx) -> ParsedPrice:
        on = ctx.day("date", "past")
        if on is None:
            raise _RowError("E_REQUIRED", "date")
        price = ctx.number("price", SCALE_PRICE)
        if price is None:
            raise _RowError("E_REQUIRED", "price")
        if price <= 0:
            raise _RowError("E_RANGE", "price")
        instrument = ctx.instrument()
        if instrument is None:
            if ctx.c.p.names_instrument:
                raise _RowError("E_REQUIRED", "isin")
            instrument = InstrumentKey()  # the instrument is the one of the screen (16.4.9)
        return ParsedPrice(ctx.rec.ref, instrument, on, price, ctx.currency("currency"))

    def _position(self, ctx: _Ctx) -> ParsedPosition:
        as_of = ctx.day("as_of", "operation")
        if as_of is None:
            as_of = self.default_as_of
        if as_of is None:
            raise _RowError("E_REQUIRED", "as_of")
        cash_row = ctx.rec.fields.get(CASH_ROW) is True
        instrument = None if cash_row else ctx.instrument()
        if instrument is None and not cash_row:
            raise _RowError("E_REQUIRED", "isin")
        units = ctx.number("units", SCALE_UNITS)
        if units is not None and units < 0:
            raise _RowError("E_SIGN", "units")
        value = ctx.number("value")
        if units is None and value is None:
            raise _RowError("E_REQUIRED", "units")
        price = ctx.number("price", SCALE_PRICE)
        if price is not None and price <= 0:
            raise _RowError("E_RANGE", "price")
        price_date = ctx.day("price_date")
        ctx.currency("price_currency")
        cost = ctx.number("cost")
        if not cash_row:  # only a cash line can be negative (an overdraft)
            if value is not None and value < 0:
                raise _RowError("E_SIGN", "value")
            if cost is not None and cost < 0:
                raise _RowError("E_SIGN", "cost")
        currency = ctx.currency("currency") or ""
        account = ctx.text("account_ref", MAX_REF)
        return ParsedPosition(
            ctx.rec.ref, account, as_of, instrument, units, price, price_date, value, cost, currency
        )

    # ------------------------------------------------------------------ transactions and cash

    def _line(self, ctx: _Ctx) -> ParsedMovement | ParsedCashLine | ParsedIgnored:
        comp = ctx.c
        cash = comp.kind == "cash"
        day = ctx.day("date", "operation")
        if day is None:
            raise _RowError("E_REQUIRED", "date")
        cls = _classify(ctx)
        if cls.kind == "ignore":
            return self._ignored(ctx, day)
        raw_amount = _raw_amount(ctx)
        by_type = comp.amount_mode == "by_type"
        mtype: MovementType
        refund = cls.refund
        if cls.kind == "by_sign":
            if raw_amount is None:
                raise _RowError("E_REQUIRED", "amount")
            if raw_amount == 0:
                raise _RowError("E_ZERO_AMOUNT", "amount")
            mtype = MT.CONTRIBUTION if raw_amount > 0 else MT.WITHDRAWAL
        else:
            mtype = need(cls.mtype)
        value_date = ctx.day("value_date")
        description = ctx.text("description", MAX_DESCRIPTION, mask=True)
        counterparty = ctx.text("counterparty", MAX_COUNTERPARTY, mask=True)
        external_id = ctx.text("external_id", MAX_EXTERNAL_ID)
        account = ctx.text("account_ref", MAX_REF)
        currency = ctx.currency("currency") or ""
        ctx.currency("price_currency")
        if mtype is MT.ADJUSTMENT and description is None:
            raise _RowError("E_REQUIRED", "description")
        if cash:
            amount = self._cash_amount(raw_amount, by_type, mtype, refund)
            balance = ctx.number("balance")
            key = _dedupe_key(
                ctx,
                {"date": day, "type": mtype, "amount": amount, "description": description,
                 "balance": balance, "external_id": external_id},
            )  # fmt: skip
            return ParsedCashLine(
                ctx.rec.ref, account, mtype, day, value_date, amount, currency, balance,
                description, counterparty, external_id, key, None, cls.kind == "by_sign",
            )  # fmt: skip
        return self._movement(
            ctx, day, mtype, refund, raw_amount, by_type, value_date, description, counterparty,
            external_id, account, currency,
        )  # fmt: skip

    def _cash_amount(
        self, raw: Decimal | None, by_type: bool, mtype: MovementType, refund: bool
    ) -> Decimal:
        if raw is None:
            raise _RowError("E_REQUIRED", "amount")
        return _amount_for_type(raw, by_type=by_type, mtype=mtype, refund=refund, has_units=False)

    def _ignored(self, ctx: _Ctx, day: date) -> ParsedIgnored:
        amount: Decimal | None = None
        balance: Decimal | None = None
        currency = ""
        if ctx.c.kind == "cash":
            try:
                amount = _raw_amount(ctx) if ctx.c.amount_mode != "by_type" else None
                balance = ctx.number("balance")
                currency = ctx.currency("currency") or ""
            except _RowError:
                amount = balance = None
        return ParsedIgnored(
            ctx.rec.ref, ctx.text("account_ref", MAX_REF), day, amount, balance, currency
        )

    def _movement(
        self,
        ctx: _Ctx,
        day: date,
        mtype: MovementType,
        refund: bool,
        raw_amount: Decimal | None,
        by_type: bool,
        value_date: date | None,
        description: str | None,
        counterparty: str | None,
        external_id: str | None,
        account: str | None,
        currency: str,
    ) -> ParsedMovement:
        keep_instrument = mtype not in (MT.CONTRIBUTION, MT.WITHDRAWAL)
        instrument = ctx.instrument() if keep_instrument else None
        if not keep_instrument and any(ctx.in_record(f) for f in _ID_FIELDS):
            ctx.warn("W_FIELD_IGNORED", "isin")
        if mtype in (MT.BUY, MT.SELL, MT.DIVIDEND) and instrument is None:
            raise _RowError("E_REQUIRED", "isin")
        units = _units(ctx, mtype)
        if mtype in _NEEDS_UNITS and units is None:
            raise _RowError("E_REQUIRED", "units")
        transfer = mtype in (MT.TRANSFER_IN, MT.TRANSFER_OUT)
        securities = transfer and instrument is not None
        if transfer and instrument is None and units is not None:
            raise _RowError("E_REQUIRED", "isin")
        if securities and units is None:
            raise _RowError("E_REQUIRED", "units")
        price = ctx.number("price", SCALE_PRICE)
        if price is not None and price <= 0:
            raise _RowError("E_RANGE", "price")
        if price is not None and mtype in (
            MT.CONTRIBUTION, MT.WITHDRAWAL, MT.DIVIDEND, MT.INTEREST, MT.FEE, MT.TAX,
        ):  # fmt: skip
            if ctx.in_record("price"):
                ctx.warn("W_FIELD_IGNORED", "price")
            price = None
        fee = ctx.number("fee")
        tax = ctx.number("tax")
        amount: Decimal
        transfer_value: Decimal | None = None
        if securities:
            # The file amount is the market value; the movement keeps amount 0 (IMPORT_PROFILES 9).
            market = abs(raw_amount) if raw_amount is not None else None
            if price is None and market is not None and units:
                price = (market / abs(units)).quantize(_Q8, ROUND_HALF_EVEN)
                if price <= 0:
                    price = None
            amount = ZERO
            if market is not None:  # the value the file declares (SPEC 6.8.2)
                transfer_value = market.quantize(_Q4, ROUND_HALF_EVEN) or None
        else:
            if raw_amount is None:
                if units and price and mtype in (MT.BUY, MT.SELL):
                    raw_amount = (abs(units) * price).quantize(_Q4, ROUND_HALF_EVEN)
                    by_type = True
                    ctx.warn("W_AMOUNT_COMPUTED", "amount")
                elif mtype is MT.ADJUSTMENT and units:
                    raw_amount, by_type = ZERO, False
                else:
                    raise _RowError("E_REQUIRED", "amount")
            amount = _amount_for_type(
                raw_amount, by_type=by_type, mtype=mtype, refund=refund, has_units=bool(units)
            )
        amount_base = ctx.number("amount_base")
        if amount_base is not None:
            magnitude = abs(amount_base)
            amount_base = -magnitude if amount < 0 else magnitude
            if securities:
                amount_base = None
        transfer_ref = ctx.text("transfer_ref", MAX_EXTERNAL_ID)
        key = _dedupe_key(
            ctx,
            {
                "date": day, "type": mtype, "amount": amount, "units": units, "price": price,
                "description": description, "external_id": external_id,
                "isin": instrument.isin if instrument else None,
                "ticker": instrument.ticker if instrument else None,
                "other_code": instrument.other_code if instrument else None,
                "name": instrument.name if instrument else None,
            },
        )  # fmt: skip
        return ParsedMovement(
            ctx.rec.ref, account, mtype, day, value_date, instrument, units, price, amount,
            currency, amount_base, abs(fee) if fee is not None else None,
            abs(tax) if tax is not None else None, description, counterparty, external_id,
            transfer_ref, key, transfer_value=transfer_value,
        )  # fmt: skip


def unknown_type_texts(items: list[RowIssue] | tuple[RowIssue, ...]) -> list[str]:
    """Distinct unmatched type texts of a batch, in order, for the preview (never log them)."""
    seen: dict[str, None] = {}
    for item in items:
        if isinstance(item, TypeIssue) and item.text:
            seen.setdefault(item.text, None)
    return list(seen)


__all__ = [
    "ParseOutcome",
    "ParsedIgnored",
    "RowParser",
    "TypeIssue",
    "fingerprint",
    "unknown_type_texts",
]
