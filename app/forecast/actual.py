"""Planned against real (SPEC 5.8.4, 8.4 ter): the links between a date of a planned item and the
movement that was it, and the comparison of a month. A part of ``ForecastService``, with its rules:
see ``app.forecast.service``."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cashflow.counted import Counted, applied_links, live_links_condition, load_counted
from app.core.calc.cashflow import add_months, month_end, month_start, planned_occurrences
from app.core.calc.forecast import LINK_MAX_DAYS, LINK_MAX_SPAN_DAYS, LINK_SCAN_MAX
from app.core.calc.model import CountedRow, FxMissing, FxSeries, PlannedItemInfo
from app.core.calc.numeric import calc_context
from app.core.calc.planned_links import (
    MATCH_PAIR_BUDGET,
    ActualLine,
    LinkProposal,
    LinkResult,
    OccurrenceRef,
    find_planned_links,
    forecast_error,
    link_relation,
    occurrence_status,
)
from app.core.roles import require_admin, require_viewer
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.repository import base_currency, load_fx_series, planned_item_info
from app.forecast.base import W_PLANNED_FX_MISSING, ForecastBase, ForecastError, actor_text
from app.forecast.present import money, month_text, percent
from app.wealth.splits import load_splits

MAX_LINKS_PER_REQUEST: Final = 500
LINKS_PAGE_SIZE: Final = 50
ACTUAL_MONTHS_BACK: Final = 12
# «Already received / paid»: how far from its date the movement can be, and how many are offered
SETTLE_MAX_DAYS: Final = 62
SETTLE_SHOWN: Final = 50
ZERO = Decimal(0)

W_LINK_TRUNCATED: Final = "W_LINK_TRUNCATED"

LinkSection = Literal["proposals", "ambiguous", "applied", "dismissed"]
LinkKey = tuple[OccurrenceRef, int]


class PlannedAgainstReal(ForecastBase):
    def _link_data(
        self, session: Session, start: date, end: date
    ) -> tuple[list[PlannedItemInfo], list[OccurrenceRef], Counted, LinkResult]:
        """Items in their own currency, the open occurrences of [start, end] and the proposals."""
        today = self._today()
        items = self._items(session)
        horizon = min(end, today + timedelta(days=LINK_MAX_DAYS))
        occurrences = [
            OccurrenceRef(p.id, due)
            for p in items
            for due in planned_occurrences(p, max(start, p.tracked_from), horizon)
        ]
        margin = timedelta(days=2 * LINK_MAX_DAYS)
        counted = load_counted(
            session,
            self._secret,
            text_keys=True,
            since=start - margin,
            until=end + margin,
            limit=LINK_SCAN_MAX,
        )
        if counted.truncated:
            return items, occurrences, counted, LinkResult((), (), True)
        dismissed: set[LinkKey] = set()
        linked_occurrences: set[OccurrenceRef] = set()
        linked_movements: set[int] = set()
        for item, due, movement in session.execute(
            select(m.PlannedLink.item_id, m.PlannedLink.due_on, m.PlannedLink.movement_id).where(
                live_links_condition()
            )
        ):
            linked_occurrences.add(OccurrenceRef(item, due))
            linked_movements.add(movement)
        for item, due, movement in session.execute(
            select(m.PlannedLink.item_id, m.PlannedLink.due_on, m.PlannedLink.movement_id).where(
                m.PlannedLink.status == m.PlannedLinkStatus.DISMISSED
            )
        ):
            dismissed.add((OccurrenceRef(item, due), movement))
        linked_movements |= _explained(session)
        result = find_planned_links(
            items,
            occurrences,
            counted.rows,
            counted.categories,
            dismissed=dismissed,
            linked_occurrences=linked_occurrences,
            linked_movements=linked_movements,
            pair_budget=MATCH_PAIR_BUDGET,
        )
        return items, occurrences, counted, result

    @staticmethod
    def _check_window(start: date, end: date) -> None:
        if (
            not date(1900, 1, 1) <= start <= end <= date(2200, 12, 31)
            or (end - start).days >= LINK_MAX_SPAN_DAYS  # both ends count
        ):
            raise ForecastError("E_LINK_RANGE")

    def links(
        self,
        actor: Actor,
        start: date,
        end: date,
        section: LinkSection = "proposals",
        page: int = 1,
    ) -> dict[str, Any]:
        require_viewer(actor)
        self._check_window(start, end)
        with self._factory() as session:
            items, _occurrences, _counted, result = self._link_data(session, start, end)
            names = self._names(session)
            stored = list(
                session.scalars(
                    select(m.PlannedLink)
                    .where(m.PlannedLink.due_on >= start, m.PlannedLink.due_on <= end)
                    .order_by(m.PlannedLink.due_on, m.PlannedLink.id)
                )
            )
            by_id = {p.id: p for p in items}
            applied = [x for x in stored if x.status is m.PlannedLinkStatus.APPLIED]
            dismissed = [x for x in stored if x.status is m.PlannedLinkStatus.DISMISSED]
            listed: Sequence[Any] = {
                "proposals": result.proposals,
                "ambiguous": result.ambiguous,
                "applied": applied,
                "dismissed": dismissed,
            }[section]
            total = len(listed)
            chosen = listed[(page - 1) * LINKS_PAGE_SIZE : page * LINKS_PAGE_SIZE]
            wanted: set[int] = set()
            for x in chosen:
                if section == "ambiguous":
                    wanted.update(c.movement_id for c in x.candidates)
                else:
                    wanted.add(x.movement_id)
            movements = self._movement_views(session, wanted)

        def occurrence(item_id: int, due: date) -> dict[str, Any]:
            p = by_id[item_id]
            return {
                "item_id": item_id,
                "name": names.get(item_id, ""),
                "direction": p.direction,
                "due": due,
                "expected": money(p.amount),
                "currency": p.currency,
            }

        def candidate(c: LinkProposal) -> dict[str, Any]:
            return {
                "movement_id": c.movement_id,
                "days": c.days,
                "movement": movements[c.movement_id],
            }

        rows: list[dict[str, Any]] = []
        for x in chosen:
            if section == "proposals":
                rows.append({**occurrence(x.occurrence.item_id, x.occurrence.due), **candidate(x)})
            elif section == "ambiguous":
                rows.append(
                    {
                        **occurrence(x.occurrence.item_id, x.occurrence.due),
                        "candidates": [candidate(c) for c in x.candidates],
                    }
                )
            else:
                rows.append(
                    {
                        "id": x.id,
                        **occurrence(x.item_id, x.due_on),
                        "movement_id": x.movement_id,
                        "movement": movements[x.movement_id],
                        "off_schedule": x.due_on
                        not in planned_occurrences(by_id[x.item_id], x.due_on, x.due_on),
                    }
                )
        return {
            "from": start,
            "to": end,
            "section": section,
            "page": page,
            "page_size": LINKS_PAGE_SIZE,
            "total": total,
            "counts": {
                "proposals": len(result.proposals),
                "ambiguous": len(result.ambiguous),
                "applied": len(applied),
                "dismissed": len(dismissed),
            },
            "rows": rows,
            "warnings": [W_LINK_TRUNCATED] if result.truncated else [],
        }

    @staticmethod
    def _movement_views(session: Session, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        rows = session.scalars(select(m.Movement).where(m.Movement.id.in_(sorted(ids))))
        return {
            r.id: {
                "id": r.id,
                "date": r.trade_date,
                "amount": money(r.amount),
                "currency": r.currency,
                "account_id": r.account_id,
                "description": r.description,
                "counterparty": r.counterparty,
            }
            for r in rows
        }

    def actual(self, actor: Actor, month: date) -> dict[str, Any]:
        """The month (the current one or one of the 12 before) and the mean deviation."""
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        month = month_start(month)
        if not add_months(current, -ACTUAL_MONTHS_BACK) <= month <= current:
            raise ForecastError("E_MONTH_RANGE")
        with self._factory() as session:
            items = self._items(session)
            names = self._names(session)
            currency = base_currency(session)
            fx = load_fx_series(session, currency)
            since = add_months(current, -ACTUAL_MONTHS_BACK)
            links = {
                OccurrenceRef(x.item_id, x.due_on): (x.id, x.movement_id)
                for x in session.scalars(
                    select(m.PlannedLink).where(
                        live_links_condition(),
                        m.PlannedLink.due_on >= since,
                    )
                )
            }
            counted = load_counted(
                session,
                self._secret,
                text_keys=True,
                ids=sorted(movement for _, movement in links.values()),
            )
        amounts = {r.movement_id: abs(r.amount_base) for r in counted.rows}
        with calc_context():
            lines, missing = _actual_lines(
                items, links, amounts, currency, fx, since, month_end(today), today
            )
            error = forecast_error(lines, today)
            shown = [x for x in lines if month_start(x.occurrence.due) == month]
            parts = ("planned", "actual", "diff")
            totals: dict[str, dict[str, Decimal]] = {
                k: dict.fromkeys(parts, ZERO) for k in ("income", "expense")
            }
            for x in shown:
                totals[x.direction]["planned"] += x.planned
                totals[x.direction]["actual"] += x.actual
                if x.status != "pending":  # what has not come yet is not a deviation
                    totals[x.direction]["diff"] += x.actual - x.planned
            net = {k: totals["income"][k] - totals["expense"][k] for k in parts}
            out_totals = {
                name: {
                    "planned": money(v["planned"]),
                    "actual": money(v["actual"]),
                    "diff": money(v["diff"]),
                }
                for name, v in [*totals.items(), ("net", net)]
            }
        return {
            "currency": currency,
            "month": month_text(month),
            "months": [month_text(add_months(current, -k)) for k in range(ACTUAL_MONTHS_BACK + 1)],
            "lines": [
                {
                    "item_id": x.occurrence.item_id,
                    "name": names.get(x.occurrence.item_id, ""),
                    "direction": x.direction,
                    "due": x.occurrence.due,
                    "planned": money(x.planned),
                    "actual": money(x.actual),
                    "diff": None if x.status == "pending" else money(x.actual - x.planned),
                    "status": x.status,
                    "link_id": links.get(x.occurrence, (None, None))[0],
                    "movement_id": links.get(x.occurrence, (None, None))[1],
                }
                for x in shown
            ],
            "totals": out_totals,
            "pending": sum(1 for x in shown if x.status == "pending"),
            "error_pct": percent(error),
            "warnings": [W_PLANNED_FX_MISSING] if missing else [],
        }

    # ------------------------------------------------------------------ link writes

    def _load_movements(
        self, session: Session, keys: Sequence[LinkKey]
    ) -> tuple[Counted, dict[int, CountedRow]]:
        """The counted movements of a request, loaded once."""
        counted = load_counted(
            session, self._secret, text_keys=True, ids=sorted({mid for _, mid in keys})
        )
        return counted, {r.movement_id: r for r in counted.rows}

    def _check_link(
        self,
        session: Session,
        key: LinkKey,
        loaded: tuple[Counted, dict[int, CountedRow]],
        chosen: bool = False,
    ) -> None:
        """The item, the occurrence and the movement still hold the relation of 5.8.4. A movement
        `chosen` by hand only needs the right direction and a date within SETTLE_MAX_DAYS."""
        occurrence, movement_id = key
        counted, rows = loaded
        item = planned_item_info(self._item(session, occurrence.item_id))
        row = rows.get(movement_id)
        if row is None:
            raise ForecastError("E_LINK_STALE")
        if chosen:
            if occurrence.due not in planned_occurrences(
                item, occurrence.due, occurrence.due
            ) or not _can_settle(item, occurrence.due, row):
                raise ForecastError("E_LINK_NOT_ELIGIBLE")
            return
        if (
            occurrence.due > self._today() + timedelta(days=LINK_MAX_DAYS)
            or occurrence.due not in planned_occurrences(item, occurrence.due, occurrence.due)
            or link_relation(item, occurrence.due, row, counted.categories) is None
        ):
            raise ForecastError("E_LINK_NOT_ELIGIBLE")

    @staticmethod
    def _stored(
        session: Session, occurrence: OccurrenceRef, movement_id: int, status: m.PlannedLinkStatus
    ) -> m.PlannedLink | None:
        return session.scalar(
            select(m.PlannedLink).where(
                m.PlannedLink.item_id == occurrence.item_id,
                m.PlannedLink.due_on == occurrence.due,
                m.PlannedLink.movement_id == movement_id,
                m.PlannedLink.status == status,
            )
        )

    def _apply(
        self, session: Session, keys: Sequence[LinkKey], actor: Actor, *, chosen: bool = False
    ) -> int:
        loaded = self._load_movements(session, keys)
        for key in keys:
            occurrence, movement_id = key
            clash = (m.PlannedLink.movement_id == movement_id) | (
                (m.PlannedLink.item_id == occurrence.item_id)
                & (m.PlannedLink.due_on == occurrence.due)
            )
            if session.scalar(select(m.PlannedLink.id).where(live_links_condition(), clash)):
                raise ForecastError("E_LINK_STALE")
            # A link whose movement no longer counts gives way to the new one.
            for dead in session.scalars(
                select(m.PlannedLink).where(
                    m.PlannedLink.status == m.PlannedLinkStatus.APPLIED, clash
                )
            ):
                session.delete(dead)
            session.flush()
            if session.scalar(
                select(m.LoanPaymentLink.id).where(
                    m.LoanPaymentLink.movement_id == movement_id,
                    m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                )
            ) or session.get(m.AdvanceItem, movement_id):
                raise ForecastError("E_LINK_NOT_ELIGIBLE")
            self._check_link(session, key, loaded, chosen)
            previous = self._stored(session, occurrence, movement_id, m.PlannedLinkStatus.DISMISSED)
            if previous is not None:
                session.delete(previous)
            session.add(_new_link(key, m.PlannedLinkStatus.APPLIED, actor))
            session.flush()
        write_audit(
            session.connection(),
            AuditAction.FORECAST_LINK_APPLY,
            detail={"links": len(keys)},
            actor=actor,
        )
        return len(keys)

    def apply_links(self, keys: Sequence[LinkKey], actor: Actor) -> int:
        """All or nothing, at most 500."""
        require_admin(actor)
        if not 1 <= len(keys) <= MAX_LINKS_PER_REQUEST:
            raise ForecastError("E_LINK_NOT_ELIGIBLE")
        with acting_as(actor), self._factory.begin() as session:
            return self._apply(session, keys, actor)

    def settle_options(self, item_id: int, due: date, actor: Actor) -> dict[str, Any]:
        """The movements that may be the planned date `due`, already received or paid, for the
        administrator to choose one: the closest amounts first."""
        require_admin(actor)
        window = timedelta(days=SETTLE_MAX_DAYS)
        with self._factory() as session:
            row = self._item(session, item_id)
            item = planned_item_info(row)
            self._check_window(due, due)
            if not planned_occurrences(item, due, due):
                raise ForecastError("E_LINK_NOT_ELIGIBLE")
            link_id, current = session.execute(
                select(m.PlannedLink.id, m.PlannedLink.movement_id).where(
                    live_links_condition(),
                    m.PlannedLink.item_id == item_id,
                    m.PlannedLink.due_on == due,
                )
            ).one_or_none() or (None, None)
            counted = load_counted(
                session,
                self._secret,
                text_keys=True,
                since=due - window,
                until=min(due + window, self._today()),
                limit=LINK_SCAN_MAX,
            )
            taken = set(applied_links(session)) | _explained(session)
            found = [
                r for r in counted.rows if r.movement_id not in taken and _can_settle(item, due, r)
            ]
            with calc_context():
                found.sort(
                    key=lambda r: (
                        r.currency != item.currency,
                        abs(abs(r.amount) - item.amount),
                        abs((r.on - due).days),
                        r.movement_id,
                    )
                )
            shown = [r.movement_id for r in found[:SETTLE_SHOWN]]
            views = self._movement_views(session, [*shown, *([current] if current else [])])
        return {
            "item_id": item_id,
            "name": row.name,
            "direction": item.direction,
            "due": due,
            "expected": money(item.amount),
            "currency": item.currency,
            "days": SETTLE_MAX_DAYS,
            "linked": views[current] if current else None,
            "link_id": link_id,
            "movements": [views[i] for i in shown],
            "more": len(found) > SETTLE_SHOWN,
            "warnings": [W_LINK_TRUNCATED] if counted.truncated else [],
        }

    def settle(self, key: LinkKey, actor: Actor) -> int:
        """«Already received / paid»: link the movement the administrator chose."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            return self._apply(session, [key], actor, chosen=True)

    def apply_all(self, start: date, end: date, actor: Actor) -> int:
        """The unambiguous proposals of the window (at most 500), computed inside the write."""
        require_admin(actor)
        self._check_window(start, end)
        with acting_as(actor), self._factory.begin() as session:
            _items, _occurrences, _counted, result = self._link_data(session, start, end)
            keys = [(p.occurrence, p.movement_id) for p in result.proposals[:MAX_LINKS_PER_REQUEST]]
            return self._apply(session, keys, actor) if keys else 0

    def dismiss_link(self, key: LinkKey, actor: Actor) -> None:
        require_admin(actor)
        occurrence, movement_id = key
        with acting_as(actor), self._factory.begin() as session:
            if self._stored(session, occurrence, movement_id, m.PlannedLinkStatus.DISMISSED):
                return
            if self._stored(session, occurrence, movement_id, m.PlannedLinkStatus.APPLIED):
                raise ForecastError("E_LINK_STALE")
            self._check_link(session, key, self._load_movements(session, [key]))
            row = _new_link(key, m.PlannedLinkStatus.DISMISSED, actor)
            session.add(row)
            session.flush()
            write_audit(
                session.connection(),
                AuditAction.FORECAST_LINK_DISMISS,
                object_type="planned_link",
                object_id=row.id,
                actor=actor,
            )

    @staticmethod
    def _link(session: Session, link_id: int, status: m.PlannedLinkStatus) -> m.PlannedLink:
        row = session.get(m.PlannedLink, link_id)
        if row is None or row.status is not status:
            raise ForecastError("E_LINK_NOT_FOUND")
        return row

    def undo_link(self, link_id: int, actor: Actor) -> None:
        """Remove an applied link and leave the pair dismissed."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._link(session, link_id, m.PlannedLinkStatus.APPLIED)
            occurrence = OccurrenceRef(row.item_id, row.due_on)
            movement_id = row.movement_id
            session.delete(row)
            session.flush()
            if not self._stored(session, occurrence, movement_id, m.PlannedLinkStatus.DISMISSED):
                session.add(
                    _new_link((occurrence, movement_id), m.PlannedLinkStatus.DISMISSED, actor)
                )
            write_audit(
                session.connection(),
                AuditAction.FORECAST_LINK_UNDO,
                object_type="planned_link",
                object_id=link_id,
                actor=actor,
            )

    def restore_link(self, link_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            session.delete(self._link(session, link_id, m.PlannedLinkStatus.DISMISSED))
            write_audit(
                session.connection(),
                AuditAction.FORECAST_LINK_RESTORE,
                object_type="planned_link",
                object_id=link_id,
                actor=actor,
            )


def _explained(session: Session) -> set[int]:
    """The movements that are a loan payment (5.13.7) or part of an advance (16.3.10)."""
    return {*load_splits(session).loans, *session.scalars(select(m.AdvanceItem.movement_id))}


def _new_link(key: LinkKey, status: m.PlannedLinkStatus, actor: Actor) -> m.PlannedLink:
    occurrence, movement_id = key
    return m.PlannedLink(
        item_id=occurrence.item_id,
        due_on=occurrence.due,
        movement_id=movement_id,
        status=status,
        created_by=actor_text(actor),
    )


def _can_settle(item: PlannedItemInfo, due: date, row: CountedRow) -> bool:
    """Whether a movement chosen by hand can be that planned date."""
    direction = "income" if row.amount > 0 else "expense"
    return (
        row.amount != 0
        and direction == item.direction
        and abs((row.on - due).days) <= SETTLE_MAX_DAYS
    )


def _actual_lines(
    items: Sequence[PlannedItemInfo],
    links: Mapping[OccurrenceRef, tuple[int, int]],
    amounts: Mapping[int, Decimal],
    base: str,
    fx: FxSeries,
    start: date,
    end: date,
    today: date,
) -> tuple[list[ActualLine], bool]:
    """One line per occurrence in [start, end] from `tracked_from`; planned at the rate of its
    date (an occurrence without a rate is left out and reported)."""
    lines: list[ActualLine] = []
    missing = False
    for p in items:
        for due in planned_occurrences(p, max(start, p.tracked_from), end):
            planned = p.amount
            if p.currency != base:
                try:
                    planned *= fx.to_base(p.currency, min(due, today))[1]
                except FxMissing:
                    missing = True
                    continue
            ref = OccurrenceRef(p.id, due)
            found = links.get(ref)
            actual = ZERO if found is None else amounts.get(found[1], ZERO)
            lines.append(
                ActualLine(
                    ref,
                    p.direction,
                    planned,
                    actual,
                    occurrence_status(due, today, found is not None),
                )
            )
    lines.sort(key=lambda x: (x.occurrence.due, x.direction != "income", x.occurrence.item_id))
    return lines, missing
