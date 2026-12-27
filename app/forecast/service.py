"""Forecast of income and expenses: planned items, scenarios, calendar, recurring proposals and
planned against real (SPEC 5.8, 5.12, 8.4 ter).

Reading needs `viewer`, writing `admin`; `guest` gets ``PermissionError("E_FORBIDDEN")`` from
every method. Every write runs in one ``BEGIN IMMEDIATE`` transaction that revalidates what the
screen showed. Nothing here changes a movement. Errors carry closed codes only, and the audit
rows only ids and counts.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.categories import Categories
from app.cashflow.counted import Counted, live_links_condition, load_counted, with_settled
from app.cashflow.errors import CashflowDomainError
from app.cashflow.suggestions import Suggestions, Trained
from app.core.calc.cashflow import (
    add_months,
    month_end,
    month_start,
    planned_in_base_lenient,
    planned_occurrences,
)
from app.core.calc.forecast import (
    CALENDAR_DAYS,
    LINK_MAX_DAYS,
    LINK_MAX_SPAN_DAYS,
    LINK_SCAN_MAX,
    RECUR_SCAN_MAX,
    UNPLANNED_WINDOW,
    LoanSource,
    PlannedItemsSource,
    covered_movements,
    project_scenarios,
    unplanned_average,
)
from app.core.calc.fx_gaps import tolerant_calculator
from app.core.calc.model import (
    CountedRow,
    Direction,
    FxMissing,
    FxSeries,
    GroupKey,
    PlannedItemInfo,
)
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
from app.core.calc.recurring import RecurringProposal, covered_groups, detect_recurring
from app.core.roles import require_admin, require_viewer
from app.core.suggest import significant_words
from app.core.textcheck import PlainText
from app.core.types import Actor, Scope, ScopeKind
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.db.generation_cache import GenerationCache
from app.db.repository import (
    SqlLedgerRepository,
    base_currency,
    liquidity_horizon_months,
    load_fx_series,
    planned_item_info,
)
from app.forecast.present import money, month_text, percent
from app.wealth.distinct import distinct_pairs, forget_distinct, set_distinct
from app.wealth.forecast import (
    ForecastLoans,
    forecast_loans,
    liquidity_with_loans,
)
from app.wealth.loans import W_LOAN_PLANNED_DUPLICATE
from app.wealth.splits import load_splits

MAX_ITEMS: Final = 500
MAX_LINKS_PER_REQUEST: Final = 500
LINKS_PAGE_SIZE: Final = 50
ACTUAL_MONTHS_BACK: Final = 12
PAST_DAYS: Final = 31
# «Already received / paid»: how far from its date the movement can be, and how many are offered
SETTLE_MAX_DAYS: Final = 62
SETTLE_SHOWN: Final = 50
MAX_DATE_YEARS: Final = 50
ZERO = Decimal(0)

W_PLANNED_FX_MISSING: Final = "W_PLANNED_FX_MISSING"
W_FORECAST_SHORT_HISTORY: Final = "W_FORECAST_SHORT_HISTORY"
W_RECUR_TRUNCATED: Final = "W_RECUR_TRUNCATED"
W_LINK_TRUNCATED: Final = "W_LINK_TRUNCATED"

ProposalSection = Literal["proposals", "dismissed"]
LinkSection = Literal["proposals", "ambiguous", "applied", "dismissed"]
Group = tuple[Direction, GroupKey]
LinkKey = tuple[OccurrenceRef, int]


class ForecastError(CashflowDomainError):
    """A refused forecast request; `code` is a closed ``E_*`` code."""


class PlannedItemInput(BaseModel):
    """The editable columns of `planned_item` (`tracked_from`, `origin` and `counterparty_key`
    are set by the service)."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)

    direction: Direction
    name: PlainText = Field(min_length=1, max_length=80)
    amount: Decimal = Field(gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4)
    amount_kind: Literal["fixed", "variable"] = "fixed"
    amount_min: Decimal | None = Field(
        default=None, ge=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4
    )
    amount_max: Decimal | None = Field(
        default=None, gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4
    )
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    category_id: int | None = Field(default=None, ge=1, le=2**62)
    account_id: int | None = Field(default=None, ge=1, le=2**62)
    holder_id: int | None = Field(default=None, ge=1, le=2**62)
    first_due: date
    recurrence: Literal["none", "monthly", "quarterly", "semiannual", "yearly", "months"]
    months: list[int] | None = Field(default=None, max_length=12)
    until: date | None = None
    active: bool = True

    @field_validator("months", mode="before")
    @classmethod
    def _split_months(cls, value: object) -> object:
        """A form sends one value per box, or the canonical text `6,12`."""
        if isinstance(value, str):
            if len(value) > 40:
                raise ValueError("months")
            return [part.strip() for part in value.split(",")]
        if isinstance(value, int) and not isinstance(value, bool):
            return [value]
        return value

    @model_validator(mode="after")
    def _canonical_months(self) -> PlannedItemInput:
        if self.months is not None:
            if any(not 1 <= x <= 12 for x in self.months) or len(set(self.months)) != len(
                self.months
            ):
                raise ValueError("months")
            self.months = sorted(self.months) or None
        return self


