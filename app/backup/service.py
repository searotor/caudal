"""Copies and restorations asked for from the screen: one thing at a time, in the background.

Making or checking a large copy can take longer than a proxy waits for an answer, so each request
starts the work and the page asks how it goes. Everything lives in ``<data>/tmp`` and in memory:
a restart forgets it, and what is left is deleted an hour after it was made.
"""

from __future__ import annotations

import errno
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import copy_context
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.modes import AddonOptions, Mode
from app.auth.passwords import HasherBusyError, PasswordPolicyError, check_policy
from app.auth.throttle import delay_for
from app.backup import format as fmt
from app.backup.create import Created, Slot, SpaceError, create, need_space
from app.backup.place import Outcome
from app.backup.restore import NoAdministratorError, Opened, Preview, Target, leave_ready, open_copy
from app.core.roles import require_admin
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.datadir import DataPaths
from app.db.user_data import has_user_data
from app.imports.tmpfiles import TmpFiles
from app.imports.types import TmpFile
from app.logging import log_event

_log = logging.getLogger("caudal.backup")

CHUNK_BYTES: Final = 8 * 2**20  # the Supervisor takes at most 16 MiB in one request
FORM_BYTES: Final = 16 * 2**20  # without JavaScript: the whole file in one request
KEEP_SECONDS: Final = 3600.0
_STATUS: Final = {
    "E_BACKUP_BUSY": 409,
    "E_BACKUP_NOT_EMPTY": 409,
    "E_BACKUP_NEWER": 409,
    "E_BACKUP_NEWER_FORMAT": 409,
    "E_BACKUP_EXPIRED": 409,
    "E_BACKUP_THROTTLED": 429,
    "E_BACKUP_LARGE": 413,
    "E_BACKUP_SPACE": 507,
    "E_LOGIN_BUSY": 503,
    "E_INTERNAL": 500,
}


class BackupError(Exception):
    """A refusal with a closed code; ``extra`` holds a version or a number of seconds."""

    def __init__(self, code: str, **extra: str | int) -> None:
        super().__init__(code)
        self.code = code
        self.extra = extra
        self.status = _STATUS.get(code, 400)


@dataclass
class _Job:
    kind: str  # create | check | restore
    owner: str
    running: bool = True
    error: BackupError | None = None


@dataclass
class _Copy:
    made: Created
    at: float


@dataclass
class _Upload:
    owner: str
    size: int
    file: TmpFile
    at: float
    token: str = field(default_factory=lambda: secrets.token_hex(16))
    received: int = 0
    number: int = 0  # of the next piece
    opened: Opened | None = None


@dataclass(frozen=True)
class Contents:
    """What this installation has now."""

    accounts: int
    movements: int
    empty: bool


def _key(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}"


def contents(factory: sessionmaker[Session]) -> Contents:
    with factory() as session:

        def count(model: type[m.Base]) -> int:
            return session.scalar(select(func.count()).select_from(model)) or 0

        return Contents(count(m.Account), count(m.Movement), not has_user_data(session))


