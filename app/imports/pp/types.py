"""Public types of the Portfolio Performance importer (SPEC 8.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.core.types import Pct, Units
from app.imports.types import NewInstitution, NewInstrument, RowIssue, SourceRef


@dataclass(frozen=True)
class PpAccountRef:
    """A cash account or portfolio as it comes in the XML."""

    pp_key: str  # stable inside the file: ``account:N`` (cash) or ``portfolio:N``
    kind: Literal["cash", "portfolio"]
    name: str
    currency: str
    reference_account_key: str | None  # portfolios: their reference (cash) account


@dataclass(frozen=True)
class PpSecurityRef:
    pp_key: str  # ``security:N``
    name: str
    isin: str | None
    ticker: str | None
    currency: str
    price_count: int


@dataclass(frozen=True)
class PpPreview:
    batch_id: int
    format_version: int
    accounts: Sequence[PpAccountRef]
    securities: Sequence[PpSecurityRef]
    counts: Mapping[str, int]  # per movement type, plus ``prices``, ``skipped`` and ``ignored:*``
    deliveries: Sequence[SourceRef]  # deliveries to classify (transfer or adjustment)
    issues: Sequence[RowIssue]
    can_commit: bool


@dataclass(frozen=True)
class PpDeliveryLine:
    """A delivery the user classifies, with what is needed to recognise it."""

    ref: SourceRef
    inbound: bool
    day: date
    security_name: str
    units: Units


@dataclass(frozen=True)
class PpReview:
    """A stored preview, read again for the screen (the upload answer is not kept)."""

    preview: PpPreview
    file_sha256: str
    used_securities: Sequence[str]  # ``pp_key`` of the securities the movements need
    delivery_lines: Sequence[PpDeliveryLine]


@dataclass(frozen=True)
class PpAccountMapping:
    institution_id: int | NewInstitution
    account_type: str  # a value of ``account.type``
    holders: Mapping[int, Pct]  # holder_id -> share_pct (sum 100) or empty


@dataclass(frozen=True)
class PpMapping:
    accounts: Mapping[str, PpAccountMapping]  # pp_key -> mapping (every cash account and portfolio)
    securities: Mapping[str, int | NewInstrument]  # pp_key -> existing instrument or a new one
    deliveries: Mapping[SourceRef, Literal["transfer", "adjustment"]]
