"""Helpers shared by the route modules."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import date
from typing import Any

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

from app.api.access import Principal
from app.api.deps import principal_of, services
from app.api.errors import ApiError
from app.api.serialize import to_jsonable
from app.api.services import Services
from app.core.types import Actor
from app.db.types import utc_now_text


def sv(request: Request) -> Services:
    return services(request)


def me(request: Request) -> Principal:
    return principal_of(request)


def actor_of(request: Request) -> Actor:
    return principal_of(request).actor


def path_id(request: Request, name: str = "id") -> int:
    """A path parameter declared with the ``int`` convertor (digits only)."""
    value = int(request.path_params[name])
    if value > 2**62:
        raise ApiError(404, "E_NOT_FOUND")
    return value


async def run[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a blocking service call in the thread pool."""
    return await run_in_threadpool(fn, *args, **kwargs)


class ExportGate:
    """A large export holds its rows and its file in memory: `slots` at a time for the
    installation, one per user, and a pause before the same user's next one. The rest are told
    to retry instead of queueing on the thread pool (audit H-3, H2-1)."""

    def __init__(
        self,
        slots: int,
        cooldown: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.slots = slots
        self.cooldown = cooldown
        self._clock = clock
        self._sleep = sleep
        self._waiting: set[str] = set()
        self._lock = threading.Lock()
        self._running: set[str] = set()
        self._ended: dict[str, float] = {}

    def enter(self, key: str) -> bool:
        with self._lock:
            now = self._clock()
            self._ended = {k: t for k, t in self._ended.items() if now - t < self.cooldown}
            if key in self._running or key in self._ended or len(self._running) >= self.slots:
                return False
            self._running.add(key)
            return True

    def enter_after_pause(self, key: str) -> bool:
        """`enter`; when the only thing in the way is this user's own pause (a second click), wait
        it out. One request per user waits, so no thread pool fills with sleepers (audit H3-5)."""
        if self.enter(key):
            return True
        with self._lock:
            ended = self._ended.get(key)
            if ended is None or key in self._running or key in self._waiting:
                return False
            left = min(self.cooldown, max(0.0, self.cooldown - (self._clock() - ended)))
            self._waiting.add(key)
        try:
            self._sleep(left)
            return self.enter(key)
        finally:
            with self._lock:
                self._waiting.discard(key)

    def leave(self, key: str) -> None:
        with self._lock:
            self._running.discard(key)
            self._ended[key] = self._clock()


EXPORT_GATE = ExportGate(2, 1.0)


async def run_export[T](actor: Actor, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """`run` for the exports of lists and reports, behind the shared gate."""
    key = f"{actor.kind}:{actor.id}"

    def gated() -> T:
        if not EXPORT_GATE.enter_after_pause(key):
            raise ApiError(429, "E_EXPORT_BUSY", headers={"Retry-After": "5"})
        try:
            return fn(*args, **kwargs)
        finally:
            EXPORT_GATE.leave(key)

    return await run(gated)


def set_archived(row: Any, archived: bool) -> None:
    row.archived_at = utc_now_text() if archived else None


def row_or_404(session: Session, model: Any, row_id: int) -> Any:
    row = session.get(model, row_id)
    if row is None:
        raise ApiError(404, "E_NOT_FOUND")
    return row


def ok(**data: Any) -> JSONResponse:
    return JSONResponse(to_jsonable({"ok": True, **data}))


def created(**data: Any) -> JSONResponse:
    return JSONResponse(to_jsonable({"ok": True, **data}), status_code=201)


def see_other(location: str, headers: dict[str, str] | None = None) -> RedirectResponse:
    return RedirectResponse(location, status_code=303, headers=headers)


def parse_month(text: str) -> date:
    """``yyyy-mm`` to the first day of the month (anything else is a 400)."""
    parts = text.split("-")
    if (
        len(parts) != 2
        or len(parts[0]) != 4
        or len(parts[1]) != 2
        or not all(p.isascii() and p.isdigit() for p in parts)
    ):
        raise ApiError(400, "E_MONTH_RANGE")
    year, month = int(parts[0]), int(parts[1])
    if not 1 <= month <= 12 or year < 1900:
        raise ApiError(400, "E_MONTH_RANGE")
    return date(year, month, 1)
