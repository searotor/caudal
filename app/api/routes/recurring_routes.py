"""Recurring expenses (SPEC 16.3.6) and the dismissal of the observations (16.3.7)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond
from app.api.routes.common import actor_of, me, ok, parse_month, run, run_export, sv
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.budget.observations import CHARGES
from app.budget.recurring import GroupKindName, Reply

_Kind = Literal["growth", "overrun", "price_rise", "double_charge", "small_purchases", "bank_fees"]


class SeriesBody(Model):
    group_kind: GroupKindName
    group_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class AnswerBody(SeriesBody):
    answer: Reply


class MonthlyBody(Model):
    answer: Literal["yes", "no"]


class DismissBody(Model):
    kind: _Kind
    subject: str = Field(pattern=r"^[0-9a-f]{1,64}$")
    month: str = Field(max_length=7)


class ExportQuery(Model):
    format: Literal["csv", "xlsx", "ods"] = "csv"


@route("GET", "/budget/recurring", V)
async def recurring_page(request: Request) -> Response:
    """What repeats, with the questions about what was seen only one year and the observations
    about what is charged (SPEC 16.3.14)."""
    services, actor, locale = sv(request), actor_of(request), me(request).locale

    def load() -> dict[str, Any]:
        data = services.recurring.report(actor, locale)
        questions = services.budget.questions(actor)
        data["possible"], data["answered"] = questions["possible"], questions["answered"]
        data["monthly"], data["monthly_more"] = services.recurring.monthly_questions(actor)
        data["base_currency"] = questions["currency"]
        data["observations"] = services.observations.top(
            actor, services.budget.current_month(), kinds=CHARGES
        )
        data["lookups"] = reference_names(services, actor, locale, with_categories=True)
        return data

    return respond(request, await run(load), page="budget/recurring.html")


@route("GET", "/budget/recurring/export", V)
async def recurring_export(request: Request) -> Response:
    query = parse_query(ExportQuery, request)
    actor, locale = actor_of(request), me(request).locale
    export = sv(request).recurring.export
    content, media = await run_export(actor, export, actor, query.format, locale=locale)
    name = f"caudal-{'recurrentes' if locale == 'es' else 'recurring'}.{query.format}"
    return Response(
        content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@route("POST", "/budget/recurring/answer", A)
async def recurring_answer(request: Request) -> Response:
    body = parse(AnswerBody, await read_body(request))
    answer = sv(request).recurring.answer
    await run(
        answer, actor_of(request), body.group_kind, body.group_key, body.currency, body.answer
    )
    return ok()


@route("POST", "/budget/recurring/answer/undo", A)
async def recurring_undo(request: Request) -> Response:
    body = parse(SeriesBody, await read_body(request))
    undo = sv(request).recurring.undo
    await run(undo, actor_of(request), body.group_kind, body.group_key, body.currency)
    return ok()


@route("POST", "/budget/recurring/monthly/{id:int}", A)
async def recurring_monthly(request: Request) -> Response:
    """Whether several texts are one monthly bill (SPEC 16.3.15)."""
    body = parse(MonthlyBody, await read_body(request))
    number = int(request.path_params["id"])
    if number > 2**62:
        raise ApiError(404, "E_NOT_FOUND")
    answer = sv(request).recurring.answer_monthly
    await run(answer, actor_of(request), number, body.answer == "yes")
    return ok()


@route("POST", "/budget/observations/dismiss", A)
async def observation_dismiss(request: Request) -> Response:
    body = parse(DismissBody, await read_body(request))
    month = parse_month(body.month)
    dismiss = sv(request).observations.dismiss
    await run(dismiss, actor_of(request), body.kind, body.subject, month)
    return ok()
