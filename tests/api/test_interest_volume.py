"""Thousands of interests of one account in one day (a file made to be slow, or a broken one): the
Summary and the Interest screen take a time that grows with the movements and not with their
square (it was 16 s for the Summary in 1.0.0rc7). Invented data only."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import insert, select

from app.db import models as m
from tests.api.conftest import Harness
from tests.api.test_cash_account_interest import account
from tests.api.test_interest_gaps import gaps, h, interest, taxed, text

pytestmark = pytest.mark.slow
_fixtures = (h, Iterator, Path)
MANY = 3000


def copies(h: Harness, movement: int, how_many: int) -> None:
    """The same movement again and again, straight into the database."""
    table = m.Movement.__table__
    with h.services.factory.begin() as s:
        row = dict(s.execute(select(table).where(table.c.id == movement)).mappings().one())
        del row["id"]
        rows = [{**row, "dedupe_key": f"{movement * MANY + i:064x}"} for i in range(how_many)]
        s.execute(insert(m.Movement), rows)
    h.services.summary.invalidate()


def test_a_day_with_thousands_of_interests(h: Harness) -> None:
    a = account(h)
    copies(h, interest(h, a, "2026-02-01", "100"), MANY - 1)
    copies(h, taxed(h, a, "2026-02-01", "-19"), MANY - 1)
    slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    for path in ("/", "/interest?year=2026"):
        start = time.perf_counter()
        text(h, path)
        took = time.perf_counter() - start
        assert took < 5 * slack, (path, took)
    assert gaps(h) == []
