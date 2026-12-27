"""Loan payments and the charges of the account: propose, apply, dismiss, undo (SPEC 5.13.7), and
the same for the events of a loan: early repayments and disbursements (SPEC 16.3.11, 16.3.12).

Nothing is linked without being accepted, and a link never changes its movement. The window of
a request for payments is at most 731 days and the pure matchers have a fixed budget of rows and
pairs, so the cost is bounded whatever the books hold. Events are looked for around their dates,
however old they are, and may have several movements: they are linked, replaced and undone together.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.cashflow import add_months
from app.core.calc.loan_links import (
    LOAN_EVENT_LINK_MAX,
    LOAN_EVENT_MANUAL_DAYS,
    LOAN_LINK_APPLY_MAX,
    LOAN_LINK_SCAN_MAX,
    PAYMENT_DIFFERS,
    AmbiguousEvent,
    DueKey,
    EventLinkOption,
    LoanDue,
    LoanLinkResult,
    LoanSplit,
    amount_missing,
    check_link_range,
    eligible_by_hand,
    event_windows,
    find_disbursement_links,
    find_loan_links,
    find_prepayment_links,
    loan_disbursements,
    loan_dues,
    loan_link_relation,
    scan_window,
    split_event,
    split_payment,
)
from app.core.calc.loans import Schedule
from app.core.calc.model import MovementRow
from app.core.roles import require_admin, require_viewer
from app.core.textnorm import search_fold
from app.core.types import Actor, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.wealth.common import loan_schedules, movement_rows
from app.wealth.errors import WealthError
from app.wealth.loans import is_cancellation, payment_differs, schedule_dues
from app.wealth.splits import withheld_amounts

PAGE_SIZE: Final = 50
CHOICES_MAX: Final = 1000  # movements offered to choose by hand, the nearest ones
_WINDOWS_PER_QUERY: Final = 200  # SQLite limits the depth of a condition
SECTIONS: Final = ("proposals", "ambiguous", "applied", "dismissed")
LinkKey = tuple[int, str, int, int]  # (loan_id, kind, seq, movement_id)


def excluded_movements(
    session: Session, ids: Sequence[int], *, manual_income: bool = True, planned: bool = True
) -> set[int]:
    """Movements of `ids` that cannot take a loan link: in an applied match or planned link,
    already linked to a loan or to one of its expenses, part of a deposit, in an advance to
    justify, or with a manual income category (which does not exclude the entry of a disbursement:
    `manual_income`). What pays an expense may be a planned item too (`planned`)."""
    wanted = set(ids)
    out: set[int] = set()
    chunks = [list(ids[i : i + 500]) for i in range(0, len(ids), 500)]
    for chunk in chunks:
        for first_id, second_id in session.execute(
            select(m.MovementMatch.first_id, m.MovementMatch.second_id).where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                or_(m.MovementMatch.first_id.in_(chunk), m.MovementMatch.second_id.in_(chunk)),
            )
        ):
            out.update(x for x in (first_id, second_id) if x in wanted)
        if planned:
            out.update(
                session.scalars(
                    select(m.PlannedLink.movement_id).where(
                        m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
                        m.PlannedLink.movement_id.in_(chunk),
                    )
                )
            )
        out.update(
            session.scalars(
                select(m.LoanCostMovement.movement_id).where(
                    m.LoanCostMovement.movement_id.in_(chunk)
                )
            )
        )
        out.update(
            session.scalars(
                select(m.LoanPaymentLink.movement_id).where(
                    m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                    m.LoanPaymentLink.movement_id.in_(chunk),
                )
            )
        )
        out.update(  # the movements of a deposit (0.1.0.dev13)
            session.scalars(
                select(m.Deposit.open_movement_id).where(m.Deposit.open_movement_id.in_(chunk))
            )
        )
        out.update(
            session.scalars(
                select(m.Deposit.close_movement_id).where(m.Deposit.close_movement_id.in_(chunk))
            )
        )
        out.update(
            session.scalars(
                select(m.AdvanceItem.movement_id).where(m.AdvanceItem.movement_id.in_(chunk))
            )
        )
        if not manual_income:
            continue
        income = select(m.Category.id).where(m.Category.kind == m.CategoryKindEnum.INCOME)
        out.update(
            session.scalars(
                select(m.Movement.id).where(
                    m.Movement.id.in_(chunk),
                    m.Movement.category_source == m.CategorySource.MANUAL,
                    m.Movement.category_id.in_(income),
                )
            )
        )
    return out


@dataclass
class _Window:
    loans: dict[int, m.Loan]
    schedules: dict[int, Schedule]
    result: LoanLinkResult
    prepayments: list[LoanDue]  # of the window, not linked yet


@dataclass(frozen=True)
class _Events:
    """What was found for the events of some loans."""

    proposals: Mapping[DueKey, EventLinkOption] = field(default_factory=dict)
    ambiguous: Mapping[DueKey, AmbiguousEvent] = field(default_factory=dict)
    truncated: bool = False


class LoanLinksService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ reads

    def _loans(self, session: Session, loan_id: int | None) -> list[m.Loan]:
        query = select(m.Loan).where(m.Loan.charge_account_id.is_not(None)).order_by(m.Loan.id)
        if loan_id is None:
            query = query.where(m.Loan.archived_at.is_(None))
        else:
            if session.get(m.Loan, loan_id) is None:
                raise WealthError("E_LOAN_NOT_FOUND")
            query = query.where(m.Loan.id == loan_id)
        return list(session.scalars(query))

    def _find(self, session: Session, start: date, end: date, loan_id: int | None) -> _Window:
        loans = self._loans(session, loan_id)
        schedules = loan_schedules(session, self._today(), loans)
        dues: list[LoanDue] = []
        for loan in loans:
            assert loan.charge_account_id is not None  # noqa: S101 - filtered  # nosec B101
            dues += loan_dues(schedules[loan.id], loan.charge_account_id, start, end)
        low, high = scan_window(start, end)
        accounts = {d.account_id for d in dues}
        rows = movement_rows(
            session,
            m.Movement.account_id.in_(accounts),
            m.Movement.type == "withdrawal",
            m.Movement.instrument_id.is_(None),
            m.Movement.trade_date >= low,
            m.Movement.trade_date <= high,
            limit=LOAN_LINK_SCAN_MAX + 1,
        )
        dismissed: set[tuple[tuple[int, str, int], int]] = set()
        linked: set[tuple[int, str, int]] = set()
        ids = [x.id for x in loans]
        installment_ids: dict[int, int] = {}  # movement of an applied installment -> loan
        for link in session.scalars(
            select(m.LoanPaymentLink).where(m.LoanPaymentLink.loan_id.in_(ids))
        ):
            key = (link.loan_id, link.kind.value, link.seq)
            if link.status is m.LoanLinkStatus.APPLIED:
                linked.add(key)
                if link.kind is m.LoanDueKind.INSTALLMENT:
                    installment_ids[link.movement_id] = link.loan_id
            else:
                dismissed.add((key, link.movement_id))
        known, concepts = (
            _concepts(session, installment_ids, [r.id for r in rows])
            if len(rows) <= LOAN_LINK_SCAN_MAX
            else ({}, {})
        )
        taken = (
            set()
            if len(rows) > LOAN_LINK_SCAN_MAX
            else excluded_movements(session, [r.id for r in rows])
        )
        found = find_loan_links(
            dues, rows, dismissed=dismissed, linked_dues=linked, linked_movements=taken,
            known_concepts=known, concepts=concepts,
        )  # fmt: skip
        # the prepayments take part, so that a charge that may be theirs is not proposed for an
        # installment, but they are linked in the events of the loan
        result = LoanLinkResult(
            [p for p in found.proposals if p.due.kind == "installment"],
            [a for a in found.ambiguous if a.due.kind == "installment"],
            found.truncated,
        )
        pending = [
            d
            for d in dues
            if d.kind == "prepayment" and d.key not in linked and d.due <= self._today()
        ]
        return _Window({x.id: x for x in loans}, schedules, result, pending)

    def links(
        self,
        actor: Actor,
        start: date,
        end: date,
        section: str,
        page: int,
        *,
        loan_id: int | None = None,
    ) -> dict[str, Any]:
        require_viewer(actor)
        check_link_range(start, end)
        if section not in SECTIONS:
            raise WealthError("E_VALIDATION", field="section")
        first = (max(page, 1) - 1) * PAGE_SIZE
        with self._factory() as session:
            found = self._find(session, start, end, loan_id)
            stored = {
                status: self._stored(session, status, start, end, loan_id)
                for status in (m.LoanLinkStatus.APPLIED, m.LoanLinkStatus.DISMISSED)
            }
            counts = {
                "proposals": len(found.result.proposals),
                "ambiguous": len(found.result.ambiguous),
                "applied": len(stored[m.LoanLinkStatus.APPLIED]),
                "dismissed": len(stored[m.LoanLinkStatus.DISMISSED]),
            }
            rows: list[dict[str, Any]]
            if section == "proposals":
                proposals = found.result.proposals[first : first + PAGE_SIZE]
                movements = movements_by_id(session, [p.movement_id for p in proposals])
                rows = []
                for p in proposals:
                    movement = movements[p.movement_id]
                    split = split_payment(p.due, abs(movement.amount))
                    rows.append(
                        {
                            **_due_row(found.loans[p.due.loan_id], p.due),
                            "movement_id": p.movement_id,
                            "movement": movement_view(movement),
                            "days": p.days,
                            "differs": p.differs,
                            "difference": money(abs(movement.amount) - p.due.expected)
                            if p.differs
                            else None,
                            "split": _split_view(split),
                        }
                    )
            elif section == "ambiguous":
                ambiguous = found.result.ambiguous[first : first + PAGE_SIZE]
                movements = movements_by_id(
                    session, [c.movement_id for a in ambiguous for c in a.candidates]
                )
                rows = [
                    {
                        **_due_row(found.loans[a.due.loan_id], a.due),
                        "candidates": [
                            {
                                "movement_id": c.movement_id,
                                "movement": movement_view(movements[c.movement_id]),
                                "differs": c.differs,
                                "split": _split_view(
                                    split_payment(c.due, abs(movements[c.movement_id].amount))
                                ),
                            }
                            for c in a.candidates
                        ],
                    }
                    for a in ambiguous
                ]
            else:
                status = (
                    m.LoanLinkStatus.APPLIED if section == "applied" else m.LoanLinkStatus.DISMISSED
                )
                rows = self._stored_rows(session, stored[status][first : first + PAGE_SIZE])
            elsewhere = {
                x: sum(1 for d in found.prepayments if d.loan_id == x)
                for x in sorted({d.loan_id for d in found.prepayments})
            }
            events = [
                {"loan_id": x, "loan_name": found.loans[x].name, "count": n}
                for x, n in elsewhere.items()
            ]
        return {
            "from": start,
            "to": end,
            "section": section,
            "loan": loan_id,
            "counts": counts,
            "rows": rows,
            "page": max(page, 1),
            "page_size": PAGE_SIZE,
            "total": counts[section],
            "warnings": ["W_LOAN_LINK_TRUNCATED"] if found.result.truncated else [],
            # the early repayments of these dates, that are linked in the events of their loan
            **({"in_events": events} if events else {}),
        }

    @staticmethod
    def _stored(
        session: Session,
        status: m.LoanLinkStatus,
        start: date,
        end: date,
        loan_id: int | None,
    ) -> list[m.LoanPaymentLink]:
        query = select(m.LoanPaymentLink).where(
            m.LoanPaymentLink.status == status,
            m.LoanPaymentLink.kind == m.LoanDueKind.INSTALLMENT,
            m.LoanPaymentLink.due_on >= start,
            m.LoanPaymentLink.due_on <= end,
        )
        if loan_id is not None:
            query = query.where(m.LoanPaymentLink.loan_id == loan_id)
        return list(session.scalars(query.order_by(m.LoanPaymentLink.due_on, m.LoanPaymentLink.id)))

    def _dues(
        self, session: Session, loans: Iterable[m.Loan]
    ) -> dict[int, dict[tuple[str, int], LoanDue]]:
        """The installments of each loan that is charged to an account."""
        charged = [x for x in loans if x.charge_account_id is not None]
        schedules = loan_schedules(session, self._today(), charged)
        return {
            x.id: {
                key: due
                for key, due in schedule_dues(schedules[x.id], x.charge_account_id).items()
                if due.kind == "installment"
            }
            for x in charged
        }

    def _stored_rows(
        self, session: Session, links: Sequence[m.LoanPaymentLink]
    ) -> list[dict[str, Any]]:
        loans = {
            x.id: x
            for x in session.scalars(
                select(m.Loan).where(m.Loan.id.in_({k.loan_id for k in links}))
            )
        }
        dues = self._dues(session, loans.values())
        movements = movements_by_id(session, [k.movement_id for k in links])
        rows = []
        for link in links:
            loan = loans[link.loan_id]
            movement = movements[link.movement_id]
            due = dues.get(loan.id, {}).get((link.kind.value, link.seq))
            rows.append(
                {
                    "id": link.id,
                    "loan_id": loan.id,
                    "loan_name": loan.name,
                    "kind": link.kind.value,
                    "seq": link.seq,
                    "due": link.due_on,
                    "expected": None if due is None else money(due.expected),
                    "principal": None if due is None else money(due.principal),
                    "currency": loan.currency,
                    "movement_id": link.movement_id,
                    "movement": movement_view(movement),
                    "differs": link.status is m.LoanLinkStatus.APPLIED
                    and due is not None
                    and payment_differs(due, abs(movement.amount)),
                    "split": None
                    if link.principal is None
                    else {
                        "principal": money(link.principal),
                        "interest": money(link.interest),
                        "fee": money(link.fee),
                    },
                }
            )
        return rows

    def pending_for_batch(self, actor: Actor, batch_id: int) -> dict[str, Any] | None:
        """`{count, from, to}` of the proposals in the dates of a committed batch of a charge
        account, for the notice after an import; None if there is nothing to say."""
        require_viewer(actor)
        with self._factory() as session:
            batch = session.get(m.ImportBatch, batch_id)
            if batch is None:
                return None
            accounts = set(
                session.scalars(
                    select(m.Loan.charge_account_id).where(
                        m.Loan.charge_account_id.is_not(None), m.Loan.archived_at.is_(None)
                    )
                )
            )
            if not accounts:
                return None
            dates = (
                session.execute(
                    select(m.Movement.trade_date)
                    .where(
                        m.Movement.import_batch_id == batch_id,
                        m.Movement.account_id.in_(accounts),
                    )
                    .order_by(m.Movement.trade_date)
                )
                .scalars()
                .all()
            )
            if not dates:
                return None
            end = dates[-1]
            start = max(dates[0], end - timedelta(days=730))
            found = self._find(session, start, end, None)
        count = len(found.result.proposals)
        return None if count == 0 else {"count": count, "from": start, "to": end}

    def recent_unlinked(self, session: Session, today: date) -> list[LoanDue]:
        """Installments and prepayments of the last 60 days, of loans with a charge account,
        without a link."""
        since = today - timedelta(days=60)
        loans = self._loans(session, None)
        schedules = loan_schedules(session, today, loans)
        linked = {
            (loan_id, kind.value, seq)
            for loan_id, kind, seq in session.execute(
                select(
                    m.LoanPaymentLink.loan_id, m.LoanPaymentLink.kind, m.LoanPaymentLink.seq
                ).where(m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED)
            )
        }
        return [
            due
            for loan in loans
            if loan.charge_account_id is not None
            for due in loan_dues(schedules[loan.id], loan.charge_account_id, since, today)
            if due.key not in linked
        ]

    # ------------------------------------------------------------------ writes

    def apply(self, keys: Sequence[LinkKey], actor: Actor) -> int:
        require_admin(actor)
        if not 1 <= len(keys) <= LOAN_LINK_APPLY_MAX:
            raise WealthError("E_VALIDATION", field="links")
        with acting_as(actor), self._factory.begin() as session:
            self._apply(session, keys, actor)
        return len(keys)

    def apply_all(self, actor: Actor, start: date, end: date, *, loan_id: int | None = None) -> int:
        """Every unambiguous proposal of the window (at most 500 per request)."""
        require_admin(actor)
        check_link_range(start, end)
        with acting_as(actor), self._factory.begin() as session:
            found = self._find(session, start, end, loan_id)
            keys = [
                (p.due.loan_id, p.due.kind, p.due.seq, p.movement_id)
                for p in found.result.proposals[:LOAN_LINK_APPLY_MAX]
            ]
            if keys:
                self._apply(session, keys, actor)
        return len(keys)

    def _apply(self, session: Session, keys: Sequence[LinkKey], actor: Actor) -> None:
        loans = {
            x.id: x
            for x in session.scalars(select(m.Loan).where(m.Loan.id.in_({k[0] for k in keys})))
        }
        dues = self._dues(session, loans.values())
        movement_ids = [k[3] for k in keys]
        movements = {r.id: r for r in movement_rows(session, m.Movement.id.in_(movement_ids))}
        taken = excluded_movements(session, movement_ids)
        applied = {
            (loan_id, kind.value, seq)
            for loan_id, kind, seq in session.execute(
                select(
                    m.LoanPaymentLink.loan_id, m.LoanPaymentLink.kind, m.LoanPaymentLink.seq
                ).where(
                    m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                    m.LoanPaymentLink.loan_id.in_(loans),
                )
            )
        }
        for loan_id, kind, seq, movement_id in keys:
            due = dues.get(loan_id, {}).get((kind, seq))
            row = movements.get(movement_id)
            if due is None or row is None or (loan_id, kind, seq) in applied:
                raise WealthError("E_LOAN_LINK_STALE")
            split = None
            if movement_id not in taken and loan_link_relation(due, row) is not None:
                split = split_payment(due, abs(row.amount))
            if split is None:
                raise WealthError("E_LOAN_LINK_NOT_ELIGIBLE")
            taken.add(movement_id)
            applied.add((loan_id, kind, seq))
            self._store(session, due, movement_id, split, None, actor)

    def _store(
        self,
        session: Session,
        due: LoanDue,
        movement_id: int,
        split: LoanSplit,
        current: m.LoanPaymentLink | None,
        actor: Actor,
    ) -> None:
        """The applied link of a movement, with its split: `current` if it is linked already."""
        link = current or session.scalar(
            self._dismissed(due.loan_id, due.kind, due.seq, movement_id)
        )
        if link is None:
            link = m.LoanPaymentLink(
                loan_id=due.loan_id,
                kind=m.LoanDueKind(due.kind),
                seq=due.seq,
                movement_id=movement_id,
                created_by=f"{actor.kind}:{actor.id or ''}",
            )
            session.add(link)
        link.due_on, link.status = due.due, m.LoanLinkStatus.APPLIED
        link.principal, link.interest, link.fee = split.principal, split.interest, split.fee
        session.flush()
        if current is None:
            self._audit(session, AuditAction.LOAN_LINK_APPLY, link, actor)

    @staticmethod
    def _dismissed(loan_id: int, kind: str, seq: int, movement_id: int) -> Any:
        return select(m.LoanPaymentLink).where(
            m.LoanPaymentLink.loan_id == loan_id,
            m.LoanPaymentLink.kind == m.LoanDueKind(kind),
            m.LoanPaymentLink.seq == seq,
            m.LoanPaymentLink.movement_id == movement_id,
            m.LoanPaymentLink.status == m.LoanLinkStatus.DISMISSED,
        )

    @staticmethod
    def _audit(
        session: Session, action: AuditAction, link: m.LoanPaymentLink, actor: Actor
    ) -> None:
        write_audit(
            session.connection(),
            action,
            object_type="loan",
            object_id=link.loan_id,
            detail={
                "link": link.id,
                "kind": link.kind.value,
                "seq": link.seq,
                "movement": link.movement_id,
            },
            actor=actor,
        )

    def dismiss(self, key: LinkKey, actor: Actor) -> None:
        require_admin(actor)
        loan_id, kind, seq, movement_id = key
        with acting_as(actor), self._factory.begin() as session:
            loan = session.get(m.Loan, loan_id)
            due = None if loan is None else self._dues(session, [loan]).get(loan_id, {})
            found = (due or {}).get((kind, seq))
            if found is None or session.get(m.Movement, movement_id) is None:
                raise WealthError("E_LOAN_LINK_STALE")
            self._dismiss(session, found, movement_id, actor)

    def _dismiss(self, session: Session, due: LoanDue, movement_id: int, actor: Actor) -> None:
        if session.scalar(self._dismissed(due.loan_id, due.kind, due.seq, movement_id)):
            return
        link = m.LoanPaymentLink(
            loan_id=due.loan_id,
            kind=m.LoanDueKind(due.kind),
            seq=due.seq,
            due_on=due.due,
            movement_id=movement_id,
            status=m.LoanLinkStatus.DISMISSED,
            created_by=f"{actor.kind}:{actor.id or ''}",
        )
        session.add(link)
        session.flush()
        self._audit(session, AuditAction.LOAN_LINK_DISMISS, link, actor)

    def undo(self, link_id: int, actor: Actor) -> None:
        """Undo a link; if it is of an event, all those of the event."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            link = session.get(m.LoanPaymentLink, link_id)
            if link is None or link.status is not m.LoanLinkStatus.APPLIED:
                raise WealthError("E_LOAN_LINK_NOT_FOUND")
            for each in self._applied(session, link.loan_id, link.kind.value, link.seq):
                self._release(session, each, actor)

    @staticmethod
    def _applied(
        session: Session, loan_id: int, kind: str, seq: int
    ) -> Sequence[m.LoanPaymentLink]:
        return session.scalars(
            select(m.LoanPaymentLink)
            .where(
                m.LoanPaymentLink.loan_id == loan_id,
                m.LoanPaymentLink.kind == m.LoanDueKind(kind),
                m.LoanPaymentLink.seq == seq,
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
            )
            .order_by(m.LoanPaymentLink.id)
        ).all()

    def _release(self, session: Session, link: m.LoanPaymentLink, actor: Actor) -> None:
        """The pair stays dismissed, so that it is not proposed again."""
        self._audit(session, AuditAction.LOAN_LINK_UNDO, link, actor)
        old = session.scalar(
            self._dismissed(link.loan_id, link.kind.value, link.seq, link.movement_id)
        )
        if old is not None:
            session.delete(link)
            return
        link.status = m.LoanLinkStatus.DISMISSED
        link.principal = link.interest = link.fee = None

    def restore(self, link_id: int, actor: Actor) -> None:
        """Forget a dismissal, so that the pair can be proposed again."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            link = session.get(m.LoanPaymentLink, link_id)
            if link is None or link.status is not m.LoanLinkStatus.DISMISSED:
                raise WealthError("E_LOAN_LINK_NOT_FOUND")
            self._audit(session, AuditAction.LOAN_LINK_RESTORE, link, actor)
            session.delete(link)

    # ------------------------------------------------------------------ events: reads

    def _search(self, session: Session, targets: Collection[int]) -> _Events:
        """Proposals and doubts for the events of the loans `targets`. The dues of every loan take
        part: a movement that may be of another one is not proposed."""
        loans = list(session.scalars(select(m.Loan).order_by(m.Loan.id)))
        schedules = loan_schedules(session, self._today(), loans)
        linked: set[DueKey] = set()
        dismissed: set[tuple[DueKey, int]] = set()
        for loan_id, kind, seq, movement_id, status in session.execute(
            select(
                m.LoanPaymentLink.loan_id,
                m.LoanPaymentLink.kind,
                m.LoanPaymentLink.seq,
                m.LoanPaymentLink.movement_id,
                m.LoanPaymentLink.status,
            )
        ):
            if status is m.LoanLinkStatus.APPLIED:
                linked.add((loan_id, kind.value, seq))
            else:
                dismissed.add(((loan_id, kind.value, seq), movement_id))
        withheld = withheld_amounts(session, [x.id for x in loans])
        entries = [
            d
            for x in loans
            for d in loan_disbursements(schedules[x.id], x.charge_account_id, withheld.get(x.id))
        ]
        wanted = [
            d
            for x in loans
            if x.id in targets
            for d in schedule_dues(schedules[x.id], x.charge_account_id).values()
            if d.kind != "installment" and d.key not in linked and d.account_id is not None
        ]
        if not wanted:
            return _Events()
        windows = event_windows(wanted)
        rows = rows_near(session, wanted, [MovementType.WITHDRAWAL, MovementType.CONTRIBUTION])
        if rows is None:
            return _Events(truncated=True)
        charges = [r for r in rows if r.type == MovementType.WITHDRAWAL]
        deposits = [r for r in rows if r.type == MovementType.CONTRIBUTION]
        dues = [
            d
            for x in loans
            for d in loan_dues(schedules[x.id], x.charge_account_id, windows[0][0], windows[-1][1])
        ]
        paid = find_prepayment_links(
            dues, charges, dismissed=dismissed, linked_dues=linked,
            linked_movements=excluded_movements(session, [r.id for r in charges]),
        )  # fmt: skip
        received = find_disbursement_links(
            [(d, d.expected) for d in entries], deposits, dismissed=dismissed, linked_dues=linked,
            linked_movements=excluded_movements(
                session, [r.id for r in deposits], manual_income=False
            ),
            opening_fees=_opening_fees(session),
        )  # fmt: skip
        keys = {d.key for d in wanted}
        return _Events(
            {p.due.key: p for p in (*paid.proposals, *received.proposals) if p.due.key in keys},
            {a.due.key: a for a in (*paid.ambiguous, *received.ambiguous) if a.due.key in keys},
            paid.truncated or received.truncated,
        )

    def _loan_events(
        self, session: Session, loan_id: int
    ) -> tuple[m.Loan, list[dict[str, Any]], dict[tuple[str, int], LoanDue]]:
        """The loan, its events by date with the initial disbursement, and what can be linked."""
        loan = session.get(m.Loan, loan_id)
        if loan is None:
            raise WealthError("E_LOAN_NOT_FOUND")
        schedule = loan_schedules(session, self._today(), [loan])[loan_id]
        withheld = withheld_amounts(session, [loan_id]).get(loan_id)
        dues = schedule_dues(schedule, loan.charge_account_id, withheld)
        applied = {(e.kind, e.event_id): e for e in schedule.events}
        stored = session.scalars(
            select(m.LoanEvent)
            .where(m.LoanEvent.loan_id == loan_id)
            .order_by(m.LoanEvent.on_date, m.LoanEvent.id)
        )
        rows: list[dict[str, Any]] = []
        initial = dues.get(("disbursement", 0))
        if initial is not None:
            rows.append(
                {
                    "seq": 0, "kind": "disbursement", "on_date": initial.due, "cancels": False,
                    "amount": money(initial.principal), "fee": None, "mode": None,
                    "periods": None, "interest": None, "principal": None, "expected": None,
                }
            )  # fmt: skip
        for e in stored:
            view = applied[e.kind.value, e.id]
            prepaid = e.kind is m.LoanEventKind.PREPAYMENT
            rows.append(
                {
                    "seq": e.id, "kind": e.kind.value, "on_date": e.on_date,
                    "cancels": is_cancellation(view), "amount": money(e.amount),
                    "fee": money(e.fee), "mode": None if e.mode is None else e.mode.value,
                    "periods": e.periods,
                    "interest": money(view.interest) if prepaid else None,
                    "principal": money(view.principal) if prepaid else None,
                    "expected": money(view.charge) if prepaid else None,
                }
            )  # fmt: skip
        return loan, rows, dues

    def events(self, actor: Actor, loan_id: int) -> dict[str, Any]:
        """The events of a loan with their movements, or what is proposed for them."""
        require_viewer(actor)
        with self._factory() as session:
            loan, rows, dues = self._loan_events(session, loan_id)
            found = self._search(session, {loan_id})
            links: dict[tuple[str, int], list[m.LoanPaymentLink]] = {}
            for link in session.scalars(
                select(m.LoanPaymentLink)
                .where(
                    m.LoanPaymentLink.loan_id == loan_id,
                    m.LoanPaymentLink.kind != m.LoanDueKind.INSTALLMENT,
                    m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                )
                .order_by(m.LoanPaymentLink.id)
            ):
                links.setdefault((link.kind.value, link.seq), []).append(link)
            shown = [x.movement_id for each in links.values() for x in each]
            shown += [i for p in found.proposals.values() for i in p.movement_ids]
            movements = movements_by_id(session, shown)
            for row in rows:
                due = dues.get((row["kind"], row["seq"]))
                row.update(state=None, movements=[], missing=None, difference=None)
                if due is None:
                    continue
                if due.kind == "disbursement" and due.fee:
                    row["withheld"] = money(due.fee)
                linked = links.get((due.kind, due.seq), [])
                proposal = found.proposals.get(due.key)
                ids = [x.movement_id for x in linked]
                splits: Mapping[int, Any] = {x.movement_id: x for x in linked}
                row["state"] = "linked" if linked else "free"
                if proposal is not None:
                    row["state"], ids = "proposed", list(proposal.movement_ids)
                    if proposal.opening_fee is not None:
                        row["opening_fee"] = proposal.opening_fee
                        due = _without(
                            due, session.get_one(m.LoanCost, proposal.opening_fee).amount
                        )
                    splits = split_event(due, [_as_row(movements[i]) for i in ids]) or {}
                elif due.key in found.ambiguous:
                    row["state"] = "ambiguous"
                if not ids:
                    continue
                chosen = sorted((movements[i] for i in ids), key=lambda x: (x.trade_date, x.id))
                row["link_id"] = linked[0].id if linked else None
                row["movements"] = [
                    {**movement_view(x), "split": _split_view(splits.get(x.id))} for x in chosen
                ]
                rest = due.expected - sum((abs(x.amount) for x in chosen), Decimal(0))
                if due.kind == "prepayment":
                    if abs(rest) > PAYMENT_DIFFERS:
                        row["difference"] = money(-rest)
                elif rest > PAYMENT_DIFFERS:
                    row["missing"] = money(rest)
                elif due.fee and rest < -PAYMENT_DIFFERS:  # less was kept than what is written
                    row["counted"] = money(
                        sum((x.fee for x in splits.values() if x.fee), Decimal(0))
                    )
            proposed = [k for k in found.proposals if k[1] == "disbursement"]
            return {
                "loan_id": loan_id,
                "currency": loan.currency,
                "events": rows,
                "to_link": len(proposed),
                "warnings": ["W_LOAN_LINK_TRUNCATED"] if found.truncated else [],
            }

    def _event_due(self, session: Session, loan_id: int, seq: int) -> LoanDue:
        """What is linked in an event: its id, or 0 for the initial disbursement."""
        _loan, _rows, dues = self._loan_events(session, loan_id)
        for kind in ("prepayment", "disbursement"):
            if (kind, seq) in dues:
                return dues[kind, seq]
        raise WealthError("E_LOAN_LINK_STALE")

    def choices(self, actor: Actor, loan_id: int, seq: int) -> dict[str, Any]:
        """The movements that can be those of an event, to choose them by hand."""
        require_admin(actor)
        with self._factory() as session:
            loan, events, _dues = self._loan_events(session, loan_id)
            due = self._event_due(session, loan_id, seq)
            found = self._search(session, {loan_id})
            current = {x.movement_id for x in self._applied(session, loan_id, due.kind, seq)}
            margin = timedelta(days=LOAN_EVENT_MANUAL_DAYS)
            entry = due.kind == "disbursement"
            near = [
                r
                for r in movement_rows(
                    session,
                    m.Movement.type
                    == (MovementType.CONTRIBUTION if entry else MovementType.WITHDRAWAL),
                    m.Movement.currency == due.currency,
                    m.Movement.instrument_id.is_(None),
                    m.Movement.trade_date.between(due.due - margin, due.due + margin),
                )
                if eligible_by_hand(due, r)
            ]
            taken = excluded_movements(session, [r.id for r in near], manual_income=not entry)
            free = [r for r in near if r.id not in taken or r.id in current]
            free.sort(key=lambda r: (r.id not in current, abs((r.trade_date - due.due).days), r.id))
            doubt = found.ambiguous.get(due.key)
            proposal = found.proposals.get(due.key)
            options = list(doubt.options) if doubt else [proposal] if proposal else []
            shown = [r.id for r in free[:CHOICES_MAX]]
            movements = movements_by_id(
                session, [*shown, *(i for o in options for i in o.movement_ids)]
            )
            return {
                "loan_id": loan_id,
                "loan_name": loan.name,
                "currency": due.currency,
                "event": next(x for x in events if x["seq"] == seq and x["kind"] == due.kind),
                # what the movements must reach (a repayment) or not go over (a disbursement)
                "target": money(amount_missing(due, [])),
                "expected": money(max(due.expected, Decimal(0))),
                "withheld": money(due.fee) if entry and due.fee else None,
                "max": LOAN_EVENT_LINK_MAX,
                "options": [
                    {
                        **({} if o.opening_fee is None else {"opening_fee": o.opening_fee}),
                        "movement_ids": list(o.movement_ids),
                        "movements": [movement_view(movements[i]) for i in o.movement_ids],
                    }
                    for o in options
                ],
                "movements": [
                    {**movement_view(movements[i]), "chosen": i in current}
                    for i in sorted(shown, key=lambda i: (movements[i].trade_date, i))
                ],
                "truncated": len(free) > CHOICES_MAX,
            }

    def pending_events_for_batch(self, actor: Actor, batch_id: int) -> list[dict[str, Any]]:
        """The disbursements and early repayments proposed with movements of a committed batch, by
        loan, for the notice after an import."""
        require_viewer(actor)
        with self._factory() as session:
            loans = {x.id: x for x in self._loans(session, None)}
            brought = set(
                session.scalars(
                    select(m.Movement.id).where(
                        m.Movement.import_batch_id == batch_id,
                        m.Movement.account_id.in_({x.charge_account_id for x in loans.values()}),
                    )
                )
            )
            if not brought:
                return []
            found = self._search(session, loans)
            counts: dict[int, dict[str, int]] = {}
            for p in found.proposals.values():
                if brought.intersection(p.movement_ids):
                    count = counts.setdefault(p.due.loan_id, {"disbursements": 0, "prepayments": 0})
                    count[f"{p.due.kind}s"] += 1
            return [{"loan_id": x, "loan_name": loans[x].name, **counts[x]} for x in sorted(counts)]

    def kinds_of(self, session: Session, movement_ids: Sequence[int]) -> dict[int, str]:
        """What each linked movement is of its loan: `installment`, `disbursement`, `prepayment` or
        `cancellation`."""
        links = session.scalars(
            select(m.LoanPaymentLink).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                m.LoanPaymentLink.movement_id.in_(movement_ids),
            )
        ).all()
        repaid = {x.loan_id for x in links if x.kind is m.LoanDueKind.PREPAYMENT}
        rows = session.scalars(select(m.Loan).where(m.Loan.id.in_(repaid))).all() if repaid else ()
        cancelled = {
            e.event_id
            for schedule in loan_schedules(session, self._today(), rows).values()
            for e in schedule.events
            if is_cancellation(e)
        }
        return {
            x.movement_id: "cancellation"
            if x.kind is m.LoanDueKind.PREPAYMENT and x.seq in cancelled
            else x.kind.value
            for x in links
        }

    # ------------------------------------------------------------------ events: writes

    def link_event(
        self,
        actor: Actor,
        loan_id: int,
        seq: int,
        movement_ids: Sequence[int],
        *,
        opening_fee: int | None = None,
    ) -> None:
        """Link an event to these movements and no others, or change nothing. `opening_fee`: the id
        of that expense, when the entry came without it and it becomes a withheld one."""
        require_admin(actor)
        if not 1 <= len(movement_ids) <= LOAN_EVENT_LINK_MAX or len(set(movement_ids)) != len(
            movement_ids
        ):
            raise WealthError("E_VALIDATION", field="movement_ids")
        with acting_as(actor), self._factory.begin() as session:
            due = self._event_due(session, loan_id, seq)
            self._link_event(session, due, movement_ids, actor, opening_fee)

    def link_disbursements(self, actor: Actor, loan_id: int) -> int:
        """Every disbursement of the loan with a clear proposal; returns how many."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            if session.get(m.Loan, loan_id) is None:
                raise WealthError("E_LOAN_NOT_FOUND")
            found = [
                p
                for p in self._search(session, {loan_id}).proposals.values()
                if p.due.kind == "disbursement"
            ]
            for p in found:
                self._link_event(session, p.due, p.movement_ids, actor, p.opening_fee)
        return len(found)

    def _link_event(
        self,
        session: Session,
        due: LoanDue,
        movement_ids: Sequence[int],
        actor: Actor,
        opening_fee: int | None = None,
    ) -> None:
        rows = movement_rows(session, m.Movement.id.in_(movement_ids))
        if len(rows) != len(movement_ids):
            raise WealthError("E_LOAN_LINK_STALE")
        if opening_fee is not None:
            fees = _opening_fees(session).get(due.key, [])
            if due.seq != 0 or opening_fee not in {cost_id for cost_id, _amount in fees}:
                raise WealthError("E_LOAN_LINK_STALE")
            cost = session.get_one(m.LoanCost, opening_fee)
            due = _without(due, cost.amount)
            if abs(sum((r.amount for r in rows), Decimal(0)) - due.expected) > PAYMENT_DIFFERS:
                raise WealthError("E_LOAN_LINK_STALE")
            cost.paid = m.LoanCostPaid.WITHHELD
        current = {x.movement_id: x for x in self._applied(session, due.loan_id, due.kind, due.seq)}
        taken = excluded_movements(
            session,
            [i for i in movement_ids if i not in current],
            manual_income=due.kind == "prepayment",
        )
        if taken or not all(eligible_by_hand(due, r) for r in rows):
            raise WealthError("E_LOAN_LINK_NOT_ELIGIBLE")
        splits = split_event(due, rows)
        if splits is None:
            short = due.kind == "prepayment"
            raise WealthError("E_LOAN_LINK_SHORT" if short else "E_LOAN_LINK_OVER")
        for movement_id, link in current.items():
            if movement_id not in splits:
                self._release(session, link, actor)
        for movement_id, split in sorted(splits.items()):
            self._store(session, due, movement_id, split, current.get(movement_id), actor)

    def dismiss_event(
        self, actor: Actor, loan_id: int, seq: int, movement_ids: Sequence[int]
    ) -> None:
        """These movements are not those of the event: they are not proposed for it again."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            due = self._event_due(session, loan_id, seq)
            if len(movements_by_id(session, movement_ids)) != len(movement_ids):
                raise WealthError("E_LOAN_LINK_STALE")
            for movement_id in movement_ids:
                self._dismiss(session, due, movement_id, actor)


def rows_near(
    session: Session, dues: Collection[LoanDue], kinds: Collection[MovementType]
) -> list[MovementRow] | None:
    """The movements without instrument of those accounts around those dates (`event_windows`), or
    None if there are too many."""
    windows = event_windows(dues)
    rows: list[MovementRow] = []
    for i in range(0, len(windows), _WINDOWS_PER_QUERY):
        near = [
            m.Movement.trade_date.between(low, high)
            for low, high in windows[i : i + _WINDOWS_PER_QUERY]
        ]
        rows += movement_rows(
            session,
            m.Movement.account_id.in_({d.account_id for d in dues}),
            m.Movement.type.in_(kinds),
            m.Movement.instrument_id.is_(None),
            or_(*near),
            limit=LOAN_LINK_SCAN_MAX + 1 - len(rows),
        )
        if len(rows) > LOAN_LINK_SCAN_MAX:
            return None
    return rows


def _opening_fees(session: Session) -> dict[DueKey, list[tuple[int, Decimal]]]:
    """The opening fees written as charged apart that have no movement, by the initial
    disbursement they may have been taken out of."""
    out: dict[DueKey, list[tuple[int, Decimal]]] = {}
    for cost_id, loan_id, amount in session.execute(
        select(m.LoanCost.id, m.LoanCost.loan_id, m.LoanCost.amount)
        .where(
            m.LoanCost.kind == m.LoanCostKind.OPENING_FEE,
            m.LoanCost.paid == m.LoanCostPaid.CHARGED,
            m.LoanCost.id.not_in(select(m.LoanCostMovement.cost_id)),
        )
        .order_by(m.LoanCost.id)
    ):
        out.setdefault((loan_id, "disbursement", 0), []).append((cost_id, amount))
    return out


def _without(due: LoanDue, amount: Decimal) -> LoanDue:
    """A disbursement of which `amount` more was kept by the bank."""
    return replace(due, fee=due.fee + amount, expected=due.expected - amount)


def _concept(description: str | None, counterparty: str | None) -> str | None:
    text = search_fold(description) or search_fold(counterparty)
    return text or None


def _concepts(
    session: Session, installment_ids: dict[int, int], row_ids: Sequence[int]
) -> tuple[dict[int, set[str]], dict[int, str]]:
    """(loan -> concepts of its linked installments, movement -> concept) for the preference of
    the same concept (0.1.0.dev12). Read in chunks; nothing of it is logged."""
    texts: dict[int, str] = {}
    wanted = sorted(set(installment_ids) | set(row_ids))
    for i in range(0, len(wanted), 500):
        for mid, description, counterparty in session.execute(
            select(m.Movement.id, m.Movement.description, m.Movement.counterparty).where(
                m.Movement.id.in_(wanted[i : i + 500])
            )
        ):
            found = _concept(description, counterparty)
            if found is not None:
                texts[mid] = found
    known: dict[int, set[str]] = {}
    for mid, loan_id in installment_ids.items():
        if mid in texts:
            known.setdefault(loan_id, set()).add(texts[mid])
    return known, texts


def default_window(today: date) -> tuple[date, date]:
    """The last 12 months, the window of the screen without dates."""
    return add_months(today, -12), today


def movements_by_id(session: Session, ids: Sequence[int]) -> dict[int, m.Movement]:
    return {x.id: x for x in session.scalars(select(m.Movement).where(m.Movement.id.in_(set(ids))))}


def _as_row(x: m.Movement) -> MovementRow:
    return MovementRow(
        x.id, x.account_id, x.instrument_id, x.type, x.trade_date, x.seq, x.units, x.price,
        x.amount, x.currency, x.amount_base, x.fee, x.tax, x.cost_override, x.cash_account_id,
        x.transfer_peer_id, x.split_from, x.split_to,
    )  # fmt: skip


def movement_view(x: m.Movement) -> dict[str, Any]:
    return {
        "id": x.id,
        "date": x.trade_date,
        "account_id": x.account_id,
        "amount": money(x.amount),
        "currency": x.currency,
        "description": x.description,
        "counterparty": x.counterparty,
    }


def _due_row(loan: m.Loan, due: LoanDue) -> dict[str, Any]:
    return {
        "loan_id": due.loan_id,
        "loan_name": loan.name,
        "kind": due.kind,
        "seq": due.seq,
        "due": due.due,
        "expected": money(due.expected),
        "principal": money(due.principal),
        "currency": due.currency,
    }


def _split_view(split: Any) -> dict[str, Any] | None:
    if split is None:
        return None
    return {
        "principal": money(split.principal),
        "interest": money(split.interest),
        "fee": money(split.fee),
    }
