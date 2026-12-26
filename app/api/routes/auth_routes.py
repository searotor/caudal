"""Authentication, sessions and user administration (SPEC 9, 9.1)."""

from __future__ import annotations

from typing import Any

from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Match

from app.api.access import AC, AR, G_PENDING, GR, A, G, P
from app.api.body import Model, parse, read_body
from app.api.errors import ApiError
from app.api.render import json_response, render, wants_json
from app.api.routes.common import actor_of, me, ok, path_id, run, see_other, sv
from app.api.routing import route
from app.api.security import (
    CLEAR_SITE_DATA,
    COOKIE_NAME,
    expired_session_cookie,
    session_cookie,
)
from app.api.serialize import to_jsonable
from app.auth.ha import HaRoleError
from app.auth.modes import Mode
from app.auth.passwords import PasswordPolicyError
from app.auth.sessions import ua_family
from app.auth.users import AuthError
from app.core.types import Role
from app.db.models import Locale

SA = Mode.STANDALONE
HA = Mode.INGRESS


def safe_next(request: Request, value: str | None) -> str:
    """``next`` only admits internal GET routes known to the application (WEB-T5)."""
    if not value or len(value) > 200 or not value.startswith("/") or value.startswith("//"):
        return "/"
    if any(c in value for c in "\\\r\n\t") or "://" in value:
        return "/"
    path = value.split("?", 1)[0].split("#", 1)[0]
    scope = {"type": "http", "method": "GET", "path": path, "root_path": ""}
    for known in request.app.router.routes:
        if known.matches(scope)[0] is Match.FULL:
            return value
    return "/"


def _form_page(
    request: Request, action: str, fields: list[dict[str, str]], **extra: Any
) -> Response:
    context: dict[str, Any] = {"action": action, "fields": fields, "error": None, "next": None}
    template = {
        "/setup": "auth/setup.html",
        "/login": "auth/login.html",
        "/reauth": "auth/reauth.html",
        "/me/password": "auth/password.html",
    }.get(action, "form_page.html")
    return render(request, template, {**context, **extra})


def _client_ip(request: Request) -> str:
    return str(request.state.client_ip)


def _auth_error(exc: AuthError | PasswordPolicyError | HaRoleError) -> ApiError:
    code = exc.code
    retry = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry)} if isinstance(retry, int) else {}
    extra = {"retry_after": retry} if isinstance(retry, int) else {}
    status = {
        "E_LOGIN": 401,
        "E_LOGIN_THROTTLED": 429,
        "E_LOGIN_BUSY": 503,
        "E_SETUP_TOKEN": 403,  # nosec B105
        "E_PASSWORD_CURRENT": 403,  # nosec B105
        "E_USER_NOT_FOUND": 404,
        "E_HA_USER_NOT_FOUND": 404,
        "E_USER_EXISTS": 409,
        "E_SELF_ROLE_CHANGE": 409,
        "E_LAST_ADMIN": 409,
        "E_ADMIN_FIXED": 409,
        "E_HA_USER_SEEN": 409,
        "E_HA_GRANT_EXISTS": 409,
        "E_HA_GRANTS_LIMIT": 409,
        "E_HA_GRANT_NOT_FOUND": 404,
        "E_FORBIDDEN": 403,
        "E_SETUP_CLOSED": 404,
        "E_CONFIRMATION_REQUIRED": 403,
    }.get(code, 400)
    return ApiError(status, code, headers=headers, extra=extra)


# ----------------------------------------------------------------------------- setup


def _setup_open(request: Request) -> None:
    setup = sv(request).setup
    if setup is None or setup.has_users():
        raise ApiError(404, "E_NOT_FOUND")  # the route only exists while there are no users


@route("GET", "/setup", P, only=SA)
async def setup_form(request: Request) -> Response:
    await run(_setup_open, request)
    fields = [
        {"name": "token", "label": "Setup token", "type": "password", "autocomplete": "off"},
        {"name": "username", "label": "Username", "type": "text", "autocomplete": "username"},
        {
            "name": "password",
            "label": "Password",
            "type": "password",
            "autocomplete": "new-password",
        },
    ]
    return _form_page(request, "/setup", fields)


class SetupBody(Model):
    token: str = Field(min_length=1, max_length=128)
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=1024)
    locale: Locale = Locale.ES


