"""Request bodies: JSON or form, parsed once and validated with strict pydantic models."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.datastructures import UploadFile
from starlette.requests import Request

from app.api.errors import ApiError
from app.core.textcheck import TEXT_CHARS_ERROR

MAX_FIELDS = 200
# The edit route takes JSON only and refuses anything else itself, with a 400 (SPEC 9).
JSON_ONLY_PATH = re.compile(r"/import/[0-9]+/grid/edits\Z")


def _reject_constant(_name: str) -> Any:
    """``NaN`` and ``Infinity`` are not JSON: refused instead of becoming a float."""
    raise ValueError("constant")


MAX_NUMBER_CHARS = 40
MAX_EXPONENT = 30


def _parse_int(text: str) -> int:
    """Integers of at most 40 characters (a 5000-digit literal costs a quadratic conversion)."""
    if len(text) > MAX_NUMBER_CHARS:
        raise ValueError("number too long")
    return int(text)


def _parse_float(text: str) -> Decimal:
    """Decimals of at most 40 characters and a magnitude below 10^30: ``1e10000000`` would make
    pydantic build a ten-million-digit ``int`` and block the event loop (F5d-M1)."""
    if len(text) > MAX_NUMBER_CHARS:
        raise ValueError("number too long")
    value = Decimal(text)
    if value.is_finite() and abs(value.adjusted()) > MAX_EXPONENT:
        raise ValueError("number out of range")
    return value


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A repeated key is refused, as in the query string and forms (F5d-B2)."""
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


class Model(BaseModel):
    """Base of every request model: no unknown fields, no input echoed in errors (LCE-I1)."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)


M = TypeVar("M", bound=Model)


@dataclass
class Body:
    fields: dict[str, Any] = field(default_factory=dict)
    files: dict[str, UploadFile] = field(default_factory=dict)
    csrf_token: str | None = None
    confirmation: str | None = None


def _clean(raw: dict[str, Any]) -> Body:
    body = Body()
    token = raw.pop("csrf_token", None)
    confirmation = raw.pop("confirmation", None)
    body.csrf_token = token if isinstance(token, str) else None
    body.confirmation = confirmation if isinstance(confirmation, str) else None
    body.fields = raw
    return body


async def read_body(request: Request) -> Body:
    """The parsed body of an unsafe request (cached in ``request.state``)."""
    cached: Body | None = getattr(request.state, "body", None)
    if cached is not None:
        return cached
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    body = Body()
    if ctype != "application/json" and JSON_ONLY_PATH.search(request.url.path):
        pass  # nothing is parsed; the route answers 400
    elif ctype == "application/json":
        raw = await request.body()
        if raw:
            try:
                data = json.loads(
                    raw,
                    parse_float=_parse_float,
                    parse_int=_parse_int,
                    parse_constant=_reject_constant,
                    object_pairs_hook=_no_duplicates,
                )
            except (ValueError, RecursionError):
                raise ApiError(400, "E_BODY_INVALID") from None
            if not isinstance(data, dict) or len(data) > MAX_FIELDS:
                raise ApiError(400, "E_BODY_INVALID")
            body = _clean(data)
    elif ctype in {"application/x-www-form-urlencoded", "multipart/form-data"}:
        try:
            form = await request.form(max_files=2, max_fields=MAX_FIELDS)
        except Exception:  # noqa: BLE001 - malformed multipart/urlencoded: a closed 400
            raise ApiError(400, "E_BODY_INVALID") from None
        data = {}
        files: dict[str, UploadFile] = {}
        for key, value in form.multi_items():
            if isinstance(value, UploadFile):
                files[key] = value
                continue
            if value == "":
                continue  # blank form fields are "not given"
            if key in data:
                data[key] = (
                    [*data[key], value] if isinstance(data[key], list) else [data[key], value]
                )
            else:
                data[key] = value
        body = _clean(data)
        body.files = files
    elif (await request.body()) != b"":
        raise ApiError(415, "E_BODY_TYPE")
    request.state.body = body
    return body


def parse[M: BaseModel](model: type[M], body: Body) -> M:
    """Validate with ``model``; a failure is a 400 that names only the offending fields."""
    try:
        return model.model_validate(body.fields)
    except ValidationError as exc:
        errors = exc.errors()
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in errors})
        code = (
            "E_TEXT_CHARS" if any(e["type"] == TEXT_CHARS_ERROR for e in errors) else "E_VALIDATION"
        )
        raise ApiError(400, code, extra={"fields": fields[:20]}) from None


def parse_query[M: BaseModel](model: type[M], request: Request) -> M:
    """Validate the query string (ids, dates and types only; WEB-I2)."""
    raw: dict[str, Any] = {}
    for key, value in request.query_params.multi_items():
        raw[key] = (
            [*raw[key], value]
            if key in raw and isinstance(raw[key], list)
            else ([raw[key], value] if key in raw else value)
        )
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        raise ApiError(400, "E_VALIDATION", extra={"fields": fields[:20]}) from None


async def read_upload(body: Body, name: str, limit: int) -> bytes:
    """The bytes of an uploaded file, at most ``limit`` (the reader checks content and type)."""
    upload = body.files.get(name)
    if upload is None:
        raise ApiError(400, "E_FILE_REQUIRED")
    data = await upload.read(limit + 1)
    await upload.close()
    if len(data) > limit:
        raise ApiError(413, "E_FILE_TOO_LARGE")
    return data
