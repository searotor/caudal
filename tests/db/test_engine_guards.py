"""Guards of the session factory: nested write sessions and writes from read sessions."""

from __future__ import annotations

import gc
import threading
import time
import weakref
from pathlib import Path

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.db.engine import (
    NestedWriteSessionError,
    ReadOnlySessionError,
    create_db_engine,
    make_session_factory,
    upgrade_to_head,
)


def _institution(name: str = "Inst") -> m.Institution:
    return m.Institution(name=name)


def test_a_nested_write_session_fails_at_once(factory: sessionmaker[Session]) -> None:
    start = time.monotonic()
    with factory.begin() as outer:
        outer.add(_institution("A"))
        outer.flush()
        with pytest.raises(NestedWriteSessionError), factory.begin():
            pass  # pragma: no cover
    assert time.monotonic() - start < 2  # not the 5 s of busy_timeout
    with factory.begin() as s:  # the counter went back to zero: a new write session is fine
        s.add(_institution("B"))
    with factory() as s:
        assert {i.name for i in s.scalars(select(m.Institution))} == {"A", "B"}


def test_the_counter_is_per_thread_and_survives_errors(factory: sessionmaker[Session]) -> None:
    with pytest.raises(RuntimeError, match="boom"), factory.begin():
        raise RuntimeError("boom")
    with factory.begin():  # the failed session released its count
        pass
    seen: list[object] = []

    def other() -> None:
        try:
            with factory.begin():
                seen.append("ok")
        except Exception as exc:  # noqa: BLE001
            seen.append(exc)

    with factory() as read:  # a read session never counts
        read.execute(text("SELECT 1"))
        t = threading.Thread(target=other)
        t.start()
        t.join()
    assert seen == ["ok"]


def test_a_read_session_may_be_opened_inside_a_write_session(
    factory: sessionmaker[Session],
) -> None:
    with factory.begin() as w, factory() as r:
        w.add(_institution())
        r.execute(text("SELECT 1"))


def test_a_read_session_refuses_to_write(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        row = _institution("Keep")
        s.add(row)
        s.flush()
        row_id = row.id
    with factory() as s:
        s.add(_institution("New"))
        with pytest.raises(ReadOnlySessionError):
            s.flush()
        s.rollback()
        obj = s.get_one(m.Institution, row_id)
        obj.name = "Changed"
        with pytest.raises(ReadOnlySessionError):
            s.flush()
        s.rollback()
        s.delete(s.get_one(m.Institution, row_id))
        with pytest.raises(ReadOnlySessionError):
            s.flush()
        s.rollback()
    with factory() as s:  # nothing was written
        assert [i.name for i in s.scalars(select(m.Institution))] == ["Keep"]


def test_reading_in_a_read_session_flushes_without_error(factory: sessionmaker[Session]) -> None:
    with factory() as s:
        assert s.scalars(select(m.Institution)).all() == []
        s.flush()  # nothing pending


def test_the_write_engine_is_collected_with_its_engine(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "gc.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    with factory.begin() as s:
        s.add(_institution())
    ref = weakref.ref(engine)
    engine.dispose()
    del s, factory, engine
    gc.collect()
    assert ref() is None


def test_the_write_engine_is_reused(engine: Engine, factory: sessionmaker[Session]) -> None:
    with factory.begin() as a:
        first = a.get_bind()
    with factory.begin() as b:
        second = b.get_bind()
    assert first is second
