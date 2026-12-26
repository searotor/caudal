"""Batch level post-processing of parsed rows (pure; SPEC 6 steps 4 and 6, IMPORT_PROFILES 14-16).

Everything here depends only on the profile and the parsed rows, never on the database:

* :func:`parse_records` runs the extractor output through the :class:`RowParser` and the checks
  below (balance check, price conflicts, opening balance, transfer proposals).
* :func:`check_balances`: ``cash.balance_check`` on statements in either order.
* :func:`opening_adjustments`: ``cash.opening_balance: from_first_row`` (SPEC 4.3).
* :func:`propose_transfer_pairs`: ``transfers`` (IMPORT_PROFILES 15), proposals only.
* :func:`finalize_dedupe`: account and ordinal of the dedupe key (IMPORT_PROFILES 14).
* :func:`chronological`: file order -> chronological order (``table.order``), for ``seq``.
"""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Final

from app.core.types import MovementType
from app.imports.matching import MATCH_MAX_DAYS
from app.imports.parse import (
    ParsedIgnored,
    RowParser,
    TypeIssue,
    fingerprint,
    unknown_type_texts,
)
from app.imports.profile import ImportProfile, TransfersSpec
from app.imports.textnorm import normalize_text
from app.imports.types import (
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPrice,
    ParsedRow,
    RawRecord,
    RowIssue,
    SourceRef,
)

OPENING_DESCRIPTION: Final = "saldo inicial"  # SPEC 4.3 (the stored description is Spanish)
_NOREF: Final = SourceRef(0, 0, None)

Item = ParsedRow | ParsedIgnored | RowIssue


@dataclass(frozen=True, slots=True)
class LastBalance:
    """The last balance of a statement: account reference, currency ("" = the account's)."""

    account_ref: str | None
    currency: str
    as_of: date
    balance: Decimal
    position: int = 0  # position of the row in the chronological order (tie-break, F4-B5)


# --------------------------------------------------------------------------- order


def chronological[T](items: Sequence[T], order: str, sheet_of: Callable[[T], int]) -> list[T]:
    """Rows in chronological order. ``descending`` files list the newest row first, so every
    sheet is reversed (sheets keep their order); ``ascending`` and ``unknown`` keep file order."""
    if order != "descending":
        return list(items)
    out: list[T] = []
    group: list[T] = []
    current: int | None = None
    for item in items:
        sheet = sheet_of(item)
        if current is not None and sheet != current:
            out.extend(reversed(group))
            group = []
        current = sheet
        group.append(item)
    out.extend(reversed(group))
    return out


# --------------------------------------------------------------------------- balance check


def check_balances(items: Sequence[Item], profile: ImportProfile) -> list[RowIssue]:
    """``E_BALANCE_MISMATCH`` where previous balance + amount != balance (IMPORT_PROFILES 16).

    ``items`` are in file order. Rows ``ignore``d by ``types`` count (their amount moves the
    balance); rows with an error or without balance break the chain. Rows are grouped by sheet and
    account. With ``table.order: unknown`` the check is skipped with ``W_BALANCE_CHECK_SKIPPED``.
    """
    if profile.kind != "cash" or not profile.balance_check:
        return []
    order = profile.table.order
    if order == "unknown":
        return [RowIssue(_NOREF, "W_BALANCE_CHECK_SKIPPED", "balance", "warning")]

    def sheet_of(item: Item) -> int:
        return item.ref.sheet

    ordered = chronological(items, order, sheet_of)
    issues: list[RowIssue] = []
    last: dict[tuple[int, str | None], Decimal | None] = {}
    for item in ordered:
        if isinstance(item, RowIssue):
            if item.severity == "error":
                last.clear()
            continue
        if not isinstance(item, ParsedCashLine | ParsedIgnored):
            continue
        key = (item.ref.sheet, item.account_ref)
        balance = item.balance
        amount = item.amount
        previous = last.get(key)
        if balance is None or amount is None:
            last[key] = None
            continue
        if previous is not None and previous + amount != balance:
            issues.append(RowIssue(item.ref, "E_BALANCE_MISMATCH", "balance", "error"))
        last[key] = balance
    return issues


