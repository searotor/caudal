"""Income, expenses and savings; categories and rules; bulk application job (SPEC 9, 5.10)."""

from __future__ import annotations

import contextlib
from datetime import date
from typing import Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Body, Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import json_response, respond, wants_json
from app.api.routes.common import actor_of, created, me, ok, parse_month, path_id, run, sv
from app.api.routing import route
from app.cashflow.categories import UNSET, BulkOptions, CategoryError, RuleInput
from app.cashflow.service import simulation_text
from app.core.textcheck import PlainText
from app.core.types import CategoryKind, Role
from app.prices.settings import base_currency

# ----------------------------------------------------------------------------- cashflow


class CashflowQuery(Model):
    account_id: int | None = Field(default=None, ge=1)
    months: int = Field(default=12, ge=1, le=60)
    end_month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")


@route("GET", "/cashflow", V)
async def cashflow_summary(request: Request) -> Response:
    query = parse_query(CashflowQuery, request)
    end = parse_month(query.end_month) if query.end_month else None
    svc = sv(request).cashflow
    series = await run(
        svc.series,
        actor_of(request),
        end_month=end,
        months=query.months,
        account_id=query.account_id,
    )
    return respond(request, {"months": series}, page="cashflow/index.html")


@route("GET", "/cashflow/series.json", V)
async def cashflow_series(request: Request) -> Response:
    query = parse_query(CashflowQuery, request)
    end = parse_month(query.end_month) if query.end_month else None
    svc = sv(request).cashflow
    series = await run(
        svc.series,
        actor_of(request),
        end_month=end,
        months=query.months,
        account_id=query.account_id,
    )
    return json_response({"months": series})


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
    account_id = parse_query(CashflowQuery, request).account_id
    report = await run(sv(request).cashflow.month, month, actor_of(request), account_id=account_id)
    return respond(request, report, page="cashflow/month.html")


# ----------------------------------------------------------------------------- categories


class CategoryQuery(Model):
    archived: bool = False


@route("GET", "/categories", V)
async def categories_tree(request: Request) -> Response:
    query = parse_query(CategoryQuery, request)
    actor, locale = actor_of(request), me(request).locale
    service = sv(request).categories

    def load() -> dict[str, Any]:
        full = service.tree(actor, locale, include_archived=True)
        data: dict[str, Any] = {
            "categories": [c for c in full if query.archived or not c.archived],
            # used by Caudal itself and archived with a version that allowed it
            "archived_in_use": [c for c in full if c.in_use_by_caudal and c.archived],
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
    )
    return ok()


class _CategoryPatch(Model):
    name: PlainText | None = Field(default=None, min_length=1, max_length=200)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    allow_factory_name: bool = False


class _ParentBody(Model):
    parent_id: int | None = Field(default=None, ge=1)


class ArchiveBody(Model):
    archived: bool = True


@route("POST", "/categories/{id:int}/archive", A)
async def category_archive(request: Request) -> Response:
    body = parse(ArchiveBody, await read_body(request))
    await run(
        sv(request).categories.archive_category,
        path_id(request),
        actor_of(request),
        archived=body.archived,
    )
    return ok()


@route("POST", "/categories/{id:int}/delete", A)
async def category_delete(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).categories.delete_category, path_id(request), actor_of(request))
    return ok()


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
