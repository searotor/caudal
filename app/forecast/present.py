"""Presentation shared by the report and forecast services (SPEC 9, phase 8a): amounts and
percentages as 2-decimal strings (ROUND_HALF_EVEN), dates ISO, months `yyyy-mm`."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal

CENT = Decimal("0.01")
_CONTEXT = Context(prec=60, rounding=ROUND_HALF_EVEN)


def money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    rounded = value.quantize(CENT, context=_CONTEXT)
    return format(abs(rounded) if rounded == 0 else rounded, "f")


def percent(fraction: Decimal | None) -> str | None:
    """A fraction as a percentage with 2 decimals (0.421538 -> "42.15")."""
    return None if fraction is None else money(_CONTEXT.multiply(fraction, Decimal(100)))


def month_text(value: date) -> str:
    return f"{value.year:04d}-{value.month:02d}"
