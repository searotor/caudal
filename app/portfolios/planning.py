"""Buying, rebalancing and selling, worked out and never done (SPEC 16.4.4 to 16.4.6): the prices,
lots, holders and settings of the user joined with the calculations. Nothing is written.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import HOUSEHOLD, Engine
from app.core.calc.allocation import (
    CENTS,
    AllocPosition,
    AllocRules,
    BuyPlan,
    FeeRule,
    Holders,
    PositionPart,
    RebalancePlan,
    buy_plan,
    order_fee,
    rebalance_plan,
)
from app.core.calc.cashflow import add_months
from app.core.calc.flags import CalcError, Flag
from app.core.calc.model import FxMissing, Lot
from app.core.calc.numeric import HUNDRED, ONE, UNITS_SCALE, ZERO, calc_context, q
from app.core.calc.sale import LossUse, SaleOutcome, merged_lots, offset_losses, simulate_sale
from app.core.roles import require_viewer
from app.core.types import Actor, Money, MovementType, Pct, Price, Scope, ScopeKind, Units
from app.db import models as m
from app.db.generation_cache import GenerationCache
from app.portfolios.scopes import positions_in
from app.portfolios.service import (
    GROUP_OF,
    Held,
    PortfolioError,
    PortfolioInput,
    PortfolioService,
    Position,
    TargetInput,
    held_today,
    left_out,
)
from app.portfolios.settings import PortfolioSettings, portfolio_settings
from app.portfolios.types import Missing, ReportScope

SPAIN: Final = "ES"
MAX_SALES: Final = 25  # positions whose reduction is worked out: each one shares its money out
MAX_AMOUNT: Final = Decimal(10**11)
PRIOR_YEARS: Final = 4  # a loss waits for the next four years


@dataclass(frozen=True)
class PriceUsed:
    """The price of the last day there is, and the exchange rate if it is in another currency."""

    price_on: date
    fx_on: date | None
    stale: bool  # older than `stale_price_days`


@dataclass(frozen=True)
class BuyReport:
    portfolio_id: int
    plan: BuyPlan | None  # None with something in `missing`
    prices: Mapping[int, PriceUsed]
    # Sold with a loss inside the repurchase window: buying it now may stop the loss counting
    sold_with_loss: Sequence[int] = ()
    no_fee: Sequence[int] = ()  # accounts of its orders without a fee written: counted as 0
    missing: Sequence[Missing] = ()


@dataclass(frozen=True)
class Repurchase:
    """A purchase, or what came by a switch, near a sale with a loss."""

    account_id: int
    on: date
    months: int  # the window it falls in


@dataclass(frozen=True)
class YearRealized:
    """Of the holder of the scope, or else of the whole household: the tax does not look at
    portfolios or institutions. Without pension plans."""

    year: int
    gains: Money
    losses: Money  # positive
    income: Money  # interest and dividends, before taxes and fees


@dataclass(frozen=True)
class SaleLine:
    """Receiving the amount from one position, the fee already taken off. In whole units, the
    fewest that give it. `outcome` is None when there is not enough. In the report of a holder,
    all is their share."""

    account_id: int
    instrument_id: int
    available: Money  # its value, before the fee
    outcome: SaleOutcome | None  # the order of this account, as Caudal keeps it
    # The order of all the accounts of the same holders; None when there is only one
    outcome_all_accounts: SaleOutcome | None
    fee: Money
    tax: Money | None  # of the larger gain; None: no percentage written, or no gain known
    year_after: YearRealized | None = None  # with the larger gain; None without an outcome
    repurchases: Sequence[Repurchase] = ()
    pension_plan: bool = False  # left out of the simulation


@dataclass(frozen=True)
class SaleReport:
    scope: ReportScope
    amount: Money
    lines: Sequence[SaleLine]  # the smallest gain first
    year: YearRealized
    # Only Spain, with the common regime confirmed: line -> how its loss would be used
    loss_use: Mapping[tuple[int, int], LossUse]
    prices: Mapping[int, PriceUsed]
    no_fee: Sequence[int] = ()  # as in BuyReport
    missing: Sequence[Missing] = ()


@dataclass(frozen=True)
class SaleOption:
    """Leaving as it is what can only be sold, or selling what is over its target."""

    account_id: int
    instrument_id: int
    amount: Money  # what is sold, before the fee
    outcome: SaleOutcome
    outcome_all_accounts: SaleOutcome | None  # as in SaleLine
    pct_after: Pct  # of the instrument in the portfolio, with all its options done
    tax: Money | None  # None: no percentage written, or no gain known
    sale_fee: Money
    next_buy_fee: Money  # of buying the rest of the portfolio with what is received
    cost: Money | None  # tax and both fees; None: it is not known
    proposed: bool  # known and up to `max_sale_cost`


@dataclass(frozen=True)
class RebalanceReport:
    portfolio_id: int
    plan: RebalancePlan | None
    sales: Sequence[SaleOption]  # only when asked for
    prices: Mapping[int, PriceUsed]
    taxed_switches: bool  # the country has no switches without tax: they are sales
    sold_with_loss: Sequence[int] = ()  # as in BuyReport, of what the switches go into
    no_fee: Sequence[int] = ()  # as in BuyReport
    missing: Sequence[Missing] = ()
    sales_left_out: int = 0  # over MAX_SALES: those furthest above their target go first


@dataclass(frozen=True)
class _Quote:
    price: Price  # in the base currency
    used: PriceUsed


@dataclass(frozen=True)
class _Gains:
    """The same sale in the two orders. `known` is False when the second is not."""

    own: SaleOutcome
    all_accounts: SaleOutcome | None
    known: bool

    @property
    def larger(self) -> Money:
        """The gain that counts: the tax office may ask for the second one."""
        other = self.all_accounts
        return self.own.gain if other is None else max(self.own.gain, other.gain)

    @property
    def smaller(self) -> Money:
        other = self.all_accounts
        return self.own.gain if other is None else min(self.own.gain, other.gain)

    def tax(self, pct: Pct | None) -> Money | None:
        if pct is None or not self.known:
            return None
        return q(max(ZERO, self.larger) * pct / HUNDRED, CENTS)


@dataclass
class _Desk:
    """What the three reports read: one engine, one day, one set of settings."""

    engine: Engine
    today: date
    settings: PortfolioSettings
    held: Mapping[Position, Held]
    left_out: set[Position]
    fee_of: Callable[[int], FeeRule | None]
    prices: dict[int, PriceUsed] = field(default_factory=dict)
    no_fee: set[int] = field(default_factory=set)
    missing: list[Missing] = field(default_factory=list)
    _quotes: dict[int, _Quote | None] = field(default_factory=dict)
    _fees: dict[int, FeeRule] = field(default_factory=dict)

    @property
    def spain(self) -> bool:
        return self.settings.country == SPAIN

    def kind(self, instrument_id: int) -> str:
        return self.engine.ledger.instruments[instrument_id].kind

    def listed(self, instrument_id: int) -> bool:
        return GROUP_OF[self.kind(instrument_id)] == "listed"

    def any_amount(self, instrument_id: int) -> bool:
        return self.kind(instrument_id) in ("fund", "pension_plan")

    def holders(self, account_id: int) -> Holders:
        return tuple(sorted(self.engine.ledger.accounts[account_id].shares.items()))

    def same_taxpayer(self, one: int, other: int) -> bool:
        """Somebody holds both accounts."""
        a, b = (self.engine.ledger.accounts[x].shares for x in (one, other))
        return one == other or bool(a.keys() & b.keys()) or not (a or b)

    def _rate(self, currency: str) -> tuple[date | None, Decimal]:
        if currency == self.engine.ledger.base_currency:
            return None, ONE
        return self.engine.ledger.fx.to_base(currency, self.today)

    def quote(self, instrument_id: int) -> _Quote | None:
        """None, and it is said, without a real price or a rate."""
        if instrument_id not in self._quotes:
            self._quotes[instrument_id] = self._quote(instrument_id)
        return self._quotes[instrument_id]

    def _quote(self, instrument_id: int) -> _Quote | None:
        price, on, flags = self.engine.calc.price_on(instrument_id, self.today)
        if on is None or flags & Flag.UNPRICED or price <= 0:
            self.missing.append(Missing("price", instrument_id, on=self.today))
            return None
        try:
            fx_on, rate = self._rate(self.engine.ledger.instruments[instrument_id].currency)
        except FxMissing:
            self.missing.append(Missing("fx", instrument_id, on=self.today))
            return None
        used = PriceUsed(on, fx_on, bool(flags & Flag.STALE_PRICE))
        self.prices[instrument_id] = used
        return _Quote(price * rate, used)

    def fee(self, instrument_id: int, account_id: int | None) -> FeeRule:
        """Of an order in the base currency. A fund has none."""
        if self.any_amount(instrument_id) or account_id is None:
            return FeeRule()
        if account_id not in self._fees:
            self._fees[account_id] = self._fee(account_id)
        return self._fees[account_id]

    def _fee(self, account_id: int) -> FeeRule:
        rule = self.fee_of(account_id)
        if rule is None:
            return FeeRule()
        try:
            _, rate = self._rate(self.engine.ledger.accounts[account_id].currency)
        except FxMissing:
            self.missing.append(Missing("fx", account_id=account_id, on=self.today))
            return FeeRule()
        return FeeRule(rule.fixed * rate, rule.pct, rule.minimum * rate)

    def ordered(self, orders: Iterable[tuple[int, int | None]]) -> None:
        """Notes the accounts of these orders (instrument, account) that have no fee written."""
        for instrument_id, account_id in orders:
            if (
                account_id is not None
                and not self.any_amount(instrument_id)
                and self.fee_of(account_id) is None
            ):
                self.no_fee.add(account_id)

    def miss(self, found: Missing) -> None:
        if found not in self.missing:
            self.missing.append(found)

    # ------------------------------------------------------------------ gains and losses

    def _lots(self, key: Position) -> list[Lot] | None:
        try:
            return self.engine.calc.lots(*key, self.today)
        except CalcError:
            self.miss(Missing("negative_units", key[1], key[0], self.today))
            return None

    def gains(self, key: Position, units: Units, proceeds: Money) -> _Gains | None:
        own = self._lots(key)
        if own is None:
            return None
        account_id, instrument_id = key
        mine = self.holders(account_id)
        others: list[Sequence[Lot]] = []
        known = True
        for other in sorted(self.engine.ledger.accounts):
            if other == account_id or self.holders(other) != mine:
                continue
            if (other, instrument_id) in self.left_out:
                known = False
                self.miss(Missing("fx", instrument_id, other))
            elif instrument_id in self.engine.calc.position_instruments(other):
                lots = self._lots((other, instrument_id))
                known = known and lots is not None
                if lots:
                    others.append(lots)
        outcome = simulate_sale(own, units, proceeds)
        together = (
            simulate_sale(merged_lots([own, *others]), units, proceeds)
            if others and known
            else None
        )
        return _Gains(outcome, together, known)

    def months(self, instrument_id: int) -> int:
        """The repurchase window: longer for what is not listed, or may not be."""
        if self.listed(instrument_id):
            return self.settings.repurchase_months_listed
        return self.settings.repurchase_months_unlisted

    def repurchases(self, key: Position) -> list[Repurchase]:
        """Purchases of the same people already made, and what came by a switch."""
        account_id, instrument_id = key
        months = self.months(instrument_id)
        start = add_months(self.today, -months)
        return [
            Repurchase(x.account_id, x.trade_date, months)
            for x in self.engine.ledger.movements
            if x.instrument_id == instrument_id
            and x.type in (MovementType.BUY, MovementType.TRANSFER_IN)
            and start <= x.trade_date <= self.today
            and self.same_taxpayer(account_id, x.account_id)
        ]

    def sold_with_loss(self, bought: Iterable[Position]) -> list[int]:
        """Of what would be bought (account, instrument), what the same people sold with a loss
        inside its window."""
        if not self.spain:
            return []
        out: set[int] = set()
        for account_id, instrument_id in bought:
            start = add_months(self.today, -self.months(instrument_id))
            sales: dict[tuple[date, int], Money] = defaultdict(lambda: ZERO)
            for x in self.engine.calc.realized(HOUSEHOLD, start, self.today):
                if x.instrument_id == instrument_id and self.same_taxpayer(
                    account_id, x.account_id
                ):
                    sales[(x.on, x.account_id)] += x.gain_base
            if any(gain < 0 for gain in sales.values()):
                out.add(instrument_id)
        return sorted(out)

    def year(self, scope: Scope) -> YearRealized:
        start = date(self.today.year, 1, 1)
        sales: dict[tuple[date, int, int], Money] = defaultdict(lambda: ZERO)
        for x in self.engine.calc.realized(scope, start, self.today):
            if self.kind(x.instrument_id) != "pension_plan":
                sales[(x.on, x.account_id, x.instrument_id)] += x.gain_base
        return YearRealized(
            self.today.year,
            sum((x for x in sales.values() if x > 0), ZERO),
            -sum((x for x in sales.values() if x < 0), ZERO),
            self.engine.period(scope, start, self.today).income_gross,
        )

    def loss_use(self, shares: Mapping[int, Pct], loss: Money) -> LossUse:
        """Each holder uses their part against their own year, after the losses they already
        have, of this year and of earlier ones."""
        first = self.today.year - PRIOR_YEARS
        parts = [(Scope(ScopeKind.HOLDER, h), pct / HUNDRED) for h, pct in shares.items()]
        uses: list[LossUse] = []
        for scope, weight in parts or [(HOUSEHOLD, ONE)]:
            year = self.year(scope)
            net = year.gains - year.losses
            already = offset_losses(max(ZERO, -net), ZERO, year.income, ZERO)
            # what is left of the 25 % is 25 % of this
            income = year.income - 4 * already.against_income
            mine = (
                self.settings.prior_losses.get(scope.ref, {}) if isinstance(scope.ref, int) else {}
            )
            prior = sum((x for y, x in mine.items() if first <= y < self.today.year), ZERO)
            uses.append(offset_losses(loss * weight, net, income, prior))
        return LossUse(
            sum((x.against_gains for x in uses), ZERO),
            sum((x.against_income for x in uses), ZERO),
            sum((x.left for x in uses), ZERO),
            sum((x.prior_against_gains for x in uses), ZERO),
            sum((x.prior_against_income for x in uses), ZERO),
            sum((x.prior_left for x in uses), ZERO),
        )


@dataclass(frozen=True)
class _Order:
    units: Units
    gross: Money
    fee: Money
    proceeds: Money


def _order_for(
    net: Money, quote: _Quote, units: Units, rule: FeeRule, whole: bool
) -> _Order | None:
    """The sale that gives `net` with its fee taken off, or None if `units` are not enough."""

    def sale(n: Units) -> _Order:
        gross = n * quote.price
        fee = q(order_fee(rule, gross), CENTS)
        return _Order(n, gross, fee, q(gross - fee, CENTS))

    if rule.pct >= HUNDRED:
        return None
    gross = max(net + rule.minimum, (net + rule.fixed) / (ONE - rule.pct / HUNDRED))
    needed = gross / quote.price
    needed = needed.to_integral_value(ROUND_CEILING) if whole else q(needed, UNITS_SCALE)
    if needed >= units:
        everything = sale(units)
        return everything if everything.proceeds >= net else None
    found = sale(needed)
    # an amount to the cent, whatever the 8 decimals of the units give
    return found if whole else replace(found, proceeds=net)


def _share(x: SaleOutcome, weight: Decimal) -> SaleOutcome:
    """The part of a holder."""
    if weight == ONE:
        return x
    return SaleOutcome(
        x.units * weight,
        x.proceeds * weight,
        x.cost_base * weight,
        x.gain * weight,
        [Lot(y.units * weight, y.cost_base * weight, y.acquired_on) for y in x.lots],
    )


def _money_in(amount: Money) -> Money:
    if not amount.is_finite() or not 0 < amount < MAX_AMOUNT or amount != q(amount, CENTS):
        raise PortfolioError("E_PORTFOLIO_VALUE")
    return amount


class PlanningService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        engine: Callable[[Actor], Engine],
        portfolios: PortfolioService,
        today: Callable[[], date],
    ) -> None:
        self._factory = factory
        self._engine = engine
        self._portfolios = portfolios
        self._today = today
        self._rebalances: GenerationCache[tuple[date, int, bool], RebalanceReport] = (
            GenerationCache(16)
        )
        self._working = threading.Lock()  # one at a time: those who wait find it done

    def _desk(self, actor: Actor, session: Session, engine: Engine) -> _Desk:
        fees: dict[int, FeeRule | None] = {}

        def fee_of(account_id: int) -> FeeRule | None:
            if account_id not in fees:
                fees[account_id] = self._portfolios.broker_fee(actor, account_id)
            return fees[account_id]

        return _Desk(
            engine,
            self._today(),
            portfolio_settings(session),
            held_today(engine),
            left_out(session, engine),
            fee_of,
        )

    # ------------------------------------------------------------------ the portfolio

    def _portfolio(
        self, actor: Actor, portfolio_id: int
    ) -> tuple[_Desk, PortfolioInput, list[AllocPosition]]:
        """Its positions as the calculations read them. What is not known is in `missing`."""
        settings, targets = self._portfolios.plan_inputs(actor, portfolio_id)
        engine = self._engine(actor)
        with self._factory() as session:
            desk = self._desk(actor, session, engine)
            members = {
                (account, instrument)
                for account, instrument in session.execute(
                    select(m.PortfolioPosition.account_id, m.PortfolioPosition.instrument_id).where(
                        m.PortfolioPosition.portfolio_id == portfolio_id
                    )
                )
            }
        for account_id, instrument_id in sorted(members & desk.left_out):
            desk.missing.append(Missing("fx", instrument_id, account_id))
        accounts: dict[int, list[int]] = defaultdict(list)
        for account_id, instrument_id in sorted(members & desk.held.keys()):
            accounts[instrument_id].append(account_id)
            if desk.held[(account_id, instrument_id)].flags & Flag.UNRELIABLE:
                desk.missing.append(
                    Missing("negative_units", instrument_id, account_id, desk.today)
                )
        aims = {i: t for i, t in targets.items() if t.target_pct is not None}
        if not aims:
            desk.missing.append(Missing("targets"))
            return desk, settings, []
        positions: list[AllocPosition] = []
        for instrument_id in sorted(accounts.keys() | aims.keys()):
            target = aims.get(instrument_id)
            if target is None:  # it came to the portfolio after its targets were written
                desk.missing.append(Missing("targets", instrument_id))
                continue
            quote = desk.quote(instrument_id)
            if quote is not None:
                positions.append(self._alloc(desk, target, quote, accounts[instrument_id]))
        return desk, settings, positions

    @staticmethod
    def _alloc(
        desk: _Desk, target: TargetInput, quote: _Quote, accounts: Sequence[int]
    ) -> AllocPosition:
        i = target.instrument_id
        parts = [PositionPart(a, desk.held[(a, i)].value, desk.holders(a)) for a in accounts]
        free = target.tax_free_switch
        position = AllocPosition(
            instrument_id=i,
            fund=desk.any_amount(i),
            target_pct=target.target_pct or ZERO,
            parts=parts,
            price=quote.price,
            fractional=target.fractional,
            min_buy=target.min_buy,
            # a pension plan does not become a fund
            switchable=desk.kind(i) == "fund" and (desk.spain if free is None else free),
            buy_account_id=target.buy_account_id,
            buy_holders=()
            if target.buy_account_id is None
            else desk.holders(target.buy_account_id),
        )
        return replace(position, fee=desk.fee(i, position.order_account_id))

    @staticmethod
    def _rules(settings: PortfolioInput) -> AllocRules:
        return AllocRules(settings.band_points, settings.band_ratio, settings.price_buffer_pct)

    def buy(self, actor: Actor, portfolio_id: int, cash: Money) -> BuyReport:
        require_viewer(actor)
        cash = _money_in(cash)
        with calc_context():
            desk, settings, positions = self._portfolio(actor, portfolio_id)
            if desk.missing:
                return BuyReport(portfolio_id, None, desk.prices, missing=desk.missing)
            plan = buy_plan(positions, cash, self._rules(settings))
            orders = [x for x in plan.lines if x.amount > 0]
            desk.ordered((x.instrument_id, x.account_id) for x in orders)
            bought = [(x.account_id, x.instrument_id) for x in orders if x.account_id is not None]
            return BuyReport(
                portfolio_id,
                plan,
                desk.prices,
                desk.sold_with_loss(bought),
                sorted(desk.no_fee),
            )

    def rebalance(
        self, actor: Actor, portfolio_id: int, *, with_sales: bool = False
    ) -> RebalanceReport:
        """Kept until something is written: it is shared, not to be changed."""
        require_viewer(actor)
        with self._working:
            return self._rebalances.get(
                (self._today(), portfolio_id, with_sales),
                lambda: self._rebalance(actor, portfolio_id, with_sales),
            )

    def _rebalance(self, actor: Actor, portfolio_id: int, with_sales: bool) -> RebalanceReport:
        with calc_context():
            desk, settings, positions = self._portfolio(actor, portfolio_id)
            taxed = not desk.spain
            if desk.missing:
                return RebalanceReport(
                    portfolio_id, None, (), desk.prices, taxed, missing=desk.missing
                )
            rules = self._rules(settings)
            plan = rebalance_plan(positions, rules)
            sales: list[SaleOption] = []
            over: list[AllocPosition] = []
            if with_sales:
                values = {x.instrument_id: x.value for x in plan.after}
                excess = {x.instrument_id: x.pct - x.target_pct for x in plan.after}
                over = [
                    p
                    for p in positions
                    if p.instrument_id in plan.listed_over
                    and desk.kind(p.instrument_id) != "pension_plan"
                ]
                if len(over) > MAX_SALES:
                    over.sort(key=lambda p: (-excess[p.instrument_id], p.instrument_id))
                for p in over[:MAX_SALES]:
                    sales += self._options(desk, p, positions, values, settings)
            return RebalanceReport(
                portfolio_id,
                plan,
                sales,
                desk.prices,
                taxed,
                desk.sold_with_loss({(x.to_account_id, x.to_instrument_id) for x in plan.switches}),
                sorted(desk.no_fee),
                desk.missing,  # what the sales did not find
                max(0, len(over) - MAX_SALES),
            )

    def _options(
        self,
        desk: _Desk,
        p: AllocPosition,
        positions: Sequence[AllocPosition],
        values: Mapping[int, Money],
        settings: PortfolioInput,
    ) -> list[SaleOption]:
        """What is over the target of `p`, from its largest account first; whole units, and
        never under the target. `values` are those after the switches."""
        quote = desk.quote(p.instrument_id)
        total = sum(values.values(), ZERO)
        over = p.value - p.target_pct * total / HUNDRED
        if quote is None or over <= 0:
            return []
        left = over / quote.price
        whole = not (p.fund or p.fractional)
        orders: list[tuple[int, _Order]] = []
        for part in sorted(p.parts, key=lambda x: (-x.value, x.account_id)):
            units = desk.held[(part.account_id, p.instrument_id)].units
            if units > left:
                units = (
                    left.to_integral_value(ROUND_FLOOR)
                    if whole
                    else left.quantize(ONE.scaleb(-UNITS_SCALE), rounding=ROUND_FLOOR)
                )
            if units <= 0:
                continue
            left -= units
            gross = units * quote.price
            fee = q(order_fee(desk.fee(p.instrument_id, part.account_id), gross), CENTS)
            orders.append((part.account_id, _Order(units, gross, fee, q(gross - fee, CENTS))))
        sold = sum((x.gross for _, x in orders), ZERO)
        out: list[SaleOption] = []
        for account_id, order in orders:
            gains = desk.gains((account_id, p.instrument_id), order.units, order.proceeds)
            if gains is None:
                continue
            desk.ordered([(p.instrument_id, account_id)])
            tax = gains.tax(desk.settings.tax_estimate_pct)
            next_fee = self._next_fee(desk, p.instrument_id, order, positions, values, settings)
            # without a gain there is no tax to know
            due = ZERO if gains.known and gains.larger <= 0 else tax
            cost = None if due is None else due + order.fee + next_fee
            out.append(
                SaleOption(
                    account_id,
                    p.instrument_id,
                    q(order.gross, CENTS),
                    gains.own,
                    gains.all_accounts,
                    (p.value - sold) * HUNDRED / total,
                    tax,
                    order.fee,
                    next_fee,
                    cost,
                    cost is not None and cost <= settings.max_sale_cost,
                )
            )
        return out

    def _next_fee(
        self,
        desk: _Desk,
        instrument_id: int,
        order: _Order,
        positions: Sequence[AllocPosition],
        values: Mapping[int, Money],
        settings: PortfolioInput,
    ) -> Money:
        """The fees of buying the rest with what the sale gives, as `buy` would share it."""
        if order.proceeds <= 0:
            return ZERO
        rest = [
            replace(p, parts=[PositionPart(0, values[p.instrument_id], ())])
            for p in positions
            if p.instrument_id != instrument_id
        ]
        plan = buy_plan(rest, order.proceeds, self._rules(settings))
        accounts = {p.instrument_id: p.order_account_id for p in positions}
        desk.ordered((x.instrument_id, accounts[x.instrument_id]) for x in plan.lines if x.amount)
        return plan.fees

    # ------------------------------------------------------------------ a sale

    def sale(self, actor: Actor, scope: ReportScope, amount: Money) -> SaleReport:
        require_viewer(actor)
        amount = _money_in(amount)
        if scope.kind == "portfolio":
            self._portfolios.plan_inputs(actor, scope.id or 0)  # E_NOT_FOUND
        engine = self._engine(actor)
        with self._factory() as session:
            desk = self._desk(actor, session, engine)
            weights = positions_in(session, engine, scope)
            fractional = {
                (portfolio, instrument)
                for portfolio, instrument in session.execute(
                    select(m.PortfolioTarget.portfolio_id, m.PortfolioTarget.instrument_id).where(
                        m.PortfolioTarget.fractional.is_(True)
                    )
                )
            }
            portfolio_of = {
                (x.account_id, x.instrument_id): x.portfolio_id
                for x in session.scalars(select(m.PortfolioPosition))
            }
        with calc_context():
            for account_id, instrument_id in sorted(desk.left_out):
                if self._in_scope(desk, scope, portfolio_of, (account_id, instrument_id)):
                    desk.missing.append(Missing("fx", instrument_id, account_id))
            year = desk.year(
                Scope(ScopeKind.HOLDER, scope.id) if scope.kind == "holder" else HOUSEHOLD
            )
            lines: list[SaleLine] = []
            uses: dict[Position, LossUse] = {}
            for key, weight in sorted(weights.items()):
                if key not in desk.held or desk.held[key].units <= 0:
                    continue
                whole = not (
                    desk.any_amount(key[1]) or (portfolio_of.get(key), key[1]) in fractional
                )
                line, gains = self._sale_line(desk, key, weight, amount, whole, year)
                if line is not None:
                    lines.append(line)
                if (
                    desk.spain
                    and desk.settings.tax_common_regime
                    and gains is not None
                    and gains.known
                    and gains.larger < 0
                ):
                    shares = desk.engine.ledger.accounts[key[0]].shares
                    if scope.kind == "holder" and scope.id is not None:
                        shares = {scope.id: HUNDRED}  # the gain is already their part
                    uses[key] = desk.loss_use(shares, -gains.larger)
            lines.sort(key=lambda x: (x.outcome is None, x.outcome.gain if x.outcome else ZERO))
            return SaleReport(
                scope, amount, lines, year, uses, desk.prices, sorted(desk.no_fee), desk.missing
            )

    @staticmethod
    def _in_scope(
        desk: _Desk, scope: ReportScope, portfolio_of: Mapping[Position, int], key: Position
    ) -> bool:
        account = desk.engine.ledger.accounts[key[0]]
        if scope.kind == "portfolio":
            return portfolio_of.get(key) == scope.id
        if scope.kind == "holder":
            return scope.id in account.shares
        return scope.kind == "all" or account.institution_id == scope.id

    @staticmethod
    def _sale_line(
        desk: _Desk,
        key: Position,
        weight: Decimal,
        amount: Money,
        whole: bool,
        year: YearRealized,
    ) -> tuple[SaleLine | None, _Gains | None]:
        """No line when it cannot be known: `missing` says why."""
        account_id, instrument_id = key
        quote = desk.quote(instrument_id)
        if quote is None:
            return None, None
        units = desk.held[key].units
        available = units * quote.price * weight
        nothing = SaleLine(account_id, instrument_id, available, None, None, ZERO, None)
        if desk.kind(instrument_id) == "pension_plan":
            return replace(nothing, pension_plan=True), None
        rule = desk.fee(instrument_id, account_id)
        # an order is in whole cents: the part of a holder may be less than one over the amount
        net = (amount / weight).quantize(ONE.scaleb(-CENTS), rounding=ROUND_CEILING)
        order = _order_for(net, quote, units, rule, whole)
        if order is None:
            return nothing, None
        gains = desk.gains(key, order.units, order.proceeds)
        if gains is None:
            return None, None
        desk.ordered([(instrument_id, account_id)])
        together = gains.all_accounts
        shared = _Gains(
            _share(gains.own, weight),
            None if together is None else _share(together, weight),
            gains.known,
        )
        gain = shared.larger
        line = SaleLine(
            account_id,
            instrument_id,
            available,
            shared.own,
            shared.all_accounts,
            order.fee * weight,
            shared.tax(desk.settings.tax_estimate_pct),
            replace(
                year,
                gains=year.gains + max(gain, ZERO),
                losses=year.losses + max(-gain, ZERO),
            ),
            desk.repurchases(key) if desk.spain and shared.smaller < 0 else (),
        )
        return line, shared
