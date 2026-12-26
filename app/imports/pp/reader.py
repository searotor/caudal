"""Portfolio Performance XML reader (SPEC 6.1). Runs inside the sandboxed child process.

``read_pp_workbook`` parses the file with ``defusedxml`` (no DTD, no entities, no external
resources), enforces the element and depth limits while parsing, resolves the XStream references
with the bounded resolver of ``refs.py`` and flattens the object graph into typed tables (a
``Workbook``), so the parent process only receives plain cells. Nothing is evaluated.

Sheets (columns in ``SHEETS``): ``meta``, ``accounts`` (cash accounts and portfolios),
``securities``, ``prices`` and ``transactions``. Money is divided by 100, shares and quotes by the
factor of the file version (``format.factors_for``), so every number is a ``Decimal`` of real units.
"""

from __future__ import annotations

import io
import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Final

import defusedxml.ElementTree as DET
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError

from app.imports.pp.format import (
    PP_VERSION_MAX,
    PP_VERSION_MIN,
    factors_for,
    is_supported,
)
from app.imports.pp.refs import Element, RefResolver
from app.imports.types import (
    CellValue,
    FileLimitExceeded,
    FileType,
    ImportError_,
    Limits,
    Sheet,
    UnsupportedFile,
    Workbook,
)

E_PP_FORMAT: Final = "E_PP_FORMAT"
E_PP_VERSION: Final = "E_PP_VERSION"

SHEET_META: Final = 0
SHEET_ACCOUNTS: Final = 1
SHEET_SECURITIES: Final = 2
SHEET_PRICES: Final = 3
SHEET_TRANSACTIONS: Final = 4

SHEETS: Final[dict[str, tuple[str, ...]]] = {
    "meta": ("name", "value"),
    "accounts": ("key", "kind", "name", "currency", "reference", "retired"),
    "securities": ("key", "name", "isin", "ticker", "currency", "retired", "price_count"),
    "prices": ("security", "date", "price"),
    "transactions": (
        "key",
        "owner",
        "type",
        "datetime",
        "currency",
        "amount",
        "security",
        "shares",
        "cross",
        "peer",
        "fee",
        "tax",
        "gross_currency",
        "gross_amount",
        "rate",
        "uuid",
    ),
}

# Top-level elements of <client> that are counted and discarded (SPEC 6.1 "se ignoran").
IGNORED_SECTIONS: Final = frozenset(
    {
        "watchlists",
        "plans",
        "taxonomies",
        "dashboards",
        "properties",
        "settings",
        "consumerPriceIndeces",
        "rootCategory",
        "industryTaxonomyId",
    }
)
_DATETIME: Final = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:T([0-9]{2}:[0-9]{2})(?::([0-9]{2})(?:\.[0-9]{1,9})?)?)?"
)
_INT: Final = re.compile(r"-?[0-9]{1,18}")
_CURRENCY: Final = re.compile(r"[A-Z]{3}")
_UUID: Final = re.compile(r"[0-9A-Fa-f-]{8,64}")
_BAD_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_CROSS_KINDS: Final = {
    "buysell": ("portfolioTransaction", "accountTransaction"),
    "account-transfer": ("transactionFrom", "transactionTo"),
    "portfolio-transfer": ("transactionFrom", "transactionTo"),
}


def _bad(detail: str) -> UnsupportedFile:
    return UnsupportedFile(E_PP_FORMAT, detail)


def clean_text(value: str | None, max_chars: int) -> str | None:
    """NFC text without control, format or private-use characters, trimmed and truncated."""
    if value is None:
        return None
    text = unicodedata.normalize("NFC", value)
    text = "".join(c for c in text if unicodedata.category(c) not in _BAD_CATEGORIES)
    text = " ".join(text.split())[:max_chars].strip()
    return text or None


# --------------------------------------------------------------------------- parsing


class _Tree:
    def __init__(
        self,
        root: Element,
        parents: dict[Element, Element],
        ids: dict[str, Element],
        prices: dict[Element, list[tuple[str, str]]],
        ignored: dict[str, int],
    ) -> None:
        self.root = root
        self.parents = parents
        self.ids = ids
        self.prices = prices
        self.ignored = ignored


