"""Income, expenses and savings; categories and rules; bulk application job (SPEC 9, 5.10)."""

from __future__ import annotations

import contextlib
from datetime import date
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Body, Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import json_response, respond, wants_json
from app.api.routes.common import actor_of, created, me, ok, parse_month, path_id, run, sv
from app.api.routes.lookups import reference_names
from app.api.routes.movements import (
    PAGE_SIZE,
    SEARCH_MAX_CHARS,
    MovementsQuery,
    movement_conditions,
)
from app.api.routing import route
from app.api.serialize import to_jsonable
from app.cashflow.categories import (
    UNSET,
    BulkOptions,
    CategoryError,
    Existing,
    RuleInput,
)
from app.cashflow.reassign import leftover_movements, leftovers
from app.cashflow.service import simulation_text
from app.core.calc.model import MonthStats
from app.core.roles import require_viewer
from app.core.textcheck import PlainText
from app.core.types import CategoryKind, Role
from app.db import models as m
from app.prices.settings import base_currency

# ----------------------------------------------------------------------------- cashflow


class CashflowQuery(Model):
    account_id: int | None = Field(default=None, ge=1)
    months: int = Field(default=12, ge=1, le=60)
    end_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")
    xo: int | None = Field(default=None, ge=0, le=1)  # without extraordinary movements


async def _months(request: Request) -> list[MonthStats]:
    query = parse_query(CashflowQuery, request)
    end = parse_month(query.end_month) if query.end_month else None
    svc = sv(request).cashflow
    return await run(
        svc.series,
        actor_of(request),
        end_month=end,
        months=query.months,
        account_id=query.account_id,
        without_extraordinary=query.xo == 1,
    )


@route("GET", "/cashflow", V)
async def cashflow_summary(request: Request) -> Response:
    query = parse_query(CashflowQuery, request)
    data: dict[str, Any] = {"months": await _months(request)}
    if query.xo == 1:
        data["set_aside"] = await run(
            sv(request).cashflow.set_aside,
            actor_of(request),
            end_month=parse_month(query.end_month) if query.end_month else None,
            months=query.months,
            account_id=query.account_id,
        )
    return respond(request, data, page="cashflow/index.html")


@route("GET", "/cashflow/series.json", V)
async def cashflow_series(request: Request) -> Response:
    return json_response({"months": await _months(request)})


@route("GET", "/cashflow/bridge.json", V)
async def cashflow_bridge(request: Request) -> Response:
    query = parse_query(CashflowQuery, request)
    end = parse_month(query.end_month) if query.end_month else None
    bridge = await run(
        sv(request).cashflow.bridge_series, actor_of(request), end_month=end, months=query.months
    )
    return json_response(bridge)


class ProjectionQuery(Model):
    r: str | None = Field(default=None, max_length=12)
    s_window: str | None = Field(default=None, max_length=4)
    months: str | None = Field(default=None, max_length=4)


async def _projection(request: Request) -> dict[str, Any]:
    query = parse_query(ProjectionQuery, request)
    projection = await run(
        sv(request).cashflow.projection,
        actor_of(request),
        return_pct=query.r,
        savings_window=query.s_window,
        horizon_months=query.months,
    )
    with sv(request).factory() as session:
        currency = base_currency(session)
    return {
        "currency": currency,
        "projection": projection,
        "simulation_text": simulation_text(me(request).locale),  # always shown (criterion 9-9a)
    }


@route("GET", "/cashflow/projection.json", V)
async def cashflow_projection_json(request: Request) -> Response:
    return json_response(await _projection(request))


@route("GET", "/cashflow/projection", V)
async def cashflow_projection(request: Request) -> Response:
    data = await _projection(request)
    if wants_json(request):
        return json_response(data)
    return respond(request, data, page="cashflow/savings.html")


@route("GET", "/cashflow/{month}", V)
async def cashflow_month(request: Request) -> Response:
    month = parse_month(str(request.path_params["month"]))
    query = parse_query(CashflowQuery, request)
    svc = sv(request).cashflow
    report = await run(
        svc.month,
        month,
        actor_of(request),
        account_id=query.account_id,
        without_extraordinary=query.xo == 1,
    )
    if query.xo != 1:
        return respond(request, report, page="cashflow/month.html")
    aside = await run(
        svc.set_aside, actor_of(request), end_month=month, months=1, account_id=query.account_id
    )
    return respond(request, {**to_jsonable(report), "set_aside": aside}, page="cashflow/month.html")


# ----------------------------------------------------------------------------- categories


class CategoryQuery(Model):
    archived: bool = False


