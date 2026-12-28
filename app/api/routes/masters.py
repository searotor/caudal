"""Institutions, holders and accounts (and the 308 of the old screens)."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import (
    actor_of,
    created,
    me,
    ok,
    path_id,
    row_or_404,
    run,
    set_archived,
    sv,
)
from app.api.routes.instruments import _position_view as _position_view  # the old place of these
from app.api.routes.instruments import price_state as price_state
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.cashflow.errors import CashflowDomainError
from app.core.calc.allocation import FeeRule
from app.core.calc.model import Holding, PerformanceSummary
from app.core.calc.numeric import calc_context
from app.core.calc.periods import Period, period_start
from app.core.calc.totals import investment_totals
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import NoteText, PlainText
from app.core.types import (
    ACCOUNTS_SCOPE_MAX,
    Actor,
    Scope,
    ScopeKind,
    accounts_scope,
)
from app.db import models as m
from app.db.audit import acting_as
from app.db.models import AccountType
from app.db.repository import SqlLedgerRepository, balance_date
from app.wealth.bank_check import BankCheck
from app.wealth.deposits import cash_period

_CCY = r"^[A-Z]{3}$"


def _slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_name.lower()).strip("_")
    return (slug or "holder")[:28]


# ----------------------------------------------------------------------------- institutions


class InstitutionBody(Model):
    name: PlainText = Field(min_length=1, max_length=80)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    notes: NoteText | None = Field(default=None, max_length=500)
    archived: bool | None = None


class InstitutionPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=80)
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    notes: NoteText | None = Field(default=None, max_length=500)
    archived: bool | None = None


def _institution_view(row: m.Institution) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "country": row.country,
        "notes": row.notes,
        "archived": row.archived_at is not None,
    }


@route("GET", "/institutions", V)
async def institutions_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            rows = session.scalars(select(m.Institution).order_by(m.Institution.name))
            country = session.get(m.Setting, "default_country")
            default_country = json.loads(country.value) if country is not None else ""
            return {
                "institutions": [_institution_view(r) for r in rows],
                "default_country": default_country if isinstance(default_country, str) else "",
            }

    return respond(request, await run(load), page="masters/institutions.html")


@route("GET", "/institutions/{id:int}", V)
async def institution_detail(request: Request) -> Response:
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            row = row_or_404(session, m.Institution, rid)
            accounts = list(
                session.scalars(
                    select(m.Account)
                    .where(m.Account.institution_id == rid)
                    .order_by(m.Account.name, m.Account.id)
                )
            )
            shares = _shares_of_accounts(session)
            rows = [_account_row(a, shares.get(a.id, [])) for a in accounts]
            view = _institution_view(row)
        engine = services.summary.engine(actor)
        perf = engine.accounts().figures
        for account in rows:
            account.update(perf.get(account["id"], {}))
        return {
            **view,
            "account_ids": sorted(a["id"] for a in rows),
            "sections": _sections([a for a in rows if not a["archived"]]),
            "archived_accounts": [a for a in rows if a["archived"]],
            "currency": engine.ledger.base_currency,
        }

    return respond(request, await run(load), page="masters/institution.html")


@route("POST", "/institutions", A)
async def institution_create(request: Request) -> Response:
    body = parse(InstitutionBody, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def write() -> int:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = m.Institution(name=body.name, country=body.country, notes=body.notes)
            session.add(row)
            session.flush()
            return row.id

    return created(id=await run(write))


@route("POST", "/institutions/{id:int}", A)
async def institution_update(request: Request) -> Response:
    body = parse(InstitutionPatch, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = row_or_404(session, m.Institution, rid)
            for key in ("name", "country", "notes"):
                value = getattr(body, key)
                if value is not None:
                    setattr(row, key, value)
            if body.archived is not None:
                set_archived(row, body.archived)

    await run(write)
    return ok()


# ----------------------------------------------------------------------------- holders


class HolderBody(Model):
    display_name: PlainText = Field(min_length=1, max_length=40)
    sensor_slug: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,32}$")


class HolderPatch(Model):
    display_name: PlainText | None = Field(default=None, min_length=1, max_length=40)
    archived: bool | None = None


def _holder_view(row: m.Holder) -> dict[str, Any]:
    return {
        "id": row.id,
        "display_name": row.display_name,
        "sensor_slug": row.sensor_slug,
        "archived": row.archived_at is not None,
    }


@route("GET", "/holders", V)
async def holders_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            rows = session.scalars(select(m.Holder).order_by(m.Holder.display_name))
            return {"holders": [_holder_view(r) for r in rows]}

    return respond(request, await run(load), page="masters/holders.html")


@route("GET", "/holders/{id:int}", V)
async def holder_detail(request: Request) -> Response:
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            return _holder_view(row_or_404(session, m.Holder, rid))

    return respond(request, await run(load), page="masters/holder.html")


@route("POST", "/holders", A)
async def holder_create(request: Request) -> Response:
    body = parse(HolderBody, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def write() -> int:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            slug = body.sensor_slug or _slug(body.display_name)
            taken = set(session.scalars(select(m.Holder.sensor_slug)))
            base, n = slug, 1
            while slug in taken and body.sensor_slug is None:
                n += 1
                slug = f"{base[: 32 - len(str(n)) - 1]}_{n}"
            row = m.Holder(display_name=body.display_name, sensor_slug=slug)
            session.add(row)
            session.flush()
            return row.id

    return created(id=await run(write))


@route("POST", "/holders/{id:int}", A)
async def holder_update(request: Request) -> Response:
    body = parse(HolderPatch, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> str | None:
        """The sensor slug when the holder was just archived (its sensor must be retired)."""
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = row_or_404(session, m.Holder, rid)
            if body.display_name is not None:
                row.display_name = body.display_name
            if body.archived is not None:
                set_archived(row, body.archived)
            return row.sensor_slug if body.archived else None

    slug = await run(write)
    if slug is not None and services.mqtt is not None:
        await run(services.mqtt.remove_holder, slug)
    return ok()


# ----------------------------------------------------------------------------- accounts


class HolderShare(Model):
    holder_id: int = Field(ge=1)
    share_pct: Decimal = Field(gt=0, le=100, max_digits=7, decimal_places=4)


class AccountBody(Model):
    institution_id: int = Field(ge=1)
    name: PlainText = Field(min_length=1, max_length=80)
    type: AccountType
    currency: str = Field(pattern=_CCY)
    cash_tracking: bool | None = None
    settlement_account_id: int | None = Field(default=None, ge=1)
    counts_as_liquidity: bool | None = None
    track_cashflow: bool | None = None
    number_hint: PlainText | None = Field(default=None, max_length=8)
    opened_on: date | None = None
    closed_on: date | None = None
    maturity_on: date | None = None
    holders: list[HolderShare] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _shares(self) -> AccountBody:
        if self.holders and sum((h.share_pct for h in self.holders), Decimal(0)) != 100:
            raise ValueError("shares")
        return self


class AccountPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=80)
    counts_as_liquidity: bool | None = None
    track_cashflow: bool | None = None
    settlement_account_id: int | None = Field(default=None, ge=1)
    number_hint: PlainText | None = Field(default=None, max_length=8)
    opened_on: date | None = None
    closed_on: date | None = None
    maturity_on: date | None = None
    holders: list[HolderShare] | None = Field(default=None, max_length=20)
    interest_withholding: Literal["unknown", "net", "gross"] | None = None

    @model_validator(mode="after")
    def _shares(self) -> AccountPatch:
        if self.holders and sum((h.share_pct for h in self.holders), Decimal(0)) != 100:
            raise ValueError("shares")
        return self


def _history(today: date, first: date | None) -> dict[str, Any]:
    """Which periods of the account tables start before the first movement (0.1.0.dev14): their
    figures would only repeat «since the start», so the page says so instead. «This year» and
    «since the start» keep their figures, with the date they really start on."""
    since = first if first is not None and first <= today else None
    short = {
        key
        for key, rng in _ACCOUNT_PERIODS
        if since is not None and key not in ("ytd", "all") and period_start(rng, today) < since
    }
    late_ytd = since is not None and period_start("ytd", today) < since
    return {"since": since, "short": sorted(short), "late_ytd": late_ytd}


# Rows of "Returns" of an account: (key in `periods`, range of the chart).
_ACCOUNT_PERIODS: tuple[tuple[str, Period], ...] = (
    ("1m", "1m"),
    ("6m", "6m"),
    ("ytd", "ytd"),
    ("year", "1y"),
    ("5y", "5y"),
    ("all", "all"),
)

_ACCOUNT_CLEARABLE: tuple[str, ...] = (
    "settlement_account_id",
    "number_hint",
    "opened_on",
    "closed_on",
    "maturity_on",
)


def _check_settlement_change(session: Session, account_id: int) -> None:
    """A settlement account cannot change under applied «ignore» charges (SPEC 6.6.3).

    Each of them deleted a bank line because the operation's cash was already counted in the old
    settlement account; with another one (or none) that cash would be counted in the wrong place
    and the bank balance would rise by the deleted charges. They are undone first.
    """
    count = session.scalar(
        select(func.count())
        .select_from(m.MovementMatch)
        .join(m.Movement, m.Movement.id == m.MovementMatch.first_id)
        .where(
            m.MovementMatch.kind == m.MatchKind.CHARGE,
            m.MovementMatch.status == m.MatchStatus.APPLIED,
            m.MovementMatch.action == m.MatchAction.IGNORE,
            m.Movement.account_id == account_id,
            m.Movement.cash_account_id.is_(None),
        )
    )
    if count:
        raise ApiError(409, "E_SETTLEMENT_HAS_MATCHES", extra={"count": int(count)})


class ArchiveBody(Model):
    archived: bool = True


def _account_row(a: m.Account, holders: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": a.id,
        "institution_id": a.institution_id,
        "name": a.name,
        "type": a.type.value,
        "currency": a.currency,
        "cash_tracking": a.cash_tracking,
        "settlement_account_id": a.settlement_account_id,
        "counts_as_liquidity": a.counts_as_liquidity,
        "track_cashflow": a.track_cashflow,
        "number_hint": a.number_hint,
        "opened_on": a.opened_on,
        "closed_on": a.closed_on,
        "maturity_on": a.maturity_on,
        "archived": a.archived_at is not None,
        "holders": holders,
    }


def _holders_of(session: Session, account_id: int) -> list[dict[str, Any]]:
    rows = session.execute(
        select(m.AccountHolder.holder_id, m.AccountHolder.share_pct)
        .where(m.AccountHolder.account_id == account_id)
        .order_by(m.AccountHolder.holder_id)
    )
    return [{"holder_id": h, "share_pct": s} for h, s in rows]


def _shares_of_accounts(session: Session) -> dict[int, list[dict[str, Any]]]:
    """``_holders_of`` every account that has holders."""
    out: dict[int, list[dict[str, Any]]] = {}
    for account_id, holder_id, share in session.execute(
        select(
            m.AccountHolder.account_id, m.AccountHolder.holder_id, m.AccountHolder.share_pct
        ).order_by(m.AccountHolder.account_id, m.AccountHolder.holder_id)
    ):
        out.setdefault(account_id, []).append({"holder_id": holder_id, "share_pct": share})
    return out


_SECURITIES = {
    t.value
    for t in (
        AccountType.BROKERAGE,
        AccountType.FUND_ACCOUNT,
        AccountType.PENSION_PLAN,
        AccountType.MANAGED_PORTFOLIO,
    )
}


def _sections(rows: list[dict[str, Any]], holder_id: int | None = None) -> list[dict[str, Any]]:
    """The accounts of one institution split into cash and securities, each with its subtotals
    (of the accounts that have a figure; ``complete`` is False when one has none)."""
    out: list[dict[str, Any]] = []
    for kind in ("cash", "securities"):
        found = [r for r in rows if (r["type"] in _SECURITIES) == (kind == "securities")]
        if not found:
            continue
        value = unrealized = share = Decimal(0)
        with calc_context():
            for r in found:
                value += r.get("value", 0)
                unrealized += r.get("unrealized", 0)
                for h in r["holders"]:
                    if h["holder_id"] == holder_id:
                        share += r.get("value", 0) * h["share_pct"] / 100
        out.append(
            {
                "kind": kind,
                "accounts": found,
                "value": value,
                "unrealized": unrealized,
                "share": share,
                "complete": all("value" in r for r in found),
            }
        )
    return out


class AccountsQuery(Model):
    holder_id: int | None = Field(default=None, ge=1)
    type: AccountType | None = None
    archived: bool = False


@route("GET", "/accounts", V)
async def accounts_list(request: Request) -> Response:
    query = parse_query(AccountsQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        engine = services.summary.engine(actor)  # also checks the level
        perf = engine.accounts().figures
        with services.factory() as session:
            stmt = select(m.Account).order_by(m.Account.institution_id, m.Account.name)
            if not query.archived:
                stmt = stmt.where(m.Account.archived_at.is_(None))
            if query.type is not None:
                stmt = stmt.where(m.Account.type == query.type)
            institutions = {i.id: i.name for i in session.scalars(select(m.Institution))}
            shares = _shares_of_accounts(session)
            out: list[dict[str, Any]] = []
            for a in session.scalars(stmt):
                holders = shares.get(a.id, [])
                if query.holder_id and all(h["holder_id"] != query.holder_id for h in holders):
                    continue
                row = _account_row(a, holders)
                row["institution"] = institutions.get(a.institution_id)
                row.update(perf.get(a.id, {}))
                out.append(row)
        by_institution: dict[int, list[dict[str, Any]]] = {}
        for row in out:
            by_institution.setdefault(row["institution_id"], []).append(row)
        return {
            "accounts": out,
            "groups": [
                {
                    "institution": rows[0]["institution"],
                    "sections": _sections(rows, query.holder_id),
                }
                for rows in by_institution.values()
            ],
            "currency": engine.ledger.base_currency,
            "fx_missing": list(engine.gaps.currencies),
            "lookups": reference_names(services, actor, locale),
        }

    return respond(request, await run(load), page="accounts/list.html")


@route("GET", "/accounts/{id:int}", V)
async def account_detail(request: Request) -> Response:
    services, actor, rid = sv(request), actor_of(request), path_id(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        engine = services.summary.engine(actor)
        with services.factory() as session:
            account = row_or_404(session, m.Account, rid)
            account_answer = account.interest_withholding
            data = _account_row(account, _holders_of(session, rid))
            recent = [
                {
                    "id": r.id,
                    "type": r.type.value,
                    "trade_date": r.trade_date,
                    "value_date": r.value_date,
                    "amount": r.amount,
                    "currency": r.currency,
                    "instrument_id": r.instrument_id,
                    "units": r.units,
                    "description": r.description,
                }
                for r in session.scalars(
                    select(m.Movement)
                    .where(m.Movement.account_id == rid)
                    .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
                    .limit(20)
                )
            ]
            group = _cash_group(session, account)
            if len(group) > ACCOUNTS_SCOPE_MAX:  # too many to measure together: not shown
                group = []
            group_names = {
                i: n
                for i, n in session.execute(
                    select(m.Account.id, m.Account.name).where(m.Account.id.in_(group))
                )
            }
        today = engine.today
        scope = Scope(ScopeKind.ACCOUNT, rid)
        left_out = rid in engine.gaps.account_ids
        if rid in engine.ledger.accounts and not left_out:
            holdings = engine.calc.holdings(scope, today)
            with services.factory() as session:
                first = session.scalar(
                    select(func.min(balance_date())).where(m.Movement.account_id == rid)
                )
            # The same starts as the ranges of the chart above (`period_start`).
            periods = {
                key: engine.period(scope, period_start(rng, today, first_activity=first), today)
                for key, rng in _ACCOUNT_PERIODS
            }
        else:
            holdings, periods, first = [], {}, None
        totals = investment_totals(holdings)
        checker = BankCheck(
            services.factory, services.reconciler, services.matches, today=services.today
        )
        group_periods: dict[str, Any] = {}
        first_group = None
        if (
            group
            and all(i in engine.ledger.accounts for i in group)
            and not set(group) & engine.gaps.account_ids
        ):
            with services.factory() as session:
                first_group = session.scalar(
                    select(func.min(balance_date())).where(m.Movement.account_id.in_(group))
                )
            group_scope = accounts_scope(group)
            group_periods = {
                key: engine.period(
                    group_scope, period_start(rng, today, first_activity=first_group), today
                )
                for key, rng in _ACCOUNT_PERIODS
            }
        cash_periods = (
            _cash_periods(services, actor, rid, periods, today)
            if account_is_cash(data["type"])
            else {}
        )
        data.update(
            holdings=holdings,
            periods=periods,
            cash_account=account_is_cash(data["type"]),
            # the same split as the list of accounts: these show a balance, not positions
            balance=None
            if data["type"] in _SECURITIES
            else _balance(holdings, left_out, engine.ledger.base_currency),
            # what a cash account earned and cost, signed as money moves (fees and taxes < 0)
            cash_periods=cash_periods,
            # how the interest of the account arrives, when a figure of the table depends on it
            cash_state=_cash_state(cash_periods, account_answer),
            group=[{"id": i, "name": group_names.get(i, f"#{i}")} for i in group],
            group_periods=group_periods,
            history=_history(today, first),
            group_history=_history(today, first_group),
            fx_missing=list(engine.gaps.currencies) if left_out else [],
            # the same figures as the Portfolios page, for this account only
            totals=totals if totals.positions else None,
            check=checker.last(rid, actor),
            securities=account_is_securities(data["type"]),
            broker_fee=services.portfolios.broker_fee(actor, rid)
            if account_is_securities(data["type"])
            else None,
            recent_movements=recent,
            lookups=reference_names(services, actor, locale),
        )
        return data

    return respond(request, await run(load), page="accounts/detail.html")


def _cash_periods(
    services: Any,
    actor: Actor,
    account_id: int,
    periods: dict[str, PerformanceSummary],
    today: date,
) -> dict[str, dict[str, Any]]:
    """The «Interest and fees» table (1.0.0rc7): the engine's results plus the interest, the
    withholdings and the fees it sees as flows because they are contributions or withdrawals
    with a category, by the criterion of the interest screen. Computed when read, so it needs
    no reimport. Empty when an exchange rate is missing."""
    if not periods:
        return {}
    since = min(p.start for p in periods.values())
    try:
        results = services.deposits.cash_results(actor, account_id, since, today)
    except CashflowDomainError:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for key, p in periods.items():
        row = cash_period(p.income_gross, p.taxes, p.fees, results, p.start, p.end)
        out[key] = {"income": row.income, "fees": row.fees, "taxes": row.taxes, "net": row.net}
    return out


def _cash_state(cash_periods: dict[str, dict[str, Any]], answer: str) -> str | None:
    """The answer of the account («net», «gross», «unknown») when it leaves a figure of the
    «Interest and fees» table unknown; None when every figure is known."""
    unknown = any(v is None for p in cash_periods.values() for v in p.values())
    return answer if unknown and answer in ("net", "gross", "unknown") else None


def _apply_holders(session: Session, account_id: int, holders: list[HolderShare]) -> None:
    for existing in session.scalars(
        select(m.AccountHolder).where(m.AccountHolder.account_id == account_id)
    ):
        session.delete(existing)
    session.flush()
    for h in holders:
        if session.get(m.Holder, h.holder_id) is None:
            raise ApiError(404, "E_HOLDER_NOT_FOUND")
        session.add(
            m.AccountHolder(account_id=account_id, holder_id=h.holder_id, share_pct=h.share_pct)
        )


def _balance(holdings: list[Holding], left_out: bool, currency: str) -> dict[str, Any]:
    """The cash of an account in the base currency: what it holds, and apart from it what is
    between two accounts or in a term deposit. ``amount`` is none without figures."""
    cash = [h for h in holdings if h.instrument_id is None]

    def total(rows: list[Holding]) -> Decimal:
        return sum((h.value_base for h in rows), Decimal(0))

    in_transit = total([h for h in cash if h.transit and not h.deposit])
    in_deposit = total([h for h in cash if h.deposit])
    return {
        "currency": currency,
        "amount": None if left_out else total([h for h in cash if not h.transit]),
        "in_transit": in_transit,
        "in_deposit": in_deposit,
        "has_transit": in_transit != 0,
        "has_deposit": in_deposit != 0,
    }


_OWN_CASH = {AccountType.CURRENT, AccountType.SAVINGS, AccountType.TERM_DEPOSIT}


def account_is_cash(account_type: str) -> bool:
    """A cash account: its returns are shown as interest and fees in money, not a percentage
    (a balance that money passes through makes the percentage meaningless, 0.1.0.dev10)."""
    return account_type in {t.value for t in _OWN_CASH}


def account_is_securities(account_type: str) -> bool:
    """A portfolio (the split of the list of accounts): held with a bank or a broker."""
    return account_type in _SECURITIES


class BrokerFeeBody(Model):
    """What the broker charges per order, in the currency of the account. All blank: not written."""

    fixed: Decimal | None = Field(default=None, ge=0, le=1_000_000, decimal_places=4)
    pct: Decimal | None = Field(default=None, ge=0, le=20, decimal_places=4)
    minimum: Decimal | None = Field(default=None, ge=0, le=1_000_000, decimal_places=4)

    def rule(self) -> FeeRule | None:
        if self.fixed is None and self.pct is None and self.minimum is None:
            return None
        zero = Decimal(0)
        return FeeRule(self.fixed or zero, self.pct or zero, self.minimum or zero)


@route("POST", "/accounts/{id:int}/broker-fee", A)
async def account_broker_fee(request: Request) -> Response:
    body = parse(BrokerFeeBody, await read_body(request))
    await run(
        sv(request).portfolios.set_broker_fee, actor_of(request), path_id(request), body.rule()
    )
    return ok()


class AnnualCostBody(Model):
    pct: Decimal | None = Field(default=None, ge=0, le=20, decimal_places=4)


@route("GET", "/instruments/{id:int}/annual-cost", V)
async def instrument_annual_cost(request: Request) -> Response:
    """Its own route: the page of the instrument loads it as a part of itself."""
    rid = path_id(request)

    def load() -> dict[str, Any]:
        require_viewer(actor_of(request))
        with sv(request).factory() as session:
            row = row_or_404(session, m.Instrument, rid)
            return {"id": row.id, "name": row.name, "annual_cost_pct": row.annual_cost_pct}

    return respond(
        request,
        await run(load),
        page="instruments/annual_cost.html",
        fragment="instruments/_annual_cost.html",
    )


@route("POST", "/instruments/{id:int}/annual-cost", A)
async def instrument_annual_cost_update(request: Request) -> Response:
    body = parse(AnnualCostBody, await read_body(request))
    await run(sv(request).portfolios.set_annual_cost, actor_of(request), path_id(request), body.pct)
    return ok()


def _cash_group(session: Session, account: m.Account) -> list[int]:
    """The accounts measured together with ``account`` (0.1.0.dev10): a portfolio without cash of
    its own, the cash account it is paid from and every other portfolio paid from that account.
    Empty when ``account`` is in no such group."""
    if account.settlement_account_id is not None and not account.cash_tracking:
        cash_id = account.settlement_account_id
    else:
        cash_id = account.id
    paid = list(
        session.scalars(
            select(m.Account.id).where(
                m.Account.settlement_account_id == cash_id,
                m.Account.cash_tracking.is_(False),
            )
        )
    )
    if not paid:
        return []
    return sorted({cash_id, *paid})


@route("POST", "/accounts", A)
async def account_create(request: Request) -> Response:
    body = parse(AccountBody, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def write() -> int:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row_or_404(session, m.Institution, body.institution_id)
            if body.settlement_account_id is not None:
                row_or_404(session, m.Account, body.settlement_account_id)
            cash = body.cash_tracking if body.cash_tracking is not None else True
            if body.type in _OWN_CASH:
                cash = True
            liquid = (
                body.counts_as_liquidity
                if body.counts_as_liquidity is not None
                else body.type in {AccountType.CURRENT, AccountType.SAVINGS}
            )
            row = m.Account(
                institution_id=body.institution_id,
                name=body.name,
                type=body.type,
                currency=body.currency,
                cash_tracking=cash,
                settlement_account_id=body.settlement_account_id,
                counts_as_liquidity=liquid,
                number_hint=body.number_hint,
                opened_on=body.opened_on,
                closed_on=body.closed_on,
                maturity_on=body.maturity_on,
            )
            if body.track_cashflow is not None:
                row.track_cashflow = body.track_cashflow
            session.add(row)
            session.flush()
            _apply_holders(session, row.id, body.holders)
            return row.id

    return created(id=await run(write))


@route("POST", "/accounts/{id:int}", A)
async def account_update(request: Request) -> Response:
    body = parse(AccountPatch, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = row_or_404(session, m.Account, rid)
            settlement_before = row.settlement_account_id
            for key in ("name", "counts_as_liquidity", "track_cashflow", "interest_withholding"):
                value = getattr(body, key)
                if value is not None:
                    setattr(row, key, value)
            if "settlement_account_id" in body.model_fields_set:
                wanted = body.settlement_account_id
                if wanted != settlement_before:
                    if wanted == rid:
                        raise ApiError(
                            400, "E_VALIDATION", extra={"fields": ["settlement_account_id"]}
                        )
                    if wanted is not None:
                        row_or_404(session, m.Account, wanted)
                    _check_settlement_change(session, rid)
            # Optional fields: a null that is sent clears them ("None" in the form); a field that
            # is left out keeps its value.
            for key in _ACCOUNT_CLEARABLE:
                if key in body.model_fields_set:
                    setattr(row, key, getattr(body, key))
            if body.holders is not None:
                _apply_holders(session, rid, body.holders)
            settlement_after = row.settlement_account_id
        if settlement_after != settlement_before:
            # The cash of every movement of the account moves to another pocket (SPEC 4.2):
            # the cached values of the three accounts change from the very beginning.
            touched = {rid} | {a for a in (settlement_before, settlement_after) if a is not None}
            SqlLedgerRepository(services.factory).invalidate_cache(frozenset(touched), date.min)

    await run(write)
    return ok()


@route("POST", "/accounts/{id:int}/archive", A)
async def account_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            set_archived(row_or_404(session, m.Account, rid), body.archived)

    await run(write)
    return ok()


# ----------------------------------------------------------------------------- moved (phase 8a)


def _moved(request: Request, target: str) -> Response:
    """308 to the new screen, under the Ingress path; same level as the screen (SPEC 9)."""
    require_viewer(actor_of(request))
    base = getattr(request.state, "ingress_path", "")
    return Response(status_code=308, headers={"Location": f"{base}{target}"})


@route("GET", "/planned-expenses", V)
async def planned_moved(request: Request) -> Response:
    return _moved(request, "/forecast/items")


@route("GET", "/planned-expenses/{id:int}", V)
async def planned_item_moved(request: Request) -> Response:
    return _moved(request, f"/forecast/items#planned-{path_id(request)}")


@route("GET", "/liquidity", V)
async def liquidity_moved(request: Request) -> Response:
    return _moved(request, "/forecast")
