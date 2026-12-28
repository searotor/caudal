"""Rendering helpers for the web layer (the contract is in docs/WEB_FOUNDATION.md).

``respond`` is what a route returns: JSON for ``.json`` routes and for ``Accept: application/json``,
an HTMX fragment when ``HX-Request`` is present and a fragment template is given, the full page
otherwise. Jinja2 runs with autoescape on for every template and no function that evaluates code.
"""

from __future__ import annotations

import gettext
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from babel.dates import format_date
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup, escape
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from app.api.access import Principal
from app.api.config import SOURCE_URL, VERSION
from app.api.deps import principal_of, services
from app.api.serialize import to_jsonable
from app.auth.csrf import ANONYMOUS
from app.core.textcheck import BIDI_CONTROLS, is_invisible

API_TEMPLATES: Final = Path(__file__).resolve().parent / "templates"
WEB_TEMPLATES: Final = Path(__file__).resolve().parents[1] / "web" / "templates"
Translator = Callable[[str], gettext.NullTranslations]


# Joiners and variation selectors are part of ordinary words and emoji: isolated, not marked.
_UNMARKED: Final = frozenset("\u200c\u200d") | frozenset(chr(c) for c in range(0xFE00, 0xFE10))


def free_text(value: object) -> Markup:
    """A text of a movement as typed or imported: isolated (``<bdi>``), and each direction or
    invisible character written as its code, the mark of the import grid (audit H3-3)."""
    parts: list[Markup] = []
    for char in str(value):
        if char not in _UNMARKED and (char in BIDI_CONTROLS or is_invisible(char)):
            parts.append(Markup('<span class="bidi-char">U+{}</span>').format(f"{ord(char):04X}"))
        else:
            parts.append(escape(char))
    return Markup("<bdi>{}</bdi>").format(Markup("").join(parts))


def option_text(value: object) -> str:
    """The same for the options of a list, which admit no markup."""
    return "".join(
        f"[U+{ord(c):04X}]" if c not in _UNMARKED and (c in BIDI_CONTROLS or is_invisible(c)) else c
        for c in str(value)
    )


def short_names(holders: list[Mapping[str, Any]]) -> dict[int, str]:
    """Holder id -> first name, for narrow lists (the holders are known to the reader).

    Two holders of the household with the same first name get the initial of the surname; if
    that does not tell them apart either, the full name stays. Archived holders do not make an
    active one longer."""
    words = {h["id"]: str(h["name"]).split() or [str(h["name"])] for h in holders}
    active = [h["id"] for h in holders if not h.get("archived")]

    def short(holder_id: int, parts: list[str]) -> str:
        others = [words[i] for i in active if i != holder_id]
        same = [o for o in others if o[0].casefold() == parts[0].casefold()]
        if not same:
            return parts[0]
        if len(parts) > 1:
            initial = parts[1][0].casefold()
            if not any(len(o) > 1 and o[1][0].casefold() == initial for o in same):
                return f"{parts[0]} {parts[1][0]}."
        return " ".join(parts)

    return {holder_id: short(holder_id, parts) for holder_id, parts in words.items()}


def month_label(value: object, locale: str, long: bool = False) -> str:
    """A month for people ("nov 2026", "noviembre de 2026") from "2026-11" or any ISO date."""
    text = str(value)
    try:
        day = date(int(text[:4]), int(text[5:7]), 1)
    except ValueError:
        return text
    pattern = "MMM y" if not long else ("MMMM 'de' y" if locale == "es" else "MMMM y")
    return format_date(day, format=pattern, locale=locale)


def make_environment() -> Environment:
    """Jinja environment: ``app/web/templates`` (frontend) first, then ``app/api/templates``."""
    loaders: list[FileSystemLoader] = []
    if WEB_TEMPLATES.is_dir():
        loaders.append(FileSystemLoader(str(WEB_TEMPLATES)))
    loaders.append(FileSystemLoader(str(API_TEMPLATES)))
    env = Environment(
        loader=ChoiceLoader(list(loaders)),
        autoescape=select_autoescape(default=True, default_for_string=True),
        undefined=StrictUndefined,
        extensions=["jinja2.ext.i18n"],
        enable_async=False,
    )
    env.install_null_translations(newstyle=True)  # type: ignore[attr-defined]
    # Our own scripts and styles carry the version in their URL: after an update the browser
    # cannot keep using the cached files of the previous one (they are cached for an hour).
    env.globals["asset_v"] = VERSION
    env.globals["month_label"] = month_label
    env.filters["typed"] = typed
    env.filters["free_text"] = free_text
    env.filters["option_text"] = option_text
    env.filters["short_names"] = short_names
    return env


def typed(value: object) -> str:
    """A stored number as the user would type it in its field: 50.0000 is 50. The columns keep
    four decimals, and a field that takes two refuses what it was given back."""
    if value is None or value == "":
        return ""
    text = format(Decimal(str(value)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def wants_json(request: Request) -> bool:
    return request.url.path.endswith(".json") or "application/json" in request.headers.get(
        "accept", ""
    )


def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


def template_context(request: Request, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The variables every template receives (nonce, CSRF token, locale, user, base path...)."""
    sv = services(request)
    principal: Principal | None = getattr(request.state, "principal", None)
    locale = principal.locale if principal is not None else sv.default_locale
    translations = sv.translations(locale)
    identity = principal.csrf_identity if principal is not None else ANONYMOUS
    base_path = getattr(request.state, "ingress_path", "")
    ctx: dict[str, Any] = {
        "request": request,
        "nonce": request.state.nonce,
        "csrf_token": sv.csrf.issue(identity),
        "locale": locale,
        "version": sv.config.version,
        "source_url": SOURCE_URL,
        "accept_new_keys": sv.config.accept_new_keys,
        "mode": sv.config.mode.value,
        "base_path": base_path,
        "user": None
        if principal is None
        else {"display_name": principal.display_name, "role": principal.role.value},
        "is_admin": principal is not None and principal.role.value == "admin",
        "is_viewer": principal is not None and principal.role.value in {"admin", "viewer"},
        "gettext": translations.gettext,
        "ngettext": translations.ngettext,
        "_": translations.gettext,
    }
    if extra:
        ctx.update(extra)
    return ctx


def render(
    request: Request,
    template: str,
    context: Mapping[str, Any] | None = None,
    *,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
) -> HTMLResponse:
    env = services(request).templates
    html = env.get_template(template).render(template_context(request, context))
    return HTMLResponse(html, status_code=status, headers=dict(headers or {}))


def respond(
    request: Request,
    data: Any,
    *,
    page: str = "placeholder.html",
    fragment: str | None = None,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
) -> Response:
    """JSON, fragment or page for the same data (the level was already enforced)."""
    payload = to_jsonable(data)
    if wants_json(request):
        return JSONResponse(payload, status_code=status, headers=dict(headers or {}))
    template = fragment if (fragment is not None and is_htmx(request)) else page
    context: dict[str, Any] = {"data": payload}
    spec = getattr(request.scope.get("route"), "name", None)
    context["route_name"] = spec
    return render(request, template, context, status=status, headers=headers)


def json_response(data: Any, *, status: int = 200) -> JSONResponse:
    return JSONResponse(to_jsonable(data), status_code=status)


def principal(request: Request) -> Principal:
    return principal_of(request)
