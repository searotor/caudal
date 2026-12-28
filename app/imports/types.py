"""Shared types of the importer (SPEC 8.2).

These dataclasses are the contract between the readers, the extractor, the row parser, the
import service, the assistant and the Portfolio Performance importer. They carry no behaviour.
The profile model itself (``ImportProfile``) lives in ``app.imports.profile``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from app.core.calc.model import ReconciliationReport
from app.core.types import AssetClass, InstrumentKind, Money, MovementType, Pct, Price, Units

if TYPE_CHECKING:  # these modules import this one
    from app.imports.grid import EditCounts
    from app.imports.matching import AmbiguousLeg, MatchKey, MatchProposal
    from app.imports.possible import PossibleDuplicate
    from app.imports.transfer_groups import AmbiguousSingle, GroupKey, GroupProposal

CellValue = str | Decimal | date | datetime | bool | None


class FileType(StrEnum):
    CSV = "csv"
    XLS = "xls"
    XLSX = "xlsx"
    HTML_TABLE = "html_table"
    PP_XML = "pp_xml"  # Portfolio Performance (SPEC 6.1); never selectable by a profile


# --------------------------------------------------------------------------- errors


class ImportError_(Exception):
    """Base class of every importer error. ``code`` is a stable E_* code (IMPORT_PROFILES 20).

    Messages never contain cell contents or file names (THREAT_MODEL SUB-I*).
    """

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code = code
        self.detail = detail


class UnsupportedFile(ImportError_):
    """The bytes do not match any supported file type, or not the profile's ``file.type``."""


class FileLimitExceeded(ImportError_):
    """A limit of IMPORT_PROFILES 18 / SPEC 8.2 ``Limits`` was exceeded."""


class ReaderKilled(ImportError_):
    """The sandboxed reader process died (memory, CPU or wall-clock limit)."""


class ProfileError(ImportError_):
    """Invalid profile. ``path`` is the key path, e.g. ``columns.amount``."""

    def __init__(self, code: str, path: str | None = None) -> None:
        super().__init__(code, path)
        self.path = path


# --------------------------------------------------------------------------- reading


@dataclass(frozen=True, slots=True)
class Sheet:
    name: str
    rows: Sequence[Sequence[CellValue]]
    # Merged ranges as (first_row, first_col, last_row, last_col), 0-based and inclusive.
    merged: Sequence[tuple[int, int, int, int]] = ()
    # Phase 8b: stable key of each row (SPEC 6.7.1); None = 1..n.
    row_keys: Sequence[int] | None = None


@dataclass(frozen=True, slots=True)
class Workbook:
    file_type: FileType
    sheets: Sequence[Sheet]  # in HTML, one "sheet" per <table>
    warnings: Sequence[str] = ()  # W_* codes, e.g. W_FORMULA_NOT_EVALUATED


@dataclass(frozen=True, slots=True)
class Limits:
    max_bytes: int = 20 * 2**20
    max_rows: int = 100_000
    max_columns: int = 200
    max_cell_chars: int = 4_096
    max_sheets: int = 50
    max_zip_entries: int = 1_000
    max_uncompressed_bytes: int = 100 * 2**20
    max_compression_ratio: int = 100
    max_xml_elements: int = 2_000_000  # Portfolio Performance
    max_xml_depth: int = 64
    rlimit_as_bytes: int = 2**30
    rlimit_cpu_seconds: int = 60
    wall_clock_seconds: int = 90


@dataclass(frozen=True, slots=True)
class SheetSelector:
    """Exactly one field is set."""

    index: int | None = None
    name: str | None = None
    name_starts_with: str | None = None
    all: bool = False


@dataclass(frozen=True, slots=True)
class FileOptions:
    """Derived from ``profile.file``; never contains paths."""

    encoding: str | None = None
    delimiter: str | None = None
    quote: str | None = None
    sheets: SheetSelector = field(default_factory=lambda: SheetSelector(index=0))


