"""Possible transfers: proposals, ambiguous pairs, applied and dismissed matches (SPEC 6.6.4, 9).

Reads are for `viewer`, writes for `admin` with CSRF. The pairing logic lives in `MatchService`;
here only the closed shapes of the request and the view of its answer. Nothing but ids and closed
codes is logged or audited (LCE-I1); the audit rows are written by the service.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any, Literal

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A, V
from app.api.body import Model, parse, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import respond, wants_json
from app.api.routes.common import actor_of, me, ok, path_id, run, sv
from app.api.routes.group_view import ambiguous_json, group_json, group_key, leg_json
from app.api.routes.lookups import reference_names
from app.api.routing import route
from app.core.roles import require_viewer
from app.imports.matches import BULK_MAX, SCAN_TOTAL_MAX_DAYS, MatchPage, MatchService
from app.imports.matching import ChargeAction, MatchKey, format_side, parse_match_key
from app.imports.transfer_groups import GROUP_MANUAL_MAX_PCT, GROUP_MAX_LEGS

_SECTIONS: tuple[str, ...] = ("proposals", "ambiguous", "applied", "dismissed")
_DEFAULT_WINDOW_DAYS = 365


class CandidatesQuery(Model):
    start: date | None = Field(default=None, alias="from")
    end: date | None = Field(default=None, alias="to")
    section: Literal["proposals", "ambiguous", "applied", "dismissed"] = "proposals"
    kind: Literal["all", "transfer", "charge", "security"] = "all"
    page: int = Field(default=1, ge=1, le=10_000)


class ApplyBody(Model):
    key: str = Field(min_length=1, max_length=80)
    action: Literal["ignore", "link"] | None = None


class KeyBody(Model):
    key: str = Field(min_length=1, max_length=80)


class GroupApplyBody(Model):
    key: str = Field(min_length=1, max_length=1000)  # the real limit: `group_key`
    ack: bool = False
    signature: str | None = Field(default=None, pattern=r"^[0-9a-f]{16}$")


class ApplyManyBody(Model):
    """The bulk acceptance of 6.6.4 bis: every safe proposal of the window, or the marked ones."""

    start: date | None = Field(default=None, alias="from")
    end: date | None = Field(default=None, alias="to")
    kind: Literal["all", "transfer", "charge", "security"] = "all"
    all_safe: bool = False
    keys: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=BULK_MAX
    )
    groups: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        default_factory=list, max_length=BULK_MAX
    )
    ack: bool = False


class UndoManyBody(Model):
    ids: list[Annotated[int, Field(ge=1, le=2**62)]] = Field(min_length=1, max_length=BULK_MAX)


class GroupKeyBody(Model):
    key: str = Field(min_length=1, max_length=1000)


class ComposeQuery(Model):
    single: int = Field(ge=1, le=2**62)


def _parse_key(text: str) -> MatchKey:
    # `ImportError_("E_RANGE")` (400) for anything outside the fixed form of SPEC 8.2.
    return parse_match_key(text)


def _side(value: Any) -> dict[str, Any]:
    """A side of a pair for the screen: stored movement or row of the preview."""
    ref = getattr(value, "ref", None)
    return {
        "movement_id": value.movement_id,
        "ref": None if ref is None else {"sheet": ref.sheet, "row": ref.row},
        "account_id": value.account_id,
        "trade_date": value.trade_date,
        "type": value.type,
        "amount": value.amount,
        "currency": value.currency,
        "description": value.description,
        "instrument_id": value.instrument_id,
        "category_id": value.category_id,
        "units": getattr(value, "units", None),
    }


def _row(row: Any) -> dict[str, Any]:
    key: MatchKey = row.key
    return {
        "key_text": key.format(),
        "kind": key.kind,
        "key": {
            "kind": key.kind,
            "first": format_side(key.first),
            "second": format_side(key.second),
        },
        "action": row.action,
        "days": row.days,
        "first": _side(row.first),
        "second": _side(row.second),
        "match_id": row.match_id,
        "created_at": row.created_at,
        "origin": row.origin,
        "leg": getattr(row, "leg", None),
    }


def _view(
    page: Any, start: date, end: date, kind: str, counts: dict[str, int | None]
) -> dict[str, Any]:
    return {
        "section": page.section,
        "rows": [_row(r) for r in page.rows],
        "page": page.page,
        "pages": page.pages,
        "total": page.total,
        "truncated": page.truncated,
        "groups": [group_json(g) for g in page.groups],
        "ambiguous_groups": [ambiguous_json(a) for a in page.ambiguous_groups],
        "groups_truncated": page.groups_truncated,
        "start": start,
        "end": end,
        "kind": kind,
        "counts": counts,
    }


@route("GET", "/transfers/candidates", V)
async def candidates(request: Request) -> Response:
    query = parse_query(CandidatesQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale
    matches: MatchService = services.matches

    def load() -> dict[str, Any]:
        end = query.end or services.today()
        start = query.start or end - timedelta(days=_DEFAULT_WINDOW_DAYS)
        if (start > end or (end - start).days > SCAN_TOTAL_MAX_DAYS) and not wants_json(request):
            # On the page it is said next to the dates, keeping the form, instead of a whole error
            # page; JSON clients keep the 400 E_SCAN_RANGE of the service.
            require_viewer(actor)
            empty = MatchPage(query.section, [], 1, 1, 0, False)
            data = _view(empty, start, end, query.kind, dict.fromkeys(_SECTIONS))
            data["range_error"] = "E_SCAN_RANGE"
            data["older"] = None
            data["lookups"] = reference_names(services, actor, locale)
            return data
        shown, counts = matches.page_with_counts(
            actor,
            start=start,
            end=end,
            section=query.section,
            kind=query.kind,
            page=query.page,
        )
        data = _view(shown, start, end, query.kind, counts)
        data["older"] = None
        if query.section in ("proposals", "ambiguous"):
            older = matches.older(actor, before=start, kind=query.kind)
            if older is not None:
                data["older"] = {"start": older.start, "end": older.end, "count": older.count}
        data["lookups"] = reference_names(services, actor, locale)
        return data

    return respond(
        request,
        await run(load),
        page="transfers/candidates.html",
        fragment="transfers/_table.html",
    )


@route("POST", "/transfers/candidates/apply", A)
async def candidates_apply(request: Request) -> Response:
    body = parse(ApplyBody, await read_body(request))
    key = _parse_key(body.key)
    action: ChargeAction | None = body.action
    if (key.kind == "charge") != (action is not None):
        raise ApiError(400, "E_VALIDATION", extra={"fields": ["action"]})
    match_id = await run(sv(request).matches.apply, key, actor_of(request), expected_action=action)
    return ok(id=match_id)


class PendingQuery(Model):
    start: date = Field(alias="from")
    end: date = Field(alias="to")


@route("GET", "/transfers/candidates/pending", V)
async def candidates_pending(request: Request) -> Response:
    """What a committed import leaves undecided around its dates (6.6.4 bis): a small fragment
    the import page loads after the confirmation, with the bulk button for the safe ones."""
    query = parse_query(PendingQuery, request)
    services, actor = sv(request), actor_of(request)
    found = await run(services.matches.pending, actor, start=query.start, end=query.end)
    data = {
        "start": query.start,
        "end": query.end,
        "safe": found.safe,
        "doubtful": found.doubtful,
        "ambiguous": found.ambiguous,
        "truncated": found.truncated,
    }
    return respond(
        request, data, page="transfers/_pending.html", fragment="transfers/_pending.html"
    )


@route("POST", "/transfers/candidates/apply-many", A)
async def candidates_apply_many(request: Request) -> Response:
    body = parse(ApplyManyBody, await read_body(request))
    if not body.all_safe and not (body.keys or body.groups):
        raise ApiError(400, "E_VALIDATION", extra={"fields": ["keys"]})
    for text in body.keys:
        _parse_key(text)  # the fixed form of SPEC 8.2, before anything is computed
    for text in body.groups:
        group_key(text)
    done = await run(
        sv(request).matches.apply_many,
        actor_of(request),
        start=body.start,
        end=body.end,
        kind=body.kind,
        keys=body.keys,
        groups=body.groups,
        all_safe=body.all_safe,
        ack=body.ack,
    )
    return ok(applied=done.applied, skipped=done.skipped)


@route("POST", "/transfers/matches/undo-many", A)
async def matches_undo_many(request: Request) -> Response:
    body = parse(UndoManyBody, await read_body(request))
    return ok(undone=await run(sv(request).matches.undo_many, body.ids, actor_of(request)))


@route("POST", "/transfers/candidates/dismiss", A)
async def candidates_dismiss(request: Request) -> Response:
    body = parse(KeyBody, await read_body(request))
    key = _parse_key(body.key)
    return ok(id=await run(sv(request).matches.dismiss, key, actor_of(request)))


@route("POST", "/transfers/groups/apply", A)
async def groups_apply(request: Request) -> Response:
    body = parse(GroupApplyBody, await read_body(request))
    match_id = await run(
        sv(request).matches.apply_group,
        group_key(body.key),
        actor_of(request),
        ack=body.ack,
        signature=body.signature,
    )
    return ok(id=match_id)


@route("POST", "/transfers/groups/dismiss", A)
async def groups_dismiss(request: Request) -> Response:
    body = parse(GroupKeyBody, await read_body(request))
    key = group_key(body.key)
    return ok(id=await run(sv(request).matches.dismiss_group, key, actor_of(request)))


@route("GET", "/transfers/groups/compose", A)
async def groups_compose(request: Request) -> Response:
    query = parse_query(ComposeQuery, request)
    services, actor = sv(request), actor_of(request)
    locale = me(request).locale

    def load() -> dict[str, Any]:
        single, candidates = services.matches.compose_candidates(query.single, actor)
        return {
            "single": leg_json(single),
            "shape": "one_to_many" if single.type == "transfer_out" else "many_to_one",
            "candidates": [leg_json(c) for c in candidates],
            "max_legs": GROUP_MAX_LEGS,
            "max_pct": GROUP_MANUAL_MAX_PCT,
            "lookups": reference_names(services, actor, locale),
        }

    return respond(
        request,
        await run(load),
        page="transfers/_compose.html",
        fragment="transfers/_compose.html",
    )


@route("POST", "/transfers/matches/{id:int}/undo", A)
async def match_undo(request: Request) -> Response:
    await read_body(request)
    return ok(id=await run(sv(request).matches.undo, path_id(request), actor_of(request)))


@route("POST", "/transfers/matches/{id:int}/restore", A)
async def match_restore(request: Request) -> Response:
    await read_body(request)
    await run(sv(request).matches.restore, path_id(request), actor_of(request))
    return ok()
