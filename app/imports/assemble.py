"""Turns the stored rows of a preview into its final state (SPEC 6 steps 5-7).

Everything that depends on the database or on the user's decisions is computed here, from the
rows kept in ``import_row`` and the decisions kept in ``import_batch.state``, so the preview can
be recomputed after every decision and again, inside the transaction, at commit:

* accounts and instruments (``resolve``), with the decisions;
* movement rules of SPEC 4.3 (``rules``);
* the final dedupe key and the duplicates already in the database (IMPORT_PROFILES 14);
* opening balance proposals, dropped (`W_OPENING_SKIPPED`) if the account has any movement, unless
  the account only has the opening an earlier import created and the user accepts moving it to the
  start of this statement (`W_OPENING_MOVABLE`, ``BatchState.move_opening``);
* transfer proposals, also against stored unpaired transfers (IMPORT_PROFILES 15);
* positions already declared, and the plan for prices (new / replaced / kept, jumps).

Nothing here writes; ``service.Importer`` persists the outcome. No function logs.
"""

from __future__ import annotations

import json
from bisect import bisect_left, insort
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import NotNullable, select
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.db.models import PriceSourceKind
from app.db.repository import base_currency
from app.imports.batch import (
    OPENING_DESCRIPTION,
    final_dedupe_key,
    finalize_dedupe,
    propose_transfer_pairs,
)
from app.imports.grid import tombstone_fp
from app.imports.matching import MatchKey, parse_match_key
from app.imports.parse import fingerprint
from app.imports.possible import Answer, NewRow, PossiblePlan, plan_possible
from app.imports.profile import TransfersSpec
from app.imports.resolve import (
    TRIAL_ACCOUNT_ID,
    AccountIndex,
    AccountRow,
    InstrumentDecision,
    InstrumentIndex,
    decision_from_json,
    decision_to_json,
    identity_text,
    label_of,
)
from app.imports.rules import MovementDraft, PairLeg, check_movement, pairing_error
from app.imports.store import (
    KIND_ERROR,
    KIND_IGNORED,
    decode_row,
    payload_kind,
    ref_from_json,
    ref_to_json,
    type_text_of,
)
from app.imports.types import (
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    ParsedRow,
    RowCategory,
    RowIssue,
    SourceRef,
)
from app.prices.store import SplitEvents, adjust_reference, needs_review, split_events

MT = MovementType
REVIEW_STATUS: Final = ("ok", "duplicate", "skipped", "ignored", "error")
DEDUPE_HIGH: Final = Decimal("0.01")
MAX_PAIR_LOOKUP: Final = 5000
MAX_SNAPSHOT_LINES: Final = 5000  # declared lines per (account, date) snapshot (F4-B3)
_NOREF: Final = SourceRef(0, 0, None)
# A price is apart from the stored one of its day beyond this share of it; the file is warned
# about when more than one in PRICE_APART_SHARE of the common days is (SPEC 16.4.9).
PRICE_APART: Final = Decimal("0.02")
PRICE_APART_SHARE: Final = 10
_CHUNK: Final = 500

PairSide = SourceRef | int
Pair = tuple[PairSide, PairSide]


