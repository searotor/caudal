"""The budget of the month (SPEC 16.3.5): `/budget*`.

Reading is `viewer`, every `POST` is `admin` with CSRF. A `GET` never writes. Amounts travel in
the body; the month, the category and ids are the only things in an address.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, field_validator
from starlette.convertors import Convertor, register_url_convertor
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import actor_of, me, ok, parse_month, path_id, run, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.budget.service import LineInput
from app.core.calc.cashflow import add_months, month_start
from app.forecast.actual import ACTUAL_MONTHS_BACK, SETTLE_MAX_DAYS

LINKS_DEFAULT_DAYS = 90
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


class MonthQuery(Model):
    # the links between planned dates and movements (SPEC 5.8.4)
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    section: Literal["proposals", "ambiguous", "applied", "dismissed"] = "proposals"
    page: int = Field(default=1, ge=1, le=10_000)
    # «Already received / paid»: the planned date to choose a movement for
    item_id: int | None = Field(default=None, ge=1, le=2**62)
    due: date | None = None


class CategoryQuery(Model):
    direction: Literal["income", "expense"] = "expense"


class LineBody(Model):
    category_id: int | None = Field(default=None, ge=1, le=2**62)
    direction: Literal["income", "expense"]
    kind: Literal["usual", "contingency"] = "usual"
    amount: Decimal = Field(default=Decimal(0), ge=0, le=MAX_AMOUNT, decimal_places=4)

    def line(self) -> LineInput:
        return LineInput(self.category_id, self.direction, self.kind, self.amount)


class AcceptBody(Model):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    lines: list[LineBody] = Field(default_factory=list, max_length=MAX_LINES)


class LinesBody(Model):
    lines: list[LineBody] = Field(min_length=1, max_length=MAX_LINES)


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


def _month_data(request: Request, month: date, query: MonthQuery) -> dict[str, Any]:
    """The month, with what «Planned against actual» showed (SPEC 16.3.5)."""
    services, actor = sv(request), actor_of(request)
    data = services.budget.month(actor, month)
    today = services.today()
    current = month_start(today)
    start = query.from_ or today - timedelta(days=LINKS_DEFAULT_DAYS)
    # up to the furthest date that «Already received» can link: a link is never out of sight
    end = query.to or today + timedelta(days=SETTLE_MAX_DAYS)
    data["planned"] = (
        services.forecast.actual(actor, month)
        if add_months(current, -ACTUAL_MONTHS_BACK) <= month <= current
        else None
    )
    data["links"] = services.forecast.links(actor, start, end, query.section, query.page)
    data["settle"] = (
        services.forecast.settle_options(query.item_id, query.due, actor)
        if query.item_id is not None and query.due is not None
        else None
    )
    data["observations"] = services.observations.top(actor, month)
    return _names(request, data)


@route("GET", "/budget", V)
async def budget_page(request: Request) -> Response:
    """The proposal until something is accepted; after that, the current month."""
    query = parse_query(MonthQuery, request)
    services, actor = sv(request), actor_of(request)

    def load() -> tuple[bool, dict[str, Any]]:
        if services.budget.accepted_any(actor):
            return True, _month_data(request, services.budget.current_month(), query)
        return False, _names(request, services.budget.review(actor))

    accepted, data = await run(load)
    return respond(request, data, page="budget/month.html" if accepted else "budget/review.html")


@route("GET", "/budget/{month:month}", V)
async def budget_month_page(request: Request) -> Response:
    query = parse_query(MonthQuery, request)
    month = parse_month(request.path_params["month"])
    data = await run(_month_data, request, month, query)
    return respond(request, data, page="budget/month.html")


@route("GET", "/budget/{month:month}/category/{id:int}", V)
async def budget_category_page(request: Request) -> Response:
    """Category 0 is what has no category."""
    query = parse_query(CategoryQuery, request)
    month = parse_month(request.path_params["month"])
    category_id = path_id(request) or None
    services, actor = sv(request), actor_of(request)

    def load() -> dict[str, Any]:
        data = services.budget.category(actor, month, category_id, query.direction)
        return _names(request, data)

    return respond(request, await run(load), page="budget/_category.html")


@route("POST", "/budget/accept", A)
async def budget_accept(request: Request) -> Response:
    body = parse(AcceptBody, await read_body(request))
    n = await run(
        sv(request).budget.accept, actor_of(request), body.token, [x.line() for x in body.lines]
    )
    return ok(accepted=n)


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