def _parse(data: bytes, limits: Limits) -> _Tree:
    """Parse with the element/depth limits applied while reading.

    ``<price>`` children of a security are moved into a side list and removed from the tree
    (nothing references them), and the ignored top-level sections are counted and emptied, so
    memory stays proportional to what is imported.
    """
    parents: dict[Element, Element] = {}
    ids: dict[str, Element] = {}
    prices: dict[Element, list[tuple[str, str]]] = {}
    ignored: dict[str, int] = {}
    stack: list[Element] = []
    root: Element = None
    count = 0
    try:
        for event, element in DET.iterparse(
            io.BytesIO(data), events=("start", "end"), forbid_dtd=True
        ):
            if event == "start":
                count += 1
                if count > limits.max_xml_elements:
                    raise FileLimitExceeded("E_FILE_LIMIT", "elements")
                if len(stack) >= limits.max_xml_depth:
                    raise FileLimitExceeded("E_FILE_LIMIT", "depth")
                if stack:
                    parents[element] = stack[-1]
                else:
                    root = element
                    if element.tag != "client":
                        raise _bad("root")
                ident = element.get("id")
                if ident is not None:
                    if ident in ids and root.get("id") is not None:
                        raise _bad("id_duplicate")
                    ids.setdefault(ident, element)
                stack.append(element)
                continue
            stack.pop()
            if not stack:
                continue
            parent = stack[-1]
            if (
                element.tag == "price"
                and parent.tag == "prices"
                and len(stack) >= 2
                and stack[-2].tag == "security"
            ):
                prices.setdefault(parent, []).append(
                    (element.get("t") or "", element.get("v") or "")
                )
                parent.remove(element)
                parents.pop(element, None)
            elif len(stack) == 1 and element.tag in IGNORED_SECTIONS:
                ignored[element.tag] = len(element)
                element.clear()
    except DefusedXmlException:
        raise _bad("xml_forbidden") from None
    except (ParseError, ValueError, OverflowError, RecursionError):
        # ValueError: a multi-byte encoding declaration that expat cannot take
        raise _bad("xml") from None
    if root is None:
        raise _bad("root")
    return _Tree(root, parents, ids, prices, ignored)


# --------------------------------------------------------------------------- helpers


class _Flattener:
    def __init__(self, tree: _Tree, version: int) -> None:
        self.tree = tree
        self.factors = factors_for(version)
        self.id_mode = tree.root.get("id") is not None
        self.refs = RefResolver(tree.parents, tree.ids, id_mode=self.id_mode)

    # -- element access
    def child(self, element: Element, tag: str) -> Element | None:
        for c in element:
            if c.tag == tag:
                return self.refs.deref(c)
        return None

    def text(self, element: Element, tag: str) -> str | None:
        c = self.child(element, tag)
        if c is None:
            return None
        return (c.text or "").strip()

    def integer(self, text: str | None, default: int | None = None) -> int:
        if text is None:
            if default is None:
                raise _bad("missing")
            return default
        if _INT.fullmatch(text) is None:
            raise _bad("number")
        return int(text)

    def currency(self, text: str | None, default: str = "EUR") -> str:
        value = text if text else default
        if _CURRENCY.fullmatch(value) is None:
            raise _bad("currency")
        return value

    def when(self, text: str | None) -> datetime:
        match = _DATETIME.fullmatch(text or "")
        if match is None:
            raise _bad("date")
        day, hhmm, seconds = match.group(1), match.group(2) or "00:00", match.group(3) or "00"
        try:
            return datetime.fromisoformat(f"{day}T{hhmm}:{seconds}")
        except ValueError:
            raise _bad("date") from None

    def decimal(self, text: str | None) -> Decimal:
        if text is None or not text or len(text) > 40:
            raise _bad("number")
        try:
            value = Decimal(text)
        except InvalidOperation:
            raise _bad("number") from None
        if not value.is_finite():
            raise _bad("number")
        return value

    def money(self, element: Element | None) -> tuple[str, Decimal] | None:
        if element is None:
            return None
        amount = self.integer(element.get("amount"))
        return (
            self.currency(element.get("currency")),
            Decimal(amount) / Decimal(self.factors.amount),
        )

    # -- lists of defining elements, in document order, each once
    def listed(self, section: str) -> list[Element]:
        """Defining elements of a list, once each. A target inlined in a cross entry carries the
        name of the field (``portfolioTo``, ``transactionFrom``...), not the alias of the list."""
        container = self.child(self.tree.root, section)
        found: list[Element] = []
        seen: set[Element] = set()
        if container is None:
            return found
        for c in container:
            target = self.refs.deref(c)
            if target not in seen:
                seen.add(target)
                found.append(target)
        return found