@dataclass(frozen=True, slots=True)
class TmpFile:
    """A file in ``/data/tmp`` with a random name and mode 0600."""

    token: str  # the random name; never the original file name
    size: int
    sha256: str


# --------------------------------------------------------------------------- extraction


@dataclass(frozen=True, slots=True)
class SourceRef:
    sheet: int
    row: int
    column: int | None = None


@dataclass(frozen=True, slots=True)
class RawRecord:
    """One located data row, before interpretation."""

    ref: SourceRef
    fields: Mapping[str, CellValue]  # canonical field -> cell (after sections and fill_down)
    metadata: Mapping[str, CellValue]  # as_of, account_ref, currency... from metadata/blocks


@dataclass(frozen=True, slots=True)
class RowIssue:
    ref: SourceRef
    code: str
    field: str | None
    severity: Literal["error", "warning"] = "error"


@dataclass(frozen=True, slots=True)
class InstrumentKey:
    isin: str | None = None
    ticker: str | None = None
    other_code: str | None = None
    name: str | None = None


@dataclass(frozen=True, slots=True)
class SettledCash:
    """Buys and sells of a preview paid from a settlement account (counts and dates only)."""

    account_id: int
    settlement_account_id: int
    operations: int
    first: date
    last: date


@dataclass(frozen=True, slots=True)
class ParsedMovement:
    ref: SourceRef
    account_ref: str | None
    type: MovementType
    trade_date: date
    value_date: date | None
    instrument: InstrumentKey | None
    units: Units | None
    price: Price | None
    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None
    description: str | None
    counterparty: str | None
    external_id: str | None
    transfer_ref: str | None
    dedupe_key: str
    proposed_category_id: int | None = None  # SPEC 5.10, categorizable rows only
    split_from: int | None = None  # only for type "split" (decision 8): from:to ratio
    split_to: int | None = None
    transfer_value: Money | None = None  # securities transfers only (SPEC 6.8.2), unsigned


@dataclass(frozen=True, slots=True)
class ParsedPrice:
    ref: SourceRef
    instrument: InstrumentKey
    on: date
    price: Price
    currency: str | None


@dataclass(frozen=True, slots=True)
class ParsedPosition:
    ref: SourceRef
    account_ref: str | None
    as_of: date
    instrument: InstrumentKey | None  # None = cash
    units: Units | None
    price: Price | None
    price_date: date | None
    value: Money | None
    cost: Money | None
    currency: str


@dataclass(frozen=True, slots=True)
class ParsedCashLine:
    ref: SourceRef
    account_ref: str | None
    type: MovementType
    trade_date: date
    value_date: date | None
    amount: Money
    currency: str
    balance: Money | None
    description: str | None
    counterparty: str | None
    external_id: str | None
    dedupe_key: str
    proposed_category_id: int | None = None  # SPEC 5.10
    by_sign: bool = False  # phase 7: type decided only by the sign of the amount (SPEC 6.6.3)


ParsedRow = ParsedMovement | ParsedPosition | ParsedCashLine | ParsedPrice


# --------------------------------------------------------------------------- personal data


@dataclass(frozen=True, slots=True)
class PersonalDataHit:
    key_path: str  # e.g. "types.rules[3].equals"; never the value
    kind: Literal["iban", "digits", "nif_nie", "email", "holder_alias"]


# --------------------------------------------------------------------------- service


@dataclass(frozen=True, slots=True)
class NewInstitution:
    name: str
    country: str | None = None


@dataclass(frozen=True, slots=True)
class NewInstrument:
    name: str
    isin: str | None
    ticker: str | None
    other_code: str | None
    currency: str
    kind: InstrumentKind = "other"
    asset_class: AssetClass = "other"


@dataclass(frozen=True, slots=True)
class ImportTarget:
    account_id: int | None = None  # required if the profile does not map account_ref
    as_of: date | None = None  # required in positions if it does not come from the file
    # kind prices, from the screen of an instrument (SPEC 16.4.9): only its prices are read
    instrument_id: int | None = None
    replace_prices: bool = False  # with instrument_id: also replace the stored ones, not manual


