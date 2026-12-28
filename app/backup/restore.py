"""Opening a copy, telling what is in it and getting it ready to take the place of this
installation (stage 5, 5.4). Nothing here touches the installation: ``place.py`` does, at start."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, Literal

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.modes import AddonOptions, Mode
from app.backup import format as fmt
from app.backup import place, provider_keys
from app.backup.create import Slot, need_space
from app.backup.database import session_on
from app.backup.examine import (
    Facts,
    HaUser,
    LocalUser,
    examine,
    ha_user,
    ha_users,
    local_users,
)
from app.backup.schema import known_revisions
from app.core.types import Actor, Role
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.datadir import DataPaths
from app.db.engine import head_revision
from app.imports.tmpfiles import TmpFiles
from app.imports.types import TmpFile

_INSTALL_ID: Final = re.compile(rb"[0-9a-f]{16}")
_VERSION: Final = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:(\.dev|rc)([0-9]+))?")
_STAGES: Final = {".dev": 0, "rc": 1, None: 2}
# What an initial password has to last: reviewing, confirming, the restart and signing in.
ENOUGH_TO_SIGN_IN: Final = timedelta(hours=1)

Origin = Literal["copy", "here", "you", "you_option"]


class NoAdministratorError(Exception):
    """With this copy nobody could administer Caudal."""


@dataclass(frozen=True)
class Administrator:
    name: str
    # A user of the copy, one of this installation, or who is restoring (``you_option``: who is also
    # an administrator in the options of the add-on).
    origin: Origin


@dataclass(frozen=True)
class Preview:
    version: str
    older: bool
    accounts: int
    movements: int
    first: date | None
    last: date | None
    users: int
    administrators: tuple[Administrator, ...]
    keeps_users: bool  # the copy has no users with a password: the ones of here stay
    unused_users: int  # with a password, which Home Assistant does not use
    replaces_categories: bool  # here there are some that the user created
    asks_sensors: bool  # it brings the identifier of its sensors, and here there are sensors


@dataclass(frozen=True)
class Target:
    """The installation that would be replaced, and who asks."""

    paths: DataPaths
    factory: sessionmaker[Session]
    mode: Mode
    version: str
    options: AddonOptions | None
    user_pk: int

    @property
    def admin_names(self) -> frozenset[str]:
        """The names under which a binding of the add-on option counts (``HaRoles._kept``)."""
        if self.options is None:
            return frozenset()
        return frozenset(self.options.admins) | {key for _position, key in self.options.refused}


@dataclass
class Opened:
    """The files of a copy that passed every check, in ``tmp``, and what is in them."""

    files: dict[place.Name, TmpFile] = field(default_factory=dict)
    preview: Preview | None = None

    def delete(self, tmp: TmpFiles) -> None:
        for file in self.files.values():
            path = tmp.path(file)
            for suffix in ("", "-wal", "-shm", "-journal"):  # of an upgrade that failed
                path.with_name(path.name + suffix).unlink(missing_ok=True)
        self.files.clear()


def _order(version: str) -> tuple[int, int, int, int, int]:
    found = _VERSION.fullmatch(version)
    if found is None:
        raise fmt.CopyError("version")
    major, minor, patch, stage, number = found.groups()
    return int(major), int(minor), int(patch), _STAGES[stage], int(number or 0)


def open_copy(file: TmpFile, tmp: TmpFiles, slot: Slot, *, password: str, target: Target) -> Opened:
    """Decrypt, check everything and bring the database up to date, all in ``tmp``."""
    opened = Opened()

    def check(index: fmt.Index) -> None:
        known = index.revision in known_revisions()
        if _order(index.version) > _order(target.version):
            raise fmt.NewerCopyError(index.version)
        if not known:
            raise fmt.CopyError("revision")
        # Bringing an older database up to date rewrites whole tables beside the old ones.
        times = 1 if index.revision == head_revision() else 3
        need_space(tmp.tmp_dir, times * index.files[-1].size)

    def write(name: str, chunks: Iterator[bytes]) -> None:
        entry: Any = name  # one of the names of the format, checked by the index
        opened.files[entry] = tmp.write(chunks, fmt.MAX_DATABASE_BYTES)

    try:
        with tmp.path(file).open("rb") as stream:
            header = fmt.Header.parse(stream.read(fmt.HEADER_BYTES))
            with slot():
                key = fmt.derive_key(password, header)
            index = fmt.unpack(fmt.unseal(key, header, stream), check, write)
        _check_small_files(opened, tmp)
        path = tmp.path(opened.files["caudal.db"])
        opened.preview = _preview(opened, examine(path, index.revision), target, index)
    except BaseException:
        opened.delete(tmp)
        raise
    return opened


def _check_small_files(opened: Opened, tmp: TmpFiles) -> None:
    if "install_id" in opened.files and not _INSTALL_ID.fullmatch(
        tmp.path(opened.files["install_id"]).read_bytes()
    ):
        raise fmt.CopyError("install_id")
    if "provider_keys.json" in opened.files and not provider_keys.usable(
        tmp.path(opened.files["provider_keys.json"]).read_bytes()
    ):
        raise fmt.CopyError("provider_keys")


def _preview(opened: Opened, facts: Facts, target: Target, index: fmt.Index) -> Preview:
    """What the user is told."""
    keeps = target.mode is Mode.STANDALONE and not facts.local_users
    with target.factory() as live:
        # the only thing typed by the user that the total deletion of the data leaves
        own = select(m.Category.id).where(m.Category.system_key.is_(None)).limit(1)
        own_categories = live.scalar(own) is not None
        if target.mode is Mode.INGRESS:
            users = len(facts.ha_users)
            administrators = _ha_administrators(facts.ha_users, live, target)
        elif keeps:
            users = 0
            administrators = _local_administrators(local_users(live), target, "here")
        else:
            users = len(facts.local_users)
            administrators = _local_administrators(facts.local_users, target, "copy")
    if not administrators:
        raise NoAdministratorError
    return Preview(
        version=index.version,
        older=index.version != target.version,
        accounts=facts.accounts,
        movements=facts.movements,
        first=facts.first,
        last=facts.last,
        users=users,
        administrators=tuple(administrators),
        keeps_users=keeps,
        unused_users=len(facts.local_users) if target.mode is Mode.INGRESS else 0,
        replaces_categories=own_categories,
        asks_sensors=target.mode is Mode.INGRESS and "install_id" in opened.files,
    )


# --------------------------------------------------------------------------- who administers


def _local_administrators(
    users: list[LocalUser], target: Target, origin: Origin
) -> list[Administrator]:
    """Those who will be able to sign in: not disabled and with an initial password, if it is
    still that one, that lasts long enough to be changed."""
    limit = (datetime.now(UTC) + ENOUGH_TO_SIGN_IN).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return [
        Administrator(
            user.name, "you" if origin == "here" and user.id == target.user_pk else origin
        )
        for user in users
        if user.role is Role.ADMIN
        and not user.disabled
        and (user.expires is None or user.expires > limit)
    ]


def _staying(live: Session, target: Target) -> list[m.HaUser]:
    """The administrators of this Home Assistant who go on being so: the ones of the add-on
    option who have already entered, and who is restoring. The copy may come from another Home
    Assistant, where the same name belonged to another id: without this, that old id would hold
    the name and nobody could administer Caudal."""
    rows = live.scalars(select(m.HaUser).order_by(m.HaUser.id))
    return [r for r in rows if r.bound_admin_name in target.admin_names or r.id == target.user_pk]


def _ha_administrators(users: list[HaUser], live: Session, target: Target) -> list[Administrator]:
    staying = _staying(live, target)
    ids = {r.ha_user_id for r in staying}
    names = {r.bound_admin_name for r in staying if r.bound_admin_name is not None}
    found = [
        Administrator(user.name, "copy")
        for user in users
        if user.ha_id not in ids
        and (
            user.assigned is Role.ADMIN
            or (user.bound in target.admin_names and user.bound not in names)
        )
    ]
    for r in staying:
        origin: Origin = "here"
        if r.id == target.user_pk:
            origin = "you_option" if r.bound_admin_name in target.admin_names else "you"
        found.append(Administrator(ha_user(r).name, origin))
    return found


def _columns(row: m.Base) -> dict[str, Any]:
    return {c.key: getattr(row, c.key) for c in inspect(type(row)).columns}


def _bring_ha_administrators(session: Session, live: Session, target: Target) -> None:
    for row in _staying(live, target):
        bound = row.bound_admin_name if row.bound_admin_name in target.admin_names else None
        if bound is not None:
            for holder in session.scalars(
                select(m.HaUser).where(
                    m.HaUser.bound_admin_name == bound, m.HaUser.ha_user_id != row.ha_user_id
                )
            ):
                holder.bound_admin_name = None
            session.flush()
        mine = session.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == row.ha_user_id))
        if mine is None:
            values = {k: v for k, v in _columns(row).items() if k != "id"}
            session.add(m.HaUser(**{**values, "bound_admin_name": bound}))
        elif bound is not None:
            mine.bound_admin_name = bound
        else:
            mine.assigned_role = Role.ADMIN
        session.flush()


# --------------------------------------------------------------------------- getting it ready


def leave_ready(
    opened: Opened, tmp: TmpFiles, target: Target, *, both_in_use: bool, by: Actor
) -> None:
    """The last changes to the copy, and to the waiting folder with it. ``both_in_use``: the
    installation it comes from goes on working, so the sensors of this one keep their own names.

    Who can administer is looked at again: an initial password may have expired since the copy
    was opened."""
    keep: list[place.Name] = []
    if both_in_use or "install_id" not in opened.files:
        file = opened.files.pop("install_id", None)
        if file is not None:
            tmp.delete(file)
        keep.append("install_id")
    path = tmp.path(opened.files["caudal.db"])
    actor, detail = by, None
    with session_on(path) as session, target.factory() as live:
        if target.mode is Mode.INGRESS:
            _bring_ha_administrators(session, live, target)
            administrators = _ha_administrators(ha_users(session), live, target)
            actor = _in_the_copy(session, live, by, target)
        else:
            users = local_users(session)
            if users:  # nobody in the copy is who restores it: say whose number it is
                detail = {"actor_of": "previous_installation"}
            else:
                for user in live.scalars(select(m.AppUser)):
                    session.add(m.AppUser(**_columns(user)))
                session.flush()
                users = local_users(session)
                keep.append("pepper.key")  # their passwords only work with it
                tmp.delete(opened.files.pop("pepper.key"))
            administrators = _local_administrators(users, target, "copy")
        if not administrators:
            raise NoAdministratorError
        hosts = live.get(m.Setting, "allowed_hosts")
        if hosts is not None:  # the names this machine is reached by, not the other one
            session.add(m.Setting(key=hosts.key, value=hosts.value))
        session.flush()
        write_audit(session.connection(), AuditAction.BACKUP_RESTORE, detail=detail, actor=actor)
    place.leave(target.paths.root, {n: tmp.path(f) for n, f in opened.files.items()}, keep)
    opened.files.clear()


def _in_the_copy(session: Session, live: Session, by: Actor, target: Target) -> Actor:
    """Who restores has just been brought to the copy, where the row has another number."""
    ha_id = live.scalar(select(m.HaUser.ha_user_id).where(m.HaUser.id == target.user_pk))
    pk = session.scalar(select(m.HaUser.id).where(m.HaUser.ha_user_id == ha_id))
    return replace(by, id=str(pk))
