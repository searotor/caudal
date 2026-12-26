"""Notices that the home page shows to administrators (THREAT_MODEL ING-E4, AUT-S7).

* Promotion notices: when someone is promoted to ``admin`` every other administrator sees a
  persistent notice on the summary until they dismiss it (stored in ``setting``; labels are the
  sanitised display names the administrators already see on the users screen; never logged).
* Failed-login notice: the number of failed attempts before the last successful sign-in, shown
  once on the first page after signing in (ASVS 2.2.3). Kept in memory, per session.
* Credential-change notices: a password change or reset is stored per user (``setting`` row
  ``credential_notices.<id>``: kind and time only) and shown once on the first page of the next
  sign-in, then deleted (ASVS 2.2.3, 2.5.5; there is no e-mail to warn the user).
"""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.orm import Session

from app.db import models as m

_KEY: Final = "admin_promotion_notices"
_MAX_NOTICES: Final = 20
_MAX_PENDING_LOGIN_NOTICES: Final = 1000
_CREDENTIAL_PREFIX: Final = "credential_notices."
_MAX_CREDENTIAL_NOTICES: Final = 5
CREDENTIAL_KINDS: Final = frozenset({"password_changed", "password_reset"})


def _load(session: Session) -> list[dict[str, Any]]:
    row = session.get(m.Setting, _KEY)
    if row is None:
        return []
    value = json.loads(row.value)
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _store(session: Session, notices: list[dict[str, Any]]) -> None:
    text = json.dumps(notices[-_MAX_NOTICES:], separators=(",", ":"))
    row = session.get(m.Setting, _KEY)
    if row is None:
        session.add(m.Setting(key=_KEY, value=text))
    else:
        row.value = text


def _clip(label: str | None) -> str:
    return (label or "")[:64]


def add_promotion(
    session: Session,
    *,
    kind: str,
    target_id: int,
    target_label: str | None,
    by_id: int,
    by_label: str | None,
) -> None:
    """Record that ``target`` was promoted to admin by ``by`` (same transaction as the change)."""
    notices = _load(session)
    next_id = max((int(n.get("id", 0)) for n in notices), default=0) + 1
    notices.append(
        {
            "id": next_id,
            "kind": kind,
            "target_id": target_id,
            "target": _clip(target_label),
            "by_id": by_id,
            "by": _clip(by_label),
            "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "dismissed_by": [by_id],  # the promoter knows
        }
    )
    _store(session, notices)


def pending_for(session: Session, *, kind: str, admin_id: int) -> list[dict[str, Any]]:
    """The promotion notices this administrator has not dismissed yet."""
    return [
        {k: n[k] for k in ("id", "target_id", "target", "by_id", "by", "at") if k in n}
        for n in _load(session)
        if n.get("kind") == kind and admin_id not in n.get("dismissed_by", [])
    ]


def dismiss(session: Session, *, kind: str, admin_id: int, notice_id: int) -> bool:
    notices = _load(session)
    found = False
    for n in notices:
        if n.get("kind") == kind and n.get("id") == notice_id:
            seen = n.setdefault("dismissed_by", [])
            if admin_id not in seen:
                seen.append(admin_id)
            found = True
    if found:
        _store(session, notices)
    return found


def add_credential_change(session: Session, *, user_id: int, kind: str) -> None:
    """Remember for the next sign-in of ``user_id`` that a credential changed (same transaction)."""
    if kind not in CREDENTIAL_KINDS:
        raise ValueError(kind)
    key = f"{_CREDENTIAL_PREFIX}{user_id}"
    row = session.get(m.Setting, key)
    items = _decode_credential(row.value) if row is not None else []
    items.append({"kind": kind, "at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M")})
    text = json.dumps(items[-_MAX_CREDENTIAL_NOTICES:], separators=(",", ":"))
    if row is None:
        session.add(m.Setting(key=key, value=text))
    else:
        row.value = text


def _decode_credential(text: str) -> list[dict[str, str]]:
    try:
        value = json.loads(text)
    except ValueError:
        return []
    if not isinstance(value, list):
        return []
    return [
        {"kind": str(v["kind"]), "at": str(v.get("at", ""))[:16]}
        for v in value
        if isinstance(v, dict) and v.get("kind") in CREDENTIAL_KINDS
    ]


def take_credential_changes(session: Session, *, user_id: int) -> list[dict[str, str]]:
    """The pending credential-change notices of ``user_id``; they are deleted (shown once)."""
    row = session.get(m.Setting, f"{_CREDENTIAL_PREFIX}{user_id}")
    if row is None:
        return []
    items = _decode_credential(row.value)
    session.delete(row)
    return items


class LoginNotices:
    """The failed attempts before the last sign-in, handed to the first page of the session."""

    def __init__(self) -> None:
        self._data: OrderedDict[str, int] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, public_id: str, failed: int) -> None:
        """Mark the first page of a new session; ``failed`` may be 0 (nothing to warn about)."""
        with self._lock:
            self._data[public_id] = max(failed, 0)
            while len(self._data) > _MAX_PENDING_LOGIN_NOTICES:
                self._data.popitem(last=False)

    def take(self, public_id: str | None) -> int | None:
        """``None`` if this is not the first page of the session; else the count (may be 0)."""
        if public_id is None:
            return None
        with self._lock:
            return self._data.pop(public_id, None)
