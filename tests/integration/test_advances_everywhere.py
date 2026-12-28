"""An advance to justify is in no figure of income, expenses or net worth (SPEC 16.3.10).

It walks everything the application calculates (`tests.golden.figures`) and every screen, over the
small invented household: criteria 3.m (assigning, removing, closing and reopening leave no trace)
and 3.o (a settled advance is nowhere).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.advances.service import AdvancesService
from app.core.types import MovementType
from app.db import models as m
from app.mqtt.snapshot import build_snapshot
from tests.golden import figures, households
from tests.golden.figures import ADMIN, Application
from tests.golden.test_figures import _differences

SIZE = Decimal("1000")


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, date]:
    root = tmp_path_factory.mktemp("book")
    document, today = households.small_document(root / "demo")
    households.write_database(document, root / "small.db", today)
    return root / "small.db", today


@pytest.fixture
def world(book: tuple[Path, date], tmp_path: Path) -> Iterator[tuple[Application, date]]:
    database, today = book
    with figures.application(database, tmp_path / "data", today) as app:
        yield app, today


def everything(app: Application, today: date) -> dict[str, Any]:
    """Every figure, the sensors and every screen."""
    services = app.services
    services.data_changed()
    return {
        **figures.figures(services, today),
        "mqtt": figures.plain(build_snapshot(services.factory, today=lambda: today)),
        "screens": screens(app, today),
    }


def screens(app: Application, today: date) -> dict[str, Any]:
    """The JSON of every screen that has data of the household."""
    out = {}
    for url in figures.screens(app.services, today):
        if not url.startswith(figures._NOT_FIGURES):
            # "planned against actual" is now part of the month of the budget
            moved = f"/budget/{today:%Y-%m}" if url == "/forecast/actual" else url
            answer = app.get(moved, "application/json")
            assert answer.status_code == 200, (url, answer.text)
            out[url] = json.loads(figures._CLOCK.sub('"<clock>"', answer.text))
    return out


def advances(app: Application, today: date) -> AdvancesService:
    return AdvancesService(app.services.factory, today=lambda: today)


def put(app: Application, account: int, on: date, amount: Decimal) -> int:
    kind = MovementType.CONTRIBUTION if amount > 0 else MovementType.WITHDRAWAL
    with app.services.factory.begin() as s:
        row = m.Movement(
            account_id=account, type=kind, trade_date=on, seq=900, amount=amount, currency="EUR",
            origin=m.MovementOrigin.MANUAL, description="Invented advance",
            counterparty="Invented association",
        )  # fmt: skip
        s.add(row)
        s.flush()
        new = row.id
    app.services.data_changed()
    return new


def current_account(app: Application) -> int:
    with app.services.factory() as s:
        return s.scalars(
            select(m.Account.id)
            .where(
                m.Account.type == m.AccountType.CURRENT,
                m.Account.currency == "EUR",
                m.Account.track_cashflow.is_(True),
                m.Account.counts_as_liquidity.is_(True),
            )
            .order_by(m.Account.id)
        ).first() or pytest.fail("no current account")


def changed(old: Any, new: Any) -> list[str]:
    return list(_differences(old, new))


def test_assigning_and_closing_leave_no_trace_when_undone(world: tuple[Application, date]) -> None:
    """3.m, over movements of the book: a payroll, two charges, one in part the user's."""
    app, today = world
    service = advances(app, today)
    with app.services.factory() as s:
        ids = [
            *s.scalars(
                select(m.Movement.id)
                .where(
                    m.Movement.account_id == current_account(app),
                    m.Movement.type.in_([MovementType.CONTRIBUTION, MovementType.WITHDRAWAL]),
                    m.Movement.trade_date > today - timedelta(days=75),
                    m.Movement.id.not_in(select(m.LoanPaymentLink.movement_id)),
                    m.Movement.id.not_in(select(m.PlannedLink.movement_id)),
                )
                .order_by(m.Movement.id.desc())
                .limit(5)
            )
        ]
    assert len(ids) == 5
    before = everything(app, today)

    advance = service.create(ADMIN, "Invented trip", None, ids)
    service.set_own(ADMIN, advance, ids[0], Decimal("1.25"))
    opened = everything(app, today)
    assert changed(before["months"], opened["months"])
    assert changed(before["wealth"], opened["wealth"])

    left = Decimal(service.detail(ADMIN, advance)["pending"])
    assert left != 0
    service.close(ADMIN, advance, "assume", left)
    assert changed(opened["months"], everything(app, today)["months"])
    service.reopen(ADMIN, advance)
    assert changed(opened, everything(app, today)) == []
    service.close(ADMIN, advance, "later", left)
    service.reopen(ADMIN, advance)
    assert changed(opened, everything(app, today)) == []

    service.remove(ADMIN, advance, ids)
    service.delete(ADMIN, advance)
    assert changed(before, everything(app, today)) == []
    # and deleting it with its movements inside leaves the same
    again = service.create(ADMIN, "Invented trip", None, ids)
    service.delete(ADMIN, again)
    assert changed(before, everything(app, today)) == []


