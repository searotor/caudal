"""JSON form of the parsed rows kept in ``import_row.payload`` (SPEC 4.2, 6 step 7).

The payload holds the already normalised values of a row (never the raw cells), written without
floats: decimals are strings, dates ISO text. ``decode_row`` rebuilds the dataclass of
``app.imports.types`` so the preview can be recomputed from the stored rows after every decision.
Also ``deleted_rows``, which the rollbacks of both importers count with.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final, cast

from sqlalchemy import CursorResult, Result

from app.core.types import MovementType
from app.imports.types import (
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    ParsedRow,
    SourceRef,
)

KIND_MOVEMENT: Final = "movement"
KIND_CASH: Final = "cash"
KIND_POSITION: Final = "position"
KIND_PRICE: Final = "price"
KIND_ERROR: Final = "error"
KIND_IGNORED: Final = "ignored"

_NAME_MAX: Final = 200  # type texts kept for the preview only


def _enc(value: object) -> Any:
    if value is None or isinstance(value, str | bool | int):
        return value
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, MovementType):
        return value.value
    if isinstance(value, SourceRef):
        return [value.sheet, value.row, value.column]
    if isinstance(value, InstrumentKey):
        return key_to_json(value)
    raise TypeError("payload value")  # floats and anything else never get here


def key_to_json(key: InstrumentKey) -> dict[str, str | None]:
    return {"isin": key.isin, "ticker": key.ticker, "other_code": key.other_code, "name": key.name}


def key_from_json(data: Mapping[str, Any]) -> InstrumentKey:
    return InstrumentKey(
        isin=_opt_str(data.get("isin")),
        ticker=_opt_str(data.get("ticker")),
        other_code=_opt_str(data.get("other_code")),
        name=_opt_str(data.get("name")),
    )


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def ref_to_json(ref: SourceRef) -> list[int | None]:
    return [ref.sheet, ref.row, ref.column]


def ref_from_json(data: Any) -> SourceRef:
    sheet, row, column = data
    return SourceRef(int(sheet), int(row), None if column is None else int(column))


def _dec(v: Any) -> Decimal | None:
    return None if v is None else Decimal(v)


def _date(v: Any) -> date | None:
    return None if v is None else date.fromisoformat(v)


def _int(v: Any) -> int | None:
    return None if v is None else int(v)


def _str(v: Any) -> str | None:
    return None if v is None else str(v)


def _bool(v: Any) -> bool:
    return bool(v)


def _mtype(v: Any) -> MovementType:
    return MovementType(v)


def _ref(v: Any) -> SourceRef:
    return ref_from_json(v)


def _key(v: Any) -> InstrumentKey | None:
    return None if v is None else key_from_json(v)


_Conv = Callable[[Any], Any]
_SCHEMAS: Final[dict[str, tuple[type, dict[str, _Conv]]]] = {
    KIND_MOVEMENT: (
        ParsedMovement,
        {
            "ref": _ref,
            "account_ref": _str,
            "type": _mtype,
            "trade_date": _date,
            "value_date": _date,
            "instrument": _key,
            "units": _dec,
            "price": _dec,
            "amount": _dec,
            "currency": _str,
            "amount_base": _dec,
            "fee": _dec,
            "tax": _dec,
            "description": _str,
            "counterparty": _str,
            "external_id": _str,
            "transfer_ref": _str,
            "dedupe_key": _str,
            "proposed_category_id": _int,
            "split_from": _int,
            "split_to": _int,
            "transfer_value": _dec,  # SPEC 6.8.2; absent in earlier payloads
        },
    ),
    KIND_CASH: (
        ParsedCashLine,
        {
            "ref": _ref,
            "account_ref": _str,
            "type": _mtype,
            "trade_date": _date,
            "value_date": _date,
            "amount": _dec,
            "currency": _str,
            "balance": _dec,
            "description": _str,
            "counterparty": _str,
            "external_id": _str,
            "dedupe_key": _str,
            "proposed_category_id": _int,
            "by_sign": _bool,  # phase 7; absent in payloads stored before it (False)
        },
    ),
    KIND_POSITION: (
        ParsedPosition,
        {
            "ref": _ref,
            "account_ref": _str,
            "as_of": _date,
            "instrument": _key,
            "units": _dec,
            "price": _dec,
            "price_date": _date,
            "value": _dec,
            "cost": _dec,
            "currency": _str,
        },
    ),
    KIND_PRICE: (
        ParsedPrice,
        {"ref": _ref, "instrument": _key, "on": _date, "price": _dec, "currency": _str},
    ),
}
_KIND_OF: Final[dict[type, str]] = {cls: kind for kind, (cls, _) in _SCHEMAS.items()}


def kind_of(row: ParsedRow) -> str:
    return _KIND_OF[type(row)]


def encode_row(row: ParsedRow, extra: Mapping[str, Any] | None = None) -> str:
    """JSON payload of a parsed row (``k`` = which dataclass); ``extra`` adds flat keys."""
    if not is_dataclass(row):  # pragma: no cover - typing guard
        raise TypeError("row")
    data: dict[str, Any] = {"k": kind_of(row)}
    for f in fields(row):
        data[f.name] = _enc(getattr(row, f.name))
    if extra:
        data.update(extra)
    return json.dumps(data, separators=(",", ":"), sort_keys=True)


def decode_row(payload: str) -> ParsedRow:
    data = json.loads(payload)
    cls, schema = _SCHEMAS[data["k"]]
    row: ParsedRow = cls(**{name: conv(data.get(name)) for name, conv in schema.items()})
    return row


def payload_kind(payload: str | None) -> str | None:
    if payload is None:
        return None
    data = json.loads(payload)
    kind = data.get("k")
    return kind if isinstance(kind, str) else None


def error_payload(type_text: str | None, error: tuple[str, str | None]) -> str:
    """Payload of an error row without parsed values: its error (so it never depends on the
    status column, which the assembly rewrites) and the unmatched type text, for the preview."""
    data: dict[str, Any] = {"k": KIND_ERROR, "pe": [error[0], error[1]]}
    if type_text is not None:
        data["type_text"] = type_text[:_NAME_MAX]
    return json.dumps(data, separators=(",", ":"))


def type_text_of(payload: str | None) -> str | None:
    if payload is None:
        return None
    data = json.loads(payload)
    text = data.get("type_text")
    return text if isinstance(text, str) else None


def ignored_payload() -> str:
    return json.dumps({"k": KIND_IGNORED}, separators=(",", ":"))


def deleted_rows(result: Result[Any]) -> int:
    """Rows affected by a DML statement."""
    return int(cast("CursorResult[Any]", result).rowcount)
