"""What makes an installation not empty is what the total deletion removes: one list for both."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Connection, Table, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.modes import Mode
from app.db import models as m
from app.db.user_data import WIPE_ORDER, file_has_user_data, has_user_data
from tests.backup import support as sup


def _add(conn: Connection, table: Table, **values: object) -> None:
    """A row with anything in what has to be filled."""
    row = {c.name: 999_999 for c in table.columns if not c.nullable} | values
    names, marks = ", ".join(row), ", ".join("?" * len(row))
    conn.exec_driver_sql(
        f"INSERT INTO {table.name} ({names}) VALUES ({marks})",  # noqa: S608
        tuple(row.values()),
    )


def _both(session: Session) -> bool:
    """The answer of the application and the one of the start, which has to be the same."""
    raw = session.connection().connection.driver_connection
    assert raw is not None
    found = has_user_data(session)
    assert file_has_user_data(raw) is found
    return found


def test_a_row_in_any_table_counts(tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "data", Mode.STANDALONE)
    h.services.engine.dispose()
    engine = create_engine(f"sqlite:///{h.services.paths.db}", poolclass=StaticPool)
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
        conn.commit()
        with Session(conn) as session:
            assert not _both(session)
            for model in WIPE_ORDER:
                own = {"account_id": 1} if model is m.WithholdingRule else {}
                _add(session.connection(), model.__table__, **own)  # type: ignore[arg-type]
                assert _both(session), model.__tablename__
                session.rollback()
            # what Caudal downloads by itself, and the rules of a country, which are settings
            _add(session.connection(), m.FxRate.__table__, source="ecb")  # type: ignore[arg-type]
            _add(session.connection(), m.WithholdingRule.__table__, country="ES")  # type: ignore[arg-type]
            assert not _both(session)
            # a setting counts when it holds the amounts of a holder
            for key, value, counts in (
                ("timezone", '"UTC"', False),
                ("prior_losses", "{}", False),
                ("prior_losses", '{"1": {"2025": "4321"}}', True),
            ):
                _add(session.connection(), m.Setting.__table__, key=key, value=value)  # type: ignore[arg-type]
                assert _both(session) is counts, (key, value)
                session.rollback()
    engine.dispose()


@pytest.mark.parametrize("mode", [Mode.INGRESS, Mode.STANDALONE], ids=lambda m: str(m.value))
def test_a_holder_counts_until_the_total_deletion(mode: Mode, tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "data", mode)
    r = sup.post(h, "/holders", {"display_name": "Invented Person"})
    assert r.status_code == 201, r.text
    r = sup.post(h, "/backup/restore/start", {"size": 100})
    assert (r.status_code, r.json()["error"]) == (409, "E_BACKUP_NOT_EMPTY")
    page = h.call("admin", "GET", "/backup/restore", headers={"Accept": "text/html"}).text
    assert 'id="restore-full-title"' in page
    assert sup.post(h, "/settings/wipe", dict(sup.CONFIRM)).status_code == 200
    assert sup.contents_of(h).empty
    assert sup.post(h, "/backup/restore/start", {"size": 100}).status_code == 201
    h.services.engine.dispose()