def flatten(data: bytes, limits: Limits) -> Workbook:
    if data.startswith(b"PORTFOLIO"):
        raise _bad("encrypted")
    if data.startswith(b"PK\x03\x04"):
        raise _bad("zip")
    if len(data) > limits.max_bytes:
        raise FileLimitExceeded("E_FILE_LIMIT", "bytes")
    tree = _parse(data, limits)
    version_text = (next((c.text for c in tree.root if c.tag == "version"), None) or "").strip()
    if _INT.fullmatch(version_text) is None:
        raise _bad("version")
    version = int(version_text)
    if not is_supported(version):
        raise ImportError_(E_PP_VERSION, f"v{version}.range{PP_VERSION_MIN}-{PP_VERSION_MAX}")
    fl = _Flattener(tree, version)
    base_currency = fl.currency(fl.text(tree.root, "baseCurrency"))

    securities = fl.listed("securities")
    cash = fl.listed("accounts")
    portfolios = fl.listed("portfolios")
    sec_key = {e: f"security:{n}" for n, e in enumerate(securities, 1)}
    cash_key = {e: f"account:{n}" for n, e in enumerate(cash, 1)}
    port_key = {e: f"portfolio:{n}" for n, e in enumerate(portfolios, 1)}
    owner_key = {**cash_key, **port_key}

    meta_rows: list[tuple[CellValue, ...]] = [
        ("version", Decimal(version)),
        ("base_currency", base_currency),
    ]
    for name in sorted(tree.ignored):
        meta_rows.append((f"ignored:{name}", Decimal(tree.ignored[name])))

    account_rows: list[tuple[CellValue, ...]] = []
    for element in cash:
        account_rows.append(
            (
                cash_key[element],
                "cash",
                clean_text(fl.text(element, "name"), 80) or "",
                fl.currency(fl.text(element, "currencyCode")),
                None,
                fl.text(element, "isRetired") == "true",
            )
        )
    cash_currency = {cash_key[e]: str(r[3]) for e, r in zip(cash, account_rows, strict=True)}
    for element in portfolios:
        ref = fl.child(element, "referenceAccount")
        ref_key: str | None = None
        if ref is not None:
            ref_key = cash_key.get(ref)
            if ref_key is None:
                raise _bad("reference_account")
        account_rows.append(
            (
                port_key[element],
                "portfolio",
                clean_text(fl.text(element, "name"), 80) or "",
                cash_currency[ref_key] if ref_key is not None else base_currency,
                ref_key,
                fl.text(element, "isRetired") == "true",
            )
        )

    security_rows: list[tuple[CellValue, ...]] = []
    price_rows: list[tuple[CellValue, ...]] = []
    for element in securities:
        key = sec_key[element]
        listed = _price_lists(tree, element)
        count = 0
        for day_text, value_text in listed:
            when = fl.when(day_text).date()
            value = fl.integer(value_text)
            price_rows.append((key, when, Decimal(value) / Decimal(fl.factors.quotes)))
            count += 1
        security_rows.append(
            (
                key,
                clean_text(fl.text(element, "name"), 120) or "",
                clean_text(fl.text(element, "isin"), 12),
                clean_text(fl.text(element, "tickerSymbol"), 20),
                fl.currency(fl.text(element, "currencyCode")),
                fl.text(element, "isRetired") == "true",
                Decimal(count),
            )
        )

    transaction_rows = _transactions(fl, cash, portfolios, sec_key, owner_key)
    sheets = {
        "meta": meta_rows,
        "accounts": account_rows,
        "securities": security_rows,
        "prices": price_rows,
        "transactions": transaction_rows,
    }
    for name, rows in sheets.items():
        if len(rows) > limits.max_rows:
            raise FileLimitExceeded("E_FILE_LIMIT", f"rows.{name}")
    return Workbook(
        FileType.PP_XML,
        tuple(Sheet(name, tuple(rows)) for name, rows in sheets.items()),
    )