def chunks[T](items: Sequence[T], size: int = _CHUNK) -> Iterator[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


# --------------------------------------------------------------------------- batch state


def side_to_json(side: PairSide) -> Any:
    return side if isinstance(side, int) else ref_to_json(_row_ref(side))


def side_from_json(data: Any) -> PairSide:
    return int(data) if isinstance(data, int) else ref_from_json(data)


def _row_ref(ref: SourceRef) -> SourceRef:
    return SourceRef(ref.sheet, ref.row, None)


@dataclass(slots=True)
class BatchState:
    """``import_batch.state``: options of the profile and the decisions taken in the preview."""

    opts: dict[str, Any] = field(default_factory=dict)
    accounts: dict[str, int] = field(default_factory=dict)
    instruments: dict[str, InstrumentDecision] = field(default_factory=dict)
    pairs: list[Pair] = field(default_factory=list)
    ack_dedupe: bool = False
    move_opening: bool = False  # the admin accepts moving the existing opening (W_OPENING_MOVABLE)
    # possible duplicates (SPEC 6.6.9): "<key of the row>:<key of the movement>" -> answer
    possible: dict[str, Answer] = field(default_factory=dict)
    categories: list[list[Any]] = field(default_factory=list)
    # Fingerprint of the categories the user saw at the last preview ("" = none recorded yet).
    category_fp: str = ""
    warnings: list[list[Any]] = field(default_factory=list)  # [sheet, row, code, field]
    warnings_omitted: int = 0
    type_mapping: list[list[str]] = field(default_factory=list)
    ignored: int = 0  # rows dropped by the extractor (ignore_rows)
    skipped: int = 0  # rows dropped by the extractor (skip_if_empty)
    # Last balance of a cash statement: [account_ref, currency, iso date, balance text].
    balances: list[list[Any]] = field(default_factory=list)
    # Phase 7 (SPEC 6.6.3): decisions on internal transfers and charges. ``match_accepted`` holds
    # ``[key text, signature of the stored sides]``; the signature binds the acceptance to the
    # stored movements the user saw (a change makes the commit fail with E_MATCH_STALE).
    match_accepted: list[list[str]] = field(default_factory=list)
    match_dismissed: list[str] = field(default_factory=list)
    # SPEC 6.8: decisions on securities transfers, ``[key, signature of the legs, class]`` and
    # ``[key, class]`` (``app.imports.group_preview``).
    group_accepted: list[list[str]] = field(default_factory=list)
    group_dismissed: list[list[str]] = field(default_factory=list)
    # Phase 8b (SPEC 6.7): what the editable grid needs, the errors of the whole edited file
    # ([code, field]) and the warnings derived by the assembly on rows ([sheet, row, code, field]).
    grid: dict[str, Any] = field(default_factory=dict)
    batch_errors: list[list[Any]] = field(default_factory=list)
    row_warnings: list[list[Any]] = field(default_factory=list)

    def accepted_keys(self) -> list[MatchKey]:
        return [parse_match_key(entry[0]) for entry in self.match_accepted]

    def dismissed_keys(self) -> list[MatchKey]:
        return [parse_match_key(text) for text in self.match_dismissed]

    @classmethod
    def load(cls, text: str) -> BatchState:
        data = json.loads(text) if text else {}
        state = cls(
            opts=dict(data.get("opts", {})),
            accounts={str(k): int(v) for k, v in data.get("accounts", {}).items()},
            pairs=[(side_from_json(a), side_from_json(b)) for a, b in data.get("pairs", [])],
            ack_dedupe=bool(data.get("ack_dedupe", False)),
            move_opening=bool(data.get("move_opening", False)),
            possible={
                str(k): "same" if v == "same" else "distinct"
                for k, v in data.get("possible", {}).items()
            },
            categories=[list(x) for x in data.get("categories", [])],
            category_fp=str(data.get("category_fp", "")),
            warnings=[list(x) for x in data.get("warnings", [])],
            warnings_omitted=int(data.get("warnings_omitted", 0)),
            type_mapping=[list(x) for x in data.get("type_mapping", [])],
            ignored=int(data.get("ignored", 0)),
            skipped=int(data.get("skipped", 0)),
            balances=[list(x) for x in data.get("balances", [])],
            match_accepted=[[str(x[0]), str(x[1])] for x in data.get("match_accepted", [])],
            match_dismissed=[str(x) for x in data.get("match_dismissed", [])],
            group_accepted=[[str(v) for v in x[:3]] for x in data.get("group_accepted", [])],
            group_dismissed=[[str(v) for v in x[:2]] for x in data.get("group_dismissed", [])],
            grid=dict(data.get("grid", {})),
            batch_errors=[list(x) for x in data.get("batch_errors", [])],
            row_warnings=[list(x) for x in data.get("row_warnings", [])],
        )
        for raw in data.get("instruments", []):
            decision = decision_from_json(raw)
            state.instruments[identity_text(decision.key)] = decision
        return state

    def dump(self) -> str:
        return json.dumps(
            {
                "opts": self.opts,
                "accounts": self.accounts,
                "instruments": [decision_to_json(d) for d in self.instruments.values()],
                "pairs": [[side_to_json(a), side_to_json(b)] for a, b in self.pairs],
                "ack_dedupe": self.ack_dedupe,
                "move_opening": self.move_opening,
                "possible": self.possible,
                "categories": self.categories,
                "category_fp": self.category_fp,
                "warnings": self.warnings,
                "warnings_omitted": self.warnings_omitted,
                "type_mapping": self.type_mapping,
                "ignored": self.ignored,
                "skipped": self.skipped,
                "balances": self.balances,
                "match_accepted": self.match_accepted,
                "match_dismissed": self.match_dismissed,
                "group_accepted": self.group_accepted,
                "group_dismissed": self.group_dismissed,
                "grid": self.grid,
                "batch_errors": self.batch_errors,
                "row_warnings": self.row_warnings,
            },
            separators=(",", ":"),
        )


# --------------------------------------------------------------------------- items


@dataclass(slots=True)
class Item:
    """One stored row and what the assembly derived for it."""

    sheet: int
    row: int
    payload: str | None
    stored: tuple[str, str | None, str | None]  # status, error_code, error_field as stored
    parsed: ParsedRow | None
    base_error: tuple[str, str | None] | None
    base_duplicate: bool
    ignored: bool
    type_text: str | None
    synthetic: bool = False
    record_sha: str | None = None  # phase 8b: hash and ordinal of the record of the row
    record_ord: int | None = None
    # derived
    tombstoned: bool = False  # the row was imported edited before (SPEC 6.7.5)
    same: bool = False  # the user said it is a stored movement (SPEC 6.6.9)
    status: str = "ok"
    error: tuple[str, str | None] | None = None
    account_id: int | None = None
    instrument_id: int | None = None
    new_instrument: bool = False  # a NewInstrument decision will create it at commit
    final_key: str | None = None
    currency: str = ""
    category: RowCategory | None = None  # categorizable rows only (SPEC 5.10), set after assemble
    # Phase 7 (SPEC 6.6.3), set by ``match_preview.plan_matches`` for the accepted pairs:
    converted_type: MovementType | None = None  # a transfer leg: written as transfer_in / out
    pre_category: RowCategory | None = None  # the category the row would have without the match
    absorbed: bool = False  # a charge line: not written (status ``ignored``, reason ``match``)

    @property
    def ref(self) -> SourceRef:
        return SourceRef(self.sheet, self.row, None)

    @property
    def key(self) -> tuple[int, int]:
        return (self.sheet, self.row)


def item_from_row(row: Any) -> Item:
    """``row``: an ``import_row`` (ORM object or a row of its columns)."""
    payload = row.payload
    kind = payload_kind(payload)
    parsed: ParsedRow | None = None
    base_error: tuple[str, str | None] | None = None
    base_duplicate = False
    if payload is not None and kind not in (KIND_ERROR, KIND_IGNORED):
        parsed = decode_row(payload)
        data = json.loads(payload)
        pe = data.get("pe")
        if pe:
            base_error = (str(pe[0]), pe[1])
        base_duplicate = bool(data.get("pd"))
    elif kind == KIND_ERROR and payload is not None and "pe" in (data := json.loads(payload)):
        base_error = (str(data["pe"][0]), data["pe"][1])
    elif row.status.value == "error":
        base_error = (row.error_code or "E_UNKNOWN", row.error_field)
    return Item(
        sheet=row.sheet_index,
        row=row.row_number,
        payload=payload,
        stored=(row.status.value, row.error_code, row.error_field),
        parsed=parsed,
        base_error=base_error,
        base_duplicate=base_duplicate,
        ignored=kind == KIND_IGNORED,
        type_text=type_text_of(payload) if kind == KIND_ERROR else None,
        synthetic=row.sheet_index == 0 and row.row_number > 0,
        record_sha=row.record_sha,
        record_ord=row.record_ord,
    )


# --------------------------------------------------------------------------- price plan


@dataclass(frozen=True, slots=True)
class PricePlan:
    ref: SourceRef
    instrument_id: int
    on: date
    price: Decimal
    outcome: str  # new / replaced / kept
    flagged: bool


@dataclass(frozen=True, slots=True)
class CashBalance:
    """The last balance of the statement for a resolved account (SPEC 5.7)."""

    account_id: int
    currency: str
    as_of: date
    balance: Decimal


@dataclass(frozen=True, slots=True)
class OpeningMove:
    """The opening an earlier import wrote, to be replaced by the one of this statement."""

    account_id: int
    movement_id: int


@dataclass(slots=True)
class Assembly:
    items: list[Item]
    unresolved_accounts: list[str] = field(default_factory=list)
    unresolved_instruments: list[InstrumentKey] = field(default_factory=list)
    # the currency of the first row of each unresolved instrument, parallel to it
    unresolved_currencies: list[str | None] = field(default_factory=list)
    proposals: list[Pair] = field(default_factory=list)
    ambiguous: list[PairSide] = field(default_factory=list)
    accepted: list[Pair] = field(default_factory=list)  # accepted and still valid
    totals: dict[str, Decimal] = field(default_factory=dict)
    prices: list[PricePlan] = field(default_factory=list)
    price_counts: dict[str, int] | None = None
    flagged: int = 0
    price_common: int = 0  # planned prices whose day already has an accepted one
    price_apart: int = 0  # of them, those that are not alike (PRICE_APART)
    warnings: list[RowIssue] = field(default_factory=list)  # derived
    derived_errors: list[RowIssue] = field(default_factory=list)  # not stored (unresolved)
    counts: dict[str, int] = field(default_factory=dict)
    ratio: Decimal = Decimal(0)
    needs_ack: bool = False
    nothing: bool = False
    over_limit: bool = False  # a snapshot would exceed MAX_SNAPSHOT_LINES
    accounts: dict[int, AccountRow] = field(default_factory=dict)
    cash_balances: list[CashBalance] = field(default_factory=list)
    opening_movable: list[OpeningMove] = field(default_factory=list)  # offered to the admin
    opening_moves: list[OpeningMove] = field(default_factory=list)  # accepted: applied at commit
    opening_refused: bool = False  # accepted, but an account's opening cannot be moved
    broken: bool = False  # the edited file no longer fits the profile (batch_errors)
    matches: Any = None  # app.imports.match_preview.MatchPlan, set after the categories
    groups: Any = None  # app.imports.group_preview.GroupPlan (SPEC 6.8)
    possible: PossiblePlan = field(default_factory=PossiblePlan)  # SPEC 6.6.9

    @property
    def can_commit(self) -> bool:
        return not (
            self.counts.get("error", 0)
            or self.unresolved_accounts
            or self.unresolved_instruments
            or self.needs_ack
            or self.nothing
            or self.over_limit
            or self.opening_refused
            or self.broken
            or self.possible.undecided
        )


# --------------------------------------------------------------------------- the assembly


def assemble(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    items: list[Item],
) -> Assembly:
    """Recompute everything derived from the stored rows (``items`` in the order of the file,
    ``(sheet, coalesce(position, row))``)."""
    kind = batch.kind.value
    profile_id = batch.profile_id
    accounts = AccountIndex(session, profile_id)
    if state.opts.get("trial_no_account"):
        # A trial preview without an account (IMPORT_PROFILES 17 bis): the rows go to a
        # placeholder that is no real account, so nothing is compared with stored movements.
        accounts.rows[TRIAL_ACCOUNT_ID] = AccountRow(
            TRIAL_ACCOUNT_ID, base_currency(session), True, None
        )
    instruments = InstrumentIndex(session, profile_id)
    asm = Assembly(items=items, accounts=dict(accounts.rows), broken=bool(state.batch_errors))
    for it in items:
        it.status, it.error = _base_status(it)
        it.account_id = it.instrument_id = it.final_key = None
        it.category = None
        it.new_instrument = it.tombstoned = it.same = False
    if kind in ("transactions", "cash"):
        _edit_tombstones(session, batch, asm, items)
    live = [it for it in items if it.status == "ok" and it.parsed is not None]
    if kind in ("transactions", "cash"):
        _movements(session, batch, state, asm, live, accounts, instruments)
        if kind == "cash":
            _cash_balances(batch, state, asm, accounts)
    elif kind == "positions":
        _positions(session, batch, state, asm, live, accounts, instruments)
    elif kind == "prices":
        _prices(session, batch, state, asm, live, instruments)
    _counts(asm, state)
    return asm


def _base_status(it: Item) -> tuple[str, tuple[str, str | None] | None]:
    if it.base_error is not None:
        return "error", it.base_error
    if it.ignored:
        return "ignored", None
    if it.base_duplicate:
        return "duplicate", None
    return "ok", None


def _fail(it: Item, code: str, field_: str | None) -> None:
    it.status, it.error = "error", (code, field_)


def _edit_tombstones(
    session: Session, batch: m.ImportBatch, asm: Assembly, items: Sequence[Item]
) -> None:
    """A row of the file that an earlier, edited import did not take as read is a duplicate
    (even with an error) and does not count for the dedupe ordinals (SPEC 6.7.5)."""
    kind = batch.kind.value
    wanted: dict[str, list[Item]] = defaultdict(list)
    for it in items:
        if it.record_sha is not None and it.record_ord is not None and not it.synthetic:
            fp = tombstone_fp(kind, batch.account_id, it.record_sha, it.record_ord)
            wanted[fp].append(it)
    t = m.ImportEditTombstone
    for chunk in chunks(sorted(wanted)):
        for fp in set(session.scalars(select(t.fp).where(t.kind == kind, t.fp.in_(chunk)))):
            for it in wanted[fp]:
                it.status, it.error, it.tombstoned = "duplicate", None, True
    asm.warnings.extend(
        RowIssue(it.ref, "W_ROW_EDITED_EARLIER", None, "warning") for it in items if it.tombstoned
    )


# ----------------------------------------------------------- accounts and instruments


def _account_of(
    it: Item,
    ref: str | None,
    batch: m.ImportBatch,
    state: BatchState,
    accounts: AccountIndex,
    asm: Assembly,
) -> bool:
    """Set ``it.account_id`` / ``it.currency``; return False if the row cannot go on."""
    if batch.account_id is not None:
        it.account_id = batch.account_id if batch.account_id in accounts.rows else None
    elif ref is None and state.opts.get("trial_no_account"):
        it.account_id = TRIAL_ACCOUNT_ID
    elif ref is None:
        _fail(it, "E_REQUIRED", "account_ref")
        return False
    else:
        it.account_id = accounts.lookup(ref, state.accounts)
        if it.account_id is None:
            if ref not in asm.unresolved_accounts:
                asm.unresolved_accounts.append(ref)
            return False
    return it.account_id is not None


def _instrument_of(
    it: Item,
    key: InstrumentKey,
    state: BatchState,
    instruments: InstrumentIndex,
    asm: Assembly,
    seen: dict[str, InstrumentKey],
) -> bool:
    """Resolve ``key`` to ``it.instrument_id`` (or a pending new one). False = unresolved."""
    found = instruments.lookup(key)
    if found is not None:
        it.instrument_id = found
        return True
    decision = state.instruments.get(identity_text(key))
    if decision is not None:
        if decision.discard:
            it.status, it.error = "skipped", None
            return False
        if decision.instrument_id is not None and decision.instrument_id in instruments.rows:
            it.instrument_id = decision.instrument_id
            return True
        if decision.new is not None:
            it.new_instrument = True
            return True
    ident = identity_text(key)
    if ident not in seen:
        seen[ident] = key
        asm.unresolved_instruments.append(key)
        asm.unresolved_currencies.append(it.currency or getattr(it.parsed, "currency", None))
    return False


# ----------------------------------------------------------------- transactions / cash


def _movement_rows(it: Item) -> ParsedMovement | ParsedCashLine:
    parsed = it.parsed
    if not isinstance(parsed, ParsedMovement | ParsedCashLine):
        raise TypeError("movement row")
    return parsed


def _movements(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    live: list[Item],
    accounts: AccountIndex,
    instruments: InstrumentIndex,
) -> None:
    seen: dict[str, InstrumentKey] = {}
    candidates: list[Item] = []
    for it in live:
        row = _movement_rows(it)
        if not _account_of(it, row.account_ref, batch, state, accounts, asm):
            continue
        account = accounts.rows[it.account_id or 0]
        it.currency = row.currency or account.currency
        if (
            isinstance(row, ParsedMovement)
            and row.instrument is not None
            and not _instrument_of(it, row.instrument, state, instruments, asm, seen)
        ):
            continue
        draft = MovementDraft(
            type=row.type,
            has_instrument=isinstance(row, ParsedMovement) and row.instrument is not None,
            units=row.units if isinstance(row, ParsedMovement) else None,
            price=row.price if isinstance(row, ParsedMovement) else None,
            amount=row.amount,
            amount_base=row.amount_base if isinstance(row, ParsedMovement) else None,
            fee=row.fee if isinstance(row, ParsedMovement) else None,
            tax=row.tax if isinstance(row, ParsedMovement) else None,
            description=row.description,
            split_from=row.split_from if isinstance(row, ParsedMovement) else None,
            split_to=row.split_to if isinstance(row, ParsedMovement) else None,
        )
        violations = check_movement(draft, cash_external=account.cash_external)
        if violations:
            _fail(it, *violations[0])
            continue
        candidates.append(it)
    _drop_opening(session, state, asm, candidates)
    candidates = [it for it in candidates if it.status == "ok"]
    # Final dedupe keys: account and ordinal of the fingerprint within the file.
    by_ref: dict[str | None, int | None] = {}
    for it in candidates:
        by_ref[_movement_rows(it).account_ref] = it.account_id
    rows, ordinal_warnings = finalize_dedupe(
        [_movement_rows(it) for it in candidates], batch.kind.value, by_ref.get
    )
    for it, final in zip(candidates, rows, strict=True):
        it.final_key = final.dedupe_key
    asm.warnings.extend(ordinal_warnings)
    keys = {it.final_key for it in candidates if it.final_key}
    existing = _existing_keys(session, keys) | tombstone_keys(session, keys)  # SPEC 6.6.3
    for it in candidates:
        if (it.account_id, it.final_key) in existing:
            it.status = "duplicate"
    _possible(session, state, asm, candidates, existing)
    _transfers(session, state, asm, candidates, accounts)
    movement_totals(asm, candidates)


def _possible(
    session: Session,
    state: BatchState,
    asm: Assembly,
    candidates: list[Item],
    existing: set[tuple[int, str]],
) -> None:
    """Rows that may be a stored movement written in another way (SPEC 6.6.9)."""
    new: list[NewRow] = []
    items: dict[tuple[int, int], Item] = {}
    for it in candidates:
        if it.status != "ok" or it.synthetic or it.new_instrument:
            continue
        if it.account_id is None or it.account_id == TRIAL_ACCOUNT_ID or it.final_key is None:
            continue
        row = _movement_rows(it)
        items[it.key] = it
        new.append(
            NewRow(
                it.ref, it.account_id, it.final_key, row.trade_date, row.value_date, row.amount,
                it.currency, it.instrument_id,
                row.units if isinstance(row, ParsedMovement) else None, row.description,
                row.external_id,
            )
        )  # fmt: skip
    asm.possible = plan = plan_possible(
        session,
        new,
        existing,
        lambda keys: _existing_keys(session, keys) | tombstone_keys(session, keys),
        state.possible,
    )
    if plan.truncated:
        asm.warnings.append(RowIssue(_NOREF, "W_POSSIBLE_TRUNCATED", None, "warning"))
    omitted = {pair.at for pair in plan.known}
    for pair in plan.pairs:
        if pair.answer == "same":
            omitted.add(pair.at)
        elif pair.answer is None:
            asm.warnings.append(RowIssue(pair.row.ref, "W_POSSIBLE_DUPLICATE", None, "warning"))
    for key in omitted:
        items[key].status, items[key].same = "duplicate", True


def _cash_balances(
    batch: m.ImportBatch, state: BatchState, asm: Assembly, accounts: AccountIndex
) -> None:
    """Resolve the last balance of the statement to accounts; an unresolved reference is asked for.

    One balance per (account, currency): the latest date wins."""
    best: dict[tuple[int, str], tuple[CashBalance, int]] = {}
    for entry in state.balances:
        ref, currency, day, balance = entry[:4]
        position = entry[4] if len(entry) > 4 else 0  # batches stored before the tie-break
        if batch.account_id is not None:
            account_id: int | None = batch.account_id if batch.account_id in accounts.rows else None
        else:
            account_id = None if ref is None else accounts.lookup(str(ref), state.accounts)
            if account_id is None and ref is not None and str(ref) not in asm.unresolved_accounts:
                # The balance of a statement whose rows are all `ignore`d has no movement to ask
                # for the account: ask for it here, so the snapshot is stored.
                asm.unresolved_accounts.append(str(ref))
        if account_id is None:
            continue
        line = CashBalance(
            account_id,
            str(currency) or accounts.rows[account_id].currency,
            date.fromisoformat(str(day)),
            Decimal(str(balance)),
        )
        key = (line.account_id, line.currency)
        # latest date wins; on a tie the later row of the file (an `ignore` row and a cash row
        # of the same account can both resolve to this key)
        if key not in best or (line.as_of, int(position)) >= (best[key][0].as_of, best[key][1]):
            best[key] = (line, int(position))
    asm.cash_balances.extend(line for line, _ in best.values())


def _drop_opening(
    session: Session, state: BatchState, asm: Assembly, candidates: list[Item]
) -> None:
    """An opening balance is not proposed if the account already has any movement.

    The balance before the first row of a statement only makes sense for an empty account: with
    movements (older or newer) it would be counted twice. The row is skipped with
    `W_OPENING_SKIPPED`.

    Exception: the account only has the opening an earlier import created, dated after this
    statement starts (the user imported a recent statement first). That opening already
    includes the movements of this file, so the admin may accept moving it: the old opening is
    deleted and the one of this statement takes its place (`W_OPENING_MOVABLE` asks for it).
    """
    movable_seen = False
    # the balances of the last day of this file in each account
    last: dict[int, tuple[date, set[Decimal]]] = {}
    for it in candidates:
        row = it.parsed
        if it.synthetic or it.account_id is None or not isinstance(row, ParsedCashLine):
            continue
        if row.balance is None:
            continue
        day, balances = last.get(it.account_id, (row.trade_date, set()))
        if row.trade_date > day:
            day, balances = row.trade_date, set()
        if row.trade_date == day:
            balances.add(row.balance)
        last[it.account_id] = (day, balances)

    def reaches(account_id: int, old: int) -> bool:
        """The file ends with the balance the old opening declared, so nothing happened between
        the end of the file and that opening (otherwise moving it would lose those movements)."""
        opening = session.get(m.Movement, old)
        found = last.get(account_id)
        return opening is not None and found is not None and opening.amount in found[1]

    for it in candidates:
        if not it.synthetic or it.account_id is None:
            continue
        existing = session.execute(
            select(m.Movement.id).where(m.Movement.account_id == it.account_id).limit(1)
        ).first()
        if existing is None:
            continue
        parsed = it.parsed
        if isinstance(parsed, ParsedCashLine):
            old, blocked = _movable_opening(
                session, it.account_id, parsed.trade_date + timedelta(days=1)
            )
        else:  # pragma: no cover - synthetic rows are always cash lines
            old, blocked = None, False
        if old is not None and not reaches(it.account_id, old):
            asm.warnings.append(RowIssue(it.ref, "W_OPENING_GAP", None, "warning"))
            old = None
        if old is not None:
            move = OpeningMove(it.account_id, old)
            if move not in asm.opening_movable:
                asm.opening_movable.append(move)
            if state.move_opening:
                if move not in asm.opening_moves:
                    asm.opening_moves.append(move)
                continue  # the row stays "ok": it is the new opening
            movable_seen = True
        elif blocked and state.move_opening:
            asm.opening_refused = True
            asm.derived_errors.append(RowIssue(it.ref, "E_OPENING_NOT_MOVABLE", None, "error"))
        it.status = "skipped"
        asm.warnings.append(RowIssue(it.ref, "W_OPENING_SKIPPED", None, "warning"))
    # A statement that starts at zero makes no opening, but the old one must go all the same.
    by_ref: dict[str | None, int] = {}
    for it in candidates:
        if not it.synthetic and it.account_id is not None:
            by_ref.setdefault(_movement_rows(it).account_ref, it.account_id)
    for ref, day in state.grid.get("zero_openings", []):
        account_id = by_ref.get(ref)
        if account_id is None:
            continue
        old, blocked = _movable_opening(session, account_id, date.fromisoformat(str(day)))
        if old is not None and not reaches(account_id, old):
            asm.warnings.append(RowIssue(_NOREF, "W_OPENING_GAP", None, "warning"))
            continue
        if old is not None:
            move = OpeningMove(account_id, old)
            if move not in asm.opening_movable:
                asm.opening_movable.append(move)
            if state.move_opening:
                if move not in asm.opening_moves:
                    asm.opening_moves.append(move)
            else:
                movable_seen = True
        elif blocked and state.move_opening:
            asm.opening_refused = True
            asm.derived_errors.append(RowIssue(_NOREF, "E_OPENING_NOT_MOVABLE", None, "error"))
    if movable_seen:
        asm.warnings.append(RowIssue(_NOREF, "W_OPENING_MOVABLE", None, "warning"))


def _opening_keys(account_id: int, day: date, amount: Decimal) -> set[str | None]:
    """The dedupe keys an import opening of ``day`` and ``amount`` can carry.

    The key hashes the amount text as the file produced it (any scale); the database keeps four
    decimals, so every scale from the shortest exact one up to four is tried.
    """
    exact = amount.normalize()
    low = max(0, -int(exact.as_tuple().exponent))
    keys: set[str | None] = set()
    for scale in range(low, 5):
        text = format(amount.quantize(Decimal(1).scaleb(-scale)), "f")
        fp = fingerprint("cash", [day.isoformat(), "opening", text, OPENING_DESCRIPTION])
        keys.add(final_dedupe_key("cash", account_id, fp, 1))
    return keys


def _movable_opening(session: Session, account_id: int, first_day: date) -> tuple[int | None, bool]:
    """The id of the account's opening that moving makes sense for, and whether it is blocked.

    Movable: the account has no movement dated before ``first_day`` (the first row of the new
    statement) except one opening written by an import (marker: origin ``profile``, a cash
    adjustment of the opening description whose dedupe key is the one the importer derives for
    its own date and amount), dated after ``first_day``, with no transfer link. ``blocked`` is
    True when an opening exists that must not be moved (written by a reconciliation, or linked).
    """
    earlier = session.execute(
        select(m.Movement.id).where(
            m.Movement.account_id == account_id, m.Movement.trade_date < first_day
        )
    ).first()
    if earlier is not None:
        return None, False
    reconciled = session.execute(
        select(m.Movement.id)
        .where(
            m.Movement.account_id == account_id,
            m.Movement.reconciliation_kind == "opening",
        )
        .limit(1)
    ).first()
    found: list[tuple[int, int | None]] = []
    for row in session.execute(
        select(
            m.Movement.id,
            m.Movement.trade_date,
            m.Movement.amount,
            m.Movement.dedupe_key,
            m.Movement.transfer_peer_id,
        ).where(
            m.Movement.account_id == account_id,
            m.Movement.type == MovementType.ADJUSTMENT,
            m.Movement.instrument_id.is_(None),
            m.Movement.description == OPENING_DESCRIPTION,
            m.Movement.origin == m.MovementOrigin.PROFILE,
            m.Movement.import_batch_id.is_not(None),
            m.Movement.reconciliation_kind.is_(None),
            m.Movement.trade_date > first_day,
        )
    ):
        if row.dedupe_key in _opening_keys(account_id, row.trade_date, row.amount):
            found.append((row.id, row.transfer_peer_id))
    if reconciled is not None:
        return None, True
    if len(found) != 1:
        return None, False
    movement_id, peer = found[0]
    referenced = session.execute(
        select(m.Movement.id).where(m.Movement.transfer_peer_id == movement_id).limit(1)
    ).first()
    if peer is not None or referenced is not None:
        return None, True
    return movement_id, False


def tombstone_keys(session: Session, keys: set[str]) -> set[tuple[int, str]]:
    """(account, dedupe key) of the lines absorbed by an applied charge: a line with the same key
    in a later import is a duplicate (SPEC 6.6.3, «lápidas»)."""
    found: set[tuple[int, str]] = set()
    for chunk in chunks(sorted(keys)):
        for account_id, key in session.execute(
            select(m.MovementMatch.absorbed_account_id, m.MovementMatch.absorbed_dedupe_key).where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                m.MovementMatch.absorbed_dedupe_key.in_(chunk),
            )
        ):
            if account_id is not None and key is not None:
                found.add((account_id, key))
    return found


