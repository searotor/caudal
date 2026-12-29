"""Assets, price indices, loans, loan payment links and net worth (SPEC 9, phase 8c).

Reading is `viewer`, every `POST` is `admin` with CSRF. A page gets the same dictionary as its
JSON plus the option lists of its forms (`lookups`). No query parameter carries an amount or a
name.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Body, Model, parse, parse_query, read_body, read_upload
from app.api.errors import ApiError
from app.api.render import is_htmx, json_response, respond, wants_json
from app.api.routes.common import actor_of, created, me, ok, path_id, run, run_export, sv
from app.api.routing import route
from app.core.calc.loan_links import LOAN_EVENT_LINK_MAX
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.db import models as m
from app.db.repository import base_currency
from app.wealth.assets import AssetInput, ValuationInput
from app.wealth.indices import CSV_MAX_BYTES, ManualSeriesInput
from app.wealth.links import default_window
from app.wealth.loan_costs import CostInput, LoanCostsService
from app.wealth.loans import (
    EventInput,
    EventPreviewInput,
    LoanInput,
    LoanPreviewInput,
    RateInput,
    RatePreviewInput,
)

_Id = Field(ge=1, le=2**62)


def _lookups(request: Request) -> dict[str, Any]:
    """Options of the forms: ids and names (the page level was already enforced)."""
    with sv(request).factory() as session:
        holders = [
            {"id": h.id, "name": h.display_name, "archived": h.archived_at is not None}
            for h in session.scalars(select(m.Holder).order_by(m.Holder.display_name))
        ]
        accounts = [
            {
                "id": a.id,
                "name": a.name,
                "currency": a.currency,
                "cash_tracking": a.cash_tracking,
                "archived": a.archived_at is not None,
            }
            for a in session.scalars(select(m.Account).order_by(m.Account.name))
        ]
        assets = [
            {"id": a.id, "name": a.name, "archived": a.archived_at is not None}
            for a in session.scalars(select(m.Asset).order_by(m.Asset.name))
        ]
        loans = [
            {"id": x.id, "name": x.name}
            for x in session.scalars(select(m.Loan).order_by(m.Loan.name))
        ]
        series = [
            {"id": s.id, "name": s.name, "active": s.active}
            for s in session.scalars(select(m.ValueSeries).order_by(m.ValueSeries.name))
        ]
        tables = [
            {"key": key, "norm": norm}
            for key, norm in session.execute(
                select(m.DepreciationTableRow.table_key, m.DepreciationTableRow.norm).distinct()
            )
        ]
        currency = base_currency(session)
    return {
        "currency": currency,
        "lookups": {
            "holders": holders,
            "accounts": accounts,
            "assets": assets,
            "loans": loans,
            "series": series,
            "tables": tables,
        },
    }


# ----------------------------------------------------------------------------- assets


class AssetsQuery(Model):
    class_: Literal["real_estate", "vehicle", "other"] | None = Field(default=None, alias="class")
    archived: int = Field(default=0, ge=0, le=1)


class RangeQuery(Model):
    range: Literal["1y", "5y", "all"] = "5y"


@route("GET", "/assets", V)
async def assets_list(request: Request) -> Response:
    query = parse_query(AssetsQuery, request)
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        items = services.assets.list(actor, asset_class=query.class_, archived=bool(query.archived))
        return {"items": items, **_lookups(request)}

    return respond(request, await run(load), page="assets/list.html")


@route("GET", "/assets/{id:int}", V)
async def asset_detail(request: Request) -> Response:
    services, actor, asset_id = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        data = services.assets.detail(actor, asset_id)
        return {**data, "lookups": _lookups(request)["lookups"]}

    return respond(request, await run(load), page="assets/detail.html")


@route("GET", "/assets/{id:int}/series.json", V)
async def asset_series(request: Request) -> Response:
    query = parse_query(RangeQuery, request)
    data = await run(sv(request).assets.series, actor_of(request), path_id(request), query.range)
    return respond(request, data)


@route("POST", "/assets", A)
async def asset_create(request: Request) -> Response:
    body = parse(AssetInput, await read_body(request))
    return created(id=await run(sv(request).assets.create, body, actor_of(request)))


@route("POST", "/assets/{id:int}", A)
async def asset_update(request: Request) -> Response:
    body = parse(AssetInput, await read_body(request))
    await run(sv(request).assets.update, path_id(request), body, actor_of(request))
    return ok()


class SellBody(Model):
    sold_on: date
    sale_price: Decimal | None = Field(default=None, ge=0, max_digits=19, decimal_places=4)
    unlink: bool = False


@route("POST", "/assets/{id:int}/sell", A)
async def asset_sell(request: Request) -> Response:
    body = parse(SellBody, await read_body(request))
    services, actor, asset_id = sv(request), actor_of(request), path_id(request)
    await run(
        services.assets.sell,
        asset_id,
        body.sold_on,
        body.sale_price,
        unlink=body.unlink,
        actor=actor,
    )
    return ok()


class ArchiveBody(Model):
    archived: bool = True


class EmptyBody(Model):
    pass


@route("POST", "/assets/{id:int}/archive", A)
async def asset_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    await run(
        sv(request).assets.archive, path_id(request), actor_of(request), archived=body.archived
    )
    return ok()


@route("POST", "/assets/{id:int}/delete", A)
async def asset_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).assets.delete, path_id(request), actor_of(request))
    return ok()


@route("POST", "/assets/{id:int}/valuations", A)
async def valuation_create(request: Request) -> Response:
    body = parse(ValuationInput, await read_body(request))
    services = sv(request)
    new = await run(services.assets.set_valuation, path_id(request), body, actor_of(request))
    return created(id=new)


@route("POST", "/assets/{id:int}/valuations/{vid:int}", A)
async def valuation_update(request: Request) -> Response:
    body = parse(ValuationInput, await read_body(request))
    await run(
        sv(request).assets.set_valuation,
        path_id(request),
        body,
        actor_of(request),
        valuation_id=path_id(request, "vid"),
    )
    return ok()


@route("POST", "/assets/{id:int}/valuations/{vid:int}/delete", A)
async def valuation_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(
        sv(request).assets.delete_valuation,
        path_id(request),
        path_id(request, "vid"),
        actor_of(request),
    )
    return ok()


# ----------------------------------------------------------------------------- indices


class PageQuery(Model):
    page: int = Field(default=1, ge=1, le=1000)


class SearchBody(Model):
    source: Literal["ine", "eurostat", "fhfa"]
    q: str = Field(min_length=1, max_length=60)


class ConfirmBody(Model):
    source: Literal["ine", "eurostat", "fhfa"]
    code: str = Field(min_length=1, max_length=60)


class SeriesPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=200)
    active: bool | None = None


class PointBody(Model):
    date: date
    value: str | Decimal = Field(union_mode="left_to_right")


class PointDeleteBody(Model):
    date: date


class ReviewBody(Model):
    date: date
    accept: bool


@route("GET", "/indices", V)
async def indices_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        return {"items": services.indices.list(actor), "sources": services.indices.sources(actor)}

    return respond(request, await run(load), page="indices/list.html")


@route("GET", "/indices/{id:int}", V)
async def index_detail(request: Request) -> Response:
    query = parse_query(PageQuery, request)
    data = await run(sv(request).indices.detail, actor_of(request), path_id(request), query.page)
    return respond(request, data, page="indices/detail.html")


@route("POST", "/indices/search", A)
async def index_search(request: Request) -> Response:
    body = parse(SearchBody, await read_body(request))
    found = await sv(request).indices.search(body.source, body.q, actor_of(request))
    return ok(candidates=found)


@route("POST", "/indices/confirm", A)
async def index_confirm(request: Request) -> Response:
    body = parse(ConfirmBody, await read_body(request))
    new = await sv(request).indices.confirm(body.source, body.code, actor_of(request))
    return created(id=new)


@route("POST", "/indices/upload", A)
async def index_upload(request: Request) -> Response:
    raw: Body = await read_body(request)
    parse(EmptyBody, raw)
    data = await read_upload(raw, "file", CSV_MAX_BYTES)
    result = await run(sv(request).indices.import_csv, data, actor_of(request))
    return ok(rows=result.rows, written=result.written, kept=result.kept)


@route("POST", "/indices/refresh", A)
async def index_refresh(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    report = await sv(request).indices.refresh(actor_of(request), force=True)
    return ok(sources=report.sources, failures=report.failures)


@route("POST", "/indices", A)
async def index_create(request: Request) -> Response:
    body = parse(ManualSeriesInput, await read_body(request))
    return created(id=await run(sv(request).indices.create_manual, body, actor_of(request)))


@route("POST", "/indices/{id:int}", A)
async def index_update(request: Request) -> Response:
    body = parse(SeriesPatch, await read_body(request))
    await run(
        sv(request).indices.update, path_id(request), body.name, body.active, actor_of(request)
    )
    return ok()


@route("POST", "/indices/{id:int}/delete", A)
async def index_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).indices.delete, path_id(request), actor_of(request))
    return ok()


@route("POST", "/indices/{id:int}/points", A)
async def point_set(request: Request) -> Response:
    body = parse(PointBody, await read_body(request))
    await run(
        sv(request).indices.set_point,
        path_id(request),
        body.date,
        body.value,
        actor_of(request),
    )
    return ok()


@route("POST", "/indices/{id:int}/points/delete", A)
async def point_delete(request: Request) -> Response:
    body = parse(PointDeleteBody, await read_body(request))
    await run(sv(request).indices.delete_point, path_id(request), body.date, actor_of(request))
    return ok()


@route("POST", "/indices/{id:int}/points/review", A)
async def point_review(request: Request) -> Response:
    body = parse(ReviewBody, await read_body(request))
    await run(
        sv(request).indices.review_point,
        path_id(request),
        body.date,
        body.accept,
        actor_of(request),
    )
    return ok()


# ----------------------------------------------------------------------------- loan links
# declared before /loans/{id} (SPEC 9)


class LinksQuery(Model):
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    loan: int | None = Field(default=None, ge=1, le=2**62)
    section: Literal["proposals", "ambiguous", "applied", "dismissed"] = "proposals"
    page: int = Field(default=1, ge=1, le=100_000)


class LinkKeyBody(Model):
    loan_id: int = _Id
    kind: Literal["installment"]
    seq: int = Field(ge=0, le=600)
    movement_id: int = _Id

    def key(self) -> tuple[int, str, int, int]:
        return (self.loan_id, self.kind, self.seq, self.movement_id)


class ApplyBody(Model):
    links: list[LinkKeyBody] = Field(default_factory=list, max_length=500)
    all: bool = False
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    loan: int | None = Field(default=None, ge=1, le=2**62)


@route("GET", "/loans/links", V)
async def loan_links_page(request: Request) -> Response:
    query = parse_query(LinksQuery, request)
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        require_viewer(actor)
        start, end = default_window(services.today())
        data = services.loan_links.links(
            actor,
            query.from_ or start,
            query.to or end,
            query.section,
            query.page,
            loan_id=query.loan,
        )
        return {**data, "lookups": _lookups(request)["lookups"]}

    data = await run(load)
    if is_htmx(request) and not wants_json(request):
        return respond(request, data, page="loans/_links.html")
    return respond(request, data, page="loans/links.html")


@route("POST", "/loans/links/apply", A)
async def loan_links_apply(request: Request) -> Response:
    body = parse(ApplyBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    if body.all:
        if body.links or body.from_ is None or body.to is None:
            raise ApiError(400, "E_VALIDATION")
        count = await run(
            services.loan_links.apply_all, actor, body.from_, body.to, loan_id=body.loan
        )
    else:
        count = await run(services.loan_links.apply, [x.key() for x in body.links], actor)
    return ok(applied=count)


@route("POST", "/loans/links/dismiss", A)
async def loan_links_dismiss(request: Request) -> Response:
    body = parse(LinkKeyBody, await read_body(request))
    await run(sv(request).loan_links.dismiss, body.key(), actor_of(request))
    return ok()


@route("POST", "/loans/links/{id:int}/undo", A)
async def loan_links_undo(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).loan_links.undo, path_id(request), actor_of(request))
    return ok()


@route("POST", "/loans/links/{id:int}/restore", A)
async def loan_links_restore(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).loan_links.restore, path_id(request), actor_of(request))
    return ok()


# ----------------------------------------------------------------------------- loans


class AssetShareBody(Model):
    asset_id: int = _Id
    share_pct: Decimal | None = Field(default=None, gt=0, le=100, max_digits=7, decimal_places=4)


class LoanAssetsBody(Model):
    assets: list[AssetShareBody] = Field(default_factory=list, max_length=20)


class ExportQuery(Model):
    format: Literal["csv", "xlsx", "ods"] = "csv"


@route("GET", "/loans", V)
async def loans_list(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        return {
            "items": services.loans.list(actor),
            "unlinked": services.budget.loans_unlinked(actor),
            **_lookups(request),
        }

    return respond(request, await run(load), page="loans/list.html")


@route("GET", "/loans/{id:int}", V)
async def loan_detail(request: Request) -> Response:
    services, actor, loan_id = sv(request), actor_of(request), path_id(request)

    def load() -> dict[str, Any]:
        data = services.loans.detail(actor, loan_id)
        data["schedule"] = services.loans.schedule(actor, loan_id)
        if not wants_json(request):  # /loans/{id}/events.json has them
            data["event_links"] = services.loan_links.events(actor, loan_id)
            data["costs"] = _costs(request).costs(actor, loan_id)
        return {**data, "lookups": _lookups(request)["lookups"]}

    return respond(request, await run(load), page="loans/detail.html")


@route("GET", "/loans/{id:int}/schedule.json", V)
async def loan_schedule_json(request: Request) -> Response:
    data = await run(sv(request).loans.schedule, actor_of(request), path_id(request))
    return respond(request, data)


@route("GET", "/loans/{id:int}/schedule/export", V)
async def loan_schedule_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    services, actor, loan_id = sv(request), actor_of(request), path_id(request)
    content, media = await run_export(
        actor,
        services.loans.export_schedule,
        actor,
        loan_id,
        query.format,
        locale=me(request).locale,
    )
    name = f"caudal-prestamo-{loan_id}-{services.today():%Y%m%d}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@route("POST", "/loans", A)
async def loan_create(request: Request) -> Response:
    body = parse(LoanInput, await read_body(request))
    return created(id=await run(sv(request).loans.create, body, actor_of(request)))


@route("POST", "/loans/preview", V, writes=False)
async def loan_preview(request: Request) -> Response:
    body = parse(LoanPreviewInput, await read_body(request))
    data = await run(sv(request).loans.preview, body, actor_of(request))
    return json_response(data)


@route("POST", "/loans/{id:int}/rates/preview", V, writes=False)
async def rate_preview(request: Request) -> Response:
    body = parse(RatePreviewInput, await read_body(request))
    services = sv(request)
    data = await run(services.loans.preview_rate, path_id(request), body, actor_of(request))
    return json_response(data)


@route("POST", "/loans/{id:int}/events/preview", V, writes=False)
async def event_preview(request: Request) -> Response:
    body = parse(EventPreviewInput, await read_body(request))
    services = sv(request)
    data = await run(services.loans.preview_event, path_id(request), body, actor_of(request))
    return json_response(data)


@route("POST", "/loans/{id:int}", A)
async def loan_update(request: Request) -> Response:
    body = parse(LoanInput, await read_body(request))
    warnings = await run(sv(request).loans.update, path_id(request), body, actor_of(request))
    return ok(**_warned(warnings))


@route("POST", "/loans/{id:int}/archive", A)
async def loan_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    await run(
        sv(request).loans.archive, path_id(request), actor_of(request), archived=body.archived
    )
    return ok()


@route("POST", "/loans/{id:int}/delete", A)
async def loan_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).loans.delete, path_id(request), actor_of(request))
    return ok()


@route("POST", "/loans/{id:int}/assets", A)
async def loan_assets(request: Request) -> Response:
    body = parse(LoanAssetsBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    require_admin(actor)
    await run(
        services.loans.set_assets,
        path_id(request),
        [(x.asset_id, x.share_pct) for x in body.assets],
        actor,
    )
    return ok()


@route("POST", "/loans/{id:int}/rates", A)
async def rate_create(request: Request) -> Response:
    body = parse(RateInput, await read_body(request))
    new = await run(sv(request).loans.set_rate, path_id(request), body, actor_of(request))
    return created(id=new)


@route("POST", "/loans/{id:int}/rates/{rid:int}", A)
async def rate_update(request: Request) -> Response:
    body = parse(RateInput, await read_body(request))
    await run(
        sv(request).loans.set_rate,
        path_id(request),
        body,
        actor_of(request),
        rate_id=path_id(request, "rid"),
    )
    return ok()


@route("POST", "/loans/{id:int}/rates/{rid:int}/delete", A)
async def rate_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(
        sv(request).loans.delete_rate,
        path_id(request),
        path_id(request, "rid"),
        actor_of(request),
    )
    return ok()


class DayQuery(Model):
    date: date


class MovementsBody(Model):
    movement_ids: list[Annotated[int, _Id]] = Field(min_length=1, max_length=LOAN_EVENT_LINK_MAX)


class EventLinkBody(MovementsBody):
    # the opening fee, written as charged apart, that the entry came without
    opening_fee: int | None = Field(default=None, ge=1, le=2**62)


def _warned(warnings: list[str]) -> dict[str, Any]:
    return {"warnings": warnings} if warnings else {}


@route("GET", "/loans/{id:int}/events.json", V)
async def loan_events(request: Request) -> Response:
    data = await run(sv(request).loan_links.events, actor_of(request), path_id(request))
    return respond(request, data)


@route("GET", "/loans/{id:int}/events/day.json", V)
async def loan_event_day(request: Request) -> Response:
    query = parse_query(DayQuery, request)
    services = sv(request)
    data = await run(services.loans.event_day, path_id(request), query.date, actor_of(request))
    return respond(request, data)


# {eid} is the id of the event, or 0 for the initial disbursement, that is not stored
@route("GET", "/loans/{id:int}/events/{eid:int}/movements", A)
async def loan_event_choices(request: Request) -> Response:
    services, actor = sv(request), actor_of(request)
    loan_id, seq = path_id(request), path_id(request, "eid")

    def load() -> dict[str, Any]:
        data = services.loan_links.choices(actor, loan_id, seq)
        return {**data, "lookups": _lookups(request)["lookups"]}

    return respond(request, await run(load), page="loans/event_movements.html")


@route("POST", "/loans/{id:int}/events/{eid:int}/link", A)
async def loan_event_link(request: Request) -> Response:
    body = parse(EventLinkBody, await read_body(request))
    await run(
        sv(request).loan_links.link_event,
        actor_of(request),
        path_id(request),
        path_id(request, "eid"),
        body.movement_ids,
        opening_fee=body.opening_fee,
    )
    return ok()


@route("POST", "/loans/{id:int}/events/{eid:int}/dismiss", A)
async def loan_event_dismiss(request: Request) -> Response:
    body = parse(MovementsBody, await read_body(request))
    await run(
        sv(request).loan_links.dismiss_event,
        actor_of(request),
        path_id(request),
        path_id(request, "eid"),
        body.movement_ids,
    )
    return ok()


@route("POST", "/loans/{id:int}/disbursements/link", A)
async def loan_disbursements_link(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    services = sv(request)
    count = await run(services.loan_links.link_disbursements, actor_of(request), path_id(request))
    return ok(applied=count)


@route("POST", "/loans/{id:int}/events", A)
async def event_create(request: Request) -> Response:
    body = parse(EventInput, await read_body(request))
    new, warnings = await run(
        sv(request).loans.set_event, path_id(request), body, actor_of(request)
    )
    return created(id=new, **_warned(warnings))


@route("POST", "/loans/{id:int}/events/{eid:int}", A)
async def event_update(request: Request) -> Response:
    body = parse(EventInput, await read_body(request))
    _id, warnings = await run(
        sv(request).loans.set_event,
        path_id(request),
        body,
        actor_of(request),
        event_id=path_id(request, "eid"),
    )
    return ok(**_warned(warnings))


@route("POST", "/loans/{id:int}/events/{eid:int}/delete", A)
async def event_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(
        sv(request).loans.delete_event,
        path_id(request),
        path_id(request, "eid"),
        actor_of(request),
    )
    return ok()


# ----------------------------------------------------------------------------- expenses of a loan


def _costs(request: Request) -> LoanCostsService:
    services = sv(request)
    return LoanCostsService(services.factory, today=services.today)


class NewCostQuery(Model):
    withheld_from: int | None = Field(default=None, ge=0, le=2**62)


@route("GET", "/loans/{id:int}/costs.json", V)
async def loan_costs(request: Request) -> Response:
    data = await run(_costs(request).costs, actor_of(request), path_id(request))
    return respond(request, data)


@route("GET", "/loans/{id:int}/costs/new", A)
async def loan_cost_new(request: Request) -> Response:
    query = parse_query(NewCostQuery, request)
    data = await run(
        _costs(request).form,
        actor_of(request),
        path_id(request),
        withheld_from=query.withheld_from,
    )
    return respond(request, data, page="loans/cost.html")


@route("GET", "/loans/{id:int}/costs/{cid:int}", A)
async def loan_cost_detail(request: Request) -> Response:
    data = await run(
        _costs(request).form,
        actor_of(request),
        path_id(request),
        cost_id=path_id(request, "cid"),
    )
    return respond(request, data, page="loans/cost.html")


@route("GET", "/loans/{id:int}/costs/{cid:int}/movements", A)
async def loan_cost_choices(request: Request) -> Response:
    actor, loan_id, cost_id = actor_of(request), path_id(request), path_id(request, "cid")

    def load() -> dict[str, Any]:
        data = _costs(request).choices(actor, loan_id, cost_id)
        return {**data, "lookups": _lookups(request)["lookups"]}

    return respond(request, await run(load), page="loans/event_movements.html")


@route("POST", "/loans/{id:int}/costs", A)
async def loan_cost_create(request: Request) -> Response:
    body = parse(CostInput, await read_body(request))
    new = await run(_costs(request).set_cost, actor_of(request), path_id(request), body)
    return created(id=new)


@route("POST", "/loans/{id:int}/costs/{cid:int}", A)
async def loan_cost_update(request: Request) -> Response:
    body = parse(CostInput, await read_body(request))
    await run(
        _costs(request).set_cost,
        actor_of(request),
        path_id(request),
        body,
        cost_id=path_id(request, "cid"),
    )
    return ok()


@route("POST", "/loans/{id:int}/costs/{cid:int}/link", A)
async def loan_cost_link(request: Request) -> Response:
    body = parse(MovementsBody, await read_body(request))
    await run(
        _costs(request).link,
        actor_of(request),
        path_id(request),
        path_id(request, "cid"),
        body.movement_ids,
    )
    return ok()


@route("POST", "/loans/{id:int}/costs/{cid:int}/undo", A)
async def loan_cost_unlink(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(_costs(request).unlink, actor_of(request), path_id(request), path_id(request, "cid"))
    return ok()


@route("POST", "/loans/{id:int}/costs/{cid:int}/use-paid", A)
async def loan_cost_use_paid(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(
        _costs(request).use_paid, actor_of(request), path_id(request), path_id(request, "cid")
    )
    return ok()


@route("POST", "/loans/{id:int}/costs/{cid:int}/delete", A)
async def loan_cost_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(_costs(request).delete, actor_of(request), path_id(request), path_id(request, "cid"))
    return ok()


# ----------------------------------------------------------------------------- net worth


class HolderQuery(Model):
    holder: int | None = Field(default=None, ge=1, le=2**62)


class NetWorthSeriesQuery(HolderQuery):
    range: Literal["1y", "5y", "all"] = "5y"


@route("GET", "/networth", V)
async def networth_page(request: Request) -> Response:
    query = parse_query(HolderQuery, request)
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        data = services.networth.today(actor, holder_id=query.holder)
        return {**data, "lookups": _lookups(request)["lookups"]}

    return respond(request, await run(load), page="networth/index.html")


@route("GET", "/charts/networth/series.json", V)
async def networth_series(request: Request) -> Response:
    query = parse_query(NetWorthSeriesQuery, request)
    data = await run(
        sv(request).networth.series, actor_of(request), query.range, holder_id=query.holder
    )
    return respond(request, data)
