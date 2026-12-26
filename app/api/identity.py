"""Who is making the request: a session cookie (standalone) or Ingress headers (add-on)."""

from __future__ import annotations

import json
from http.cookies import CookieError, SimpleCookie

from sqlalchemy.orm import Session, sessionmaker
from starlette.requests import Request

from app.api.access import Principal
from app.api.config import AppConfig
from app.api.security import COOKIE_NAME
from app.auth.ha import HaRoles
from app.auth.modes import Mode
from app.auth.sessions import SessionStore
from app.core.types import Actor
from app.db import models as m


def _cookie_token(request: Request) -> str | None:
    raw = request.headers.get("cookie")
    if not raw or len(raw) > 4096:
        return None
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(raw)
    except CookieError:
        return None
    morsel = jar.get(COOKIE_NAME)
    return morsel.value if morsel is not None else None


def default_locale(factory: sessionmaker[Session]) -> str:
    with factory() as session:
        row = session.get(m.Setting, "default_locale")
    value = None if row is None else json.loads(row.value)
    return value if value in {"es", "en"} else "es"


class IdentityResolver:
    """``resolve`` is synchronous (database): the dependency runs it in the thread pool."""

    def __init__(
        self,
        config: AppConfig,
        factory: sessionmaker[Session],
        sessions: SessionStore | None,
        ha_roles: HaRoles | None,
    ) -> None:
        self._config = config
        self._factory = factory
        self._sessions = sessions
        self._ha = ha_roles

    def resolve(self, request: Request) -> Principal | None:
        if self._config.mode is Mode.INGRESS:
            return self._resolve_ingress(request)
        return self._resolve_session(request)

    def _resolve_ingress(self, request: Request) -> Principal | None:
        state = request.state
        ha_user_id = getattr(state, "ha_user_id", None)
        if self._ha is None or ha_user_id is None:
            return None  # /healthz from loopback: no identity
        identity = self._ha.resolve(
            ha_user_id, getattr(state, "ha_username", None), getattr(state, "ha_display_name", None)
        )
        return Principal(
            actor=Actor("ha", str(identity.pk), identity.role),
            display_name=identity.display_name,
            locale=default_locale(self._factory),
            csrf_identity=identity.ha_user_id,
            no_admins=identity.no_admins,
            pk=identity.pk,
        )

    def _resolve_session(self, request: Request) -> Principal | None:
        token = _cookie_token(request)
        if token is None or self._sessions is None:
            return None
        loaded = self._sessions.get(token)
        if loaded is None:
            return None
        now = self._sessions.now()
        return Principal(
            actor=Actor("user", str(loaded.info.user_id), loaded.role),
            display_name=loaded.username,
            locale=loaded.locale,
            csrf_identity=loaded.info.public_id,
            session_public_id=loaded.info.public_id,
            reauth_ok=loaded.info.reauthenticated(now),
            must_change_password=loaded.must_change_password,
            pk=loaded.info.user_id,
        )

    def session_token(self, request: Request) -> str | None:
        return _cookie_token(request)
