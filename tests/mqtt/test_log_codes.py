"""Every MQTT log message is a closed code (no spaces), so it is not logged as unstructured."""

from __future__ import annotations

import ast
from pathlib import Path

from app.logging import _CODE_RE

MQTT = Path(__file__).resolve().parents[2] / "app" / "mqtt"


def test_mqtt_log_calls_use_closed_codes() -> None:
    seen = 0
    for path in MQTT.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"debug", "info", "warning", "error", "exception"}
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "log"
            ):
                arg = node.args[0]
                assert isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                assert _CODE_RE.fullmatch(arg.value), (path.name, arg.value)
                seen += 1
    assert seen >= 6
