"""Strict parser for numbers coming from untrusted input (SPEC 4.1, THREAT_MODEL SUB-T5).

Accepted grammar (already normalised by the caller: no thousands separators, '.' as decimal
separator, no surrounding spaces)::

    [+-]? digit{1,18} ( '.' digit{1,12} )?

Everything else (exponents, NaN, Infinity, sNaN, whitespace, non-ASCII digits, huge inputs) is
rejected with a code, never echoing the offending value.
"""

from __future__ import annotations

import re
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)

MAX_INPUT_CHARS = 40
MAX_INT_DIGITS = 18
MAX_DECIMALS = 12
DOMAIN_LIMIT = Decimal(10) ** 15  # |x| < 10^15 (SPEC 4.1)

_NUMBER_RE = re.compile(rf"[+-]?[0-9]{{1,{MAX_INT_DIGITS}}}(?:\.[0-9]{{1,{MAX_DECIMALS}}})?")

_PARSE_CONTEXT = Context(
    prec=60,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)


class NumberError(ValueError):
    """Invalid number. `code` is a closed error code; the message never contains the input."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse_decimal(text: str) -> Decimal:
    """Parse an untrusted decimal string. Raises `NumberError` (E_NUMBER)."""
    if not isinstance(text, str) or len(text) > MAX_INPUT_CHARS:
        raise NumberError("E_NUMBER")
    if _NUMBER_RE.fullmatch(text) is None:
        raise NumberError("E_NUMBER")
    with localcontext(_PARSE_CONTEXT):
        try:
            value = Decimal(text)
        except (InvalidOperation, ValueError):  # pragma: no cover - the regex rules it out
            raise NumberError("E_NUMBER") from None
    if value.is_zero():
        value = abs(value)  # no negative zero
    return value


def parse_scaled(text: str, scale: int) -> Decimal:
    """Parse and apply the domain range and the column scale (SPEC 4.1).

    More decimals than `scale` are rejected (E_SCALE), never rounded.
    """
    value = parse_decimal(text)
    if abs(value) >= DOMAIN_LIMIT:
        raise NumberError("E_RANGE")
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int):  # pragma: no cover - finite by construction
        raise NumberError("E_NUMBER")
    if -exponent > scale:
        # Trailing zeros beyond the scale ('1.50000' with scale 4) are harmless.
        stripped = value.normalize(_PARSE_CONTEXT)
        stripped_exp = stripped.as_tuple().exponent
        if not isinstance(stripped_exp, int) or -stripped_exp > scale:
            raise NumberError("E_SCALE")
    return value
