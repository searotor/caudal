"""Links between loan installments and charges (SPEC 5.13.7, 8.4 quater): pure matching with mutual
uniqueness and a fixed pair budget (like 5.8.4), and the split of a linked charge into principal,
interest and fee.

An installment has one charge (`find_loan_links`). The events of a loan are searched apart and may
have several movements (SPEC 16.3.11 and 16.3.12): the charges of a prepayment
(`find_prepayment_links`) and the entries of a disbursement (`find_disbursement_links`). So is the
charge of an expense of the loan that was paid apart (`find_cost_links`, SPEC 16.3.13).

Nothing is linked here: the services propose and the user accepts. The caller passes in
`linked_movements` every movement that is not eligible for reasons this module cannot see: an
`applied` row of `movement_match`, an `applied` `planned_link` or `loan_payment_link`, or a manual
category of kind `income`.

Import `app.core.calc.loan_links`.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import product
from typing import Final, Literal

from app.core.calc.loans import Schedule
from app.core.calc.model import LoanError, LoanSplit, MovementRow
from app.core.calc.numeric import in_calc_context
from app.core.calc.planned_links import AMBIGUOUS_SHOWN, MATCH_PAIR_BUDGET
from app.core.types import Money, MovementType

LOAN_LINK_MAX_DAYS: Final = 7
LOAN_LINK_TOL: Final = Decimal("0.15")
LOAN_LINK_SCAN_MAX: Final = 20_000
LOAN_LINK_MAX_SPAN_DAYS: Final = 731
LOAN_LINK_APPLY_MAX: Final = 500
PAYMENT_DIFFERS: Final = Decimal("0.01")
LOAN_EVENT_MANUAL_DAYS: Final = 60
LOAN_EVENT_LINK_MAX: Final = 10  # movements of an event

DueKind = Literal["installment", "prepayment", "disbursement", "cost"]
DueKey = tuple[int, str, int]  # (loan_id, kind, seq)


@dataclass(frozen=True)
class LoanDue:
    loan_id: int
    kind: DueKind
    seq: int  # installment k, or the id of the event (0: the initial disbursement) or of the cost
    due: date
    expected: Money  # p_k, X + I + F with the interest I charged at once, D − W, or the cost
    principal: Money  # C_k, X, the disbursement D, or the cost
    fee: Money  # 0, F, or W: the expenses taken out of the disbursement
    account_id: int | None  # the charge account; without one there are no proposals
    currency: str

    @property
    def key(self) -> DueKey:
        return (self.loan_id, self.kind, self.seq)


@dataclass(frozen=True)
class LoanLinkProposal:
    due: LoanDue
    movement_id: int
    days: int
    differs: bool  # W_LOAN_PAYMENT_DIFFERS: |a − expected| > 0.01


@dataclass(frozen=True)
class AmbiguousDue:
    due: LoanDue
    candidates: Sequence[LoanLinkProposal]  # at most AMBIGUOUS_SHOWN


@dataclass(frozen=True)
class LoanLinkResult:
    proposals: Sequence[LoanLinkProposal]
    ambiguous: Sequence[AmbiguousDue]
    truncated: bool  # W_LOAN_LINK_TRUNCATED: more than LOAN_LINK_SCAN_MAX rows or the budget


@dataclass(frozen=True)
class EventLinkOption:
    """A set of movements that can be those of an event."""

    due: LoanDue
    movement_ids: tuple[int, ...]  # ascending
    days: int  # of the farthest one
    difference: Money  # |their sum − what is looked for|
    # id of the opening fee, written as charged apart, that the entry came without: accepting the
    # option makes it a withheld one (SPEC 16.3.13)
    opening_fee: int | None = None

    @property
    def differs(self) -> bool:  # W_LOAN_PAYMENT_DIFFERS
        return self.difference > PAYMENT_DIFFERS


@dataclass(frozen=True)
class AmbiguousEvent:
    due: LoanDue
    options: Sequence[EventLinkOption]  # at most AMBIGUOUS_SHOWN


@dataclass(frozen=True)
class EventLinkResult:
    proposals: Sequence[EventLinkOption]
    ambiguous: Sequence[AmbiguousEvent]
    truncated: bool  # as in `LoanLinkResult`


def check_link_range(start: date, end: date) -> None:
    """[start, end] has at most 731 days counting both ends (`E_LOAN_LINK_RANGE`)."""
    if end < start or (end - start).days + 1 > LOAN_LINK_MAX_SPAN_DAYS:
        raise LoanError("E_LOAN_LINK_RANGE")


def scan_window(start: date, end: date) -> tuple[date, date]:
    """Dates of the movements to read for the dues of [start, end] (SPEC 5.13.7)."""
    margin = timedelta(days=2 * LOAN_LINK_MAX_DAYS)
    return start - margin, end + margin


def loan_dues(schedule: Schedule, account_id: int | None, start: date, end: date) -> list[LoanDue]:
    """Dues of a loan with a date in [start, end]: each installment k (p_k, C_k) and each
    prepayment (X + I + F, X, F), by date. Without the disbursements: they are not charges."""
    terms = schedule.terms
    out: list[LoanDue] = []
    for x in schedule.installments:
        if start <= x.due <= end:
            out.append(
                LoanDue(
                    terms.id, "installment", x.seq, x.due, x.payment, x.principal,
                    Decimal("0.00"), account_id, terms.currency,
                )
            )  # fmt: skip
    for e in schedule.events:
        if e.kind == "prepayment" and start <= e.on <= end:
            out.append(
                LoanDue(
                    terms.id, "prepayment", e.event_id, e.on, e.charge, e.principal,
                    e.fee, account_id, terms.currency,
                )
            )  # fmt: skip
    out.sort(key=lambda d: (d.due, d.kind, d.seq))
    return out


def loan_disbursements(
    schedule: Schedule, account_id: int | None, withheld: Mapping[int, Money] | None = None
) -> list[LoanDue]:
    """The disbursements of a loan, by date (SPEC 16.3.11). They add up to its principal: the
    initial one, on the signing, is what the entered ones leave, if anything. `withheld`: what the
    bank kept of each one, by event id (0: the initial one)."""
    kept = withheld or {}
    terms = schedule.terms
    entered = [e for e in schedule.events if e.kind == "disbursement"]
    initial = terms.principal - sum((e.principal for e in entered), Decimal(0))
    found = [(0, terms.signed_on, initial)] if initial > 0 else []
    found += [(e.event_id, e.on, e.principal) for e in entered]
    return [
        LoanDue(
            terms.id, "disbursement", seq, on, amount - fee, amount, fee, account_id,
            terms.currency,
        )
        for seq, on, amount in found
        for fee in [kept.get(seq, Decimal("0.00"))]
    ]  # fmt: skip


def event_windows(dues: Iterable[LoanDue]) -> list[tuple[date, date]]:
    """Dates of the movements to read to find those of some events: 7 days around each one,
    joined and in order. The events may be years apart, so there is no limit to the whole."""
    margin = timedelta(days=LOAN_LINK_MAX_DAYS)
    out: list[tuple[date, date]] = []
    for on in sorted({d.due for d in dues}):
        if out and on - margin <= out[-1][1] + timedelta(days=1):
            out[-1] = (out[-1][0], on + margin)
        else:
            out.append((on - margin, on + margin))
    return out


def eligible_movement(row: MovementRow, account_id: int | None, currency: str) -> bool:
    """A `withdrawal` without instrument, of the charge account and in the loan currency. The
    exclusions of other links and manual income categories are the caller's (module doc)."""
    return (
        row.type == MovementType.WITHDRAWAL
        and row.instrument_id is None
        and row.account_id == account_id
        and row.currency == currency
        and row.amount < 0
    )


