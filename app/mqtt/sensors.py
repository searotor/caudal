"""The closed list of sensors (SPEC 11) and the MQTT settings (SPEC 4.2).

Nothing outside this list is ever published; a holder sensor is ``net_worth_<sensor_slug>``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.db import models as m
from app.i18n import N_

Kind = Literal["money", "percent", "date", "timestamp", "alert", "days"]
ROUNDING_VALUES: Final = ("none", "1", "10", "100", "1000")
HOLDER_PREFIX: Final = "net_worth_"
DEFAULT_MOVE_PCT: Final = Decimal(5)
_PCT_RE = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?")
_KEY_RE = re.compile(r"[a-z0-9_]{1,48}")


@dataclass(frozen=True, slots=True)
class SensorSpec:
    key: str
    name: str  # English msgid; translated when the discovery message is built
    kind: Kind
    default_enabled: bool
    savings: bool = False  # warns that `guest` users see it in HA (MQT-I3)


SENSORS: Final[tuple[SensorSpec, ...]] = (
    SensorSpec("net_worth", N_("Total net worth"), "money", True),
    SensorSpec("ytd_return", N_("Return of the year (TWR)"), "percent", True),
    SensorSpec("ytd_gain", N_("Gain of the year"), "money", True),
    SensorSpec("liquidity", N_("Liquidity"), "money", True),
    SensorSpec("planned_expenses", N_("Planned expenses (horizon)"), "money", True),
    SensorSpec("last_month_savings", N_("Savings of the last full month"), "money", False, True),
    SensorSpec("savings_rate_12m", N_("Savings rate of 12 months"), "percent", False, True),
    SensorSpec("last_price_date", N_("Date of the last price"), "date", True),
    SensorSpec("last_import", N_("Last import"), "timestamp", True),
    SensorSpec("price_alert", N_("Price alert"), "alert", False, True),
    # Phase 8c: totals only, never one per asset or loan.
    SensorSpec("net_worth_total", N_("Net worth with assets and debts"), "money", False, True),
    SensorSpec("loans_outstanding", N_("Total outstanding debt"), "money", False, True),
    SensorSpec("days_to_rate_review", N_("Days to the next rate review"), "days", False, True),
)
SENSOR_BY_KEY: Final = {s.key: s for s in SENSORS}
DEFAULT_SENSORS: Final[frozenset[str]] = frozenset(s.key for s in SENSORS if s.default_enabled)
SAVINGS_KEYS: Final[frozenset[str]] = frozenset(s.key for s in SENSORS if s.savings)
HOLDER_NAME: Final = N_("Net worth of {name}")


def component(key: str) -> str:
    """The Home Assistant platform of a sensor key: only the price alert is a binary sensor."""
    spec = SENSOR_BY_KEY.get(key)
    return "binary_sensor" if spec is not None and spec.kind == "alert" else "sensor"


def holder_key(slug: str) -> str:
    return HOLDER_PREFIX + slug


def is_valid_key(key: str) -> bool:
    return bool(_KEY_RE.fullmatch(key))


@dataclass(frozen=True, slots=True)
class MqttConfig:
    enabled: bool
    sensors: frozenset[str]  # active keys: catalog keys and ``net_worth_<slug>``
    rounding: int | None  # 1, 10, 100, 1000 units of the base currency; None = exact cents
    locale: str
    # Price-move thresholds in percent; 0 turns that direction off.
    move_up_pct: Decimal = DEFAULT_MOVE_PCT
    move_down_pct: Decimal = DEFAULT_MOVE_PCT


def _get(session: Session, key: str) -> object:
    row = session.get(m.Setting, key)
    return None if row is None else json.loads(row.value)


def _threshold(session: Session, key: str) -> Decimal:
    raw = _get(session, key)
    if isinstance(raw, str) and _PCT_RE.fullmatch(raw):
        try:
            value = Decimal(raw)
        except InvalidOperation:  # pragma: no cover - the pattern already guarantees a number
            return DEFAULT_MOVE_PCT
        if 0 <= value <= 100:
            return value
    return DEFAULT_MOVE_PCT


def load_config(session: Session) -> MqttConfig:
    """The MQTT settings with their defaults; anything malformed means the default."""
    enabled = _get(session, "mqtt_enabled") is True
    raw = _get(session, "mqtt_sensors")
    if isinstance(raw, list):
        sensors = frozenset(k for k in raw if isinstance(k, str) and is_valid_key(k))
    else:
        sensors = DEFAULT_SENSORS
    rounding_raw = _get(session, "mqtt_rounding")
    rounding = (
        int(rounding_raw)
        if isinstance(rounding_raw, str) and rounding_raw in ROUNDING_VALUES[1:]
        else None
    )
    locale = _get(session, "default_locale")
    return MqttConfig(
        enabled,
        sensors,
        rounding,
        locale if locale in ("es", "en") else "es",
        _threshold(session, "mqtt_price_move_up_pct"),
        _threshold(session, "mqtt_price_move_down_pct"),
    )