class Backups:
    def __init__(
        self,
        factory: sessionmaker[Session],
        paths: DataPaths,
        tmp: TmpFiles,
        slot: Slot,
        *,
        mode: Mode,
        version: str,
        options: AddonOptions | None,
        scheduler: AsyncIOScheduler,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._factory = factory
        self._paths = paths
        self._tmp = tmp
        self._slot = slot
        self._mode = mode
        self._version = version
        self._options = options
        self._clock = clock
        self._lock = threading.RLock()
        self._job: _Job | None = None
        self._thread: threading.Thread | None = None
        self._copy: _Copy | None = None
        self._upload: _Upload | None = None
        self._failures = 0
        self._next_attempt = 0.0
        self.boot = secrets.token_hex(8)  # another one after each start: the page sees the restart
        self._outcome: Outcome | None = paths.restored  # of the restoration before this start
        self._started = clock()
        # Set by the entry point: close the server and start again in this same process.
        self.restart: Callable[[], None] = lambda: None
        scheduler.add_job(self.tidy, "interval", minutes=5, id="caudal-backup-tidy")

    # ------------------------------------------------------------------ what there is

    def tidy(self) -> None:
        """Delete what was made more than an hour ago."""
        with self._lock:
            if self._running():
                return
            now = self._clock()
            if self._copy is not None and now - self._copy.at >= KEEP_SECONDS:
                self._drop_copy()
            if self._upload is not None and now - self._upload.at >= KEEP_SECONDS:
                self._drop_upload()

    @contextmanager
    def reserved(self) -> Iterator[None]:
        """Nothing is made, received or restored meanwhile (the total deletion of data)."""
        with self._lock:
            if self._running():
                raise BackupError("E_BACKUP_BUSY")
            job = self._job = _Job("wipe", "")
        try:
            yield
        finally:
            with self._lock:
                job.running = False

    def discard(self) -> None:
        """Delete every copy made or received here; with the turn ``reserved``."""
        with self._lock:
            self._drop_copy()
            self._drop_upload()

    def state(self, by: Actor) -> dict[str, Any]:
        """For the page that waits: codes and flags only."""
        require_admin(by)
        self.tidy()
        with self._lock:
            job = self._job if self._job is not None and self._job.owner == _key(by) else None
            error = None if job is None else job.error
            recent = self._clock() - self._started < KEEP_SECONDS
            return {
                "boot": self.boot,
                "working": job.kind if job is not None and job.running else None,
                "error": None if error is None else {"error": error.code, **error.extra},
                "outcome": self._outcome if recent else None,
            }

    def copy(self, by: Actor) -> Created | None:
        require_admin(by)
        self.tidy()
        with self._lock:
            return None if self._copy is None else self._copy.made

    def file(self, by: Actor) -> Path | None:
        made = self.copy(by)
        return None if made is None else self._tmp.path(made.file)

    def preview(self, by: Actor) -> Preview | None:
        require_admin(by)
        self.tidy()
        with self._lock:
            upload = self._upload
            if upload is None or upload.owner != _key(by) or upload.opened is None:
                return None
            return upload.opened.preview

    # ------------------------------------------------------------------ the work

    def _running(self) -> bool:
        return self._job is not None and self._job.running

    def _begin(self, kind: str, by: Actor, work: Callable[[], None]) -> None:
        """Run ``work`` in its own thread; the lock is held by the caller."""
        if self._running():
            raise BackupError("E_BACKUP_BUSY")
        job = self._job = _Job(kind, _key(by))

        def run() -> None:
            error: BackupError | None = None
            try:
                work()
            except BackupError as exc:
                error = exc
            except HasherBusyError as exc:
                error = BackupError(exc.code)
            except SpaceError:
                error = BackupError("E_BACKUP_SPACE")
            except NoAdministratorError:
                log_event(_log, logging.WARNING, "BACKUP_NOT_OPENED", reason="no_administrator")
                error = BackupError("E_BACKUP_NO_ADMIN")
            except Exception as exc:  # noqa: BLE001 - the page needs an answer, whatever it was
                full = isinstance(exc, OSError) and exc.errno in {errno.ENOSPC, errno.EDQUOT}
                error = BackupError("E_BACKUP_SPACE" if full else "E_INTERNAL")
                log_event(
                    _log, logging.ERROR, "E_BACKUP_JOB", kind=kind, exc_type=type(exc).__name__
                )
            with self._lock:
                # a restoration that is ready goes on until the process starts again
                job.error, job.running = error, kind == "restore" and error is None

        self._thread = threading.Thread(
            target=copy_context().run, args=(run,), name=f"backup-{kind}", daemon=True
        )
        self._thread.start()

    def wait(self) -> None:
        """Until the work in progress ends (tests)."""
        if self._thread is not None:
            self._thread.join()

    # ------------------------------------------------------------------ making a copy

    def create(self, by: Actor, password: str, again: str, *, provider_keys: bool) -> None:
        require_admin(by)
        if password != again:
            raise BackupError("E_BACKUP_PASSWORD_MATCH")
        try:
            check_policy(password)
        except PasswordPolicyError as exc:
            raise BackupError(exc.code) from None

        def work() -> None:
            made = create(
                self._paths,
                self._tmp,
                self._slot,
                password=password,
                provider_keys=provider_keys,
                version=self._version,
            )
            with self._lock:
                self._copy = _Copy(made, self._clock())
            with self._factory.begin() as session:
                write_audit(
                    session.connection(),
                    AuditAction.BACKUP_CREATE,
                    detail={"bytes": made.file.size},
                    actor=by,
                )
            log_event(_log, logging.INFO, "BACKUP_CREATED", keys_left_out=made.keys_left_out)

        def safe_work() -> None:
            try:
                work()
            except fmt.CopyError as exc:  # the database of this installation is not as it should
                log_event(_log, logging.ERROR, "BACKUP_REFUSED", reason=exc.reason)
                raise BackupError("E_BACKUP_DATABASE") from None

        with self._lock:
            if self._running():
                raise BackupError("E_BACKUP_BUSY")
            self._drop_copy()  # one at a time, so that they never fill the disk
            self._begin("create", by, safe_work)

    def _drop_copy(self) -> None:
        if self._copy is not None:
            self._tmp.delete(self._copy.made.file)
            self._copy = None

    # ------------------------------------------------------------------ receiving a copy

    def _require_empty(self) -> None:
        if not contents(self._factory).empty:
            raise BackupError("E_BACKUP_NOT_EMPTY")

    def start(self, by: Actor, size: int) -> str:
        """Announce a file of ``size`` bytes; what was being received before is forgotten."""
        require_admin(by)
        with self._lock:
            if self._running():  # before looking at data that may be being deleted
                raise BackupError("E_BACKUP_BUSY")
        self._require_empty()
        if size > fmt.MAX_COPY_BYTES:
            raise BackupError("E_BACKUP_LARGE")
        with self._lock:
            if self._running():
                raise BackupError("E_BACKUP_BUSY")
            self._drop_upload()
            try:
                need_space(self._paths.tmp, 2 * size)  # the file and what is inside
            except SpaceError:
                raise BackupError("E_BACKUP_SPACE") from None
            self._upload = _Upload(_key(by), size, self._tmp.write((), 0), self._clock())
            return self._upload.token

    def _mine(self, by: Actor, token: str) -> _Upload:
        upload = self._upload
        if (
            upload is None
            or upload.owner != _key(by)
            or not secrets.compare_digest(upload.token.encode(), token.encode())
        ):
            raise BackupError("E_BACKUP_EXPIRED")
        return upload

    def receive(self, by: Actor, token: str, number: int, data: bytes) -> int:
        """The piece ``number`` (from 0). All are ``CHUNK_BYTES`` long except the last one. The
        previous piece again is accepted and ignored: its answer may have been lost."""
        require_admin(by)
        self.tidy()
        with self._lock:
            if self._running():
                raise BackupError("E_BACKUP_BUSY")
            upload = self._mine(by, token)
            if number == upload.number - 1:
                return upload.received
            expected = min(CHUNK_BYTES, upload.size - upload.received)
            if number != upload.number or not data or len(data) != expected:
                raise BackupError("E_BACKUP_CHUNK")
            if number == 0 and data[: len(fmt.MAGIC)] != fmt.MAGIC:
                self._drop_upload()  # something else: no need to receive the rest
                raise BackupError("E_BACKUP_OPEN")
            self._append(upload, data)
            return upload.received

    def _append(self, upload: _Upload, data: bytes) -> None:
        flags = os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW
        try:
            with os.fdopen(os.open(self._tmp.path(upload.file), flags), "wb") as handle:
                handle.write(data)
        except OSError:
            self._drop_upload()
            raise BackupError("E_BACKUP_SPACE") from None
        upload.received += len(data)
        upload.number += 1
        upload.at = self._clock()

    def receive_whole(self, by: Actor, data: bytes) -> str:
        """The file in a single form, for a browser without JavaScript."""
        token = self.start(by, max(len(data), 1))
        with self._lock:
            self._append(self._mine(by, token), data)
        return token

    def cancel(self, by: Actor) -> None:
        require_admin(by)
        with self._lock:
            if self._upload is not None and self._upload.owner == _key(by):
                if self._running():
                    raise BackupError("E_BACKUP_BUSY")
                self._drop_upload()

    def _drop_upload(self) -> None:
        if self._upload is not None:
            self._tmp.delete(self._upload.file)
            if self._upload.opened is not None:
                self._upload.opened.delete(self._tmp)
            self._upload = None

    # ------------------------------------------------------------------ looking inside

    def _target(self, user_pk: int) -> Target:
        return Target(self._paths, self._factory, self._mode, self._version, self._options, user_pk)

    def check(self, by: Actor, user_pk: int, token: str, password: str) -> None:
        """Open what was received. A wrong password and a damaged or invented file end in the
        same code; which one it was only goes to the log, as a closed word."""
        require_admin(by)
        self.tidy()

        def work() -> None:
            try:
                opened = open_copy(
                    upload.file,
                    self._tmp,
                    self._slot,
                    password=password,
                    target=self._target(user_pk),
                )
            except fmt.NewerCopyError as exc:
                log_event(_log, logging.INFO, "BACKUP_NEWER")
                if exc.version is None:  # not even its index can be read
                    raise BackupError("E_BACKUP_NEWER_FORMAT", here=self._version) from None
                raise BackupError(
                    "E_BACKUP_NEWER", version=exc.version, here=self._version
                ) from None
            except fmt.CopyError as exc:
                log_event(_log, logging.WARNING, "BACKUP_NOT_OPENED", reason=exc.reason)
                with self._lock:
                    self._failures += 1
                    wait = delay_for(self._failures).total_seconds()
                    self._next_attempt = self._clock() + wait
                raise BackupError("E_BACKUP_OPEN") from None
            with self._lock:
                self._failures = 0
                upload.opened, upload.at = opened, self._clock()
                self._tmp.delete(upload.file)  # not needed any more: room for what comes

        with self._lock:
            upload = self._mine(by, token)
            if upload.received != upload.size or upload.opened is not None:
                raise BackupError("E_BACKUP_CHUNK")
            wait = self._next_attempt - self._clock()
            if wait > 0:
                raise BackupError("E_BACKUP_THROTTLED", retry_after=int(wait) + 1)
            self._begin("check", by, work)

    # ------------------------------------------------------------------ putting it in place

    def confirm(self, by: Actor, user_pk: int, *, both_in_use: bool) -> None:
        """Leave the checked copy ready and restart; the change is made at the start."""
        require_admin(by)
        self.tidy()

        def work() -> None:
            try:
                self._require_empty()
                target = self._target(user_pk)
                leave_ready(opened, self._tmp, target, both_in_use=both_in_use, by=by)
            except BaseException:
                with self._lock:
                    self._drop_upload()  # it may be half changed: it has to be sent again
                raise
            log_event(
                _log, logging.INFO, "RESTORE_READY", actor_kind=by.kind, actor_id=int(by.id or 0)
            )
            self.restart()

        with self._lock:
            upload = self._upload
            if upload is None or upload.owner != _key(by) or upload.opened is None:
                raise BackupError("E_BACKUP_EXPIRED")
            opened = upload.opened
            self._require_empty()
            self._begin("restore", by, work)
