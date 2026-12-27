"""Possible extraordinary expenses (SPEC 16.2.6): pure, it only proposes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Final

from app.core.calc.model import CategoryInfo, CountedRow

EXTRA_MIN: Final = Decimal("150")


def suggest_extraordinary(
    rows: Sequence[CountedRow], categories: Mapping[int, CategoryInfo], today: date
) -> dict[int, Decimal]:
    """Movement id -> what its first-level category usually spends in a month."""
    raise NotImplementedError