@route("POST", "/setup", P, only=SA)
async def setup_submit(request: Request) -> Response:
    body = parse(SetupBody, await read_body(request))
    services = sv(request)
    await run(_setup_open, request)
    users = services.users
    assert users is not None  # noqa: S101  # nosec B101
    assert services.sessions is not None  # noqa: S101  # nosec B101
    try:
        user_id = await run(
            users.create_first_admin, body.token, body.username, body.password, body.locale.value
        )
    except (AuthError, PasswordPolicyError) as exc:
        raise _auth_error(exc) from None
    token, _info = await run(
        services.sessions.create, user_id, ua_family(request.headers.get("user-agent"))
    )
    response = see_other("/") if not wants_json(request) else json_response({"ok": True})
    response.headers.append("set-cookie", session_cookie(token))
    return response


# ----------------------------------------------------------------------------- login


@route("GET", "/login", P, only=SA)
async def login_form(request: Request) -> Response:
    next_path = safe_next(request, request.query_params.get("next"))
    fields = [
        {"name": "username", "label": "Username", "type": "text", "autocomplete": "username"},
        {
            "name": "password",
            "label": "Password",
            "type": "password",
            "autocomplete": "current-password",
        },
    ]
    return _form_page(request, "/login", fields, next=next_path)


class LoginBody(Model):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=1024)
    next: str | None = Field(default=None, max_length=200)


@route("POST", "/login", P, only=SA, writes=False)
async def login_submit(request: Request) -> Response:
    body = parse(LoginBody, await read_body(request))
    services = sv(request)
    users, sessions = services.users, services.sessions
    assert users is not None  # noqa: S101  # nosec B101
    assert sessions is not None  # noqa: S101  # nosec B101
    try:
        result = await run(users.authenticate, body.username, body.password, _client_ip(request))
    except AuthError as exc:
        raise _auth_error(exc) from None
    previous = services.identity.session_token(request)
    if previous is not None:
        await run(sessions.logout, previous)  # a presented session is never reused (fixation)
    token, info = await run(
        sessions.create, result.user_id, ua_family(request.headers.get("user-agent"))
    )
    services.login_notices.put(info.public_id, result.previous_failed_logins)
    destination = "/me/password" if result.must_change_password else safe_next(request, body.next)
    if wants_json(request):
        response: Response = json_response(
            {
                "ok": True,
                "must_change_password": result.must_change_password,
                "previous_failed_logins": result.previous_failed_logins,
            }
        )
    else:
        response = see_other(destination)
    response.headers.append("set-cookie", session_cookie(token))
    return response


@route("POST", "/logout", G_PENDING, only=SA, writes=False)
async def logout(request: Request) -> Response:
    services = sv(request)
    assert services.sessions is not None  # noqa: S101  # nosec B101
    token = services.identity.session_token(request)
    if token is not None:
        await run(services.sessions.logout, token)
    response = json_response({"ok": True}) if wants_json(request) else see_other("/login")
    response.headers.append("set-cookie", expired_session_cookie())
    response.headers["clear-site-data"] = CLEAR_SITE_DATA
    return response


# ----------------------------------------------------------------------------- reauth


@route("GET", "/reauth", G_PENDING, only=SA)
async def reauth_form(request: Request) -> Response:
    fields = [
        {
            "name": "password",
            "label": "Password",
            "type": "password",
            "autocomplete": "current-password",
        }
    ]
    return _form_page(
        request, "/reauth", fields, next=safe_next(request, request.query_params.get("next"))
    )


class ReauthBody(Model):
    password: str = Field(min_length=1, max_length=1024)
    next: str | None = Field(default=None, max_length=200)


@route("POST", "/reauth", G_PENDING, only=SA, writes=False)
async def reauth_submit(request: Request) -> Response:
    body = parse(ReauthBody, await read_body(request))
    services = sv(request)
    principal = me(request)
    assert services.users is not None  # noqa: S101  # nosec B101
    assert services.sessions is not None  # noqa: S101  # nosec B101
    try:
        await run(services.users.reauthenticate, principal.pk, body.password, _client_ip(request))
    except AuthError as exc:
        raise _auth_error(exc) from None
    old = services.identity.session_token(request)
    new = None if old is None else await run(services.sessions.mark_reauth_and_rotate, old)
    if new is None:
        raise ApiError(401, "E_AUTH_REQUIRED")
    response = (
        json_response({"ok": True})
        if wants_json(request)
        else see_other(safe_next(request, body.next))
    )
    response.headers.append("set-cookie", session_cookie(new))
    return response


