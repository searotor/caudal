"""Advances to justify (SPEC 16.3.10): money of someone else that goes through the accounts."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.advances.service import (
    MAX_ITEMS,
    AdvanceError,
    AdvancesService,
    CloseChoice,
    Reason,
)
from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError, domain_error
from app.api.render import respond
from app.api.routes.common import actor_of, created, me, ok, path_id, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.core.textcheck import PlainText
from app.db.types import DOMAIN_LIMIT

_CONFLICTS = frozenset({"E_ADVANCE_MOVEMENT", "E_ADVANCE_CLOSED", "E_ADVANCE_STALE"})
_MovementId = Annotated[int, Field(ge=1, le=2**62)]


class AdvanceBody(Model):
    name: PlainText = Field(min_length=1, max_length=120)
    entity: PlainText | None = Field(default=None, min_length=1, max_length=120)


class NewAdvanceBody(AdvanceBody):
    ids: list[_MovementId] = Field(default_factory=list, max_length=MAX_ITEMS)


class ItemsBody(Model):
    ids: list[_MovementId] = Field(min_length=1, max_length=MAX_ITEMS)


class OwnBody(Model):
    own: Decimal = Field(default=Decimal(0), ge=0, lt=DOMAIN_LIMIT, max_digits=19, decimal_places=4)


class CloseBody(Model):
    choice: CloseChoice | None = None
    pending: Decimal | None = Field(
        default=None, gt=-DOMAIN_LIMIT, lt=DOMAIN_LIMIT, max_digits=19, decimal_places=4
    )


class EmptyBody(Model):
    pass


class ExportQuery(Model):
    format: Literal["csv", "xlsx", "ods"] = "csv"


def _service(request: Request) -> AdvancesService:
    services = sv(request)
    return AdvancesService(services.factory, today=services.today)


def _why(request: Request, reason: Reason) -> str:
    _ = sv(request).translations(me(request).locale).gettext
    texts: dict[Reason, str] = {
        "transfer": _("It is a transfer between your own accounts."),
        "securities": _("It is an operation with securities."),
        "adjustment": _("It is not an entry or a charge of money."),
        "loan": _("It is linked to a loan. Undo that link first."),
        "deposit": _("It opens or closes a deposit. Undo the deposit first."),
        "planned": _("It is linked to a planned item. Undo that link first."),
        "currency": _("It is in another currency."),
        "taken": _("It is already in an advance. Take it out of it first."),
    }
    return texts[reason]


async def _write[T](request: Request, fn: Callable[..., T], *args: Any) -> T:
    """`run`, with the reason a movement was refused as a text."""
    try:
        return await run(fn, *args)
    except AdvanceError as error:
        found = domain_error(error)
        if found is None or error.code not in _CONFLICTS:
            raise
        extra = dict(found.extra)
        if error.reason is not None:
            extra["problems"] = [_why(request, error.reason)]
        raise ApiError(409, error.code, extra=extra) from None


@route("GET", "/advances", V)
async def advances_page(request: Request) -> Response:
    data = await run(_service(request).page, actor_of(request))
    return respond(request, data, page="advances/list.html")


@route("GET", "/advances/{id:int}", V)
async def advance_page(request: Request) -> Response:
    services, actor, advance_id = sv(request), actor_of(request), path_id(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        data = _service(request).detail(actor, advance_id)
        return {
            **data,
            "lookups": reference_names(services, actor, locale, with_categories=True),
        }

    return respond(request, await run(load), page="advances/detail.html")


@route("GET", "/advances/{id:int}/export", V)
async def advance_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    actor, advance_id, locale = actor_of(request), path_id(request), me(request).locale
    content, media = await run_export(
        actor, _service(request).export, actor, advance_id, query.format, locale=locale
    )
    name = f"caudal-{'anticipo' if locale == 'es' else 'advance'}-{advance_id}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@route("POST", "/advances", A)
async def advance_create(request: Request) -> Response:
    body = parse(NewAdvanceBody, await read_body(request))
    create = _service(request).create
    new = await _write(request, create, actor_of(request), body.name, body.entity, body.ids)
    return created(id=new)


@route("POST", "/advances/{id:int}", A)
async def advance_update(request: Request) -> Response:
    body = parse(AdvanceBody, await read_body(request))
    update = _service(request).update
    await _write(request, update, actor_of(request), path_id(request), body.name, body.entity)
    return ok()


@route("POST", "/advances/{id:int}/items", A)
async def advance_add(request: Request) -> Response:
    body = parse(ItemsBody, await read_body(request))
    add = _service(request).add
    n = await _write(request, add, actor_of(request), path_id(request), body.ids)
    return ok(id=path_id(request), changed=n)


@route("POST", "/advances/{id:int}/items/remove", A)
async def advance_remove(request: Request) -> Response:
    body = parse(ItemsBody, await read_body(request))
    remove = _service(request).remove
    n = await _write(request, remove, actor_of(request), path_id(request), body.ids)
    return ok(changed=n)


@route("POST", "/advances/{id:int}/items/{movement_id:int}/own", A)
async def advance_own(request: Request) -> Response:
    body = parse(OwnBody, await read_body(request))
    ids = path_id(request), path_id(request, "movement_id")
    await _write(request, _service(request).set_own, actor_of(request), *ids, body.own)
    return ok()


@route("POST", "/advances/{id:int}/close", A)
async def advance_close(request: Request) -> Response:
    body = parse(CloseBody, await read_body(request))
    close = _service(request).close
    state = await _write(
        request, close, actor_of(request), path_id(request), body.choice, body.pending
    )
    return ok(state=state.value)


@route("POST", "/advances/{id:int}/reopen", A)
async def advance_reopen(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await _write(request, _service(request).reopen, actor_of(request), path_id(request))
    return ok()


@route("POST", "/advances/{id:int}/delete", A)
async def advance_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    n = await _write(request, _service(request).delete, actor_of(request), path_id(request))
    return ok(released=n)
