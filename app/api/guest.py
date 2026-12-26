"""The data-free home of a ``guest`` (SPEC 9.1, THREAT_MODEL WEB-I4).

``guest_home_context`` receives primitives only (never a domain object) and returns the closed
list of fields below. Nothing here may grow without a decision of the maintainer (D-20, 26).
"""

from __future__ import annotations

from typing import Final

GUEST_HOME_FIELDS: Final = ("app_name", "version", "display_name", "locale", "message")

_MESSAGE: Final = {
    "es": "No tienes permisos para ver datos. Pide acceso a un administrador.",
    "en": "You do not have permission to view data. Ask an administrator for access.",
}
_NO_ADMINS: Final = {
    "es": (
        "Caudal no tiene administradores: un administrador de Home Assistant debe indicar al "
        "menos un nombre de usuario en la opción admins del add-on"
    ),
    "en": (
        "Caudal has no administrators: a Home Assistant administrator must enter at least one "
        "username in the admins option of the add-on"
    ),
}


def guest_home_context(
    *, version: str, display_name: str | None, locale: str, no_admins: bool
) -> dict[str, str | None]:
    lang = locale if locale in _MESSAGE else "es"
    message = _NO_ADMINS[lang] if no_admins else _MESSAGE[lang]
    return {
        "app_name": "Caudal",
        "version": version,
        "display_name": display_name,
        "locale": lang,
        "message": message,
    }