@route("GET", "/categories", V)
async def categories_tree(request: Request) -> Response:
    query = parse_query(CategoryQuery, request)
    actor, locale = actor_of(request), me(request).locale
    service = sv(request).categories

    def load() -> dict[str, Any]:
        full = service.tree(actor, locale, include_archived=True, today=sv(request).today())
        data: dict[str, Any] = {
            "categories": [c for c in full if query.archived or not c.archived],
            # used by Caudal itself and archived with a version that allowed it
            "archived_in_use": [c for c in full if c.in_use_by_caudal and c.archived],
            # what is still directly in a category that now has subcategories (16.2.2)
            "reassign": leftovers(sv(request).factory, actor),
        }
        if actor.role is Role.ADMIN:
            data["uses"] = service.uses(actor)
        return data

    return respond(request, await run(load), page="categories/index.html")


class CategoryCreate(Model):
    name: PlainText = Field(min_length=1, max_length=200)
    parent_id: int | None = Field(default=None, ge=1)
    kind: CategoryKind | None = None
    # the name is the original one of a category that was renamed, and it is wanted anyway
    allow_factory_name: bool = False
    # there is another one with almost this name, and this one is wanted anyway
    allow_similar: bool = False
    # its parent's movements, rules and planned items, when it is its first subcategory
    existing: Existing = "later"


@route("POST", "/categories", A)
async def category_create(request: Request) -> Response:
    body = parse(CategoryCreate, await read_body(request))
    cid = await run(
        sv(request).categories.create_category,
        body.name,
        actor_of(request),
        parent_id=body.parent_id,
        kind=body.kind,
        allow_factory_name=body.allow_factory_name,
        allow_similar=body.allow_similar,
        existing=body.existing,
        locale=me(request).locale,
    )
    return created(id=cid)


@route("POST", "/categories/{id:int}", A)
async def category_update(request: Request) -> Response:
    raw = await read_body(request)
    parent: Any = UNSET
    if "parent_id" in raw.fields:
        value = raw.fields["parent_id"]
        parent = None if value in (None, "", "null") else value
        if parent is not None:
            # only this field: the model refuses the rest of the form (name, order)
            parent = parse(_ParentBody, Body(fields={"parent_id": value})).parent_id
    rest = {k: v for k, v in raw.fields.items() if k != "parent_id"}
    body = parse(_CategoryPatch, Body(fields=rest))
    await run(
        sv(request).categories.update_category,
        path_id(request),
        actor_of(request),
        name=body.name,
        parent_id=parent,
        sort_order=body.sort_order,
        allow_factory_name=body.allow_factory_name,
        existing=body.existing,
        locale=me(request).locale,
    )
    return ok()


class _CategoryPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=200)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    allow_factory_name: bool = False
    existing: Existing = "later"  # when it moves into a category without subcategories


class _NoBody(Model):
    pass


class _ParentBody(Model):
    parent_id: int | None = Field(default=None, ge=1)


class ArchiveBody(Model):
    archived: bool = True
    existing: Existing = "later"  # when it is restored as the first active subcategory


@route("POST", "/categories/{id:int}/archive", A)
async def category_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    await run(
        sv(request).categories.archive_category,
        path_id(request),
        actor_of(request),
        archived=body.archived,
        existing=body.existing,
        locale=me(request).locale,
    )
    return ok()


@route("POST", "/categories/{id:int}/other", A)
async def category_other(request: Request) -> Response:
    """«Create «Other»» in a category that has subcategories and none called so."""
    parse(_NoBody, await read_body(request))
    other_id = await run(
        sv(request).categories.ensure_other,
        path_id(request),
        actor_of(request),
        locale=me(request).locale,
    )
    return ok(id=other_id)


@route("POST", "/categories/{id:int}/delete", A)
async def category_delete(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).categories.delete_category, path_id(request), actor_of(request))
    return ok()


class ReassignQuery(Model):
    category_id: int | None = Field(default=None, ge=1, le=2**62)  # none: the first affected
    account_id: int | None = Field(default=None, ge=1, le=2**62)
    date_from: date | None = None
    date_to: date | None = None
    search: str | None = Field(default=None, max_length=SEARCH_MAX_CHARS)
    page: int = Field(default=1, ge=1, le=100_000)


