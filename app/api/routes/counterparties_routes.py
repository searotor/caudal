"""Counterparties (SPEC 16.2.7): `GET /counterparties` for `viewer`, the changes for `admin`.

Keys travel in request bodies only; no name or text goes in a URL, except what the user types in
the search, as in Movements."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.render import respond
from app.api.routes.common import actor_of, created, ok, path_id, run, sv
from app.api.routing import route
from app.cashflow.counterparties import MAX_GROUP_KEYS, MAX_NAME
from app.core.textcheck import PlainText

Key = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class MergeBody(Model):
    keys: list[Key] = Field(min_length=2, max_length=MAX_GROUP_KEYS)
    name: PlainText = Field(min_length=1, max_length=MAX_NAME)


class CounterpartiesQuery(Model):
    search: str | None = Field(default=None, max_length=100)


class RenameBody(Model):
    name: PlainText = Field(min_length=1, max_length=MAX_NAME)


class SplitBody(Model):
    keys: list[Key] = Field(min_length=1, max_length=MAX_GROUP_KEYS)


class DeleteBody(Model):
    pass


class DismissBody(Model):
    keys: list[Key] = Field(min_length=2, max_length=2)


@route("GET", "/counterparties", V)
async def counterparties_page(request: Request) -> Response:
    query = parse_query(CounterpartiesQuery, request)
    data = await run(sv(request).counterparties.page, actor_of(request), query.search or "")
    return respond(request, data, page="counterparties/index.html")


@route("POST", "/counterparties/merge", A)
async def counterparties_merge(request: Request) -> Response:
    body = parse(MergeBody, await read_body(request))
    ident = await run(sv(request).counterparties.merge, actor_of(request), body.keys, body.name)
    return created(id=ident)


@route("POST", "/counterparties/proposals/dismiss", A)
async def counterparties_dismiss(request: Request) -> Response:
    body = parse(DismissBody, await read_body(request))
    await run(sv(request).counterparties.dismiss, actor_of(request), *body.keys)
    return ok()


@route("POST", "/counterparties/{id:int}/rename", A)
async def counterparties_rename(request: Request) -> Response:
    body = parse(RenameBody, await read_body(request))
    await run(sv(request).counterparties.rename, actor_of(request), path_id(request), body.name)
    return ok()


@route("POST", "/counterparties/{id:int}/split", A)
async def counterparties_split(request: Request) -> Response:
    body = parse(SplitBody, await read_body(request))
    await run(sv(request).counterparties.split, actor_of(request), path_id(request), body.keys)
    return ok()


@route("POST", "/counterparties/{id:int}/delete", A)
async def counterparties_delete(request: Request) -> Response:
    parse(DeleteBody, await read_body(request))
    await run(sv(request).counterparties.delete, actor_of(request), path_id(request))
    return ok()
