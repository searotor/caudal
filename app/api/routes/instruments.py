"""Instruments: the portfolios page, one instrument and the export of the positions."""

from __future__ import annotations

import dataclasses
import re
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator
from sqlalchemy import NotNullable, func, select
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
    run_export,
    set_archived,
    sv,
)
from app.api.routes.lookups import reference_names, search_providers
from app.api.routing import route
from app.api.summary import Engine
from app.core.calc import MappingPriceSeries
from app.core.calc.flags import CalcError, Flag
from app.core.calc.model import FxMissing, Holding, PerformanceSummary
from app.core.calc.periods import period_start
from app.core.calc.price_change import price_changes
from app.core.calc.totals import InvestmentTotals, investment_totals
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import (
    MovementType,
    Scope,
    ScopeKind,
    split_proportions,
)
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.models import Pricing
from app.i18n import translations
from app.imports.cells import valid_isin
from app.prices import settings as price_settings
from app.reports.export import ReportTable, calc_cell, export_table

_CCY = r"^[A-Z]{3}$"
_KINDS = r"^(fund|etf|etc|stock|bond|pension_plan|other)$"
_CLASSES = r"^(equity|fixed_income|money_market|mixed|real_estate|commodity|other)$"


class InstrumentBody(Model):
    isin: str | None = Field(default=None, pattern=r"^[A-Z0-9]{12}$")
    ticker: str | None = Field(default=None, pattern=r"^[A-Z0-9.^=-]{1,20}$")
    exchange_mic: str | None = Field(default=None, pattern=r"^[A-Z0-9]{4}$")
    other_code: PlainText | None = Field(default=None, max_length=20)
    name: PlainText = Field(min_length=1, max_length=120)
    kind: str = Field(pattern=_KINDS)
    asset_class: str = Field(pattern=_CLASSES)
    currency: str = Field(pattern=_CCY)
    pricing: Pricing = Pricing.AUTO
    watch: bool = False

    @model_validator(mode="after")
    def _isin(self) -> InstrumentBody:
        if self.isin is not None and not valid_isin(self.isin):
            raise ValueError("isin")
        return self


class InstrumentPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=120)
    kind: str | None = Field(default=None, pattern=_KINDS)
    asset_class: str | None = Field(default=None, pattern=_CLASSES)
    pricing: Pricing | None = None
    watch: bool | None = None
    archived: bool | None = None


def _instrument_view(i: m.Instrument) -> dict[str, Any]:
    return {
        "id": i.id,
        "isin": i.isin,
        "ticker": i.ticker,
        "exchange_mic": i.exchange_mic,
        "other_code": i.other_code,
        "name": i.name,
        "kind": i.kind,
        "asset_class": i.asset_class,
        "currency": i.currency,
        "pricing": i.pricing.value,
        "watch": i.watch,
        "archived": i.archived_at is not None,
    }


def _unit_price(row: m.Movement) -> Decimal | None:
    """The price of a purchase or sale for the chart markers: the stored one or amount / units."""
    if row.price is not None:
        return row.price
    if row.units:
        return abs(row.amount / row.units)
    return None


PRICE_STATES = ("none", "pending", "failing", "ok", "manual")


class InstrumentsQuery(Model):
    view: Literal["accounts", "list"] = "accounts"
    price: Literal["none", "pending", "failing", "ok", "manual"] | None = None


def price_state(pricing: Pricing, sources: list[m.InstrumentPriceSource]) -> str:
    """Where the prices of an instrument come from, for the Portfolio list (0.1.0.dev10).

    ``manual``: prices are entered or imported by hand. ``none``: automatic, but no enabled
    source. ``ok``: an enabled and confirmed source answered at its last request. ``failing``:
    every enabled and confirmed source failed at its last request. ``pending``: anything else
    (a source not confirmed yet, or never asked)."""
    if pricing == Pricing.MANUAL:
        return "manual"
    enabled = [s for s in sources if s.enabled]
    if not enabled:
        return "none"
    usable = [s for s in enabled if s.confirmed_at is not None]
    if any(s.consecutive_failures == 0 and s.last_ok_on is not None for s in usable):
        return "ok"
    if usable and all(s.consecutive_failures > 0 for s in usable):
        return "failing"
    return "pending"


