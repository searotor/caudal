"""The budget of the month (SPEC 16.3.5 and 16.3.14): `/budget*`.

Reading is `viewer`, every `POST` is `admin` with CSRF. A `GET` never writes. Amounts travel in
the body; the month, the category and ids are the only things in an address.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from urllib.parse import urlencode

from pydantic import Field, field_validator
from starlette.convertors import Convertor, register_url_convertor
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
    parse_month,
    path_id,
    run,
    see_other,
    sv,
)
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.budget import drawing
from app.budget.service import LineInput
from app.core.textcheck import PlainText

MAX_LINES = 500
MAX_AMOUNT = Decimal("1000000000000")


class _MonthConvertor(Convertor[str]):
    """``yyyy-mm``, so that `/budget/{month}` does not take the other `/budget/...` pages."""

    regex = "[0-9]{4}-[0-9]{2}"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("month", _MonthConvertor())


class PlannedQuery(Model):
    """What the links with the planned items had here: they are in `/forecast/links` now."""

    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    section: Literal["proposals", "ambiguous", "applied", "dismissed"] | None = None
    page: int | None = Field(default=None, ge=1, le=10_000)
    item_id: int | None = Field(default=None, ge=1, le=2**62)
    due: date | None = None


class CategoryQuery(Model):
    direction: Literal["income", "expense"] = "expense"


class LineBody(Model):
    category_id: int | None = Field(default=None, ge=1, le=2**62)
    direction: Literal["income", "expense"]
    kind: Literal["total", "contingency"] = "total"
    amount: Decimal = Field(default=Decimal(0), ge=0, le=MAX_AMOUNT, decimal_places=4)

    def line(self) -> LineInput:
        return LineInput(self.category_id, self.direction, self.kind, self.amount)


class LinesBody(Model):
    lines: list[LineBody] = Field(min_length=1, max_length=MAX_LINES)


class AmountBody(Model):
    category_id: int | None = Field(default=None, ge=1, le=2**62)
    direction: Literal["income", "expense"] = "expense"
    amount: Decimal = Field(ge=0, le=MAX_AMOUNT, decimal_places=4)


class ReserveBody(Model):
    amount: Decimal = Field(ge=0, le=MAX_AMOUNT, decimal_places=4)


class OneOffBody(Model):
    name: PlainText = Field(min_length=1, max_length=200)
    month: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}$")
    amount: Decimal = Field(ge=0, le=MAX_AMOUNT, decimal_places=4)
    movements: list[Annotated[int, Field(ge=1, le=2**62)]] = Field(
        default_factory=list, max_length=MAX_LINES
    )


class OneOffQuery(Model):
    month: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}$")


class EmptyBody(Model):
    pass


class SpecialBody(Model):
    answer: Literal["yes", "no"]


class LimitBody(Model):
    category_id: int = Field(ge=1, le=2**62)
    amount: Decimal | None = Field(default=None, ge=0, le=MAX_AMOUNT, decimal_places=4)


class MovementMonthBody(Model):
    month: str | None = Field(default=None, pattern=r"^([0-9]{4}-[0-9]{2})?$")

    @field_validator("month")
    @classmethod
    def _blank(cls, value: str | None) -> str | None:
        return value or None


def _names(request: Request, data: dict[str, Any]) -> dict[str, Any]:
    locale = me(request).locale
    lookups = reference_names(sv(request), actor_of(request), locale, with_categories=True)
    return {**data, "lookups": lookups}


def _month(request: Request, month: date) -> dict[str, Any]:
    data = sv(request).budget.month(actor_of(request), month)
    return _names(request, {**data, "drawing": drawing.month(data)})


def _panel(request: Request, data: dict[str, Any]) -> dict[str, Any]:
    drawn = {
        **drawing.history(data),
        "line": drawing.shown(data["line"]),
        "less": drawing.less(data.get("year_ago") or data["usual"]),
    }
    return _names(request, {**data, "drawing": drawn})


def _moved(request: Request, month: str | None = None) -> Response | None:
    """An address kept from before, with what is in `/forecast/links` now."""
    parse_query(PlannedQuery, request)
    kept = [(k, v) for k, v in request.query_params.multi_items() if v]
    if not kept:
        return None
    if month is not None:
        kept.append(("month", month))
    base = getattr(request.state, "ingress_path", "")
    anchor = "settle" if "item_id" in request.query_params else "links"
    return see_other(f"{base}/forecast/links?{urlencode(kept)}#{anchor}")


@route("GET", "/budget", V)
async def budget_page(request: Request) -> Response:
    """The current month; the first time, the amounts that Caudal proposes."""
    if (moved := _moved(request)) is not None:
        return moved
    services, actor = sv(request), actor_of(request)

    def load() -> tuple[bool, dict[str, Any]]:
        if services.budget.accepted_any(actor):
            return True, _month(request, services.budget.current_month())
        return False, _names(request, services.budget.adjust(actor))

    accepted, data = await run(load)
    return respond(request, data, page="budget/month.html" if accepted else "budget/adjust.html")


@route("GET", "/budget/adjust", V)
async def budget_adjust_page(request: Request) -> Response:
    def load() -> dict[str, Any]:
        return _names(request, sv(request).budget.adjust(actor_of(request)))

    return respond(request, await run(load), page="budget/adjust.html")


@route("GET", "/budget/{month:month}", V)
async def budget_month_page(request: Request) -> Response:
    if (moved := _moved(request, request.path_params["month"])) is not None:
        return moved
    month = parse_month(request.path_params["month"])

    def load() -> dict[str, Any]:
        return _month(request, month)

    return respond(request, await run(load), page="budget/month.html")


@route("GET", "/budget/{month:month}/category/{id:int}", V)
async def budget_category_page(request: Request) -> Response:
    """Category 0 is what has no category. The month shows it in a panel."""
    query = parse_query(CategoryQuery, request)
    month = parse_month(request.path_params["month"])
    category_id = path_id(request) or None

    def load() -> dict[str, Any]:
        found = sv(request).budget.category
        return _panel(request, found(actor_of(request), month, category_id, query.direction))

    return respond(
        request, await run(load), page="budget/category.html", fragment="budget/_panel.html"
    )


@route("GET", "/budget/{month:month}/unexpected", V)
async def budget_reserve_page(request: Request) -> Response:
    month = parse_month(request.path_params["month"])

    def load() -> dict[str, Any]:
        return _panel(request, sv(request).budget.reserve(actor_of(request), month))

    return respond(
        request, await run(load), page="budget/category.html", fragment="budget/_panel.html"
    )


@route("POST", "/budget/{month:month}/amount", A)
async def budget_amount(request: Request) -> Response:
    """From the current month on."""
    return await _set_amount(request, alone=False)


@route("POST", "/budget/{month:month}/amount/alone", A)
async def budget_amount_alone(request: Request) -> Response:
    return await _set_amount(request, alone=True)


async def _set_amount(request: Request, *, alone: bool) -> Response:
    body = parse(AmountBody, await read_body(request))
    month = parse_month(request.path_params["month"])

    def save() -> None:
        sv(request).budget.set_amount(
            actor_of(request), (body.category_id, body.direction), month, body.amount, alone=alone
        )

    await run(save)
    return ok()


@route("POST", "/budget/unexpected", A)
async def budget_reserve(request: Request) -> Response:
    body = parse(ReserveBody, await read_body(request))
    await run(sv(request).budget.set_reserve, actor_of(request), body.amount)
    return ok()


# ----------------------------------------------------------------------------- items of one month


def _one_off(request: Request, data: dict[str, Any]) -> dict[str, Any]:
    line = data["line"]
    return _names(
        request, {**data, "drawing": {"line": None if line is None else drawing.shown(line)}}
    )


@route("GET", "/budget/one-offs/new", A)
async def budget_one_off_new(request: Request) -> Response:
    query = parse_query(OneOffQuery, request)

    def load() -> dict[str, Any]:
        budget = sv(request).budget
        month = parse_month(query.month) if query.month else budget.current_month()
        return _one_off(request, budget.one_off(actor_of(request), None, month))

    return respond(
        request, await run(load), page="budget/category.html", fragment="budget/_panel.html"
    )


@route("GET", "/budget/one-offs/{id:int}", V)
async def budget_one_off_page(request: Request) -> Response:
    def load() -> dict[str, Any]:
        budget = sv(request).budget
        found = budget.one_off(actor_of(request), path_id(request), budget.current_month())
        return _one_off(request, found)

    return respond(
        request, await run(load), page="budget/category.html", fragment="budget/_panel.html"
    )


@route("POST", "/budget/one-offs", A)
async def budget_one_off_add(request: Request) -> Response:
    body = parse(OneOffBody, await read_body(request))
    ident = await run(
        sv(request).budget.add_one_off,
        actor_of(request),
        body.name,
        parse_month(body.month),
        body.amount,
        body.movements,
    )
    return created(id=ident)


@route("POST", "/budget/one-offs/{id:int}", A)
async def budget_one_off_edit(request: Request) -> Response:
    body = parse(OneOffBody, await read_body(request))
    await run(
        sv(request).budget.edit_one_off,
        actor_of(request),
        path_id(request),
        body.name,
        parse_month(body.month),
        body.amount,
        body.movements,
    )
    return ok()


@route("POST", "/budget/one-offs/{id:int}/delete", A)
async def budget_one_off_delete(request: Request) -> Response:
    parse(EmptyBody, await read_body(request))
    await run(sv(request).budget.delete_one_off, actor_of(request), path_id(request))
    return ok()


# ----------------------------------------------------------------------------- the rest


@route("POST", "/budget/lines", A)
async def budget_lines(request: Request) -> Response:
    body = parse(LinesBody, await read_body(request))
    n = await run(sv(request).budget.set_lines, actor_of(request), [x.line() for x in body.lines])
    return ok(changed=n)


@route("POST", "/budget/specials/{id:int}", A)
async def budget_special(request: Request) -> Response:
    body = parse(SpecialBody, await read_body(request))
    number = int(request.path_params["id"])
    if number > 2**62:
        raise ApiError(404, "E_NOT_FOUND")
    await run(sv(request).budget.answer_special, actor_of(request), number, body.answer == "yes")
    return ok()


@route("POST", "/budget/specials/{id:int}/undo", A)
async def budget_special_undo(request: Request) -> Response:
    number = int(request.path_params["id"])
    if number > 2**62:
        raise ApiError(404, "E_NOT_FOUND")
    parse(EmptyBody, await read_body(request))
    await run(sv(request).budget.undo_special, actor_of(request), number)
    return ok()


@route("POST", "/budget/limits", A)
async def budget_limits(request: Request) -> Response:
    body = parse(LimitBody, await read_body(request))
    await run(sv(request).budget.set_limit, actor_of(request), body.category_id, body.amount)
    return ok()


@route("POST", "/budget/accounts/{id:int}/up-to-date", A)
async def budget_up_to_date(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).budget.mark_up_to_date, actor_of(request), path_id(request))
    return ok()


@route("POST", "/movements/{id:int}/budget-month", A)
async def movement_budget_month(request: Request) -> Response:
    body = parse(MovementMonthBody, await read_body(request))
    month = None if body.month is None else parse_month(body.month)
    await run(sv(request).budget.set_movement_month, actor_of(request), path_id(request), month)
    return ok()