def test_a_settled_advance_is_in_no_figure(world: tuple[Application, date]) -> None:
    """3.o: the same book, with an advance that came and went on the same day."""
    app, today = world
    account, on = current_account(app), today - timedelta(days=40)
    before = everything(app, today)
    ids = [put(app, account, on, SIZE), put(app, account, on, -SIZE)]
    loose = everything(app, today)
    service = advances(app, today)
    advance = service.create(ADMIN, "Invented trip", None, ids)
    service.close(ADMIN, advance, None, None)
    found = everything(app, today)
    # the walk would see it: outside an advance it is income, an expense and savings
    assert {"months", "reports", "forecast", "summary", "mqtt"} <= places(before, loose)
    # In an advance, only the lists of movements have it. The returns (TWR) are of the accounts:
    # they weigh every entry and exit of money, whoever it belongs to.
    assert [
        x
        for x in changed(before, found)
        if not re.match(r"/screens//(movements|welcome/steps/movements/count)", x)
        and "twr" not in leaf(x)
    ] == []


def test_neither_while_the_money_is_out(world: tuple[Application, date]) -> None:
    """The user pays in one month and is paid in the next one: no month, no day of the net worth
    and no report changes, neither while it is owed nor once it is settled."""
    app, today = world
    account = current_account(app)
    before = everything(app, today)
    paid = put(app, account, today - timedelta(days=70), -SIZE)
    service = advances(app, today)
    advance = service.create(ADMIN, "Invented trip", None, [paid])
    owed = everything(app, today)
    back = put(app, account, today - timedelta(days=35), SIZE)
    service.add(ADMIN, advance, [back])
    service.close(ADMIN, advance, None, None)
    settled = everything(app, today)

    # what the accounts hold did change, and the advance is shown beside it; the totals did not
    parts = {"financial", "assets", "cash", "advances", "groups"}
    for name in ("months", "reports", "wealth", "interest", "transfers"):
        for found in (owed, settled):
            assert {leaf(x) for x in changed(before[name], found[name])} <= parts, name
    networth = owed["wealth"]["networth"]
    assert [x.get("advances") for x in networth] == ["-1000.00", "-500.00", "-500.00"]
    # what is owed is not money at hand: the forecast starts from what the accounts have
    assert changed(before["forecast"], owed["forecast"])
    # sensors: the financial wealth keeps what the bank has; the total and the holders do not
    # count what is pending (the payment lowered the accounts, so both stay as they were)
    was, now = before["mqtt"], owed["mqtt"]
    assert cents(now["net_worth"]) == cents(was["net_worth"]) - SIZE
    assert cents(now["net_worth_total"]) == cents(was["net_worth_total"])
    holders = {slug: cents(x) for slug, x in was["net_worth_by_holder"].items()}
    assert holders
    assert {slug: cents(x) for slug, x in now["net_worth_by_holder"].items()} == holders
    assert changed(before["forecast"], settled["forecast"]) == []
    assert {leaf(x) for x in changed(before["mqtt"], settled["mqtt"])} == {"ytd_twr_pct"}


def cents(figure: str) -> Decimal:
    return Decimal(figure).quantize(Decimal("0.01"))


def leaf(difference: str) -> str:
    return difference.split(": ")[0].rsplit("/", 1)[1]


def places(old: dict[str, Any], new: dict[str, Any]) -> set[str]:
    """The sections (and screens) where something is different."""
    out = {name for name in old if name != "screens" and changed(old[name], new[name])}
    screens_ = old["screens"]
    return out | {url for url in screens_ if changed(screens_[url], new["screens"][url])}