def _portfolio_groups(
    engine: Engine, instruments: dict[int, dict[str, Any]], names: dict[int, str]
) -> tuple[list[dict[str, Any]], set[int], InvestmentTotals]:
    """Open positions grouped by account (an instrument held in two accounts is in both), the
    ids of the instruments with an open position and the totals of all the groups. Raises
    FxMissing or CalcError."""
    holdings = engine.calc.holdings(Scope(ScopeKind.HOUSEHOLD), engine.today)
    by_account: dict[int, list[dict[str, Any]]] = {}
    kept: dict[int, list[Holding]] = {}
    held: set[int] = set()
    for h in holdings:
        if h.instrument_id is None or h.instrument_id not in instruments:
            continue
        held.add(h.instrument_id)
        kept.setdefault(h.account_id, []).append(h)
        by_account.setdefault(h.account_id, []).append(
            {
                "instrument": instruments[h.instrument_id],
                "units": h.units,  # None: in transit
                "price": h.price,
                "price_date": h.price_date,
                "value_base": h.value_base,
                "cost_base": h.cost_base,
                "unrealized_base": h.unrealized_base,
                "flags": _flags_view(int(h.flags)),
            }
        )
    groups = []
    for account_id, rows in by_account.items():
        rows.sort(key=lambda r: str(r["instrument"]["name"]).casefold())
        groups.append(
            {
                "account_id": account_id,
                "name": names.get(account_id, f"#{account_id}"),
                "rows": rows,
                "total_base": sum((r["value_base"] for r in rows), Decimal(0)),
                "totals": investment_totals(kept[account_id]),
            }
        )
    groups.sort(key=lambda g: str(g["name"]).casefold())
    return groups, held, investment_totals(h for hs in kept.values() for h in hs)


