"""Sandboxed execution of the file readers (SPEC 6 step 2; THREAT_MODEL SUB-D3, SUP-2, D-12).

The reader runs in a child process started with ``multiprocessing`` ``spawn`` that

* gets an environment without secrets (``SUPERVISOR_TOKEN`` and any variable whose name
  contains TOKEN, KEY, SECRET, PASSWORD...): the application reads them once at startup and
  removes them for good (``scrub_environ``), and the child removes any that is left before it
  touches the file;
* applies ``RLIMIT_CPU`` and, where the OS honours it, ``RLIMIT_AS``. **macOS does not enforce
  ``RLIMIT_AS``** (and a low value could break the interpreter), so there only the CPU limit and
  the wall-clock timer apply; Linux (the Docker image and the add-on) enforces all three;
* is killed by the parent when the wall-clock timer expires.

Only one reader runs at a time per installation (an exclusive ``flock`` on ``reader.lock`` in
the data directory, which also serialises threads). The result travels as JSON text over the pipe
(Decimal/date as tagged strings) and is rebuilt and validated by the parent: no object is
unpickled. (``multiprocessing`` itself pickles the plain-``str``/``int`` start-up arguments.)
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import multiprocessing
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from app.imports.interpret import GridJob, Interpretation, interpret_job
from app.imports.types import (
    CellValue,
    FileLimitExceeded,
    FileOptions,
    FileType,
    ImportError_,
    Limits,
    ReaderKilled,
    Sheet,
    SheetSelector,
    TmpFile,
    UnsupportedFile,
    Workbook,
)

E_FILE_READER_KILLED = "E_FILE_READER_KILLED"
E_READER_BUSY = "E_READER_BUSY"
MAX_RESULT_BYTES = 256 * 2**20

Reader = Callable[[bytes, FileOptions, Limits], Workbook]
GridHook = Callable[[GridJob], Interpretation]

_TOKEN_RE = re.compile(r"[0-9a-f]{16,128}")
_CODE_RE = re.compile(r"[EW]_[A-Z0-9_]{1,60}")
_DETAIL_RE = re.compile(r"[A-Za-z0-9_.:-]{1,80}")
_SENSITIVE = ("TOKEN", "KEY", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "SUPERVISOR")


def is_sensitive_env(name: str) -> bool:
    upper = name.upper()
    return any(word in upper for word in _SENSITIVE)


def scrub_environ() -> None:
    """Remove every secret from the environment of this process, for good (audit H-4): no child
    inherits one and no thread ever sees a value come and go."""
    for name in [k for k in os.environ if is_sensitive_env(k)]:
        del os.environ[name]


# --------------------------------------------------------------------------- wire format


def _enc_cell(value: CellValue) -> Any:
    if value is None or isinstance(value, str | bool):
        return value
    if isinstance(value, Decimal):
        return ["D", str(value)]
    if isinstance(value, datetime):  # before date: datetime is a date subclass
        return ["t", value.isoformat()]
    if isinstance(value, date):
        return ["d", value.isoformat()]
    raise TypeError("cell")


def encode_workbook(book: Workbook) -> str:
    return json.dumps(
        {
            "file_type": book.file_type.value,
            "warnings": list(book.warnings),
            "sheets": [
                {
                    "name": sheet.name,
                    "rows": [[_enc_cell(c) for c in row] for row in sheet.rows],
                    "merged": [list(m) for m in sheet.merged],
                }
                for sheet in book.sheets
            ],
        },
        separators=(",", ":"),
    )


class _BadResult(Exception):
    pass


_MAX_MERGED = 100_000


def _dec_cell(raw: Any, max_chars: int) -> CellValue:
    if raw is None or isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        if len(raw) > max_chars:
            raise _BadResult
        return raw
    if isinstance(raw, list) and len(raw) == 2 and isinstance(raw[1], str):
        tag, text = raw
        try:
            if len(text) > max_chars:
                raise _BadResult
            if tag == "D":
                value = Decimal(text)
                if not value.is_finite():
                    raise _BadResult
                return value
            if tag == "d":
                return date.fromisoformat(text)
            if tag == "t":
                return datetime.fromisoformat(text)
        except (InvalidOperation, ValueError):
            raise _BadResult from None
    raise _BadResult


def decode_workbook(text: str, limits: Limits) -> Workbook:
    """Rebuild and validate a workbook from the JSON wire format (raises ``ReaderKilled``)."""
    try:
        raw = json.loads(text, parse_constant=_reject_constant)
        file_type = FileType(raw["file_type"])
        warnings = tuple(raw["warnings"])
        if not all(isinstance(w, str) and _CODE_RE.fullmatch(w) for w in warnings):
            raise _BadResult
        sheets = []
        if len(raw["sheets"]) > limits.max_sheets:
            raise _BadResult
        for s in raw["sheets"]:
            if not isinstance(s["name"], str) or len(s["rows"]) > limits.max_rows:
                raise _BadResult
            rows = []
            for row in s["rows"]:
                if len(row) > limits.max_columns:
                    raise _BadResult
                rows.append(tuple(_dec_cell(c, limits.max_cell_chars) for c in row))
            merged = []
            width = max((len(r) for r in rows), default=0)
            if len(s["merged"]) > min(_MAX_MERGED, len(rows) * width):
                raise _BadResult
            for m in s["merged"]:
                if len(m) != 4 or not all(isinstance(i, int) and i >= 0 for i in m):
                    raise _BadResult
                merged.append((m[0], m[1], m[2], m[3]))
            sheets.append(Sheet(s["name"], tuple(rows), tuple(merged)))
        return Workbook(file_type, tuple(sheets), warnings)
    except (_BadResult, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        raise ReaderKilled(E_FILE_READER_KILLED, "bad_result") from None


def _reject_constant(_: str) -> Any:
    raise ValueError("constant")


# --------------------------------------------------------------------------- child


def apply_rlimits(limits: Limits) -> None:
    import resource

    def attempt(which: int, soft: int, hard: int | None = None) -> None:
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(which, (soft, soft if hard is None else hard))

    attempt(resource.RLIMIT_CORE, 0)
    attempt(resource.RLIMIT_CPU, limits.rlimit_cpu_seconds, limits.rlimit_cpu_seconds + 2)
    if sys.platform != "darwin":  # macOS does not enforce RLIMIT_AS
        attempt(resource.RLIMIT_AS, limits.rlimit_as_bytes)


def _error_payload(exc: BaseException) -> dict[str, Any]:
    if isinstance(exc, MemoryError):
        return {"kind": "memory"}
    if isinstance(exc, ImportError_):
        kind = (
            "limit"
            if isinstance(exc, FileLimitExceeded)
            else "unsupported"
            if isinstance(exc, UnsupportedFile)
            else "import"
        )
        return {"kind": kind, "code": exc.code, "detail": exc.detail}
    return {"kind": "crash"}


def _child_main(conn: Connection, params: dict[str, Any], hook: Reader | None = None) -> None:
    payload: dict[str, Any]
    try:
        scrub_environ()
        limits = Limits(**params["limits"])
        options = FileOptions(
            encoding=params["options"]["encoding"],
            delimiter=params["options"]["delimiter"],
            quote=params["options"]["quote"],
            sheets=SheetSelector(**params["options"]["sheets"]),
        )
        file_type = FileType(params["file_type"])
        read: Reader
        if hook is not None:
            read = hook
        else:
            from app.imports.readers import read_workbook

            def read(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
                return read_workbook(data, file_type, options, limits)

        apply_rlimits(limits)
        data = _read_file(Path(params["path"]), limits)
        payload = {"ok": encode_workbook(read(data, options, limits))}
    except BaseException as exc:  # noqa: BLE001  (everything is reported as a coded error)
        payload = {"err": _error_payload(exc)}
    try:
        conn.send_bytes(json.dumps(payload, separators=(",", ":")).encode())
    finally:
        conn.close()


def _read_file(path: Path, limits: Limits) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    # The parent passes `<tmp_dir>/<token>` (token checked against _TOKEN_RE in `run`).
    fd = os.open(path, flags)  # nosemgrep: caudal.no-user-path
    with os.fdopen(fd, "rb") as handle:
        data = handle.read(limits.max_bytes + 1)
    if len(data) > limits.max_bytes:
        raise FileLimitExceeded("E_FILE_LIMIT", "bytes")
    return data


# --------------------------------------------------------------------------- parent


def _grid_child_main(
    conn: Connection, params: dict[str, Any], hook: GridHook | None = None
) -> None:
    """Interpret the edited grid of a preview again (SPEC 6.7.3), under the same limits."""
    payload: dict[str, Any]
    try:
        scrub_environ()
        limits = Limits(**params["limits"])
        job = GridJob(**params["job"])
        apply_rlimits(limits)
        payload = {"ok": (hook or interpret_job)(job).model_dump_json()}
    except BaseException as exc:  # noqa: BLE001  (everything is reported as a coded error)
        payload = {"err": _error_payload(exc)}
    try:
        conn.send_bytes(json.dumps(payload, separators=(",", ":")).encode())
    finally:
        conn.close()


def _raise_child_error(err: Any) -> None:
    kind = err.get("kind") if isinstance(err, dict) else None
    if kind == "memory":
        raise ReaderKilled(E_FILE_READER_KILLED, "memory")
    if kind in ("limit", "unsupported", "import"):
        code, detail = err.get("code"), err.get("detail")
        if not (isinstance(code, str) and _CODE_RE.fullmatch(code)):
            code = "E_FILE_TYPE"
        if not (isinstance(detail, str) and _DETAIL_RE.fullmatch(detail)):
            detail = None
        cls = {"limit": FileLimitExceeded, "unsupported": UnsupportedFile}.get(kind, ImportError_)
        raise cls(code, detail)
    raise ReaderKilled(E_FILE_READER_KILLED, "crash")


class ReaderSandbox:
    """Runs the readers in a limited child process, one at a time.

    ``tmp_dir`` is the data directory's ``tmp`` folder (``DataPaths.tmp``); the lock file lives
    next to it, never inside it. ``reader_factory`` is a module-level function that replaces the
    reader in the child. It exists **only for tests**: it is a callable (no name is resolved, no
    module is imported by this code; ``spawn`` pickles it by reference), so no file, setting or
    request can select it, and production code never passes it.
    """

    def __init__(
        self,
        tmp_dir: Path,
        *,
        lock_timeout: float = 30.0,
        reader_factory: Reader | None = None,
        grid_factory: GridHook | None = None,
    ) -> None:
        self._tmp_dir = tmp_dir
        self._lock_path = tmp_dir.parent / "reader.lock"
        self._lock_timeout = lock_timeout
        self._hook = reader_factory
        self._grid_hook = grid_factory  # tests only, like ``reader_factory``

    @contextlib.contextmanager
    def _exclusive(self) -> Iterator[None]:
        fd = os.open(self._lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            deadline = time.monotonic() + self._lock_timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ImportError_(E_READER_BUSY) from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def run(
        self, tmp_path: TmpFile, file_type: FileType, options: FileOptions, limits: Limits
    ) -> Workbook:
        if not _TOKEN_RE.fullmatch(tmp_path.token):
            raise UnsupportedFile("E_FILE_TYPE", "token")
        params = {
            "path": str(self._tmp_dir / tmp_path.token),
            "file_type": file_type.value,
            "options": {
                "encoding": options.encoding,
                "delimiter": options.delimiter,
                "quote": options.quote,
                "sheets": dataclasses.asdict(options.sheets),
            },
            "limits": dataclasses.asdict(limits),
        }
        ok = self._result(_child_main, params, self._hook, limits)
        return decode_workbook(ok, limits)

    def run_grid(self, job: GridJob, limits: Limits) -> Interpretation:
        """SPEC 6.7.3: extraction and interpretation of the edited grid in a limited child."""
        params = {"job": dataclasses.asdict(job), "limits": dataclasses.asdict(limits)}
        ok = self._result(_grid_child_main, params, self._grid_hook, limits)
        try:
            return Interpretation.model_validate_json(ok)
        except ValueError:
            raise ReaderKilled(E_FILE_READER_KILLED, "bad_result") from None

    def _result(
        self,
        target: Callable[..., None],
        params: dict[str, Any],
        hook: Any,
        limits: Limits,
    ) -> str:
        with self._exclusive():
            raw = self._run_child(target, params, hook, limits)
        try:
            message = json.loads(raw)
        except (ValueError, RecursionError):
            raise ReaderKilled(E_FILE_READER_KILLED, "bad_result") from None
        if not isinstance(message, dict):
            raise ReaderKilled(E_FILE_READER_KILLED, "bad_result")
        if "err" in message:
            _raise_child_error(message["err"])
        ok = message.get("ok")
        if not isinstance(ok, str):
            raise ReaderKilled(E_FILE_READER_KILLED, "bad_result")
        return ok

    def _run_child(
        self, target: Callable[..., None], params: dict[str, Any], hook: Any, limits: Limits
    ) -> bytes:
        return run_child(target, (params, hook), limits.wall_clock_seconds)


def run_child(target: Callable[..., None], args: tuple[Any, ...], seconds: float) -> bytes:
    """What ``target(connection, *args)`` answers from a process of its own, which is killed when
    it takes longer than ``seconds``."""
    ctx = multiprocessing.get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=target, args=(sender, *args), daemon=True)
    try:
        proc.start()
        sender.close()
        deadline = time.monotonic() + seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ReaderKilled(E_FILE_READER_KILLED, "timeout")
            if receiver.poll(min(0.1, remaining)):
                try:
                    return bytes(receiver.recv_bytes(MAX_RESULT_BYTES))
                except (EOFError, OSError):
                    proc.join(2)
                    raise ReaderKilled(E_FILE_READER_KILLED, f"exit:{proc.exitcode}") from None
    finally:
        if proc.is_alive():
            proc.kill()
        proc.join(5)
        receiver.close()
        with contextlib.suppress(OSError):
            sender.close()
        with contextlib.suppress(ValueError):
            proc.close()
