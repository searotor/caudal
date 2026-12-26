"""Fuzzing of the index readers (CLAUDE.md, SPEC 13 row 8c criterion 11): whatever the input,
the outcome is a result or a closed error."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import suppress
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.prices.indices.eurostat import EurostatHpiProvider
from app.prices.indices.fhfa import COLUMNS, FhfaHpiProvider, parse_master
from app.prices.indices.ine import IneHpiProvider
from app.prices.types import ProviderError
from app.wealth.errors import WealthError
from app.wealth.indices import IndicesService

TODAY = date(2026, 1, 1)
LIMITS = settings(max_examples=200, deadline=None)

scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-(10**20), 10**20),
    st.decimals(allow_nan=False, allow_infinity=False),
    st.text(max_size=12),
    st.sampled_from(["dataset", "2025-Q1", "TOTAL", "XX", "0", 133, 19, 2025]),
)
KEYS = st.sampled_from(
    ["class", "id", "size", "dimension", "value", "category", "index", "label", "freq",
     "purchase", "unit", "geo", "time", "COD", "Nombre", "FK_Unidad", "FK_Periodo", "Data",
     "Anyo", "Valor", "Secreto", "0", "TOTAL", "XX"]
)  # fmt: skip
trees = st.recursive(
    scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=6), st.dictionaries(KEYS, children, max_size=6)
    ),
    max_leaves=40,
)


@LIMITS
@given(data=trees)
def test_json_parsers(data: Any) -> None:
    for provider in (IneHpiProvider(), EurostatHpiProvider()):
        with suppress(ProviderError):  # anything else fails the test
            provider._parse(data)  # type: ignore[attr-defined]


cells = st.one_of(
    st.sampled_from(
        ["traditional", "purchase-only", "monthly", "quarterly", "ZZ", "2025", "1", "13",
         "100.0", ".", "", '"', "a,b"]
    ),
    st.text(max_size=8),
)  # fmt: skip


@LIMITS
@given(
    header=st.one_of(st.just(list(COLUMNS)), st.lists(cells, max_size=12)),
    rows=st.lists(st.lists(cells, max_size=11), max_size=8),
    tail=st.text(max_size=40),
)
def test_fhfa_master(header: list[str], rows: list[list[str]], tail: str) -> None:
    text = "\n".join(",".join(r) for r in [header, *rows]) + tail
    with suppress(ProviderError):
        parse_master(io.StringIO(text, newline=""), FhfaHpiProvider.code_pattern, TODAY)


@pytest.fixture(scope="module")
def factory(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sessionmaker[Session]]:
    engine = create_db_engine(Path(tmp_path_factory.mktemp("fuzz")) / "f.db")
    upgrade_to_head(engine)
    yield make_session_factory(engine)
    engine.dispose()


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    content=st.one_of(
        st.binary(max_size=200),
        st.text(alphabet='seri;davlu\n"0123456789-.,=\x00 ', max_size=120).map(
            lambda t: ("series;date;value\n" + t).encode()
        ),
    )
)
def test_index_csv(factory: sessionmaker[Session], content: bytes) -> None:
    service = IndicesService(factory, None)  # type: ignore[arg-type]
    with suppress(WealthError):
        service.import_csv(content, SYSTEM_ACTOR)
