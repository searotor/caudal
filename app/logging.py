"""Structured JSON logging to stdout (SPEC 12, THREAT_MODEL LCE-I1).

Policy: a log line carries a UTC timestamp, level, logger name, correlation id and a *message
code*; extra fields are ids, counts, durations and codes only. Free-text messages from other
libraries are never emitted (only their logger name and `LOG_UNSTRUCTURED`), and tracebacks carry
frames (file, line, function) and the exception type, never locals nor the exception message.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import traceback
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_CODE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,63}")
_STR_FIELD_RE = re.compile(r"(?:[a-z][a-z0-9_.]{0,39}|[EW]_[A-Z0-9_]{1,60})")
_FIELDS_ATTR = "caudal_fields"
_OPERATOR_FIELD_RE = re.compile(r"[A-Za-z0-9:_.-]{1,128}")


def new_correlation_id() -> str:
    cid = uuid.uuid4().hex[:16]
    correlation_id.set(cid)
    return cid


def _safe_field(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str) and _STR_FIELD_RE.fullmatch(value):
        return value
    return "[redacted]"


def log_event(logger: logging.Logger, level: int, code: str, **fields: Any) -> None:
    """Emit `code` with scalar fields. Non-code strings and other types are redacted."""
    logger.log(level, code, extra={_FIELDS_ATTR: {k: _safe_field(v) for k, v in fields.items()}})


def log_for_operator(logger: logging.Logger, level: int, code: str, **fields: str) -> None:
    """Emit values that are meant to be read by the person who runs the server.

    The only two uses: the one-time setup token and the fingerprint of the TLS certificate
    (SPEC 8.6, 9.2). Nothing user-supplied may be passed here; each value is limited to a
    conservative alphabet and anything else is redacted like in `log_event`.
    """
    clean = {
        k: v if isinstance(v, str) and _OPERATOR_FIELD_RE.fullmatch(v) else "[redacted]"
        for k, v in fields.items()
    }
    logger.log(level, code, extra={_FIELDS_ATTR: clean})


def _frames(exc_info: Any) -> list[str]:
    _, _, tb = exc_info
    return [
        f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno}:{f.name}" for f in traceback.extract_tb(tb)
    ]


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        msg = record.msg if isinstance(record.msg, str) else ""
        code = msg if _CODE_RE.fullmatch(msg) and not record.args else "LOG_UNSTRUCTURED"
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
            + "Z",
            "level": record.levelname,
            "logger": record.name,
            "cid": correlation_id.get(),
            "code": code,
        }
        fields = getattr(record, _FIELDS_ATTR, None)
        if isinstance(fields, dict):
            entry["fields"] = fields
        if record.exc_info and record.exc_info[0] is not None:
            entry["exc_type"] = record.exc_info[0].__name__
            entry["frames"] = _frames(record.exc_info)
        return json.dumps(entry, separators=(",", ":"), ensure_ascii=True, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
