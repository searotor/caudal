"""The counted movements (SPEC 5.10, 5.11) as `CountedRow`: the one loader of the reports, the
forecast and the `cp` filter of the movements list. It reads only. Without the secret there are
no counterparty keys (the savings estimate does not need them)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import REAL, ColumnElement, and_, cast, func, or_, select
from sqlalchemy.orm import Session

from app.advances.splits import advance_shares
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key, text_key
from app.core.calc.advances import own_part
from app.core.calc.cashflow import amount_in_base, apply_loan_splits_counted
from app.core.calc.model import (
    CategoryInfo,
    CountedRow,
    Direction,
    FxMissing,
    FxSeries,
    MovementRow,
    PlannedItemInfo,
)
from app.core.textnorm import normalize_text
from app.db import models as m
from app.db.repository import (
    SqlLedgerRepository,
    balance_date,
    base_currency,
    categorizable_condition,
    load_fx_series,
)
from app.wealth.splits import load_splits

TextKey = Callable[[bytes, str | None, str | None], str | None]


@dataclass(frozen=True)
class Counted:
    rows: list[CountedRow]  # by (date, id)
    texts: dict[int, tuple[str | None, str | None]]  # id -> (counterparty, description)
    categories: dict[int, CategoryInfo]
    first_month: date | None  # of the oldest counted movement
    base: str
    fx: FxSeries
    truncated: bool = False  # more than `limit` movements: nothing was loaded


def counted_condition() -> ColumnElement[bool]:
    """SQL form of «counted» (SPEC 5.10): categorizable and not of an `internal` category. The entry
    of a linked disbursement is debt: it only counts for what was taken out of it (16.3.13)."""
    internal = select(m.Category.id).where(m.Category.kind == m.CategoryKindEnum.INTERNAL)
    linked = select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
    )
    all_debt = select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        m.LoanPaymentLink.kind == m.LoanDueKind.DISBURSEMENT,
        cast(m.LoanPaymentLink.fee, REAL) == 0,
    )
    closes = select(m.Deposit.close_movement_id).where(m.Deposit.close_movement_id.is_not(None))
    return and_(
        categorizable_condition(),
        m.Movement.id.not_in(all_debt),
        or_(
            m.Movement.category_id.is_(None),
            m.Movement.category_id.not_in(internal),
            # a linked loan payment counts its interest whatever its own category (5.10), and
            # the closing entry of a deposit its net interest (0.1.0.dev13)
            m.Movement.id.in_(linked),
            m.Movement.id.in_(closes),
        ),
    )


def live_links_condition() -> ColumnElement[bool]:
    """Applied planned links whose movement still counts. A link whose movement became internal
    or a transfer is kept (it can be undone) but links nothing."""
    return and_(
        m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
        m.PlannedLink.movement_id.in_(select(m.Movement.id).where(counted_condition())),
    )


def applied_links(session: Session) -> dict[int, int]:
    """movement_id -> item_id of the applied links whose movement still counts."""
    rows = session.execute(
        select(m.PlannedLink.movement_id, m.PlannedLink.item_id).where(live_links_condition())
    )
    return {movement: item for movement, item in rows}


def with_settled(
    session: Session, items: Sequence[PlannedItemInfo], today: date
) -> list[PlannedItemInfo]:
    """The items with the dates already received or paid: those linked to a movement that is in
    the balance of `today`. Without them, what comes in or goes out before its date would count
    twice, in the balance and as planned (1.0.1)."""
    settled: dict[int, set[date]] = {}
    for item, due in session.execute(
        select(m.PlannedLink.item_id, m.PlannedLink.due_on)
        .join(m.Movement, m.Movement.id == m.PlannedLink.movement_id)
        .where(live_links_condition(), m.PlannedLink.due_on >= today, balance_date() <= today)
    ):
        settled.setdefault(item, set()).add(due)
    return [replace(p, settled=frozenset(settled.get(p.id, ()))) for p in items]


def load_counted(
    session: Session,
    secret: bytes | None,
    *,
    since: date | None = None,
    until: date | None = None,
    ids: Sequence[int] | None = None,
    limit: int | None = None,
    text_keys: bool = False,
    text_key_of: TextKey = text_key,
) -> Counted:
    """Categorizable movements that are not `internal`, converted to the base currency.
    ``text_keys`` also fills ``CountedRow.text_key`` (the forecast), with ``text_key_of``: another
    than `text_key` only while what was stored by an older version is converted."""
    base = base_currency(session)
    fx = load_fx_series(session, base)
    categories = SqlLedgerRepository._load_categories(session)
    day = balance_date()  # a movement counts in the month its money takes effect (5.10)
    first = session.scalar(select(func.min(day)).where(counted_condition()))
    stmt = select(m.Movement).where(categorizable_condition())
    if since is not None:
        stmt = stmt.where(day >= since)
    if until is not None:
        stmt = stmt.where(day <= until)
    if ids is not None:
        stmt = stmt.where(m.Movement.id.in_(list(ids)))
    if limit is not None:  # the cap is applied by the query, so nothing beyond it is read
        stmt = stmt.where(counted_condition()).limit(limit + 1)
    columns = stmt.with_only_columns(
        m.Movement.id,
        m.Movement.account_id,
        m.Movement.type,
        day,
        m.Movement.amount,
        m.Movement.currency,
        m.Movement.amount_base,
        m.Movement.category_id,
        m.Movement.counterparty,
        m.Movement.description,
        m.Movement.extraordinary,
    ).order_by(day, m.Movement.id)

    keys: dict[tuple[str, str], str] = {}

    def key_of(text: str | None, field: str) -> str | None:
        if secret is None or text is None or not normalize_text(text):
            return None
        found = keys.get((field, text))
        if found is None:
            found = keys[(field, text)] = cp_key(
                secret, text, field="cp" if field == "cp" else "desc"
            )
        return found

    stripped: dict[tuple[str | None, str | None], str | None] = {}

    def text_of(party: str | None, concept: str | None) -> str | None:
        if secret is None or not text_keys:
            return None
        if (party, concept) not in stripped:
            stripped[(party, concept)] = text_key_of(secret, party, concept)
        return stripped[(party, concept)]

    splits = load_splits(session)  # a linked loan payment counts only interest and fees
    rows: list[CountedRow] = []
    texts: dict[int, tuple[str | None, str | None]] = {}
    found = session.execute(columns).all()
    if limit is not None and len(found) > limit:
        return Counted([], {}, categories, first, base, fx, truncated=True)
    for (
        mid,
        account,
        mtype,
        on,
        amount,
        currency,
        amount_base,
        cid,
        party,
        concept,
        extraordinary,
    ) in found:
        category = None if cid is None else categories.get(cid)
        if category is not None and category.kind == "internal" and mid not in splits.by_movement:
            continue
        movement = MovementRow(
            mid, account, None, mtype, on, 0, None, None, amount, currency, amount_base,
            None, None, None, None, None,
        )  # fmt: skip
        try:
            converted = amount_in_base(movement, base, fx)
        except FxMissing:
            raise CashflowDomainError("E_FX_MISSING") from None
        side: Direction
        if category is None:
            if converted == 0:
                continue
            side = "income" if converted > 0 else "expense"
        else:
            side = "income" if category.kind == "income" else "expense"
        rows.append(
            CountedRow(
                movement_id=mid,
                on=on,
                account_id=account,
                currency=currency,
                amount=amount,
                amount_base=converted,
                category_id=cid,
                side=side,
                value=converted if side == "income" else -converted,
                cp_key=key_of(party, "cp"),
                desc_key=key_of(concept, "desc"),
                text_key=text_of(party, concept),
                extraordinary=extraordinary == "yes",
            )
        )
        texts[mid] = (party, concept)
    if splits.by_movement:
        rows = apply_loan_splits_counted(
            rows, splits.by_movement, splits.interest_category, splits.fees_category
        )
    rows = own_part(rows, advance_shares(session))  # of an advance, only what is the user's
    return Counted(rows, texts, categories, first, base, fx)
