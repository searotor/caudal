"""Forecast of income and expenses: planned items, scenarios, calendar, recurring proposals and
planned against real (SPEC 5.8, 5.12, 8.4 ter).

Reading needs `viewer`, writing `admin`; `guest` gets ``PermissionError("E_FORBIDDEN")`` from
every method. Every write runs in one ``BEGIN IMMEDIATE`` transaction that revalidates what the
screen showed. Nothing here changes a movement. Errors carry closed codes only, and the audit
rows only ids and counts.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates
from app.cashflow.assignable import require_assignable
from app.cashflow.categories import Categories
from app.cashflow.counted import (
    Counted,
    applied_links,
    live_links_condition,
    load_counted,
    with_settled,
)
from app.cashflow.keys import cp_key, text_key, text_words
from app.cashflow.suggestions import Suggestions, Trained
from app.core.calc.budget import MIN_MONTHS, MONTHLY_OVER, monthly_net, unplanned_month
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
    RECUR_SCAN_MAX,
    LoanSource,
    PlannedItemsSource,
    project_scenarios,
)
from app.core.calc.fx_gaps import tolerant_calculator
from app.core.calc.model import CountedRow, Direction, GroupKey, PlannedItemInfo
from app.core.calc.numeric import calc_context
from app.core.calc.planned_links import occurrence_status
from app.core.calc.recurring import RecurringProposal, covered_groups, detect_recurring
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import Actor, Role, Scope, ScopeKind
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.generation_cache import GenerationCache
from app.db.repository import base_currency, liquidity_horizon_months, planned_item_info
from app.forecast.actual import SETTLE_MAX_DAYS as SETTLE_MAX_DAYS
from app.forecast.actual import LinkKey as LinkKey
from app.forecast.actual import PlannedAgainstReal
from app.forecast.base import W_PLANNED_FX_MISSING, ForecastError, actor_text
from app.forecast.present import money, month_text
from app.wealth.distinct import distinct_pairs, forget_distinct, set_distinct
from app.wealth.forecast import ForecastLoans, forecast_loans, liquidity_with_loans
from app.wealth.loans import W_LOAN_PLANNED_DUPLICATE
from app.wealth.splits import load_splits

MAX_ITEMS: Final = 500
PAST_DAYS: Final = 31
MAX_DATE_YEARS: Final = 50
ZERO = Decimal(0)

W_FORECAST_SHORT_HISTORY: Final = "W_FORECAST_SHORT_HISTORY"
W_RECUR_TRUNCATED: Final = "W_RECUR_TRUNCATED"

ProposalSection = Literal["proposals", "dismissed"]
Group = tuple[Direction, GroupKey]


class PlannedItemInput(BaseModel):
    """The editable columns of `planned_item` (`tracked_from`, `origin` and `counterparty_key`
    are set by the service, the last one from `replaces`)."""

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
    # the last movement of what repeats and the item replaces; none, or what it already had
    replaces: int | Literal["keep"] | None = "keep"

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


class ForecastService(PlannedAgainstReal):
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
        suggestions: Suggestions | None = None,
        estimates: BudgetEstimates | None = None,
    ) -> None:
        super().__init__(factory, secret=secret, today=today)
        self._suggestions = suggestions
        self._estimates = estimates or BudgetEstimates(factory, secret=secret, today=self._today)
        self._categories = Categories(factory)
        self._scenarios: GenerationCache[date, dict[str, Any]] = GenerationCache(2)

    # ------------------------------------------------------------------ shared reads

    def _category_names(self, actor: Actor, locale: str) -> dict[int, str]:
        """Full names («Housing › Other»): here a category is always named out of its tree."""
        tree = self._categories.tree(actor, locale, include_archived=True)
        return {c.id: c.full_name for c in tree}

    # ------------------------------------------------------------------ items

    def items(self, actor: Actor, *, locale: str = "es") -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        categories = self._category_names(actor, locale)
        repeated = self._replaceable(actor) if actor.role is Role.ADMIN else []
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
                    "replaces": next(
                        (
                            x["id"]
                            for x in repeated
                            if x["direction"] == row.direction.value
                            and row.counterparty_key in x["keys"]
                        ),
                        None if row.counterparty_key is None else "keep",
                    ),
                    # loans whose payment the user said is another expense
                    "distinct_loans": distinct.get(row.id, []),
                }
            )
        return {
            "currency": currency,
            "items": out,
            "loan_duplicates": _duplicates(loans),
            "repeated": [
                {k: v for k, v in x.items() if k not in ("key", "keys")} for x in repeated
            ],
        }

    # ------------------------------------------------------------------ scenarios

    def scenarios(self, actor: Actor) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        return self._scenarios.get(today, lambda: self._project(today, actor))

    def _project(self, today: date, actor: Actor) -> dict[str, Any]:
        with self._factory() as session:
            ledger = self._repo.load(today, session=session)
            items = self._items(session)
            horizon = liquidity_horizon_months(session)
            loans = forecast_loans(session, today)
            items = with_settled(session, items, today)
            to_link = self._received_early(session, today)
            found = liquidity_with_loans(
                session, ledger, tolerant_calculator(ledger)[1], items, loans, today, horizon
            )
        figures = found.figures
        outlook = self._estimates.outlook(actor, months=max(horizon, 12))
        budget = outlook.estimate
        enough = budget.history_months >= MIN_MONTHS
        expected = monthly_net(budget, outlook.left) if enough else None
        unplanned_income, unplanned_expense = unplanned_month(budget)
        with calc_context():
            converted, skipped = planned_in_base_lenient(
                items, ledger.base_currency, ledger.fx, today
            )
            points = project_scenarios(
                figures.liquidity,
                [PlannedItemsSource(converted), found.loans, found.deposits],
                expected,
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
        if not enough:
            warnings.append(W_FORECAST_SHORT_HISTORY)
        band = enough and any(
            p.income_low != p.income_high or p.expense_low != p.expense_high for p in points
        )
        return {
            "currency": ledger.base_currency,
            "liquidity": money(figures.liquidity),
            "planned_expenses_horizon": money(figures.planned_total),
            "coverage": money(coverage),
            "horizon_months": horizon,
            "unplanned": None
            if not enough
            else {
                "months": budget.history_months,
                "income": money(unplanned_income),
                "expense": money(unplanned_expense),
                # with amounts the user accepted in the budget, or only the proposed ones
                "accepted": budget.contingency_accepted or any(x.accepted for x in budget.lines),
                "provisional": budget.provisional,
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

    def _recurring_rows(self, session: Session, today: date) -> tuple[date, Counted]:
        """The last complete month and what counted in the 24 that end in it."""
        ref = add_months(month_start(today), -1)
        since, until = add_months(ref, -23), month_end(ref)
        return ref, load_counted(
            session, self._secret, text_keys=True, since=since, until=until, limit=RECUR_SCAN_MAX
        )

    def _detect(
        self, session: Session, today: date
    ) -> tuple[list[RecurringProposal], Counted, bool]:
        """(proposals, rows of the 24 months, truncated); dismissals and covered excluded."""
        ref, counted = self._recurring_rows(session, today)
        if counted.truncated:
            return [], counted, True
        # what the user set apart as extraordinary does not come back (1.1.2)
        counted = replace(counted, rows=[r for r in counted.rows if not r.extraordinary])
        items = self._items(session)
        linked = applied_links(session)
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
                    _ref, counted = self._recurring_rows(session, today)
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
            require_assignable(session, category.id)
        if data.account_id is not None:
            account = session.get(m.Account, data.account_id)
            if account is None or not account.track_cashflow:
                raise ForecastError("E_PLANNED_ACCOUNT")
        if data.holder_id is not None and session.get(m.Holder, data.holder_id) is None:
            raise ForecastError("E_HOLDER_NOT_FOUND")
        values = data.model_dump(exclude={"replaces"})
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

    def _replaceable(self, actor: Actor) -> list[dict[str, Any]]:
        """What repeats, by its last movement, for the form of an item. With no session open."""
        last = {s.charges[-1].movement_id: s for s in self._estimates.series(actor)}
        with self._factory() as session:
            rows = {
                x.id: x
                for x in session.scalars(select(m.Movement).where(m.Movement.id.in_(sorted(last))))
            }
        out = []
        for ident, s in last.items():
            row = rows.get(ident)
            if row is None:
                continue
            key = text_key(self._secret, row.counterparty, row.description)
            if key is None and row.counterparty:
                key = cp_key(self._secret, row.counterparty)
            if key is not None:
                keys = {key, s.key[1]}
                if row.counterparty:
                    keys.add(cp_key(self._secret, row.counterparty))
                out.append(
                    {
                        "id": ident,
                        "direction": s.direction,
                        "name": row.counterparty or row.description or "",
                        "amount": money(
                            sum((c.amount for c in s.charges[-s.per_period :]), Decimal(0))
                        ),
                        "currency": s.currency,
                        "monthly": s.periodicity == "monthly",
                        "key": key,
                        "keys": keys,
                    }
                )
        return sorted(out, key=lambda x: (x["direction"], x["name"].casefold(), x["id"]))

    def _replaced_key(
        self, actor: Actor, data: PlannedItemInput
    ) -> tuple[str | None, frozenset[str]]:
        """The key that is stored, and all those of the same payer."""
        if not isinstance(data.replaces, int):
            return None, frozenset()
        per_year = len(data.months or ()) or {"monthly": 12, "none": 0}.get(data.recurrence, 1)
        for x in self._replaceable(actor):
            if x["id"] == data.replaces and x["direction"] == data.direction:
                if x["monthly"] == (per_year > MONTHLY_OVER):
                    return x["key"], frozenset(x["keys"])
                break
        raise ForecastError("E_PLANNED_REPLACES")

    def create_item(self, data: PlannedItemInput, actor: Actor) -> int:
        require_admin(actor)
        key, _ = self._replaced_key(actor, data)
        with acting_as(actor), self._factory.begin() as session:
            return self._new_item(session, data, m.PlannedOrigin.MANUAL, key)

    def update_item(self, item_id: int, data: PlannedItemInput, actor: Actor) -> None:
        require_admin(actor)
        key, same = self._replaced_key(actor, data)
        with acting_as(actor), self._factory.begin() as session:
            row = self._item(session, item_id)
            if data.replaces != "keep" and (key is None or row.counterparty_key not in same):
                if key is not None:
                    row.origin = m.PlannedOrigin.MANUAL  # the key is no longer who pays it
                row.counterparty_key = key
            if data.replaces == "keep" and row.direction.value != data.direction:
                row.counterparty_key = None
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
                created_by=actor_text(actor),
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


def _duplicates(loans: ForecastLoans) -> list[dict[str, Any]]:
    return [asdict(x) for x in loans.duplicates]


def _group_name(key: str, row: CountedRow, counted: Counted) -> str:
    """The counterparty of a group, or for a group by text (without one, or with a reference in
    it) its words without numbers."""
    party, concept = counted.texts[row.movement_id]
    if row.cp_key == key:
        return (party or "")[:80]
    return " ".join(text_words(party, concept)).upper()[:80]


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
