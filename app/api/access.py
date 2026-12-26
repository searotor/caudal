"""Access levels of the routes (SPEC 9: P, G, V, A, A+R, A+C) and the request principal."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.types import Actor, Role


@dataclass(frozen=True)
class Access:
    """Minimum level of a route. ``role=None`` is public (P).

    ``reauth``: A+R. Standalone: re-authenticated in the last 5 minutes; Ingress: typed
    confirmation. ``confirm``: A+C, typed confirmation in both modes. Both only apply to unsafe
    methods (a ``GET`` form that leads to a sensitive ``POST`` is not re-authenticated).
    ``pending_password``: reachable while a password change is pending (first access).
    """

    role: Role | None
    reauth: bool = False
    confirm: bool = False
    pending_password: bool = False

    @property
    def label(self) -> str:
        base = {None: "P", Role.GUEST: "G", Role.VIEWER: "V", Role.ADMIN: "A"}[self.role]
        if self.reauth:
            base += "+R"
        if self.confirm:
            base += "+C"
        return base


P = Access(None)
G = Access(Role.GUEST)
V = Access(Role.VIEWER)
A = Access(Role.ADMIN)
AR = Access(Role.ADMIN, reauth=True)
AC = Access(Role.ADMIN, confirm=True)
ARC = Access(Role.ADMIN, reauth=True, confirm=True)
GR = Access(Role.GUEST, reauth=True, pending_password=True)
G_PENDING = Access(Role.GUEST, pending_password=True)


@dataclass(frozen=True)
class Principal:
    """Who is making the request, resolved from the database on every request."""

    actor: Actor
    display_name: str | None
    locale: str
    csrf_identity: str
    session_public_id: str | None = None  # standalone only
    reauth_ok: bool = False  # standalone: re-authenticated in the last 5 minutes
    must_change_password: bool = False
    no_admins: bool = False  # Ingress: nobody is admin (fixed notice on the guest home)
    pk: int = 0  # app_user.id or ha_user.id

    @property
    def role(self) -> Role:
        return self.actor.role
