"""Types of the price subsystem (SPEC 8.3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol

from app.core.types import InstrumentKind, Price, Rate

if TYPE_CHECKING:
    from app.prices.http import GuardedHttpClient


class ProviderError(Exception):
    """A provider call failed. `code` is a closed `E_PROVIDER_*` code; never provider text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ProviderAuthError(ProviderError):
    """HTTP 401 or 403: the provider is disabled without retrying (PRE-S1)."""

    def __init__(self) -> None:
        super().__init__("E_PROVIDER_AUTH")


@dataclass(frozen=True, slots=True)
class InstrumentRef:
    """The only instrument data that leaves the machine (SPEC 7.1, PRE-I1)."""

    isin: str | None
    ticker: str | None
    exchange_mic: str | None
    currency: str
    kind: InstrumentKind


@dataclass(frozen=True, slots=True)
class PriceQuote:
    on: date
    price: Price
    currency: str


@dataclass(frozen=True, slots=True)
class FxQuote:
    on: date
    currency: str
    per_eur: Rate


@dataclass(frozen=True, slots=True)
class SymbolCandidate:
    """A result of `resolve()`; an administrator always confirms it (PRE-T4)."""

    provider_symbol: str
    name: str | None
    exchange: str | None
    currency: str | None
    last_price: PriceQuote | None


class ApiKey:
    """A user's API key for a provider. Never printable: `repr()` and `str()` give "***"."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "***"

    __str__ = __repr__

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ApiKey) and other._value == self._value

    def __hash__(self) -> int:
        return hash(("ApiKey", self._value))

    def __reduce__(self) -> str:  # never serialized (pickle is banned anyway)
        raise TypeError("ApiKey is not serializable")


ApiKeyPlacement = tuple[Literal["query", "header"], str]


class PriceProvider(Protocol):
    """A price provider. Registered statically in `app/prices/registry.py` (PRE-E2)."""

    id: ClassVar[str]
    official: ClassVar[bool]
    kinds: ClassVar[frozenset[InstrumentKind]]
    hosts: ClassVar[frozenset[str]]
    needs_api_key: ClassVar[bool]
    api_key_param: ClassVar[ApiKeyPlacement | None]
    daily_request_budget: ClassVar[int]
    max_history_days: ClassVar[int | None]
    resolve_requests: ClassVar[int]  # requests one `resolve` may send, reserved in advance
    checks_currency: ClassVar[bool]  # True if `fetch` rejects quotes in another currency

    def __init__(self, http: GuardedHttpClient) -> None: ...

    def supports(self, ref: InstrumentRef) -> bool: ...

    async def resolve(
        self, ref: InstrumentRef, key: ApiKey | None
    ) -> Sequence[SymbolCandidate]: ...

    async def fetch(
        self, symbol: str, currency: str, start: date, end: date, key: ApiKey | None
    ) -> list[PriceQuote]: ...


class FxProvider(Protocol):
    id: ClassVar[str]
    hosts: ClassVar[frozenset[str]]
    daily_request_budget: ClassVar[int]

    def __init__(self, http: GuardedHttpClient) -> None: ...

    async def fetch(self, currencies: frozenset[str], start: date, end: date) -> list[FxQuote]: ...


# Why a button did not ask a provider: it is disabled, it waits after several failures in a row,
# or the requests left today are kept for the daily job.
NotAsked = Literal["disabled", "waiting", "kept"]


@dataclass(frozen=True)
class RefreshReport:
    started_at: datetime
    finished_at: datetime
    fetched: Mapping[str, int] = field(default_factory=dict)  # provider -> new or changed prices
    fallbacks: int = 0  # dates covered by an explicit fallback source
    flagged_for_review: int = 0
    failures: Mapping[str, str] = field(default_factory=dict)  # provider -> error code
    budget_exhausted: frozenset[str] = frozenset()
    disabled_by_auth: frozenset[str] = frozenset()
    skipped: str | None = None  # closed code when the whole run was skipped
    instruments: int = 0  # instruments with an open position or watch and a confirmed source
    asked: int = 0  # requests for prices sent to the providers
    not_asked: Mapping[str, NotAsked] = field(default_factory=dict)  # provider -> why