@dataclass(frozen=True, slots=True)
class ImportResult:
    batch_id: int
    status: Literal["committed"]
    movements: int
    positions: int
    prices: int
    created_instruments: int
    paired_transfers: int
    affected_accounts: frozenset[int]
    earliest_date: date | None
    cash_snapshots: int = 0  # position snapshots stored from the last balance of a statement
    matches_applied: int = 0  # phase 7 (SPEC 6.6.3): internal transfers and charges accepted
    matches_dismissed: int = 0  # phase 7: dismissals stored
    groups_applied: int = 0  # SPEC 6.8: securities groups of two or more legs
    groups_dismissed: int = 0


@dataclass(frozen=True, slots=True)
class CashBalanceCheck:
    """Last balance of a statement against the computed cash after the previewed movements."""

    account_id: int
    currency: str
    as_of: date
    declared: Money
    computed: Money
    ok: bool  # |declared - computed| <= tolerance_cash (SPEC 5.7)


@dataclass(frozen=True, slots=True)
class PreviewReconciliation:
    """Anticipated reconciliation of a batch (SPEC 5.7, 8.2).

    ``kind = positions``: ``reports`` holds, per declared snapshot (account and date), the report
    against the ledger as it is now; lines of instruments the batch still has to create are not
    comparable and are counted in ``unresolved_lines``. ``kind = cash``: ``balances`` holds, per
    account and currency, the last balance of the file against the computed cash once the
    previewed movements are applied. ``ok`` is true when every report and balance is.
    """

    kind: Literal["positions", "cash"]
    reports: Sequence[ReconciliationReport] = ()
    balances: Sequence[CashBalanceCheck] = ()
    unresolved_lines: int = 0

    @property
    def ok(self) -> bool:
        return all(r.ok for r in self.reports) and all(b.ok for b in self.balances)


@dataclass(frozen=True, slots=True)
class RowCategory:
    """The category a categorizable row will get (SPEC 5.10, 8.2).

    ``source`` is ``rule`` (``rule_id`` set), ``manual`` (the user's override in the preview;
    ``category_id`` None means «no category, do not apply rules») or None when no rule matched
    (``category_id`` None too).
    """

    category_id: int | None
    source: Literal["manual", "rule"] | None = None
    rule_id: int | None = None


@dataclass(frozen=True, slots=True)
class PreviewRow:
    """One categorizable row of a preview with its proposed category (``Importer.preview_rows``).

    Shown to the administrator who is importing; the texts are never logged (LCE-I4).
    """

    ref: SourceRef
    trade_date: date
    amount: Money
    currency: str
    description: str | None
    counterparty: str | None
    category: RowCategory


