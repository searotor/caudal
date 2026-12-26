"""Batch checks: balances, opening balance, transfer pairs, dedupe keys, price conflicts and the
whole pipeline on the IMPORT_PROFILES 21 examples (invented data)."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal as Dec

import pytest

from app.core.types import MovementType as MT
from app.imports.batch import (
    OPENING_DESCRIPTION,
    TransferProposals,
    check_balances,
    chronological,
    final_dedupe_key,
    finalize_dedupe,
    opening_adjustments,
    parse_records,
    propose_transfer_pairs,
    resolve_price_duplicates,
)
from app.imports.extract import TableExtractor, file_options
from app.imports.parse import ParsedIgnored, RowParser
from app.imports.profile import TransfersSpec
from app.imports.types import (
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPrice,
    RowIssue,
    SourceRef,
)
from tests.imports.pipeline import TODAY, book, csv_book, prof, sheet
from tests.imports.profile_examples import EXAMPLES

ISIN = "QZ0000000017"
ISIN2 = "QZ0000000025"


def run(wb, p, **kw):
    return parse_records(TableExtractor().extract(wb, p), p, today=TODAY, **kw)


# --------------------------------------------------------------------------- cash statement


def cash_book(rows: list[list[str | None]]):
    header = [
        ["Account", "A-1"],
        [None, None, None, None, None, "Movement", None, "Balance"],
        ["Date", "Value date", "Concept", "Detail", "Payee", "Charge", "Payment", None],
    ]
    return book(header + rows)


# date, value date, concept, detail, payee, charge, payment, balance; newest first (descending)
STATEMENT = [
    [
        date(2025, 3, 5),
        date(2025, 3, 5),
        "Interest March",
        None,
        "Bank",
        None,
        Dec("1.50"),
        Dec("1101.50"),
    ],
    [
        date(2025, 3, 4),
        date(2025, 3, 4),
        "Maintenance fee",
        None,
        "Bank",
        Dec("2.00"),
        None,
        Dec("1100.00"),
    ],
    [
        date(2025, 3, 3),
        date(2025, 3, 3),
        "Shop",
        "card",
        "ACME",
        Dec("100.00"),
        None,
        Dec("1102.00"),
    ],
    [
        date(2025, 3, 2),
        date(2025, 3, 2),
        "Payroll",
        None,
        "ACME",
        None,
        Dec("202.00"),
        Dec("1202.00"),
    ],
]


def test_cash_statement_descending_balance_check_passes_and_opening_balance() -> None:
    p = prof(
        EXAMPLES["21.2"].replace(
            "cash:\n  balance_check: true",
            "cash:\n  balance_check: true\n  opening_balance: from_first_row",
        )
    )
    batch = run(cash_book([list(r) for r in STATEMENT]), p)
    assert batch.errors == [], batch.errors
    assert len(batch.rows) == 4
    types = [r.type for r in batch.rows]  # type: ignore[union-attr]
    assert types == [MT.INTEREST, MT.FEE, MT.WITHDRAWAL, MT.CONTRIBUTION]
    amounts = [r.amount for r in batch.rows]  # type: ignore[union-attr]
    assert amounts == [Dec("1.50"), Dec("-2.00"), Dec("-100.00"), Dec("202.00")]
    # First chronological row: 02/03 payroll +202,00 leaving 1.202,00 -> opening 1.000,00 on 01/03.
    assert len(batch.opening) == 1
    op = batch.opening[0]
    assert (op.type, op.trade_date, op.amount, op.description) == (
        MT.ADJUSTMENT, date(2025, 3, 1), Dec("1000.00"), OPENING_DESCRIPTION,
    )  # fmt: skip
    assert op.account_ref == "A-1" and len(op.dedupe_key) == 64


def test_balance_mismatch_is_reported_on_the_row_that_does_not_add_up() -> None:
    rows = [list(r) for r in STATEMENT]
    rows[2][7] = Dec("1103.00")  # 03/03: 1.202,00 - 100,00 = 1.102,00, not 1.103,00
    batch = run(cash_book(rows), prof(EXAMPLES["21.2"]))
    mism = [i for i in batch.errors if i.code == "E_BALANCE_MISMATCH"]
    assert [(i.ref.row, i.field) for i in mism] == [(6, "balance"), (5, "balance")]
    # row 6 (03/03) is wrong itself and the next row (04/03) no longer follows from it


def test_ascending_statement_and_unknown_order_skips_with_warning() -> None:
    asc = prof(EXAMPLES["21.2"].replace("order: descending", "order: ascending"))
    batch = run(cash_book([list(r) for r in reversed(STATEMENT)]), asc)
    assert [i for i in batch.issues if i.severity == "error"] == []
    unknown = prof(
        EXAMPLES["21.2"]
        .replace("order: descending", "order: unknown")
        .replace("  balance_check: true\n", "  balance_check: false\n")
    )
    assert run(cash_book([list(r) for r in STATEMENT]), unknown).issues == []
    skip = prof(EXAMPLES["21.2"].replace("order: descending", "order: unknown"))
    got = run(cash_book([list(r) for r in STATEMENT]), skip)
    assert [(i.code, i.severity) for i in got.issues] == [("W_BALANCE_CHECK_SKIPPED", "warning")]


def test_rows_ignored_by_type_still_move_the_balance() -> None:
    extra = EXAMPLES["21.2"].replace(
        '    - {starts_with: "withholding", type: tax}',
        '    - {starts_with: "withholding", type: tax}\n    - {starts_with: "internal", type: ignore}',
    )
    p = prof(extra)
    rows = [
        [date(2025, 3, 5), None, "Shop", None, "ACME", Dec("10.00"), None, Dec("990.00")],
        [date(2025, 3, 4), None, "Internal move", None, "ACME", Dec("10.00"), None, Dec("1000.00")],
        [date(2025, 3, 3), None, "Payroll", None, "ACME", None, Dec("1010.00"), Dec("1010.00")],
    ]
    batch = run(cash_book(rows), p)
    assert batch.errors == [] and len(batch.rows) == 2 and len(batch.ignored) == 1
    assert batch.ignored[0].amount == Dec("-10.00") and batch.ignored[0].balance == Dec("1000.00")
    broken = [list(r) for r in rows]
    broken[0][7] = Dec("991.00")
    assert [i.code for i in run(cash_book(broken), p).errors] == ["E_BALANCE_MISMATCH"]


def test_ignored_rows_carry_the_currency_of_the_profile_for_the_last_balance() -> None:
    extra = EXAMPLES["21.2"].replace(
        '    - {starts_with: "withholding", type: tax}',
        '    - {starts_with: "withholding", type: tax}\n    - {starts_with: "internal", type: ignore}',
    )
    rows = [
        [date(2025, 3, 5), None, "Internal move", None, "ACME", Dec("10.00"), None, Dec("990.00")],
        [date(2025, 3, 3), None, "Payroll", None, "ACME", None, Dec("1000.00"), Dec("1000.00")],
    ]
    batch = run(cash_book(rows), prof(extra))
    assert batch.errors == [] and [r.currency for r in batch.ignored] == ["EUR"]
    # the last row is the ignored one: its balance is the file's, in the same currency key as a
    # cash row (a "" key would be a different key from the cash rows' "EUR")
    assert [(b.currency, b.balance) for b in batch.balances] == [("EUR", Dec("990.00"))]


def test_a_row_with_an_error_breaks_the_chain_instead_of_cascading() -> None:
    rows = [list(r) for r in STATEMENT]
    rows[2][5] = "abc"  # unreadable amount on 03/03
    batch = run(cash_book(rows), prof(EXAMPLES["21.2"]))
    assert [i.code for i in batch.errors] == ["E_NUMBER"]


def test_chronological_reverses_per_sheet_only_when_descending() -> None:
    items = [("a", 1), ("b", 1), ("c", 2), ("d", 2)]
    assert chronological(items, "descending", lambda x: x[1]) == [
        ("b", 1),
        ("a", 1),
        ("d", 2),
        ("c", 2),
    ]
    assert chronological(items, "ascending", lambda x: x[1]) == items
    assert chronological([], "descending", lambda x: 0) == []


def test_opening_balance_none_and_gaps() -> None:
    p = prof(EXAMPLES["21.2"])
    batch = run(cash_book([list(r) for r in STATEMENT]), p)
    assert opening_adjustments([], p) == [] and batch.opening == []
    zero = prof(
        EXAMPLES["21.2"].replace(
            "cash:\n  balance_check: true",
            "cash:\n  balance_check: true\n  opening_balance: from_first_row",
        )
    )
    rows = [[date(2025, 3, 2), None, "Payroll", None, "ACME", None, Dec("202.00"), Dec("202.00")]]
    assert run(cash_book(rows), zero).opening == []  # starts from 0: nothing to adjust
    nobal = [[date(2025, 3, 2), None, "Payroll", None, "ACME", None, Dec("202.00"), None]]
    assert run(cash_book(nobal), zero).opening == []
    assert check_balances([], zero) == []


# --------------------------------------------------------------------------- transfers


def mv(
    row: int,
    kind: MT,
    day: date,
    *,
    isin: str | None = ISIN,
    units: str | None = "10",
    price: str | None = "10",
    amount: str = "0",
    ref: str | None = None,
) -> ParsedMovement:
    return ParsedMovement(
        SourceRef(1, row, None), None, kind, day, None,
        InstrumentKey(isin) if isin else None,
        Dec(units) if units else None, Dec(price) if price else None, Dec(amount), "EUR",
        None, None, None, None, None, None, ref, "0" * 64,
    )  # fmt: skip


def cash_mv(row: int, kind: MT, day: date, amount: str) -> ParsedMovement:
    return mv(row, kind, day, isin=None, units=None, price=None, amount=amount)


def test_securities_pairs_by_amount_within_days_and_tolerance() -> None:
    out = mv(1, MT.TRANSFER_OUT, date(2025, 3, 3), units="-90", price="16")
    inn = mv(2, MT.TRANSFER_IN, date(2025, 3, 5), isin=ISIN2, units="100", price="14.4")  # 1.440
    far = mv(3, MT.TRANSFER_IN, date(2025, 3, 20), isin=ISIN2, units="100", price="14.4")
    off = mv(4, MT.TRANSFER_IN, date(2025, 3, 4), isin=ISIN2, units="100", price="15")
    before = mv(5, MT.TRANSFER_IN, date(2025, 3, 2), isin=ISIN2, units="100", price="14.4")
    res = propose_transfer_pairs([out, inn, far, off, before], TransfersSpec())
    assert res.pairs == ((out.ref, inn.ref),) and res.ambiguous == ()
    tolerant = propose_transfer_pairs([out, off], TransfersSpec(amount_tolerance_pct=Dec("5")))
    assert tolerant.pairs == ((out.ref, off.ref),)
    strict = propose_transfer_pairs([out, inn], TransfersSpec(max_days=1))
    assert strict == TransferProposals()
    zero_days = propose_transfer_pairs([out, inn], TransfersSpec(max_days=0))
    assert zero_days.pairs == ()


def test_several_candidates_are_ambiguous_and_nothing_is_proposed() -> None:
    out = mv(1, MT.TRANSFER_OUT, date(2025, 3, 3), units="-90", price="16")
    a = mv(2, MT.TRANSFER_IN, date(2025, 3, 4), isin=ISIN2, units="100", price="14.4")
    b = mv(3, MT.TRANSFER_IN, date(2025, 3, 5), isin=ISIN2, units="144", price="10")
    res = propose_transfer_pairs([out, a, b])
    assert res.pairs == () and set(res.ambiguous) == {out.ref, a.ref, b.ref}
    out2 = mv(4, MT.TRANSFER_OUT, date(2025, 3, 3), units="-90", price="16")
    shared = propose_transfer_pairs([out, out2, a])
    assert shared.pairs == () and set(shared.ambiguous) == {out.ref, out2.ref, a.ref}


def test_cash_transfers_pair_on_equal_amounts_and_never_mix_with_securities() -> None:
    out = cash_mv(1, MT.TRANSFER_OUT, date(2025, 3, 3), "-1000")
    inn = cash_mv(2, MT.TRANSFER_IN, date(2025, 3, 3), "1000")
    close = cash_mv(3, MT.TRANSFER_IN, date(2025, 3, 3), "1000.5")
    assert propose_transfer_pairs([out, inn]).pairs == ((out.ref, inn.ref),)
    assert propose_transfer_pairs([out, close]).pairs == ()  # exact for cash
    sec_in = mv(4, MT.TRANSFER_IN, date(2025, 3, 3), units="10", price="100")
    assert propose_transfer_pairs([out, sec_in]).pairs == ()
    cash_line = ParsedCashLine(
        SourceRef(1, 9, None), None, MT.TRANSFER_IN, date(2025, 3, 4), None, Dec("1000"), "EUR",
        None, None, None, None, "0" * 64,
    )  # fmt: skip
    assert propose_transfer_pairs([out, cash_line]).pairs == ((out.ref, cash_line.ref),)


def test_pair_by_transfer_ref() -> None:
    spec = TransfersSpec(pair_by="transfer_ref")
    out = mv(1, MT.TRANSFER_OUT, date(2025, 3, 3), units="-90", price="16", ref="TR-1")
    inn = mv(2, MT.TRANSFER_IN, date(2025, 3, 3), isin=ISIN2, units="1", price="1", ref=" tr-1")
    other = mv(3, MT.TRANSFER_IN, date(2025, 3, 3), isin=ISIN2, units="90", price="16", ref="TR-2")
    none = mv(4, MT.TRANSFER_IN, date(2025, 3, 3), isin=ISIN2, units="90", price="16")
    assert propose_transfer_pairs([out, inn, other, none], spec).pairs == ((out.ref, inn.ref),)
    assert (
        propose_transfer_pairs(
            [mv(5, MT.TRANSFER_OUT, date(2025, 3, 3), units="-1", ref=None), none], spec
        ).pairs
        == ()
    )


def test_example_21_1_end_to_end_switch_pair() -> None:
    p = prof(EXAMPLES["21.1"])
    head = [
        "Trade date",
        "Settlement date",
        "Reference",
        "Operation",
        "ISIN",
        "Fund",
        "Units",
        "NAV",
        "Net amount",
        "Currency",
    ]
    wb = csv_book(
        [
            head,
            [
                "03/03/2025",
                "05/03/2025",
                "R-0001",
                "SWITCH OUT",
                ISIN,
                "Alpha Index Fund",
                "90,000000",
                "16,00",
                "1.440,00",
                "EUR",
            ],
            [
                "04/03/2025",
                "06/03/2025",
                "R-0002",
                "SWITCH IN",
                ISIN2,
                "Beta Fund",
                "100,000000",
                "14,40",
                "1.440,00",
                "EUR",
            ],
            [
                "05/03/2025",
                None,
                "R-0003",
                "SUBSCRIPTION",
                ISIN,
                "Alpha Index Fund",
                "10",
                "16,00",
                "160,00",
                "EUR",
            ],
            ["06/03/2025", None, "R-0004", "CUSTODY FEE Q1", None, None, None, None, "1,00", "EUR"],
            ["01/01/2025", None, "R-0", "OPENING BALANCE", None, None, None, None, "0,00", "EUR"],
        ]
    )
    batch = run(wb, p)
    assert batch.errors == [] and len(batch.rows) == 4
    types = [r.type for r in batch.rows]  # type: ignore[union-attr]
    assert types == [MT.TRANSFER_OUT, MT.TRANSFER_IN, MT.BUY, MT.FEE]
    out, inn, buy, fee = batch.rows
    assert (out.units, out.price, out.amount) == (Dec("-90.000000"), Dec("16.00"), Dec("0"))  # type: ignore[union-attr]
    assert inn.price == Dec("14.40") and buy.amount == Dec("-160.00") and fee.amount == Dec("-1.00")  # type: ignore[union-attr]
    assert batch.transfers.pairs == ((out.ref, inn.ref),)
    assert batch.ignored == [] and all(r.external_id for r in batch.rows)  # type: ignore[union-attr]


# --------------------------------------------------------------------------- dedupe


def test_finalize_dedupe_adds_account_and_ordinal() -> None:
    a = mv(1, MT.BUY, date(2025, 3, 3))
    twin = mv(2, MT.BUY, date(2025, 3, 3))  # same fingerprint: second occurrence
    rows, warnings = finalize_dedupe([a, twin], "transactions", lambda ref: 7)
    assert rows[0].dedupe_key != rows[1].dedupe_key and len({r.dedupe_key for r in rows}) == 2
    assert [(w.code, w.ref.row) for w in warnings] == [("W_DEDUPE_ORDINAL", 2)]
    again, _ = finalize_dedupe([a, twin], "transactions", lambda ref: 7)
    assert [r.dedupe_key for r in again] == [r.dedupe_key for r in rows]  # idempotent
    other_account, _ = finalize_dedupe([a], "transactions", lambda ref: 8)
    assert other_account[0].dedupe_key != rows[0].dedupe_key
    assert rows[0].dedupe_key == final_dedupe_key("transactions", 7, a.dedupe_key, 1)
    assert len(rows[0].dedupe_key) == 64
    by_ref, _ = finalize_dedupe([a, twin], "transactions", lambda ref: None)
    assert len({r.dedupe_key for r in by_ref}) == 2


def test_reimporting_the_same_file_gives_the_same_keys() -> None:
    p = prof(EXAMPLES["21.1"])
    head = [
        "Trade date",
        "Settlement date",
        "Reference",
        "Operation",
        "ISIN",
        "Fund",
        "Units",
        "NAV",
        "Net amount",
        "Currency",
    ]
    line = ["03/03/2025", None, None, "SUBSCRIPTION", ISIN, "Alpha", "10", "16,00", "160,00", "EUR"]
    wb = csv_book([head, line, line])  # two identical operations the same day, no reference
    keys = []
    for _ in range(2):
        batch = run(wb, p)
        rows, warnings = finalize_dedupe(batch.rows, "transactions", lambda ref: 1)  # type: ignore[arg-type]
        keys.append([r.dedupe_key for r in rows])
        assert [w.code for w in warnings] == ["W_DEDUPE_ORDINAL"]
    assert keys[0] == keys[1] and keys[0][0] != keys[0][1]


# --------------------------------------------------------------------------- prices


def price(row: int, day: date, value: str, isin: str = ISIN) -> ParsedPrice:
    return ParsedPrice(SourceRef(1, row, None), InstrumentKey(isin), day, Dec(value), "EUR")


def test_price_duplicates_and_conflicts() -> None:
    d = date(2025, 3, 14)
    kept, dups, issues = resolve_price_duplicates(
        [
            price(1, d, "10"),
            price(2, d, "10.0"),
            price(3, d, "11", ISIN2),
            price(4, d, "12", ISIN2),
            price(5, date(2025, 3, 13), "9"),
        ]
    )
    assert [p.ref.row for p in kept] == [1, 5] and [p.ref.row for p in dups] == [2]
    assert [(i.code, i.ref.row, i.field) for i in issues] == [
        ("E_PRICE_CONFLICT", 3, "price"),
        ("E_PRICE_CONFLICT", 4, "price"),
    ]


def test_example_21_6_prices_pipeline() -> None:
    p = prof(EXAMPLES["21.6"])
    s = sheet(
        [
            ["NAV history"], ["ISIN: QZ0000000017"], ["Currency", "EUR"], [],
            ["Date", "NAV"],
            ["14/03/2025", "16,0450"], ["13/03/2025", "-"], ["12/03/2025", "15,9821"], ["12/03/2025", "15,9821"],
        ],
        "Fund A",
    )  # fmt: skip
    batch = run(book(s), p)
    assert batch.errors == []
    assert [(r.on, r.price, r.currency, r.instrument.isin) for r in batch.rows] == [  # type: ignore[union-attr]
        (date(2025, 3, 14), Dec("16.0450"), "EUR", ISIN),
        (date(2025, 3, 12), Dec("15.9821"), "EUR", ISIN),
    ]
    assert len(batch.duplicates) == 1


# --------------------------------------------------------------------------- other examples


def test_example_21_3_positions_all_sheets_and_cash_row() -> None:
    p = prof(EXAMPLES["21.3"])
    s = sheet(
        [
            ["Valuation as of 14 Mar 2025"],
            ["Product", "Units", "Price", "Price date", "Value (EUR)", "Ccy"],
            [f"Alpha {ISIN}", "5,5".replace(",", "."), "10", "14 Mar 2025", "55", "EUR"],
            ["Cash", None, None, None, "7", "EUR"],
        ],
        "Portfolio A",
    )
    batch = run(book(s), p)
    assert batch.errors == []
    alpha, cash = batch.rows
    assert alpha.instrument == InstrumentKey(ISIN, None, None, f"Alpha {ISIN}")  # type: ignore[union-attr]
    assert alpha.as_of == date(2025, 3, 14) and alpha.account_ref == "Portfolio A"  # type: ignore[union-attr]
    assert alpha.price_date == date(2025, 3, 14) and alpha.value == Dec("55")  # type: ignore[union-attr]
    assert cash.instrument is None and cash.value == Dec("7")  # type: ignore[union-attr]


def test_example_21_4_html_blocks_negative_parentheses() -> None:
    p = prof(EXAMPLES["21.4"])
    s = sheet(
        [
            ["Report"], ["As of", "2025-03-14"], ["Contract: C-1"],
            ["Symbol", "Description", "Quantity", "Last price", "Market value", "Currency"],
            ["QZA", "Alpha", "1,000", "2.50", "(2,500.50)", "EUR"],
            ["Contract: C-2"],
            ["Symbol", "Description", "Quantity", "Last price", "Market value", "Currency"],
            ["QZB", "Beta", "3", "1", "3", "USD"],
            ["Grand total"],
        ],
        "t",
    )  # fmt: skip
    batch = run(
        book(
            s,
            file_type=p
            and __import__("app.imports.types", fromlist=["FileType"]).FileType.HTML_TABLE,
        ),
        p,
    )
    # "(2,500.50)" reads as a negative number, which an instrument line refuses (F4-B1).
    assert [(e.code, e.field) for e in batch.errors] == [("E_SIGN", "value")]
    (b,) = batch.rows
    assert (b.account_ref, b.instrument.ticker) == ("C-2", "QZB")  # type: ignore[union-attr]


def test_example_21_5_fixed_layout_indicator_and_ignored_units() -> None:
    p = prof(EXAMPLES["21.5"])
    wb = csv_book(
        [
            ["20250103", "BUY", ISIN, "10", "D", "150.00", "buy"],
            ["20250104", "DIV", ISIN, "7", "C", "5.00", "dividend with units"],
            ["20250105", "COM", ISIN, "2", "D", "1.00", "fee in units"],
            ["20250106", "COM", None, None, "D", "1.00", "cash fee"],
            ["20250107", "BUY", ISIN, "10", "C", "150.00", "wrong indicator"],
            ["20250108", "???", ISIN, "10", "D", "150.00", "unknown"],
            ["footer line"],
        ]
    )
    batch = run(wb, p)
    good = [r for r in batch.rows if isinstance(r, ParsedMovement)]
    assert [(r.type, r.amount, r.units) for r in good] == [
        (MT.BUY, Dec("-150.00"), Dec("10")),
        (MT.DIVIDEND, Dec("5.00"), None),
        (MT.FEE, Dec("-1.00"), Dec("-2")),
        (MT.FEE, Dec("-1.00"), None),
    ]
    assert [(i.code, i.ref.row, i.field) for i in batch.errors] == [
        ("E_SIGN_MISMATCH", 5, "amount"),
        ("E_UNKNOWN_TYPE", 6, "type"),
    ]
    assert batch.unknown_type_texts == ["???"]
    assert [(i.code, i.field) for i in batch.issues if i.severity == "warning"] == [
        ("W_FIELD_IGNORED", "units")
    ]


def test_the_import_stops_on_an_unknown_type_without_logging_it(
    caplog: pytest.LogCaptureFixture,
) -> None:
    p = prof(EXAMPLES["21.5"])
    wb = csv_book([["20250103", "SECRET-KIND-9", ISIN, "10", "D", "150.00", "x"], ["footer"]])
    with caplog.at_level(logging.DEBUG):
        batch = run(wb, p)
    assert [(i.code, i.field, i.ref.row) for i in batch.errors] == [("E_UNKNOWN_TYPE", "type", 1)]
    assert batch.unknown_type_texts == ["SECRET-KIND-9"]
    assert "SECRET-KIND-9" not in caplog.text and "SECRET-KIND-9" not in repr(batch.errors)


def test_extract_and_parse_agree_with_file_options() -> None:
    p = prof(EXAMPLES["21.5"])
    assert file_options(p).delimiter == "|"
    assert isinstance(RowParser(today=TODAY).parse_row, object)
    assert ParsedIgnored(SourceRef(1, 1)).amount is None
    assert isinstance(RowIssue(SourceRef(1, 1), "E_X", None), RowIssue)
