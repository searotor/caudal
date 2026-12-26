"""The flattened Portfolio Performance document as the parent process sees it.

``document_from_workbook`` rebuilds typed records from the tables produced by the reader in the
child process and validates every cell: the child is not trusted (SPEC 6 step 2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Final, Literal

from app.imports.pp.reader import SHEETS
from app.imports.types import CellValue, UnsupportedFile, Workbook

E_PP_FORMAT: Final = "E_PP_FORMAT"
_KEY: Final = re.compile(r"(account|portfolio|security|tx):[1-9][0-9]{0,9}")
_CURRENCY: Final = re.compile(r"[A-Z]{3}")


@dataclass(frozen=True, slots=True)
class PpAccount:
    key: str
    kind: Literal["cash", "portfolio"]
    name: str
    currency: str
    reference: str | None
    retired: bool


@dataclass(frozen=True, slots=True)
class PpSecurity:
    key: str
    name: str
    isin: str | None
    ticker: str | None
    currency: str
    retired: bool
    price_count: int


@dataclass(frozen=True, slots=True)
class PpTx:
    number: int  # 1-based row of the transactions sheet; ``SourceRef(4, number)``
    key: str
    owner: str
    type: str
    when: datetime
    currency: str
    amount: Decimal
    security: str | None
    shares: Decimal
    cross: str | None
    peer: str | None
    fee: Decimal
    tax: Decimal
    gross_currency: str | None
    gross_amount: Decimal | None
    rate: Decimal | None
    uuid: str | None


@dataclass(slots=True)
class PpDocument:
    version: int
    base_currency: str
    ignored: dict[str, int]
    accounts: list[PpAccount]
    securities: list[PpSecurity]
    prices: dict[str, list[tuple[date, Decimal]]]
    txs: list[PpTx] = field(default_factory=list)


def _bad() -> UnsupportedFile:
    return UnsupportedFile(E_PP_FORMAT, "shape")


def _str(cell: CellValue, *, optional: bool = False) -> str | None:
    if cell is None and optional:
        return None
    if isinstance(cell, str):
        return cell
    raise _bad()


def _text(cell: CellValue) -> str:
    if isinstance(cell, str):
        return cell
    raise _bad()


def _dec(cell: CellValue, *, optional: bool = False) -> Decimal | None:
    if cell is None and optional:
        return None
    if isinstance(cell, Decimal) and cell.is_finite():
        return cell
    raise _bad()


def _num(cell: CellValue) -> Decimal:
    if isinstance(cell, Decimal) and cell.is_finite():
        return cell
    raise _bad()


def _bool(cell: CellValue) -> bool:
    if isinstance(cell, bool):
        return cell
    raise _bad()


def _key(cell: CellValue, *, optional: bool = False) -> str | None:
    value = _str(cell, optional=optional)
    if value is not None and _KEY.fullmatch(value) is None:
        raise _bad()
    return value


def _ccy(cell: CellValue, *, optional: bool = False) -> str | None:
    value = _str(cell, optional=optional)
    if value is not None and _CURRENCY.fullmatch(value) is None:
        raise _bad()
    return value


def document_from_workbook(book: Workbook) -> PpDocument:
    names = tuple(s.name for s in book.sheets)
    if names != tuple(SHEETS):
        raise _bad()
    sheets = {s.name: s.rows for s in book.sheets}
    for name, columns in SHEETS.items():
        if name == "meta":
            continue
        if any(len(row) != len(columns) for row in sheets[name]):
            raise _bad()
    version = 0
    base = ""
    ignored: dict[str, int] = {}
    for row in sheets["meta"]:
        if len(row) != 2:
            raise _bad()
        label = _text(row[0])
        if label == "version":
            version = int(_num(row[1]))
        elif label == "base_currency":
            base = _text(row[1])
        elif label.startswith("ignored:"):
            ignored[label[8:]] = int(_num(row[1]))
        else:
            raise _bad()
    if version < 1 or _CURRENCY.fullmatch(base) is None:
        raise _bad()
    accounts = [
        PpAccount(
            key=_text(_key(r[0])),
            kind="cash" if r[1] == "cash" else "portfolio",
            name=_text(r[2]),
            currency=_text(_ccy(r[3])),
            reference=_key(r[4], optional=True),
            retired=_bool(r[5]),
        )
        for r in sheets["accounts"]
    ]
    if any(r[1] not in ("cash", "portfolio") for r in sheets["accounts"]):
        raise _bad()
    securities = [
        PpSecurity(
            key=_text(_key(r[0])),
            name=_text(r[1]),
            isin=_str(r[2], optional=True),
            ticker=_str(r[3], optional=True),
            currency=_text(_ccy(r[4])),
            retired=_bool(r[5]),
            price_count=int(_num(r[6])),
        )
        for r in sheets["securities"]
    ]
    prices: dict[str, list[tuple[date, Decimal]]] = {}
    for r in sheets["prices"]:
        day = r[1]
        if not isinstance(day, date) or isinstance(day, datetime):
            raise _bad()
        prices.setdefault(_text(_key(r[0])), []).append((day, _num(r[2])))
    txs = []
    for number, r in enumerate(sheets["transactions"], 1):
        when = r[3]
        if not isinstance(when, datetime):
            raise _bad()
        txs.append(
            PpTx(
                number=number,
                key=_text(_key(r[0])),
                owner=_text(_key(r[1])),
                type=_text(r[2]),
                when=when,
                currency=_text(_ccy(r[4])),
                amount=_num(r[5]),
                security=_key(r[6], optional=True),
                shares=_num(r[7]),
                cross=_str(r[8], optional=True),
                peer=_key(r[9], optional=True),
                fee=_num(r[10]),
                tax=_num(r[11]),
                gross_currency=_ccy(r[12], optional=True),
                gross_amount=_dec(r[13], optional=True),
                rate=_dec(r[14], optional=True),
                uuid=_str(r[15], optional=True),
            )
        )
    return PpDocument(version, base, ignored, accounts, securities, prices, txs)
