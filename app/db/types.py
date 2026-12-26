"""Custom column types (SPEC 4.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
)

from sqlalchemy import Dialect, Text
from sqlalchemy.types import TypeDecorator

DOMAIN_LIMIT = Decimal(10) ** 15

_CONTEXT = Context(
    prec=60,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)


class DecimalText(TypeDecorator[Decimal]):
    """Exact decimal stored as fixed-scale TEXT.

    Write: finite `Decimal` only (no float, int, str), quantised to `scale` with
    ROUND_HALF_EVEN, |x| < 10^15, serialised with ``format(q, "f")``. Read: ``Decimal(text)``.
    """

    impl = Text
    cache_ok = True

    def __init__(self, scale: int) -> None:
        super().__init__()
        if not 0 <= scale <= 12:
            raise ValueError("scale out of range")
        self.scale = scale
        self._quantum = Decimal(1).scaleb(-scale)

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        # bool and float are rejected on purpose (int is not a Decimal either).
        if not isinstance(value, Decimal):
            raise TypeError("DecimalText accepts Decimal only")
        if not value.is_finite():
            raise ValueError("non-finite decimal")
        if abs(value) >= DOMAIN_LIMIT:
            raise ValueError("decimal out of range")
        quantized = value.quantize(self._quantum, rounding=ROUND_HALF_EVEN, context=_CONTEXT)
        if abs(quantized) >= DOMAIN_LIMIT:
            raise ValueError("decimal out of range")
        if quantized.is_zero():
            quantized = abs(quantized)  # never store "-0.0000"
        return format(quantized, "f")

    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        result = Decimal(value)
        if not result.is_finite():
            raise ValueError("non-finite decimal in database")
        return result

    def __repr__(self) -> str:
        return f"DecimalText({self.scale})"


MONEY = DecimalText(4)
UNITS = DecimalText(8)
PRICE = DecimalText(8)
RATE = DecimalText(10)
PCT = DecimalText(4)
INDEX_VALUE = DecimalText(6)


def utc_now_text() -> str:
    """Current UTC time as ISO 8601 text with 'Z' (SPEC 4.1)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
