"""Row parser: formats, signs, types, scales, ranges, dedupe and the kinds (IMPORT_PROFILES 9-14)."""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal as Dec

import pytest

from app.core.types import MovementType as MT
from app.imports.cells import find_isin, valid_isin
from app.imports.extract import AMOUNT_INDICATOR, CASH_ROW, UNITS_INDICATOR
from app.imports.parse import (
    ParsedIgnored,
    RowParser,
    TypeIssue,
    fingerprint,
    unknown_type_texts,
)
from app.imports.types import (
    CellValue,
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    RawRecord,
    RowIssue,
    SourceRef,
)
from app.imports.values import CellError, DateFmt, NumFmt, read_date, read_number
from tests.imports.pipeline import TODAY, prof
from tests.imports.test_personal import make_iban

ISIN = "QZ0000000017"


def mk(
    columns: str,
    *,
    kind: str = "transactions",
    formats: str = "",
    extra: str = "",
    types: str | None = None,
    table: str = "{header: {row: 1}}",
) -> str:
    if types is None and kind == "transactions":
        types = (
            "types:\n  rules:\n"
            '    - {equals: "B", type: buy}\n    - {equals: "S", type: sell}\n'
            '    - {equals: "C", type: contribution}\n    - {equals: "W", type: withdrawal}\n'
            '    - {equals: "D", type: dividend}\n    - {equals: "F", type: fee}\n'
            '    - {equals: "FR", type: fee_refund}\n    - {equals: "T", type: tax}\n'
            '    - {equals: "TR", type: tax_refund}\n    - {equals: "I", type: interest}\n'
            '    - {equals: "TI", type: transfer_in}\n    - {equals: "TO", type: transfer_out}\n'
            '    - {equals: "A", type: adjustment}\n    - {equals: "X", type: ignore}\n'
        )
    return (
        f"schema: 1\nname: Invented\nkind: {kind}\nfile: {{type: csv}}\ntable: {table}\n"
        f"columns:\n{columns}\n{formats}\n{extra}\n{types or ''}"
    )


TXN_COLS = """\
  date: "d"
  type: "t"
  isin: "i"
  units: "u"
  price: "p"
  amount: "a"
  currency: "c"
  description: "x"
"""
TXN = prof(mk(TXN_COLS))


def rec(
    fields: dict[str, CellValue], meta: dict[str, CellValue] | None = None, row: int = 3
) -> RawRecord:
    return RawRecord(SourceRef(1, row, None), fields, meta or {})


def parse(r: RawRecord, p=TXN):
    return RowParser(today=TODAY).parse(r, p)


def txn(**kw: CellValue) -> RawRecord:
    base: dict[str, CellValue] = {"d": None}
    fields = {"date": "2025-03-03", "type": "B", "isin": ISIN, "units": "10", "amount": "100"}
    fields.update({k: v for k, v in kw.items()})
    del base
    return rec(fields)


def ok_movement(r: RawRecord, p=TXN) -> ParsedMovement:
    out = parse(r, p)
    assert isinstance(out, ParsedMovement), out
    return out


def issue(r: RawRecord, p=TXN) -> RowIssue:
    out = parse(r, p)
    assert isinstance(out, RowIssue), out
    return out


# --------------------------------------------------------------------------- numbers


FMT_ES = NumFmt.of(prof(mk(TXN_COLS, formats="formats: {decimal: ',', thousands: '.'}")).formats)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.234,50", Dec("1234.50")),
        ("-1.234,5", Dec("-1234.5")),
        ("+12", Dec("12")),
        ("\u2212 3,10".replace(" ", ""), Dec("-3.10")),
        ("999.999.999,0001", Dec("999999999.0001")),
        ("0,5", Dec("0.5")),
        (",5", Dec("0.5")),
        ("  7  ", Dec("7")),
        ("", None),
    ],
)
def test_numbers_decimal_comma_thousands_dot(text: str, expected: Dec | None) -> None:
    assert read_number(text, FMT_ES, 4) == expected


@pytest.mark.parametrize(
    "text",
    ["1.23,50", "12.34", "1.2345,5", ".234,5", "1,5,5", "1e5", "NaN", "Infinity", "1 000", "--1",
     "1,23.4", "abc", "1.234.5", "٣"],
)  # fmt: skip
def test_numbers_rejected(text: str) -> None:
    with pytest.raises(CellError) as exc:
        read_number(text, FMT_ES, 4)
    assert exc.value.code == "E_NUMBER"