def last_balances(items: Sequence[Item], profile: ImportProfile) -> list[LastBalance]:
    """The last balance of the statement per account reference and currency (SPEC 5.7).

    Needs a known order (``table.order`` not ``unknown``). Rows ``ignore``d by ``types`` count (the
    balance after them is the balance of the file); rows without date or balance do not. The last
    row is the one with the latest date, the later one in chronological order on a tie.
    """
    if profile.kind != "cash" or profile.table.order == "unknown":
        return []
    ordered = chronological(items, profile.table.order, lambda item: item.ref.sheet)
    best: dict[tuple[str | None, str], tuple[date, int, Decimal]] = {}
    for position, item in enumerate(ordered):
        if not isinstance(item, ParsedCashLine | ParsedIgnored):
            continue
        if item.balance is None or item.trade_date is None:
            continue
        currency = item.currency  # "" = the account's (no currency column in the profile)
        key = (item.account_ref, currency)
        current = best.get(key)
        if current is None or (item.trade_date, position) >= (current[0], current[1]):
            best[key] = (item.trade_date, position, item.balance)
    return [LastBalance(ref, ccy, day, bal, pos) for (ref, ccy), (day, pos, bal) in best.items()]


# --------------------------------------------------------------------------- opening balance


def _first_rows(
    items: Sequence[Item], profile: ImportProfile
) -> dict[str | None, ParsedCashLine | ParsedIgnored]:
    """The first chronological row with a date of each account reference."""
    rows = [i for i in items if isinstance(i, ParsedCashLine | ParsedIgnored)]
    ordered = chronological(rows, profile.table.order, lambda r: r.ref.sheet)
    first: dict[str | None, ParsedCashLine | ParsedIgnored] = {}
    for row in ordered:
        if row.trade_date is None:
            continue
        current = first.get(row.account_ref)
        if current is None or (
            current.trade_date is not None and row.trade_date < current.trade_date
        ):
            first[row.account_ref] = row
    return first


def zero_openings(items: Sequence[Item], profile: ImportProfile) -> list[tuple[str | None, date]]:
    """Accounts whose statement starts at zero (``from_first_row`` with ``balance - amount == 0``
    on the first row), with the date of that row. No opening is proposed for them, but an opening
    an earlier import wrote after that date counts the movements of this file twice: the importer
    offers to remove it (``W_OPENING_MOVABLE``, 0.1.0.dev10)."""
    if profile.kind != "cash" or profile.cash is None or profile.cash.opening_balance == "none":
        return []
    out: list[tuple[str | None, date]] = []
    for account, row in _first_rows(items, profile).items():
        if row.balance is None or row.amount is None or row.trade_date is None:
            continue
        if row.balance - row.amount == 0:
            out.append((account, row.trade_date))
    return out


def opening_adjustments(items: Sequence[Item], profile: ImportProfile) -> list[ParsedCashLine]:
    """Proposed ``adjustment`` of cash for ``cash.opening_balance: from_first_row`` (SPEC 4.3).

    Dated the day before the first chronological row of each account, with amount
    ``balance - amount`` of that row and description "saldo inicial". Nothing is proposed if the
    first row has no balance or the amount would be 0. The importer drops the proposal if the
    account already has earlier movements.
    """
    if profile.kind != "cash" or profile.cash is None or profile.cash.opening_balance == "none":
        return []
    out: list[ParsedCashLine] = []
    for account, row in _first_rows(items, profile).items():
        if row.balance is None or row.amount is None or row.trade_date is None:
            continue
        opening = row.balance - row.amount
        if opening == 0:
            continue
        day = row.trade_date - timedelta(days=1)
        currency = row.currency if isinstance(row, ParsedCashLine) else ""
        key = fingerprint(
            "cash", [day.isoformat(), "opening", format(opening, "f"), OPENING_DESCRIPTION]
        )
        out.append(
            ParsedCashLine(
                row.ref,
                account,
                MovementType.ADJUSTMENT,
                day,
                None,
                opening,
                currency,
                None,
                OPENING_DESCRIPTION,
                None,
                None,
                key,
            )
        )
    return out


# --------------------------------------------------------------------------- transfers


@dataclass(frozen=True, slots=True)
class TransferProposals:
    """``pairs`` are ``(transfer_out, transfer_in)`` references; ``ambiguous`` rows have several
    candidates and need a choice in the preview."""

    pairs: tuple[tuple[SourceRef, SourceRef], ...] = ()
    ambiguous: tuple[SourceRef, ...] = ()


@dataclass(frozen=True, slots=True)
class _Leg:
    ref: SourceRef
    out: bool
    day: date
    securities: bool
    value: Decimal | None
    transfer_ref: str | None