def _existing_keys(session: Session, keys: set[str]) -> set[tuple[int, str]]:
    found: set[tuple[int, str]] = set()
    for chunk in chunks(sorted(keys)):
        for account_id, key in session.execute(
            select(m.Movement.account_id, NotNullable(m.Movement.dedupe_key)).where(
                m.Movement.dedupe_key.in_(chunk)
            )
        ):
            found.add((account_id, key))
    return found


def movement_totals(asm: Assembly, candidates: Iterable[Item]) -> None:
    for it in candidates:
        if it.status != "ok":
            continue
        row = _movement_rows(it)
        mtype = it.converted_type or row.type  # an accepted internal transfer is a transfer
        _add(asm.totals, f"amount:{it.currency}:{mtype.value}", row.amount)
        if isinstance(row, ParsedMovement) and row.units is not None and row.instrument:
            _add(asm.totals, f"units:{label_of(row.instrument)}", row.units)


def _add(totals: dict[str, Decimal], key: str, value: Decimal) -> None:
    totals[key] = totals.get(key, Decimal(0)) + value


# ------------------------------------------------------------------------- transfers


def _leg_of(it: Item) -> PairLeg:
    row = _movement_rows(it)
    return PairLeg(
        type=row.type,
        has_instrument=isinstance(row, ParsedMovement) and row.instrument is not None,
        units=row.units if isinstance(row, ParsedMovement) else None,
        amount=row.amount,
        currency=it.currency,
        day=row.trade_date,
        value_day=row.value_date,
    )


