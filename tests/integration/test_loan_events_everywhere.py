"""Linking the money of a loan to its disbursement in everything Caudal calculates (SPEC 16.3.11):
undoing it leaves no trace, and meanwhile only what counts as income changes. Invented household."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db import models as m
from tests.golden import figures
from tests.golden.figures import ADMIN, Application
from tests.integration.test_advances_everywhere import book, changed, everything, leaf, put

__all__ = ["book"]  # the fixture of the household


@pytest.fixture
def world(book: tuple[Path, date], tmp_path: Path) -> Iterator[tuple[Application, date]]:
    database, today = book
    with figures.application(database, tmp_path / "data", today) as app:
        yield app, today


def test_linking_and_undoing_leave_no_trace(world: tuple[Application, date]) -> None:
    app, today = world
    with app.services.factory() as s:
        loan = s.scalars(select(m.Loan)).first()
        assert loan is not None
        assert loan.charge_account_id is not None
        loan_id, account, signed = loan.id, loan.charge_account_id, loan.signed_on
    entry = put(app, account, signed, Decimal(12000))
    links = app.services.loan_links
    before = everything(app, today)
    assert links.link_disbursements(ADMIN, loan_id) == 1
    linked = everything(app, today)
    # neither the net worth, nor what the accounts hold, nor the loan
    for name in ("positions", "returns", "lots", "realized", "transfers", "reconciliation"):
        assert changed(before[name], linked[name]) == [], name
    assert [x for x in changed(before["wealth"], linked["wealth"]) if leaf(x) != "links"] == []
    assert {"income", "savings"} <= {leaf(x) for x in changed(before["months"], linked["months"])}
    [event] = links.events(ADMIN, loan_id)["events"]
    assert [x["id"] for x in event["movements"]] == [entry]
    links.undo(event["link_id"], ADMIN)
    assert changed(before, everything(app, today)) == []
