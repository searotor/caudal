"""The reports Result and Comparison over a small invented database (SPEC 16.4.3)."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import Engine
from app.core.calc.fx_gaps import tolerant_calculator
from app.core.types import Actor, Role
from app.core.types import MovementType as T
from app.db import models as m
from app.db.audit import acting_as
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.db.repository import SqlLedgerRepository
from app.portfolios import analysis as module
from app.portfolios.analysis import PortfolioAnalysis
from app.portfolios.planning import PlanningService
from app.portfolios.service import PortfolioError, PortfolioService
from app.portfolios.types import Missing, ReportScope

ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
VIEWER = Actor(kind="user", id="2", role=Role.VIEWER)
GUEST = Actor(kind="user", id="3", role=Role.GUEST)
D = Decimal
ALL = ReportScope("all")
TODAY = date(2025, 12, 31)
YEAR = date(2025, 1, 1), TODAY
FUNDS, BROKER, DOLLARS = 1, 2, 3  # accounts
WORLD, BONDS, SHARE, BARE = 1, 2, 3, 4  # instruments
MIX, FIXED, OLD, EMPTY = 1, 2, 3, 4  # references


@dataclass(frozen=True)
class Home:
    factory: sessionmaker[Session]
    analysis: PortfolioAnalysis


def _move(s: Session, account: int, kind: T, on: str, amount: str, **more: Any) -> m.Movement:
    units = more.pop("units", None)
    row = m.Movement(
        account_id=account, type=kind, trade_date=date.fromisoformat(on), seq=0, amount=D(amount),
        units=None if units is None else D(units),
        **{"currency": "EUR", "origin": m.MovementOrigin.MANUAL, **more},
    )  # fmt: skip
    s.add(row)
    s.flush()
    return row


def _fill(s: Session) -> None:
    """Funds account, shared 60/40: 100 u of World at 10 in 2024 and 50 u more at 12 in March,
    20 u of Bonds at 50; custody of 9. Broker, of another entity and only of the first holder: 10
    shares at 20, a dividend of 15; custody of 4. Everything is 10 % up at the end but Bonds."""
    s.add_all([m.Institution(id=1, name="Gestora Figurada"), m.Institution(id=2, name="Corredor")])
    s.add_all([
        m.Holder(id=1, display_name="Persona Uno", sensor_slug="uno"),
        m.Holder(id=2, display_name="Persona Dos", sensor_slug="dos"),
        m.Holder(id=3, display_name="Persona Tres", sensor_slug="tres"),
    ])  # fmt: skip
    for i, (kind, currency) in enumerate(
        (("fund", "EUR"), ("fund", "EUR"), ("stock", "EUR"), ("fund", "EUR"), ("stock", "USD")), 1
    ):
        s.add(m.Instrument(id=i, name=f"Inventado {i}", other_code=f"INV{i}", kind=kind,
                           asset_class="equity", currency=currency))  # fmt: skip
    s.flush()
    for i, institution, kind in ((FUNDS, 1, "fund_account"), (BROKER, 2, "brokerage"),
                                 (DOLLARS, 2, "brokerage")):  # fmt: skip
        s.add(m.Account(id=i, institution_id=institution, name=f"Cuenta {i}",
                        type=m.AccountType(kind), currency="EUR", cash_tracking=False,
                        counts_as_liquidity=False))  # fmt: skip
    s.flush()
    for account, holder, share in ((FUNDS, 1, 60), (FUNDS, 2, 40), (BROKER, 1, 100),
                                   (DOLLARS, 3, 100)):  # fmt: skip
        s.add(m.AccountHolder(account_id=account, holder_id=holder, share_pct=D(share)))
    for instrument, on, price in (
        (WORLD, "2024-06-03", "10"), (WORLD, "2024-12-31", "11"), (WORLD, "2025-03-03", "12"),
        (WORLD, "2025-12-31", "13.2"), (BONDS, "2024-06-03", "50"),
        (BONDS, "2024-12-31", "50"), (BONDS, "2025-02-28", "50"),
        (BONDS, "2025-12-31", "50"), (SHARE, "2025-05-05", "20"), (SHARE, "2025-12-31", "22"),
    ):  # fmt: skip
        _price(s, instrument, on, price)
    _move(s, FUNDS, T.BUY, "2024-06-03", "-1000", instrument_id=WORLD, units="100")
    _move(s, FUNDS, T.BUY, "2024-06-03", "-1000", instrument_id=BONDS, units="20")
    _move(s, FUNDS, T.BUY, "2025-03-03", "-600", instrument_id=WORLD, units="50")
    _move(s, FUNDS, T.FEE, "2025-06-30", "-9")
    _move(s, BROKER, T.BUY, "2025-05-05", "-200", instrument_id=SHARE, units="10")
    _move(s, BROKER, T.DIVIDEND, "2025-12-31", "15", instrument_id=SHARE)
    _move(s, BROKER, T.FEE, "2025-06-30", "-4")
    s.add_all([
        m.Portfolio(id=1, name="Solo Mundo"), m.Portfolio(id=2, name="Vacia"),
        m.Reference(id=MIX, name="Mezcla", kind=m.ReferenceKind.MIX),
        m.Reference(id=FIXED, name="Fijo", kind=m.ReferenceKind.FIXED, annual_rate_pct=D(10)),
        m.Reference(id=OLD, name="Sin precios", kind=m.ReferenceKind.MIX),
        m.Reference(id=EMPTY, name="Sin partes", kind=m.ReferenceKind.MIX),
    ])  # fmt: skip
    s.flush()
    s.add_all([
        m.PortfolioPosition(portfolio_id=1, account_id=FUNDS, instrument_id=WORLD),
        m.ReferencePart(reference_id=MIX, instrument_id=BONDS, weight_pct=D(100)),
        m.ReferencePart(reference_id=OLD, instrument_id=BARE, weight_pct=D(50)),
        m.ReferencePart(reference_id=OLD, instrument_id=SHARE, weight_pct=D(50)),
    ])  # fmt: skip


def _price(s: Session, instrument: int, on: str, price: str) -> None:
    s.add(m.Price(instrument_id=instrument, on_date=date.fromisoformat(on), price=D(price),
                  currency="EUR", source=m.PriceSourceKind.MANUAL,
                  fetched_at="2026-01-01T00:00:00.000Z"))  # fmt: skip


@pytest.fixture(scope="module")
def filled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("analysis") / "caudal.db"
    db = create_db_engine(path)
    upgrade_to_head(db)
    with acting_as(ADMIN), make_session_factory(db).begin() as s:
        _fill(s)
    db.dispose()
    return path


@pytest.fixture
def home(filled: Path, tmp_path: Path) -> Iterator[Home]:
    shutil.copy(filled, tmp_path / "caudal.db")
    db = create_db_engine(tmp_path / "caudal.db")
    factory = make_session_factory(db)

    def engine(_actor: Actor) -> Engine:
        ledger, calc, gaps = tolerant_calculator(SqlLedgerRepository(factory).load(TODAY))
        return Engine(TODAY, ledger, calc, gaps)

    planning = PlanningService(factory, engine, PortfolioService(factory, engine), lambda: TODAY)
    yield Home(factory, PortfolioAnalysis(factory, engine, planning))
    db.dispose()


def _write(home: Home, change: Callable[[Session], object]) -> None:
    with acting_as(ADMIN), home.factory.begin() as s:
        change(s)


# ------------------------------------------------------------------ result


def test_the_result_of_everything(home: Home) -> None:
    """World: 150 x 13.2 - 100 x 11 - 600 = 280. Share: 220 - 200 + 15 = 35. Bonds: 0.
    315 - 13 of custody = 302."""
    report = home.analysis.result(VIEWER, ALL, *YEAR)
    assert [(x.account_id, x.instrument_id, x.gain) for x in report.lines] == [
        (FUNDS, WORLD, 280), (BROKER, SHARE, 35), (FUNDS, BONDS, 0),
    ]  # fmt: skip
    share = report.lines[1]
    assert [share.inflow, share.outflow, share.income] == [200, 15, 15]
    assert [report.unassigned_fees, report.total] == [13, 302]
    assert report.missing == ()
    assert report.twr is not None
    assert report.twr > 0
    assert report.xirr is not None
    assert report.xirr > 0


@pytest.mark.parametrize(
    ("scope", "gains", "fees"),
    [
        (ReportScope("holder", 1), [168, 35, 0], "9.4"),  # 60 % of 280 and of 9, and all of 4
        (ReportScope("holder", 2), [112, 0], "3.6"),
        (ReportScope("institution", 2), [35], "4"),
        (ReportScope("portfolio", 1), [280], "0"),  # the account has other positions
        (ReportScope("portfolio", 2), [], "0"),
        (ReportScope("holder", 3), [], "0"),
    ],
)
def test_the_result_of_each_scope(
    home: Home, scope: ReportScope, gains: list[int], fees: str
) -> None:
    report = home.analysis.result(VIEWER, scope, *YEAR)
    assert [x.gain for x in report.lines] == gains
    assert report.unassigned_fees == D(fees)
    assert report.total == sum(gains) - D(fees)


def test_a_dividend_of_what_the_account_never_held_counts(home: Home) -> None:
    """The world fund is only in the other account: its 7 at the broker are a line there."""
    _write(
        home, lambda s: s.add(_move(s, BROKER, T.DIVIDEND, "2025-06-03", "7", instrument_id=WORLD))
    )
    report = home.analysis.result(VIEWER, ALL, *YEAR)
    assert {(x.account_id, x.instrument_id): x.gain for x in report.lines}[(BROKER, WORLD)] == 7
    assert report.total == 309


def test_a_portfolio_with_the_whole_account_has_its_fees(home: Home) -> None:
    _write(home, lambda s: s.add(
        m.PortfolioPosition(portfolio_id=1, account_id=FUNDS, instrument_id=BONDS)))  # fmt: skip
    assert home.analysis.result(VIEWER, ReportScope("portfolio", 1), *YEAR).unassigned_fees == 9


def test_a_period_before_everything_is_empty(home: Home) -> None:
    report = home.analysis.result(VIEWER, ALL, date(2020, 1, 1), date(2020, 12, 31))
    assert (report.lines, report.twr, report.missing) == ((), None, ())
    assert report.total == 0


def test_a_position_without_a_price_has_no_figure_and_says_which(home: Home) -> None:
    _write(home, lambda s: _move(
        s, FUNDS, T.BUY, "2025-04-01", "-100", instrument_id=BARE, units="10"))  # fmt: skip
    report = home.analysis.result(VIEWER, ALL, *YEAR)
    assert report.missing == (Missing("price", BARE, FUNDS, TODAY),)
    assert BARE not in {x.instrument_id for x in report.lines}
    assert report.total == 302


def test_an_account_without_an_exchange_rate_is_said_in_its_scopes(home: Home) -> None:
    _write(home, lambda s: _move(
        s, DOLLARS, T.BUY, "2025-04-01", "-100", instrument_id=5, units="10", currency="USD"
    ))  # fmt: skip
    gone = (Missing("fx", account_id=DOLLARS, on=date(2025, 4, 1)),)
    for scope in (ALL, ReportScope("holder", 3), ReportScope("institution", 2)):
        assert home.analysis.result(VIEWER, scope, *YEAR).missing == gone
    for scope in (ReportScope("holder", 1), ReportScope("portfolio", 1)):
        assert home.analysis.result(VIEWER, scope, *YEAR).missing == ()
    _write(home, lambda s: s.add(
        m.PortfolioPosition(portfolio_id=2, account_id=DOLLARS, instrument_id=5)))  # fmt: skip
    assert home.analysis.result(VIEWER, ReportScope("portfolio", 2), *YEAR).missing == gone


def test_positions_opened_with_an_estimated_cost(home: Home) -> None:
    assert home.analysis.estimated_positions(VIEWER, ALL) == frozenset()

    def opening(s: Session) -> None:
        _move(s, FUNDS, T.ADJUSTMENT, "2025-04-01", "0", instrument_id=BONDS, units="1",
              cost_override=D(50), cost_estimated=True,
              reconciliation_kind="opening", origin=m.MovementOrigin.RECONCILIATION)  # fmt: skip

    _write(home, opening)
    assert home.analysis.estimated_positions(VIEWER, ALL) == {(FUNDS, BONDS)}
    assert home.analysis.estimated_positions(VIEWER, ReportScope("portfolio", 1)) == frozenset()


def test_a_second_visit_computes_nothing_until_something_is_written(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[int] = []
    real = module.attribute
    monkeypatch.setattr(module, "attribute", lambda *a: (runs.append(1), real(*a))[1])
    first = home.analysis.result(VIEWER, ALL, *YEAR)
    assert home.analysis.result(VIEWER, ALL, *YEAR) is first
    assert len(runs) == 1
    _write(home, lambda s: s.execute(
        update(m.Movement).where(m.Movement.type == T.DIVIDEND).values(amount=D(25))))  # fmt: skip
    assert home.analysis.result(VIEWER, ALL, *YEAR).total == 312


# ------------------------------------------------------------------ comparison


def test_the_comparison_with_a_mix(home: Home) -> None:
    """World was worth 1100 and 600 more go in: in Bonds, always at 50, they are still 1700."""
    scope = ReportScope("portfolio", 1)
    report = home.analysis.comparison(VIEWER, scope, MIX, *YEAR)
    assert report.missing == ()
    assert [report.value_end, report.reference_end] == [1980, 1700]
    assert report.reference_twr == 0
    assert report.twr is not None
    assert report.twr > 0
    assert (report.worst, report.reference_worst, report.compared_until) == (None, None, None)
    assert (report.points[0].on, report.points[-1].on) == (date(2024, 12, 31), TODAY)
    assert len(report.points) == 366


def test_the_comparison_with_a_fixed_rate(home: Home) -> None:
    """200 at 10 % from 5 May, less the 15 of the last day: 240 days."""
    report = home.analysis.comparison(VIEWER, ReportScope("institution", 2), FIXED, *YEAR)
    assert report.points[0].on == date(2025, 5, 5)
    assert report.reference_end is not None
    expected = 200 * D("1.1") ** (D(240) / D(365)) - 15
    assert abs(report.reference_end - expected) < D("1e-15")


def test_what_the_reference_lacks_is_said_and_there_are_no_figures(home: Home) -> None:
    scope = ReportScope("portfolio", 1)
    report = home.analysis.comparison(VIEWER, scope, OLD, *YEAR)
    assert report.missing == (
        Missing("price", SHARE, on=date(2024, 12, 31)),
        Missing("price", BARE, on=date(2024, 12, 31)),
    )
    assert (report.value_end, report.points) == (None, ())
    nothing = home.analysis.comparison(VIEWER, scope, EMPTY, *YEAR)
    assert nothing.missing == (Missing("reference"),)


def test_a_portfolio_that_is_not_known_is_not_compared(home: Home) -> None:
    _write(home, lambda s: _move(
        s, FUNDS, T.BUY, "2025-04-01", "-100", instrument_id=BARE, units="10"))  # fmt: skip
    report = home.analysis.comparison(VIEWER, ALL, MIX, *YEAR)
    assert report.missing == (Missing("price", BARE, FUNDS, TODAY),)
    assert report.value_end is None


def test_nothing_to_compare(home: Home) -> None:
    report = home.analysis.comparison(VIEWER, ReportScope("portfolio", 2), MIX, *YEAR)
    assert (report.value_end, report.points, report.missing) == (None, (), ())


def test_an_instrument_of_the_reference_that_pays_dividends(home: Home) -> None:
    assert home.analysis.distributing(VIEWER, OLD) == (SHARE,)
    assert home.analysis.distributing(VIEWER, MIX) == ()


# ------------------------------------------------------------------ who and what may be asked


def test_a_guest_reads_nothing(home: Home) -> None:
    a = home.analysis
    for ask in (
        lambda: a.result(GUEST, ALL, *YEAR),
        lambda: a.comparison(GUEST, ALL, MIX, *YEAR),
        lambda: a.estimated_positions(GUEST, ALL),
        lambda: a.distributing(GUEST, MIX),
    ):
        with pytest.raises(PermissionError):
            ask()


def test_what_does_not_exist_or_has_no_sense_is_refused(home: Home) -> None:
    a = home.analysis
    for scope in (ReportScope("portfolio", 99), ReportScope("holder", 99),
                  ReportScope("institution", 99), ReportScope("holder")):  # fmt: skip
        with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
            a.result(VIEWER, scope, *YEAR)
        with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
            a.estimated_positions(VIEWER, scope)
    for ask in (lambda: a.comparison(VIEWER, ALL, 99, *YEAR), lambda: a.distributing(VIEWER, 99)):
        with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
            ask()
    for start, end in ((TODAY, date(2025, 1, 1)), (TODAY, date(2026, 1, 1))):
        with pytest.raises(PortfolioError, match="E_PORTFOLIO_VALUE"):
            a.result(VIEWER, ALL, start, end)


def test_too_many_positions_are_refused(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "POSITIONS_SCOPE_MAX", 2)
    with pytest.raises(PortfolioError, match="E_PORTFOLIO_SCOPE_LIMIT"):
        home.analysis.result(VIEWER, ALL, *YEAR)