def _db_leg(mv: m.Movement) -> ParsedMovement:
    return ParsedMovement(
        ref=SourceRef(-1, mv.id, None),
        account_ref=None,
        type=mv.type,
        trade_date=mv.trade_date,
        value_date=None,
        instrument=InstrumentKey(name="x") if mv.instrument_id is not None else None,
        units=mv.units,
        price=mv.price,
        amount=mv.amount,
        currency=mv.currency,
        amount_base=None,
        fee=None,
        tax=None,
        description=None,
        counterparty=None,
        external_id=None,
        transfer_ref=None,
        dedupe_key="",
    )


def _side(ref: SourceRef) -> PairSide:
    return ref.row if ref.sheet == -1 else _row_ref(ref)


def _transfers(
    session: Session,
    state: BatchState,
    asm: Assembly,
    candidates: list[Item],
    accounts: AccountIndex,
) -> None:
    legs = [
        it
        for it in candidates
        if it.status == "ok" and _movement_rows(it).type in (MT.TRANSFER_IN, MT.TRANSFER_OUT)
    ]
    by_ref = {it.ref: it for it in legs}
    spec = TransfersSpec(
        pair_by=state.opts.get("pair_by", "amount"),
        max_days=int(state.opts.get("max_days", 5)),
        amount_tolerance_pct=Decimal(str(state.opts.get("tolerance", "0.5"))),
    )
    if not legs:
        _accepted(session, state, asm, by_ref, {})
        return
    days = [_movement_rows(it).trade_date for it in legs]
    lo, hi = min(days) - timedelta(days=spec.max_days), max(days) + timedelta(days=spec.max_days)
    stored = list(
        session.scalars(
            select(m.Movement)
            .where(
                m.Movement.transfer_peer_id.is_(None),
                m.Movement.instrument_id.is_(None),  # securities: 6.8 (group_preview)
                m.Movement.type.in_([MT.TRANSFER_IN, MT.TRANSFER_OUT]),
                m.Movement.trade_date >= lo,
                m.Movement.trade_date <= hi,
            )
            .limit(MAX_PAIR_LOOKUP)
        )
    )
    stored_by_id = {mv.id: mv for mv in stored}
    cash = [
        _movement_rows(it) for it in legs if getattr(_movement_rows(it), "instrument", None) is None
    ]
    proposals = propose_transfer_pairs(cash + [_db_leg(mv) for mv in stored], spec)
    accepted = _accepted(session, state, asm, by_ref, stored_by_id)
    taken = {side for pair in accepted for side in pair}
    for a, b in proposals.pairs:
        sa, sb = _side(a), _side(b)
        if isinstance(sa, int) and isinstance(sb, int):
            continue
        if sa in taken or sb in taken:
            continue
        asm.proposals.append((sa, sb))
    for ref in proposals.ambiguous:
        side = _side(ref)
        if side not in taken:
            asm.ambiguous.append(side)


