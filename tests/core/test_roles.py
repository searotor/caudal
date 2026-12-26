"""Role checks shared by every service (SPEC 9.1)."""

from __future__ import annotations

import pytest

from app.core.roles import require_admin, require_viewer
from app.core.types import Actor, Role


def actor(role: Role) -> Actor:
    return Actor(kind="user", id="1", role=role)


@pytest.mark.parametrize(
    ("role", "viewer_ok", "admin_ok"),
    [(Role.GUEST, False, False), (Role.VIEWER, True, False), (Role.ADMIN, True, True)],
)
def test_levels(role: Role, viewer_ok: bool, admin_ok: bool) -> None:
    for check, ok in ((require_viewer, viewer_ok), (require_admin, admin_ok)):
        if ok:
            check(actor(role))
        else:
            with pytest.raises(PermissionError, match="E_FORBIDDEN"):
                check(actor(role))


def test_the_price_settings_still_export_what_other_code_imports() -> None:
    from app.prices import settings

    assert settings.require_admin is require_admin
    assert callable(settings.local_today_factory)
    assert callable(settings.zone)