def test_number_scale_range_and_native_numbers() -> None:
    with pytest.raises(CellError) as exc:
        read_number("1,23456", FMT_ES, 4)
    assert exc.value.code == "E_SCALE"
    assert read_number("1,230000", FMT_ES, 4) == Dec("1.23")  # harmless trailing zeros
    with pytest.raises(CellError) as exc2:
        read_number("1.000.000.000.000.000", FMT_ES, 4)
    assert exc2.value.code == "E_RANGE"
    assert read_number(Dec("1234.5"), FMT_ES, 4) == Dec("1234.5")  # native: no separators applied
    assert read_number(Dec("1E+3"), FMT_ES, 4) == Dec("1000")
    for bad in (True, date(2025, 1, 1), Dec("1E+400"), Dec("NaN"), Dec("1E-40")):
        with pytest.raises(CellError):
            read_number(bad, FMT_ES, 4)  # type: ignore[arg-type]
    with pytest.raises(CellError):
        read_number("1" * 19, NumFmt.of(TXN.formats), 4)


def test_parentheses_trailing_minus_strip_and_empty_values() -> None:
    p = prof(
        mk(
            TXN_COLS,
            formats='formats: {negative: [parentheses, trailing_minus], strip: ["EUR", "%"], '
            'thousands: ",", empty_values: ["-", "n/a"]}',
        )
    )
    f = NumFmt.of(p.formats)
    assert read_number("(1,234.50)", f, 4) == Dec("-1234.50")
    assert read_number("12.5-", f, 4) == Dec("-12.5")
    assert read_number("12.5 EUR", f, 4) == Dec("12.5")
    assert read_number("3 %", f, 4) == Dec("3")
    assert read_number(" - ", f, 4) is None and read_number("N/A", f, 4) is None
    assert read_number("EUR", f, 4) is None
    with pytest.raises(CellError):
        read_number("-5", f, 4)  # leading minus is not enabled in this profile
    spaces = NumFmt.of(prof(mk(TXN_COLS, formats='formats: {thousands: " "}')).formats)
    assert read_number("1\u00a0234\u202f567.5", spaces, 4) == Dec("1234567.5")
    quote = NumFmt.of(prof(mk(TXN_COLS, formats='formats: {thousands: "\'"}')).formats)
    assert read_number("1'234.5", quote, 4) == Dec("1234.5")


# --------------------------------------------------------------------------- dates


def dfmt(text: str, today: date = TODAY) -> DateFmt:
    return DateFmt.of(prof(mk(TXN_COLS, formats=text)).formats, today)


def test_spanish_month_names_do_not_depend_on_the_locale() -> None:
    f = dfmt('formats: {date: ["%d %b %Y", "%d.%B.%Y"], month_names: es}')
    assert read_date("5 ene 2025", f) == date(2025, 1, 5)
    assert read_date("05 DIC 2024", f) == date(2024, 12, 5)
    assert read_date("15 sept 2024", f) == date(2024, 9, 15)
    assert read_date("1\u00a0abr  2025", f) == date(2025, 4, 1)
    with pytest.raises(CellError):
        read_date("5 jan 2025", f)  # English abbreviation under month_names: es
    en = dfmt('formats: {date: ["%b %d, %Y"], month_names: en}')
    assert read_date("Mar 03, 2025", en) == date(2025, 3, 3)
    full = dfmt('formats: {date: ["%d %B %Y"], month_names: es}')
    assert read_date("3 febrero 2025", full) == date(2025, 2, 3)
    assert read_date("3.Marzo.2025", f) == date(2025, 3, 3)


def test_date_formats_in_order_two_digit_years_and_time_dropped() -> None:
    f = dfmt('formats: {date: ["%d/%m/%Y %H:%M", "%d/%m/%y", "%Y%m%d", "%Y-%m-%dT%H:%M:%S"]}')
    assert read_date("03/04/2025 13:45", f) == date(2025, 4, 3)
    assert read_date("03/04/69", f) == date(1969, 4, 3)
    assert read_date("03/04/25", f) == date(2025, 4, 3)
    assert read_date("20250403", f) == date(2025, 4, 3)
    assert read_date("2025-04-03T10:00:00", f) == date(2025, 4, 3)
    for bad in ("31/02/2025", "03/04/2025 25:00", "2025-04-03", "", "abc", "3/4/2025 x"):
        if bad == "":
            assert read_date(bad, f) is None
            continue
        with pytest.raises(CellError) as exc:
            read_date(bad, f)
        assert exc.value.code == "E_DATE"


def test_native_dates_serials_and_ranges() -> None:
    f = dfmt("formats: {date: ['%Y-%m-%d']}")
    assert read_date(date(2025, 1, 2), f) == date(2025, 1, 2)
    assert read_date(datetime(2025, 1, 2, 10, 30), f) == date(2025, 1, 2)
    with pytest.raises(CellError) as exc:
        read_date(Dec("45000"), f)
    assert exc.value.code == "E_DATE"
    serial = dfmt("formats: {date: ['%Y-%m-%d'], excel_serial_dates: true}")
    assert read_date(Dec("45000"), serial) == date(2023, 3, 15)
    with pytest.raises(CellError):
        read_date(Dec("0.5"), serial)
    # Range: 1900-01-01 to today + 1 year; operations to today + 7 days; prices not after today.
    assert read_date("1900-01-01", f) == date(1900, 1, 1)
    with pytest.raises(CellError) as exc2:
        read_date("1899-12-31", f)
    assert exc2.value.code == "E_DATE_RANGE"
    assert read_date("2027-12-20", f) == date(2027, 12, 20)
    with pytest.raises(CellError):
        read_date("2027-12-21", f)
    assert read_date("2026-12-27", f, limit="operation") == date(2026, 12, 27)
    with pytest.raises(CellError):
        read_date("2026-12-28", f, limit="operation")
    with pytest.raises(CellError):
        read_date("2026-12-21", f, limit="past")
    leap = dfmt("formats: {date: ['%Y-%m-%d']}", date(2028, 2, 29))
    assert read_date("2029-02-28", leap) == date(2029, 2, 28)


