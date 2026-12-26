"""Portfolio Performance reader and mapping (SPEC 6.1): formats, references and hostile files."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.core.types import MovementType
from app.imports.pp.format import (
    MAX_UPLOAD_BYTES,
    PP_VERSION_MAX,
    PP_VERSION_MIN,
    factors_for,
    is_supported,
)
from app.imports.pp.mapping import Mapped, map_document
from app.imports.pp.model import PpDocument, document_from_workbook
from app.imports.pp.reader import SHEETS, flatten
from app.imports.types import FileLimitExceeded, FileType, ImportError_, Limits
from tests.imports.pp_support import Doc, load_demo_module

LIMITS = Limits(max_bytes=50 * 2**20, max_rows=2_000_000, max_xml_elements=2_000_000)


pytest_plugins = ["tests.imports.pp_fixtures"]


def read(data: bytes, limits: Limits = LIMITS) -> PpDocument:
    return document_from_workbook(flatten(data, limits))


def mapped(doc: Doc, **kw: Any) -> tuple[PpDocument, Mapped]:
    document = read(doc.bytes())
    return document, map_document(document, **kw)


def fails(data: bytes, code: str, detail: str | None = None, limits: Limits = LIMITS) -> None:
    with pytest.raises(ImportError_) as caught:
        flatten(data, limits)
    assert caught.value.code == code
    if detail is not None:
        assert caught.value.detail is not None
        assert caught.value.detail.startswith(detail)


def trade_doc() -> Doc:
    doc = Doc()
    sec = doc.security("Fondo QZ", isin="QZ0000000009", prices=(("2024-01-02", 1_000_000_000),))
    cash = doc.account("Caja")
    port = doc.portfolio("Cartera", cash)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.trade(
        port,
        cash,
        sec,
        "BUY",
        "2024-01-02T10:30",
        10_100,
        1_000_000_000,
        units=(doc.unit("FEE", "EUR", 100),),
    )
    return doc


# --------------------------------------------------------------------------- format facts


def test_pinned_format_range() -> None:
    assert PP_VERSION_MAX == 70  # Client.CURRENT_VERSION of release 0.91.0
    assert PP_VERSION_MIN == 56
    assert MAX_UPLOAD_BYTES == 50 * 2**20
    assert [is_supported(v) for v in (55, 56, 70, 71)] == [False, True, True, False]


@pytest.mark.parametrize(
    ("version", "shares", "quotes"),
    [
        (1, 10**5, 10**2),
        (25, 10**5, 10**2),
        (26, 10**6, 10**2),
        (28, 10**6, 10**2),
        (29, 10**6, 10**4),
        (48, 10**6, 10**4),
        (49, 10**8, 10**8),
        (56, 10**8, 10**8),
        (70, 10**8, 10**8),
    ],
)
def test_factors_by_version(version: int, shares: int, quotes: int) -> None:
    factors = factors_for(version)
    assert (factors.amount, factors.shares, factors.quotes) == (100, shares, quotes)


def test_factors_reject_non_positive_versions() -> None:
    with pytest.raises(ValueError, match="version"):
        factors_for(0)


@pytest.mark.parametrize("version", [55, 71, 1, 9999])
def test_versions_outside_the_range(version: int) -> None:
    fails(Doc(version=version).bytes(), "E_PP_VERSION")


def test_version_must_be_an_integer() -> None:
    data = Doc().bytes().replace(b"<version>70</version>", b"<version>x</version>")
    fails(data, "E_PP_FORMAT", "version")


def test_scaled_values() -> None:
    document, result = mapped(trade_doc())
    assert document.version == 70 and document.base_currency == "EUR"
    assert document.prices["security:1"] == [(date(2024, 1, 2), Decimal("10"))]
    buy = next(t for t in document.txs if t.type == "BUY" and t.owner == "portfolio:1")
    assert buy.amount == Decimal("101.00") and buy.shares == Decimal("10") and buy.fee == 1
    assert [d.type for d in result.drafts] == [MovementType.CONTRIBUTION, MovementType.BUY]
    draft = result.drafts[1]
    assert (draft.amount, draft.units, draft.price) == (
        Decimal("-101.00"),
        Decimal(10),
        Decimal("10"),
    )
    assert draft.fee == 1 and draft.cash_account_key is None
    assert result.issues == []


def test_older_versions_use_other_factors_when_asked_directly() -> None:
    doc = Doc(version=56)
    assert read(doc.bytes()).version == 56


def test_dates_with_and_without_time() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    doc.cash(cash, "DEPOSIT", "2024-03-05", 100)
    doc.cash(cash, "DEPOSIT", "2024-03-05T23:59", 100)
    doc.cash(cash, "DEPOSIT", "2024-03-05T10:15:30.123456789", 100)
    document = read(doc.bytes())
    assert [t.when for t in document.txs] == [
        datetime(2024, 3, 5),
        datetime(2024, 3, 5, 23, 59),
        datetime(2024, 3, 5, 10, 15, 30),
    ]


def test_bad_dates_and_numbers_are_format_errors() -> None:
    for bad in ("2024-13-01", "2024-02-30T10:00", "yesterday", ""):
        doc = Doc()
        cash = doc.account("Caja")
        doc.cash(cash, "DEPOSIT", bad, 100)
        fails(doc.bytes(), "E_PP_FORMAT", "date")
    doc = Doc()
    cash = doc.account("Caja")
    tx = doc.cash(cash, "DEPOSIT", "2024-01-01", 100)
    tx.children[3].text = "12.5"  # amount must be an integer
    fails(doc.bytes(), "E_PP_FORMAT", "number")


def test_time_is_dropped_and_seq_follows_time_then_document_order() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    doc.cash(cash, "DEPOSIT", "2024-03-05T15:00", 300)
    doc.cash(cash, "DEPOSIT", "2024-03-05T09:00", 100)
    doc.cash(cash, "DEPOSIT", "2024-03-05T15:00", 400)  # same time: document order
    doc.cash(cash, "DEPOSIT", "2024-03-06T08:00", 500)
    _document, result = mapped(doc)
    by_amount = {int(d.amount * 100): (d.day, d.seq) for d in result.drafts}
    assert by_amount == {
        100: (date(2024, 3, 5), 0),
        300: (date(2024, 3, 5), 1),
        400: (date(2024, 3, 5), 2),
        500: (date(2024, 3, 6), 0),
    }


# --------------------------------------------------------------------------- references


def test_relative_and_id_references_read_the_same() -> None:
    doc = trade_doc()
    sec2 = doc.security("Otro", isin="QZ0000000017")
    cash2 = doc.account("Caja 2")
    doc.transfer(
        "account-transfer",
        doc.accounts.children[0],
        cash2,
        "2024-02-01T10:00",
        "2024-02-03T10:00",
        5000,
        5000,
    )
    doc.portfolio("Cartera 2", cash2)
    del sec2
    relative, by_id = doc.bytes("relative"), doc.bytes("id")
    assert b'reference="../' in relative and b'<client id="1">' in by_id
    assert b'reference="../' not in by_id
    assert flatten(relative, LIMITS).sheets == flatten(by_id, LIMITS).sheets


def test_the_demo_file_reads_in_both_modes(demo_dir: Path) -> None:
    px = load_demo_module("ppxml")
    import json

    book = json.loads((demo_dir / "pp" / "demo-ledger-pp.json").read_text("utf-8"))
    xml = (demo_dir / "pp" / "demo-portfolio.xml").read_text("utf-8")
    assert px.render_xml(book, "relative") == xml
    relative = flatten(xml.encode(), LIMITS)
    by_id = flatten(px.render_xml(book, "id").encode(), LIMITS)
    assert relative.sheets == by_id.sheets
    sizes = {s.name: len(s.rows) for s in relative.sheets}
    assert sizes["transactions"] > 900 and sizes["prices"] > 10_000 and sizes["accounts"] == 14


def test_inline_targets_use_the_field_name() -> None:
    """XStream inlines an object where it is first met: here the portfolio sits in a cross entry
    (``portfolioTo``) and the ``<portfolios>`` list only references it."""
    px = load_demo_module("ppxml")
    doc = Doc()
    cash = doc.account("Caja")
    holder = cash.children[-1]
    tx = px.Node("account-transaction", is_object=True)
    holder.children.append(tx)
    tx.parent = holder
    for tag, text in (
        ("date", "2024-01-01"),
        ("currencyCode", "EUR"),
        ("amount", "100"),
        ("shares", "0"),
        ("type", "DEPOSIT"),
    ):
        tx.leaf(tag, text)
    inline = px.Node("portfolioTo", is_object=True)
    entry = tx.add("crossEntry", attrs=[("class", "buysell")])
    entry.children.append(inline)
    inline.parent = entry
    inline.leaf("name", "Dentro")
    inline.leaf("isRetired", "false")
    inline.add("referenceAccount").target = cash
    inline.add("transactions")
    doc.portfolios.add("portfolio").target = inline
    document = read(doc.bytes())
    assert [a.name for a in document.accounts] == ["Caja", "Dentro"]
    assert document.accounts[1].reference == "account:1"


def test_a_target_listed_twice_counts_once() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    doc.accounts.add("account").target = cash
    assert len(read(doc.bytes()).accounts) == 1


def test_unresolved_and_malformed_references() -> None:
    for path in (
        "../../nothing",
        "../../../../../../../x",
        "a//b",
        "..[2]",
        "x[0]",
        "x[1a]",
        "/client/securities",
        "",
        "a b",
    ):
        doc = Doc()
        doc.securities.add("security", attrs=[("reference", path)])
        data = doc.bytes()
        with pytest.raises(ImportError_) as caught:
            flatten(data, LIMITS)
        assert caught.value.code == "E_PP_FORMAT", path


def test_reference_cycles_are_rejected() -> None:
    doc = Doc()
    a = doc.securities.add("security")
    b = doc.securities.add("security")
    a.target, b.target = b, a
    # Both elements name each other: following `a` never reaches a defining element.
    data = doc.bytes()
    with pytest.raises(ImportError_) as caught:
        flatten(data, LIMITS)
    assert caught.value.code == "E_PP_FORMAT"
    assert caught.value.detail == "ref_cycle"


def test_self_reference_is_a_cycle() -> None:
    doc = Doc()
    me = doc.securities.add("security")
    me.target = me
    fails(doc.bytes(), "E_PP_FORMAT", "ref_cycle")


def test_reference_chain_longer_than_64_is_rejected() -> None:
    def chain(length: int) -> bytes:
        doc = Doc()
        previous = doc.security("Fondo", isin="QZ0000000009")
        for _ in range(length):
            node = doc.securities.add("security")
            node.target = previous
            previous = node
        return doc.bytes()

    fails(chain(70), "E_PP_FORMAT", "ref_depth")
    flatten(chain(10), LIMITS)  # a short chain resolves


def test_path_with_too_many_segments() -> None:
    doc = Doc()
    doc.securities.add("security", attrs=[("reference", "/".join(["x"] * 200))])
    fails(doc.bytes(), "E_PP_FORMAT", "ref_path")


def test_id_mode_rejects_unknown_and_malformed_ids() -> None:
    base = Doc().bytes("id")
    for reference in ("999", "abc", "1/2", "-1"):
        data = base.replace(
            b"<securities/>",
            f'<securities><security reference="{reference}"/></securities>'.encode(),
        )
        with pytest.raises(ImportError_) as caught:
            flatten(data, LIMITS)
        assert caught.value.code == "E_PP_FORMAT"


def test_duplicate_ids_in_id_mode() -> None:
    data = (
        Doc().bytes("id").replace(b"<securities/>", b'<securities><security id="1"/></securities>')
    )
    fails(data, "E_PP_FORMAT", "id_duplicate")


# --------------------------------------------------------------------------- hostile files


def test_dtd_and_entities_are_forbidden() -> None:
    body = b"<client><version>70</version><baseCurrency>EUR</baseCurrency></client>"
    cases = {
        "dtd": b"<!DOCTYPE client>" + body,
        "internal": b'<!DOCTYPE client [<!ENTITY a "b">]>' + body.replace(b"EUR", b"&a;"),
        "external": b'<!DOCTYPE client [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        + body.replace(b"EUR", b"&x;"),
        "parameter": b'<!DOCTYPE client [<!ENTITY % p SYSTEM "http://127.0.0.1/x.dtd"> %p;]>'
        + body,
    }
    for name, data in cases.items():
        with pytest.raises(ImportError_) as caught:
            flatten(data, LIMITS)
        assert caught.value.code == "E_PP_FORMAT", name
        assert caught.value.detail == "xml_forbidden", name


def test_billion_laughs_stops_at_the_doctype() -> None:
    laughs = (
        b'<!DOCTYPE client [<!ENTITY a "aaaaaaaaaa">'
        + b"".join(
            f'<!ENTITY {chr(98 + i)} "&{chr(97 + i)};&{chr(97 + i)};&{chr(97 + i)};&{chr(97 + i)};">'.encode()
            for i in range(10)
        )
        + b"]><client><version>70</version><baseCurrency>&k;</baseCurrency></client>"
    )
    fails(laughs, "E_PP_FORMAT", "xml_forbidden")


def test_xml_errors_are_format_errors() -> None:
    for data in (b"<client><version>70</client>", b"", b"<client", b"plain text", b"\xff\xfe<c/>"):
        with pytest.raises(ImportError_) as caught:
            flatten(data, LIMITS)
        assert caught.value.code == "E_PP_FORMAT"


def test_root_must_be_client() -> None:
    fails(b"<portfolio><version>70</version></portfolio>", "E_PP_FORMAT", "root")


def test_binary_and_encrypted_files() -> None:
    fails(b"PORTFOLIO\x01" + b"\x00" * 64, "E_PP_FORMAT", "encrypted")
    fails(b"PK\x03\x04" + b"\x00" * 64, "E_PP_FORMAT", "zip")


def test_depth_limit() -> None:
    def nested(levels: int) -> bytes:
        return b"<client>" + b"<a>" * (levels - 1) + b"</a>" * (levels - 1) + b"</client>"

    fails(nested(65), "E_FILE_LIMIT", "depth")
    with pytest.raises(ImportError_) as caught:
        flatten(nested(64), LIMITS)  # allowed depth, but no version
    assert caught.value.code == "E_PP_FORMAT"
    with pytest.raises(FileLimitExceeded):
        flatten(nested(200), LIMITS)


def test_element_limit() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    for _ in range(100):
        cash.add("filler")
    small = Limits(max_xml_elements=50)
    fails(doc.bytes(), "E_FILE_LIMIT", "elements", small)
    flatten(doc.bytes(), LIMITS)


def test_size_limit() -> None:
    fails(Doc().bytes(), "E_FILE_LIMIT", "bytes", Limits(max_bytes=20))


def test_row_limit() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    for day in range(1, 20):
        doc.cash(cash, "DEPOSIT", f"2024-01-{day:02d}", 100)
    fails(doc.bytes(), "E_FILE_LIMIT", "rows", Limits(max_rows=10, max_xml_elements=10_000))


def test_prices_do_not_stay_in_the_tree() -> None:
    doc = Doc()
    prices = tuple(
        (f"2024-{m:02d}-{d:02d}", 1_000_000_000 + d) for m in range(1, 7) for d in range(1, 28)
    )
    doc.security("Fondo", prices=prices)
    document = read(doc.bytes())
    assert len(document.prices["security:1"]) == len(prices)
    assert document.securities[0].price_count == len(prices)


def test_ignored_sections_are_counted() -> None:
    doc = Doc()
    doc.root.children[3].add("watchlist")  # watchlists
    doc.root.children[3].add("watchlist")
    document = read(doc.bytes())
    assert document.ignored["watchlists"] == 2
    _document, result = mapped(doc)
    assert result.counts["ignored:watchlists"] == 2


def test_text_is_cleaned() -> None:
    doc = Doc()
    doc.account("Caja\u202e con \x07 control  y    espacios")
    document = read(doc.bytes().replace(b"\x07", b" "))
    assert document.accounts[0].name == "Caja con control y espacios"


def test_sheet_names_are_stable() -> None:
    assert tuple(SHEETS) == ("meta", "accounts", "securities", "prices", "transactions")
    assert flatten(Doc().bytes(), LIMITS).file_type is FileType.PP_XML


# --------------------------------------------------------------------------- mapping


def test_every_account_type_maps() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Acción QZ", isin="QZ0000000009")
    port = doc.portfolio("Cartera", cash)
    for kind, cents, expected, sign in (
        ("DEPOSIT", 1000, MovementType.CONTRIBUTION, 1),
        ("REMOVAL", 200, MovementType.WITHDRAWAL, -1),
        ("INTEREST", 30, MovementType.INTEREST, 1),
        ("INTEREST_CHARGE", 4, MovementType.FEE, -1),
        ("FEES", 5, MovementType.FEE, -1),
        ("FEES_REFUND", 6, MovementType.FEE, 1),
        ("TAXES", 7, MovementType.TAX, -1),
        ("TAX_REFUND", 8, MovementType.TAX, 1),
    ):
        doc.cash(cash, kind, "2024-02-01T10:00", cents)
        _doc, result = mapped(doc)
        draft = result.drafts[-1]
        assert (draft.type, draft.amount) == (expected, Decimal(sign * cents) / 100), kind
    doc.cash(
        cash,
        "DIVIDENDS",
        "2024-02-02",
        810,
        security=sec,
        units=(doc.unit("TAX", "EUR", 150), doc.unit("FEE", "EUR", 40)),
    )
    doc.trade(port, cash, sec, "BUY", "2024-02-01", 10_000, 500_000_000)
    _doc, result = mapped(doc)
    dividend = next(d for d in result.drafts if d.type is MovementType.DIVIDEND)
    assert (dividend.amount, dividend.tax, dividend.fee) == (
        Decimal("8.10"),
        Decimal("1.50"),
        Decimal("0.40"),
    )
    assert dividend.account_key == "portfolio:1"  # the portfolio that holds the security
    assert result.issues == []


def test_income_without_a_holding_portfolio_stays_in_the_cash_account() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Acción QZ", isin="QZ0000000009")
    doc.cash(cash, "DIVIDENDS", "2024-02-02", 810, security=sec)
    _doc, result = mapped(doc)
    assert result.drafts[0].account_key == "account:1"


def test_two_portfolios_sharing_a_reference_account_keep_income_in_cash() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Acción QZ", isin="QZ0000000009")
    p1, p2 = doc.portfolio("Uno", cash), doc.portfolio("Dos", cash)
    doc.trade(p1, cash, sec, "BUY", "2024-02-01", 1000, 100_000_000)
    doc.trade(p2, cash, sec, "BUY", "2024-02-01", 1000, 100_000_000)
    doc.cash(cash, "DIVIDENDS", "2024-02-02", 100, security=sec)
    _doc, result = mapped(doc)
    assert (
        next(d for d in result.drafts if d.type is MovementType.DIVIDEND).account_key == "account:1"
    )


def test_sell_and_forex_price() -> None:
    doc = Doc()
    cash = doc.account("Caja", "EUR")
    usd = doc.security("Acción USD", "USD", isin="QZ0000000017")
    port = doc.portfolio("Cartera", cash)
    # 10 shares bought for 90.00 EUR gross + 1.00 fee, the gross is 100.00 USD at 0.9
    doc.trade(
        port,
        cash,
        usd,
        "BUY",
        "2024-01-02",
        9100,
        1_000_000_000,
        units=(
            doc.unit("FEE", "EUR", 100),
            doc.unit("GROSS_VALUE", "EUR", 9000, ("USD", 10000, "0.9")),
        ),
    )
    doc.trade(
        port,
        cash,
        usd,
        "SELL",
        "2024-03-02",
        9300,
        500_000_000,
        units=(
            doc.unit("FEE", "EUR", 100),
            doc.unit("TAX", "EUR", 200),
            doc.unit("GROSS_VALUE", "EUR", 9600, ("USD", 10667, "0.9")),
        ),
    )
    _doc, result = mapped(doc)
    buy, sell = result.drafts
    assert (buy.type, buy.amount, buy.units, buy.price, buy.currency) == (
        MovementType.BUY,
        Decimal("-91.00"),
        Decimal(10),
        Decimal("10"),
        "EUR",
    )
    assert (sell.type, sell.amount, sell.units, sell.fee, sell.tax) == (
        MovementType.SELL,
        Decimal("93.00"),
        Decimal(-5),
        Decimal("1.00"),
        Decimal("2.00"),
    )
    assert sell.price == Decimal("21.334")  # 106.67 USD / 5


def test_foreign_trade_without_forex_has_no_price() -> None:
    doc = Doc()
    cash = doc.account("Caja", "EUR")
    usd = doc.security("Acción USD", "USD", isin="QZ0000000017")
    port = doc.portfolio("Cartera", cash)
    doc.trade(port, cash, usd, "BUY", "2024-01-02", 9100, 1_000_000_000)
    _doc, result = mapped(doc)
    assert result.drafts[0].price is None and result.issues == []


def test_trade_booked_to_another_cash_account_sets_cash_account() -> None:
    doc = Doc()
    main, other = doc.account("Principal"), doc.account("Otra")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", main)
    doc.trade(port, other, sec, "BUY", "2024-01-02", 5000, 100_000_000)
    doc.trade(port, main, sec, "BUY", "2024-01-03", 5000, 100_000_000)
    _doc, result = mapped(doc)
    assert [d.cash_account_key for d in result.drafts] == ["account:2", None]
    assert {d.account_key for d in result.drafts} == {"portfolio:1"}


def test_portfolio_without_reference_account() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Sin referencia", None)
    doc.trade(port, cash, sec, "BUY", "2024-01-02", 5000, 100_000_000)
    document, result = mapped(doc)
    assert document.accounts[1].reference is None and document.accounts[1].currency == "EUR"
    assert result.drafts[0].cash_account_key == "account:1"


def test_cash_transfers_pair_with_their_own_dates() -> None:
    doc = Doc()
    one, two = doc.account("Uno"), doc.account("Dos", "EUR")
    doc.transfer("account-transfer", one, two, "2024-02-01T10:00", "2024-02-04T09:00", 5000, 5000)
    _doc, result = mapped(doc)
    out, inn = result.drafts
    assert (out.type, out.amount, out.day, out.peer) == (
        MovementType.TRANSFER_OUT,
        Decimal("-50.00"),
        date(2024, 2, 1),
        1,
    )
    assert (inn.type, inn.amount, inn.day, inn.peer) == (
        MovementType.TRANSFER_IN,
        Decimal("50.00"),
        date(2024, 2, 4),
        0,
    )
    assert (out.account_key, inn.account_key) == ("account:1", "account:2")


def test_cash_transfer_between_currencies_keeps_each_amount() -> None:
    doc = Doc()
    eur, usd = doc.account("EUR"), doc.account("USD", "USD")
    _t_out, t_in = doc.transfer(
        "account-transfer", eur, usd, "2024-02-01", "2024-02-01", 5000, 5400
    )
    t_in.children[2].text = "USD"  # currencyCode of the incoming leg
    _doc, result = mapped(doc)
    assert [(d.currency, d.amount) for d in result.drafts] == [
        ("EUR", Decimal("-50.00")),
        ("USD", Decimal("54.00")),
    ]


def test_portfolio_transfer_pairs_securities() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    p1, p2 = doc.portfolio("Uno", cash), doc.portfolio("Dos", cash)
    doc.trade(p1, cash, sec, "BUY", "2024-01-02", 5000, 500_000_000)
    doc.transfer(
        "portfolio-transfer",
        p1,
        p2,
        "2024-02-01",
        "2024-02-03",
        6000,
        6000,
        security=sec,
        shares=500_000_000,
    )
    _doc, result = mapped(doc)
    out, inn = result.drafts[1:]
    assert (out.type, out.units, out.amount, out.price, out.account_key) == (
        MovementType.TRANSFER_OUT,
        Decimal(-5),
        Decimal(0),
        Decimal("12"),
        "portfolio:1",
    )
    assert (inn.type, inn.units, inn.amount, inn.account_key, inn.day) == (
        MovementType.TRANSFER_IN,
        Decimal(5),
        Decimal(0),
        "portfolio:2",
        date(2024, 2, 3),
    )
    assert out.peer == 2 and inn.peer == 1


def test_deliveries_are_classified_by_the_user() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", cash)
    doc.delivery(port, sec, "DELIVERY_INBOUND", "2024-01-02", 5050, 500_000_000)
    doc.delivery(port, sec, "DELIVERY_OUTBOUND", "2024-02-02", 2000, 100_000_000)
    document = read(doc.bytes())
    _doc, default = mapped(doc)
    assert default.deliveries == [1, 2]
    assert [(d.type, d.units, d.cost_override) for d in default.drafts] == [
        (MovementType.TRANSFER_IN, Decimal(5), Decimal("50.50")),
        (MovementType.TRANSFER_OUT, Decimal(-1), None),
    ]
    result = map_document(document, {1: "adjustment", 2: "adjustment"})
    assert [(d.type, d.units, d.description) for d in result.drafts] == [
        (MovementType.ADJUSTMENT, Decimal(5), "Portfolio Performance"),
        (MovementType.ADJUSTMENT, Decimal(-1), "Portfolio Performance"),
    ]


def test_invalid_rows_are_reported_with_row_and_field() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", cash)
    doc.cash(cash, "WHATEVER", "2024-01-02", 100)  # tx 1: unknown type
    doc.cash(cash, "DEPOSIT", "2024-01-02", -100)  # tx 2: negative amount
    doc.cash(cash, "DIVIDENDS", "2024-01-02", 100)  # tx 3: dividend without security
    doc.cash(cash, "DEPOSIT", "1800-01-02", 100)  # tx 4: date out of range
    doc.cash(cash, "BUY", "2024-01-02", 100, security=sec)  # tx 5: cash side, no portfolio side
    doc.cash(cash, "DEPOSIT", "2024-01-03", 0)  # tx 6: zero amount, skipped
    doc.delivery(port, sec, "DELIVERY_INBOUND", "2024-01-02", 100, 0)  # tx 7: no shares
    _doc, result = mapped(doc)
    found = {(i.ref.sheet, i.ref.row): (i.code, i.field) for i in result.issues}
    assert found == {
        (4, 1): ("E_PP_TYPE", "type"),
        (4, 2): ("E_PP_AMOUNT", "amount"),
        (4, 3): ("E_PP_REF", "security"),
        (4, 4): ("E_PP_DATE", "date"),
        (4, 5): ("E_PP_CROSS_ENTRY", "crossEntry"),
        (4, 7): ("E_PP_SHARES", "shares"),
    }
    assert result.counts["skipped"] == 1


def test_inconsistent_cross_entries_are_errors() -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", cash)
    a_tx, _p_tx = doc.trade(port, cash, sec, "BUY", "2024-01-02", 5000, 100_000_000)
    a_tx.children[3].text = "5100"  # the cash side books another amount
    one, two = doc.portfolio("Uno", cash), doc.portfolio("Dos", cash)
    other = doc.security("Otro", isin="QZ0000000017")
    t_out, _t_in = doc.transfer(
        "portfolio-transfer",
        one,
        two,
        "2024-02-01",
        "2024-02-02",
        100,
        100,
        security=sec,
        shares=100_000_000,
    )
    t_out.children[4].target = other  # type: ignore[attr-defined]
    _doc, result = mapped(doc)
    assert {i.code for i in result.issues} == {"E_PP_CROSS_ENTRY"}
    assert len(result.issues) >= 2
