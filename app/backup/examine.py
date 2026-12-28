"""Everything that is read from the database of a received copy, in a process of its own.

A small copy can hold a database that takes gigabytes to open: a long schema is parsed by SQLite
before anyone can count it. So the checks, bringing it up to date and leaving things out happen in
a child with little memory and time (the mechanism of the file readers), which answers with a few
facts. What the application opens later has passed all that: our schema and short values.
"""

from __future__ import annotations

import contextlib
import json
import re
from datetime import date
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Final

from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.backup.database import inspect, leave_out, limit_heap, session_on
from app.backup.format import CopyError
from app.core.types import Role
from app.db import models as m
from app.db.engine import DatabaseStartupError, create_db_engine, head_revision, upgrade_to_head
from app.imports.sandbox import apply_rlimits, run_child, scrub_environ
from app.imports.types import Limits, ReaderKilled

MAX_USERS: Final = 1000
# With the 1536 MB of the compose example there is room for the application and this.
LIMITS: Final = Limits(
    rlimit_as_bytes=768 * 2**20, rlimit_cpu_seconds=1800, wall_clock_seconds=1800
)
# A stored password hash says how much memory it takes to check: never more than this.
_MAX_HASH_MEMORY_KIB: Final = 128 * 1024
_MAX_HASH_TIME: Final = 10
_MAX_HASH_LANES: Final = 8
_REASON: Final = re.compile(r"[a-z_]{1,40}")


class _Facts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class LocalUser(_Facts):
    """A user with a password."""

    id: int
    name: str
    role: Role
    disabled: bool
    expires: str | None  # of an initial password that has not been changed


class HaUser(_Facts):
    ha_id: str
    name: str
    assigned: Role
    bound: str | None  # the name of the add-on option it holds


class Facts(_Facts):
    accounts: int
    movements: int
    first: date | None
    last: date | None
    local_users: list[LocalUser] = Field(max_length=MAX_USERS)
    ha_users: list[HaUser] = Field(max_length=MAX_USERS)


# --------------------------------------------------------------------------- the facts


def local_users(session: Session) -> list[LocalUser]:
    """The users with a password. A stored hash also says what it costs to check it, so one that
    asks for too much would exhaust the memory at a sign-in: the copy is refused."""
    users = list(session.scalars(select(m.AppUser).order_by(m.AppUser.id).limit(MAX_USERS + 1)))
    if len(users) > MAX_USERS:
        raise CopyError("users")
    for user in users:
        try:
            cost = extract_parameters(user.password_hash)
        except InvalidHashError:
            raise CopyError("password_hash") from None
        if (
            cost.type is not Type.ID
            or cost.memory_cost > _MAX_HASH_MEMORY_KIB
            or cost.time_cost > _MAX_HASH_TIME
            or cost.parallelism > _MAX_HASH_LANES
        ):
            raise CopyError("password_hash")
    return [
        LocalUser(
            id=u.id,
            name=u.username,
            role=u.role,
            disabled=u.disabled,
            expires=u.initial_password_expires_at,
        )
        for u in users
    ]


def ha_user(row: m.HaUser) -> HaUser:
    return HaUser(
        ha_id=row.ha_user_id,
        name=row.display_name or row.ha_username or row.ha_user_id,
        assigned=row.assigned_role,
        bound=row.bound_admin_name,
    )


def ha_users(session: Session) -> list[HaUser]:
    rows = list(session.scalars(select(m.HaUser).order_by(m.HaUser.id).limit(MAX_USERS + 1)))
    if len(rows) > MAX_USERS:
        raise CopyError("users")
    return [ha_user(row) for row in rows]


def look(path: Path, revision: str) -> Facts:
    """Check the database, bring it up to date, remove what is never taken from a copy and tell
    what is left (in the child)."""
    inspect(path, revision)
    if revision != head_revision():
        engine = create_db_engine(path)
        try:
            upgrade_to_head(engine)
        except DatabaseStartupError:
            raise CopyError("migration") from None
        finally:
            engine.dispose()
    try:
        with session_on(path) as session:
            leave_out(session)
            movements, first, last = session.execute(
                select(
                    func.count(), func.min(m.Movement.trade_date), func.max(m.Movement.trade_date)
                ).select_from(m.Movement)
            ).one()
            facts = Facts(
                accounts=session.scalar(select(func.count()).select_from(m.Account)) or 0,
                movements=movements,
                first=first,
                last=last,
                local_users=local_users(session),
                ha_users=ha_users(session),
            )
    except (SQLAlchemyError, ValueError, LookupError, ArithmeticError, TypeError):
        # Rows with values that no version of Caudal writes: they do not load.
        raise CopyError("database_values") from None
    inspect(path, head_revision())
    return facts


# --------------------------------------------------------------------------- the child


def _child(conn: Connection, path: str, revision: str) -> None:
    answer: dict[str, Any]
    try:
        scrub_environ()
        apply_rlimits(LIMITS)
        limit_heap()
        answer = {"ok": look(Path(path), revision).model_dump_json()}
    except CopyError as exc:
        answer = {"refused": exc.reason}
    except MemoryError:
        answer = {"refused": "check_memory"}
    except BaseException as exc:  # noqa: BLE001 - the parent has to know that it ended
        answer = {"failed": type(exc).__name__}
    try:
        conn.send_bytes(json.dumps(answer).encode())
    finally:
        conn.close()


def examine(path: Path, revision: str) -> Facts:
    """``look`` in a limited process. Whatever goes wrong there refuses the copy."""
    try:
        raw = run_child(_child, (str(path), revision), LIMITS.wall_clock_seconds)
    except ReaderKilled as exc:
        raise CopyError("check_time" if exc.detail == "timeout" else "check_killed") from None
    refused: object = "check_failed"
    with contextlib.suppress(ValueError, AttributeError, KeyError, ValidationError):
        answer = json.loads(raw)
        if "ok" in answer:
            return Facts.model_validate_json(answer["ok"])
        refused = answer["refused"]
    if not (isinstance(refused, str) and _REASON.fullmatch(refused)):
        refused = "check_failed"
    raise CopyError(refused)