# --------------------------------------------------------------------------- amount modes


def test_by_type_signs_and_invert_with_signed() -> None:
    buy = ok_movement(txn(type="B", amount="-100"))  # by_type takes the magnitude
    assert (buy.type, buy.amount, buy.units) == (MT.BUY, Dec("-100"), Dec("10"))
    sell = ok_movement(txn(type="S", amount="100", units="10"))
    assert (sell.amount, sell.units) == (Dec("100"), Dec("-10"))
    assert ok_movement(txn(type="C", isin=None, units=None)).amount == Dec("100")
    assert ok_movement(txn(type="W", isin=None, units=None)).amount == Dec("-100")
    assert ok_movement(txn(type="F", isin=None, units=None)).amount == Dec("-100")
    refund = ok_movement(txn(type="FR", isin=None, units=None))
    assert (refund.type, refund.amount) == (MT.FEE, Dec("100"))  # alias: fee with positive amount
    tax_refund = ok_movement(txn(type="TR", isin=None, units=None))
    assert (tax_refund.type, tax_refund.amount) == (MT.TAX, Dec("100"))
    assert ok_movement(txn(type="T", isin=None, units=None)).amount == Dec("-100")
    assert ok_movement(txn(type="D", units=None)).amount == Dec("100")
    assert ok_movement(txn(type="I", isin=None, units=None)).amount == Dec("100")
    assert issue(txn(type="A", description="fix")).code == "E_SIGN_REQUIRED"
    assert issue(txn(type="C", isin=None, units=None, amount="0")).code == "E_ZERO_AMOUNT"


def test_signed_mode_invert_and_sign_mismatch() -> None:
    signed = prof(mk(TXN_COLS, extra="amount: {mode: signed}\nunits: {mode: signed}"))
    assert ok_movement(txn(type="B", amount="-100"), signed).amount == Dec("-100")
    assert issue(txn(type="B", amount="100"), signed).code == "E_SIGN_MISMATCH"
    assert issue(txn(type="S", amount="-1", units="-10"), signed).code == "E_SIGN_MISMATCH"
    assert issue(txn(type="B", units="-10", amount="-5"), signed).code == "E_SIGN_MISMATCH"
    assert ok_movement(
        txn(type="A", amount="-7", units=None, description="fix"), signed
    ).amount == Dec("-7")
    assert issue(txn(type="A", amount="-7", units=None), signed).code == "E_REQUIRED"  # description
    inv = prof(
        mk(
            TXN_COLS,
            extra="amount: {mode: signed, invert: true}\nunits: {mode: signed, invert: true}",
        )
    )
    got = ok_movement(txn(type="B", amount="100", units="-10"), inv)
    assert (got.amount, got.units) == (Dec("-100"), Dec("10"))
    # fee in signed mode: negative is a charge, positive a refund; with units it must be <= 0
    assert ok_movement(txn(type="F", isin=None, units=None, amount="5"), signed).amount == Dec("5")
    assert issue(txn(type="F", units="-1", amount="5"), signed).code == "E_SIGN_MISMATCH"
    assert (
        issue(txn(type="FR", isin=None, units=None, amount="-5"), signed).code == "E_SIGN_MISMATCH"
    )
    assert issue(txn(type="F", isin=None, units=None, amount="0"), signed).code == "E_ZERO_AMOUNT"


def test_indicator_modes_and_unknown_indicator() -> None:
    p = prof(
        mk(
            TXN_COLS,
            extra='amount: {mode: indicator, indicator: {column: "s", positive: ["C"], negative: ["D"]}}',
        )
    )
    assert ok_movement(txn(type="B", amount="100", **{AMOUNT_INDICATOR: "d "}), p).amount == Dec(
        "-100"
    )
    assert ok_movement(txn(type="S", amount="100", **{AMOUNT_INDICATOR: "C"}), p).amount == Dec(
        "100"
    )
    assert (
        issue(txn(type="B", amount="100", **{AMOUNT_INDICATOR: "C"}), p).code == "E_SIGN_MISMATCH"
    )
    bad = issue(txn(type="B", amount="100", **{AMOUNT_INDICATOR: "?"}), p)
    assert (bad.code, bad.field) == ("E_INDICATOR", "amount")
    assert issue(txn(type="B", amount="100"), p).code == "E_INDICATOR"
    up = prof(
        mk(
            TXN_COLS,
            extra='units: {mode: indicator, indicator: {column: "us", positive: ["+"], negative: ["-"]}}',
        )
    )
    got = ok_movement(txn(type="S", units="4", **{UNITS_INDICATOR: "-"}), up)
    assert got.units == Dec("-4")
    assert issue(txn(type="S", units="4", **{UNITS_INDICATOR: "+"}), up).code == "E_SIGN_MISMATCH"