def loan_link_relation(due: LoanDue, row: MovementRow) -> LoanLinkProposal | None:
    """The relation of SPEC 5.13.7 between a due and a movement, with a = |amount|:
    |Δ days| ≤ 7, |a − expected| ≤ 15 % × expected and a ≥ principal + fee (C_k for an
    installment, X + F for a prepayment, whose expected charge also has the interest that is
    charged at once)."""
    if not eligible_movement(row, due.account_id, due.currency):
        return None
    days = abs((row.trade_date - due.due).days)
    if days > LOAN_LINK_MAX_DAYS:
        return None
    a = abs(row.amount)
    if abs(a - due.expected) > LOAN_LINK_TOL * due.expected:
        return None
    if a < due.principal + due.fee:
        return None
    return LoanLinkProposal(due, row.id, days, abs(a - due.expected) > PAYMENT_DIFFERS)


def split_payment(due: LoanDue, amount_abs: Money) -> LoanSplit | None:
    """The split stored in the link: principal C_k (or X), fee 0 (or F) and the rest as interest;
    None if `amount_abs` does not cover principal + fee."""
    interest = amount_abs - due.principal - due.fee
    if interest < 0:
        return None
    return LoanSplit(due.principal, interest, due.fee)


class _RowIndex:
    """The movements of a type that can be linked, by account and currency, sorted by date."""

    def __init__(
        self, rows: Sequence[MovementRow], kind: MovementType, excluded: AbstractSet[int]
    ) -> None:
        self._rows: dict[tuple[int | None, str], list[MovementRow]] = defaultdict(list)
        for r in rows:
            if r.id not in excluded and r.type == kind:
                self._rows[(r.account_id, r.currency)].append(r)
        self._dates: dict[tuple[int | None, str], list[date]] = {}
        for key, found in self._rows.items():
            found.sort(key=lambda r: (r.trade_date, r.id))
            self._dates[key] = [r.trade_date for r in found]

    def near(self, due: LoanDue) -> list[MovementRow]:
        """Those of the account and currency of `due`, at most 7 days away."""
        key = (due.account_id, due.currency)
        if key not in self._dates:
            return []
        window = timedelta(days=LOAN_LINK_MAX_DAYS)
        low = bisect_left(self._dates[key], due.due - window)
        high = bisect_right(self._dates[key], due.due + window)
        return self._rows[key][low:high]


