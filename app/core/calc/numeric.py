"""Decimal context, quantization and small date helpers of the engine (SPEC 5.1, 4.1).

Every public function of `app/core/calc` runs inside `CALC_CONTEXT` (via `calc_context()` or the
`in_calc_context` decorator). Intermediate results are never rounded; `q()` is only used where
SPEC 5.4 prescribes a quantization (partial-lot cost, transfer fragments) or when a value plays
the role of a persisted column (computed `amount_base`, lot cost from a market value).
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, timedelta
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
    localcontext,
)

CALC_CONTEXT = Context(
    prec=34,
    rounding=ROUND_HALF_EVEN,
    traps=[InvalidOperation, DivisionByZero, Overflow],
)

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)

MONEY_SCALE = 4
UNITS_SCALE = 8
PRICE_SCALE = 8
RATE_SCALE = 10
PCT_SCALE = 4


def calc_context() -> AbstractContextManager[Context]:
    """A fresh copy of the engine context (SPEC 5.1)."""
    return localcontext(CALC_CONTEXT)


def in_calc_context[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Run `func` inside the engine context."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with calc_context():
            return func(*args, **kwargs)

    return wrapper


def q(value: Decimal, scale: int) -> Decimal:
    """Quantize to `scale` decimals with ROUND_HALF_EVEN (SPEC 4.1)."""
    return value.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_EVEN)


def days(start: date, end: date) -> list[date]:
    """Calendar days from `start` to `end`, both included."""
    n = (end - start).days
    return [start + timedelta(days=k) for k in range(n + 1)]


def business_days_between(earlier: date, later: date) -> int:
    """Number of weekdays (Mon-Fri) in the half-open interval (earlier, later]."""
    if later <= earlier:
        return 0
    total = (later - earlier).days
    full_weeks, rest = divmod(total, 7)
    count = full_weeks * 5
    weekday = earlier.weekday()
    for k in range(1, rest + 1):
        if (weekday + k) % 7 < 5:
            count += 1
    return count


def some[V](x: V | None) -> V:
    """Narrow an optional value that an engine invariant guarantees is set."""
    if x is None:  # pragma: no cover - invariant of the caller
        raise ValueError("internal invariant violated")
    return x
