"""Price settings stored in `setting` (SPEC 4.2): typed, validated, closed list of keys."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.calc.model import Tolerances
from app.core.roles import require_admin as require_admin  # re-exported for compatibility
from app.core.types import SYSTEM_ACTOR, Actor, InstrumentKind
from app.db import models as m
from app.db.audit import acting_as
from app.db.clock import local_today_factory as local_today_factory  # re-exported
from app.db.clock import zone as zone  # re-exported
from app.prices.registry import (
    DEFAULT_ENABLED,
    INDEX_PROVIDER_IDS,
    PROVIDER_IDS,
    PROVIDERS,
    price_provider,
)

KINDS: tuple[str, ...] = get_args(InstrumentKind)
_TIME_RE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")

DEFAULT_PRIORITY: dict[str, list[str]] = {
    "fund": ["eodhd", "yahoo"],
    "etf": ["yahoo", "eodhd"],
    "etc": ["yahoo", "eodhd"],
    "stock": ["yahoo", "eodhd"],
}


class SettingError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _get(session: Session, key: str) -> Any:
    row = session.get(m.Setting, key)
    if row is None:
        return None
    return json.loads(row.value)


def _put(session: Session, key: str, value: Any, actor: Actor = SYSTEM_ACTOR) -> None:
    text = json.dumps(value, separators=(",", ":"), sort_keys=True)
    with acting_as(actor):  # the audit trigger runs at flush and records this author
        row = session.get(m.Setting, key)
        if row is None:
            session.add(m.Setting(key=key, value=text))
        elif row.value != text:
            row.value = text
        session.flush()


# --------------------------------------------------------------------------- providers_enabled


def enabled_providers(session: Session) -> frozenset[str]:
    value = _get(session, "providers_enabled")
    if value is None:
        return frozenset(DEFAULT_ENABLED)
    if not isinstance(value, list):
        return frozenset()
    known = PROVIDER_IDS | INDEX_PROVIDER_IDS
    return frozenset(v for v in value if isinstance(v, str) and v in known)


def enable_provider(
    session: Session, provider_id: str, actor: Actor, *, acknowledged: bool = False
) -> None:
    """Enable a provider. Unofficial ones require the "I understand" acknowledgement (SPEC 7.2)."""
    require_admin(actor)
    if provider_id not in PROVIDER_IDS | INDEX_PROVIDER_IDS:
        raise SettingError("E_PROVIDER_UNKNOWN")
    if (  # the index sources are official public statistics: no acknowledgement
        provider_id in PROVIDER_IDS
        and provider_id != "ecb"
        and not price_provider(provider_id).official
        and not acknowledged
    ):
        raise SettingError("E_PROVIDER_ACK_REQUIRED")
    current = enabled_providers(session)
    _put(session, "providers_enabled", sorted(current | {provider_id}), actor)


def disable_provider(session: Session, provider_id: str, actor: Actor = SYSTEM_ACTOR) -> None:
    """Disable a provider: by an administrator, or by the system after a 401/403 (SPEC 7.2)."""
    if actor is not SYSTEM_ACTOR:
        require_admin(actor)
    current = enabled_providers(session)
    if provider_id in current:
        _put(session, "providers_enabled", sorted(current - {provider_id}), actor)


# --------------------------------------------------------------------------- manual-only providers


def manual_only_providers(session: Session) -> frozenset[str]:
    """Providers the daily job never queries: only the "Update now" button does."""
    value = _get(session, "providers_manual_only")
    if not isinstance(value, list):
        return frozenset()
    return frozenset(v for v in value if isinstance(v, str) and v in PROVIDER_IDS and v != "ecb")


def set_provider_manual_only(session: Session, provider_id: str, on: bool, actor: Actor) -> None:
    require_admin(actor)
    if provider_id not in PROVIDER_IDS or provider_id == "ecb":
        raise SettingError("E_PROVIDER_UNKNOWN")
    current = manual_only_providers(session)
    new = current | {provider_id} if on else current - {provider_id}
    _put(session, "providers_manual_only", sorted(new), actor)


# --------------------------------------------------------------------------- daily budgets


def daily_budget(session: Session, provider_id: str) -> int:
    """Requests per day for a provider: its code ceiling, or less if the administrator says so.

    A free plan (EODHD: 20 calls a day, shared with any other program using the same key) needs
    a lower figure than the code default; it can never be raised above it (SPEC 7.2).
    """
    ceiling = price_provider(provider_id).daily_request_budget if provider_id != "ecb" else 10
    value = _get(session, "provider_daily_budget")
    if isinstance(value, dict):
        n = value.get(provider_id)
        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= ceiling:
            return n
    return ceiling


def set_daily_budget(session: Session, provider_id: str, n: int, actor: Actor) -> None:
    require_admin(actor)
    if provider_id not in PROVIDER_IDS or provider_id == "ecb":
        raise SettingError("E_PROVIDER_UNKNOWN")
    if isinstance(n, bool) or not 1 <= n <= price_provider(provider_id).daily_request_budget:
        raise SettingError("E_SETTING_INVALID")
    value = _get(session, "provider_daily_budget")
    current = dict(value) if isinstance(value, dict) else {}
    current[provider_id] = n
    _put(session, "provider_daily_budget", current, actor)


# --------------------------------------------------------------------------- global switch


def prices_auto(session: Session) -> bool:
    """Global switch of automatic downloads (SPEC 7.1, 7.2). Default on (only ECB is enabled)."""
    value = _get(session, "prices_auto")
    return value if isinstance(value, bool) else True


def set_prices_auto(session: Session, on: bool, actor: Actor) -> None:
    require_admin(actor)
    _put(session, "prices_auto", bool(on), actor)


# --------------------------------------------------------------------------- priorities


def provider_priority(session: Session) -> Mapping[str, list[str]]:
    value = _get(session, "provider_priority_default")
    if not isinstance(value, dict):
        return DEFAULT_PRIORITY
    out: dict[str, list[str]] = {}
    valid = {p.id for p in PROVIDERS}
    for kind, ids in value.items():
        if kind in KINDS and isinstance(ids, list):
            out[kind] = [i for i in ids if isinstance(i, str) and i in valid]
    return out


def set_provider_priority(session: Session, value: Mapping[str, list[str]], actor: Actor) -> None:
    require_admin(actor)
    valid = {p.id for p in PROVIDERS}
    clean: dict[str, list[str]] = {}
    for kind, ids in value.items():
        if kind not in KINDS or any(i not in valid for i in ids) or len(set(ids)) != len(ids):
            raise SettingError("E_SETTING_INVALID")
        if any(kind not in price_provider(i).kinds for i in ids):
            raise SettingError("E_SETTING_INVALID")
        clean[kind] = list(ids)
    _put(session, "provider_priority_default", clean, actor)


# --------------------------------------------------------------------------- other keys


def daily_job_time(session: Session) -> tuple[int, int]:
    value = _get(session, "daily_job_time")
    if not isinstance(value, str) or _TIME_RE.fullmatch(value) is None:
        value = "22:30"
    hh, mm = value.split(":")
    return int(hh), int(mm)


def timezone_name(session: Session) -> str | None:
    value = _get(session, "timezone")
    return value if isinstance(value, str) and 0 < len(value) <= 64 else None


def stale_price_days(session: Session) -> int:
    value = _get(session, "stale_price_days")
    return value if isinstance(value, int) and 1 <= value <= 60 else 5


def base_currency(session: Session) -> str:
    value = _get(session, "base_currency")
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z]{3}", value) else "EUR"


def reconciliation_tolerances(session: Session) -> Tolerances:
    """The saved reconciliation tolerances; an unset or invalid one keeps its default."""
    base = Tolerances()
    fields = ("units", "cash", "value")
    stored = {  # one query: the checks with the bank read them once per account
        key: json.loads(value)
        for key, value in session.execute(
            select(m.Setting.key, m.Setting.value).where(
                m.Setting.key.in_([f"tolerance_{field}" for field in fields])
            )
        )
    }
    values: dict[str, Decimal] = {}
    for field in fields:
        raw = stored.get(f"tolerance_{field}")
        if isinstance(raw, str) and re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6})?", raw):
            values[field] = Decimal(raw)
        else:
            values[field] = getattr(base, field)
    return Tolerances(units=values["units"], cash=values["cash"], value=values["value"])