def test_debit_credit() -> None:
    cols = '  date: "d"\n  debit: "dr"\n  credit: "cr"\n  description: "x"\n'
    p = prof(
        mk(
            cols,
            kind="cash",
            extra="amount: {mode: debit_credit}",
            types="types: {otherwise: by_sign}",
        )
    )
    line = parse(rec({"date": "2025-03-03", "debit": "12.50"}), p)
    assert isinstance(line, ParsedCashLine) and line.amount == Dec("-12.50")
    assert line.type is MT.WITHDRAWAL
    credit = parse(rec({"date": "2025-03-03", "credit": "3"}), p)
    assert (
        isinstance(credit, ParsedCashLine)
        and credit.amount == Dec("3")
        and credit.type is MT.CONTRIBUTION
    )
    both = parse(rec({"date": "2025-03-03", "debit": "1", "credit": "2"}), p)
    assert isinstance(both, RowIssue) and both.code == "E_DEBIT_CREDIT_BOTH"
    zero = parse(rec({"date": "2025-03-03", "debit": "0", "credit": "0"}), p)
    assert isinstance(zero, RowIssue) and zero.code == "E_ZERO_AMOUNT"
    neither = parse(rec({"date": "2025-03-03"}), p)
    assert (
        isinstance(neither, RowIssue) and neither.code == "E_REQUIRED" and neither.field == "amount"
    )
    negative = parse(rec({"date": "2025-03-03", "debit": "-1"}), p)
    assert isinstance(negative, RowIssue) and negative.code == "E_SIGN"
    only_zero_debit = parse(rec({"date": "2025-03-03", "debit": "0", "credit": "5"}), p)
    assert isinstance(only_zero_debit, ParsedCashLine) and only_zero_debit.amount == Dec("5")


# --------------------------------------------------------------------------- units and fields


def test_units_required_zero_and_ignored_fields() -> None:
    assert issue(txn(type="B", units=None)).code == "E_REQUIRED"
    assert issue(txn(type="B", units=None)).field == "units"
    div = parse(txn(type="D", units="5"))
    assert isinstance(div, ParsedMovement) and div.units is None
    outcome = RowParser(today=TODAY).parse_row(txn(type="D", units="5"), TXN)
    assert [(w.code, w.field) for w in outcome.warnings] == [("W_FIELD_IGNORED", "units")]
    contribution = RowParser(today=TODAY).parse_row(txn(type="C", units=None), TXN)
    assert isinstance(contribution.row, ParsedMovement) and contribution.row.instrument is None
    assert [(w.code, w.field) for w in contribution.warnings] == [("W_FIELD_IGNORED", "isin")]
    assert issue(txn(type="B", isin=None)).field == "isin"
    assert issue(txn(type="D", isin=None, units=None)).code == "E_REQUIRED"
    fee_units = ok_movement(txn(type="F", units="2", amount="3"))
    assert (fee_units.units, fee_units.amount) == (Dec("-2"), Dec("-3"))
    price_dropped = RowParser(today=TODAY).parse_row(txn(type="D", units=None, price="3"), TXN)
    assert isinstance(price_dropped.row, ParsedMovement) and price_dropped.row.price is None
    assert [w.field for w in price_dropped.warnings] == ["price"]


def test_amount_computed_from_units_and_price() -> None:
    outcome = RowParser(today=TODAY).parse_row(
        txn(type="B", amount=None, price="1.5", units="3"), TXN
    )
    assert isinstance(outcome.row, ParsedMovement)
    assert outcome.row.amount == Dec("-4.5000")
    assert [w.code for w in outcome.warnings] == ["W_AMOUNT_COMPUTED"]
    assert issue(txn(type="C", isin=None, units=None, amount=None)).code == "E_REQUIRED"
    assert issue(txn(type="B", amount=None)).field == "amount"