def _accepted(
    session: Session,
    state: BatchState,
    asm: Assembly,
    by_ref: Mapping[SourceRef, Item],
    stored: Mapping[int, m.Movement],
) -> list[Pair]:
    """The accepted pairs that are still valid (each leg unique, rules of pairing met)."""
    used: set[PairSide] = set()
    for a, b in state.pairs:
        if isinstance(a, int) and isinstance(b, int):
            continue  # at least one side has to be a row of the file
        legs: list[PairLeg] = []
        for side in (a, b):
            leg = _leg_for_side(session, side, by_ref, stored)
            if leg is None or side in used:
                break
            legs.append(leg)
        else:
            if pairing_error(legs[0], legs[1]) is None:
                asm.accepted.append((a, b))
                used.update((a, b))
    return asm.accepted


def _leg_for_side(
    session: Session,
    side: PairSide,
    by_ref: Mapping[SourceRef, Item],
    stored: Mapping[int, m.Movement],
) -> PairLeg | None:
    if isinstance(side, int):
        mv = stored.get(side)
        if mv is None:
            mv = session.get(m.Movement, side)
            if mv is None or mv.transfer_peer_id is not None:
                return None
        if mv.type not in (MT.TRANSFER_IN, MT.TRANSFER_OUT):
            return None
        return PairLeg(
            mv.type,
            mv.instrument_id is not None,
            mv.units,
            mv.amount,
            mv.currency,
            mv.trade_date,
            mv.value_date,
        )
    it = by_ref.get(_row_ref(side))
    if it is None or it.status != "ok":
        return None
    return _leg_of(it)