@in_calc_context
def find_loan_links(
    dues: Sequence[LoanDue],
    rows: Sequence[MovementRow],
    *,
    dismissed: AbstractSet[tuple[DueKey, int]] = frozenset(),
    linked_dues: AbstractSet[DueKey] = frozenset(),
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
    known_concepts: Mapping[int, AbstractSet[str]] | None = None,
    concepts: Mapping[int, str] | None = None,
) -> LoanLinkResult:
    """Unambiguous proposals and ambiguous dues (SPEC 5.13.7, as 5.8.4).

    A due with exactly one candidate that is a candidate of no other due is a proposal; any
    other due with candidates is ambiguous (at most `AMBIGUOUS_SHOWN`, by |Δ days|, |a − p| and
    id). More than `LOAN_LINK_SCAN_MAX` rows or more than `pair_budget` evaluated pairs give
    nothing and `truncated`. The result does not depend on the order of `dues` or `rows`.

    0.1.0.dev12: `known_concepts` (loan -> the normalised concepts of its installments already
    linked) and `concepts` (movement -> its normalised concept). When some candidates of a due
    have a known concept of its loan, only those stay: the bank charges every installment with
    the same concept, so a card payment of a similar amount is not a doubt. Another charge of the
    same loan with another concept (a fee) is not preferred.
    """
    if len(rows) > LOAN_LINK_SCAN_MAX:
        return LoanLinkResult((), (), True)
    index = _RowIndex(rows, MovementType.WITHDRAWAL, linked_movements)
    evaluated = 0
    candidates: dict[DueKey, tuple[LoanDue, list[tuple[int, Decimal, int, bool]]]] = {}
    unique = {d.key: d for d in dues}
    for due in sorted(unique.values(), key=lambda d: (d.due, d.loan_id, d.kind, d.seq)):
        if due.key in linked_dues:
            continue
        near = index.near(due)
        evaluated += len(near)
        if evaluated > pair_budget:
            return LoanLinkResult((), (), True)
        for row in near:
            if (due.key, row.id) in dismissed:
                continue
            relation = loan_link_relation(due, row)
            if relation is not None:
                entry = candidates.setdefault(due.key, (due, []))
                entry[1].append(
                    (relation.days, abs(abs(row.amount) - due.expected), row.id, relation.differs)
                )
    if known_concepts and concepts:
        for due_key, (due, ranked) in list(candidates.items()):
            known = known_concepts.get(due.loan_id)
            if not known:
                continue
            same = [c for c in ranked if concepts.get(c[2]) in known]
            if same:
                candidates[due_key] = (due, same)
    taken = Counter(c[2] for _, found in candidates.values() for c in found)
    proposals: list[LoanLinkProposal] = []
    ambiguous: list[AmbiguousDue] = []
    for due, ranked in candidates.values():
        ranked.sort()
        if len(ranked) == 1 and taken[ranked[0][2]] == 1:
            days, _, mid, differs = ranked[0]
            proposals.append(LoanLinkProposal(due, mid, days, differs))
        else:
            ambiguous.append(
                AmbiguousDue(
                    due,
                    tuple(
                        LoanLinkProposal(due, mid, days, differs)
                        for days, _, mid, differs in ranked[:AMBIGUOUS_SHOWN]
                    ),
                )
            )
    return LoanLinkResult(tuple(proposals), tuple(ambiguous), False)