def _legs(rows: Iterable[ParsedMovement | ParsedCashLine]) -> list[_Leg]:
    legs: list[_Leg] = []
    for row in rows:
        if row.type not in (MovementType.TRANSFER_IN, MovementType.TRANSFER_OUT):
            continue
        out = row.type is MovementType.TRANSFER_OUT
        if isinstance(row, ParsedMovement):
            securities = row.instrument is not None
            if securities:
                value = abs(row.units) * row.price if row.units and row.price else None
            else:
                value = abs(row.amount)
            legs.append(_Leg(row.ref, out, row.trade_date, securities, value, row.transfer_ref))
        else:
            legs.append(_Leg(row.ref, out, row.trade_date, False, abs(row.amount), None))
    return legs


def _close(spec: TransfersSpec, a: _Leg, b: _Leg) -> bool:
    """Values within the tolerance (securities) or equal (cash)."""
    if a.value is None or b.value is None:
        return False
    if not a.securities:
        return a.value == b.value
    if a.value == 0:
        return b.value == 0
    return abs(a.value - b.value) <= a.value * spec.amount_tolerance_pct / 100


def propose_transfer_pairs(
    rows: Iterable[ParsedMovement | ParsedCashLine], spec: TransfersSpec | None = None
) -> TransferProposals:
    """Pair ``transfer_out`` with ``transfer_in`` (IMPORT_PROFILES 15). Proposals only.

    ``pair_by: amount``: the entry is dated between the exit and ``max_days`` later and the market
    values (``|units| x price`` of securities) agree within ``amount_tolerance_pct``; cash
    transfers need equal amounts. ``pair_by: transfer_ref``: same non-empty reference. A pair is
    proposed only if each leg is the only candidate of the other; otherwise both are ambiguous.
    """
    spec = spec if spec is not None else TransfersSpec(max_days=MATCH_MAX_DAYS)
    legs = _legs(rows)
    outs = [leg for leg in legs if leg.out]
    ins = sorted((leg for leg in legs if not leg.out), key=lambda leg: leg.day)
    days = [leg.day for leg in ins]
    candidates_of_out: dict[SourceRef, list[_Leg]] = {}
    candidates_of_in: dict[SourceRef, list[_Leg]] = {}
    for out in outs:
        lo = bisect_left(days, out.day)
        hi = bisect_right(days, out.day + timedelta(days=spec.max_days))
        for cand in ins[lo:hi]:
            if cand.securities != out.securities:
                continue
            if spec.pair_by == "transfer_ref":
                ok = bool(out.transfer_ref) and normalize_text(out.transfer_ref or "") == (
                    normalize_text(cand.transfer_ref or "")
                )
            else:
                ok = _close(spec, out, cand)
            if ok:
                candidates_of_out.setdefault(out.ref, []).append(cand)
                candidates_of_in.setdefault(cand.ref, []).append(out)
    pairs: list[tuple[SourceRef, SourceRef]] = []
    ambiguous: list[SourceRef] = []
    for out in outs:
        found = candidates_of_out.get(out.ref, [])
        if len(found) == 1 and len(candidates_of_in[found[0].ref]) == 1:
            pairs.append((out.ref, found[0].ref))
        elif found:
            ambiguous.append(out.ref)
            ambiguous.extend(c.ref for c in found)
    return TransferProposals(tuple(pairs), tuple(dict.fromkeys(ambiguous)))


# --------------------------------------------------------------------------- dedupe


def final_dedupe_key(kind: str, account_id: int | None, fp: str, ordinal: int) -> str:
    """SHA-256 (hex) of ``[kind, account_id, fingerprint, ordinal]`` (IMPORT_PROFILES 14)."""
    payload = json.dumps([kind, account_id, fp, ordinal], separators=(",", ":"))
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def finalize_dedupe(
    rows: Sequence[ParsedMovement | ParsedCashLine],
    kind: str,
    account_id_of: Callable[[str | None], int | None],
) -> tuple[list[ParsedMovement | ParsedCashLine], list[RowIssue]]:
    """Replace each row's fingerprint by the final key (account and ordinal in the file).

    ``account_id_of`` maps a row's ``account_ref`` to the target account id. Rows that share
    fingerprint and account get ordinals 1, 2, ...; each ordinal above 1 raises
    ``W_DEDUPE_ORDINAL`` (IMPORT_PROFILES 14).
    """
    seen: dict[tuple[int | None, str], int] = {}
    out: list[ParsedMovement | ParsedCashLine] = []
    warnings: list[RowIssue] = []
    for row in rows:
        account = account_id_of(row.account_ref)
        slot = (account, row.dedupe_key)
        seen[slot] = seen.get(slot, 0) + 1
        ordinal = seen[slot]
        if ordinal > 1:
            warnings.append(RowIssue(row.ref, "W_DEDUPE_ORDINAL", None, "warning"))
        out.append(
            replace(row, dedupe_key=final_dedupe_key(kind, account, row.dedupe_key, ordinal))
        )
    return out, warnings


