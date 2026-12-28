"""System > Backup: an encrypted copy of everything, and its restoration (stage 5).

Making a copy and restoring one are A+R. What comes before the confirmation of a restoration
(receiving the file, opening it) changes nothing of the installation and is A. The work runs in
the background: these routes start it and ``/backup/status.json`` says how it goes; a browser
without JavaScript gets a page that asks again by itself.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

from pydantic import Field
from starlette.requests import Request
from starlette.responses import FileResponse, Response

from app.api.access import AR, A
from app.api.body import Model, parse, parse_query, read_body, read_upload
from app.api.errors import ApiError
from app.api.render import json_response, respond, wants_json
from app.api.routes.common import actor_of, me, run, see_other, sv
from app.api.routing import route
from app.backup.format import MAX_COPY_BYTES
from app.backup.service import CHUNK_BYTES, FORM_BYTES, BackupError, contents

RESTORE_WORDS: Final = frozenset({"restaurar", "restore"})
_AGAIN: Final = {"Refresh": "3"}  # the page of a work in progress, without JavaScript
_MAX_PIECES: Final = MAX_COPY_BYTES // CHUNK_BYTES + 1


async def _do[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    try:
        return await run(fn, *args, **kwargs)
    except BackupError as exc:
        retry = exc.extra.get("retry_after")
        headers = {} if retry is None else {"Retry-After": str(retry)}
        raise ApiError(exc.status, exc.code, headers=headers, extra=exc.extra) from None


def _started(request: Request, page: str) -> Response:
    """202 for the script, which then asks for the state; the page itself for a plain form."""
    if wants_json(request):
        return json_response({"ok": True}, status=202)
    return see_other(f"{getattr(request.state, 'ingress_path', '')}{page}")


# ----------------------------------------------------------------------------- the copy


class PageQuery(Model):
    new: bool = False  # the form, though there is a copy ready


@route("GET", "/backup", A)
async def backup_page(request: Request) -> Response:
    query = parse_query(PageQuery, request)
    services, actor = sv(request), actor_of(request)
    state = await _do(services.backups.state, actor)
    made = await _do(services.backups.copy, actor)
    data = {
        "state": state,
        "copy": None
        if made is None or query.new
        else {
            "name": _file_name(request),
            "bytes": made.file.size,
            "accounts": made.accounts,
            "movements": made.movements,
        },
    }
    headers = _AGAIN if state["working"] == "create" else None
    return respond(request, data, page="backup/index.html", headers=headers)


def _file_name(request: Request) -> str:
    return f"caudal-{sv(request).today():%Y-%m-%d}.caudal"


class CreateBody(Model):
    password: str = Field(min_length=1, max_length=1024, repr=False)
    password_again: str = Field(min_length=1, max_length=1024, repr=False)
    provider_keys: bool = False


@route("POST", "/backup/create", AR, writes=False)
async def backup_create(request: Request) -> Response:
    body = parse(CreateBody, await read_body(request))
    await _do(
        sv(request).backups.create,
        actor_of(request),
        body.password,
        body.password_again,
        provider_keys=body.provider_keys,
    )
    return _started(request, "/backup")


@route("GET", "/backup/status.json", A)
async def backup_status(request: Request) -> Response:
    return json_response(await _do(sv(request).backups.state, actor_of(request)))


@route("GET", "/backup/download", A)
async def backup_download(request: Request) -> Response:
    path = await _do(sv(request).backups.file, actor_of(request))
    if path is None:
        raise ApiError(404, "E_NOT_FOUND")
    return FileResponse(  # sent in parts, never whole in memory
        path, media_type="application/octet-stream", filename=_file_name(request)
    )


# ----------------------------------------------------------------------------- restoring


class RestoreQuery(Model):
    both: bool = False  # the answer already given, after confirming the password again


@route("GET", "/backup/restore", A)
async def restore_page(request: Request) -> Response:
    query = parse_query(RestoreQuery, request)
    services, actor = sv(request), actor_of(request)
    state = await _do(services.backups.state, actor)
    preview = await _do(services.backups.preview, actor)
    now = await run(contents, services.factory)
    data = {
        "state": state,
        "contents": now,
        "preview": preview,
        "both": query.both,
        "here": services.config.version,
        "chunk_bytes": CHUNK_BYTES,
        "form_bytes": FORM_BYTES,
    }
    headers = _AGAIN if state["working"] in {"check", "restore"} else None
    return respond(request, data, page="backup/restore.html", headers=headers)


class StartBody(Model):
    size: int = Field(ge=1)


@route("POST", "/backup/restore/start", A, writes=False)
async def restore_start(request: Request) -> Response:
    body = parse(StartBody, await read_body(request))
    token = await _do(sv(request).backups.start, actor_of(request), body.size)
    return json_response({"upload": token, "chunk_bytes": CHUNK_BYTES}, status=201)


class ChunkBody(Model):
    upload: str = Field(pattern=r"^[0-9a-f]{32}\z")
    number: int = Field(ge=0, le=_MAX_PIECES)


@route("POST", "/backup/restore/chunk", A, writes=False)
async def restore_chunk(request: Request) -> Response:
    raw = await read_body(request)
    body = parse(ChunkBody, raw)
    data = await read_upload(raw, "file", CHUNK_BYTES)
    received = await _do(
        sv(request).backups.receive, actor_of(request), body.upload, body.number, data
    )
    return json_response({"received": received})


class CheckBody(Model):
    upload: str = Field(pattern=r"^[0-9a-f]{32}\z")
    password: str = Field(min_length=1, max_length=1024, repr=False)


@route("POST", "/backup/restore/check", A, writes=False)
async def restore_check(request: Request) -> Response:
    body = parse(CheckBody, await read_body(request))
    await _do(
        sv(request).backups.check, actor_of(request), me(request).pk, body.upload, body.password
    )
    return _started(request, "/backup/restore")


class UploadBody(Model):
    password: str = Field(min_length=1, max_length=1024, repr=False)


@route("POST", "/backup/restore/upload", A, writes=False)
async def restore_upload(request: Request) -> Response:
    """The whole file and its password in one form, for a browser without JavaScript."""
    raw = await read_body(request)
    body = parse(UploadBody, raw)
    data = await read_upload(raw, "file", FORM_BYTES)
    backups, actor = sv(request).backups, actor_of(request)
    token = await _do(backups.receive_whole, actor, data)
    await _do(backups.check, actor, me(request).pk, token, body.password)
    return _started(request, "/backup/restore")


@route("POST", "/backup/restore/cancel", A, writes=False)
async def restore_cancel(request: Request) -> Response:
    await read_body(request)
    await _do(sv(request).backups.cancel, actor_of(request))
    if wants_json(request):
        return json_response({"ok": True})
    return _started(request, "/backup/restore")


class ConfirmBody(Model):
    word: str = Field(min_length=1, max_length=20)
    both: bool = False


@route("POST", "/backup/restore/confirm", AR, writes=False)
async def restore_confirm(request: Request) -> Response:
    """The word is the written confirmation of this action, in both modes."""
    body = parse(ConfirmBody, await read_body(request))
    if body.word.casefold() not in RESTORE_WORDS:
        raise ApiError(403, "E_CONFIRMATION_REQUIRED")
    await _do(sv(request).backups.confirm, actor_of(request), me(request).pk, both_in_use=body.both)
    return _started(request, "/backup/restore")
