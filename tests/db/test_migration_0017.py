"""Migration 0017: what a Home Assistant username looked like (audit H4-1). Invented data."""

from __future__ import annotations

from importlib import import_module
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.auth.ha import _lookalike_form
from app.auth.modes import is_plain_name
from app.db.engine import alembic_config, create_db_engine

_ROW = (
    "INSERT INTO ha_user (id, ha_user_id, ha_username, assigned_role, first_seen_at, last_seen_at)"
    " VALUES (1, :uid, 'invented', 'viewer', 'x', 'x')"
)
_UID = {"uid": "a" * 32}


def _columns(engine: Engine) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns("ha_user")}


def test_the_columns_go_and_come_back_and_old_rows_are_filled(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    config = alembic_config(engine)
    command.upgrade(config, "0016")
    with engine.begin() as c:
        c.execute(text(_ROW), _UID)
    for _ in range(2):
        command.upgrade(config, "head")
        assert {"looks_like", "plain"} <= _columns(engine)
        with engine.connect() as c:
            row = c.execute(
                text("SELECT ha_username, assigned_role, looks_like, plain FROM ha_user")
            )
            assert row.one() == ("invented", "viewer", "invented", 1)
        command.downgrade(config, "0016")
        assert not {"looks_like", "plain"} & _columns(engine)
    engine.dispose()


OLD_NAMES = {  # stored text -> (looks_like, plain)
    "Alice": ("alice", True),
    "ali\\u200bce": ("alice", False),
    "\\uff41lice": ("alice", False),
    "alice\\U000e0041": ("alice", False),
    "a\\u005cb": ("a\\b", True),
    "\\u005cu0041lice": ("\\u0041lice", True),  # a literal backslash is not decoded twice
    "\u0130\u0130": ("i\u0307i\u0307", True),
    "bad \\ud800": ("bad \\ud800", True),
    "+++": (None, False),
    None: (None, False),
}


def test_rows_from_before_get_their_decision(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    config = alembic_config(engine)
    command.upgrade(config, "0016")
    names = list(OLD_NAMES)
    with engine.begin() as c:
        for i, name in enumerate(names, start=1):
            c.execute(
                text(
                    "INSERT INTO ha_user (id, ha_user_id, ha_username, first_seen_at,"
                    " last_seen_at) VALUES (:i, :uid, :name, 'x', 'x')"
                ),
                {"i": i, "uid": f"{i:032x}", "name": name},
            )
    command.upgrade(config, "head")
    with engine.connect() as c:
        rows = c.execute(text("SELECT ha_username, looks_like, plain FROM ha_user ORDER BY id"))
        assert {r[0]: (r[1], bool(r[2])) for r in rows} == OLD_NAMES
    engine.dispose()


def test_the_copied_rules_are_those_of_the_application() -> None:
    decision = import_module("app.db.migrations.versions.0017_ha_name_decision").decision
    for name in (
        "Jos\u00e9",
        "Jose\u0301",
        "ali\u00adce",
        "\uff21\uff22",
        "a+b",
        "x\U0001f600",
        "\u0130",
    ):
        assert decision(name) == (_lookalike_form(name), is_plain_name(name)), ascii(name)


@pytest.mark.parametrize("change", ["plain = 2", f"looks_like = '{'x' * 65}'"])
def test_the_checks(tmp_path: Path, change: str) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    command.upgrade(alembic_config(engine), "head")
    with engine.begin() as c:
        c.execute(text(_ROW), _UID)
    with pytest.raises(IntegrityError), engine.begin() as c:
        c.execute(text(f"UPDATE ha_user SET {change}"))  # noqa: S608 - fixed test strings
    engine.dispose()