# ----------------------------------------------------------------------------- me


@route("GET", "/me/password", GR, only=SA)
async def password_form(request: Request) -> Response:
    fields = [
        {
            "name": "current",
            "label": "Current password",
            "type": "password",
            "autocomplete": "current-password",
        },
        {
            "name": "new",
            "label": "New password",
            "type": "password",
            "autocomplete": "new-password",
        },
    ]
    return _form_page(request, "/me/password", fields)


class PasswordBody(Model):
    current: str = Field(min_length=1, max_length=1024)
    new: str = Field(min_length=1, max_length=1024)


@route("POST", "/me/password", GR, only=SA, writes=False)
async def password_submit(request: Request) -> Response:
    body = parse(PasswordBody, await read_body(request))
    services = sv(request)
    principal = me(request)
    assert services.users is not None  # noqa: S101  # nosec B101
    try:
        await run(
            services.users.change_password,
            principal.pk,
            body.current,
            body.new,
            principal.session_public_id,
        )
    except (AuthError, PasswordPolicyError) as exc:
        raise _auth_error(exc) from None
    return json_response({"ok": True}) if wants_json(request) else see_other("/")


@route("GET", "/me/sessions", G, only=SA)
async def my_sessions(request: Request) -> Response:
    services = sv(request)
    principal = me(request)
    assert services.sessions is not None  # noqa: S101  # nosec B101
    infos = await run(services.sessions.list_for_user, principal.pk)
    data = {
        "sessions": [
            {
                "public_id": i.public_id,
                "created_at": i.created_at,
                "last_seen_at": i.last_seen_at,
                "browser": i.user_agent_family,
                "current": i.public_id == principal.session_public_id,
            }
            for i in infos
        ]
    }
    from app.api.render import respond

    return respond(request, data, page="auth/sessions.html")


@route("POST", "/me/sessions/{public_id}/revoke", G, only=SA, writes=False)
async def revoke_my_session(request: Request) -> Response:
    services = sv(request)
    principal = me(request)
    assert services.sessions is not None  # noqa: S101  # nosec B101
    done = await run(
        services.sessions.revoke,
        str(request.path_params["public_id"]),
        principal.actor,
        own_user_id=principal.pk,
    )
    if not done:
        raise ApiError(404, "E_NOT_FOUND")
    return ok()


# ----------------------------------------------------------------------------- users (SA)


def _users(request: Request) -> Any:
    users = sv(request).users
    assert users is not None  # noqa: S101  # nosec B101
    return users


@route("GET", "/users", A, only=SA)
async def users_list(request: Request) -> Response:
    from app.api.render import respond

    users = _users(request)
    rows = await run(users.list_users, actor_of(request))
    return respond(request, {"users": rows}, page="users/list.html")


@route("GET", "/users/{id:int}", A, only=SA)
async def user_detail(request: Request) -> Response:
    from app.api.render import respond

    services = sv(request)
    users = _users(request)
    uid = path_id(request)
    try:
        view = await run(users.get_user, actor_of(request), uid)
    except AuthError as exc:
        raise _auth_error(exc) from None
    assert services.sessions is not None  # noqa: S101  # nosec B101
    infos = await run(services.sessions.list_for_user, uid)
    return respond(
        request,
        {
            "user": view,
            "sessions": [
                {
                    "public_id": i.public_id,
                    "created_at": i.created_at,
                    "last_seen_at": i.last_seen_at,
                    "browser": i.user_agent_family,
                }
                for i in infos
            ],
        },
        page="users/detail.html",
    )


class CreateUserBody(Model):
    username: str = Field(min_length=1, max_length=80)
    role: Role = Role.GUEST
    locale: Locale = Locale.ES


@route("POST", "/users", AR, only=SA, writes=False)
async def user_create(request: Request) -> Response:
    body = parse(CreateUserBody, await read_body(request))
    users = _users(request)
    try:
        uid, initial = await run(
            users.create_user, actor_of(request), body.username, body.role, body.locale.value
        )
    except (AuthError, PasswordPolicyError) as exc:
        raise _auth_error(exc) from None
    return json_response({"ok": True, "id": uid, "initial_password": initial}, status=201)


class RoleBody(Model):
    role: Role


@route("POST", "/users/{id:int}", AR, only=SA, writes=False)
async def user_role(request: Request) -> Response:
    body = parse(RoleBody, await read_body(request))
    users = _users(request)
    try:
        await run(users.set_role, actor_of(request), path_id(request), body.role)
    except AuthError as exc:
        raise _auth_error(exc) from None
    return ok()


