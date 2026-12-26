"""Names with accents from Home Assistant (0.1.0.dev11). Invented names."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import select, text

from app.api.edge import text_header
from app.auth.modes import Mode
from app.db import models as m
from app.db.engine import alembic_config, create_db_engine
from tests.api.conftest import build_harness

JSON = {"Accept": "application/json"}


def test_the_name_headers_are_read_as_utf8(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "d", Mode.INGRESS)
    sent = {
        "X-Remote-User-Id": "e" * 32,
        "X-Remote-User-Name": "ines.peña".encode(),
        "X-Remote-User-Display-Name": "Inés Peña Ñúñez".encode(),
        **JSON,
    }
    assert h.clients["guest"].get("/", headers=sent).status_code == 200
    with h.services.factory() as s:
        row = s.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == "e" * 32))
        assert row is not None
        assert (row.ha_username, row.display_name) == ("ines.peña", "Inés Peña Ñúñez")
    page = h.call("admin", "GET", "/ha-users", headers={"Accept": "text/html"})
    assert "Inés Peña Ñúñez" in page.text and "InÃ" not in page.text
    h.services.engine.dispose()


def test_bytes_that_are_not_utf8_stay_latin1() -> None:
    scope = {"headers": [(b"x-remote-user-name", "Inés".encode("latin-1"))]}
    assert text_header(scope, b"x-remote-user-name") == "Inés"
    assert text_header(scope, b"x-other") is None


def test_the_names_already_stored_are_repaired(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "m.db")
    config = alembic_config(engine)
    command.upgrade(config, "0012")
    broken = "Inés Peña".encode().decode("latin-1")
    with engine.begin() as c:
        for pk, user, name in ((1, "a" * 32, broken), (2, "b" * 32, "Plain"), (3, "c" * 32, None)):
            c.execute(
                text(
                    "INSERT INTO ha_user (id, ha_user_id, ha_username, display_name, "
                    "first_seen_at, last_seen_at) VALUES (:i, :u, :n, :d, 'x', 'x')"
                ),
                {"i": pk, "u": user, "n": broken if pk == 1 else None, "d": name},
            )
    command.upgrade(config, "head")
    with engine.connect() as c:
        got = c.execute(text("SELECT ha_username, display_name FROM ha_user ORDER BY id")).all()
    assert [tuple(r) for r in got] == [("Inés Peña", "Inés Peña"), (None, "Plain"), (None, None)]
    engine.dispose()


def test_a_repaired_name_is_cleaned_like_a_header() -> None:
    from importlib import import_module

    migration = import_module("app.db.migrations.versions.0013_ha_names_utf8")
    assert migration.repaired("\ufeffInés".encode().decode("latin-1")) == "Inés"
    assert migration.repaired("Plain") == "Plain"