@dataclass(frozen=True, slots=True)
class ImportPreview:
    """What the user sees before confirming (SPEC 6 step 7, 8.2). Built from the stored batch.

    ``totals`` keys: ``amount:<CCY>:<type>`` (sum of the amounts) and ``units:<instrument>``
    (sum of the units, by the identifier the file uses). ``transfer_proposals`` holds
    ``(out, in)`` pairs where each side is a source row or the id of a stored unpaired movement.
    Texts that come from the file (unknown type texts, instrument keys, type mapping) are shown
    to the user and never logged; the UI must escape them.
    """

    batch_id: int
    kind: str
    counts: Mapping[str, int]  # ok, duplicate, skipped, ignored, error
    issues: Sequence[RowIssue]  # at most 500, errors first; the rest is counted
    issues_omitted: int
    unknown_type_texts: Sequence[str]
    unresolved_accounts: Sequence[str]
    unresolved_instruments: Sequence[InstrumentKey]
    transfer_proposals: Sequence[tuple[SourceRef | int, SourceRef | int]]
    reconciliation: PreviewReconciliation | None  # positions and cash with balance; else None
    totals: Mapping[str, Decimal]
    type_mapping: Sequence[tuple[str, MovementType | Literal["ignore"]]]
    dedupe_ratio: Decimal  # duplicates / (ok + duplicate); > 0.01 raises W_DEDUPE_HIGH
    category_totals: Mapping[tuple[int | None, str], Money]  # 5.10: Σ amount of the "ok"
    # categorizable rows by (proposed category or None = uncategorized, currency of the row: never
    # added across currencies); empty for kinds without categorizable rows
    price_counts: Mapping[str, int] | None  # new / replaced / kept (prices, positions with prices)
    can_commit: bool
    ambiguous_transfers: Sequence[SourceRef | int] = ()  # several candidates: the user chooses
    accepted_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    needs_dedupe_ack: bool = False  # W_DEDUPE_HIGH not yet acknowledged
    price_instrument_id: int | None = None  # the instrument whose screen loaded the file
    # with it: days also stored, and of them those whose price differs by more than 2 %
    price_common_days: int = 0
    price_apart_days: int = 0
    flagged_prices: int = 0  # prices that will be stored with needs_review (> 25 % jump)
    profile_id: int | None = None
    file_sha256: str = ""
    categorizable: int = 0  # "ok" rows that can get a category (5.10)
    uncategorized: int = 0  # of them, those with no category after the rules and the overrides
    openings_movable: int = (
        0  # existing openings the admin may move (W_OPENING_MOVABLE), counts only
    )
    openings_moved: int = 0  # of them, those the admin accepted: the commit will move them
    # Phase 7 (SPEC 6.6.3): internal transfers and investment charges, proposals only.
    internal_matches: Sequence[MatchProposal] = ()  # unique proposals not yet decided
    ambiguous_matches: Sequence[AmbiguousLeg] = ()  # legs with several candidates
    match_decisions: Mapping[MatchKey, Literal["accept", "dismiss"]] = field(default_factory=dict)
    match_truncated: bool = False  # W_MATCH_TRUNCATED: no proposals of 6.6
    # Every accepted or dismissed pair with its action and days (keys of ``match_decisions``)
    decided_matches: Sequence[MatchProposal] = ()
    grid_status: Literal["none", "available", "unavailable"] = "none"  # phase 8b (SPEC 6.7)
    grid_version: int = 0
    edits: EditCounts | None = None  # live counts (no ``fixed`` until the commit)
    profile_hint: tuple[str, str] | None = None  # (code, field) of the suggestion of 6.7.6
    # currency of the rows of each unresolved instrument (parallel to it): what is proposed
    unresolved_currencies: Sequence[str | None] = ()
    # SPEC 6.8 (securities transfers of a ``transactions`` file): pairs and groups. Doubtful
    # proposals need ``ack_group``. ``groups_truncated``: W_MATCH_TRUNCATED, nothing proposed.
    group_proposals: Sequence[GroupProposal] = ()
    group_ambiguous: Sequence[AmbiguousSingle] = ()
    group_accepted: Sequence[GroupProposal] = ()
    group_dismissed: Sequence[GroupKey] = ()
    groups_truncated: bool = False
    transfer_legs_without_value: int = 0
    # Buys and sells of the file whose cash a settlement account pays (SPEC 6.6.3): their bank
    # charges, if already imported there, count twice until they are decided.
    settled_cash: Sequence[SettledCash] = ()
    # Rows that may be a stored movement (SPEC 6.6.9): undecided, decided and remembered, at
    # most 200 of each kind; ``possible_undecided`` counts them all and ``same_known`` those already
    # answered in an earlier import.
    possible_duplicates: Sequence[PossibleDuplicate] = ()
    possible_undecided: int = 0
    same_known: int = 0


