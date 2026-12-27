"""Links between loan installments and charges (SPEC 5.13.7, 8.4 quater): pure matching with mutual
uniqueness and a fixed pair budget (like 5.8.4), and the split of a linked charge into principal,
interest and fee.

Nothing is linked here: the services propose and the user accepts. The caller passes in
`linked_movements` every movement that is not eligible for reasons this module cannot see: an
`applied` row of `movement_match`, an `applied` `planned_link` or `loan_payment_link`, or a manual
category of kind `income`.

Import `app.core.calc.loan_links`.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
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

DueKind = Literal["installment", "prepayment"]
DueKey = tuple[int, str, int]  # (loan_id, kind, seq)


@dataclass(frozen=True)
class LoanDue:
    loan_id: int
    kind: DueKind
    seq: int  # installment k, or the id of the event of a prepayment
    due: date
    expected: Money  # p_k, or X + F
    principal: Money  # C_k, or X
    fee: Money  # 0, or F
    account_id: int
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


def check_link_range(start: date, end: date) -> None:
    """[start, end] has at most 731 days counting both ends (`E_LOAN_LINK_RANGE`)."""
    if end < start or (end - start).days + 1 > LOAN_LINK_MAX_SPAN_DAYS:
        raise LoanError("E_LOAN_LINK_RANGE")


def scan_window(start: date, end: date) -> tuple[date, date]:
    """Dates of the movements to read for the dues of [start, end] (SPEC 5.13.7)."""
    margin = timedelta(days=2 * LOAN_LINK_MAX_DAYS)
    return start - margin, end + margin


def loan_dues(schedule: Schedule, account_id: int, start: date, end: date) -> list[LoanDue]:
    """Linkable dues of a loan with a charge account, with a date in [start, end]: each
    installment k (p_k, C_k) and each prepayment (X + F, X, F), by date."""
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
                    terms.id, "prepayment", e.event_id, e.on, e.principal + e.fee, e.principal,
                    e.fee, account_id, terms.currency,
                )
            )  # fmt: skip
    out.sort(key=lambda d: (d.due, d.kind, d.seq))
    return out


def eligible_movement(row: MovementRow, account_id: int, currency: str) -> bool:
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
    installment, X + F for a prepayment)."""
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
    buckets: dict[tuple[int, str], list[MovementRow]] = defaultdict(list)
    for r in rows:
        if r.id not in linked_movements and r.type == MovementType.WITHDRAWAL:
            buckets[(r.account_id, r.currency)].append(r)
    dates: dict[tuple[int, str], list[date]] = {}
    for key, found in buckets.items():
        found.sort(key=lambda r: (r.trade_date, r.id))
        dates[key] = [r.trade_date for r in found]
    window = timedelta(days=LOAN_LINK_MAX_DAYS)
    evaluated = 0
    candidates: dict[DueKey, tuple[LoanDue, list[tuple[int, Decimal, int, bool]]]] = {}
    unique = {d.key: d for d in dues}
    for due in sorted(unique.values(), key=lambda d: (d.due, d.loan_id, d.kind, d.seq)):
        if due.key in linked_dues:
            continue
        key = (due.account_id, due.currency)
        on = dates.get(key, [])
        low = bisect_left(on, due.due - window)
        high = bisect_right(on, due.due + window)
        evaluated += high - low
        if evaluated > pair_budget:
            return LoanLinkResult((), (), True)
        for row in buckets.get(key, [])[low:high]:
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
    "LOAN_LINK_APPLY_MAX",
    "LOAN_LINK_MAX_DAYS",
    "LOAN_LINK_MAX_SPAN_DAYS",
    "LOAN_LINK_SCAN_MAX",
    "LOAN_LINK_TOL",
    "AmbiguousDue",
    "LoanDue",
    "LoanLinkProposal",
    "LoanLinkResult",
    "LoanSplit",
    "check_link_range",
    "eligible_movement",
    "find_loan_links",
    "loan_dues",
    "loan_link_relation",
    "resplit_links",
    "scan_window",
    "split_payment",
]
