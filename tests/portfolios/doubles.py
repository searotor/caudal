"""Stand-ins for the services of the portfolios, with invented data and the figures of the
examples of SPEC 16.4.4 and 16.4.5. They answer with the dataclasses of the contracts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

from app.core.calc.allocation import (
    BuyLine,
    BuyPlan,
    Deviation,
    FeeRule,
    RebalancePlan,
    Switch,
)
from app.core.calc.drawdown import Fall
from app.core.calc.sale import LossUse, SaleOutcome
from app.portfolios.planning import (
    BuyReport,
    PriceUsed,
    RebalanceReport,
    Repurchase,
    SaleLine,
    SaleOption,
    SaleReport,
    YearRealized,
)
from app.portfolios.service import (
    GroupTotal,
    PortfolioDetail,
    PortfolioError,
    PortfolioInput,
    PortfolioRow,
    PositionView,
    Proposal,
    ReferenceView,
    TargetInput,
)
from app.portfolios.types import (
    ComparisonPoint,
    ComparisonReport,
    ConcentrationReport,
    CostLine,
    CostProjection,
    CostReport,
    FallsReport,
    IndexPoint,
    Missing,
    ResultLine,
    ResultReport,
    ReviewLine,
    WeightLine,
)
from tests.api.conftest import Harness

PRICE = PriceUsed(date(2026, 1, 14), None, False)


class World:
    """Invented accounts and instruments in the database, so that the pages can name them."""

    def __init__(self, h: Harness) -> None:
        def post(path: str, body: dict[str, Any]) -> int:
            r = h.call(
                "admin", "POST", path, json_body=body, headers={"Accept": "application/json"}
            )
            assert r.status_code == 201, (path, r.text)
            return int(r.json()["id"])

        bank = post("/institutions", {"name": "Invented Broker"})
        self.funds, self.broker = (
            post(
                "/accounts",
                {"institution_id": bank, "name": name, "currency": "EUR", "type": kind},
            )
            for name, kind in (
                ("Invented fund account", "fund_account"),
                ("Invented securities account", "brokerage"),
            )
        )
        self.a, self.b, self.c, self.d = (
            post(
                "/instruments",
                {
                    "name": name,
                    "other_code": name[-1],
                    "kind": kind,
                    "asset_class": "equity",
                    "currency": "EUR",
                    "pricing": "manual",
                },
            )
            for name, kind in (
                ("Invented Fund A", "fund"),
                ("Invented Fund B", "fund"),
                ("Invented ETF C", "etf"),
                ("Invented Fund D", "fund"),
            )
        )


class Portfolios:
    def __init__(self, world: World) -> None:
        self.w = world
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.tax_free: bool | None = None
        self.missing: tuple[Missing, ...] = ()

    def _record(self, name: str, *args: Any) -> None:
        self.calls.append((name, args))

    def rows(self, actor: Any) -> list[PortfolioRow]:
        return [PortfolioRow(1, "Invented long term", False, 4, D("10000"), D("9000"), True)]

    def proposals(self, actor: Any) -> list[Proposal]:
        return [Proposal(self.w.broker, 2)]

    def references(self, actor: Any) -> list[ReferenceView]:
        return [ReferenceView(7, "Invented mix", {self.w.a: D(60), self.w.b: D(40)}, None, 1)]

    def free_positions(self, actor: Any) -> list[tuple[int, int]]:
        return [(self.w.broker, self.w.a)]

    def broker_fee(self, actor: Any, account_id: int) -> FeeRule | None:
        return FeeRule(D(3), D("0.1"), D(5)) if account_id == self.w.broker else None

    def plan_inputs(
        self, actor: Any, portfolio_id: int
    ) -> tuple[PortfolioInput, dict[int, TargetInput]]:
        detail = self.detail(actor, portfolio_id)
        return detail.settings, dict(detail.targets)

    def detail(self, actor: Any, portfolio_id: int) -> PortfolioDetail:
        if portfolio_id != 1:
            raise PortfolioError("E_NOT_FOUND")
        w = self.w
        held = [
            (w.funds, w.a, "fund", "funds", "400", "5200", "4800", "52"),
            (w.funds, w.b, "fund", "funds", "200", "2300", "2400", "23"),
            (w.broker, w.c, "etf", "listed", "24", "1500", "1200", "15"),
            (w.funds, w.d, "fund", "funds", "100", "1000", "900", "10"),
        ]
        positions = [
            PositionView(a, i, k, g, D(u), D(v), D(c), PRICE.price_on, D(p))  # type: ignore[arg-type]
            for a, i, k, g, u, v, c, p in held
        ]
        return PortfolioDetail(
            1,
            PortfolioInput("Invented long term", reference_id=7),
            False,
            None,
            D("10000"),
            D("9300"),
            D("700"),
            D("0.0512"),
            D("0.0433"),
            positions,
            [
                GroupTotal("funds", D("8500"), D("8100"), D(85)),
                GroupTotal("listed", D("1500"), D("1200"), D(15)),
            ],
            {i: TargetInput(i, D(t)) for i, t in ((w.a, 50), (w.b, 20), (w.c, 20), (w.d, 10))},
            [(date(2025, 1, 2), D("8000"), D("8000")), (date(2026, 1, 14), D("10000"), D("9300"))],
            self.missing,
        )

    def create(self, actor: Any, data: PortfolioInput) -> int:
        self._record("create", data)
        if data.name == "taken":
            raise PortfolioError("E_PORTFOLIO_NAME")
        return 2

    def create_from_account(self, actor: Any, account_id: int, name: str) -> int:
        self._record("create_from_account", account_id, name)
        return 3

    def __getattr__(self, name: str) -> Any:
        if name not in {
            "update", "archive", "delete", "set_positions", "set_targets", "set_broker_fee",
            "save_reference", "delete_reference",
        }:  # fmt: skip
            raise AttributeError(name)

        def write(actor: Any, *args: Any) -> int:
            self._record(name, *args)
            return 9

        return write


class Planning:
    def __init__(self, world: World) -> None:
        self.w = world
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.tax: D | None = None
        self.sold_with_loss: tuple[int, ...] = ()
        self.no_fee: tuple[int, ...] = ()
        self.contribution: D | None = None  # of the next one, to be within the margin
        self.prior: D = D(0)  # of the losses of earlier years used by the line with a loss

    def buy(self, actor: Any, portfolio_id: int, cash: D) -> BuyReport:
        """The table of SPEC 16.4.4."""
        self.calls.append(("buy", (portfolio_id, cash)))
        w = self.w
        lines = [
            BuyLine(w.a, w.funds, D("813.75"), D(0), None, None, D("6013.75"), D(52), D("50.11")),
            BuyLine(w.b, w.funds, D("105.50"), D(0), None, None, D("2405.50"), D(23), D("20.05")),
            BuyLine(
                w.c, w.broker, D("875.00"), D(3), D(14), D("62.50"), D("2375.00"), D(15),
                D("19.79"), fee_is_large=False,
            ),
            BuyLine(w.d, w.funds, D("202.75"), D(0), None, None, D("1202.75"), D(10), D("10.02")),
        ]  # fmt: skip
        plan = BuyPlan(cash, lines, D(3), D(0))
        return BuyReport(portfolio_id, plan, {i: PRICE for i in (w.a, w.b, w.c, w.d)},
                         self.sold_with_loss, self.no_fee)  # fmt: skip

    def rebalance(self, actor: Any, portfolio_id: int, *, with_sales: bool = False) -> Any:
        """The example of SPEC 16.4.5."""
        self.calls.append(("rebalance", (portfolio_id, with_sales)))
        w = self.w

        def dev(i: int, value: str, pct: str, target: int, band: str, out: bool) -> Deviation:
            return Deviation(i, D(value), D(pct), D(target), D(band), out)

        before = [
            dev(w.a, "7000", "70", 50, "5", True),
            dev(w.b, "1000", "10", 20, "5", True),
            dev(w.c, "1500", "15", 20, "5", False),
            dev(w.d, "500", "5", 10, "2.5", True),
        ]
        plan = RebalancePlan(
            before,
            self.contribution,
            [
                Switch(w.a, w.funds, w.b, w.funds, D("1125.00")),
                Switch(w.a, w.funds, w.d, w.funds, D("562.50")),
            ],
            [dev(w.c, "1500", "15", 20, "5", False)],
            [w.c],
        )
        outcome = SaleOutcome(D(8), D("500"), D("380"), D("120"), [])
        tax = None if self.tax is None else (D("120") * self.tax / 100)
        cost = None if tax is None else tax + D(6)
        together = SaleOutcome(D(8), D("500"), D("350"), D("150"), [])
        option = SaleOption(
            w.broker, w.c, D("500"), outcome, together, D("10.4"), tax, D(3), D(3), cost, False
        )
        return RebalanceReport(
            portfolio_id,
            plan,
            [option] if with_sales else [],
            {w.a: PRICE, w.c: PRICE},
            False,
            self.sold_with_loss,
            self.no_fee,
        )

    def sale(self, actor: Any, scope: Any, amount: D) -> SaleReport:
        self.calls.append(("sale", (scope, amount)))
        w = self.w
        own = SaleOutcome(D(10), D("300"), D("200"), D("100"), [])
        all_accounts = SaleOutcome(D(10), D("300"), D("100"), D("200"), [])
        loss = SaleOutcome(D(5), D("300"), D("340"), D("-40"), [])
        tax = None if self.tax is None else (D("200") * self.tax / 100)

        def year(gains: str, losses: str) -> YearRealized:
            return YearRealized(2026, D(gains), D(losses), D("400"))

        lines = [
            SaleLine(w.funds, w.b, D("2300"), loss, None, D(0), None, year("300", "40"),
                     [Repurchase(w.funds, date(2025, 12, 1), 2)]),
            SaleLine(w.funds, w.a, D("5200"), own, all_accounts, D(0), tax, year("500", "0")),
            SaleLine(w.funds, w.d, D("100"), None, None, D(0), None),
        ]  # fmt: skip
        return SaleReport(
            scope,
            amount,
            lines,
            YearRealized(2026, D("300"), D("0"), D("400")),
            {(w.funds, w.b): LossUse(D("40"), D(0), D(0), self.prior, D(0), D(0))},
            {w.a: PRICE, w.b: PRICE},
            self.no_fee,
        )


class Analysis:
    def __init__(self, world: World) -> None:
        self.w = world
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.missing: tuple[Missing, ...] = ()
        self.estimated: frozenset[tuple[int, int]] = frozenset()
        self.paying: tuple[int, ...] = ()
        self.lines: list[ReviewLine] = []

    def distributing(self, actor: Any, reference_id: int) -> tuple[int, ...]:
        return self.paying

    def review(self, actor: Any, scope: Any) -> list[ReviewLine]:
        return self.lines

    def costs(self, actor: Any, scope: Any, return_pct: D | None = None) -> CostReport:
        w = self.w
        lines = [
            CostLine(w.funds, w.a, D("5200"), D("1.45"), D("75.40"), D(0)),
            CostLine(w.funds, w.b, D("2300"), D("0.20"), D("4.60"), D(0)),
            CostLine(w.broker, w.c, D("1500"), D("0.07"), D("1.05"), D("6")),
        ]
        ahead = CostProjection(D(5), 10, D("14300"), D("14890"))
        return CostReport(
            scope, date(2026, 1, 15), lines, D("24"), D("81.05"), D("30"), D("1.23"),
            None if return_pct is None else ahead,
        )  # fmt: skip

    def falls(self, actor: Any, scope: Any, start: date, end: date, drop: D) -> FallsReport:
        points = [
            IndexPoint(date(2025, 1, 2), D(1), D(0)),
            IndexPoint(date(2025, 5, 23), D("0.79"), D("-21")),
            IndexPoint(date(2025, 9, 16), D("1.02"), D(0)),
        ]
        worst = Fall(D("-21"), date(2025, 2, 22), date(2025, 5, 23), date(2025, 9, 16))
        return FallsReport(
            scope, start, end, D("10000"), D("8000"), worst, D("2100"), D("-3.4"),
            date(2025, 12, 1), drop, D("8000") * drop / 100, points,
        )  # fmt: skip

    def concentration(self, actor: Any, scope: Any) -> ConcentrationReport:
        def weights(*pairs: tuple[str, str]) -> list[WeightLine]:
            return [WeightLine(k, D(v) * 100, D(v), D(v) > 40) for k, v in pairs]

        w = self.w
        return ConcentrationReport(
            scope,
            date(2026, 1, 15),
            D("10000"),
            D(40),
            weights((str(w.a), "52"), (str(w.b), "23"), (str(w.c), "15"), (str(w.d), "10")),
            [],
            weights(("equity", "80"), ("fixed_income", "20")),
            weights(("EUR", "85"), ("USD", "15")),
            D("100000"),
            [],
        )

    def estimated_positions(self, actor: Any, scope: Any) -> frozenset[tuple[int, int]]:
        return self.estimated

    def result(self, actor: Any, scope: Any, start: date, end: date) -> ResultReport:
        self.calls.append(("result", (scope, start, end)))
        w = self.w

        def line(i: int, gain: str, currency: str) -> ResultLine:
            return ResultLine(
                w.funds, i, D("1000"), D("1000") + D(gain), D(0), D(0), D(0), D(gain),
                D(currency), D(gain) - D(currency), D("0.05"), None,
            )  # fmt: skip

        lines = [line(w.a, "547.83", "0"), line(w.b, "20", "0"), line(w.d, "-96.20", "-41")]
        return ResultReport(
            scope, start, end, lines, D("10"), D("461.63"), D("0.063"), D("0.05"), self.missing
        )

    def comparison(
        self, actor: Any, scope: Any, reference_id: int, start: date, end: date
    ) -> ComparisonReport:
        self.calls.append(("comparison", (scope, reference_id, start, end)))
        if self.missing:
            return ComparisonReport(scope, reference_id, start, end, None, missing=self.missing)
        return ComparisonReport(
            scope,
            reference_id,
            start,
            end,
            None,
            D("1390"),
            D("1495"),
            D("0.063"),
            D("0.096"),
            Fall(D("-21.1"), date(2025, 2, 22), date(2025, 5, 23), date(2025, 9, 16)),
            None,
            [ComparisonPoint(start, D(1000), D(1000)), ComparisonPoint(end, D(1390), D(1495))],
        )


def install(h: Harness) -> tuple[World, Portfolios, Planning, Analysis]:
    world = World(h)
    services = h.services
    services.portfolios = Portfolios(world)  # type: ignore[assignment]
    services.planning = Planning(world)  # type: ignore[assignment]
    services.analysis = Analysis(world)  # type: ignore[assignment]
    return world, services.portfolios, services.planning, services.analysis  # type: ignore[return-value]
