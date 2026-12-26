"""House price index sources (SPEC 7.6, 8.4 quater, THREAT_MODEL threat 21).

Each source downloads one whole public table with a constant request: no country, region,
property type, series code or search text ever leaves the machine. The series are filtered here,
locally. Everything received is untrusted: an invalid value refuses the whole response.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation
from typing import TYPE_CHECKING, ClassVar, Final, Literal, Protocol

from app.prices.types import ProviderError

if TYPE_CHECKING:
    from app.prices.http import GuardedHttpClient

MAX_SERIES_PER_TABLE: Final = 5_000
INDEX_POINTS_MAX: Final = 5_000
MAX_JSON_DEPTH: Final = 20
MIN_DATE: Final = date(1900, 1, 1)
_VALUE_Q: Final = Decimal("0.000001")
_VALUE_LIMIT: Final = Decimal(10) ** 15
_CTX: Final = Context(prec=40, rounding=ROUND_HALF_EVEN)

Frequency = Literal["monthly", "quarterly"]


@dataclass(frozen=True)
class IndexSeriesData:
    code: str
    name: str
    frequency: Frequency
    points: Sequence[tuple[date, Decimal]]


class IndexProvider(Protocol):
    id: ClassVar[str]  # "ine_hpi", "eurostat_hpi", "fhfa_hpi"
    source: ClassVar[str]  # `value_series.source`
    hosts: ClassVar[frozenset[str]]
    official: ClassVar[bool]
    daily_request_budget: ClassVar[int]
    max_response_bytes: ClassVar[int]
    code_pattern: ClassVar[str]

    async def fetch_table(self, http: GuardedHttpClient) -> Sequence[IndexSeriesData]: ...


def bad_format() -> ProviderError:
    return ProviderError("E_PROVIDER_FORMAT")


def index_value(value: object) -> Decimal:
    """A point of a series: finite, > 0, scale 6."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite() or value >= _VALUE_LIMIT:
        raise bad_format()
    try:
        quantized = value.quantize(_VALUE_Q, rounding=ROUND_HALF_EVEN, context=_CTX)
    except InvalidOperation:
        raise bad_format() from None
    if quantized <= 0:
        raise bad_format()
    return quantized


def period_date(year: int, month: int, today: date) -> date:
    """First day of a period, between 1900-01-01 and a year from today."""
    if not 1900 <= year <= today.year + 1 or not 1 <= month <= 12:
        raise bad_format()
    on = date(year, month, 1)
    if on > date(today.year + 1, today.month, 1):
        raise bad_format()
    return on


def series_name(value: object) -> str:
    """Untrusted text of the source: no control or format characters, at most 200."""
    if not isinstance(value, str):
        raise bad_format()
    text = unicodedata.normalize("NFKC", value[:2000])
    text = "".join(c for c in text if unicodedata.category(c)[0] != "C")
    text = " ".join(text.split())[:200].strip()
    if not text:
        raise bad_format()
    return text


def check_depth(value: object, limit: int = MAX_JSON_DEPTH) -> None:
    """Refuse JSON nested more than `limit` levels (iterative: no recursion to exhaust)."""
    stack: list[tuple[object, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            children: Sequence[object] = list(node.values())
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth > limit:
            raise bad_format()
        stack.extend((child, depth + 1) for child in children)


def build_series(
    code: str, pattern: str, name: object, frequency: Frequency, points: dict[date, Decimal]
) -> IndexSeriesData:
    if len(code) > 60 or re.fullmatch(pattern, code) is None:
        raise bad_format()
    if len(points) > INDEX_POINTS_MAX:
        raise bad_format()
    return IndexSeriesData(code, series_name(name), frequency, tuple(sorted(points.items())))