def pair_legs(
    session: Session, a: PairSide, b: PairSide, items: Sequence[Item]
) -> tuple[PairLeg, PairLeg] | None:
    """Legs of two sides for validating a pair a user proposes (``None`` = a side is unusable)."""
    by_ref = {it.ref: it for it in items if it.parsed is not None and it.status == "ok"}
    first = _leg_for_side(session, a, by_ref, {})
    second = _leg_for_side(session, b, by_ref, {})
    if first is None or second is None:
        return None
    return first, second


# --------------------------------------------------------------------------- positions


def _positions(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    live: list[Item],
    accounts: AccountIndex,
    instruments: InstrumentIndex,
) -> None:
    seen: dict[str, InstrumentKey] = {}
    placed: list[Item] = []
    lines: set[tuple[Any, ...]] = set()
    for it in live:
        row = _pos(it)
        if not _account_of(it, row.account_ref, batch, state, accounts, asm):
            continue
        it.currency = row.currency or accounts.rows[it.account_id or 0].currency
        if row.instrument is not None and not _instrument_of(
            it, row.instrument, state, instruments, asm, seen
        ):
            continue
        ident: int | str | None = it.instrument_id
        if ident is None and row.instrument is not None:
            ident = identity_text(row.instrument)  # a new instrument: identified by its key
        slot = (it.account_id or 0, row.as_of, ident, "" if row.instrument else it.currency)
        if slot in lines:
            _fail(it, "E_DUPLICATE_POSITION", "isin" if row.instrument else "currency")
            continue
        lines.add(slot)
        placed.append(it)
    existing = _existing_lines(session, {(it.account_id or 0, _pos(it).as_of) for it in placed})
    for it in placed:
        row = _pos(it)
        signature = (
            it.account_id,
            row.as_of,
            it.instrument_id,
            it.currency,
            row.units,
            row.value,
            row.cost,
            row.price,
            row.price_date,
        )
        if signature in existing:
            it.status = "duplicate"
        else:
            if row.units is not None and row.instrument is not None:
                _add(asm.totals, f"units:{label_of(row.instrument)}", row.units)
            if row.value is not None:
                _add(asm.totals, f"value:{it.currency}", row.value)
    if state.opts.get("store_prices", True):
        plan_rows = [
            (it.ref, it.instrument_id, _pos(it).price_date, _pos(it).price)
            for it in placed
            if it.status == "ok"
            and it.instrument_id is not None
            and _pos(it).price is not None
            and _pos(it).price_date is not None
            and instruments.rows[it.instrument_id].currency == it.currency
        ]
        _price_plan(session, asm, plan_rows, on_conflict="replace")