# --------------------------------------------------------------------------- prices


def _instrument_identity(key: InstrumentKey) -> tuple[str | None, ...]:
    return (
        key.isin,
        (key.ticker or "").casefold() or None,
        (key.other_code or "").casefold() or None,
        normalize_text(key.name or "") or None,
    )


def resolve_price_duplicates(
    prices: Sequence[ParsedPrice],
) -> tuple[list[ParsedPrice], list[ParsedPrice], list[RowIssue]]:
    """Same instrument and date twice in a file (IMPORT_PROFILES 16).

    Returns ``(kept, duplicates, issues)``: an equal price makes the second row a duplicate; a
    different price gives ``E_PRICE_CONFLICT`` on every row of that instrument and date.
    """
    first: dict[tuple[tuple[str | None, ...], date], ParsedPrice] = {}
    conflicts: set[tuple[tuple[str | None, ...], date]] = set()
    for row in prices:
        key = (_instrument_identity(row.instrument), row.on)
        other = first.setdefault(key, row)
        if other is not row and other.price != row.price:
            conflicts.add(key)
    kept: list[ParsedPrice] = []
    duplicates: list[ParsedPrice] = []
    issues: list[RowIssue] = []
    for row in prices:
        key = (_instrument_identity(row.instrument), row.on)
        if key in conflicts:
            issues.append(RowIssue(row.ref, "E_PRICE_CONFLICT", "price", "error"))
        elif first[key] is row:
            kept.append(row)
        else:
            duplicates.append(row)
    return kept, duplicates, issues


# --------------------------------------------------------------------------- the whole batch


@dataclass(slots=True)
class ParsedBatch:
    """Result of :func:`parse_records` (file order everywhere)."""

    rows: list[ParsedRow] = field(default_factory=list)
    ignored: list[ParsedIgnored] = field(default_factory=list)
    duplicates: list[ParsedPrice] = field(default_factory=list)  # kind prices only
    issues: list[RowIssue] = field(default_factory=list)  # errors and warnings
    unknown_type_texts: list[str] = field(default_factory=list)  # preview only; never log
    opening: list[ParsedCashLine] = field(default_factory=list)
    balances: list[LastBalance] = field(default_factory=list)  # kind cash: last balance of the file
    zero_openings: list[tuple[str | None, date]] = field(default_factory=list)  # kind cash
    transfers: TransferProposals = field(default_factory=TransferProposals)

    @property
    def errors(self) -> list[RowIssue]:
        return [i for i in self.issues if i.severity == "error"]


def parse_records(
    items: Iterable[RawRecord | RowIssue],
    profile: ImportProfile,
    *,
    today: date | None = None,
    default_as_of: date | None = None,
) -> ParsedBatch:
    """Interpret every record and run the batch checks. Never raises for row problems."""
    parser = RowParser(today=today, default_as_of=default_as_of)
    batch = ParsedBatch()
    sequence: list[Item] = []
    for item in items:
        if isinstance(item, RowIssue):
            batch.issues.append(item)
            sequence.append(item)
            continue
        outcome = parser.parse_row(item, profile)
        batch.issues.extend(outcome.warnings)
        row = outcome.row
        sequence.append(row)
        if isinstance(row, RowIssue):
            batch.issues.append(row)
        elif isinstance(row, ParsedIgnored):
            batch.ignored.append(row)
        else:
            batch.rows.append(row)
    batch.unknown_type_texts = unknown_type_texts(
        [i for i in batch.issues if isinstance(i, TypeIssue)]
    )
    if profile.kind == "cash":
        batch.issues.extend(check_balances(sequence, profile))
        batch.opening = opening_adjustments(sequence, profile)
        batch.zero_openings = zero_openings(sequence, profile)
        batch.balances = last_balances(sequence, profile)
    if profile.kind == "prices":
        prices = [r for r in batch.rows if isinstance(r, ParsedPrice)]
        kept, batch.duplicates, conflict_issues = resolve_price_duplicates(prices)
        batch.rows = list(kept)
        batch.issues.extend(conflict_issues)
    if profile.kind in ("transactions", "cash"):
        movements = [r for r in batch.rows if isinstance(r, ParsedMovement | ParsedCashLine)]
        batch.transfers = propose_transfer_pairs(movements, profile.transfers)
    return batch
