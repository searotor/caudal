"""The editable grid of an import preview, "File" tab (SPEC 9, 6.7). Only an ``admin``.

Error responses carry a closed code, a limit name and the index of the operation; never the
input. Texts of the codes come from the same catalogue the templates use.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from typing import Any

from pydantic import Field, ValidationError
from starlette.requests import Request
from starlette.responses import Response

from app.api.access import A
from app.api.body import Model, parse_query, read_body
from app.api.errors import ApiError
from app.api.render import json_response, respond, template_context
from app.api.routes.common import actor_of, path_id, run, sv
from app.api.routes.preview_view import preview_view
from app.api.routing import route
from app.core.roles import require_admin
from app.db import models as m
from app.imports.grid import (
    GridDiffItem,
    GridEditRequest,
    GridLimits,
    GridOp,
    GridOpError,
    request_error,
)
from app.imports.grid_service import GridEditResult, GridPage
from app.imports.types import ImportError_

# Why the tab has no grid; the JSON and edit routes answer 409 E_GRID_NOT_EDITABLE to all of them.
_REASONS = {
    "unavailable": "W_GRID_UNAVAILABLE",
    "trial": "E_GRID_TRIAL",
    "source": "E_GRID_SOURCE",
    "status": "E_GRID_CLOSED",
    "legacy": "E_GRID_LEGACY",
}


def _messages(request: Request) -> Mapping[str, str]:
    """Translated text of every code, as the templates show it."""
    env = sv(request).templates
    module = env.get_template("_error_texts.html").make_module(template_context(request))
    texts: Mapping[str, str] = getattr(module, "ERROR_TEXTS", {})
    return texts


def edit_counts_of(text: str | None) -> dict[str, Any] | None:
    return None if text is None else json.loads(text)


def _hint(hint: tuple[str, str] | None, texts: Mapping[str, str]) -> dict[str, Any] | None:
    if hint is None:
        return None
    code, field = hint
    return {"code": code, "field": field or None, "message": str(texts.get(code, code))}


@route("GET", "/import/{batch_id:int}/grid", A)
async def import_grid_tab(request: Request) -> Response:
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")

    def load() -> dict[str, Any]:
        require_admin(actor)
        info = services.grid.info(batch_id, actor)
        with services.factory() as session:
            batch = session.get(m.ImportBatch, batch_id)
            if batch is None:
                raise ApiError(404, "E_BATCH_NOT_FOUND")
            data: dict[str, Any] = {
                "batch_id": batch.id,
                "kind": batch.kind.value,
                "source": batch.source.value,
                "status": batch.status.value,
                "tab": "file",
                "edit_counts": edit_counts_of(batch.edit_counts),
            }
            in_preview = (
                batch.status is m.BatchStatus.PREVIEW and batch.source is m.BatchSource.PROFILE
            )
        if info.reason is not None:
            data["grid"] = {"reason": _REASONS[info.reason]}
        else:
            data["grid"] = {
                "version": info.version,
                "profile_id": info.profile_id,
                "sheets": [
                    {"index": i, "name": name, "rows": rows, "columns": columns}
                    for i, name, rows, columns in info.sheets
                ],
                "limits": dataclasses.asdict(GridLimits()),
                "field_columns": info.field_columns,
            }
        if in_preview:
            data["preview"] = preview_view(
                services, actor, services.importer.get_preview(batch_id, actor)
            )
        return data

    return respond(
        request, await run(load), page="imports/batch.html", fragment="imports/_grid.html"
    )


class GridQuery(Model):
    sheet: int = Field(default=1, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=10_000_000)
    limit: int = Field(default=200, ge=1, le=200)
    problems: int = Field(default=0, ge=0, le=1)
    around: int | None = Field(default=None, ge=1, le=10_000_000)


def _page_json(page: GridPage, texts: Mapping[str, str]) -> dict[str, Any]:
    return {
        "batch_id": page.batch_id,
        "version": page.version,
        "sheet": page.sheet,
        "sheets": [
            {"index": i, "name": name, "rows": rows, "columns": columns}
            for i, name, rows, columns in page.sheets
        ],
        "offset": page.offset,
        "total": page.total,
        "rows": [
            {
                "key": row.row_key,
                "label": row.label,
                "ordinal": row.ordinal,
                "origin": row.origin,
                "edited": row.edited,
                "status": row.status,
                "last_diff": row.last_diff,
                "cells": [
                    {"t": c.text, "k": c.kind, "e": c.edited, "b": c.bidi} for c in row.cells
                ],
                "issues": [
                    {
                        "code": code,
                        "field": field,
                        "severity": severity,
                        "columns": list(columns),
                        "message": str(texts.get(code, code)),
                    }
                    for code, field, severity, columns in row.issues
                ],
            }
            for row in page.rows
        ],
        "counts": dict(page.counts),
        "profile_hint": _hint(page.profile_hint, texts),
        "field_columns": page.field_columns,
    }


@route("GET", "/import/{batch_id:int}/grid.json", A)
async def import_grid_rows(request: Request) -> Response:
    query = parse_query(GridQuery, request)
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")
    texts = _messages(request)

    def work() -> dict[str, Any]:
        page = services.grid.page(
            batch_id,
            actor,
            sheet=query.sheet,
            offset=query.offset,
            limit=query.limit,
            problems=bool(query.problems),
            around=query.around,
        )
        return _page_json(page, texts)

    return json_response(await run(work))


def _op_json(op: GridOp) -> dict[str, Any]:
    return op.model_dump(mode="json", exclude_none=False)


def _diff_entry(entry: GridDiffItem, texts: Mapping[str, str]) -> dict[str, Any]:
    return {
        "sheet": entry.sheet,
        "key": entry.row_key,
        "label": entry.label,
        "code": entry.code,
        "field": entry.field,
        "columns": list(entry.columns),
        "changed": entry.changed,
        "new_code": entry.new_code,
        "new_field": entry.new_field,
        "message": str(texts.get(entry.code, entry.code)),
    }


def _result_json(result: GridEditResult, texts: Mapping[str, str]) -> dict[str, Any]:
    diff = result.diff
    return {
        "version": result.version,
        "changed": result.changed,
        "created": [[sheet, key] for sheet, key in result.created],
        "diff": {
            "fixed": [_diff_entry(e, texts) for e in diff.fixed],
            "persisting": [_diff_entry(e, texts) for e in diff.persisting],
            "new": [_diff_entry(e, texts) for e in diff.new],
            "removed": [_diff_entry(e, texts) for e in diff.removed],
            "omitted": dict(diff.omitted),
        },
        "counts": dict(result.counts),
        "can_commit": result.can_commit,
        "undo": [_op_json(op) for op in result.undo],
        "redo": [_op_json(op) for op in result.redo],
        "decisions_dropped": result.decisions_dropped,
    }


def _refused(exc: GridOpError) -> ApiError:
    extra: dict[str, Any] = {}
    if exc.reason is not None:
        extra["detail"] = exc.reason
    if exc.op_index is not None:
        extra["op_index"] = exc.op_index
    return ApiError(400, exc.code, extra=extra)


@route("POST", "/import/{batch_id:int}/grid/edits", A)
async def import_grid_edits(request: Request) -> Response:
    body = await read_body(request)
    services, actor, batch_id = sv(request), actor_of(request), path_id(request, "batch_id")
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype != "application/json":
        raise ApiError(400, "E_BODY_INVALID")
    texts = _messages(request)

    def work() -> dict[str, Any]:
        require_admin(actor)
        try:
            try:
                edits = GridEditRequest.model_validate(body.fields)
            except ValidationError as exc:
                refused = request_error(exc)
                services.grid.deny(batch_id, refused.code, actor)
                raise refused from None
            return _result_json(services.grid.edit(batch_id, edits, actor), texts)
        except GridOpError as exc:
            raise _refused(exc) from None
        except ImportError_ as exc:
            if exc.code != "E_GRID_LIMIT":
                raise
            raise ApiError(400, exc.code, extra={"detail": exc.detail}) from None

    return json_response(await run(work))
