"""Access levels of Home Assistant users in Ingress mode (SPEC 9.1, THREAT_MODEL ING-E1, ING-E4).

The level belongs to the ``X-Remote-User-Id`` (stable), never to the name. It is read from the
database on every request. The initial administrators come from the add-on option ``admins``: a
name is bound to the first id that presents it; another id with the same name never gets
``admin`` and the conflict is audited. Names bind and grant only as Home Assistant compares
them (``ha_name_key``) and only when plain (``is_plain_name``): one that matches an administrator
or a grant only after removing invisible characters or folding Unicode forms is such a conflict
too, and stays «guest».
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth import notices
from app.auth.audit import audit
from app.auth.modes import (
    MAX_NAME_CHARS,
    AddonOptions,
    ha_name_key,
    is_name_char,
    is_plain_name,
)
from app.core.roles import require_admin
from app.core.textcheck import is_invisible
from app.core.types import Actor, Role
from app.db import models as m
from app.db.audit import AuditAction, acting_as
from app.db.models import AuditOutcome
from app.logging import log_event

_log = logging.getLogger("caudal.ha")
CONFIRM_WORDS: Final = frozenset({"confirmar", "confirm"})
SEEN_EVERY: Final = timedelta(seconds=60)
MAX_HA_USERS: Final = 500
MAX_HA_GRANTS: Final = 100
HA_ID_RE: Final = re.compile(r"[0-9a-f]{32}")


class HaRoleError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def typed_confirmation_ok(value: object) -> bool:
    """The written confirmation of Ingress mode (the word «confirmar» or «confirm»)."""
    return isinstance(value, str) and value.strip().casefold() in CONFIRM_WORDS


def sanitize_header_text(value: str | None) -> str | None:
    """Header text for display: control characters removed, at most 64 characters."""
    if value is None:
        return None
    clean = "".join(
        c for c in unicodedata.normalize("NFC", value) if unicodedata.category(c)[0] != "C"
    )
    clean = clean.strip()[:64]
    return clean or None


def _plain_key(raw: str | None) -> str | None:
    """The key that may bind or take a grant; None for a name that is not plain."""
    return ha_name_key(raw) if raw and is_plain_name(raw) else None


def _lookalike_form(name: str | None) -> str | None:
    """What a name looks like: invisible characters removed, Unicode forms folded and everything a
    plain name cannot hold dropped. Taken from the whole header, never from the shortened text that
    is shown (audit H4-1). None when nothing is left or it is longer than any username."""
    if name is None:
        return None
    seen = unicodedata.normalize("NFKC", "".join(c for c in name if not is_invisible(c)))
    # Filtered before casefold, so that the dot casefold adds to «İ» stays (audit H5-2).
    seen = "".join(c for c in seen if is_name_char(c))
    seen = unicodedata.normalize("NFC", seen.casefold()).strip()
    return seen if 0 < len(seen) <= MAX_NAME_CHARS else None


def _key_look(key: str | None) -> str | None:
    """`_lookalike_form` of a stored key (already casefolded): its «i» with a combining dot is
    what casefold made of «İ»."""
    return _lookalike_form(None if key is None else key.replace("i\u0307", "\u0130"))


def _escaped(char: str) -> str:
    return f"\\u{ord(char):04x}" if ord(char) <= 0xFFFF else f"\\U{ord(char):08x}"


def _hidden(char: str) -> bool:
    """A character that would make a name that is not plain read like another one."""
    return char == "\\" or not is_name_char(char) or unicodedata.normalize("NFKC", char) != char


def _shown_username(raw: str | None) -> str | None:
    """The username to store and show. One that is not plain keeps its difference visible
    (``ali\\u200bce``), so that an administrator does not take it for the name it imitates."""
    shown = sanitize_header_text(raw)
    if raw is None or shown is None:
        return shown
    if is_plain_name(raw):
        parts = [_escaped(c) if c == "\\" else c for c in shown]
    else:
        parts = [_escaped(c) if _hidden(c) else c for c in raw.strip()]
    text = ""
    for part in parts:  # never half an escape
        if len(text) + len(part) > MAX_NAME_CHARS:
            break
        text += part
    return text


@dataclass(frozen=True)
class HaIdentity:
    pk: int
    ha_user_id: str
    display_name: str | None
    role: Role
    no_admins: bool  # nobody is admin: everyone sees the notice on the guest home


@dataclass(frozen=True)
class HaUserView:
    id: int
    username: str | None
    display_name: str | None
    effective_role: Role
    assigned_role: Role
    source: str  # "option" | "assigned" | "default" | "blocked"
    bound_admin: bool
    name_conflict: bool
    first_seen_at: str
    last_seen_at: str


@dataclass(frozen=True)
class HaGrantView:
    id: int
    ha_user_id: str | None
    username: str | None
    role: Role
    created_at: str


def _fmt(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


class HaRoles:
    def __init__(
        self,
        factory: sessionmaker[Session],
        options: AddonOptions,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._factory = factory
        self._admins = frozenset(options.admins)  # may bind a first visitor
        self._refused = frozenset(key for _position, key in options.refused)
        self._admin_looks = frozenset(_key_look(a) for a in self._admins) - {None}
        self._clock = clock or (lambda: datetime.now(UTC))
        self._reported: set[int] = set()
        self._lock = threading.Lock()
        self._report_refused([position for position, _key in options.refused])

    def _report_refused(self, positions: list[int]) -> None:
        """Entries of the ``admins`` option that bind nobody: by their position, never the name."""
        if not positions:
            return
        system = Actor("system", None, Role.ADMIN)
        with acting_as(system), self._factory.begin() as session:
            audit(
                session,
                AuditAction.ROLE_ADMIN_NAME_REFUSED,
                system,
                outcome=AuditOutcome.DENIED,
                detail={"entries": positions},
            )
        for position in positions:
            log_event(_log, logging.WARNING, "ADMIN_NAME_REFUSED", entry=position)

    @property
    def _kept(self) -> frozenset[str]:
        """The names under which a binding counts: one made before an update keeps working, also
        under an entry that binds nobody now."""
        return self._admins | self._refused

    # ------------------------------------------------------------------ resolution

    def _no_admin_exists(self, session: Session) -> bool:
        if not self._kept:
            return True
        found = session.scalar(
            select(func.count())
            .select_from(m.HaUser)
            .where(
                or_(
                    m.HaUser.bound_admin_name.in_(sorted(self._kept)),
                    m.HaUser.assigned_role == Role.ADMIN,
                )
            )
        )
        return not found

    def resolve(
        self, ha_user_id: str, username: str | None, display_name: str | None
    ) -> HaIdentity:
        """The effective level of this Home Assistant user, from the database, on every request.

        The row is created as ``guest`` on the first access (SPEC 9.1).
        """
        name = _plain_key(username)  # from the header as sent (audit H2-2)
        looks = _lookalike_form(username)
        username = _shown_username(username)
        display_name = sanitize_header_text(display_name)
        now = self._clock()
        with self._factory() as session:  # the common case reads only: no write lock
            row = session.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == ha_user_id))
            if row is not None and not self._needs_write(
                row, username, display_name, name, looks, now
            ):
                return self._identity(session, row)
        report = False
        lookalike_of_grant = False
        with acting_as(Actor("system", None, Role.ADMIN)), self._factory.begin() as session:
            row = session.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == ha_user_id))
            if row is None:
                if (
                    session.scalar(select(func.count()).select_from(m.HaUser)) or 0
                ) >= MAX_HA_USERS:
                    raise HaRoleError("E_HA_USERS_LIMIT")
                grant = self._grant_for(session, ha_user_id, name)
                lookalike_of_grant = grant is None and self._imitates_grant(session, name, looks)
                row = m.HaUser(
                    ha_user_id=ha_user_id,
                    ha_username=username,
                    looks_like=looks,
                    plain=name is not None,
                    display_name=display_name,
                    assigned_role=Role.GUEST if grant is None else grant.role,
                    first_seen_at=_fmt(now),
                    last_seen_at=_fmt(now),
                )
                session.add(row)
                session.flush()
                if grant is not None:  # used once: the level now belongs to this id
                    session.delete(grant)
                    audit(
                        session,
                        AuditAction.ROLE_GRANT_USED,
                        Actor("system", None, Role.ADMIN),
                        object_type="ha_user",
                        object_id=row.id,
                        detail={"grant": grant.id, "to": grant.role.value},
                    )
            else:
                if row.ha_username != username:
                    row.ha_username = username
                if row.looks_like != looks:
                    row.looks_like = looks
                if row.plain != (name is not None):
                    row.plain = name is not None
                if row.display_name != display_name:
                    row.display_name = display_name
                if now - _parse(row.last_seen_at) >= SEEN_EVERY:
                    row.last_seen_at = _fmt(now)
            if name is not None and name in self._admins and row.bound_admin_name is None:
                taken = session.scalar(select(m.HaUser.id).where(m.HaUser.bound_admin_name == name))
                if taken is None:
                    row.bound_admin_name = name  # first id that presents the name
            session.flush()
            if lookalike_of_grant or self._conflict(row):
                with self._lock:
                    report = row.id not in self._reported
                    self._reported.add(row.id)
            identity = self._identity(session, row)
            if report:
                audit(
                    session,
                    AuditAction.ROLE_ADMIN_NAME_CONFLICT,
                    Actor("ha", str(row.id), Role.GUEST),
                    outcome=AuditOutcome.DENIED,
                    object_type="ha_user",
                    object_id=row.id,
                )
        if report:
            log_event(_log, logging.WARNING, "ADMIN_NAME_CONFLICT", ha_user_id=identity.pk)
        return identity

    @staticmethod
    def _grant_for(session: Session, ha_user_id: str, name: str | None) -> m.HaGrant | None:
        """The grant of a first access: by id first, else by the presented username."""
        found = session.scalar(select(m.HaGrant).where(m.HaGrant.ha_user_id == ha_user_id))
        if found is None and name:
            found = session.scalar(select(m.HaGrant).where(m.HaGrant.ha_username == name))
        return found

    @staticmethod
    def _imitates_grant(session: Session, name: str | None, looks: str | None) -> bool:
        """A name that is not plain looks like one with a grant."""
        if name is not None or looks is None:
            return False
        return any(
            _key_look(granted) == looks
            for granted in session.scalars(select(m.HaGrant.ha_username))
            if granted is not None
        )

    def _conflict(self, row: m.HaUser) -> bool:
        """The name of the last visit is, or imitates, an option admin that is not this id. Read
        from what was decided at that visit, never from the shown text (audit H4-1). The id bound
        to that name is not its own imitator, however it is written now (audit H5-2)."""
        if row.looks_like is None or row.looks_like not in self._admin_looks:
            return False
        return _key_look(row.bound_admin_name) != row.looks_like

    def _needs_write(
        self,
        row: m.HaUser,
        username: str | None,
        display_name: str | None,
        name: str | None,
        looks: str | None,
        now: datetime,
    ) -> bool:
        if row.ha_username != username or row.display_name != display_name:
            return True
        if row.looks_like != looks or row.plain != (name is not None):
            return True
        if now - _parse(row.last_seen_at) >= SEEN_EVERY:
            return True
        if name is not None and name in self._admins and row.bound_admin_name is None:
            return True
        if self._conflict(row):
            with self._lock:
                return row.id not in self._reported
        return False

    def _identity(self, session: Session, row: m.HaUser) -> HaIdentity:
        role, _source = self._effective(row)
        no_admins = self._no_admin_exists(session)
        if no_admins:
            role = Role.GUEST  # SPEC 9.1: with no effective admin everybody sees only the home
        return HaIdentity(row.id, row.ha_user_id, row.display_name, role, no_admins)

    # ------------------------------------------------------------------ administration

    def _effective(self, row: m.HaUser) -> tuple[Role, str]:
        if not self._kept:
            return Role.GUEST, "blocked"
        if row.bound_admin_name is not None and row.bound_admin_name in self._kept:
            return Role.ADMIN, "option"
        if row.assigned_role is Role.GUEST:
            return Role.GUEST, "default"
        return row.assigned_role, "assigned"

    def list_users(self, by: Actor) -> list[HaUserView]:
        require_admin(by)
        with self._factory() as session:
            rows = list(session.scalars(select(m.HaUser).order_by(m.HaUser.id)))
            out: list[HaUserView] = []
            for r in rows:
                role, source = self._effective(r)
                out.append(
                    HaUserView(
                        r.id,
                        r.ha_username,
                        r.display_name,
                        role,
                        r.assigned_role,
                        source,
                        r.bound_admin_name is not None,
                        self._conflict(r),
                        r.first_seen_at,
                        r.last_seen_at,
                    )
                )
            return out

    def assign(self, target_pk: int, role: Role, by: Actor, typed_confirmation: str) -> None:
        """Assign a level (SPEC 9.1): written confirmation, not to oneself, not to option admins,
        never leaving the installation without an admin. Audited as ``role.change``."""
        require_admin(by)
        if not typed_confirmation_ok(typed_confirmation):
            raise HaRoleError("E_CONFIRMATION_REQUIRED")
        if by.id == str(target_pk):
            raise HaRoleError("E_SELF_ROLE_CHANGE")
        with acting_as(by), self._factory.begin() as session:  # BEGIN IMMEDIATE: one at a time
            self._still_admin(session, by)
            row = session.get(m.HaUser, target_pk)
            if row is None:
                raise HaRoleError("E_HA_USER_NOT_FOUND")
            if row.bound_admin_name is not None and row.bound_admin_name in self._kept:
                raise HaRoleError("E_ADMIN_FIXED")  # remove it from the add-on option instead
            previous = row.assigned_role
            if previous is role:
                return
            row.assigned_role = role
            session.flush()
            if self._no_admin_exists(session):
                raise HaRoleError("E_LAST_ADMIN")
            audit(
                session,
                AuditAction.ROLE_CHANGE,
                by,
                object_type="ha_user",
                object_id=target_pk,
                detail={"from": previous.value, "to": role.value},
            )
            if role is Role.ADMIN:
                promoter = session.get(m.HaUser, int(by.id)) if by.id is not None else None
                notices.add_promotion(
                    session,
                    kind="ha",
                    target_id=target_pk,
                    target_label=row.display_name or row.ha_username,
                    by_id=int(by.id) if by.id is not None else 0,
                    by_label=None
                    if promoter is None
                    else promoter.display_name or promoter.ha_username,
                )

    def revoke(self, target_pk: int, by: Actor, typed_confirmation: str) -> None:
        """«Revoke access» (0.1.0.dev14): back to «guest», only the home page, from the next
        request on (the level is read on every request). Same guards as `assign`."""
        self.assign(target_pk, Role.GUEST, by, typed_confirmation)

    def _still_admin(self, session: Session, by: Actor) -> None:
        """The acting administrator is still one inside the write transaction: two
        administrators revoking each other at once cannot both succeed."""
        if by.kind != "ha":
            return
        me = session.get(m.HaUser, int(by.id)) if by.id and by.id.isdigit() else None
        if me is None or self._effective(me)[0] is not Role.ADMIN:
            raise HaRoleError("E_FORBIDDEN")

    # ------------------------------------------------------------------ grants in advance

    def list_grants(self, by: Actor) -> list[HaGrantView]:
        require_admin(by)
        with self._factory() as session:
            return [
                HaGrantView(g.id, g.ha_user_id, g.ha_username, g.role, g.created_at)
                for g in session.scalars(select(m.HaGrant).order_by(m.HaGrant.id))
            ]

    def grant(self, key: str, by: Actor, typed_confirmation: str) -> int:
        """Give «viewer» in advance to a Home Assistant user who has never opened Caudal, by its
        id (32 hexadecimal characters, stable) or its username. Never «admin»."""
        require_admin(by)
        if not typed_confirmation_ok(typed_confirmation):
            raise HaRoleError("E_CONFIRMATION_REQUIRED")
        text = key.strip()
        by_id = HA_ID_RE.fullmatch(text.lower()) is not None
        ha_id = text.lower() if by_id else None
        name = None if by_id else ha_name_key(text)
        if not by_id:
            if not sanitize_header_text(text) or len(ha_name_key(text)) > MAX_NAME_CHARS:
                raise HaRoleError("E_HA_GRANT_KEY")
            if not is_plain_name(text):
                raise HaRoleError("E_NAME_FORM")
        if name is not None and name in self._admins:
            raise HaRoleError("E_ADMIN_FIXED")  # it is an administrator by the add-on option
        with acting_as(by), self._factory.begin() as session:
            self._still_admin(session, by)
            for row in session.scalars(select(m.HaUser)):
                if row.ha_user_id == ha_id or (name is not None and self._seen_as(row, name)):
                    raise HaRoleError("E_HA_USER_SEEN")  # change its level in the list
            taken = session.scalar(
                select(m.HaGrant.id).where(
                    m.HaGrant.ha_user_id == ha_id if by_id else m.HaGrant.ha_username == name
                )
            )
            if taken is not None:
                raise HaRoleError("E_HA_GRANT_EXISTS")
            if (session.scalar(select(func.count()).select_from(m.HaGrant)) or 0) >= MAX_HA_GRANTS:
                raise HaRoleError("E_HA_GRANTS_LIMIT")
            grant = m.HaGrant(
                ha_user_id=ha_id,
                ha_username=name,
                role=Role.VIEWER,
                created_by=f"{by.kind}:{by.id or ''}",
            )
            session.add(grant)
            session.flush()
            return grant.id

    @staticmethod
    def _seen_as(row: m.HaUser, name: str) -> bool:
        """This user already entered with the username ``name``."""
        return row.plain and row.looks_like == _key_look(name)

    def delete_grant(self, grant_id: int, by: Actor) -> None:
        """Cancel a grant not used yet."""
        require_admin(by)
        with acting_as(by), self._factory.begin() as session:
            self._still_admin(session, by)
            row = session.get(m.HaGrant, grant_id)
            if row is None:
                raise HaRoleError("E_HA_GRANT_NOT_FOUND")
            session.delete(row)

    def pending_notices(self, by: Actor) -> list[dict[str, Any]]:
        """The promotion notices this administrator has not dismissed (ING-E4)."""
        require_admin(by)
        with self._factory() as session:
            return notices.pending_for(session, kind="ha", admin_id=int(by.id or 0))

    def dismiss_notice(self, by: Actor, notice_id: int) -> bool:
        require_admin(by)
        with self._factory.begin() as session:
            return notices.dismiss(
                session, kind="ha", admin_id=int(by.id or 0), notice_id=notice_id
            )
