"""Small helpers to write explicit audit rows from the auth and API layers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.core.types import Actor
from app.db.audit import AuditAction, write_audit
from app.db.models import AuditOutcome


def audit(
    session: Session,
    action: AuditAction,
    actor: Actor,
    *,
    outcome: AuditOutcome = AuditOutcome.OK,
    object_type: str | None = None,
    object_id: int | None = None,
    detail: Mapping[str, Any] | None = None,
) -> None:
    write_audit(
        session.connection(),
        action,
        outcome=outcome,
        object_type=object_type,
        object_id=object_id,
        detail=detail,
        actor=actor,
    )
