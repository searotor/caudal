"""Fixed-format price CSV (SPEC 7.4; PRE-T5)."""

from __future__ import annotations

import contextlib
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR, Actor, Role
from app.db import models as m
from app.prices.price_csv import PriceCsvError, PriceCsvImporter

D = Decimal
HEAD = "instrument;date;price;currency\n"


@pytest.fixture
def ins(factory: sessionmaker[Session]) -> int:
    with factory.begin() as s:
        i = m.Instrument(
            isin="QZFIC0000014", name="Invented", kind="fund", asset_class="equity", currency="EUR"
        )
        t = m.Instrument(
            ticker="QZACME",
            name="Invented stock",
            kind="stock",
            asset_class="equity",
            currency="USD",
        )
        s.add_all([i, t])
        s.flush()
        return i.id


def count(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(m.Price)) or 0


def test_preview_commit_rollback(factory: sessionmaker[Session], ins: int) -> None:
    data = (
        "\ufeff"
        + HEAD
        + "QZFIC0000014;2025-01-02;10.5;EUR\r\n"
        + '"QZFIC0000014";2025-01-03;10.6;EUR\r\n'
        + "QZACME;2025-01-03;99.1;USD\r\n"
    ).encode()
    imp = PriceCsvImporter(factory)
    pv = imp.preview(data, "/etc/../prices.csv", SYSTEM_ACTOR)
    assert pv.counts["ok"] == 3
    assert pv.can_commit
    assert pv.price_counts["new"] == 3
    assert count(factory) == 0
    with factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None
        assert batch.file_name == "prices.csv"
    res = imp.commit(pv.batch_id, SYSTEM_ACTOR)
    assert res["new"] == 3
    assert count(factory) == 3
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(m.ImportRow)) == 0  # rows deleted
    assert imp.rollback(pv.batch_id, SYSTEM_ACTOR) == 3
    assert count(factory) == 0


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ("QZFIC0000015;2025-01-02;10;EUR", "E_INSTRUMENT_FORMAT"),
        ("QZFIC0000022;2025-01-02;10;EUR", "E_INSTRUMENT_UNKNOWN"),
        ("QZFIC0000014;02/01/2025;10;EUR", "E_DATE"),
        ("QZFIC0000014;2025-02-30;10;EUR", "E_DATE"),
        ("QZFIC0000014;2025-01-02;10,5;EUR", "E_NUMBER"),
        ("QZFIC0000014;2025-01-02;1e3;EUR", "E_NUMBER"),
        ("QZFIC0000014;2025-01-02;0;EUR", "E_PRICE_NOT_POSITIVE"),
        ("QZFIC0000014;2025-01-02;=1+1;EUR", "E_NUMBER"),
        ("QZFIC0000014;2025-01-02;10;USD", "E_CURRENCY"),
        ("QZFIC0000014;2025-01-02;10", "E_ROW_COLUMNS"),
    ],
)
def test_row_errors(factory: sessionmaker[Session], ins: int, line: str, code: str) -> None:
    pv = PriceCsvImporter(factory).preview((HEAD + line + "\n").encode(), "p.csv", SYSTEM_ACTOR)
    assert not pv.can_commit
    assert [i.code for i in pv.issues] == [code]
    with pytest.raises(PriceCsvError):
        PriceCsvImporter(factory).commit(pv.batch_id, SYSTEM_ACTOR)


def test_header_and_limits(factory: sessionmaker[Session], ins: int) -> None:
    imp = PriceCsvImporter(factory)
    with pytest.raises(PriceCsvError):
        imp.preview(b"isin;date;price;currency\n", "p.csv", SYSTEM_ACTOR)
    with pytest.raises(PriceCsvError):
        imp.preview(b"\xff\xfe" + HEAD.encode("utf-16-le"), "p.csv", SYSTEM_ACTOR)
    with pytest.raises(PriceCsvError):
        imp.preview(b" " * (20 * 1024 * 1024 + 1), "p.csv", SYSTEM_ACTOR)
    with pytest.raises(PermissionError):
        imp.preview(HEAD.encode(), "p.csv", Actor(kind="user", id="1", role=Role.VIEWER))


def test_manual_price_is_never_overwritten_and_jumps_need_review(
    factory: sessionmaker[Session], ins: int
) -> None:
    from app.db.models import PriceSourceKind
    from app.prices.store import write_price

    with factory.begin() as s:
        i = s.get(m.Instrument, ins)
        assert i is not None
        write_price(s, i, date(2025, 1, 2), D("10"), source=PriceSourceKind.MANUAL)
    data = (HEAD + "QZFIC0000014;2025-01-02;11;EUR\nQZFIC0000014;2025-01-03;20;EUR\n").encode()
    imp = PriceCsvImporter(factory)
    pv = imp.preview(data, "p.csv", SYSTEM_ACTOR)
    assert pv.price_counts == {"new": 1, "replaced": 0, "kept": 1}
    assert pv.flagged_for_review == 1
    res = imp.commit(pv.batch_id, SYSTEM_ACTOR)
    assert res["kept"] == 1
    assert res["flagged"] == 1
    with factory() as s:
        manual = s.execute(select(m.Price).where(m.Price.on_date == date(2025, 1, 2))).scalar_one()
        assert manual.price == D("10")
        assert manual.source == PriceSourceKind.MANUAL


@settings(max_examples=150, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.binary(max_size=400))
def test_fuzz_never_crashes(factory: sessionmaker[Session], blob: bytes) -> None:
    with contextlib.suppress(PriceCsvError):
        PriceCsvImporter(factory).preview(HEAD.encode() + blob, "f.csv", SYSTEM_ACTOR)


@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.text(max_size=20), min_size=4, max_size=4))
def test_fuzz_rows(factory: sessionmaker[Session], cells: list[str]) -> None:
    line = ";".join(c.replace("\n", " ").replace("\r", " ").replace('"', "") for c in cells)
    with contextlib.suppress(PriceCsvError):
        PriceCsvImporter(factory).preview((HEAD + line + "\n").encode(), "f.csv", SYSTEM_ACTOR)