# ---------------------------------------------------------------- events (SPEC 16.3.11, 16.3.12)


def _groupings(due: LoanDue) -> set[tuple[Money, ...]]:
    """The amounts of the charges when a prepayment is paid in two or three: every way of sharing
    out its principal, the interest charged at once and its fee, without empty charges."""
    interest = due.expected - due.principal - due.fee
    parts = [x for x in (due.principal, interest, due.fee) if x > 0]
    if len(parts) < 2:
        return set()
    if len(parts) == 2:
        return {tuple(sorted(parts))}
    a, b, c = parts
    return {tuple(sorted(x)) for x in ((a, b, c), (a + b, c), (a + c, b), (a, b + c))}


def _decide(
    found: Mapping[DueKey, tuple[LoanDue, Mapping[tuple[int, ...], EventLinkOption]]],
    users: Mapping[int, AbstractSet[DueKey]],
) -> EventLinkResult:
    """A proposal when an event has a single option and its movements serve nothing else."""
    proposals: list[EventLinkOption] = []
    ambiguous: list[AmbiguousEvent] = []
    for due, options in found.values():
        ranked = sorted(options.values(), key=lambda o: (o.days, o.difference, o.movement_ids))
        if len(ranked) == 1 and all(len(users[i]) == 1 for i in ranked[0].movement_ids):
            proposals.append(ranked[0])
        else:
            ambiguous.append(AmbiguousEvent(due, tuple(ranked[:AMBIGUOUS_SHOWN])))
    return EventLinkResult(tuple(proposals), tuple(ambiguous), False)


