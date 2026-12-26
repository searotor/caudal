"""Validation of identifiers sent to providers and of values received from them.

SPEC 7.1 / 7.4, THREAT_MODEL PRE-T2, PRE-T3, PRE-T4.
"""

from __future__ import annotations

import json
import re
import struct
import unicodedata
from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation
from typing import Any

from app.core.numbers import DOMAIN_LIMIT
from app.prices.types import ProviderError

ISIN_RE = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
TICKER_RE = re.compile(r"[A-Z0-9.^=-]{1,20}")
SYMBOL_RE = re.compile(r"[A-Za-z0-9._-]{1,40}")
CURRENCY_RE = re.compile(r"[A-Z]{3}")

MAX_TEXT = 120
PRICE_SCALE = 8
RATE_SCALE = 10
_PRICE_Q = Decimal(1).scaleb(-PRICE_SCALE)
_RATE_Q = Decimal(1).scaleb(-RATE_SCALE)
_CTX = Context(prec=40, rounding=ROUND_HALF_EVEN)

# Numbers in provider JSON: optional sign, digits, optional fraction; no exponent (SPEC 2.4).
_JSON_NUMBER_RE = re.compile(r"-?[0-9]{1,18}(?:\.[0-9]{1,24})?")


def isin_check_digit_ok(isin: str) -> bool:
    """ISO 6166 check digit (Luhn over the letter-expanded body)."""
    if not isinstance(isin, str) or ISIN_RE.fullmatch(isin) is None:
        return False
    digits = "".join(str(int(c, 36)) for c in isin[:-1])
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return (10 - total % 10) % 10 == int(isin[-1])


def valid_ticker(ticker: str) -> bool:
    return isinstance(ticker, str) and TICKER_RE.fullmatch(ticker) is not None


def valid_symbol(symbol: str) -> bool:
    return isinstance(symbol, str) and SYMBOL_RE.fullmatch(symbol) is not None


def require_symbol(symbol: str) -> str:
    if not valid_symbol(symbol):
        raise ProviderError("E_PROVIDER_SYMBOL")
    return symbol


def clean_text(value: Any) -> str | None:
    """Untrusted provider text: NFKC, no control or format characters, at most 120 chars."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value)
    text = "".join(c for c in text if unicodedata.category(c)[0] not in ("C",))
    text = " ".join(text.split())
    return text[:MAX_TEXT] or None


def clean_currency(value: Any) -> str | None:
    if isinstance(value, str) and CURRENCY_RE.fullmatch(value):
        return value
    return None


def _json_float(text: str) -> Decimal:
    if _JSON_NUMBER_RE.fullmatch(text) is None:
        raise ProviderError("E_PROVIDER_NUMBER")
    return Decimal(text)


def _json_int(text: str) -> int:
    if len(text) > 18:
        raise ProviderError("E_PROVIDER_NUMBER")
    return int(text)


def _json_constant(_text: str) -> Any:
    raise ProviderError("E_PROVIDER_NUMBER")  # NaN, Infinity, -Infinity


def loads_json(text: str) -> Any:
    """Parse provider JSON with exact decimals; NaN, Infinity and exponents are rejected."""
    try:
        return json.loads(
            text,
            parse_float=_json_float,
            parse_int=_json_int,
            parse_constant=_json_constant,
        )
    except ProviderError:
        raise
    except (ValueError, RecursionError):
        raise ProviderError("E_PROVIDER_FORMAT") from None


def _to_float32(x: float) -> float:
    return float(struct.unpack("<f", struct.pack("<f", x))[0])


def from_float32(value: Decimal) -> Decimal:
    """Undo the binary noise of a value that was stored as a 32-bit float by the provider.

    Some providers keep prices as float32 and print them with float64 digits
    (62.6641 -> 62.664100646972656). If `value` is exactly a float32 value, return the shortest
    decimal that maps to the same float32; otherwise return `value` unchanged.
    """
    try:
        as_float = float(value)
    except (OverflowError, ValueError):  # pragma: no cover - callers pass finite decimals
        return value
    try:
        single = _to_float32(as_float)
    except OverflowError:
        return value
    if single != as_float:
        return value  # not a float32 value: keep the provider's digits
    for digits in range(1, 10):
        candidate = f"{single:.{digits}g}"
        if _to_float32(float(candidate)) == single:
            return Decimal(candidate)
    return value  # pragma: no cover - 9 significant digits always round-trip a float32


def check_price(value: Any) -> Decimal:
    """A provider price: Decimal, finite, > 0, below the domain limit, at scale 8."""
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ProviderError("E_PROVIDER_PRICE")
    try:
        q = value.quantize(_PRICE_Q, rounding=ROUND_HALF_EVEN, context=_CTX)
    except InvalidOperation:
        raise ProviderError("E_PROVIDER_PRICE") from None
    if q <= 0 or q >= DOMAIN_LIMIT:
        raise ProviderError("E_PROVIDER_PRICE")
    return q


def check_rate(value: Any) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ProviderError("E_PROVIDER_PRICE")
    try:
        q = value.quantize(_RATE_Q, rounding=ROUND_HALF_EVEN, context=_CTX)
    except InvalidOperation:
        raise ProviderError("E_PROVIDER_PRICE") from None
    if q <= 0 or q >= DOMAIN_LIMIT:
        raise ProviderError("E_PROVIDER_PRICE")
    return q


def parse_price_text(text: str) -> Decimal:
    """A price that arrives as text (CSV providers): same strict grammar as JSON numbers."""
    if not isinstance(text, str):
        raise ProviderError("E_PROVIDER_PRICE")
    return check_price(_json_float(text.strip()))


def parse_rate_text(text: str) -> Decimal:
    """An exchange rate that arrives as text: same grammar, scale 10 (SPEC 4.2 `fx_rate`)."""
    if not isinstance(text, str):
        raise ProviderError("E_PROVIDER_PRICE")
    return check_rate(_json_float(text.strip()))