def test_transfers_of_securities_use_the_amount_as_market_value() -> None:
    out = ok_movement(
        txn(type="TO", amount="1.440,00".replace(".", "").replace(",", "."), units="90")
    )
    assert (out.amount, out.units, out.price) == (Dec("0"), Dec("-90"), Dec("16"))
    given = ok_movement(
        txn(type="TI", amount="1440", units="90", price="15.5", transfer_ref=" R1 ")
    )
    assert (given.amount, given.units, given.price, given.transfer_ref) == (
        Dec("0"), Dec("90"), Dec("15.5"), "R1",
    )  # fmt: skip
    nothing = ok_movement(txn(type="TI", amount=None, units="90"))
    assert nothing.price is None
    assert issue(txn(type="TI", units=None)).code == "E_REQUIRED"
    assert issue(txn(type="TI", isin=None)).code == "E_REQUIRED"  # units without an instrument
    cash_out = ok_movement(txn(type="TO", isin=None, units=None, amount="40"))
    assert (cash_out.type, cash_out.amount, cash_out.instrument) == (
        MT.TRANSFER_OUT,
        Dec("-40"),
        None,
    )
    signed = prof(mk(TXN_COLS, extra="amount: {mode: signed}\nunits: {mode: signed}"))
    assert ok_movement(txn(type="TO", amount="-50", units="-9"), signed).amount == Dec("0")
    assert ok_movement(txn(type="TO", amount="50", units="-9"), signed).amount == Dec(
        "0"
    )  # no sign check
    assert issue(txn(type="TO", amount="50", units="9"), signed).code == "E_SIGN_MISMATCH"
    assert (
        issue(txn(type="TO", isin=None, units=None, amount="50"), signed).code == "E_SIGN_MISMATCH"
    )


def test_fee_tax_amount_base_currency_and_text_fields() -> None:
    cols = (
        TXN_COLS
        + '  fee: "fee"\n  tax: "tax"\n  amount_base: "ab"\n  counterparty: "cp"\n  external_id: "id"\n'
    )
    p = prof(mk(cols))
    row = ok_movement(
        txn(
            type="S",
            fee="-1.5",
            tax="2",
            amount_base="90",
            currency="€",
            counterparty="Shop",
            external_id=" R-9 ",
            description="a\nb\x07c\tz",
        ),
        p,
    )
    assert (row.fee, row.tax, row.amount_base, row.currency) == (
        Dec("1.5"),
        Dec("2"),
        Dec("90"),
        "EUR",
    )
    assert row.description == "a bc\tz" and row.counterparty == "Shop" and row.external_id == "R-9"
    buy = ok_movement(txn(type="B", amount_base="90", currency="usd"), p)
    assert buy.amount_base == Dec("-90") and buy.currency == "USD"
    assert ok_movement(txn()).currency == ""  # not in the file: the account's currency
    assert issue(txn(currency="EURO")).code == "E_CURRENCY"
    meta = RawRecord(
        SourceRef(2, 7, None),
        {"date": "2025-03-03", "type": "B", "units": "1", "amount": "5"},
        {"isin": ISIN, "currency": "chf", "account_ref": "ACC"},
    )
    got = parse(meta)
    assert isinstance(got, ParsedMovement)
    assert got.instrument == InstrumentKey(ISIN, None, None, None) and got.currency == "CHF"
    assert got.account_ref == "ACC" and got.ref == SourceRef(2, 7, None)


def test_text_truncation_bidi_and_iban_masking() -> None:
    long = "x" * 550
    out = RowParser(today=TODAY).parse_row(
        txn(type="C", isin=None, units=None, description=long), TXN
    )
    assert isinstance(out.row, ParsedMovement) and len(out.row.description or "") == 500
    assert [w.code for w in out.warnings] == ["W_TEXT_TRUNCATED"]
    bidi = RowParser(today=TODAY).parse_row(
        txn(type="C", isin=None, units=None, description="ab\u202ecd"), TXN
    )
    assert [w.code for w in bidi.warnings] == ["W_BIDI_CHARS"]
    iban = make_iban("ES", "0" * 19 + "1")  # invented, valid check digits
    masked = ok_movement(
        txn(type="C", isin=None, units=None, description=f"Transfer to {iban} done")
    )
    assert masked.description == f"Transfer to \u2026{iban[-4:]} done"
    spaced = ok_movement(
        txn(
            type="C",
            isin=None,
            units=None,
            description=" ".join(iban[i : i + 4] for i in range(0, len(iban), 4)),
        )
    )
    assert spaced.description == f"\u2026{iban[-4:]}"
    assert iban not in (masked.description or "")


def test_scales_and_ranges_of_amounts_units_prices() -> None:
    assert issue(txn(amount="1.00001")).code == "E_SCALE"
    assert issue(txn(units="1.123456789")).code == "E_SCALE"
    assert issue(txn(price="1.123456789")).code == "E_SCALE"
    assert issue(txn(amount="1000000000000000")).code == "E_RANGE"
    assert issue(txn(price="0")).code == "E_RANGE"
    assert issue(txn(amount="abc")).code == "E_NUMBER"
    assert issue(txn(date="2030-01-01")).code == "E_DATE_RANGE"
    assert issue(txn(date="2026-12-28")).code == "E_DATE_RANGE"
    assert issue(txn(date="1899-01-01")).code == "E_DATE_RANGE"
    assert issue(txn(date="03/03/2025")).code == "E_DATE"
    assert issue(txn(date=None)).code == "E_REQUIRED"
    bad = issue(txn(units="1.123456789"))
    assert (bad.field, bad.ref) == ("units", SourceRef(1, 3, None))
    assert ok_movement(txn(units="1.12345678", price="2.12345678", amount="0.0001")).units == Dec(
        "1.12345678"
    )