@in_calc_context
def find_prepayment_links(
    dues: Sequence[LoanDue],
    rows: Sequence[MovementRow],
    *,
    dismissed: AbstractSet[tuple[DueKey, int]] = frozenset(),
    linked_dues: AbstractSet[DueKey] = frozenset(),
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
) -> EventLinkResult:
    """The charges of each prepayment (SPEC 16.3.12): one, with the relation of the installments,
    or two or three that match to the cent a way of sharing out what is expected. Such a
    combination wins over a single charge that is part of it.

    `dues` are those of every loan, installments too: a charge that also serves another due makes
    the prepayment ambiguous. Only prepayments are returned. An option with a dismissed movement
    is not offered. `rows` cover `event_windows` of the prepayments. The limits are those of
    `find_loan_links`; each combination of charges counts as a pair.
    """
    if len(rows) > LOAN_LINK_SCAN_MAX:
        return EventLinkResult((), (), True)
    index = _RowIndex(rows, MovementType.WITHDRAWAL, linked_movements)
    users: dict[int, set[DueKey]] = defaultdict(set)
    found: dict[DueKey, tuple[LoanDue, dict[tuple[int, ...], EventLinkOption]]] = {}
    evaluated = 0
    unique = {d.key: d for d in dues if d.key not in linked_dues}
    for due in sorted(unique.values(), key=lambda d: (d.due, d.loan_id, d.kind, d.seq)):
        options: dict[tuple[int, ...], EventLinkOption] = {}
        by_amount: dict[Money, list[MovementRow]] = defaultdict(list)
        for row in index.near(due):
            evaluated += 1
            if (due.key, row.id) in dismissed or not eligible_movement(
                row, due.account_id, due.currency
            ):
                continue
            by_amount[abs(row.amount)].append(row)
            relation = loan_link_relation(due, row)
            if relation is not None:
                difference = abs(abs(row.amount) - due.expected)
                options[(row.id,)] = EventLinkOption(due, (row.id,), relation.days, difference)
        if evaluated > pair_budget:
            return EventLinkResult((), (), True)
        for amounts in _groupings(due) if due.kind == "prepayment" else ():
            for charges in product(*(by_amount.get(a, ()) for a in amounts)):
                evaluated += 1
                if evaluated > pair_budget:
                    return EventLinkResult((), (), True)
                ids = tuple(sorted({r.id for r in charges}))
                if len(ids) == len(amounts):
                    days = max(abs((r.trade_date - due.due).days) for r in charges)
                    options[ids] = EventLinkOption(due, ids, days, Decimal("0.00"))
        # an exact combination wins over a single charge that is part of it
        combined = {i for ids in options if len(ids) > 1 for i in ids}
        options = {k: o for k, o in options.items() if len(k) > 1 or k[0] not in combined}
        for ids in options:
            for movement_id in ids:
                users[movement_id].add(due.key)
        if options and due.kind == "prepayment":
            found[due.key] = (due, options)
    return _decide(found, users)


def _of_amount(
    due: LoanDue,
    amount: Money,
    rows: Iterable[MovementRow],
    dismissed: AbstractSet[tuple[DueKey, int]],
    opening_fee: int | None = None,
) -> dict[tuple[int, ...], EventLinkOption]:
    """Each movement of `rows` that is alone what is looked for, to 0.01."""
    out: dict[tuple[int, ...], EventLinkOption] = {}
    for row in rows:
        if (due.key, row.id) in dismissed or not eligible_by_hand(due, row):
            continue
        difference = abs(abs(row.amount) - amount)
        if difference <= PAYMENT_DIFFERS:
            days = abs((row.trade_date - due.due).days)
            out[(row.id,)] = EventLinkOption(due, (row.id,), days, difference, opening_fee)
    return out