@dataclass(frozen=True, slots=True)
class PreviewDecisions:
    """The user's answers in the preview (SPEC 8.2). Each call adds to the stored decisions.

    ``instrument_aliases`` maps a key of ``unresolved_instruments`` to an existing instrument id
    or to a new instrument (never in ``prices``). ``discard_instruments`` drops the rows of those
    keys (``prices`` only). ``acknowledge_dedupe`` acknowledges ``W_DEDUPE_HIGH``.
    ``move_opening`` accepts (True) or withdraws (False) moving the opening an earlier import
    created to the start of this statement (``W_OPENING_MOVABLE``); None leaves it as it is.
    ``revoked_transfer_pairs`` withdraws pairs accepted earlier. ``category_overrides`` sets
    (or, with None, removes) the category of a source row; it is stored as ``manual`` on commit,
    and a later answer for the same row replaces the earlier one. Rows that are not categorizable
    ignore it.
    """

    account_aliases: Mapping[str, int] = field(default_factory=dict)
    instrument_aliases: Mapping[InstrumentKey, int | NewInstrument] = field(default_factory=dict)
    accepted_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    category_overrides: Mapping[SourceRef, int | None] = field(default_factory=dict)
    discard_instruments: Sequence[InstrumentKey] = ()
    revoked_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    acknowledge_dedupe: bool = False
    move_opening: bool | None = None
    same_rows: Sequence[str] = ()  # possible duplicates (SPEC 6.6.9), by their key
    distinct_rows: Sequence[str] = ()
    reset_rows: Sequence[str] = ()
    accept_matches: Sequence[MatchKey] = ()  # phase 7 (SPEC 6.6.3); at most 500 per call
    dismiss_matches: Sequence[MatchKey] = ()
    revoke_matches: Sequence[MatchKey] = ()  # withdraws an earlier acceptance or dismissal
    accept_all_matches: bool = False  # accepts every current unambiguous proposal
    accept_group: Sequence[GroupKey] = ()  # SPEC 6.8.8; at most 100 of each per call
    dismiss_group: Sequence[GroupKey] = ()
    revoke_group: Sequence[GroupKey] = ()
    ack_group: Sequence[GroupKey] = ()  # the doubtful ones of accept_group the user confirmed
    composed_group: Sequence[GroupKey] = ()  # the ones of accept_group composed by hand


@dataclass(frozen=True, slots=True)
class ProposedProfile:
    """A verified profile whose ``match`` fits an uploaded file (it only proposes)."""

    profile_id: int
    name: str
    kind: str
    sha256: str
    adapt: bool = False  # of another file type: it is offered to be copied for this one


@dataclass(frozen=True, slots=True)
class OfferedProfile:
    """A profile of the catalog that fits an uploaded file and is not installed."""

    ref: str
    name: str
    institution: str
    sha256: str


@dataclass(frozen=True, slots=True)
class PriceProfileProposals:
    """The ``prices`` profiles that fit a file (SPEC 16.4.9). ``offered`` only when there is no
    installed one."""

    verified: Sequence[ProposedProfile] = ()
    unverified: Sequence[ProposedProfile] = ()
    offered: Sequence[OfferedProfile] = ()


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    ref: str
    country: str
    institution: str
    document: str
    kind: str
    sha256: str
    tested_with: str


@dataclass(frozen=True, slots=True)
class PpAccountRef:
    pp_key: str
    kind: Literal["cash", "portfolio"]
    name: str
    currency: str
    reference_account_key: str | None


@dataclass(frozen=True, slots=True)
class PpSecurityRef:
    pp_key: str
    name: str
    isin: str | None
    ticker: str | None
    currency: str
    price_count: int


@dataclass(frozen=True, slots=True)
class PpAccountMapping:
    institution_id: int | NewInstitution
    account_type: str
    holders: Mapping[int, Pct]  # holder_id -> share_pct (sum 100) or empty


@dataclass(frozen=True, slots=True)
class PpMapping:
    accounts: Mapping[str, PpAccountMapping]
    securities: Mapping[str, int | NewInstrument]
    deliveries: Mapping[SourceRef, Literal["transfer", "adjustment"]]
