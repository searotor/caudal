"""Loan payments and the charges of the account: propose, apply, dismiss, undo (SPEC 5.13.7).

Nothing is linked without being accepted, and a link never changes its movement. The window of
a request is at most 731 days and the pure matcher has a fixed pair budget, so the cost is
bounded whatever the books hold.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Final

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.cashflow import add_months
from app.core.calc.loan_links import (
    LOAN_LINK_APPLY_MAX,
    LOAN_LINK_SCAN_MAX,
    LoanDue,
    LoanLinkResult,
    check_link_range,
    find_loan_links,
    loan_dues,
    loan_link_relation,
    scan_window,
    split_payment,
)
from app.core.calc.loans import Schedule
from app.core.calc.model import MovementRow
from app.core.roles import require_admin, require_viewer
from app.core.textnorm import search_fold
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.wealth.common import loan_schedules
from app.wealth.errors import WealthError
from app.wealth.loans import payment_differs, schedule_dues

PAGE_SIZE: Final = 50
SECTIONS: Final = ("proposals", "ambiguous", "applied", "dismissed")
LinkKey = tuple[int, str, int, int]  # (loan_id, kind, seq, movement_id)

_COLUMNS: Final = (
    m.Movement.id,
    m.Movement.account_id,
    m.Movement.instrument_id,
    m.Movement.type,
    m.Movement.trade_date,
    m.Movement.seq,
    m.Movement.units,
    m.Movement.price,
    m.Movement.amount,
    m.Movement.currency,
    m.Movement.amount_base,
    m.Movement.fee,
    m.Movement.tax,
    m.Movement.cost_override,
    m.Movement.cash_account_id,
    m.Movement.transfer_peer_id,
    m.Movement.split_from,
    m.Movement.split_to,
)


def excluded_movements(session: Session, ids: Sequence[int]) -> set[int]:
    """Movements of `ids` that cannot take a loan link: in an applied match or planned link,
    already linked to a payment, part of a deposit, in an advance to justify, or with a manual
    income category."""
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
        charges: Select[*tuple[Any, ...]] = (
            select(*_COLUMNS)
            .where(
                m.Movement.account_id.in_(accounts),
                m.Movement.type == "withdrawal",
                m.Movement.instrument_id.is_(None),
                m.Movement.trade_date >= low,
                m.Movement.trade_date <= high,
            )
            .limit(LOAN_LINK_SCAN_MAX + 1)
        )
        rows = [MovementRow(*r) for r in session.execute(charges)]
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
        result = find_loan_links(
            dues, rows, dismissed=dismissed, linked_dues=linked, linked_movements=taken,
            known_concepts=known, concepts=concepts,
        )  # fmt: skip
        return _Window({x.id: x for x in loans}, schedules, result)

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
                movements = _movements(session, [p.movement_id for p in proposals])
                rows = []
                for p in proposals:
                    movement = movements[p.movement_id]
                    split = split_payment(p.due, abs(movement.amount))
                    rows.append(
                        {
                            **_due_row(found.loans[p.due.loan_id], p.due),
                            "movement_id": p.movement_id,
                            "movement": _movement_view(movement),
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
                movements = _movements(
                    session, [c.movement_id for a in ambiguous for c in a.candidates]
                )
                rows = [
                    {
                        **_due_row(found.loans[a.due.loan_id], a.due),
                        "candidates": [
                            {
                                "movement_id": c.movement_id,
                                "movement": _movement_view(movements[c.movement_id]),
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
            x.id: schedule_dues(schedules[x.id], x.charge_account_id)
            for x in charged
            if x.charge_account_id is not None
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
        movements = _movements(session, [k.movement_id for k in links])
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
                    "movement": _movement_view(movement),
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

    def unlinked_recent(self, session: Session, today: date) -> int:
        """Installments of the last 60 days of loans with a charge account without a link."""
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
        return sum(
            1
            for loan in loans
            if loan.charge_account_id is not None
            for due in loan_dues(schedules[loan.id], loan.charge_account_id, since, today)
            if due.key not in linked
        )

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
        chosen: Select[*tuple[Any, ...]] = select(*_COLUMNS).where(m.Movement.id.in_(movement_ids))
        movements = {r.id: r for r in (MovementRow(*row) for row in session.execute(chosen))}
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
            link = session.scalar(self._dismissed(loan_id, kind, seq, movement_id))
            if link is None:
                link = m.LoanPaymentLink(
                    loan_id=loan_id,
                    kind=m.LoanDueKind(kind),
                    seq=seq,
                    movement_id=movement_id,
                    created_by=f"{actor.kind}:{actor.id or ''}",
                )
                session.add(link)
            link.due_on, link.status = due.due, m.LoanLinkStatus.APPLIED
            link.principal, link.interest, link.fee = split.principal, split.interest, split.fee
            session.flush()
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
            movement = session.get(m.Movement, movement_id)
            if loan is None or movement is None or loan.charge_account_id is None:
                raise WealthError("E_LOAN_LINK_STALE")
            schedule = loan_schedules(session, self._today(), [loan])[loan.id]
            due = schedule_dues(schedule, loan.charge_account_id).get((kind, seq))
            if due is None:
                raise WealthError("E_LOAN_LINK_STALE")
            if session.scalar(self._dismissed(loan_id, kind, seq, movement_id)) is not None:
                return
            link = m.LoanPaymentLink(
                loan_id=loan_id,
                kind=m.LoanDueKind(kind),
                seq=seq,
                due_on=due.due,
                movement_id=movement_id,
                status=m.LoanLinkStatus.DISMISSED,
                created_by=f"{actor.kind}:{actor.id or ''}",
            )
            session.add(link)
            session.flush()
            self._audit(session, AuditAction.LOAN_LINK_DISMISS, link, actor)

    def undo(self, link_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            link = session.get(m.LoanPaymentLink, link_id)
            if link is None or link.status is not m.LoanLinkStatus.APPLIED:
                raise WealthError("E_LOAN_LINK_NOT_FOUND")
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


def _movements(session: Session, ids: Sequence[int]) -> dict[int, m.Movement]:
    return {x.id: x for x in session.scalars(select(m.Movement).where(m.Movement.id.in_(set(ids))))}


def _movement_view(x: m.Movement) -> dict[str, Any]:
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