def _price_row(it: Item) -> ParsedPrice:
    parsed = it.parsed
    if not isinstance(parsed, ParsedPrice):
        raise TypeError("price row")
    return parsed


def _pos(it: Item) -> ParsedPosition:
    parsed = it.parsed
    if not isinstance(parsed, ParsedPosition):
        raise TypeError("position row")
    return parsed


def _existing_lines(session: Session, snapshots: set[tuple[int, date]]) -> set[tuple[Any, ...]]:
    found: set[tuple[Any, ...]] = set()
    for account_id, as_of in snapshots:
        for line, snap_account, snap_date in session.execute(
            select(m.DeclaredPosition, m.PositionSnapshot.account_id, m.PositionSnapshot.as_of)
            .join(m.PositionSnapshot, m.PositionSnapshot.id == m.DeclaredPosition.snapshot_id)
            .where(m.PositionSnapshot.account_id == account_id, m.PositionSnapshot.as_of == as_of)
        ):
            found.add(
                (
                    snap_account,
                    snap_date,
                    line.instrument_id,
                    line.currency,
                    line.units,
                    line.value,
                    line.cost,
                    line.price,
                    line.price_date,
                )
            )
    return found


# ------------------------------------------------------------------------------ prices


def _prices(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    live: list[Item],
    instruments: InstrumentIndex,
) -> None:
    seen: dict[str, InstrumentKey] = {}
    plan_rows: list[tuple[SourceRef, int, date, Decimal | None]] = []
    screen: int | None = state.opts.get("instrument_id")
    for it in live:
        row = _price_row(it)
        if row.instrument == InstrumentKey():  # the file does not name it: the one of the screen
            if state.opts.get("trial_no_instrument"):
                continue
            if screen is None or screen not in instruments.rows:
                _fail(it, "E_INSTRUMENT_UNRESOLVED", "isin")
                continue
            it.instrument_id = screen
        elif not _instrument_of(it, row.instrument, state, instruments, asm, seen):
            if it.status == "ok" and it.instrument_id is None:
                asm.derived_errors.append(RowIssue(it.ref, "E_INSTRUMENT_UNRESOLVED", "isin"))
            continue
        if it.instrument_id is None:  # a "new instrument" decision is never valid for prices
            asm.derived_errors.append(RowIssue(it.ref, "E_INSTRUMENT_UNRESOLVED", "isin"))
            continue
        if screen is not None and it.instrument_id != screen:
            it.status, it.error = "skipped", None  # a row of another instrument
            continue
        currency = instruments.rows[it.instrument_id].currency
        it.currency = currency
        if row.currency is not None and row.currency != currency:
            _fail(it, "E_CURRENCY", "currency")
            continue
        plan_rows.append((it.ref, it.instrument_id, row.on, row.price))
    on_conflict = str(state.opts.get("on_conflict", "replace"))
    errors = _price_plan(session, asm, plan_rows, on_conflict=on_conflict)
    by_ref = {it.ref: it for it in live}
    for ref in errors:
        _fail(by_ref[ref], "E_PRICE_CONFLICT", "price")
    if screen is not None and asm.price_apart * PRICE_APART_SHARE > asm.price_common:
        asm.warnings.insert(0, RowIssue(_NOREF, "W_PRICE_MISMATCH", "price", "warning"))