def _plus_years(d: date, years: int) -> date:
    return add_months(d, 12 * years)


class ForecastService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
        suggestions: Suggestions | None = None,
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._suggestions = suggestions
        self._repo = SqlLedgerRepository(factory)
        self._today = today or local_today_factory(factory)
        self._categories = Categories(factory)
        self._scenarios: GenerationCache[date, dict[str, Any]] = GenerationCache(2)

    # ------------------------------------------------------------------ shared reads

    def _category_names(self, actor: Actor, locale: str) -> dict[int, str]:
        """Full names («Housing › Other»): here a category is always named out of its tree."""
        tree = self._categories.tree(actor, locale, include_archived=True)
        return {c.id: c.full_name for c in tree}

    def _items(self, session: Session) -> list[PlannedItemInfo]:
        return self._repo.load_planned_items(session=session)

    @staticmethod
    def _names(session: Session) -> dict[int, str]:
        rows = session.execute(select(m.PlannedItem.id, m.PlannedItem.name))
        return {i: n for i, n in rows}

    @staticmethod
    def _applied(session: Session) -> dict[int, int]:
        """movement_id -> item_id of the applied links whose movement still counts."""
        rows = session.execute(
            select(m.PlannedLink.movement_id, m.PlannedLink.item_id).where(live_links_condition())
        )
        return {movement: item for movement, item in rows}

    # ------------------------------------------------------------------ items

    def items(self, actor: Actor, *, locale: str = "es") -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        categories = self._category_names(actor, locale)
        with self._factory() as session:
            accounts = {i: n for i, n in session.execute(select(m.Account.id, m.Account.name))}
            holders = {i: n for i, n in session.execute(select(m.Holder.id, m.Holder.display_name))}
            rows = list(session.scalars(select(m.PlannedItem).order_by(m.PlannedItem.id)))
            currency = base_currency(session)
            loans = forecast_loans(session, today)
            distinct: dict[int, list[dict[str, Any]]] = {}
            for loan_id, item_id in sorted(distinct_pairs(session)):
                if loan_id in loans.rows:
                    distinct.setdefault(item_id, []).append(
                        {"loan_id": loan_id, "loan_name": loans.rows[loan_id].name}
                    )
        out = []
        for row in rows:
            info = planned_item_info(row)
            upcoming = planned_occurrences(info, today, _plus_years(today, MAX_DATE_YEARS))
            out.append(
                {
                    "id": row.id,
                    "direction": row.direction.value,
                    "name": row.name,
                    "amount": money(row.amount),
                    "amount_kind": row.amount_kind.value,
                    "amount_min": money(row.amount_min),
                    "amount_max": money(row.amount_max),
                    "currency": row.currency,
                    "recurrence": row.recurrence.value,
                    "months": sorted(info.months),
                    "first_due": row.first_due,
                    "until": row.until,
                    "next_due": upcoming[0] if upcoming else None,
                    "category_id": row.category_id,
                    "category_name": categories.get(row.category_id or 0),
                    "account_id": row.account_id,
                    "account_name": accounts.get(row.account_id or 0),
                    "holder_id": row.holder_id,
                    "holder_name": holders.get(row.holder_id or 0),
                    "origin": row.origin.value,
                    "tracked_from": row.tracked_from,
                    "active": row.active,
                    # loans whose payment the user said is another expense
                    "distinct_loans": distinct.get(row.id, []),
                }
            )
        return {"currency": currency, "items": out, "loan_duplicates": _duplicates(loans)}

    # ------------------------------------------------------------------ scenarios

    def scenarios(self, actor: Actor) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        return self._scenarios.get(today, lambda: self._project(today))

    def _project(self, today: date) -> dict[str, Any]:
        with self._factory() as session:
            ledger = self._repo.load(today, session=session)
            items = self._items(session)
            horizon = liquidity_horizon_months(session)
            counted = load_counted(
                session,
                self._secret,
                text_keys=True,
                since=add_months(month_start(today), -UNPLANNED_WINDOW),
                until=month_end(today),
            )
            linked = self._applied(session)
            loans = forecast_loans(session, today)
            items = with_settled(session, items, today)
            to_link = self._received_early(session, today)
            paid = load_splits(session).loans
            found = liquidity_with_loans(
                session, ledger, tolerant_calculator(ledger)[1], items, loans, today, horizon
            )
        figures = found.figures
        with calc_context():
            converted, skipped = planned_in_base_lenient(
                items, ledger.base_currency, ledger.fx, today
            )
            covered = covered_movements(
                counted.rows, converted, linked, counted.categories, today, horizon_months=horizon
            )
            covered |= paid  # a linked loan payment is never counted twice (5.8.5)
            average = unplanned_average(counted.rows, covered, today, counted.first_month)
            points = project_scenarios(
                figures.liquidity,
                [PlannedItemsSource(converted), found.loans, found.deposits],
                average,
                today,
                horizon,
                liquidity_cash=found.cash,
            )
            coverage = figures.coverage
        warnings = []
        if skipped or found.loans.fx_missing:
            warnings.append(W_PLANNED_FX_MISSING)
        if loans.duplicated:
            warnings.append(W_LOAN_PLANNED_DUPLICATE)
        if average is None:
            warnings.append(W_FORECAST_SHORT_HISTORY)
        band = average is not None and any(
            p.income_low != p.income_high or p.expense_low != p.expense_high for p in points
        )
        return {
            "currency": ledger.base_currency,
            "liquidity": money(figures.liquidity),
            "planned_expenses_horizon": money(figures.planned_total),
            "coverage": money(coverage),
            "horizon_months": horizon,
            "unplanned": None
            if average is None
            else {
                "months": average.months,
                "income": money(average.income),
                "expense": money(average.expense),
            },
            "points": [
                {
                    "month": month_text(p.month),
                    "income": money(p.income),
                    "expense": money(p.expense),
                    "income_low": money(p.income_low),
                    "income_high": money(p.income_high),
                    "expense_low": money(p.expense_low),
                    "expense_high": money(p.expense_high),
                    "deposits": money(p.deposits),
                    "conservative": money(p.conservative),
                    "planned": money(p.planned),
                    "estimated": money(p.estimated),
                    "estimated_low": money(p.estimated_low),
                    "estimated_high": money(p.estimated_high),
                }
                for p in points
            ],
            "band": band,
            "warnings": warnings,
            "loan_duplicates": _duplicates(loans),
            "to_link": to_link,
        }

    def _received_early(self, session: Session, today: date) -> int:
        """Dates of today and the next days with a movement that looks like theirs and is not
        linked yet: until it is, the money counts in the balance and as planned."""
        end = today + timedelta(days=LINK_MAX_DAYS)
        _items, _occurrences, counted, result = self._link_data(session, today, end)
        arrived = {r.movement_id for r in counted.rows if r.on <= today}
        return sum(1 for p in result.proposals if p.movement_id in arrived) + sum(
            1 for a in result.ambiguous if any(c.movement_id in arrived for c in a.candidates)
        )

    # ------------------------------------------------------------------ calendar

    def calendar(self, actor: Actor) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        end = today + timedelta(days=CALENDAR_DAYS - 1)
        with self._factory() as session:
            deposits = list(
                session.execute(
                    select(m.Account.id, m.Account.name, m.Account.maturity_on)
                    .where(
                        m.Account.type == m.AccountType.TERM_DEPOSIT,
                        m.Account.archived_at.is_(None),
                        m.Account.maturity_on >= today,
                        m.Account.maturity_on <= end,
                    )
                    .order_by(m.Account.id)
                )
            )
            # only the deposits are valued; without any, the ledger gives the currency and rates
            ledger = self._repo.load(today, frozenset(d[0] for d in deposits), session=session)
            items = self._items(session)
            names = self._names(session)
            links = {
                (item, due)
                for item, due in session.execute(
                    select(m.PlannedLink.item_id, m.PlannedLink.due_on).where(
                        live_links_condition()
                    )
                )
            }
            loans = forecast_loans(session, today)
            items = with_settled(session, items, today)
        days: dict[date, list[dict[str, Any]]] = {}
        past: list[dict[str, Any]] = []
        totals: dict[str, Decimal] = {"income": ZERO, "expense": ZERO, "deposits": ZERO}
        with calc_context():
            converted, skipped = planned_in_base_lenient(
                items, ledger.base_currency, ledger.fx, today
            )

            def event(p: PlannedItemInfo) -> dict[str, Any]:
                return {
                    "source": "planned",
                    "ref": p.id,
                    "kind": p.direction,
                    "name": names.get(p.id, ""),
                    "expected": money(p.amount),
                    "low": money(p.amount if p.amount_min is None else p.amount_min),
                    "high": money(p.amount if p.amount_max is None else p.amount_max),
                    "account_id": p.account_id,
                }

            for p in converted:
                for due in planned_occurrences(p, today, end):
                    # already in the balance: shown, but it is not money to come
                    settled = due in p.settled
                    days.setdefault(due, []).append({**event(p), "settled": settled})
                    if not settled:
                        totals[p.direction] += p.amount
                before = today - timedelta(days=1)
                for due in planned_occurrences(p, today - timedelta(days=PAST_DAYS), before):
                    if due >= p.tracked_from and (p.id, due) not in links:
                        past.append(
                            {
                                "date": due,
                                **event(p),
                                "status": occurrence_status(due, today, False),
                            }
                        )
            source = LoanSource(loans.schedules, ledger.base_currency, ledger.fx, today, loans.paid)
            for o in source.occurrences(today, end):
                row = loans.rows[o.ref]
                totals["expense"] += o.expected
                days.setdefault(o.due, []).append(
                    {
                        "source": "loan",
                        "ref": o.ref,
                        "kind": "loan_payment",
                        "name": row.name,
                        "expected": money(o.expected),
                        "low": money(o.low),
                        "high": money(o.high),
                        "account_id": row.charge_account_id,
                    }
                )
            source_missing = False
            if deposits:
                _ledger, calc, gaps = tolerant_calculator(ledger)
                for account_id, name, matures_on in deposits:
                    if matures_on is None:  # pragma: no cover - excluded by the query
                        continue
                    if account_id in gaps.account_ids:
                        source_missing = True
                        continue
                    amount = calc.value(Scope(ScopeKind.ACCOUNT, account_id), today)
                    totals["deposits"] += amount
                    value = money(amount)
                    days.setdefault(matures_on, []).append(
                        {
                            "source": "deposit",
                            "ref": account_id,
                            "kind": "deposit_maturity",
                            "name": name,
                            "expected": value,
                            "low": value,
                            "high": value,
                            "account_id": account_id,
                        }
                    )
        past.sort(key=lambda e: (e["date"], e["ref"]))
        return {
            "currency": ledger.base_currency,
            "start": today,
            "end": end,
            "past": past,
            "days": [{"date": d, "events": days[d]} for d in sorted(days)],
            "totals": {k: money(v) for k, v in totals.items()},
            "warnings": [W_PLANNED_FX_MISSING]
            if skipped or source.fx_missing or source_missing
            else [],
        }

    # ------------------------------------------------------------------ recurring proposals

    def _detect(
        self, session: Session, today: date
    ) -> tuple[list[RecurringProposal], Counted, bool]:
        """(proposals, rows of the 24 months, truncated); dismissals and covered excluded."""
        ref = add_months(month_start(today), -1)
        since, until = add_months(ref, -23), month_end(ref)
        counted = load_counted(
            session, self._secret, text_keys=True, since=since, until=until, limit=RECUR_SCAN_MAX
        )
        if counted.truncated:
            return [], counted, True
        items = self._items(session)
        linked = self._applied(session)
        paid = load_splits(session).by_movement
        if paid:  # loan payments are never proposed as recurring (5.8.5)
            counted = replace(counted, rows=[r for r in counted.rows if r.movement_id not in paid])
        excluded: set[Group] = set(
            covered_groups(
                counted.rows,
                items,
                linked,
                counted.categories,
                today,
                liquidity_horizon_months(session),
            )
        )
        for direction, kind, key in session.execute(
            select(
                m.ForecastDismissal.direction,
                m.ForecastDismissal.group_kind,
                m.ForecastDismissal.group_key,
            )
        ):
            excluded.add((direction.value, (kind.value, key)))
        # A category group whose sign is not that of its category (refunds) cannot become an
        # item (E_PLANNED_CATEGORY_KIND), so it is never proposed.
        for cid, info in counted.categories.items():
            if info.kind in ("income", "expense"):
                other: Direction = "expense" if info.kind == "income" else "income"
                excluded.add((other, ("category", str(cid))))
        found = detect_recurring(counted.rows, ref, today, excluded=excluded)
        return found, counted, False

    def proposals(
        self, actor: Actor, section: ProposalSection = "proposals", *, locale: str = "es"
    ) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        names = self._category_names(actor, locale)
        warnings: list[str] = []
        shown: list[dict[str, Any]] = []
        dismissed: list[dict[str, Any]] = []
        with self._factory() as session:
            currency = base_currency(session)
            if section == "proposals":
                found, counted, truncated = self._detect(session, today)
                if truncated:
                    warnings.append(W_RECUR_TRUNCATED)
                by_id = {r.movement_id: r for r in counted.rows}
                model = (
                    self._suggestions.model(session)
                    if found and self._suggestions is not None
                    else None
                )
                for p in found:
                    direction, (kind, key) = p.direction, p.group
                    rows = [by_id[i] for i in p.movement_ids]
                    category, confidence = _proposed_category(p, rows, counted, model)
                    name = (
                        _group_name(key, rows[-1], counted)
                        if kind == "counterparty"
                        # it becomes the name of the item: at most 80 characters
                        else names.get(int(key), "")[-80:]
                    )
                    shown.append(
                        {
                            "direction": direction,
                            "group_kind": kind,
                            "group_key": key,
                            "name": name,
                            "recurrence": p.recurrence,
                            "months": sorted(p.months),
                            "rule": rule_text(p),
                            "expected": money(p.expected),
                            "amount_min": money(p.amount_min),
                            "amount_max": money(p.amount_max),
                            "amount_kind": "fixed" if p.fixed else "variable",
                            "currency": p.currency or currency,
                            "first_due": p.first_due,
                            "category_id": category,
                            "category_name": names.get(category or 0),
                            # None: the category its movements already have, or none
                            "category_percent": confidence,
                            "count": len(rows),
                            "movements": [
                                {
                                    "id": r.movement_id,
                                    "date": r.on,
                                    "amount": money(r.amount),
                                    "currency": r.currency,
                                    "account_id": r.account_id,
                                }
                                for r in rows
                            ],
                            "href": "/movements?"
                            + "&".join(
                                [
                                    f"from={rows[0].on.isoformat()}",
                                    f"to={rows[-1].on.isoformat()}",
                                    "counted=1",
                                    f"cp={key}&side={direction}"
                                    if kind == "counterparty"
                                    else f"category={key}",
                                ]
                            ),
                        }
                    )
            else:
                rows_d = list(
                    session.scalars(select(m.ForecastDismissal).order_by(m.ForecastDismissal.id))
                )
                labels: dict[str, str] = {}
                if any(d.group_kind is m.GroupKind.COUNTERPARTY for d in rows_d):
                    # The window of the detection: an older group is listed without label.
                    ref = add_months(month_start(today), -1)
                    counted = load_counted(
                        session,
                        self._secret,
                        text_keys=True,
                        since=add_months(ref, -23),
                        until=month_end(ref),
                        limit=RECUR_SCAN_MAX,
                    )
                    for r in counted.rows:
                        if r.cp_key is not None and r.cp_key not in labels:
                            labels[r.cp_key] = counted.texts[r.movement_id][0] or ""
                        if r.text_key is not None and r.text_key not in labels:
                            labels[r.text_key] = _group_name(r.text_key, r, counted)
                for d in rows_d:
                    label = (
                        labels.get(d.group_key, "")
                        if d.group_kind is m.GroupKind.COUNTERPARTY
                        else names.get(int(d.group_key), "")
                    )
                    dismissed.append(
                        {
                            "id": d.id,
                            "direction": d.direction.value,
                            "group_kind": d.group_kind.value,
                            "group_key": d.group_key,
                            "label": label,
                            "created_at": d.created_at,
                        }
                    )
        return {
            "section": section,
            "currency": currency,
            "proposals": shown,
            "dismissed": dismissed,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------ item writes

    def _check_input(self, session: Session, data: PlannedItemInput) -> dict[str, Any]:
        """The application rules of SPEC 4.2; returns the column values."""
        if data.amount_kind == "fixed":
            if data.amount_min is not None or data.amount_max is not None:
                raise ForecastError("E_PLANNED_RANGE")
        elif (data.amount_min is not None and data.amount_min > data.amount) or (
            data.amount_max is not None and data.amount_max < data.amount
        ):
            raise ForecastError("E_PLANNED_RANGE")
        if (data.recurrence == "months") != (data.months is not None) or (
            data.months is not None and data.first_due.month not in data.months
        ):
            raise ForecastError("E_PLANNED_MONTHS")
        limit = _plus_years(self._today(), MAX_DATE_YEARS)
        if not date(1900, 1, 1) <= data.first_due <= limit or (
            data.until is not None and not data.first_due <= data.until <= limit
        ):
            raise ForecastError("E_PLANNED_DATE")
        if data.category_id is not None:
            category = session.get(m.Category, data.category_id)
            if category is None:
                raise ForecastError("E_CATEGORY_NOT_FOUND")
            if category.kind.value != data.direction or category.archived_at is not None:
                raise ForecastError("E_PLANNED_CATEGORY_KIND")
        if data.account_id is not None:
            account = session.get(m.Account, data.account_id)
            if account is None or not account.track_cashflow:
                raise ForecastError("E_PLANNED_ACCOUNT")
        if data.holder_id is not None and session.get(m.Holder, data.holder_id) is None:
            raise ForecastError("E_HOLDER_NOT_FOUND")
        values = data.model_dump()
        values["direction"] = m.PlannedDirection(data.direction)
        values["amount_kind"] = m.AmountKind(data.amount_kind)
        values["recurrence"] = m.Recurrence(data.recurrence)
        values["months"] = None if data.months is None else ",".join(map(str, data.months))
        return values

    def _new_item(
        self,
        session: Session,
        data: PlannedItemInput,
        origin: m.PlannedOrigin,
        counterparty_key: str | None,
    ) -> int:
        values = self._check_input(session, data)
        count = session.scalar(select(func.count()).select_from(m.PlannedItem)) or 0
        if count >= MAX_ITEMS:
            raise ForecastError("E_PLANNED_LIMIT")
        row = m.PlannedItem(
            **values,
            tracked_from=self._today(),
            origin=origin,
            counterparty_key=counterparty_key,
        )
        session.add(row)
        session.flush()
        return row.id

    def create_item(self, data: PlannedItemInput, actor: Actor) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            return self._new_item(session, data, m.PlannedOrigin.MANUAL, None)

    @staticmethod
    def _item(session: Session, item_id: int) -> m.PlannedItem:
        row = session.get(m.PlannedItem, item_id)
        if row is None:
            raise ForecastError("E_PLANNED_NOT_FOUND")
        return row

    def update_item(self, item_id: int, data: PlannedItemInput, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._item(session, item_id)
            if row.direction.value != data.direction and session.scalar(
                select(m.PlannedLink.id)
                .where(
                    m.PlannedLink.item_id == item_id,
                    m.PlannedLink.status == m.PlannedLinkStatus.APPLIED,
                )
                .limit(1)
            ):
                raise ForecastError("E_ITEM_HAS_LINKS")
            for key, value in self._check_input(session, data).items():
                setattr(row, key, value)

    def delete_item(self, item_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            session.delete(self._item(session, item_id))
            forget_distinct(session)

    def deactivate_item(self, item_id: int, actor: Actor) -> None:
        """Out of the forecast, keeping the item and its links."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._item(session, item_id).active = False

    def set_loan_distinct(self, loan_id: int, item_id: int, distinct: bool, actor: Actor) -> None:
        """«They are different expenses»: stop warning that the item repeats the payment."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._item(session, item_id)
            if session.get(m.Loan, loan_id) is None:
                raise ForecastError("E_LOAN_NOT_FOUND")
            set_distinct(session, loan_id, item_id, distinct)

    def accept_proposal(self, group: Group, rule: str, data: PlannedItemInput, actor: Actor) -> int:
        """`rule` is that of the proposal the administrator saw (`rule_text`)."""
        require_admin(actor)
        direction, (kind, key) = group
        with acting_as(actor), self._factory.begin() as session:
            found, _counted, _truncated = self._detect(session, self._today())
            if data.direction != direction or not any(
                p.direction == direction and p.group == (kind, key) and rule_text(p) == rule
                for p in found
            ):
                raise ForecastError("E_PROPOSAL_STALE")
            item_id = self._new_item(
                session,
                data,
                m.PlannedOrigin.DETECTED,
                key if kind == "counterparty" else None,
            )
            write_audit(
                session.connection(),
                AuditAction.FORECAST_PROPOSAL_ACCEPT,
                object_type="planned_item",
                object_id=item_id,
                actor=actor,
            )
            return item_id

    def dismiss_proposal(self, group: Group, actor: Actor) -> None:
        """Idempotent; only a group that is proposed (or already dismissed) is stored."""
        require_admin(actor)
        direction, (kind, key) = group
        with acting_as(actor), self._factory.begin() as session:
            existing = session.scalar(
                select(m.ForecastDismissal.id).where(
                    m.ForecastDismissal.direction == m.PlannedDirection(direction),
                    m.ForecastDismissal.group_kind == m.GroupKind(kind),
                    m.ForecastDismissal.group_key == key,
                )
            )
            if existing is not None:
                return
            found, _counted, _truncated = self._detect(session, self._today())
            if not any(p.direction == direction and p.group == (kind, key) for p in found):
                raise ForecastError("E_PROPOSAL_NOT_FOUND")
            row = m.ForecastDismissal(
                direction=m.PlannedDirection(direction),
                group_kind=m.GroupKind(kind),
                group_key=key,
                created_by=_actor_text(actor),
            )
            session.add(row)
            session.flush()
            write_audit(
                session.connection(),
                AuditAction.FORECAST_PROPOSAL_DISMISS,
                object_type="forecast_dismissal",
                object_id=row.id,
                actor=actor,
            )

    def restore_proposal(self, dismissal_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.ForecastDismissal, dismissal_id)
            if row is None:
                raise ForecastError("E_PROPOSAL_NOT_FOUND")
            session.delete(row)
            write_audit(
                session.connection(),
                AuditAction.FORECAST_PROPOSAL_RESTORE,
                object_type="forecast_dismissal",
                object_id=dismissal_id,
                actor=actor,
            )

    # ------------------------------------------------------------------ planned against real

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
        linked_movements |= set(load_splits(session).loans)  # loan payments (5.13.7)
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
            ):
                raise ForecastError("E_LINK_NOT_ELIGIBLE")
            self._check_link(session, key, loaded, chosen)
            previous = self._stored(session, occurrence, movement_id, m.PlannedLinkStatus.DISMISSED)
            if previous is not None:
                session.delete(previous)
            session.add(
                m.PlannedLink(
                    item_id=occurrence.item_id,
                    due_on=occurrence.due,
                    movement_id=movement_id,
                    status=m.PlannedLinkStatus.APPLIED,
                    created_by=_actor_text(actor),
                )
            )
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
            taken = set(self._applied(session)) | set(load_splits(session).loans)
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
            row = m.PlannedLink(
                item_id=occurrence.item_id,
                due_on=occurrence.due,
                movement_id=movement_id,
                status=m.PlannedLinkStatus.DISMISSED,
                created_by=_actor_text(actor),
            )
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
                    m.PlannedLink(
                        item_id=occurrence.item_id,
                        due_on=occurrence.due,
                        movement_id=movement_id,
                        status=m.PlannedLinkStatus.DISMISSED,
                        created_by=_actor_text(actor),
                    )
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


def _can_settle(item: PlannedItemInfo, due: date, row: CountedRow) -> bool:
    """Whether a movement chosen by hand can be that planned date."""
    direction = "income" if row.amount > 0 else "expense"
    return (
        row.amount != 0
        and direction == item.direction
        and abs((row.on - due).days) <= SETTLE_MAX_DAYS
    )


def _duplicates(loans: ForecastLoans) -> list[dict[str, Any]]:
    return [asdict(x) for x in loans.duplicates]


def _group_name(key: str, row: CountedRow, counted: Counted) -> str:
    """The counterparty of a group, or for a group by text (without one, or with a reference in
    it) its words without numbers."""
    party, concept = counted.texts[row.movement_id]
    if row.cp_key == key:
        return (party or "")[:80]
    return " ".join(significant_words(party) or significant_words(concept)).upper()[:80]


def _proposed_category(
    p: RecurringProposal,
    rows: Sequence[CountedRow],
    counted: Counted,
    model: Trained | None,
) -> tuple[int | None, int | None]:
    """(category, confidence %) of a proposal: the one its categorised movements agree on, else
    the learned suggestion for its latest movement. Only of the kind of the proposal."""
    kinds = counted.categories
    used = {r.category_id for r in rows if r.category_id is not None}
    if len(used) == 1:
        category = next(iter(used))
        info = None if category is None else kinds.get(category)
        if info is not None and info.kind == p.direction:
            return category, None
    if used or model is None:  # categorised in several ways: the user decides
        return None, None
    last = rows[-1]
    party, concept = counted.texts[last.movement_id]
    found = model.suggest(last.movement_id, last.account_id, last.on, last.amount, concept, party)
    info = None if found is None else kinds.get(found.category_id)
    if found is None or info is None or info.kind != p.direction:
        return None, None
    return found.category_id, min(99, int(found.confidence * 100))


def rule_text(p: RecurringProposal) -> str:
    """The rule that proposed a group: recurrence and, for `months`, which ones."""
    return f"{p.recurrence}:{','.join(map(str, sorted(p.months)))}"


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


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
