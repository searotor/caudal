"""Topics, discovery configuration and state values (SPEC 11).

Pure functions. Every payload is built from the closed sensor list and the aggregate snapshot;
nothing else can reach it. States are plain values (no JSON, no attributes).
"""

from __future__ import annotations

import json
from datetime import UTC
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Any, Final

from app.i18n import translate
from app.mqtt.sensors import (
    HOLDER_NAME,
    HOLDER_PREFIX,
    SENSOR_BY_KEY,
    MqttConfig,
    SensorSpec,
    component,
)
from app.mqtt.snapshot import AggregateSnapshot, PriceMove

DISCOVERY_PREFIX: Final = "homeassistant"
HA_STATUS_TOPIC: Final = "homeassistant/status"
UNKNOWN: Final = "unknown"
ON: Final = "ON"
OFF: Final = "OFF"
CENT: Final = Decimal("0.01")


def status_topic(install_id: str) -> str:
    return f"caudal/{install_id}/status"


def state_topic(install_id: str, key: str) -> str:
    return f"caudal/{install_id}/{key}/state"


def attributes_topic(install_id: str, key: str) -> str:
    return f"caudal/{install_id}/{key}/attributes"


def config_topic(install_id: str, key: str) -> str:
    return f"{DISCOVERY_PREFIX}/{component(key)}/caudal_{install_id}/{key}/config"


def format_money(value: Decimal, rounding: int | None) -> str:
    """Two decimals; with ``rounding`` the amount is first rounded to units of 1, 10, 100, 1000."""
    if rounding:
        step = Decimal(rounding)
        value = (value / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
    return str(value.quantize(CENT, rounding=ROUND_HALF_EVEN))


def format_percent(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_EVEN))


def device(install_id: str) -> dict[str, Any]:
    return {"identifiers": [f"caudal_{install_id}"], "name": "Caudal", "manufacturer": "Caudal"}


def sensor_name(key: str, config: MqttConfig, holder_names: dict[str, str]) -> str:
    spec = SENSOR_BY_KEY.get(key)
    if spec is not None:
        return translate(spec.name, config.locale)
    slug = key.removeprefix(HOLDER_PREFIX)
    return translate(HOLDER_NAME, config.locale).format(name=holder_names.get(slug, slug))


def discovery_config(
    install_id: str,
    key: str,
    config: MqttConfig,
    snapshot: AggregateSnapshot,
    holder_names: dict[str, str],
) -> bytes:
    """The retained discovery message of one sensor: no attributes beyond the HA standard ones."""
    spec: SensorSpec | None = SENSOR_BY_KEY.get(key)
    kind = spec.kind if spec else "money"
    payload: dict[str, Any] = {
        "name": sensor_name(key, config, holder_names),
        "unique_id": f"caudal_{install_id}_{key}",
        "state_topic": state_topic(install_id, key),
        "availability_topic": status_topic(install_id),
        "payload_available": "online",
        "payload_not_available": "offline",
        "qos": 1,
        "device": device(install_id),
    }
    if kind == "alert":
        payload.update(
            payload_on=ON,
            payload_off=OFF,
            device_class="problem",
            json_attributes_topic=attributes_topic(install_id, key),
        )
    elif kind == "money":
        payload.update(
            unit_of_measurement=snapshot.currency, device_class="monetary", state_class="total"
        )
    elif kind == "percent":
        payload.update(unit_of_measurement="%", state_class="measurement")
    elif kind == "days":
        payload.update(unit_of_measurement="d", device_class="duration", state_class="measurement")
    else:
        payload.update(device_class=kind)  # "date" or "timestamp"
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def price_alert(snapshot: AggregateSnapshot, config: MqttConfig) -> tuple[PriceMove | None, int]:
    """The biggest move that reaches its threshold (0 = that direction is off) and how many do.

    The comparison uses the unrounded percentage, so a move exactly on the threshold is an alert.
    """
    hits = [
        mv
        for mv in snapshot.price_moves
        if (config.move_up_pct > 0 and mv.pct >= config.move_up_pct)
        or (config.move_down_pct > 0 and -mv.pct >= config.move_down_pct)
    ]
    if not hits:
        return None, 0
    return max(hits, key=lambda mv: abs(mv.pct)), len(hits)


def alert_attributes(snapshot: AggregateSnapshot, config: MqttConfig) -> bytes:
    """JSON attributes of the price alert: ``count``, and with an alert the whole-percent size and
    direction of the biggest move. No date, no decimals, no instrument identity: exact figures
    could be matched against public prices (THREAT_MODEL F7-M2)."""
    top, count = price_alert(snapshot, config)
    attrs: dict[str, Any] = {"count": count}
    if top is not None:
        attrs.update(
            change_pct=str(top.pct.quantize(Decimal(1), rounding=ROUND_HALF_EVEN)),
            direction="up" if top.pct > 0 else "down",
        )
    return json.dumps(attrs, sort_keys=True, separators=(",", ":")).encode()


_WITHOUT_FX: Final = frozenset(
    {"price_alert", "days_to_rate_review", "last_price_date", "last_import"}
)


def state_value(key: str, snapshot: AggregateSnapshot, config: MqttConfig) -> str:
    """The plain state of one active sensor (``unknown`` when it cannot be computed)."""
    rounding = config.rounding
    if snapshot.fx_missing and key not in _WITHOUT_FX:
        return UNKNOWN  # a partial total would pass for the real one
    if key.startswith(HOLDER_PREFIX) and key not in SENSOR_BY_KEY:
        value = snapshot.net_worth_by_holder.get(key.removeprefix(HOLDER_PREFIX))
        return UNKNOWN if value is None else format_money(value, rounding)
    match key:
        case "price_alert":
            return ON if price_alert(snapshot, config)[0] is not None else OFF
        case "net_worth":
            return format_money(snapshot.net_worth, rounding)
        case "net_worth_total":
            return format_money(snapshot.net_worth_total, rounding)
        case "loans_outstanding":
            return format_money(snapshot.loans_outstanding, rounding)
        case "days_to_rate_review":
            days = snapshot.days_to_rate_review
            return UNKNOWN if days is None else str(days)
        case "ytd_return":
            pct = snapshot.ytd_twr_pct
            return UNKNOWN if pct is None else format_percent(pct)
        case "ytd_gain":
            return format_money(snapshot.ytd_gain, rounding)
        case "liquidity":
            return format_money(snapshot.liquidity, rounding)
        case "planned_expenses":
            return format_money(snapshot.planned_expenses_horizon, rounding)
        case "last_month_savings":
            v = snapshot.last_month_savings
            return UNKNOWN if v is None else format_money(v, rounding)
        case "savings_rate_12m":
            r = snapshot.savings_rate_12m
            return UNKNOWN if r is None else format_percent(r)
        case "last_price_date":
            d = snapshot.last_price_date
            return UNKNOWN if d is None else d.isoformat()
        case "last_import":
            t = snapshot.last_import_at
            return UNKNOWN if t is None else t.astimezone(UTC).isoformat(timespec="seconds")
    return UNKNOWN