@route("GET", "/instruments", V)
async def instruments_list(request: Request) -> Response:
    """Portfolio: by securities account (default) or as a single list, with the state of the
    price source of each instrument. Opens even when a price or an exchange rate is missing."""
    query = parse_query(InstrumentsQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_viewer(actor)
        fx_error: dict[str, Any] | None = None
        calc_error: dict[str, Any] | None = None
        engine: Engine | None = None
        if query.view == "accounts":
            try:
                engine = services.summary.engine(actor)
            except FxMissing as error:
                fx_error = _fx_error(error)
        with services.factory() as session:
            rows = list(session.scalars(select(m.Instrument).order_by(m.Instrument.name)))
            sources: dict[int, list[m.InstrumentPriceSource]] = {}
            for s in session.scalars(select(m.InstrumentPriceSource)):
                sources.setdefault(s.instrument_id, []).append(s)
            last_price: dict[int, date] = {
                i: d
                for i, d in session.execute(
                    select(m.Price.instrument_id, func.max(m.Price.on_date)).group_by(
                        m.Price.instrument_id
                    )
                )
            }
            moved: dict[int, set[int]] = {}
            for instrument_id, account_id in session.execute(
                select(NotNullable(m.Movement.instrument_id), m.Movement.account_id)
                .where(m.Movement.instrument_id.is_not(None))
                .distinct()
            ):
                moved.setdefault(instrument_id, set()).add(account_id)
            names: dict[int, str] = {
                i: n for i, n in session.execute(select(m.Account.id, m.Account.name))
            }
        views: dict[int, dict[str, Any]] = {}
        counts = dict.fromkeys(PRICE_STATES, 0)
        for r in rows:
            view = _instrument_view(r)
            view["price_state"] = price_state(r.pricing, sources.get(r.id, []))
            view["last_price_on"] = last_price.get(r.id)
            counts[view["price_state"]] += 1
            views[r.id] = view
        shown = {
            k: v for k, v in views.items() if query.price is None or v["price_state"] == query.price
        }
        data: dict[str, Any] = {
            "view": query.view,
            "price": query.price,
            "price_counts": counts,
            "instruments": list(shown.values()),
            "lookups": reference_names(services, actor, locale),
        }
        if query.view == "accounts":
            groups: list[dict[str, Any]] = []
            held: set[int] = set()
            data["totals"] = None
            data["totals_filtered"] = False
            if engine is not None:
                if engine.gaps.account_ids:
                    fx_error = {"code": "E_FX_MISSING", "on": engine.gaps.first_on}
                try:
                    groups, held, totals = _portfolio_groups(engine, shown, names)
                    data["totals"] = totals if groups else None
                    data["totals_filtered"] = query.price is not None
                except FxMissing as error:
                    fx_error = _fx_error(error)
                except CalcError as error:
                    calc_error = {"code": error.code, "on": error.on}
            figures = engine is not None and calc_error is None
            rest = [v for k, v in shown.items() if k not in held] if figures else []
            gap = engine.gaps.account_ids if engine is not None else frozenset()
            data["groups"] = groups
            # held in an account left out for lack of an exchange rate: not known to be sold
            data["left_out"] = [v for v in rest if moved.get(v["id"], set()) & gap]
            data["sold"] = [v for v in rest if v["id"] in moved and not moved[v["id"]] & gap]
            data["no_account"] = [v for v in rest if v["id"] not in moved]
            data["figures"] = figures
        data["fx_error"] = fx_error
        data["calc_error"] = calc_error
        return data

    return respond(request, await run(load), page="instruments/list.html")


_FX_DATE = re.compile(r"E_FX_MISSING on=(\d{4}-\d{2}-\d{2})")


def _fx_error(error: FxMissing) -> dict[str, Any]:
    """The closed error of a missing exchange rate: its code and the date, nothing else."""
    found = _FX_DATE.search(str(error))
    return {"code": "E_FX_MISSING", "on": date.fromisoformat(found.group(1)) if found else None}


def _flags_view(flags: int) -> dict[str, bool]:
    return {
        "unpriced": bool(flags & Flag.UNPRICED),
        "stale_price": bool(flags & Flag.STALE_PRICE),
        "stale_fx": bool(flags & Flag.STALE_FX),
    }


def _position_view(holdings: list[Any]) -> dict[str, Any]:
    """The aggregate position over every account (SPEC 10.1); `open` is False without units."""
    rows = [h for h in holdings if h.instrument_id is not None]
    if not rows:
        return {"open": False}
    flags = 0
    for h in rows:
        flags |= int(h.flags)
    return {
        "open": True,
        "units": sum((h.units for h in rows if h.units is not None), Decimal(0)),
        "value_base": sum((h.value_base for h in rows), Decimal(0)),
        # a part without cost makes the total unknown (None, shown as "-"), never a partial sum
        "cost_base": None
        if any(h.cost_base is None for h in rows)
        else sum((h.cost_base for h in rows), Decimal(0)),
        "unrealized_base": None
        if any(h.unrealized_base is None for h in rows)
        else sum((h.unrealized_base for h in rows), Decimal(0)),
        "flags": _flags_view(flags),
    }


def _period_view(s: PerformanceSummary) -> dict[str, Any]:
    return {
        "start": s.start,
        "end": s.end,
        "value_start": s.value_start,
        "value_end": s.value_end,
        "net_flows": s.net_flows,
        "gain": s.gain,
        "twr": s.twr,
        "twr_annualized": s.twr_annualized,
        "xirr": s.xirr,
        "xirr_period": s.xirr_period,
        "xirr_computable": s.xirr is not None,
        "realized": s.realized,
        "income_net": s.income_net,
        "empty": s.value_start == 0 and s.net_flows == 0,
        "unreliable": bool(s.flags & Flag.UNRELIABLE),
        "flags": _flags_view(s.flags),
    }


@route("GET", "/instruments/{id:int}", V)
async def instrument_detail(request: Request) -> Response:
    services, actor, rid = sv(request), actor_of(request), path_id(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_viewer(actor)
        fx_error: dict[str, Any] | None = None
        calc_error: dict[str, Any] | None = None
        try:
            engine: Engine | None = services.summary.engine(actor)
        except FxMissing as error:
            engine, fx_error = None, _fx_error(error)
        with services.factory() as session:
            row = row_or_404(session, m.Instrument, rid)
            data = _instrument_view(row)
            data["sources"] = [
                {
                    "provider": s.provider,
                    "provider_symbol": s.provider_symbol,
                    "priority": s.priority,
                    "confirmed": s.confirmed_at is not None,
                    "enabled": s.enabled,
                    "last_ok_on": s.last_ok_on,
                    "last_error": s.last_error,
                    "consecutive_failures": s.consecutive_failures,
                }
                for s in session.scalars(
                    select(m.InstrumentPriceSource)
                    .where(m.InstrumentPriceSource.instrument_id == rid)
                    .order_by(m.InstrumentPriceSource.priority)
                )
            ]
            data["prices"] = [
                {
                    "id": p.id,
                    "on_date": p.on_date,
                    "price": p.price,
                    "currency": p.currency,
                    "source": p.source.value,
                    "provider": p.provider,
                    "needs_review": p.needs_review,
                }
                for p in session.scalars(
                    select(m.Price)
                    .where(m.Price.instrument_id == rid)
                    .order_by(m.Price.on_date.desc())
                    .limit(400)
                )
            ]
            accounts = list(
                session.scalars(
                    select(m.Movement.account_id)
                    .where(m.Movement.instrument_id == rid)
                    .distinct()
                    .order_by(m.Movement.account_id)
                )
            )
            data["movement_count"] = session.scalar(
                select(func.count()).select_from(m.Movement).where(m.Movement.instrument_id == rid)
            )
            first_movement = session.scalar(
                select(func.min(m.Movement.trade_date)).where(m.Movement.instrument_id == rid)
            )
            stale_days = price_settings.stale_price_days(session)
            price_rows = [
                (p.on_date, p.price)
                for p in session.execute(
                    select(m.Price.on_date, m.Price.price).where(
                        m.Price.instrument_id == rid, m.Price.needs_review.is_(False)
                    )
                )
            ]
            split_rows = [
                (r.trade_date, r.split_from, r.split_to)
                for r in session.execute(
                    select(m.Movement.trade_date, m.Movement.split_from, m.Movement.split_to).where(
                        m.Movement.instrument_id == rid,
                        m.Movement.type == MovementType.SPLIT,
                        m.Movement.split_from.is_not(None),
                        m.Movement.split_to.is_not(None),
                    )
                )
            ]
            base_currency = price_settings.base_currency(session)
            data["markers"] = [
                {"on": r.trade_date, "kind": r.type.value, "price": _unit_price(r)}
                for r in session.scalars(
                    select(m.Movement)
                    .where(
                        m.Movement.instrument_id == rid,
                        m.Movement.type.in_((MovementType.BUY, MovementType.SELL)),
                    )
                    .order_by(m.Movement.trade_date)
                    .limit(400)
                )
            ]
        today = engine.today if engine is not None else services.today()
        positions: list[dict[str, Any]] = []
        realized: list[Any] = []
        holdings: list[Any] = []
        returns: dict[str, dict[str, Any] | None] = {"ytd": None, "year": None, "since_start": None}
        left_out = engine is not None and bool(engine.gaps.account_ids & set(accounts))
        if engine is not None and left_out:
            fx_error = {"code": "E_FX_MISSING", "on": engine.gaps.first_on}
        if engine is not None and not left_out and rid in engine.ledger.instruments:
            scope = Scope(ScopeKind.INSTRUMENT, rid)
            try:
                for account_id in accounts:
                    if account_id in engine.ledger.accounts:
                        positions.append(
                            {
                                "account_id": account_id,
                                "units": engine.calc.units(account_id, rid, today),
                                "lots": engine.calc.lots(account_id, rid, today),
                            }
                        )
                realized = engine.calc.realized(scope, date(1900, 1, 1), today)
                holdings = engine.calc.holdings(scope, today)
                starts = {
                    "ytd": period_start("ytd", today),
                    "year": period_start("1y", today),
                    "since_start": first_movement,
                }
                for key, start in starts.items():
                    if start is not None and start <= today:
                        returns[key] = _period_view(engine.calc.summary(scope, start, today))
            except FxMissing as error:
                positions, realized, holdings = [], [], []
                returns = dict.fromkeys(returns)
                fx_error = _fx_error(error)
            except CalcError as error:  # e.g. conflicting splits: no figures, the page still opens
                positions, realized, holdings = [], [], []
                returns = dict.fromkeys(returns)
                calc_error = {"code": error.code, "on": error.on}
        by_year: dict[int, Decimal] = {}
        for gain in realized:
            by_year[gain.on.year] = by_year.get(gain.on.year, Decimal(0)) + gain.gain_base
        proportions = split_proportions(split_rows)
        changes = price_changes(
            MappingPriceSeries({rid: price_rows}),
            [
                (day, frm, to)
                for day, ratio in sorted(proportions.items())
                if ratio is not None
                for frm, to in (ratio,)
            ],
            rid,
            today,
            stale_price_days=stale_days,
            split_conflicts=[day for day, ratio in proportions.items() if ratio is None],
        )
        data.update(
            today=today,
            base_currency=base_currency,
            foreign_currency=data["currency"] != base_currency,
            fx_error=fx_error,
            calc_error=calc_error,
            positions=positions,
            position=_position_view(holdings),
            returns=returns,
            history={
                "since": first_movement,
                "short": ["year"]
                if first_movement is not None and period_start("1y", today) < first_movement
                else [],
                "late_ytd": first_movement is not None
                and period_start("ytd", today) < first_movement,
            },
            price_changes=[dataclasses.asdict(c) for c in changes],
            chart={"enabled": bool(data["movement_count"]), "default_range": "1y"},
            realized=realized,
            realized_by_year=[{"year": y, "gain": g} for y, g in sorted(by_year.items())],
            lookups=reference_names(services, actor, locale),
        )
        data["search_providers"] = search_providers()
        return data

    return respond(request, await run(load), page="instruments/detail.html")


@route("POST", "/instruments", A)
async def instrument_create(request: Request) -> Response:
    body = parse(InstrumentBody, await read_body(request))
    services, actor = sv(request), actor_of(request)

    def write() -> int:
        require_admin(actor)
        if not (body.isin or body.ticker or body.other_code) and body.kind != "other":
            raise ApiError(400, "E_INSTRUMENT_FORMAT")
        with acting_as(actor), services.factory.begin() as session:
            row = m.Instrument(**body.model_dump())
            session.add(row)
            session.flush()
            return row.id

    return created(id=await run(write))


@route("POST", "/instruments/{id:int}", A)
async def instrument_update(request: Request) -> Response:
    body = parse(InstrumentPatch, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row = row_or_404(session, m.Instrument, rid)
            for key in ("name", "kind", "asset_class", "pricing", "watch"):
                value = getattr(body, key)
                if value is not None:
                    setattr(row, key, value)
            if body.archived is not None:
                set_archived(row, body.archived)

    await run(write)
    return ok()


class WatchBody(Model):
    watch: bool = True


@route("POST", "/instruments/{id:int}/watch", A)
async def instrument_watch(request: Request) -> Response:
    body = parse(WatchBody, await read_body(request))
    services, actor, rid = sv(request), actor_of(request), path_id(request)

    def write() -> None:
        require_admin(actor)
        with acting_as(actor), services.factory.begin() as session:
            row_or_404(session, m.Instrument, rid).watch = body.watch

    await run(write)
    return ok()


class PortfolioExportQuery(Model):
    format: Literal["csv", "xlsx", "ods"] = "csv"


@route("GET", "/instruments/export", V)
async def portfolio_export(request: Request) -> Response:
    """The open positions of the Portfolio by securities account, with invested, value and
    unrealised gain in the base currency (0.1.0.dev15)."""
    query = parse_query(PortfolioExportQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def work() -> tuple[bytes, str]:
        require_viewer(actor)
        _ = translations(locale).gettext
        engine = services.summary.engine(actor)
        with services.factory() as session:
            views = {r.id: _instrument_view(r) for r in session.scalars(select(m.Instrument))}
            names: dict[int, str] = {
                i: n for i, n in session.execute(select(m.Account.id, m.Account.name))
            }
        # A file cannot show the warning of the page: refuse rather than leave rows out.
        if engine.gaps.account_ids:
            raise ApiError(409, "E_FX_MISSING")
        groups, _held, totals = _portfolio_groups(engine, views, names)  # errors: 409
        header = [
            _("Account"), _("Name"), "ISIN", _("Units"), _("Price"), _("Currency"),
            _("Price date"), _("Invested"), _("Value"), _("Unrealised gain"),
        ]  # fmt: skip
        rows: list[list[str | Decimal | date | None]] = []
        for g in groups:
            for r in g["rows"]:
                i = r["instrument"]
                rows.append([
                    g["name"], i["name"], i.get("isin"), r["units"], r["price"], i["currency"],
                    r["price_date"], calc_cell(r["cost_base"]), calc_cell(r["value_base"]),
                    calc_cell(r["unrealized_base"]),
                ])  # fmt: skip
        rows.append([
            _("Total"), None, None, None, None, None, None, calc_cell(totals.cost),
            calc_cell(totals.value), calc_cell(totals.unrealized),
        ])  # fmt: skip
        content, media = export_table("portfolio", ReportTable(header, rows), query.format,
                                      locale=locale)  # fmt: skip
        with services.factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="portfolio",
                detail={"format": query.format, "rows": len(rows)},
                actor=actor,
            )
        return content, media

    content, media = await run_export(actor, work)
    name = f"caudal-{'cartera' if locale == 'es' else 'portfolio'}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
