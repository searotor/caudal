"""Forecast of income and expenses (SPEC 9, 5.8, 5.12): `/forecast*`.

Reading is `viewer`, every `POST` is `admin` with CSRF. The page and its `.json` get the same
dictionary; the pages also get the option lists of the forms (`lookups`).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Literal
from urllib.parse import urlencode

from pydantic import Field
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from app.api.access import A, V
from app.api.body import Body, Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import (
    actor_of,
    created,
    me,
    ok,
    parse_month,
    path_id,
    run,
    see_other,
    sv,
)
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.core.calc.cashflow import add_months, month_start
from app.core.calc.planned_links import OccurrenceRef
from app.forecast.actual import ACTUAL_MONTHS_BACK, SETTLE_MAX_DAYS
from app.forecast.service import Group, LinkKey, PlannedItemInput

LINKS_DEFAULT_DAYS = 90
_GROUP_KEY = r"^([0-9a-f]{64}|[0-9]{1,20})$"


def _lookups(request: Request, data: dict[str, Any]) -> dict[str, Any]:
    locale = me(request).locale
    lookups = reference_names(sv(request), actor_of(request), locale, with_categories=True)
    return {**data, "lookups": lookups}


@route("GET", "/forecast", V)
async def forecast_page(request: Request) -> Response:
    data = await run(sv(request).forecast.scenarios, actor_of(request))
    return respond(request, data, page="forecast/projection.html")


@route("GET", "/forecast/scenarios.json", V)
async def forecast_scenarios(request: Request) -> Response:
    return respond(request, await run(sv(request).forecast.scenarios, actor_of(request)))


@route("GET", "/forecast/calendar", V)
async def forecast_calendar_page(request: Request) -> Response:
    def load() -> dict[str, Any]:
        return _lookups(request, sv(request).forecast.calendar(actor_of(request)))

    return respond(request, await run(load), page="forecast/calendar.html")


@route("GET", "/forecast/calendar.json", V)
async def forecast_calendar(request: Request) -> Response:
    return respond(request, await run(sv(request).forecast.calendar, actor_of(request)))


# ----------------------------------------------------------------------------- planned items


@route("GET", "/forecast/items", V)
async def forecast_items(request: Request) -> Response:
    locale = me(request).locale

    def load() -> dict[str, Any]:
        data = sv(request).forecast.items(actor_of(request), locale=locale)
        return _lookups(request, data)

    return respond(request, await run(load), page="forecast/items.html")


@route("POST", "/forecast/items", A)
async def forecast_item_create(request: Request) -> Response:
    body = parse(PlannedItemInput, await read_body(request))
    return created(id=await run(sv(request).forecast.create_item, body, actor_of(request)))


@route("POST", "/forecast/items/{id:int}", A)
async def forecast_item_update(request: Request) -> Response:
    body = parse(PlannedItemInput, await read_body(request))
    await run(sv(request).forecast.update_item, path_id(request), body, actor_of(request))
    return ok()


@route("POST", "/forecast/items/{id:int}/deactivate", A)
async def forecast_item_deactivate(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).forecast.deactivate_item, path_id(request), actor_of(request))
    return ok()


class LoanPairBody(Model):
    loan_id: int = Field(ge=1, le=2**62)
    item_id: int = Field(ge=1, le=2**62)


@route("POST", "/forecast/loan-duplicates/distinct", A)
async def forecast_loan_distinct(request: Request) -> Response:
    body = parse(LoanPairBody, await read_body(request))
    await run(
        sv(request).forecast.set_loan_distinct,
        body.loan_id,
        body.item_id,
        True,
        actor_of(request),
    )
    return ok()


@route("POST", "/forecast/loan-duplicates/restore", A)
async def forecast_loan_distinct_restore(request: Request) -> Response:
    body = parse(LoanPairBody, await read_body(request))
    await run(
        sv(request).forecast.set_loan_distinct,
        body.loan_id,
        body.item_id,
        False,
        actor_of(request),
    )
    return ok()


@route("POST", "/forecast/items/{id:int}/delete", A)
async def forecast_item_delete(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).forecast.delete_item, path_id(request), actor_of(request))
    return ok()


# ----------------------------------------------------------------------------- proposals


class ProposalsQuery(Model):
    section: Literal["proposals", "dismissed"] = "proposals"


class GroupBody(Model):
    direction: Literal["income", "expense"]
    group_kind: Literal["counterparty", "category"]
    group_key: str = Field(pattern=_GROUP_KEY)

    def group(self) -> Group:
        return self.direction, (self.group_kind, self.group_key)


class AcceptBody(GroupBody):
    rule: str = Field(pattern=r"^(monthly:|quarterly:|yearly:|months:[0-9]{1,2},[0-9]{1,2})$")


@route("GET", "/forecast/proposals", V)
async def forecast_proposals(request: Request) -> Response:
    query = parse_query(ProposalsQuery, request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        data = sv(request).forecast.proposals(actor_of(request), query.section, locale=locale)
        return _lookups(request, data)

    return respond(
        request,
        await run(load),
        page="forecast/proposals.html",
        fragment="forecast/_proposals.html",
    )


@route("POST", "/forecast/proposals/accept", A)
async def forecast_proposal_accept(request: Request) -> Response:
    raw = await read_body(request)
    fields = dict(raw.fields)
    group_fields = {
        k: fields.pop(k) for k in ("group_kind", "group_key", "rule") if k in fields
    } | {k: fields[k] for k in ("direction",) if k in fields}
    accept = parse(AcceptBody, Body(fields=group_fields))
    item = parse(PlannedItemInput, Body(fields=fields))
    new_id = await run(
        sv(request).forecast.accept_proposal, accept.group(), accept.rule, item, actor_of(request)
    )
    return created(id=new_id)


@route("POST", "/forecast/proposals/dismiss", A)
async def forecast_proposal_dismiss(request: Request) -> Response:
    body = parse(GroupBody, await read_body(request))
    await run(sv(request).forecast.dismiss_proposal, body.group(), actor_of(request))
    return ok()


@route("POST", "/forecast/proposals/{id:int}/restore", A)
async def forecast_proposal_restore(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).forecast.restore_proposal, path_id(request), actor_of(request))
    return ok()


# ----------------------------------------------------------------------------- planned vs real


class ActualQuery(Model):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    section: Literal["proposals", "ambiguous", "applied", "dismissed"] = "proposals"
    page: int = Field(default=1, ge=1, le=10_000)


class LinkBody(Model):
    item_id: int = Field(ge=1, le=2**62)
    due: date
    movement_id: int = Field(ge=1, le=2**62)

    def key(self) -> LinkKey:
        return OccurrenceRef(self.item_id, self.due), self.movement_id


class ApplyBody(Model):
    links: list[LinkBody] | None = Field(default=None, min_length=1, max_length=500)
    all: Literal["1", 1] | None = None
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None


class LinksQuery(ActualQuery):
    # «Already received / paid»: the planned date to choose a movement for
    item_id: int | None = Field(default=None, ge=1, le=2**62)
    due: date | None = None


@route("GET", "/forecast/links", V)
async def forecast_links_page(request: Request) -> Response:
    """The planned items of a month against their movements, and the links between them."""
    query = parse_query(LinksQuery, request)

    def load() -> dict[str, Any]:
        service, actor, today = sv(request).forecast, actor_of(request), sv(request).today()
        current = month_start(today)
        month = parse_month(query.month) if query.month else current
        oldest = add_months(current, -ACTUAL_MONTHS_BACK)
        start = query.from_ or today - timedelta(days=LINKS_DEFAULT_DAYS)
        # up to the furthest date that «Already received» can link: a link is never out of sight
        end = query.to or today + timedelta(days=SETTLE_MAX_DAYS)
        return _lookups(
            request,
            {
                "month": f"{month:%Y-%m}",
                "prev": f"{add_months(month, -1):%Y-%m}" if oldest < month <= current else None,
                "next": f"{add_months(month, 1):%Y-%m}" if oldest <= month < current else None,
                "planned": service.actual(actor, month) if oldest <= month <= current else None,
                "links": service.links(actor, start, end, query.section, query.page),
                "settle": service.settle_options(query.item_id, query.due, actor)
                if query.item_id is not None and query.due is not None
                else None,
            },
        )

    return respond(request, await run(load), page="forecast/links.html")


def _to_links(request: Request) -> RedirectResponse:
    """The page that took the place of these ones, with the same filters."""
    query = urlencode(request.query_params.multi_items())
    base = getattr(request.state, "ingress_path", "")
    return see_other(f"{base}/forecast/links{'?' + query if query else ''}")


@route("GET", "/forecast/actual", V)
async def forecast_actual(request: Request) -> Response:
    query = parse_query(ActualQuery, request)
    if query.month:
        parse_month(query.month)
    return _to_links(request)


@route("POST", "/forecast/links/apply", A)
async def forecast_links_apply(request: Request) -> Response:
    body = parse(ApplyBody, await read_body(request))
    service, actor = sv(request).forecast, actor_of(request)
    if body.links is not None and body.all is None:
        n = await run(service.apply_links, [x.key() for x in body.links], actor)
    elif body.all is not None and body.links is None and body.from_ and body.to:
        n = await run(service.apply_all, body.from_, body.to, actor)
    else:
        raise ApiError(400, "E_VALIDATION")
    return ok(applied=n)


class SettleQuery(Model):
    item_id: int = Field(ge=1, le=2**62)
    due: date


@route("GET", "/forecast/settle", A)
async def forecast_settle_page(request: Request) -> Response:
    parse_query(SettleQuery, request)
    return _to_links(request)


@route("POST", "/forecast/settle", A)
async def forecast_settle(request: Request) -> Response:
    body = parse(LinkBody, await read_body(request))
    return ok(applied=await run(sv(request).forecast.settle, body.key(), actor_of(request)))


@route("POST", "/forecast/links/dismiss", A)
async def forecast_links_dismiss(request: Request) -> Response:
    body = parse(LinkBody, await read_body(request))
    await run(sv(request).forecast.dismiss_link, body.key(), actor_of(request))
    return ok()


@route("POST", "/forecast/links/{id:int}/undo", A)
async def forecast_link_undo(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).forecast.undo_link, path_id(request), actor_of(request))
    return ok()


@route("POST", "/forecast/links/{id:int}/restore", A)
async def forecast_link_restore(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).forecast.restore_link, path_id(request), actor_of(request))
    return ok()
