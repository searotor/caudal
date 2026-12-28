"""Advances to justify (SPEC 16.3.10): the screens, what goes in each advance and how it ends.

The figures read the advances through ``app.advances.splits``. Balances never change here, so
nothing has to be invalidated besides what any write already does.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.advances.splits import advance_items
from app.core.calc.advances import AdvanceItemRow, absorb, pending
from app.core.calc.numeric import calc_context
from app.core.categorize import CATEGORIZABLE_TYPES
from app.core.roles import require_admin, require_viewer
from app.core.types import Actor, Money, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.db.repository import base_currency
from app.i18n import translations
from app.reports.export import ExportFormat, ReportTable, export_table, money_cell
from app.wealth.errors import WealthError

ZERO: Final = Decimal(0)
MAX_ITEMS: Final = 500  # movements of one request
CloseChoice = Literal["later", "assume"]
Reason = Literal[
    "transfer", "securities", "adjustment", "loan", "deposit", "planned", "currency", "taken"
]


def money(value: Money) -> str:
    """Two decimals, or more if the amount has them: what the user confirms is compared with it."""
    cell = money_cell(value)
    return "" if cell is None else format(cell, "f")


class AdvanceError(WealthError):
    """A refused request. ``detail``: why a movement does not fit, and its id."""

    def __init__(
        self, code: str, *, reason: Reason | None = None, movement_id: int | None = None
    ) -> None:
        super().__init__(code)
        self.reason = reason
        self.detail = {} if reason is None else {"reason": reason, "movement": movement_id}


@dataclass(frozen=True)
class _Book:
    """An advance with its movements. ``left`` is with all of them, also a later value date."""

    row: m.Advance
    items: list[AdvanceItemRow]
    left: Money

    @property
    def reopened(self) -> bool:
        """It was closed and a movement was deleted or corrected afterwards: it is open again
        until the user closes it, and says so."""
        return self.row.state is m.AdvanceState.CLOSED and self.left != 0

    @property
    def state(self) -> m.AdvanceState:
        return m.AdvanceState.OPEN if self.reopened else self.row.state


def _books(session: Session, *ids: int) -> list[_Book]:
    """The newest first."""
    query = select(m.Advance).order_by(m.Advance.id.desc())
    if ids:
        query = query.where(m.Advance.id.in_(ids))
    items: dict[int, list[AdvanceItemRow]] = {}
    for x in advance_items(session, *ids):
        items.setdefault(x.advance_id, []).append(x)
    return [
        _Book(row, items.get(row.id, []), pending(items.get(row.id, []), date.max))
        for row in session.scalars(query)
    ]


def _book(session: Session, advance_id: int) -> _Book:
    found = _books(session, advance_id)
    if not found:
        raise AdvanceError("E_ADVANCE_NOT_FOUND")
    return found[0]


def open_advances(session: Session) -> list[dict[str, Any]]:
    """The advances that take movements, for the choice of the movements list."""
    return [
        {"id": b.row.id, "name": b.row.name, "currency": b.row.currency}
        for b in _books(session)
        if b.state is not m.AdvanceState.CLOSED
    ]


def reopened(session: Session) -> int:
    """How many closed advances are no longer at zero."""
    if session.scalar(select(m.Advance.id).where(m.Advance.state == "closed").limit(1)) is None:
        return 0
    return sum(1 for b in _books(session) if b.reopened)


def movement_marks(session: Session, ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """movement id -> the advance it is in, for the lists."""
    rows = session.execute(
        select(m.AdvanceItem.movement_id, m.Advance.id, m.Advance.name)
        .join(m.Advance, m.Advance.id == m.AdvanceItem.advance_id)
        .where(m.AdvanceItem.movement_id.in_(ids))
    )
    return {movement: {"id": advance, "name": name} for movement, advance, name in rows}


def _figures(items: Sequence[AdvanceItemRow]) -> dict[str, Money]:
    """received − spent = pending, without the own part, which goes apart."""
    with calc_context():
        return {
            "received": sum((x.foreign for x in items if x.foreign > 0), ZERO),
            "spent": -sum((x.foreign for x in items if x.foreign < 0), ZERO),
            "own": sum((abs(x.own) for x in items), ZERO),
        }


def _header(b: _Book) -> dict[str, Any]:
    figures = _figures(b.items)
    return {
        "id": b.row.id,
        "name": b.row.name,
        "entity": b.row.entity,
        "currency": b.row.currency,
        "state": b.state.value,
        "reopened": b.reopened,
        "closed_on": None if b.reopened else b.row.closed_on,
        "count": len(b.items),
        "from": b.items[0].on if b.items else None,
        "to": b.items[-1].on if b.items else None,
        **{k: money(v) for k, v in figures.items()},
        "pending": money(b.left),
    }


def _refusal(session: Session, mv: m.Movement, currency: str) -> Reason | None:
    """Why a movement cannot go into an advance, or None."""
    if session.get(m.AdvanceItem, mv.id) is not None:
        return "taken"
    if mv.type in (MovementType.TRANSFER_IN, MovementType.TRANSFER_OUT):
        return "transfer"
    if mv.instrument_id is not None:
        return "securities"
    if mv.type not in CATEGORIZABLE_TYPES:
        return "adjustment"
    match = m.MovementMatch
    if session.scalar(
        select(match.id)
        .where(
            match.status == m.MatchStatus.APPLIED,
            or_(match.first_id == mv.id, match.second_id == mv.id),
        )
        .limit(1)
    ):
        return "transfer"
    if session.scalar(
        select(m.LoanPaymentLink.id)
        .where(
            m.LoanPaymentLink.movement_id == mv.id,
            m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        )
        .limit(1)
    ) or session.get(m.LoanCostMovement, mv.id):
        return "loan"
    if session.scalar(
        select(m.Deposit.id)
        .where(or_(m.Deposit.open_movement_id == mv.id, m.Deposit.close_movement_id == mv.id))
        .limit(1)
    ):
        return "deposit"
    if session.scalar(
        select(m.PlannedLink.id)
        .where(
            m.PlannedLink.movement_id == mv.id,
            m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
        )
        .limit(1)
    ):
        return "planned"
    return None if mv.currency == currency else "currency"


class AdvancesService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ reads

    def page(self, actor: Actor) -> dict[str, Any]:
        """The open ones first, then those waiting for a payment, then the closed ones."""
        require_viewer(actor)
        order = list(m.AdvanceState)
        with self._factory() as session:
            books = sorted(_books(session), key=lambda b: order.index(b.state))
            return {"advances": [_header(b) for b in books], "currency": base_currency(session)}

    def detail(self, actor: Actor, advance_id: int) -> dict[str, Any]:
        require_viewer(actor)
        with self._factory() as session:
            b = _book(session, advance_id)
            rows = self._movements(session, b)
            parts = {} if b.state is m.AdvanceState.CLOSED else absorb(b.items, b.left)
            shown = {x.movement_id: x for x in b.items}
            items = [
                {
                    "id": mv.id,
                    "date": mv.trade_date,
                    "value_date": mv.value_date,
                    "account_id": mv.account_id,
                    "description": mv.description,
                    "counterparty": mv.counterparty,
                    "category_id": mv.category_id,
                    "amount": money(x.amount),
                    "own": money(abs(x.own)),
                    "foreign": money(x.foreign),
                }
                for mv in rows
                for x in [shown[mv.id]]
            ]
            assume = [
                {
                    "id": mv.id,
                    "date": mv.trade_date,
                    "month": shown[mv.id].on.replace(day=1),
                    "description": mv.description or mv.counterparty,
                    "category_id": mv.category_id,
                    "side": "income" if mv.amount > 0 else "expense",
                    "part": money(parts[mv.id]),
                }
                for mv in rows
                if mv.id in parts
            ]
            return {**_header(b), "items": items, "assume": assume}

    @staticmethod
    def _movements(session: Session, b: _Book) -> list[m.Movement]:
        """By value date, like the items."""
        found = {
            mv.id: mv
            for mv in session.scalars(
                select(m.Movement)
                .join(m.AdvanceItem, m.AdvanceItem.movement_id == m.Movement.id)
                .where(m.AdvanceItem.advance_id == b.row.id)
            )
        }
        return [found[x.movement_id] for x in b.items]

    def export(
        self, actor: Actor, advance_id: int, fmt: ExportFormat, *, locale: str
    ) -> tuple[bytes, str]:
        """The movements of an advance with what each one was for it, to justify the expense."""
        require_viewer(actor)
        _ = translations(locale).gettext
        header = [
            _("Date"), _("Value date"), _("Account"), _("Description"), _("Counterparty"),
            _("Amount"), _("Own part"), _("Amount of the advance"), _("Currency"),
        ]  # fmt: skip
        with self._factory.begin() as session:
            b = _book(session, advance_id)
            accounts = {i: n for i, n in session.execute(select(m.Account.id, m.Account.name))}
            body: list[list[str | Decimal | date | None]] = [
                [
                    mv.trade_date,
                    mv.value_date,
                    accounts[mv.account_id],
                    mv.description,
                    mv.counterparty,
                    money_cell(x.amount),
                    money_cell(abs(x.own)),
                    money_cell(x.foreign),
                    x.currency,
                ]
                for mv, x in zip(self._movements(session, b), b.items, strict=True)
            ]
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="advance",
                object_id=advance_id,
                detail={"format": fmt, "rows": len(body)},
                actor=actor,
            )
        return export_table("advance", ReportTable(header, body), fmt, locale=locale)

    # ------------------------------------------------------------------ writes

    def create(
        self, actor: Actor, name: str, entity: str | None, movement_ids: Sequence[int] = ()
    ) -> int:
        """A new advance, with the movements given if any: their currency is that of the advance
        (the base one if there are none yet)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            currency = session.scalar(
                select(m.Movement.currency).where(m.Movement.id.in_(movement_ids)).limit(1)
            )
            row = m.Advance(name=name, entity=entity, currency=currency or base_currency(session))
            session.add(row)
            session.flush()
            if movement_ids:
                self._add(session, row, movement_ids)
            return row.id

    def update(self, actor: Actor, advance_id: int, name: str, entity: str | None) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _book(session, advance_id).row
            row.name, row.entity = name, entity

    def add(self, actor: Actor, advance_id: int, movement_ids: Sequence[int]) -> int:
        """All or nothing; returns how many."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._writable(session, advance_id)
            self._add(session, row, movement_ids)
            self._settle(session, row)
        return len(set(movement_ids))

    @staticmethod
    def _add(session: Session, row: m.Advance, movement_ids: Sequence[int]) -> None:
        ids = sorted(set(movement_ids))
        if not 1 <= len(ids) <= MAX_ITEMS:
            raise AdvanceError("E_VALIDATION")
        found = session.scalars(
            select(m.Movement).where(m.Movement.id.in_(ids)).order_by(m.Movement.id)
        ).all()
        if len(found) != len(ids):
            raise AdvanceError("E_MOVEMENT_NOT_FOUND")
        for mv in found:
            if (reason := _refusal(session, mv, row.currency)) is not None:
                raise AdvanceError("E_ADVANCE_MOVEMENT", reason=reason, movement_id=mv.id)
        session.add_all(m.AdvanceItem(movement_id=i, advance_id=row.id) for i in ids)
        session.flush()

    def remove(self, actor: Actor, advance_id: int, movement_ids: Sequence[int]) -> int:
        """They count again as before they were assigned."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._writable(session, advance_id)
            items = [self._item(session, row, i) for i in sorted(set(movement_ids))]
            for item in items:
                session.delete(item)
            session.flush()
            self._settle(session, row)
        return len(items)

    def set_own(self, actor: Actor, advance_id: int, movement_id: int, own: Decimal) -> None:
        """The part of a movement that is the user's, without sign."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._writable(session, advance_id)
            item = self._item(session, row, movement_id)
            mv = session.get_one(m.Movement, movement_id)
            if not 0 <= own <= abs(mv.amount):
                raise AdvanceError("E_ADVANCE_OWN")
            item.own_amount, item.closing_amount = own, ZERO
            session.flush()
            self._settle(session, row)

    def close(
        self, actor: Actor, advance_id: int, choice: CloseChoice | None, shown: Decimal | None
    ) -> m.AdvanceState:
        """With nothing pending it is just closed. Otherwise `choice` says what happens with the
        difference, and `shown` is the one the user saw: if it is another now, nothing is done."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._writable(session, advance_id)
            b = _book(session, advance_id)
            if b.left != 0:
                if choice is None or shown != b.left:
                    raise AdvanceError("E_ADVANCE_STALE")
                if choice == "later":
                    row.state = m.AdvanceState.SETTLING
                    return row.state
                for movement_id, part in absorb(b.items, b.left).items():
                    self._item(session, row, movement_id).closing_amount += part
            row.state, row.closed_on = m.AdvanceState.CLOSED, self._today()
            return row.state

    def reopen(self, actor: Actor, advance_id: int) -> None:
        """What the closing put as own part goes; what the user wrote stays."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _book(session, advance_id).row
            for item in session.scalars(
                select(m.AdvanceItem).where(m.AdvanceItem.advance_id == advance_id)
            ):
                item.closing_amount = ZERO
            row.state, row.closed_on = m.AdvanceState.OPEN, None

    def delete(self, actor: Actor, advance_id: int) -> int:
        """Its movements stay and count again as before; returns how many there were."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _book(session, advance_id).row
            items = session.scalars(
                select(m.AdvanceItem).where(m.AdvanceItem.advance_id == advance_id)
            ).all()
            for item in items:
                session.delete(item)
            session.flush()
            session.delete(row)
        return len(items)

    @staticmethod
    def _writable(session: Session, advance_id: int) -> m.Advance:
        """The advance, if it is not closed. One that was closed and is no longer at zero is
        stored as open from now on."""
        b = _book(session, advance_id)
        if b.state is m.AdvanceState.CLOSED:
            raise AdvanceError("E_ADVANCE_CLOSED")
        if b.reopened:
            b.row.state, b.row.closed_on = m.AdvanceState.OPEN, None
        return b.row

    def _settle(self, session: Session, row: m.Advance) -> None:
        """One that waits for a payment is closed by the movement that leaves it at zero."""
        b = _book(session, row.id)
        if row.state is m.AdvanceState.SETTLING and b.items and b.left == 0:
            row.state, row.closed_on = m.AdvanceState.CLOSED, self._today()

    @staticmethod
    def _item(session: Session, row: m.Advance, movement_id: int) -> m.AdvanceItem:
        item = session.get(m.AdvanceItem, movement_id)
        if item is None or item.advance_id != row.id:
            raise AdvanceError("E_MOVEMENT_NOT_FOUND")
        return item


__all__ = [
    "MAX_ITEMS",
    "AdvanceError",
    "AdvancesService",
    "CloseChoice",
    "Reason",
    "movement_marks",
    "open_advances",
    "reopened",
]