def _price_lists(tree: _Tree, security: Element) -> list[tuple[str, str]]:
    for c in security:
        if c.tag == "prices":
            return tree.prices.get(c, [])
    return []


def _transactions(
    fl: _Flattener,
    cash: list[Element],
    portfolios: list[Element],
    sec_key: dict[Element, str],
    owner_key: dict[Element, str],
) -> list[tuple[CellValue, ...]]:
    ordered: list[tuple[Element, Element]] = []  # (transaction element, owner element)
    index: dict[Element, int] = {}
    for owners in (cash, portfolios):
        for owner in owners:
            container = fl.child(owner, "transactions")
            if container is None:
                continue
            for c in container:
                tx = fl.refs.deref(c)
                if tx not in index:
                    index[tx] = len(ordered) + 1
                    ordered.append((tx, owner))
    rows: list[tuple[CellValue, ...]] = []
    for number, (tx, owner) in enumerate(ordered, 1):
        security = fl.child(tx, "security")
        security_key: str | None = None
        if security is not None:
            security_key = sec_key.get(security)
            if security_key is None:
                raise _bad("security_ref")
        cross, peer = _cross(fl, tx, index)
        fee = Decimal(0)
        tax = Decimal(0)
        gross: tuple[str, Decimal, Decimal] | None = None
        units = fl.child(tx, "units")
        for unit in units if units is not None else ():
            u = fl.refs.deref(unit)
            kind = u.get("type")
            amount = fl.money(fl.child(u, "amount"))
            if amount is None:
                raise _bad("unit")
            if kind == "FEE":
                fee += amount[1]
            elif kind == "TAX":
                tax += amount[1]
            elif kind == "GROSS_VALUE" and gross is None:
                forex = fl.money(fl.child(u, "forex"))
                if forex is not None:
                    gross = (forex[0], forex[1], fl.decimal(fl.text(u, "exchangeRate")))
        uuid = fl.text(tx, "uuid")
        rows.append(
            (
                f"tx:{number}",
                owner_key[owner],
                fl.text(tx, "type") or "",
                fl.when(fl.text(tx, "date")),
                fl.currency(fl.text(tx, "currencyCode")),
                Decimal(fl.integer(fl.text(tx, "amount"))) / Decimal(fl.factors.amount),
                security_key,
                Decimal(fl.integer(fl.text(tx, "shares"), 0)) / Decimal(fl.factors.shares),
                cross,
                None if peer is None else f"tx:{peer}",
                fee,
                tax,
                None if gross is None else gross[0],
                None if gross is None else gross[1],
                None if gross is None else gross[2],
                uuid if uuid is not None and _UUID.fullmatch(uuid) else None,
            )
        )
    return rows


def _cross(fl: _Flattener, tx: Element, index: dict[Element, int]) -> tuple[str | None, int | None]:
    entry = fl.child(tx, "crossEntry")
    if entry is None:
        return None, None
    kind = entry.get("class")
    fields: tuple[str, str] | None = _CROSS_KINDS.get(kind or "")
    if fields is None:
        return None, None
    members: list[Element] = []
    for name in fields:
        member = fl.child(entry, name)
        if member is not None:
            members.append(member)
    others = [m for m in members if m is not tx]
    if len(members) != 2 or len(others) != 1:
        return kind, None
    return kind, index.get(others[0])


# Public entry point used by ``read_workbook`` in the child process.
def read_pp_workbook(data: bytes, limits: Limits) -> Workbook:
    return flatten(data, limits)