@in_calc_context
def find_disbursement_links(
    wanted: Sequence[tuple[LoanDue, Money]],
    rows: Sequence[MovementRow],
    *,
    dismissed: AbstractSet[tuple[DueKey, int]] = frozenset(),
    linked_dues: AbstractSet[DueKey] = frozenset(),
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
    opening_fees: Mapping[DueKey, Sequence[tuple[int, Money]]] | None = None,
) -> EventLinkResult:
    """The entry of each disbursement (SPEC 16.3.11): in the charge account, at most 7 days away
    and of the amount looked for, to 0.01. `wanted` are the disbursements of every loan with that
    amount. A manual income category does not exclude a movement: the caller leaves it out of
    `linked_movements`. `rows` cover `event_windows`; the limits are those of `find_loan_links`.

    `opening_fees`: (id, amount) of the opening fees written as charged apart and not linked. Only
    when nothing has the amount looked for, an entry that lacks one of them is offered, and says
    so (SPEC 16.3.13)."""
    if len(rows) > LOAN_LINK_SCAN_MAX:
        return EventLinkResult((), (), True)
    index = _RowIndex(rows, MovementType.CONTRIBUTION, linked_movements)
    users: dict[int, set[DueKey]] = defaultdict(set)
    found: dict[DueKey, tuple[LoanDue, dict[tuple[int, ...], EventLinkOption]]] = {}
    evaluated = 0
    unique = {d.key: (d, amount) for d, amount in wanted if d.key not in linked_dues}
    for due, amount in sorted(unique.values(), key=lambda x: (x[0].due, x[0].loan_id, x[0].seq)):
        near = index.near(due)
        evaluated += len(near)
        options = _of_amount(due, amount, near, dismissed)
        if not options:
            for cost_id, fee in (opening_fees or {}).get(due.key, ()):
                evaluated += len(near)
                options = _of_amount(due, amount - fee, near, dismissed, cost_id) | options
        if evaluated > pair_budget:
            return EventLinkResult((), (), True)
        for (movement_id,) in options:
            users[movement_id].add(due.key)
        if options:
            found[due.key] = (due, options)
    return _decide(found, users)


@in_calc_context
def find_cost_links(
    costs: Sequence[LoanDue],
    rows: Sequence[MovementRow],
    *,
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
) -> EventLinkResult:
    """The charge of each expense paid apart (SPEC 16.3.13): in the charge account, at most 7 days
    away and of its amount, to 0.01. `costs` are those of every loan that have no movement yet: a
    charge that may be of two of them is proposed for neither. The limits are those of
    `find_loan_links`."""
    if len(rows) > LOAN_LINK_SCAN_MAX:
        return EventLinkResult((), (), True)
    index = _RowIndex(rows, MovementType.WITHDRAWAL, linked_movements)
    users: dict[int, set[DueKey]] = defaultdict(set)
    found: dict[DueKey, tuple[LoanDue, dict[tuple[int, ...], EventLinkOption]]] = {}
    evaluated = 0
    for due in sorted(costs, key=lambda d: (d.due, d.loan_id, d.seq)):
        near = index.near(due)
        evaluated += len(near)
        if evaluated > pair_budget:
            return EventLinkResult((), (), True)
        options = _of_amount(due, due.expected, near, frozenset())
        for (movement_id,) in options:
            users[movement_id].add(due.key)
        if options:
            found[due.key] = (due, options)
    return _decide(found, users)


def eligible_by_hand(due: LoanDue, row: MovementRow) -> bool:
    """A movement the user may choose for an event or a cost: of any account, in the currency of
    the loan, without instrument, at most 60 days away; a charge for a prepayment, an entry for a
    disbursement, any of the two for a cost (what is paid in advance may be given back). The
    exclusions of other links are the caller's (module doc)."""
    if row.instrument_id is not None or row.currency != due.currency:
        return False
    if abs((row.trade_date - due.due).days) > LOAN_EVENT_MANUAL_DAYS:
        return False
    if due.kind == "disbursement":
        return row.type == MovementType.CONTRIBUTION and row.amount > 0
    if due.kind == "cost" and row.type == MovementType.CONTRIBUTION:
        return row.amount > 0
    return row.type == MovementType.WITHDRAWAL and row.amount < 0


def amount_missing(due: LoanDue, rows: Sequence[MovementRow]) -> Money:
    """What `rows` lack to cover an event: X + F of a prepayment, or the whole disbursement.
    Negative: what they have in excess."""
    target = due.principal + due.fee if due.kind == "prepayment" else due.principal
    return target - sum((abs(r.amount) for r in rows), Decimal(0))


