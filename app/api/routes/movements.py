"""Movements: list, manual create/edit/delete, categories and transfer pairing (SPEC 9)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator
from sqlalchemy import REAL, ColumnElement, Select, and_, cast, func, or_, select
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.advances.service import movement_marks, open_advances
from app.advances.splits import advance_shares
from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import actor_of, created, me, ok, path_id, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.cashflow.categories import pending_condition
from app.cashflow.counted import counted_condition
from app.cashflow.counterparties import movement_ids_for
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key, text_key
from app.cashflow.suggestions import MAX_PICKS
from app.core.calc.advances import AdvanceShare
from app.core.calc.reports import MAX_RANGE_DAYS
from app.core.categorize import categorizable_fields
from app.core.numbers import NumberError, parse_scaled
from app.core.roles import require_viewer
from app.core.suggest import Suggestion
from app.core.textcheck import NoteText
from app.core.textnorm import normalize_text, search_fold
from app.core.types import MovementType
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.repository import balance_date, uncategorized_condition
from app.forecast.present import money
from app.i18n import translations
from app.imports.manual import MAX_NOTE, MovementInput
from app.reports.export import ReportTable, export_table, money_cell
from app.wealth.loan_costs import cost_loans
from app.wealth.splits import load_splits

PAGE_SIZE = 50
SEARCH_MAX_CHARS = 100
CP_SCAN_MAX = 20_000  # movements that the `cp` filter reads
MAX_BATCH_IDS = 500
_TRANSFERS = frozenset({MovementType.TRANSFER_IN, MovementType.TRANSFER_OUT})


class MovementsQuery(Model):
    account_id: int | None = Field(default=None, ge=1)
    instrument_id: int | None = Field(default=None, ge=1)
    type: MovementType | None = None
    date_from: date | None = None
    date_to: date | None = None
    batch_id: int | None = Field(default=None, ge=1)
    category_id: int | None = Field(default=None, ge=1)
    # `income` / `expense` (phase 8a), or a flag: every categorizable movement without category.
    uncategorized: str | None = Field(default=None, pattern=r"^(income|expense|true|false|1|0)$")
    page: int = Field(default=1, ge=1, le=100_000)
    # Phase 8a: the filters of the links of the reports (SPEC 5.11).
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    account: list[int] = Field(default_factory=list, max_length=50)
    holder: list[int] = Field(default_factory=list, max_length=20)
    category: list[int] = Field(default_factory=list, max_length=200)
    children: int | None = Field(default=None, ge=0, le=1)
    counted: int | None = Field(default=None, ge=0, le=1)
    cp: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    side: Literal["income", "expense"] | None = None
    cpt: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    cpg: int | None = Field(default=None, ge=1, le=2**62)
    extra: Literal["yes"] | None = None
    planned_item: int | None = Field(default=None, ge=1)
    # 0.1.0.dev11: text in the concept, the counterparty or the note, or an amount (either sign)
    search: str | None = Field(default=None, max_length=SEARCH_MAX_CHARS)
    # 1.1: the size of the amount, whatever its sign; written as in the search
    amount_min: Decimal | None = None
    amount_max: Decimal | None = None

    @field_validator("amount_min", "amount_max", mode="before")
    @classmethod
    def _amounts(cls, value: object) -> object:
        if not isinstance(value, str) or not value.strip():
            return None
        found = search_amount(value)
        if found is None:
            raise ValueError("amount")
        return found

    @field_validator("account", "holder", "category", mode="before")
    @classmethod
    def _lists(cls, value: object) -> object:
        return value if isinstance(value, list) else [value]

    @field_validator("account", "holder", "category")
    @classmethod
    def _ids(cls, value: list[int]) -> list[int]:
        if any(not 1 <= v <= 2**62 for v in value):
            raise ValueError("id")
        return value


def _linked_matches(session: Session, ids: list[int]) -> dict[int, int]:
    """Movement id -> id of the applied `movement_match` it belongs to (SPEC 6.6.5, label)."""
    out: dict[int, int] = {}
    if not ids:
        return out
    rows = session.execute(
        select(m.MovementMatch.id, m.MovementMatch.first_id, m.MovementMatch.second_id).where(
            m.MovementMatch.status == m.MatchStatus.APPLIED,
            or_(m.MovementMatch.first_id.in_(ids), m.MovementMatch.second_id.in_(ids)),
        )
    )
    wanted = set(ids)
    for match_id, first_id, second_id in rows:
        for movement_id in (first_id, second_id):
            if movement_id in wanted:
                out[movement_id] = match_id
    for match_id, movement_id in session.execute(
        select(m.MovementMatchLeg.match_id, m.MovementMatchLeg.movement_id).where(
            m.MovementMatchLeg.movement_id.in_(ids)  # every leg of a securities group (6.8.13)
        )
    ):
        out[movement_id] = match_id
    return out


def _category_condition(session: Session, ids: list[int]) -> ColumnElement[bool]:
    """Movements that count in one of `ids`: a linked loan payment counts as interest (and as
    a bank fee) and a linked disbursement as nothing, not in its own category (SPEC 5.10)."""
    linked = select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
    )
    splits = load_splits(session)
    closes = list(splits.deposit_of)
    parts = [
        and_(
            m.Movement.category_id.in_(ids),
            m.Movement.id.not_in(linked),
            m.Movement.id.not_in(closes),
        )
    ]
    interest = [mid for mid, s in splits.by_movement.items() if s.interest_category in ids]
    if interest:
        parts.append(m.Movement.id.in_([i for i in interest if splits.by_movement[i].interest > 0]))
    for category, value in (
        (splits.interest_category, m.LoanPaymentLink.interest),
        (splits.fees_category, m.LoanPaymentLink.fee),
    ):
        if category in ids:
            parts.append(m.Movement.id.in_(linked.where(cast(value, REAL) > 0)))
    return or_(*parts)


def search_amount(text: str) -> Decimal | None:
    """The amount a search text is, if it is one: «25», «-25,50», «1.234,56», «1234.56», «12 €».
    Only «.» with groups of three digits is a thousands separator."""
    raw = text.replace("€", "").replace(" ", "").replace("\u00a0", "")
    if not raw or len(raw) > 30:
        return None
    if "," in raw and "." in raw:
        decimal_sep = "," if raw.rfind(",") > raw.rfind(".") else "."
        raw = raw.replace("." if decimal_sep == "," else ",", "").replace(decimal_sep, ".")
    elif "," in raw:
        raw = raw.replace(",", ".")
    elif re.fullmatch(r"-?[0-9]{1,3}(\.[0-9]{3})+", raw):
        raw = raw.replace(".", "")
    try:
        value = parse_scaled(raw, 4)
    except NumberError:
        return None
    return abs(value)


def _search(text: str) -> ColumnElement[bool] | None:
    """Concept, counterparty or note containing `text` (case and accents aside), or the amount."""
    needle = search_fold(text)
    if not needle:
        return None
    found: list[ColumnElement[bool]] = [
        func.caudal_fold(m.Movement.description).contains(needle, autoescape=True),
        func.caudal_fold(m.Movement.counterparty).contains(needle, autoescape=True),
        func.caudal_fold(m.Movement.note).contains(needle, autoescape=True),
    ]
    amount = search_amount(text)
    if amount is not None and amount != 0:
        found.append(m.Movement.amount.in_([amount, -amount]))
    return or_(*found)


def movement_conditions(session: Session, query: MovementsQuery) -> list[ColumnElement[bool]]:
    """Every filter of the list but `cp`, which needs the keys (see `_cp_ids`)."""
    out: list[ColumnElement[bool]] = []
    if query.search:
        found = _search(query.search)
        if found is not None:
            out.append(found)
    size = func.abs(cast(m.Movement.amount, REAL))
    if query.amount_min is not None:
        out.append(size >= cast(format(query.amount_min, "f"), REAL))
    if query.amount_max is not None:
        out.append(size <= cast(format(query.amount_max, "f"), REAL))
    if query.account_id:
        out.append(m.Movement.account_id == query.account_id)
    if query.instrument_id:
        out.append(m.Movement.instrument_id == query.instrument_id)
    if query.type:
        out.append(m.Movement.type == query.type)
    if query.date_from:
        out.append(m.Movement.trade_date >= query.date_from)
    if query.date_to:
        out.append(m.Movement.trade_date <= query.date_to)
    # `from` and `to` are those of the reports, the Budget and the Summary: the day the money
    # takes effect. `date_from` and `date_to`, the filter of the list, are the movement date.
    if query.from_:
        out.append(balance_date() >= query.from_)
    if query.to:
        out.append(balance_date() <= query.to)
    if query.batch_id:
        out.append(m.Movement.import_batch_id == query.batch_id)
    if query.category_id:
        out.append(_category_condition(session, [query.category_id]))
    if query.account:
        out.append(m.Movement.account_id.in_(query.account))
    if query.holder:
        owned = select(m.AccountHolder.account_id).where(
            m.AccountHolder.holder_id.in_(query.holder)
        )
        out.append(m.Movement.account_id.in_(owned))
    # `category` and `uncategorized` add up: the figure of a report has both.
    chosen: list[ColumnElement[bool]] = []
    if query.category:
        ids = list(query.category)
        if query.children:
            ids += session.scalars(
                select(m.Category.id).where(m.Category.parent_id.in_(query.category))
            )
        chosen.append(_category_condition(session, ids))
    if query.uncategorized in ("income", "expense"):
        sign = cast(m.Movement.amount, REAL)
        wanted = sign > 0 if query.uncategorized == "income" else sign < 0
        unlinked = m.Movement.id.not_in(
            select(m.LoanPaymentLink.movement_id).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
            )
        )
        chosen.append(and_(uncategorized_condition(), wanted, unlinked))
    elif query.uncategorized in ("true", "1"):
        out.append(uncategorized_condition())
    if chosen:
        out.append(or_(*chosen))
    if query.counted:
        out.append(counted_condition())
    if query.extra:
        out.append(m.Movement.extraordinary == "yes")
    if query.side and (query.cpt or query.cpg):  # `cp` reads `side` itself
        income = select(m.Category.id).where(m.Category.kind == m.CategoryKindEnum.INCOME)
        positive = cast(m.Movement.amount, REAL) > 0
        none = m.Movement.category_id.is_(None)
        drawn = m.Movement.id.in_(_disbursed())
        out.append(
            and_(~drawn, or_(m.Movement.category_id.in_(income), and_(none, positive)))
            if query.side == "income"
            else or_(drawn, m.Movement.category_id.not_in(income), and_(none, ~positive))
        )
    if query.planned_item:
        linked = select(m.PlannedLink.movement_id).where(
            m.PlannedLink.item_id == query.planned_item,
            m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
        )
        out.append(m.Movement.id.in_(linked))
    return out


def _disbursed() -> Select[int]:
    """The entries of loan disbursements: money in that only counts by the expenses the bank took
    out of it (SPEC 16.3.13)."""
    return select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        m.LoanPaymentLink.kind == m.LoanDueKind.DISBURSEMENT,
    )


def _cp_ids(
    session: Session, secret: bytes, query: MovementsQuery, conditions: list[ColumnElement[bool]]
) -> list[int]:
    """Ids, newest first, of the movements of the interval whose key is `cp` (the counterparty,
    or else the description), and on `side` if given. The interval is mandatory and bounded."""
    start, end = query.from_ or query.date_from, query.to or query.date_to
    if start is None or end is None or not 0 <= (end - start).days < MAX_RANGE_DAYS:
        raise ApiError(400, "E_REPORT_RANGE")
    kinds = dict(
        (cid, kind) for cid, kind in session.execute(select(m.Category.id, m.Category.kind))
    )
    disbursed = set(session.scalars(_disbursed())) if query.side is not None else set()
    keys: dict[tuple[str, str], str] = {}
    stripped: dict[tuple[str | None, str | None], str | None] = {}
    found: list[int] = []
    rows = session.execute(
        select(
            m.Movement.id,
            m.Movement.counterparty,
            m.Movement.description,
            m.Movement.category_id,
            m.Movement.amount,
        )
        .where(*conditions)
        .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
        .limit(CP_SCAN_MAX + 1)
    ).all()
    if len(rows) > CP_SCAN_MAX:  # a shorter interval is needed: no partial (wrong) total
        raise ApiError(400, "E_REPORT_RANGE")
    for movement_id, party, concept, category_id, amount in rows:
        field: Literal["cp", "desc"] = "cp"
        value = party
        if value is None or not normalize_text(value):
            field, value = "desc", concept
        if value is None or not normalize_text(value):
            continue
        key = keys.get((field, value))
        if key is None:
            key = keys[(field, value)] = cp_key(secret, value, field=field)
        if key != query.cp:
            if (party, concept) not in stripped:
                stripped[(party, concept)] = text_key(secret, party, concept)
            if stripped[(party, concept)] != query.cp:
                continue
        if query.side is not None:
            kind = kinds.get(category_id or 0)
            if movement_id in disbursed:
                side = "expense"
            elif kind is None:
                side = "income" if amount > 0 else "expense"
            else:
                side = "income" if kind == m.CategoryKindEnum.INCOME else "expense"
            if side != query.side:
                continue
        found.append(movement_id)
    return found


def _counted_in(session: Session, query: MovementsQuery) -> set[int] | None:
    """The categories of the filter (`Splits.counted`), or ``None`` without one."""
    if not query.category and not query.category_id:
        return None
    found = {*query.category}
    if query.category_id:
        found.add(query.category_id)
    if query.children:
        found |= set(
            session.scalars(select(m.Category.id).where(m.Category.parent_id.in_(query.category)))
        )
    return found


def _totals(
    session: Session,
    conditions: list[ColumnElement[bool]],
    counted: Callable[[int], Decimal | None] | None,
    advances: Mapping[int, AdvanceShare],
) -> tuple[int, list[dict[str, Any]]]:
    """(movements, their totals by currency) of the whole filter, not only of the page: money in,
    money out (< 0) and net, by the sign of each amount. The transfers between own accounts (by
    their type or by an internal category) are in them and also apart, and so is the money of the
    ``advances`` to justify. ``counted``: what a
    movement counts for when it is not its amount; with it, each total also has the «Amount that
    counts»."""
    rows = session.execute(
        select(
            m.Movement.id,
            m.Movement.type,
            m.Movement.amount,
            m.Movement.currency,
            m.Movement.category_id,
        )
        .where(*conditions)
        .execution_options(yield_per=5000)
    )
    internal = set(
        session.scalars(select(m.Category.id).where(m.Category.kind == m.CategoryKindEnum.INTERNAL))
    )
    n = 0
    by_currency: dict[str, list[Decimal]] = {}
    transfers: dict[str, int] = {}
    foreign: dict[str, dict[str, Any]] = {}
    for movement_id, kind, amount, currency, category in rows:
        n += 1
        sums = by_currency.get(currency)
        if sums is None:
            sums = by_currency[currency] = [Decimal(0)] * 5
            transfers[currency] = 0
        side = 0 if amount > 0 else 1
        sums[side] += amount
        share = advances.get(movement_id)
        # a transfer of securities moves no money
        if amount and share is None and (kind in _TRANSFERS or category in internal):
            transfers[currency] += 1
            sums[2 + side] += amount
        if share is not None and share.own != share.amount:
            of_others = foreign.setdefault(
                currency, {"count": 0, "income": Decimal(0), "outflow": Decimal(0)}
            )
            of_others["count"] += 1
            of_others["income" if amount > 0 else "outflow"] += amount - share.own
        if counted is not None:
            part = counted(movement_id)
            sums[4] += amount if part is None else part
    out = []
    for currency, sums in sorted(by_currency.items()):
        entry: dict[str, Any] = {
            "currency": currency,
            "income": sums[0],
            "outflow": sums[1],
            "net": sums[0] + sums[1],
            "transfers": {"count": transfers[currency], "income": sums[2], "outflow": sums[3]},
        }
        if currency in foreign:
            entry["advances"] = foreign[currency]
        if counted is not None:
            entry["counted"] = sums[4]
        out.append(entry)
    return n, out


def _counterparty_ids(
    session: Session, secret: bytes, query: MovementsQuery, conditions: list[ColumnElement[bool]]
) -> list[int]:
    """Ids, newest first, of the movements of the text `cpt` or of the group `cpg`."""
    ids = session.scalars(
        select(m.Movement.id)
        .where(*conditions)
        .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
        .limit(CP_SCAN_MAX + 1)
    ).all()
    if len(ids) > CP_SCAN_MAX:
        raise ApiError(400, "E_REPORT_RANGE")
    return movement_ids_for(session, secret, text_key=query.cpt, group_id=query.cpg, ids=ids)


def suggestion_data(found: Suggestion | None) -> dict[str, Any] | None:
    if found is None:
        return None
    return {
        "evidence": None if found.evidence is None else asdict(found.evidence),
        "category_id": found.category_id,
        "percent": min(99, int(found.confidence * 100)),  # never shown as a certainty
        "confident": found.confident,
    }


@route("GET", "/movements", V)
async def movements_list(request: Request) -> Response:
    query = parse_query(MovementsQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            conditions = movement_conditions(session, query)
            first = (query.page - 1) * PAGE_SIZE
            splits = load_splits(session)
            shares = advance_shares(session)
            counted_in = _counted_in(session, query)

            def part_of(movement_id: int) -> Decimal | None:
                """What a movement counts for, when it is not its whole amount."""
                share = shares.get(movement_id)
                return splits.counted(movement_id, counted_in) if share is None else share.own

            # the lists that come from a figure say what counts in it, not only what moved
            counts_for = part_of if query.counted or counted_in is not None else None
            if query.cp is not None or query.cpt is not None or query.cpg is not None:
                find = _cp_ids if query.cp is not None else _counterparty_ids
                matching = find(session, services.secret, query, conditions)
                total, totals = _totals(session, [m.Movement.id.in_(matching)], counts_for, shares)
                conditions = [m.Movement.id.in_(matching[first : first + PAGE_SIZE])]
                first = 0
            else:
                total, totals = _totals(session, conditions, counts_for, shares)
            pending = session.scalar(
                select(func.count()).select_from(m.Movement).where(pending_condition())
            )
            tracked = set(
                session.scalars(select(m.Account.id).where(m.Account.track_cashflow.is_(True)))
            )
            rows = session.scalars(
                select(m.Movement)
                .where(*conditions)
                .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
                .limit(PAGE_SIZE)
                .offset(first)
            )
            page_rows = list(rows)
            linked = _linked_matches(session, [r.id for r in page_rows])
            proposed = services.suggestions.pending(actor)
            items: list[dict[str, Any]] = [
                {
                    "id": r.id,
                    "match_id": linked.get(r.id),
                    "linked": r.id in linked,
                    "account_id": r.account_id,
                    "instrument_id": r.instrument_id,
                    "type": r.type.value,
                    "trade_date": r.trade_date,
                    "value_date": r.value_date,
                    "units": r.units,
                    "price": r.price,
                    "amount": r.amount,
                    "currency": r.currency,
                    "fee": r.fee,
                    "tax": r.tax,
                    "description": r.description,
                    "counterparty": r.counterparty,
                    "category_id": r.category_id,
                    "categorizable": categorizable_fields(
                        r.type, r.instrument_id, r.account_id in tracked
                    ),
                    "category_source": None
                    if r.category_source is None
                    else r.category_source.value,
                    "category_suggested": r.category_suggested,
                    "suggestion": suggestion_data(proposed.get(r.id)),
                    "transfer_peer_id": r.transfer_peer_id,
                    "transfer_value": r.transfer_value,
                    "import_batch_id": r.import_batch_id,
                    "edited_row": r.edited_row,
                    "origin": r.origin.value,
                    "amount_base": r.amount_base,
                    "cash_account_id": r.cash_account_id,
                    "cost_override": r.cost_override,
                    "split_from": r.split_from,
                    "split_to": r.split_to,
                    "external_id": r.external_id,
                    "note": r.note,
                    "extraordinary": r.extraordinary,
                    "budget_month": None if r.budget_month is None else f"{r.budget_month:%Y-%m}",
                }
                for r in page_rows
            ]
            deposits: dict[int, dict[str, Any]] = {}
            page_ids = [r.id for r in page_rows]
            marks = movement_marks(session, page_ids)
            choices = open_advances(session)
            loan_kinds = services.loan_links.kinds_of(
                session, [i for i in page_ids if i in splits.loan_of]
            )
            loan_costs = cost_loans(session, page_ids)
            for did, open_id, close_id in session.execute(
                select(m.Deposit.id, m.Deposit.open_movement_id, m.Deposit.close_movement_id).where(
                    or_(
                        m.Deposit.open_movement_id.in_(page_ids),
                        m.Deposit.close_movement_id.in_(page_ids),
                    )
                )
            ):
                deposits[open_id] = {"id": did, "role": "open"}
                if close_id is not None:
                    deposits[close_id] = {"id": did, "role": "close"}
            plain = [
                (r.id, r.trade_date)
                for r in page_rows
                if r.type == MovementType.WITHDRAWAL and r.instrument_id is None
                and r.amount < 0 and r.id not in deposits
            ]  # fmt: skip
            try:  # a tax or a withholding is not offered as a deposit (1.0.0rc7)
                no_deposit = services.deposits.not_deposits(actor, plain)
            except CashflowDomainError:  # a missing exchange rate: only the categories
                no_deposit = set()
            for item, r in zip(items, page_rows, strict=True):
                split = splits.by_movement.get(r.id)
                kind = loan_kinds.get(r.id)
                item["deposit"] = deposits.get(r.id)
                if r.id in loan_costs:
                    item["loan_cost"] = loan_costs[r.id]
                item["not_deposit"] = r.id in no_deposit
                item["loan_link"] = (
                    None
                    if split is None or r.id not in splits.loan_of
                    else {
                        "loan_id": splits.loan_of[r.id],
                        "principal": money(split.principal),
                        "interest": money(split.interest),
                        "fee": money(split.fee),
                        # a payment, unless it says otherwise
                        **({} if kind == "installment" else {"kind": kind}),
                    }
                )
                if kind == "disbursement":  # all of it is debt: there is no category to ask for
                    item["categorizable"] = False
                part = part_of(r.id)
                item["counted_amount"] = r.amount if part is None else part
                if r.id in marks:
                    own = shares[r.id].own
                    item["advance"] = {**marks[r.id], "own": abs(own)}
                    # nothing of it is the user's: there is no category to ask for
                    item["categorizable"] = item["categorizable"] and own != 0
        return {
            "items": items,
            "total": total,
            "totals": totals,
            "pending": pending or 0,
            "page": query.page,
            "page_size": PAGE_SIZE,
            "suggestions": {
                "total": len(proposed),
                "confident": sum(1 for s in proposed.values() if s.confident),
            },
            **({"advances": choices} if choices else {}),
            "lookups": reference_names(services, actor, locale, with_categories=True),
        }

    return respond(
        request, await run(load), page="movements/list.html", fragment="movements/_results.html"
    )


class MovementBody(Model):
    account_id: int = Field(ge=1)
    type: MovementType
    trade_date: date
    amount: Decimal = Decimal(0)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    instrument_id: int | None = Field(default=None, ge=1)
    units: Decimal | None = None
    price: Decimal | None = None
    value_date: date | None = None
    amount_base: Decimal | None = None
    cash_account_id: int | None = Field(default=None, ge=1)
    fee: Decimal | None = None
    tax: Decimal | None = None
    cost_override: Decimal | None = None
    description: str | None = Field(default=None, max_length=500)
    counterparty: str | None = Field(default=None, max_length=120)
    external_id: str | None = Field(default=None, max_length=120)
    split_from: int | None = Field(default=None, ge=1)
    split_to: int | None = Field(default=None, ge=1)
    transfer_value: Decimal | None = None  # securities transfers (SPEC 6.8.2)

    def to_input(self) -> MovementInput:
        # An edit that does not send the field keeps the stored value (`keep_transfer_value`).
        return MovementInput(
            **self.model_dump(),
            keep_transfer_value="transfer_value" not in self.model_fields_set,
        )


class TransferBody(Model):
    out: MovementBody
    into: MovementBody


@route("POST", "/movements", A)
async def movement_create(request: Request) -> Response:
    raw = await read_body(request)
    services, actor = sv(request), actor_of(request)
    if "out" in raw.fields:  # a paired transfer: {"out": {...}, "into": {...}}
        pair = parse(TransferBody, raw)
        ids = await run(
            services.manual.create_transfer, pair.out.to_input(), pair.into.to_input(), actor
        )
        return created(ids=list(ids))
    body = parse(MovementBody, raw)
    return created(id=await run(services.manual.create, body.to_input(), actor))


@route("POST", "/movements/{id:int}", A)
async def movement_update(request: Request) -> Response:
    body = parse(MovementBody, await read_body(request))
    await run(sv(request).manual.update, path_id(request), body.to_input(), actor_of(request))
    return ok()


@route("POST", "/movements/{id:int}/delete", A)
async def movement_delete(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).manual.delete, path_id(request), actor_of(request))
    return ok()


# ----------------------------------------------------------------------------- categories


class CategoryBody(Model):
    category_id: int | None = Field(default=None, ge=1)


class CategoryBatchBody(Model):
    ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_IDS)
    category_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _positive(self) -> CategoryBatchBody:
        if any(i < 1 for i in self.ids):
            raise ValueError("ids")
        return self


class ReleaseBatchBody(Model):
    ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_IDS)


@route("POST", "/movements/category", A)
async def movements_set_category(request: Request) -> Response:
    body = parse(CategoryBatchBody, await read_body(request))
    services = sv(request)
    n = await run(services.categories.set_category, body.ids, body.category_id, actor_of(request))
    return ok(changed=n)


@route("POST", "/movements/category/release", A)
async def movements_release(request: Request) -> Response:
    body = parse(ReleaseBatchBody, await read_body(request))
    n = await run(sv(request).categories.release_to_rules, body.ids, actor_of(request))
    return ok(changed=n)


@route("POST", "/movements/{id:int}/category", A)
async def movement_set_category(request: Request) -> Response:
    body = parse(CategoryBody, await read_body(request))
    n = await run(
        sv(request).categories.set_category, [path_id(request)], body.category_id, actor_of(request)
    )
    return ok(changed=n)


@route("POST", "/movements/{id:int}/category/release", A)
async def movement_release(request: Request) -> Response:
    await read_body(request)
    n = await run(sv(request).categories.release_to_rules, [path_id(request)], actor_of(request))
    return ok(changed=n)


# ----------------------------------------------------------------------------- note and mark


class NoteBody(Model):
    # twice as long: a form sends each line break as two characters; the service counts one
    note: NoteText | None = Field(default=None, max_length=2 * MAX_NOTE)


class ExtraordinaryBody(Model):
    ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_IDS)
    # yes: set apart; no: the user said it is not; blank or missing: not decided
    value: Literal["yes", "no", ""] | None = None

    @field_validator("ids", mode="before")
    @classmethod
    def _one(cls, value: object) -> object:
        return [value] if isinstance(value, str) else value  # a form with a single box marked

    @field_validator("ids")
    @classmethod
    def _positive(cls, value: list[int]) -> list[int]:
        if any(not 1 <= v <= 2**62 for v in value):
            raise ValueError("ids")
        return value


@route("POST", "/movements/{id:int}/note", A)
async def movement_note(request: Request) -> Response:
    body = parse(NoteBody, await read_body(request))
    kept = await run(sv(request).manual.set_note, path_id(request), body.note, actor_of(request))
    return ok(note=kept)


@route("POST", "/movements/extraordinary", A)
async def movements_extraordinary(request: Request) -> Response:
    body = parse(ExtraordinaryBody, await read_body(request))
    n = await run(
        sv(request).manual.set_extraordinary, body.ids, body.value or None, actor_of(request)
    )
    return ok(changed=n)


# ----------------------------------------------------------------------------- suggestions


class AcceptBody(Model):
    # "<movement id>:<category id>", as the list showed them
    picks: list[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,17}:[1-9][0-9]{0,17}$")]] = Field(
        min_length=1, max_length=MAX_PICKS
    )


class NoBody(Model):
    pass


@route("POST", "/movements/suggestions/accept", A)
async def suggestions_accept(request: Request) -> Response:
    body = parse(AcceptBody, await read_body(request))
    picks = [(int(a), int(b)) for a, b in (p.split(":") for p in body.picks)]
    n = await run(sv(request).suggestions.accept, picks, actor_of(request))
    return ok(changed=n)


@route("POST", "/movements/suggestions/accept-all", A)
async def suggestions_accept_all(request: Request) -> Response:
    parse(NoBody, await read_body(request))
    n = await run(sv(request).suggestions.accept_confident, actor_of(request))
    return ok(changed=n)


# ----------------------------------------------------------------------------- transfers


class PairBody(Model):
    first_id: int = Field(ge=1)
    second_id: int = Field(ge=1)


@route("POST", "/transfers/pair", A)
async def transfers_pair(request: Request) -> Response:
    body = parse(PairBody, await read_body(request))
    # a withdrawal and a contribution become a transfer as an applied match (0.1.0.dev10)
    match_id = await run(
        sv(request).matches.pair_cash, body.first_id, body.second_id, actor_of(request)
    )
    if match_id is None:
        await run(sv(request).manual.pair, body.first_id, body.second_id, actor_of(request))
    return ok()


@route("POST", "/transfers/{id:int}/unpair", A)
async def transfers_unpair(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).manual.unpair, path_id(request), actor_of(request))
    return ok()


# ----------------------------------------------------------------------------- export (dev15)

EXPORT_MAX_ROWS = 100_000


class MovementsExportQuery(MovementsQuery):
    format: Literal["csv", "xlsx", "ods"] = "csv"


def movements_table(
    session: Session, secret: bytes, query: MovementsQuery, locale: str, lookups: dict[str, Any]
) -> ReportTable:
    """Every movement that meets the filters and the search of the list, newest first, not only
    the page shown. Refused above EXPORT_MAX_ROWS rows: no partial file."""
    _ = translations(locale).gettext
    conditions = movement_conditions(session, query)
    if query.cp is not None or query.cpt is not None or query.cpg is not None:
        find = _cp_ids if query.cp is not None else _counterparty_ids
        conditions = [m.Movement.id.in_(find(session, secret, query, conditions))]
    accounts = {a["id"]: a["name"] for a in lookups.get("accounts", [])}
    instruments = {i["id"]: i["name"] for i in lookups.get("instruments", [])}
    categories = {c["id"]: c["name"] for c in lookups.get("categories", [])}
    labels = {
        "contribution": _("Contribution"), "withdrawal": _("Withdrawal"), "buy": _("Purchase"),
        "sell": _("Sale"), "transfer_in": _("Transfer in"), "transfer_out": _("Transfer out"),
        "dividend": _("Dividend"), "interest": _("Interest"), "fee": _("Fee"), "tax": _("Tax"),
        "adjustment": _("Adjustment"), "split": _("Split"),
    }  # fmt: skip
    header = [
        _("Date"), _("Value date"), _("Account"), _("Type"), _("Instrument"), _("Description"),
        _("Counterparty"), _("Category"), _("Amount"), _("Currency"), _("Amount in base currency"),
        _("Units"), _("Price"), _("Fee"), _("Tax"), _("Note"),
    ]  # fmt: skip
    # Only the columns of the file, read in blocks: no ORM entity per row (audit H-3).
    columns = (
        m.Movement.trade_date, m.Movement.value_date, m.Movement.account_id, m.Movement.type,
        m.Movement.instrument_id, m.Movement.description, m.Movement.counterparty,
        m.Movement.category_id, m.Movement.amount, m.Movement.currency, m.Movement.amount_base,
        m.Movement.units, m.Movement.price, m.Movement.fee, m.Movement.tax,
        m.Movement.note,
    )  # fmt: skip
    found = session.execute(
        select(*columns)
        .where(*conditions)
        .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
        .limit(EXPORT_MAX_ROWS + 1)
        .execution_options(yield_per=2000)
    )
    body: list[list[str | Decimal | date | None]] = []
    for r in found:
        if len(body) >= EXPORT_MAX_ROWS:
            raise ApiError(400, "E_EXPORT_TOO_LARGE")
        body.append(
            [
                r.trade_date,
                r.value_date,
                accounts.get(r.account_id, str(r.account_id)),
                labels.get(r.type.value, r.type.value),
                None
                if r.instrument_id is None
                else instruments.get(r.instrument_id, str(r.instrument_id)),
                r.description,
                r.counterparty,
                None
                if r.category_id is None
                else categories.get(r.category_id, str(r.category_id)),
                money_cell(r.amount),
                r.currency,
                money_cell(r.amount_base),
                None if r.units is None else r.units.normalize(),
                None if r.price is None else r.price.normalize(),
                money_cell(r.fee),
                money_cell(r.tax),
                r.note,
            ]
        )
    return ReportTable(header, body)


@route("GET", "/movements/export", V)
async def movements_export(request: Request) -> Response:
    query = parse_query(MovementsExportQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def work() -> tuple[bytes, str]:
        require_viewer(actor)
        lookups = reference_names(services, actor, locale, with_categories=True)
        with services.factory() as session:
            table = movements_table(session, services.secret, query, locale, lookups)
        content, media = export_table("movements", table, query.format, locale=locale)
        with services.factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="movements",
                detail={"format": query.format, "rows": len(table.rows)},
                actor=actor,
            )
        return content, media

    content, media = await run_export(actor, work)
    name = f"caudal-{'movimientos' if locale == 'es' else 'movements'}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
