"""Prices: series, manual and CSV prices, refresh, sources and review (SPEC 9, 7)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Body, Model, parse, parse_query, read_body, read_upload
from app.api.errors import ApiError
from app.api.render import json_response, respond
from app.api.routes.common import actor_of, ok, path_id, run, sv
from app.api.routes.lookups import search_providers
from app.api.routing import route
from app.core.roles import require_admin, require_viewer
from app.db import models as m
from app.db.audit import acting_as
from app.db.repository import SqlLedgerRepository
from app.imports.types import ImportTarget, Limits
from app.prices.price_csv import MAX_BYTES as PRICE_CSV_BYTES
from app.prices.price_csv import MAX_ROWS as PRICE_CSV_ROWS

UPLOAD_LIMIT = Limits().max_bytes


def price_view(p: m.Price) -> dict[str, Any]:
    return {
        "id": p.id,
        "on_date": p.on_date,
        "price": p.price,
        "currency": p.currency,
        "source": p.source.value,
        "provider": p.provider,
        "needs_review": p.needs_review,
    }


def sources_of(session: Session, instrument_id: int) -> list[dict[str, Any]]:
    """The price sources of an instrument, in the order they are asked."""
    return [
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
            .where(m.InstrumentPriceSource.instrument_id == instrument_id)
            .order_by(m.InstrumentPriceSource.priority)
        )
    ]


class PriceSeriesQuery(Model):
    date_from: date | None = None
    limit: int = Field(default=1000, ge=1, le=5000)


@route("GET", "/prices/{instrument_id:int}", V)
async def price_series(request: Request) -> Response:
    query = parse_query(PriceSeriesQuery, request)
    services, actor = sv(request), actor_of(request)
    iid = path_id(request, "instrument_id")

    def load() -> dict[str, Any]:
        require_viewer(actor)
        with services.factory() as session:
            if session.get(m.Instrument, iid) is None:
                raise ApiError(404, "E_NOT_FOUND")
            stmt = select(m.Price).where(m.Price.instrument_id == iid)
            if query.date_from:
                stmt = stmt.where(m.Price.on_date >= query.date_from)
            rows = session.scalars(stmt.order_by(m.Price.on_date.desc()).limit(query.limit))
            prices = [price_view(p) for p in rows]
            sources = sources_of(session, iid)
        return {
            "instrument_id": iid,
            "prices": prices,
            "sources": sources,
            "search_providers": search_providers(),
        }

    return respond(request, await run(load), page="prices/series.html")


@route("GET", "/prices/import", A)
async def price_import_page(request: Request) -> Response:
    actor = actor_of(request)
    require_admin(actor)
    data = {"max_mib": PRICE_CSV_BYTES // 2**20, "max_rows": PRICE_CSV_ROWS}
    return respond(request, data, page="prices/import.html")


class ManualPriceBody(Model):
    instrument_id: int = Field(ge=1)
    on: date
    price: Decimal = Field(gt=0, max_digits=19, decimal_places=8)


@route("POST", "/prices/manual", A)
async def price_manual(request: Request) -> Response:
    body = parse(ManualPriceBody, await read_body(request))
    await run(
        sv(request).prices.set_manual, body.instrument_id, body.on, body.price, actor_of(request)
    )
    return ok()


@route("POST", "/prices/upload", A)
async def price_upload(request: Request) -> Response:
    raw = await read_body(request)
    data = await read_upload(raw, "file", UPLOAD_LIMIT)
    name = (raw.files["file"].filename or "prices.csv")[:255]
    preview = await run(sv(request).price_csv.preview, data, name, actor_of(request))
    return json_response(preview)


class HistoryFields(Model):
    profile_id: int | None = Field(default=None, ge=1)
    replace: bool = False


@route("POST", "/prices/{instrument_id:int}/history", A)
async def price_history(request: Request) -> Response:
    """A file with the past prices of this instrument (SPEC 16.4.9): the preview, or the
    profiles to choose from when it is not clear which one reads it."""
    raw = await read_body(request)
    fields = parse(HistoryFields, Body(fields=raw.fields))
    data = await read_upload(raw, "file", UPLOAD_LIMIT)
    services, actor = sv(request), actor_of(request)
    iid = path_id(request, "instrument_id")
    profile_id = fields.profile_id
    if profile_id is None:
        found = await run(services.importer.propose_price_profiles, data, services.catalog, actor)
        if len(found.verified) != 1:
            return json_response(found)
        profile_id = found.verified[0].profile_id
    preview = await run(
        services.importer.preview,
        data,
        profile_id,
        ImportTarget(instrument_id=iid, replace_prices=fields.replace),
        actor,
        file_name=(raw.files["file"].filename or "prices")[:255],
    )
    return json_response({"batch_id": preview.batch_id})


class RefreshBody(Model):
    """Empty: every instrument (the portfolio button). `instrument_id`: only that one."""

    instrument_id: int | None = Field(default=None, ge=1)
    history: bool = False  # the one-off whole history, sold instruments included (SPEC 7.5)


@route("POST", "/prices/refresh", A)
async def price_refresh(request: Request) -> Response:
    body = parse(RefreshBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    require_admin(actor)
    if body.history and body.instrument_id is not None:
        raise ApiError(400, "E_VALIDATION", extra={"fields": ["history"]})
    report = await services.prices.refresh_now(
        services.today(), body.instrument_id, history=body.history
    )
    services.data_changed()
    return json_response(report)


class ResolveBody(Model):
    provider: str = Field(min_length=1, max_length=20, pattern=r"^[a-z0-9_]+$")


@route("POST", "/prices/{instrument_id:int}/resolve", A)
async def price_resolve(request: Request) -> Response:
    body = parse(ResolveBody, await read_body(request))
    candidates = await sv(request).prices.resolve_source(
        path_id(request, "instrument_id"), body.provider, actor_of(request)
    )
    return json_response({"candidates": candidates})


class SourceBody(ResolveBody):
    symbol: str | None = Field(default=None, max_length=40)
    priority: int | None = Field(default=None, ge=1, le=9)
    enabled: bool | None = None
    remove: bool = False


@route("POST", "/prices/{instrument_id:int}/sources", A)
async def price_sources(request: Request) -> Response:
    """Unconfirmed source, reorder, enable/disable or remove (a new symbol needs confirming)."""
    body = parse(SourceBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    iid = path_id(request, "instrument_id")

    def work() -> None:
        require_admin(actor)
        if body.symbol is not None and not body.remove:
            services.prices.set_source(iid, body.provider, body.symbol, body.priority, actor)
            return
        with acting_as(actor), services.factory.begin() as session:
            row = session.get(m.InstrumentPriceSource, (iid, body.provider))
            if row is None:
                raise ApiError(404, "E_NOT_FOUND")
            if body.remove:
                session.delete(row)
                return
            if body.priority is not None:
                row.priority = body.priority
            if body.enabled is not None:
                row.enabled = body.enabled

    await run(work)
    return ok()


class ConfirmBody(ResolveBody):
    symbol: str = Field(min_length=1, max_length=40)
    priority: int | None = Field(default=None, ge=1, le=9)


@route("POST", "/prices/{instrument_id:int}/sources/confirm", A)
async def price_sources_confirm(request: Request) -> Response:
    body = parse(ConfirmBody, await read_body(request))
    await run(
        sv(request).prices.confirm_source,
        path_id(request, "instrument_id"),
        body.provider,
        body.symbol,
        body.priority,
        actor_of(request),
    )
    return ok()


class AcceptBody(Model):
    through: date | None = None


def _price_of(services: Any, price_id: int) -> tuple[int, date]:
    with services.factory() as session:
        row = session.get(m.Price, price_id)
        if row is None or not row.needs_review:
            raise ApiError(404, "E_NOT_FOUND")
        return row.instrument_id, row.on_date


@route("POST", "/prices/review/{price_id:int}/accept", A)
async def price_accept(request: Request) -> Response:
    body = parse(AcceptBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    pid = path_id(request, "price_id")

    def work() -> int:
        require_admin(actor)
        instrument_id, on = _price_of(services, pid)
        return services.prices.accept_review(instrument_id, on, actor, through=body.through)

    return ok(accepted=await run(work))


@route("POST", "/prices/review/{price_id:int}/reject", A)
async def price_reject(request: Request) -> Response:
    await read_body(request)
    services, actor = sv(request), actor_of(request)
    pid = path_id(request, "price_id")

    def work() -> None:
        require_admin(actor)
        instrument_id, on = _price_of(services, pid)
        with acting_as(actor), services.factory.begin() as session:
            row = session.get(m.Price, pid)
            if row is not None and row.needs_review:
                session.delete(row)
            accounts = frozenset(
                session.scalars(
                    select(m.Movement.account_id)
                    .where(m.Movement.instrument_id == instrument_id)
                    .distinct()
                )
            )
        SqlLedgerRepository(services.factory).invalidate_cache(accounts, on)

    await run(work)
    return ok()
