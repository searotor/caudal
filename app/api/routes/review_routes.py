"""Review of the movements still without category (SPEC 5.10): the list of pending ones only, the
category set in the row and «always do this», which turns it into a rule.

Viewers read the list; every write, and the rule panel, is for ``admin``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field
from sqlalchemy import func, select
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.render import is_htmx, respond
from app.api.routes.common import actor_of, me, ok, path_id, run, see_other, sv
from app.api.routes.lookups import reference_names
from app.api.routes.movements import PAGE_SIZE, suggestion_data
from app.api.routing import route
from app.cashflow.assignable import rule_matcher
from app.cashflow.categories import RuleInput, pending_condition
from app.cashflow.suggestions import enabled
from app.core.categorize import CategorizableRow
from app.core.roles import require_viewer
from app.db import models as m
from app.db.repository import SqlLedgerRepository

PAGE = "movements/review.html"
LIST = "movements/_review_results.html"


class ReviewQuery(Model):
    # confident and doubtful: with a suggestion, of 90 % or more and of less; rule: one that is
    # not applied yet fits; none: neither a rule nor a suggestion
    show: Literal["all", "confident", "doubtful", "rule", "none"] = "all"
    page: int = Field(default=1, ge=1, le=100_000)


@route("GET", "/movements/review", V)
async def review_list(request: Request) -> Response:
    query = parse_query(ReviewQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        require_viewer(actor)
        proposed = services.suggestions.pending(actor)
        fits = services.suggestions.rule_fits(actor)
        groups = {
            "confident": sorted(i for i, s in proposed.items() if s.confident),
            "doubtful": sorted(i for i, s in proposed.items() if not s.confident),
            "rule": sorted(fits),
        }
        known = sorted(proposed.keys() | fits.keys())
        conditions = [pending_condition()]
        if query.show == "none":
            conditions.append(m.Movement.id.not_in(known))
        elif query.show != "all":
            conditions.append(m.Movement.id.in_(groups[query.show]))
        count = select(func.count()).select_from(m.Movement)
        with services.factory() as session:
            total = session.scalar(count.where(*conditions)) or 0
            pending = session.scalar(count.where(pending_condition())) or 0
            counts = {
                name: session.scalar(count.where(pending_condition(), m.Movement.id.in_(ids))) or 0
                for name, ids in groups.items()
            }
            counts["none"] = pending - sum(counts.values())
            rows = session.scalars(
                select(m.Movement)
                .where(*conditions)
                .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
                .limit(PAGE_SIZE)
                .offset((query.page - 1) * PAGE_SIZE)
            ).all()
            rules = rule_matcher(SqlLedgerRepository(services.factory), session)
            items: list[dict[str, Any]] = []
            for r in rows:
                rule = rules.match(
                    CategorizableRow(r.account_id, r.amount, r.description, r.counterparty)
                )
                items.append(
                    {
                        "id": r.id,
                        "account_id": r.account_id,
                        "trade_date": r.trade_date,
                        "amount": r.amount,
                        "currency": r.currency,
                        "description": r.description,
                        "counterparty": r.counterparty,
                        "suggestion": suggestion_data(proposed.get(r.id)),
                        "rule_category_id": None if rule is None else rule.category_id,
                        # the rule cannot be applied until it is given a subcategory
                        "rule_needs_child": rule is not None and rule.needs_child,
                        "note": r.note,
                    }
                )
            suggestions_on = enabled(session)
        return {
            "items": items,
            "total": total,
            "page": query.page,
            "page_size": PAGE_SIZE,
            "show": query.show,
            "pending": pending,
            "confident": counts["confident"],
            "counts": {"all": pending, **counts},
            "suggestions_on": suggestions_on,
            "lookups": reference_names(services, actor, locale, with_categories=True),
        }

    return respond(request, await run(load), page=PAGE, fragment=LIST)


class AssignBody(Model):
    category_id: int = Field(ge=1, le=2**62)
    # what the row proposed, as the page says it: accepted and ignored, the server decides
    suggested: int | None = Field(default=None, ge=1, le=2**62)


@route("POST", "/movements/review/{id:int}/category", A)
async def review_assign(request: Request) -> Response:
    body = parse(AssignBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    movement, locale = path_id(request), me(request).locale

    def assign() -> None:
        # before the write: afterwards the movement is no longer pending
        found = services.suggestions.current(movement, actor)
        services.categories.set_category(
            [movement],
            body.category_id,
            actor,
            suggested=found is not None and found.category_id == body.category_id,
        )

    await run(assign)
    if not is_htmx(request):
        base = getattr(request.state, "ingress_path", "")
        return see_other(f"{base}/movements/review")

    def load() -> dict[str, Any]:
        lookups = reference_names(services, actor, locale, with_categories=True)
        return {"id": movement, "category_id": body.category_id, "lookups": lookups}

    return respond(request, await run(load), page=PAGE, fragment="movements/_review_done.html")


class GeneralRuleBody(Model):
    category_id: int = Field(ge=1, le=2**62)
    field: Literal["description", "counterparty"] | None = None
    op: Literal["equals", "starts_with", "contains"] | None = None
    value: str | None = Field(default=None, max_length=400)
    sign: Literal["any", "positive", "negative"] | None = None
    account_id: int | None = Field(default=None, ge=1, le=2**62)


# A POST although it writes nothing: the text of a rule must not travel in a URL (access logs).
@route("POST", "/movements/review/{id:int}/rule", A, writes=False)
async def review_rule(request: Request) -> Response:
    """The rule «always do this» proposes, or the one as edited, and how many it would fill."""
    body = parse(GeneralRuleBody, await read_body(request))
    services, actor = sv(request), actor_of(request)
    movement, locale = path_id(request), me(request).locale

    def load() -> dict[str, Any]:
        if body.value is None:  # first opening: the proposal
            found = services.categories.propose_general_rule(movement, actor)
            data = RuleInput(found.field, found.op, found.value, body.category_id, found.sign)
        else:
            data = RuleInput(
                body.field or "description",
                body.op or "contains",
                body.value,
                body.category_id,
                body.sign or "any",
                body.account_id,
            )
        return {
            "id": movement,
            "rule": {
                "field": data.field,
                "op": data.op,
                "value": data.value,
                "category_id": data.category_id,
                "sign": data.sign,
                "account_id": data.account_id,
            },
            "matches": services.categories.count_pending_matches(data, actor),
            "lookups": reference_names(services, actor, locale, with_categories=True),
        }

    return respond(request, await run(load), page=PAGE, fragment="movements/_review_rule.html")


class CreateRuleBody(Model):
    field: Literal["description", "counterparty"]
    op: Literal["equals", "starts_with", "contains"]
    value: str = Field(min_length=1, max_length=400)
    category_id: int = Field(ge=1, le=2**62)
    sign: Literal["any", "positive", "negative"] = "any"
    account_id: int | None = Field(default=None, ge=1, le=2**62)


@route("POST", "/movements/review/rule", A)
async def review_rule_create(request: Request) -> Response:
    body = parse(CreateRuleBody, await read_body(request))
    services = sv(request)
    rule_id, n = await run(
        services.categories.create_rule_and_apply,
        RuleInput(**body.model_dump()),
        actor_of(request),
    )
    return ok(id=rule_id, changed=n)
