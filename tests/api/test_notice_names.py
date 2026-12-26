"""The notices of the home page say what they are about and link to where it is solved."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.db import models as m
from tests.api.conftest import Harness

JSON = {"Accept": "application/json"}


@pytest.fixture
def reviewed(harness: Harness) -> list[int]:
    with harness.services.factory.begin() as s:
        rows = [
            m.Instrument(
                name=f"Invented <b>{n}</b>",
                isin=f"XX000000000{i}",
                kind="fund",
                asset_class="equity",
                currency="EUR",
            )
            for i, n in enumerate("ABCDE")
        ]
        s.add_all(rows)
        s.flush()
        for row in rows:
            s.add(
                m.Price(
                    instrument_id=row.id,
                    on_date=date(2026, 1, 2),
                    price=Decimal(10),
                    currency="EUR",
                    source=m.PriceSourceKind.MANUAL,
                    needs_review=True,
                )
            )
        ids = [r.id for r in rows]
    harness.services.summary.invalidate()
    return ids


def test_a_notice_names_the_first_items_and_counts_the_rest(
    harness: Harness, reviewed: list[int]
) -> None:
    data: dict[str, Any] = harness.call("viewer", "GET", "/", headers=JSON).json()
    about = data["about"]["prices_in_review"]
    assert [x["path"] for x in about["items"]] == [f"/instruments/{i}" for i in reviewed[:3]]
    assert about["more"] == 2
    page = harness.call("viewer", "GET", "/").text
    assert f'/instruments/{reviewed[0]}">Invented &lt;b&gt;A&lt;/b&gt;</a>' in page
    assert "Invented <b>" not in page


def test_a_guest_gets_no_names(harness: Harness, reviewed: list[int]) -> None:
    for headers in (JSON, {}):
        assert "Invented" not in harness.call("guest", "GET", "/", headers=headers).text