@route("GET", "/categories/reassign", V)
async def categories_reassign(request: Request) -> Response:
    """What is still directly in the categories that now have subcategories: the movements of one
    of them, a page at a time, and its rules and planned items."""
    query = parse_query(ReassignQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_viewer(actor)
        groups = leftovers(services.factory, actor)
        chosen = query.category_id or (groups[0].category_id if groups else None)
        wanted = [g.category_id for g in groups if g.category_id == chosen]
        filters = MovementsQuery(
            account_id=query.account_id,
            date_from=query.date_from,
            date_to=query.date_to,
            search=query.search,
        )
        with services.factory() as session:
            conditions = [leftover_movements(wanted), *movement_conditions(session, filters)]
            total = session.scalar(select(func.count()).select_from(m.Movement).where(*conditions))
            rows = session.scalars(
                select(m.Movement)
                .where(*conditions)
                .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
                .limit(PAGE_SIZE)
                .offset((query.page - 1) * PAGE_SIZE)
            ).all()
            items = [
                {
                    "id": r.id,
                    "account_id": r.account_id,
                    "trade_date": r.trade_date,
                    "amount": r.amount,
                    "currency": r.currency,
                    "description": r.description,
                    "counterparty": r.counterparty,
                    "category_id": r.category_id,
                    "category_source": None
                    if r.category_source is None
                    else r.category_source.value,
                    "note": r.note,
                }
                for r in rows
            ]
        planned = services.forecast.items(actor, locale=locale)["items"] if wanted else []
        return {
            "groups": groups,
            "category_id": chosen,
            "items": items,
            "total": total or 0,
            "page": query.page,
            "page_size": PAGE_SIZE,
            "rules": [r for r in services.categories.rules(actor) if r.category_id in wanted],
            "planned_items": [p for p in planned if p["category_id"] in wanted],
            "lookups": reference_names(services, actor, locale, with_categories=True),
        }

    return respond(request, await run(load), page="categories/reassign.html")


# ----------------------------------------------------------------------------- rules


@route("GET", "/categories/rules", V)
async def rules_list(request: Request) -> Response:
    actor = actor_of(request)
    rules = await run(sv(request).categories.rules, actor)
    data: dict[str, Any] = {"rules": rules}
    raw = request.query_params.get("from_movement", "")
    if actor.role is Role.ADMIN and raw.isdecimal() and 0 < len(raw) <= 9:
        # «Create rule» from a movement: the form opens with the proposal (nothing is written).
        with contextlib.suppress(CategoryError):  # not a movement a rule can come from
            data["proposal"] = await run(sv(request).categories.propose_rule, int(raw), actor)
    return respond(request, data, page="categories/rules.html")


class RuleBody(Model):
    field: Literal["description", "counterparty"]
    op: Literal["equals", "starts_with", "contains"]
    value: str = Field(min_length=1, max_length=400)
    category_id: int = Field(ge=1)
    sign: Literal["any", "positive", "negative"] = "any"
    account_id: int | None = Field(default=None, ge=1)
    priority: int | None = Field(default=None, ge=1, le=1_000_000)
    active: bool = True

    def to_input(self) -> RuleInput:
        return RuleInput(**self.model_dump())


@route("POST", "/categories/rules", A)
async def rule_create(request: Request) -> Response:
    body = parse(RuleBody, await read_body(request))
    rid = await run(sv(request).categories.create_rule, body.to_input(), actor_of(request))
    return created(id=rid)


class ReorderBody(Model):
    ids: list[int] = Field(min_length=1, max_length=500)


@route("POST", "/categories/rules/reorder", A)
async def rules_reorder(request: Request) -> Response:
    body = parse(ReorderBody, await read_body(request))
    await run(sv(request).categories.reorder_rules, body.ids, actor_of(request))
    return ok()


class ApplyBody(Model):
    date_from: date | None = None
    date_to: date | None = None
    only_uncategorized: bool = True

    def options(self) -> BulkOptions:
        return BulkOptions(self.date_from, self.date_to, self.only_uncategorized)


@route("POST", "/categories/rules/apply/preview", A, writes=False)
async def rules_apply_preview(request: Request) -> Response:
    body = parse(ApplyBody, await read_body(request))
    preview = await run(sv(request).categories.bulk_preview, body.options(), actor_of(request))
    return json_response(preview)


class ApplyConfirm(ApplyBody):
    fingerprint: str = Field(min_length=8, max_length=128, pattern=r"^[0-9a-f]+$")


@route("POST", "/categories/rules/apply/confirm", A)
async def rules_apply_confirm(request: Request) -> Response:
    """Starts the bulk application as ONE background job; poll ``apply/status/{job_id}``."""
    body = parse(ApplyConfirm, await read_body(request))
    status = sv(request).bulk.submit(body.options(), body.fingerprint, actor_of(request))
    return json_response(status.as_dict(), status=202)


@route("GET", "/categories/rules/apply/status/{job_id}", A)
async def rules_apply_status(request: Request) -> Response:
    job_id = str(request.path_params["job_id"])
    status = sv(request).bulk.status(job_id) if len(job_id) <= 32 else None
    if status is None:
        raise ApiError(404, "E_NOT_FOUND")
    return json_response(status.as_dict())


@route("POST", "/categories/rules/from-movement/{movement_id:int}", A)
async def rule_from_movement(request: Request) -> Response:
    await read_body(request)
    proposal = await run(
        sv(request).categories.propose_rule, path_id(request, "movement_id"), actor_of(request)
    )
    return json_response(proposal)


@route("POST", "/categories/rules/{id:int}", A)
async def rule_update(request: Request) -> Response:
    body = parse(RuleBody, await read_body(request))
    await run(
        sv(request).categories.update_rule, path_id(request), body.to_input(), actor_of(request)
    )
    return ok()


@route("POST", "/categories/rules/{id:int}/delete", A)
async def rule_delete(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).categories.delete_rule, path_id(request), actor_of(request))
    return ok()