def split_event(due: LoanDue, rows: Sequence[MovementRow]) -> dict[int, LoanSplit] | None:
    """The split of each movement of an event, by movement id; each charge adds up to its amount.
    None if the charges of a prepayment do not cover X + F, or the entries of a disbursement go
    over it by more than 0.01.

    A disbursement is all principal. Of the expenses W that were taken out of it, only what the
    entries lack counts, min(W, D − A), and it goes to the largest entry (then the lowest id),
    whose principal grows by as much: principal − fee = amount (SPEC 16.3.13).

    In a prepayment, a charge of exactly F is the fee (the nearest one, then the lowest id); the
    others, from the largest, cover the principal, then what is left of the fee, and the rest is
    interest."""
    missing = amount_missing(due, rows)
    zero = Decimal("0.00")
    if due.kind == "disbursement":
        if missing < -PAYMENT_DIFFERS:
            return None
        kept = max(min(due.fee, missing), zero)
        largest = min(rows, key=lambda r: (-r.amount, r.id)).id if rows else None
        return {
            r.id: LoanSplit(r.amount + kept, zero, kept)
            if r.id == largest and kept
            else LoanSplit(r.amount, zero, zero)
            for r in rows
        }
    if missing > 0:
        return None
    out: dict[int, LoanSplit] = {}
    principal, fee = due.principal, due.fee
    exact = [r for r in rows if fee > 0 and abs(r.amount) == fee]
    if exact:
        chosen = min(exact, key=lambda r: (abs((r.trade_date - due.due).days), r.id))
        out[chosen.id] = LoanSplit(zero, zero, fee)
        fee = zero
    for r in sorted(rows, key=lambda r: (-abs(r.amount), r.id)):
        if r.id in out:
            continue
        amount = abs(r.amount)
        to_principal = min(amount, principal)
        to_fee = min(amount - to_principal, fee)
        principal -= to_principal
        fee -= to_fee
        out[r.id] = LoanSplit(to_principal, amount - to_principal - to_fee, to_fee)
    return out


def resplit_links(
    links: Sequence[tuple[DueKey, Money]], dues: Sequence[LoanDue]
) -> tuple[dict[DueKey, tuple[LoanDue, LoanSplit]], list[DueKey]]:
    """The applied links recomputed with a new schedule (SPEC 5.13.7, «Cambios del préstamo»):
    for each (due key, |amount|), the due of the new schedule and the new split. The second
    value lists the links whose due no longer exists or whose amount no longer covers its
    principal (+ fee): the change must be rejected with `E_LOAN_LINK_CONFLICT`."""
    by_key = {d.key: d for d in dues}
    out: dict[DueKey, tuple[LoanDue, LoanSplit]] = {}
    conflicts: list[DueKey] = []
    for key, amount_abs in links:
        due = by_key.get(key)
        split = None if due is None else split_payment(due, amount_abs)
        if due is None or split is None:
            conflicts.append(key)
        else:
            out[key] = (due, split)
    return out, conflicts


__all__ = [
    "LOAN_EVENT_LINK_MAX",
    "LOAN_EVENT_MANUAL_DAYS",
    "LOAN_LINK_APPLY_MAX",
    "LOAN_LINK_MAX_DAYS",
    "LOAN_LINK_MAX_SPAN_DAYS",
    "LOAN_LINK_SCAN_MAX",
    "LOAN_LINK_TOL",
    "AmbiguousDue",
    "AmbiguousEvent",
    "EventLinkOption",
    "EventLinkResult",
    "LoanDue",
    "LoanLinkProposal",
    "LoanLinkResult",
    "LoanSplit",
    "amount_missing",
    "check_link_range",
    "eligible_by_hand",
    "eligible_movement",
    "event_windows",
    "find_cost_links",
    "find_disbursement_links",
    "find_loan_links",
    "find_prepayment_links",
    "loan_disbursements",
    "loan_dues",
    "loan_link_relation",
    "resplit_links",
    "scan_window",
    "split_event",
    "split_payment",
]