def test_isin_check_digit_and_extract_helpers() -> None:
    assert valid_isin(ISIN) and valid_isin("qz0000000017") and not valid_isin("QZ0000000018")
    assert (
        not valid_isin("QZ000000001")
        and not valid_isin("QZ00000000 7")
        and not valid_isin("ÑZ0000000017")
    )
    assert find_isin("holding QZ0000000017.") == ISIN
    assert find_isin("QZ0000000018 and qz0000000017") == ISIN
    assert find_isin("xQZ0000000017") is None and find_isin("") is None
    assert issue(txn(isin="QZ0000000018")).code == "E_ISIN"
    assert issue(txn(isin="NOTANISIN")).field == "isin"
    row = ok_movement(txn(isin=" qz0000000017 "))
    assert row.instrument == InstrumentKey(ISIN, None, None, None)
    ident = prof(mk(TXN_COLS + '  ticker: "tk"\n  other_code: "oc"\n  name: "nm"\n'))
    row2 = ok_movement(txn(isin=None, ticker="QZA", other_code="PP-1", name="Alpha"), ident)
    assert row2.instrument == InstrumentKey(None, "QZA", "PP-1", "Alpha")
    assert issue(txn(isin=None, ticker="T" * 21), ident).code == "E_RANGE"


# --------------------------------------------------------------------------- types


RULES = """\
types:
  source: description
  rules:
    - {starts_with: "interest", type: interest}
    - {contains: "maintenance", type: fee}
    - {equals: "skip me", type: ignore}
    - {equals: "refund", type: fee_refund, source: type}
  otherwise: error
"""


def cash_profile(types: str = RULES, extra: str = "") -> str:
    cols = '  date: "d"\n  type: "t"\n  amount: "a"\n  description: "x"\n  balance: "b"\n'
    return mk(cols, kind="cash", types=types, extra=extra)


def test_types_equals_starts_with_contains_source_override_and_normalisation() -> None:
    p = prof(cash_profile())
    base = {"date": "2025-03-03", "amount": "-4"}
    got = parse(rec({"date": "2025-03-03", "amount": "4", "description": "  INTEREST   March "}), p)
    assert isinstance(got, ParsedCashLine) and got.type is MT.INTEREST and got.amount == Dec("4")
    wrong = parse(rec({**base, "description": "interest"}), p)
    assert isinstance(wrong, RowIssue) and wrong.code == "E_SIGN_MISMATCH"
    fee = parse(rec({**base, "description": "Monthly Maintenance fee"}), p)
    assert isinstance(fee, ParsedCashLine) and fee.type is MT.FEE and fee.amount == Dec("-4")
    ref = parse(rec({**base, "description": "x", "type": "REFUND", "amount": "2"}), p)
    assert isinstance(ref, ParsedCashLine) and (ref.type, ref.amount) == (MT.FEE, Dec("2"))
    skipped = parse(rec({**base, "description": "Skip   ME", "balance": "10"}), p)
    assert (
        isinstance(skipped, ParsedIgnored)
        and skipped.amount == Dec("-4")
        and skipped.balance == Dec("10")
    )
    accents = parse(rec({**base, "description": "Interés"}), p)
    assert isinstance(accents, TypeIssue)  # accents count (IMPORT_PROFILES 2)


