"""The portfolios, targets, fees, yearly costs and references of the user (SPEC 16.4.2)."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc.allocation import FeeRule
from app.core.types import scope_positions
from app.db import models as m
from app.portfolios.service import (
    PortfolioError,
    PortfolioInput,
    PortfolioService,
    Proposal,
    ReferenceInput,
    TargetInput,
)
from tests.portfolios.planning_book import ADMIN, GUEST, PRICED, TODAY, VIEWER, Book, day

D = Decimal


@pytest.fixture
def book(tmp_path: Path) -> Book:
    return Book(tmp_path)


def code(call: Callable[[], object]) -> str:
    with pytest.raises(PortfolioError) as error:
        call()
    return error.value.code


def test_a_portfolio_from_an_account(book: Book) -> None:
    """Two positions held and one sold out: the proposal counts what is held, and the portfolio
    takes the three, because what was sold is part of the result."""
    account, empty = book.account("Shares"), book.account("Nothing in it")
    fund, etf, gone = (
        book.instrument(price="12"),
        book.instrument("etf", "50"),
        book.instrument("stock", "9"),
    )
    book.buy(account, fund, "100", "1000", "2025-01-10")
    book.buy(account, etf, "10", "450", "2025-01-10")
    book.buy(account, gone, "10", "80", "2025-01-10")
    book.sell(account, gone, "10", "90", "2025-02-10")
    service = book.portfolios
    assert service.proposals(VIEWER) == [Proposal(account, 2)]
    assert service.free_positions(VIEWER) == [(account, fund), (account, etf)]

    pid = service.create_from_account(ADMIN, account, "Mine")
    assert service.proposals(VIEWER) == []
    assert service.free_positions(VIEWER) == []
    (row,) = service.rows(VIEWER)
    # 100 x 12 + 10 x 50 = 1,700; cost 1,450
    assert (row.id, row.positions, row.value, row.cost, row.has_targets) == (
        pid,
        2,
        1700,
        1450,
        False,
    )
    with book.services.factory() as s:
        assert len(s.scalars(select(m.PortfolioPosition)).all()) == 3
    assert code(lambda: service.create_from_account(ADMIN, account, "Again")) == (
        "E_PORTFOLIO_POSITION"
    )
    assert code(lambda: service.create_from_account(ADMIN, empty, "Empty")) == (
        "E_PORTFOLIO_POSITION"
    )


def test_detail(book: Book) -> None:
    """Fund 100 x 12 = 1,200 of 2,000 in two accounts, ETF 10 x 50 = 500 and bond 3 x 100 = 300:
    60, 25 and 15 %. Another instrument is wanted and not held. The position sold out is in the
    scope but not in the list."""
    one, two = book.account("One"), book.account("Two")
    fund, etf, bond = (
        book.instrument(price="12"),
        book.instrument("etf", "50"),
        book.instrument("bond", "100"),
    )
    wanted, gone = book.instrument("stock", "7"), book.instrument("stock", "9")
    book.buy(one, fund, "60", "600", "2025-01-10")
    book.buy(two, fund, "40", "500", "2025-03-10")
    book.buy(two, etf, "10", "450", "2025-01-10")
    book.buy(two, bond, "3", "310", "2025-01-10")
    book.buy(two, gone, "10", "80", "2025-01-02")
    book.sell(two, gone, "10", "90", "2025-02-10")
    service = book.portfolios
    pid = service.create(ADMIN, PortfolioInput("Mine", band_points=D(3)))
    everything = [(one, fund), (two, fund), (two, etf), (two, bond), (two, gone)]
    service.set_positions(ADMIN, pid, everything)
    service.set_targets(
        ADMIN,
        pid,
        [
            TargetInput(fund, D(60)),
            TargetInput(etf, D(20)),
            TargetInput(bond, D(10)),
            TargetInput(wanted, D(10), buy_account_id=two),
        ],
    )
    detail = service.detail(VIEWER, pid)
    assert detail.settings.band_points == 3
    assert (detail.value, detail.cost, detail.unrealized) == (2000, 1860, 140)
    assert [(x.account_id, x.instrument_id, x.value, x.pct) for x in detail.positions] == [
        (one, fund, 720, 36),
        (two, fund, 480, 24),
        (two, etf, 500, 25),
        (two, bond, 300, 15),
        (None, wanted, 0, 0),
    ]
    assert [(g.group, g.value, g.cost, g.pct) for g in detail.groups] == [
        ("funds", 1200, 1100, 60),
        ("listed", 500, 450, 25),
        ("other", 300, 310, 15),
    ]
    assert sum(g.pct for g in detail.groups) == 100
    assert detail.positions[0].price_on == PRICED
    assert detail.targets[wanted].buy_account_id == two
    assert detail.scope is not None
    assert set(scope_positions(detail.scope)) == set(everything)
    assert detail.points[0][0] == day("2025-01-02")
    assert detail.points[-1] == (TODAY, 2000, 1860)
    assert detail.twr is not None
    assert detail.xirr is not None
    assert detail.missing == []


def test_detail_without_positions(book: Book) -> None:
    pid = book.portfolios.create(ADMIN, PortfolioInput("Empty"))
    detail = book.portfolios.detail(VIEWER, pid)
    assert (detail.value, detail.positions, detail.groups, detail.scope) == (0, [], [], None)
    assert (detail.twr, detail.xirr, detail.points) == (None, None, ())


def test_detail_says_what_it_does_not_know(book: Book) -> None:
    account = book.account("One")
    unpriced = book.instrument()
    book.buy(account, unpriced, "10", "100", "2025-01-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    detail = book.portfolios.detail(VIEWER, pid)
    # as in the other pages: with the price of its last movement, and it is said
    assert detail.value == 100
    assert [(x.code, x.instrument_id, x.account_id) for x in detail.missing] == [
        ("price", unpriced, account)
    ]


def test_a_position_in_one_portfolio(book: Book) -> None:
    account = book.account("One")
    fund, other = book.instrument(price="10"), book.instrument(price="10")
    book.buy(account, fund, "10", "100", "2025-01-10")
    service = book.portfolios
    first = service.create(ADMIN, PortfolioInput("First"))
    second = service.create(ADMIN, PortfolioInput("Second"))
    service.set_positions(ADMIN, first, [(account, fund)])
    for bad in [(account, fund), (account, other), (999, fund)]:
        assert code(lambda bad=bad: service.set_positions(ADMIN, second, [bad])) == (
            "E_PORTFOLIO_POSITION"
        )
    service.archive(ADMIN, first, True)  # an archived one lets them go, and takes no more
    assert service.rows(VIEWER)[-1].archived
    assert code(lambda: service.set_positions(ADMIN, first, [(account, fund)])) == (
        "E_PORTFOLIO_POSITION"
    )
    service.set_positions(ADMIN, second, [(account, fund)])
    service.set_positions(ADMIN, second, [])
    assert service.free_positions(VIEWER) == [(account, fund)]


def test_what_was_sold_out_stays(book: Book) -> None:
    account = book.account("One")
    fund, gone = book.instrument(price="10"), book.instrument(price="10")
    for i in (fund, gone):
        book.buy(account, i, "10", "100", "2025-01-10")
    book.sell(account, gone, "10", "130", "2025-02-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    book.portfolios.set_positions(ADMIN, pid, [])
    with book.services.factory() as s:
        left = s.scalars(select(m.PortfolioPosition)).all()
    assert [x.instrument_id for x in left] == [gone]


def test_targets_all_empty_or_a_hundred(book: Book) -> None:
    account = book.account("One")
    a, b = book.instrument(price="10"), book.instrument(price="10")
    book.buy(account, a, "10", "100", "2025-01-10")
    service = book.portfolios
    pid = service.create_from_account(ADMIN, account, "Mine")

    def save(*targets: TargetInput) -> None:
        service.set_targets(ADMIN, pid, targets)

    bought = TargetInput(b, D("40"), buy_account_id=account)
    for bad in (
        [TargetInput(a, D("60.01")), bought],
        [TargetInput(a, D("59.99")), bought],
        [TargetInput(a, D(100)), replace(bought, target_pct=None)],
        [TargetInput(a, D(50)), TargetInput(a, D(50))],
    ):
        assert code(lambda bad=bad: save(*bad)) == "E_PORTFOLIO_TARGETS"
    assert code(lambda: save(TargetInput(a, D(60)), TargetInput(b, D(40)))) == (
        "E_PORTFOLIO_BUY_ACCOUNT"
    )
    assert code(lambda: save(TargetInput(a, D(101)))) == "E_PORTFOLIO_VALUE"
    assert code(lambda: save(TargetInput(a, D(100), min_buy=D(-1)))) == "E_PORTFOLIO_VALUE"
    assert code(lambda: save(TargetInput(999, D(100), buy_account_id=account))) == "E_NOT_FOUND"
    assert code(lambda: save(TargetInput(a, D(100), buy_account_id=999))) == "E_NOT_FOUND"
    assert service.plan_inputs(VIEWER, pid)[1] == {}  # nothing by halves

    save(TargetInput(a, D(60), min_buy=D(50)), bought)
    assert service.rows(VIEWER)[0].has_targets
    save(TargetInput(a, None, tax_free_switch=False))
    assert not service.rows(VIEWER)[0].has_targets
    assert service.plan_inputs(VIEWER, pid)[1] == {a: TargetInput(a, None, tax_free_switch=False)}


def test_settings_of_a_portfolio(book: Book) -> None:
    service = book.portfolios
    pid = service.create(ADMIN, PortfolioInput("Mine"))
    service.create(ADMIN, PortfolioInput("Other"))
    changed = PortfolioInput("Mine", D(4), D("0.2"), D(25), D(1))
    service.update(ADMIN, pid, changed)
    assert service.plan_inputs(VIEWER, pid)[0] == changed
    assert code(lambda: service.create(ADMIN, PortfolioInput("Mine"))) == "E_PORTFOLIO_NAME"
    assert code(lambda: service.update(ADMIN, pid, PortfolioInput("Other"))) == "E_PORTFOLIO_NAME"
    for bad in (
        replace(changed, name=""),
        replace(changed, name="x" * 81),
        replace(changed, name="a\u202eb"),
        replace(changed, band_points=D(101)),
        replace(changed, band_ratio=D("1.1")),
        replace(changed, max_sale_cost=D("NaN")),
        replace(changed, price_buffer_pct=D(21)),
        replace(changed, band_points=5.0),  # type: ignore[arg-type]
    ):
        assert code(lambda bad=bad: service.update(ADMIN, pid, bad)) == "E_PORTFOLIO_VALUE"
    assert code(lambda: service.update(ADMIN, pid, replace(changed, reference_id=9))) == (
        "E_NOT_FOUND"
    )
    assert code(lambda: service.detail(VIEWER, 999)) == "E_NOT_FOUND"


def test_references(book: Book) -> None:
    service = book.portfolios
    a, b = book.instrument(price="10"), book.instrument(price="10")
    mix = service.save_reference(ADMIN, ReferenceInput("Mix", {a: D(80), b: D(20)}))
    fixed = service.save_reference(ADMIN, ReferenceInput("Deposit", annual_rate_pct=D(2)))
    pid = service.create(ADMIN, PortfolioInput("Mine", reference_id=mix))
    views = {x.id: x for x in service.references(VIEWER)}
    assert (views[mix].parts, views[mix].annual_rate_pct, views[mix].portfolios) == (
        {a: 80, b: 20},
        None,
        1,
    )
    assert (views[fixed].parts, views[fixed].annual_rate_pct) == ({}, 2)

    for bad in (
        ReferenceInput("Bad"),
        ReferenceInput("Bad", {a: D(99)}),
        ReferenceInput("Bad", {a: D(100)}, D(2)),
        ReferenceInput("Bad", {}),
    ):
        assert code(lambda bad=bad: service.save_reference(ADMIN, bad)) == "E_REFERENCE_PARTS"
    assert code(lambda: service.save_reference(ADMIN, ReferenceInput("Mix", {a: D(100)}))) == (
        "E_REFERENCE_NAME"
    )
    assert code(
        lambda: service.save_reference(ADMIN, ReferenceInput("Bad", annual_rate_pct=D(101)))
    ) == ("E_PORTFOLIO_VALUE")
    assert code(lambda: service.save_reference(ADMIN, ReferenceInput("New", {99: D(100)}))) == (
        "E_NOT_FOUND"
    )

    service.save_reference(ADMIN, ReferenceInput("Mix", {b: D(100)}), mix)
    assert next(x for x in service.references(VIEWER) if x.id == mix).parts == {b: 100}
    service.save_reference(ADMIN, ReferenceInput("Mix", annual_rate_pct=D(3)), mix)
    service.delete_reference(ADMIN, mix)
    assert [x.id for x in service.references(VIEWER)] == [fixed]
    assert service.plan_inputs(VIEWER, pid)[0].reference_id is None


def test_fees_and_yearly_cost(book: Book) -> None:
    service = book.portfolios
    account, fund = book.account("One"), book.instrument(price="10")
    assert service.broker_fee(VIEWER, account) is None
    service.set_broker_fee(ADMIN, account, FeeRule(D(1), D("0.1"), D(4)))
    service.set_broker_fee(ADMIN, account, FeeRule(D(2), D("0.1"), D(4)))
    assert service.broker_fee(VIEWER, account) == FeeRule(D(2), D("0.1"), D(4))
    assert code(lambda: service.set_broker_fee(ADMIN, account, FeeRule(D(-1)))) == (
        "E_PORTFOLIO_VALUE"
    )
    service.set_broker_fee(ADMIN, account, None)
    assert service.broker_fee(VIEWER, account) is None
    assert code(lambda: service.broker_fee(VIEWER, 999)) == "E_NOT_FOUND"

    service.set_annual_cost(ADMIN, fund, D("1.65"))
    with book.services.factory() as s:
        assert s.get_one(m.Instrument, fund).annual_cost_pct == D("1.65")
    assert code(lambda: service.set_annual_cost(ADMIN, fund, D("20.01"))) == "E_PORTFOLIO_VALUE"
    assert code(lambda: service.set_annual_cost(ADMIN, 999, None)) == "E_NOT_FOUND"


def test_audit_without_names_or_amounts(book: Book) -> None:
    account = book.account("One")
    fund = book.instrument(price="10")
    book.buy(account, fund, "10", "100", "2025-01-10")
    service = book.portfolios
    pid = service.create_from_account(ADMIN, account, "Sentinel name")
    service.set_targets(ADMIN, pid, [TargetInput(fund, D(100), min_buy=D("777.77"))])
    service.set_broker_fee(ADMIN, account, FeeRule(D("888.88")))
    service.delete(ADMIN, pid)
    with book.services.factory() as s:
        rows = [
            x
            for x in s.scalars(select(m.AuditLog).order_by(m.AuditLog.id))
            if x.action.startswith(("portfolio", "account_broker"))
        ]
        assert s.scalars(select(m.PortfolioTarget)).all() == []
    assert [x.action for x in rows] == [
        "portfolio.create",
        "portfolio_position.create",
        "portfolio_target.create",
        "account_broker_fee.create",
        "portfolio_position.delete",
        "portfolio_target.delete",
        "portfolio.delete",
    ]
    assert {x.actor_id for x in rows} == {"1"}
    text = json.dumps([x.detail for x in rows])
    assert not any(secret in text for secret in ("Sentinel", "777", "888"))


READS: dict[str, Callable[[PortfolioService, Any], object]] = {
    "rows": lambda p, who: p.rows(who),
    "proposals": lambda p, who: p.proposals(who),
    "plan_inputs": lambda p, who: p.plan_inputs(who, 1),
    "detail": lambda p, who: p.detail(who, 1),
    "free_positions": lambda p, who: p.free_positions(who),
    "references": lambda p, who: p.references(who),
    "broker_fee": lambda p, who: p.broker_fee(who, 1),
}
WRITES: dict[str, Callable[[PortfolioService, Any], object]] = {
    "create": lambda p, who: p.create(who, PortfolioInput("x")),
    "create_from_account": lambda p, who: p.create_from_account(who, 1, "x"),
    "update": lambda p, who: p.update(who, 1, PortfolioInput("x")),
    "archive": lambda p, who: p.archive(who, 1, True),
    "delete": lambda p, who: p.delete(who, 1),
    "set_positions": lambda p, who: p.set_positions(who, 1, []),
    "set_targets": lambda p, who: p.set_targets(who, 1, []),
    "save_reference": lambda p, who: p.save_reference(who, ReferenceInput("x")),
    "delete_reference": lambda p, who: p.delete_reference(who, 1),
    "set_broker_fee": lambda p, who: p.set_broker_fee(who, 1, None),
    "set_annual_cost": lambda p, who: p.set_annual_cost(who, 1, None),
}


def test_who_can(book: Book) -> None:
    public = {x for x in vars(PortfolioService) if not x.startswith("_")}
    assert public == READS.keys() | WRITES.keys()
    for call in [*READS.values(), *WRITES.values()]:
        with pytest.raises(PermissionError):
            call(book.portfolios, GUEST)
    for call in WRITES.values():
        with pytest.raises(PermissionError):
            call(book.portfolios, VIEWER)