def _price_plan(
    session: Session,
    asm: Assembly,
    rows: Sequence[tuple[SourceRef, int | None, date | None, Decimal | None]],
    *,
    on_conflict: str,
) -> list[SourceRef]:
    """Plan each price against the stored ones (SPEC 4.2 precedence, 7.4 jumps).

    Returns the refs of rows that conflict with another row of the same file (same instrument
    and date, different price after resolving the instruments).
    """
    todo = sorted(
        (r for r in rows if r[1] is not None and r[2] is not None and r[3] is not None),
        key=lambda r: (r[1] or 0, r[2] or date.min),  # stable: keeps the order of the file
    )
    ids = sorted({r[1] for r in todo if r[1] is not None})
    stored: dict[int, dict[date, tuple[Decimal, PriceSourceKind, bool]]] = defaultdict(dict)
    declared: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    for chunk in chunks(ids):
        for ins_id, on, price, source, review in session.execute(
            select(
                m.Price.instrument_id,
                m.Price.on_date,
                m.Price.price,
                m.Price.source,
                m.Price.needs_review,
            ).where(m.Price.instrument_id.in_(chunk))
        ):
            stored[ins_id][on] = (price, source, bool(review))
        for ins_id, on, price in session.execute(
            select(
                NotNullable(m.DeclaredPosition.instrument_id),
                NotNullable(m.DeclaredPosition.price_date),
                NotNullable(m.DeclaredPosition.price),
            ).where(
                m.DeclaredPosition.instrument_id.in_(chunk),
                m.DeclaredPosition.price.is_not(None),
                m.DeclaredPosition.price_date.is_not(None),
            )
        ):
            declared[ins_id].append((on, price))
    events = split_events(session, ids)
    accepted_days: dict[int, list[date]] = {}
    accepted_price: dict[int, dict[date, Decimal]] = {}
    for ins_id in ids:
        good = {on: v[0] for on, v in stored[ins_id].items() if not v[2]}
        accepted_price[ins_id] = good
        accepted_days[ins_id] = sorted(good)
        declared[ins_id].sort()
    counts = {"new": 0, "replaced": 0, "kept": 0}
    planned: dict[tuple[int, date], Decimal] = {}
    conflicts: list[SourceRef] = []
    for ref, target, day, quote in todo:
        if target is None or day is None or quote is None:  # filtered out above
            continue
        ins_id, on, price = target, day, quote
        slot = (ins_id, on)
        if slot in planned:
            if planned[slot] != price:
                conflicts.append(ref)
            continue
        planned[slot] = price
        existing = stored[ins_id].get(on)
        outcome = "new"
        manual = False
        if existing is not None:
            old_price, source, review = existing
            if not review:
                asm.price_common += 1
                asm.price_apart += int(abs(price - old_price) > old_price * PRICE_APART)
            manual = source is PriceSourceKind.MANUAL
            if (
                manual
                or on_conflict == "keep"
                or (old_price == price and source in (PriceSourceKind.CSV, PriceSourceKind.IMPORT))
            ):
                outcome = "kept"
            else:
                outcome = "replaced"
        flagged = False
        if outcome != "kept":
            flagged = needs_review(
                price,
                _reference,
                accepted_days[ins_id],
                accepted_price[ins_id],
                declared[ins_id],
                on,
                events[ins_id],
            )
            known = on in accepted_price[ins_id]
            if flagged:  # stored with needs_review: not a reference for the next rows
                if known:
                    accepted_days[ins_id].remove(on)
                    del accepted_price[ins_id][on]
            else:
                if not known:
                    insort(accepted_days[ins_id], on)
                accepted_price[ins_id][on] = price
        counts[outcome] += 1
        asm.prices.append(PricePlan(ref, ins_id, on, price, outcome, flagged))
        asm.flagged += int(flagged)
        if manual:
            asm.warnings.append(RowIssue(ref, "W_PRICE_KEPT", "price", "warning"))
        if flagged:
            asm.warnings.append(RowIssue(ref, "W_PRICE_JUMP", "price", "warning"))
    previous = asm.price_counts or {"new": 0, "replaced": 0, "kept": 0}
    asm.price_counts = {k: previous[k] + counts[k] for k in counts}
    return conflicts


def _reference(
    days: list[date],
    prices: Mapping[date, Decimal],
    declared: Sequence[tuple[date, Decimal]],
    on: date,
    splits: SplitEvents,
) -> Decimal | None:
    """Like ``app.prices.store.reference_price``: last accepted price before ``on``, rescaled
    by the splits of the instrument dated between it and ``on``."""
    i = bisect_left(days, on)
    if i > 0:
        return adjust_reference(prices[days[i - 1]], days[i - 1], on, splits)
    best: tuple[date, Decimal] | None = None
    for day, price in declared:
        if day <= on:
            best = (day, price)
    return None if best is None else adjust_reference(best[1], best[0], on, splits)


# ------------------------------------------------------------------------------ counts


def recount(asm: Assembly, state: BatchState) -> None:
    """Counts and the checks that depend on them. Safe to run again (after the matches of 6.6)."""
    asm.warnings = [w for w in asm.warnings if w.code != "W_DEDUPE_HIGH"]
    asm.derived_errors = [e for e in asm.derived_errors if e.code != "E_SNAPSHOT_LINES"]
    asm.over_limit = False
    asm.needs_ack = False
    asm.ratio = Decimal(0)
    _counts(asm, state)


def _counts(asm: Assembly, state: BatchState) -> None:
    counts = dict.fromkeys(REVIEW_STATUS, 0)
    for it in asm.items:
        counts[it.status] += 1
    counts["ignored"] += state.ignored
    counts["skipped"] += state.skipped
    asm.counts = counts
    keyed = [
        it
        for it in asm.items
        if it.tombstoned
        or (
            it.status in ("ok", "duplicate")
            and not it.same  # the user decided it: nothing to acknowledge
            and isinstance(it.parsed, ParsedMovement | ParsedCashLine | ParsedPosition)
        )
    ]
    duplicates = sum(1 for it in keyed if it.status == "duplicate")
    if keyed:
        asm.ratio = (Decimal(duplicates) / Decimal(len(keyed))).quantize(Decimal("0.0001"))
    if asm.ratio > DEDUPE_HIGH:
        asm.warnings.append(RowIssue(_NOREF, "W_DEDUPE_HIGH", None, "warning"))
        asm.needs_ack = not state.ack_dedupe
    data_rows = counts["ok"] + counts["duplicate"] + counts["error"]
    # A cash statement that carries a balance is worth committing without movements: only the
    # balance snapshot is stored (all its rows are duplicates, ignored or covered elsewhere).
    asm.nothing = data_rows == 0 and not asm.cash_balances
    per_snapshot: dict[tuple[int | None, object], int] = {}
    for it in asm.items:
        if it.status == "ok" and isinstance(it.parsed, ParsedPosition):
            key = (it.account_id, it.parsed.as_of)
            per_snapshot[key] = per_snapshot.get(key, 0) + 1
    if any(n > MAX_SNAPSHOT_LINES for n in per_snapshot.values()):
        asm.over_limit = True
        asm.derived_errors.append(RowIssue(_NOREF, "E_SNAPSHOT_LINES", None, "error"))


__all__ = [
    "Assembly",
    "BatchState",
    "CashBalance",
    "Item",
    "OpeningMove",
    "Pair",
    "PairSide",
    "PricePlan",
    "assemble",
    "chunks",
    "item_from_row",
    "movement_totals",
    "pair_legs",
    "recount",
    "tombstone_keys",
]