class DisableBody(Model):
    disabled: bool = True


@route("POST", "/users/{id:int}/disable", AR, only=SA, writes=False)
async def user_disable(request: Request) -> Response:
    body = parse(DisableBody, await read_body(request))
    users = _users(request)
    try:
        await run(users.set_disabled, actor_of(request), path_id(request), body.disabled)
    except AuthError as exc:
        raise _auth_error(exc) from None
    return ok()


@route("POST", "/users/{id:int}/reset", AR, only=SA, writes=False)
async def user_reset(request: Request) -> Response:
    await read_body(request)
    users = _users(request)
    try:
        initial = await run(users.reset_password, actor_of(request), path_id(request))
    except AuthError as exc:
        raise _auth_error(exc) from None
    return json_response({"ok": True, "initial_password": initial})


@route("POST", "/users/{id:int}/sessions/revoke", AR, only=SA, writes=False)
async def user_sessions_revoke(request: Request) -> Response:
    await read_body(request)
    services = sv(request)
    users = _users(request)
    uid = path_id(request)
    try:
        await run(users.get_user, actor_of(request), uid)  # 404 if it does not exist
    except AuthError as exc:
        raise _auth_error(exc) from None
    assert services.sessions is not None  # noqa: S101  # nosec B101
    count = await run(services.sessions.revoke_all_except, uid, None)
    return ok(revoked=count)


# ----------------------------------------------------------------------------- HA users


@route("GET", "/ha-users", A, only=HA)
async def ha_users(request: Request) -> Response:
    from app.api.render import respond

    services = sv(request)
    assert services.ha_roles is not None  # noqa: S101  # nosec B101
    rows = await run(services.ha_roles.list_users, actor_of(request))
    grants = await run(services.ha_roles.list_grants, actor_of(request))
    return respond(
        request,
        {
            "users": rows,
            "grants": grants,
            "self_id": actor_of(request).id,
            "notice": "never_opened_users_do_not_appear",
            "no_admins": me(request).no_admins,
        },
        page="users/ha_users.html",
    )


@route("POST", "/ha-users/{id:int}/role", AC, only=HA, writes=False)
async def ha_user_role(request: Request) -> Response:
    raw = await read_body(request)
    body = parse(RoleBody, raw)
    services = sv(request)
    assert services.ha_roles is not None  # noqa: S101  # nosec B101
    try:
        await run(
            services.ha_roles.assign,
            path_id(request),
            body.role,
            actor_of(request),
            raw.confirmation or "",
        )
    except HaRoleError as exc:
        raise _auth_error(exc) from None
    return ok()


class GrantBody(Model):
    user: str = Field(min_length=1, max_length=64)  # Home Assistant id or username


class EmptyRoleBody(Model):
    pass


@route("POST", "/ha-users/grants", AC, only=HA, writes=False)
async def ha_grant_create(request: Request) -> Response:
    raw = await read_body(request)
    body = parse(GrantBody, raw)
    services = sv(request)
    assert services.ha_roles is not None  # noqa: S101  # nosec B101
    try:
        new = await run(
            services.ha_roles.grant, body.user, actor_of(request), raw.confirmation or ""
        )
    except HaRoleError as exc:
        raise _auth_error(exc) from None
    return ok(id=new)


@route("POST", "/ha-users/grants/{id:int}/delete", A, only=HA, writes=False)
async def ha_grant_delete(request: Request) -> Response:
    parse(EmptyRoleBody, await read_body(request))
    services = sv(request)
    assert services.ha_roles is not None  # noqa: S101  # nosec B101
    try:
        await run(services.ha_roles.delete_grant, path_id(request), actor_of(request))
    except HaRoleError as exc:
        raise _auth_error(exc) from None
    return ok()


@route("POST", "/ha-users/{id:int}/revoke", AC, only=HA, writes=False)
async def ha_user_revoke(request: Request) -> Response:
    raw = await read_body(request)
    parse(EmptyRoleBody, raw)
    services = sv(request)
    assert services.ha_roles is not None  # noqa: S101  # nosec B101
    try:
        await run(
            services.ha_roles.revoke, path_id(request), actor_of(request), raw.confirmation or ""
        )
    except HaRoleError as exc:
        raise _auth_error(exc) from None
    return ok()


_ = (COOKIE_NAME, to_jsonable)