def test_unknown_type_stops_with_row_and_field_and_exposes_the_text_only_to_the_preview(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sentinel = "ZZ-UNMAPPED-" + "SENTINEL-77"
    with caplog.at_level(logging.DEBUG):
        r = RawRecord(
            SourceRef(2, 14, None),
            {"date": "2025-03-03", "type": sentinel, "amount": "5", "isin": ISIN, "units": "1"},
            {},
        )
        out = RowParser(today=TODAY).parse_row(r, TXN).row
    assert isinstance(out, RowIssue) and isinstance(out, TypeIssue)
    assert (out.code, out.field, out.ref) == ("E_UNKNOWN_TYPE", "type", SourceRef(2, 14, None))
    assert out.text == sentinel
    assert unknown_type_texts([out, out]) == [sentinel]
    assert sentinel not in repr(out) and sentinel not in caplog.text
    assert sentinel not in "\n".join(f"{rec.getMessage()} {rec.args}" for rec in caplog.records)
    assert TypeIssue.__dataclass_fields__["text"].repr is False


def test_otherwise_ignore_by_sign_and_a_fixed_type() -> None:
    cols = '  date: "d"\n  type: "t"\n  amount: "a"\n  description: "x"\n'
    ignore = prof(mk(cols, kind="cash", types="types: {rules: [], otherwise: ignore}"))
    assert isinstance(
        parse(rec({"date": "2025-03-03", "type": "q", "amount": "5"}), ignore), ParsedIgnored
    )
    by_sign = prof(mk(cols, kind="cash", types="types: {otherwise: by_sign}"))
    pos = parse(rec({"date": "2025-03-03", "type": "q", "amount": "5"}), by_sign)
    neg = parse(rec({"date": "2025-03-03", "type": "q", "amount": "-5"}), by_sign)
    zero = parse(rec({"date": "2025-03-03", "type": "q", "amount": "0"}), by_sign)
    assert isinstance(pos, ParsedCashLine) and pos.type is MT.CONTRIBUTION
    assert isinstance(neg, ParsedCashLine) and neg.type is MT.WITHDRAWAL
    assert isinstance(zero, RowIssue) and zero.code == "E_ZERO_AMOUNT"
    assert pos.by_sign and neg.by_sign  # SPEC 6.6.3: only these rows can get internal proposals
    explicit = prof(
        mk(
            cols,
            kind="cash",
            types="types: {rules: [{equals: q, type: withdrawal}], otherwise: by_sign}",
        )
    )
    decided = parse(rec({"date": "2025-03-03", "type": "q", "amount": "-5"}), explicit)
    assert (
        isinstance(decided, ParsedCashLine) and not decided.by_sign
    )  # the profile says what it is
    bare = prof(mk('  date: "d"\n  amount: "a"\n', kind="cash", types=""))
    plain = parse(rec({"date": "2025-03-03", "amount": "5"}), bare)
    assert isinstance(plain, ParsedCashLine) and plain.by_sign  # a cash profile without `types`
    fixed = prof(mk(TXN_COLS, types="types: {otherwise: dividend}"))
    row = ok_movement(txn(type="anything", units=None), fixed)
    assert row.type is MT.DIVIDEND
    refund = prof(mk(TXN_COLS, types="types: {otherwise: tax_refund}"))
    assert ok_movement(txn(type="zzz", isin=None, units=None), refund).amount == Dec("100")
    empty = issue(txn(type=None))
    assert (empty.code, empty.field) == ("E_REQUIRED", "type")
    x = parse(txn(type="X"))
    assert isinstance(x, ParsedIgnored) and x.trade_date == date(2025, 3, 3)


def test_type_const_column_and_cash_without_types() -> None:
    cols = '  date: "d"\n  type: {const: "dividend row"}\n  isin: "i"\n  amount: "a"\n'
    p = prof(mk(cols, types="types: {rules: [{contains: dividend, type: dividend}]}"))
    assert (
        ok_movement(
            rec({"date": "2025-03-03", "type": "dividend row", "isin": ISIN, "amount": "3"}), p
        ).type
        is MT.DIVIDEND
    )
    plain = prof(mk('  date: "d"\n  amount: "a"\n', kind="cash"))
    line = parse(rec({"date": "2025-03-03", "amount": "-3"}), plain)
    assert isinstance(line, ParsedCashLine) and line.type is MT.WITHDRAWAL


# --------------------------------------------------------------------------- dedupe


def test_dedupe_key_is_a_stable_sha256_and_depends_on_the_profile_fields() -> None:
    a = ok_movement(txn())
    assert len(a.dedupe_key) == 64 and int(a.dedupe_key, 16) >= 0
    assert ok_movement(txn()).dedupe_key == a.dedupe_key
    assert ok_movement(txn(amount="101")).dedupe_key != a.dedupe_key
    assert (
        ok_movement(txn(description="x")).dedupe_key != a.dedupe_key
    )  # description is a default field
    same = ok_movement(txn(isin=" qz0000000017 ", amount="100.0000"))
    assert same.dedupe_key == a.dedupe_key  # normalised values
    only_amount = prof(mk(TXN_COLS, extra="dedupe: [date, amount]"))
    assert (
        ok_movement(txn(description="y"), only_amount).dedupe_key
        == ok_movement(txn(description="z"), only_amount).dedupe_key
    )
    ext = prof(mk(TXN_COLS + '  external_id: "id"\n'))
    k1 = ok_movement(txn(external_id="R1", amount="1"), ext).dedupe_key
    k2 = ok_movement(txn(external_id="R1", amount="2"), ext).dedupe_key
    assert k1 == k2  # external_id alone by default
    k3 = ok_movement(txn(external_id=None, amount="1"), ext).dedupe_key  # falls back to the fields
    assert k3 != k1
    assert fingerprint("cash", [None, "a"]) != fingerprint("transactions", [None, "a"])
    cash = prof(cash_profile())
    line = parse(
        rec({"date": "2025-03-03", "type": "interest", "amount": "1", "description": "interest"}),
        cash,
    )
    assert isinstance(line, ParsedCashLine) and len(line.dedupe_key) == 64


# --------------------------------------------------------------------------- positions and prices


POS = prof(
    mk(
        '  as_of: "o"\n  name: "n"\n  isin: "i"\n  units: "u"\n  price: "p"\n  price_date: "pd"\n'
        '  value: "v"\n  cost: "c"\n  currency: "cur"\n  account_ref: "ar"\n',
        kind="positions",
        extra="positions: {complete: true}",
    )
)


def test_positions() -> None:
    row = parse(
        rec(
            {
                "as_of": "2025-03-14",
                "name": "Alpha",
                "isin": ISIN,
                "units": "5",
                "price": "10",
                "price_date": "2025-03-13",
                "value": "50",
                "cost": "40",
                "currency": "EUR",
                "account_ref": "A1",
            }
        ),
        POS,
    )
    assert isinstance(row, ParsedPosition)
    assert row.as_of == date(2025, 3, 14) and row.price_date == date(2025, 3, 13)
    assert (row.units, row.price, row.value, row.cost, row.currency, row.account_ref) == (
        Dec("5"), Dec("10"), Dec("50"), Dec("40"), "EUR", "A1",
    )  # fmt: skip
    assert row.instrument == InstrumentKey(ISIN, None, None, "Alpha")
    assert RowParser(today=TODAY).parse(rec({"name": "Alpha", "units": "1"}), POS) == RowIssue(
        SourceRef(1, 3, None), "E_REQUIRED", "as_of", "error"
    )
    given = RowParser(today=TODAY, default_as_of=date(2025, 1, 31)).parse(
        rec({"name": "Alpha", "units": "1"}), POS
    )
    assert isinstance(given, ParsedPosition) and given.as_of == date(2025, 1, 31)
    from_meta = parse(rec({"name": "A", "units": "1"}, {"as_of": "2025-03-01"}), POS)
    assert isinstance(from_meta, ParsedPosition) and from_meta.as_of == date(2025, 3, 1)
    neg = parse(rec({"as_of": "2025-03-14", "name": "A", "units": "-1"}), POS)
    assert isinstance(neg, RowIssue) and (neg.code, neg.field) == ("E_SIGN", "units")
    cash = parse(rec({"as_of": "2025-03-14", "name": "Cash", "value": "7", CASH_ROW: True}), POS)
    assert isinstance(cash, ParsedPosition) and cash.instrument is None and cash.value == Dec("7")
    no_id = parse(rec({"as_of": "2025-03-14", "units": "1"}), POS)
    assert isinstance(no_id, RowIssue) and no_id.code == "E_REQUIRED"
    no_qty = parse(rec({"as_of": "2025-03-14", "name": "A"}), POS)
    assert isinstance(no_qty, RowIssue) and no_qty.field == "units"
    future = parse(rec({"as_of": "2026-12-28", "name": "A", "units": "1"}), POS)
    assert isinstance(future, RowIssue) and future.code == "E_DATE_RANGE"
    only_value = parse(rec({"as_of": "2025-03-14", "name": "A", "value": "9"}), POS)
    assert isinstance(only_value, ParsedPosition) and only_value.units is None


PRICES = prof(
    mk(
        '  date: "d"\n  price: "p"\n  isin: "i"\n  currency: "c"\n',
        kind="prices",
        formats="formats: {date: ['%d/%m/%Y'], decimal: ','}",
    )
)


def test_prices() -> None:
    row = parse(
        rec({"date": "14/03/2025", "price": "16,0450", "isin": ISIN, "currency": "eur"}), PRICES
    )
    assert isinstance(row, ParsedPrice)
    assert (row.on, row.price, row.currency, row.instrument.isin) == (
        date(2025, 3, 14),
        Dec("16.0450"),
        "EUR",
        ISIN,
    )
    meta = parse(rec({"date": "14/03/2025", "price": "1"}, {"isin": ISIN}), PRICES)
    assert isinstance(meta, ParsedPrice) and meta.currency is None
    for fields, code in (
        ({"date": "14/03/2025", "price": "0", "isin": ISIN}, "E_RANGE"),
        ({"date": "14/03/2025", "price": "-1", "isin": ISIN}, "E_RANGE"),
        ({"date": "14/03/2025", "price": None, "isin": ISIN}, "E_REQUIRED"),
        ({"date": "14/03/2025", "price": "1"}, "E_REQUIRED"),
        ({"date": "21/12/2026", "price": "1", "isin": ISIN}, "E_DATE_RANGE"),  # never in the future
        ({"date": "2025-03-14", "price": "1", "isin": ISIN}, "E_DATE"),
        ({"date": "14/03/2025", "price": "1,123456789", "isin": ISIN}, "E_SCALE"),
        ({"date": "14/03/2025", "price": "1", "isin": "QZ0000000018"}, "E_ISIN"),
    ):
        out = parse(rec(fields), PRICES)
        assert isinstance(out, RowIssue) and out.code == code, (fields, out)
    today = parse(rec({"date": "20/12/2026", "price": "1", "isin": ISIN}), PRICES)
    assert isinstance(today, ParsedPrice)


def test_parser_reuses_the_compiled_profile_and_never_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    parser = RowParser(today=TODAY)
    with caplog.at_level(logging.DEBUG):
        for _ in range(3):
            assert isinstance(parser.parse(txn(), TXN), ParsedMovement)
        assert isinstance(parser.parse(txn(), prof(mk(TXN_COLS))), ParsedMovement)
    assert caplog.records == []
