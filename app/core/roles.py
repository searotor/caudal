"""Role checks shared by every service (SPEC 9.1). ``guest`` < ``viewer`` < ``admin``."""

from __future__ import annotations

from typing import Final

from app.core.types import ROLE_RANK, Actor, Role

E_FORBIDDEN: Final = "E_FORBIDDEN"


def require_admin(actor: Actor) -> None:
    """Only ``admin`` writes."""
    if ROLE_RANK[actor.role] < ROLE_RANK[Role.ADMIN]:
        raise PermissionError(E_FORBIDDEN)


def require_viewer(actor: Actor) -> None:
    """``viewer`` and ``admin`` read; ``guest`` never does."""
    if ROLE_RANK[actor.role] < ROLE_RANK[Role.VIEWER]:
        raise PermissionError(E_FORBIDDEN)
