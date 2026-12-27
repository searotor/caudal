"""Calculation engine: FIFO lots, pockets and legs, daily value and performance (SPEC 5.2-5.6).

Pure: works on an immutable `Ledger` snapshot, never touches the database or the network and
never logs (LCE-I1). All arithmetic runs in `CALC_CONTEXT` (SPEC 5.1).

Two passes over the movements, both in the SPEC 4.3 order:

1. Lots (SPEC 5.4). Each (account, instrument) position is a stream of movements. A paired
   securities `transfer_in` waits until its `transfer_out` has produced its fragments (the day
   order puts `transfer_in` before `transfer_out`, so a same-day switch needs this); a
   `transfer_in` of an applied group (SPEC 6.8.6) waits for every `transfer_out` of its group.
   Received lots are inserted into the FIFO queue by acquisition date (also for pairs).
   A `split` rescales the units of the live lots of its position and nothing else.
2. Legs (SPEC 5.2). Cash balances, value transfers between pockets, in-transit value, income
   results (SPEC 5.4 bis) and realized gains. The legs of a group split the market value of the
   transfer_out by the frozen weights (SPEC 6.8.7).

Valuation (SPEC 5.3) is lazy and memoized per (pocket, day).
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal, Protocol

from app.core.calc.amounts import movement_amount_base
from app.core.calc.flags import (
    CalcError,
    Flag,
    InvalidSplit,
    NegativeUnits,
    SplitWithoutUnits,
    TransferOrder,
    XirrNoSolution,
)
from app.core.calc.model import (
    DailyPoint,
    DepositLink,
    FxMissing,
    Holding,
    InstrumentInfo,
    Ledger,
    Lot,
    MovementRow,
    PerformanceSummary,
    RealizedGain,
)
from app.core.calc.numeric import (
    MONEY_SCALE,
    ONE,
    UNITS_SCALE,
    ZERO,
    business_days_between,
    calc_context,
    days,
    in_calc_context,
    q,
    some,
)
from app.core.calc.pockets import (
    ACCOUNT_SCOPES,
    Leg,
    Pocket,
    account_weight,
    pocket_weight,
    validate_scope,
)
from app.core.calc.returns import annualize, deannualize, twr_detail, xirr
from app.core.calc.transfers import (
    GROUP_MAX_DAYS,
    GROUP_MAX_LEGS,
    GroupShape,
    GroupWarning,
    ReceivedLot,
    TransferGroup,
    insertion_index,
    merge_many_to_one,
    split_by_weights,
    split_one_to_many,
)
from app.core.types import (
    CASH_PAIR_EARLY_DAYS,
    MOVEMENT_DAY_ORDER,
    SPLIT_RATIO_MAX,
    Money,
    MovementType,
    Price,
    Scope,
    Units,
    split_proportions,
)

T = MovementType
ONE_DAY = timedelta(days=1)
STALE_FX_DAYS = 7
DEFAULT_STALE_PRICE_DAYS = 5

_LOT_TYPES = frozenset({T.BUY, T.SELL, T.TRANSFER_IN, T.TRANSFER_OUT, T.FEE, T.TAX, T.ADJUSTMENT})


def is_valid_split(m: MovementRow) -> bool:
    """SPEC 4.3: instrument, ratio terms in 1..SPLIT_RATIO_MAX and different, nothing else set."""
    a, b = m.split_from, m.split_to
    return (
        m.type == T.SPLIT
        and m.instrument_id is not None
        and type(a) is int
        and type(b) is int
        and 1 <= a <= SPLIT_RATIO_MAX
        and 1 <= b <= SPLIT_RATIO_MAX
        and a != b
        and m.units is None
        and m.price is None
        and m.amount == 0
        and (m.amount_base is None or m.amount_base == 0)
        and m.fee is None
        and m.tax is None
        and m.cost_override is None
        and m.cash_account_id is None
        and m.transfer_peer_id is None
    )


IncomeField = Literal["income_gross", "taxes", "fees", "trading_costs"]
LotCategory = Literal["contributed", "realized", "withdrawn", "transfer"]


def movement_order_key(m: MovementRow) -> tuple[date, int, int, int]:
    """SPEC 4.3: trade_date, type priority, seq, id."""
    return (m.trade_date, MOVEMENT_DAY_ORDER[m.type], m.seq, m.id)


@dataclass(frozen=True, slots=True)
class Fragment:
    """Units taken from one lot by a consuming movement (SPEC 5.4)."""

    units: Units
    cost_base: Money
    acquired_on: date


@dataclass(frozen=True, slots=True)
class LotEvent:
    """A lot created or consumed by a movement, classified for the SPEC 5.4 cost identity.

    `contributed`: created by buy, positive adjustment or unpaired transfer_in.
    `realized`: consumed by sell or fee/tax in units. `withdrawn`: consumed by a negative
    adjustment or an unpaired transfer_out. `transfer`: consumed or created by a paired transfer.
    """

    movement_id: int
    account_id: int
    instrument_id: int
    on: date
    kind: Literal["create", "consume"]
    category: LotCategory
    units: Units
    cost_base: Money
    acquired_on: date


@dataclass(frozen=True, slots=True)
class Transit:
    """Value of a paired transfer between its departure and the day before its arrival."""

    dst: Pocket
    value: Money
    cost: Money
    is_position: bool
    flags: int = 0  # UNPRICED when m was computed without any price
    deposit: bool = False  # 0.1.0.dev13: the principal of a deposit while it lasts


@dataclass(frozen=True, slots=True)
class PocketDay:
    """Close-of-day state of a pocket (unweighted)."""

    value: Money
    cost: Money
    flags: int
    units: Decimal  # position units, or cash balance in the pocket currency
    price: Price | None
    price_date: date | None


@dataclass(frozen=True, slots=True)
class _Income:
    on: date
    pocket: Pocket
    field: IncomeField
    value: Money


class DailyValueRow(Protocol):
    """One `daily_account_value` row (SPEC 4.2): `AccountDayRow` or the persisted row."""

    @property
    def account_id(self) -> int: ...
    @property
    def on_date(self) -> date: ...
    @property
    def value_base(self) -> Money: ...
    @property
    def cost_base(self) -> Money: ...
    @property
    def flags(self) -> int: ...


class IncompleteDailyValues(ValueError):
    """The cached rows do not cover every account from its first activity, day by day."""


@dataclass(frozen=True, slots=True)
class _CachedAccount:
    first: date
    values: list[Money]
    costs: list[Money]
    flags: list[int]


@dataclass(frozen=True, slots=True)
class _Group:
    """A valid applied transfer group (SPEC 6.8.6) with the weights of the multiple side, in
    ordinal order."""

    match_id: int
    shape: GroupShape
    single: MovementRow
    many: tuple[MovementRow, ...]
    weights: tuple[Money, ...]

    @property
    def outs(self) -> tuple[MovementRow, ...]:
        return (self.single,) if self.shape == "one_to_many" else self.many


@dataclass(slots=True)
class _MutLot:
    units: Units
    cost: Money
    acquired_on: date


@dataclass(slots=True)
class _Position:
    """FIFO queue of one (account, instrument) and its close-of-day history.

    The queue grows at the tail (`append`), shrinks at the head (`pop_head`), changes its
    head lot in place (`take_from_head`) or is rescaled whole (a split, then `rescaled`). Received
    transfer lots go by acquisition date (`receive`): at the tail when they are the newest,
    otherwise in the middle, and then the window restarts. So the live lots are always a
    contiguous window of the append-only `_hist` list (`_base` is the index of the head),
    except for a partially consumed head, kept as an override. `record`
    stores that window in O(1) instead of copying every live lot, and the unit and cost totals
    are kept as running sums (exact: no rounding happens in `CALC_CONTEXT` at these scales),
    so a position with thousands of lots is replayed in linear time.
    """

    lots: list[_MutLot] = field(default_factory=list)
    dates: list[date] = field(default_factory=list)
    units: list[Units] = field(default_factory=list)
    costs: list[Money] = field(default_factory=list)
    error: CalcError | None = None
    total_units: Units = ZERO
    total_cost: Money = ZERO
    _hist: list[Lot] = field(default_factory=list)
    _base: int = 0
    _windows: list[tuple[int, int, Lot | None]] = field(default_factory=list)

    def append(self, units: Units, cost: Money, acquired: date) -> None:
        self.lots.append(_MutLot(units, cost, acquired))
        self._hist.append(Lot(units, cost, acquired))
        self.total_units += units
        self.total_cost += cost

    def receive(self, lots: Iterable[ReceivedLot]) -> None:
        """Insert received lots by acquisition date, stable (SPEC 6.8.6, `insert_by_date`)."""
        at_tail = True
        for units, cost, acquired in lots:
            i = insertion_index(self.lots, acquired)
            if at_tail and i == len(self.lots):
                self.append(units, cost, acquired)
                continue
            at_tail = False
            self.lots.insert(i, _MutLot(units, cost, acquired))
            self.total_units += units
            self.total_cost += cost
        if not at_tail:
            self._base = len(self._hist)
            self._hist.extend(Lot(x.units, x.cost, x.acquired_on) for x in self.lots)

    def take_from_head(self, units: Units, cost: Money) -> None:
        """Partial consumption of the head lot."""
        head = self.lots[0]
        head.units -= units
        head.cost -= cost
        self.total_units -= units
        self.total_cost -= cost

    def pop_head(self) -> _MutLot:
        lot = self.lots.pop(0)
        self._base += 1
        self.total_units -= lot.units
        self.total_cost -= lot.cost
        return lot

    def rescaled(self) -> None:
        """After a split changed the units of every live lot: restart the window."""
        self._base = len(self._hist)
        self._hist.extend(Lot(x.units, x.cost, x.acquired_on) for x in self.lots)
        self.total_units = sum((x.units for x in self.lots), ZERO)

    def record(self, on: date) -> None:
        start, end = self._base, self._base + len(self.lots)
        head: Lot | None = None
        if self.lots:
            lot, kept = self.lots[0], self._hist[start]
            if lot.units != kept.units or lot.cost != kept.cost_base:
                head = Lot(lot.units, lot.cost, lot.acquired_on)
        window = (start, end, head)
        if self.dates and self.dates[-1] == on:
            self._windows[-1], self.units[-1], self.costs[-1] = (
                window,
                self.total_units,
                self.total_cost,
            )
        else:
            self.dates.append(on)
            self._windows.append(window)
            self.units.append(self.total_units)
            self.costs.append(self.total_cost)

    def snapshot(self, i: int) -> list[Lot]:
        start, end, head = self._windows[i]
        out = self._hist[start:end]
        if head is not None:
            out[0] = head
        return out

    def index(self, on: date) -> int:
        return bisect_right(self.dates, on) - 1


@dataclass(slots=True)
class _CashSeries:
    dates: list[date] = field(default_factory=list)
    balances: list[Money] = field(default_factory=list)

    def set(self, on: date, balance: Money) -> None:
        if self.dates and self.dates[-1] == on:
            self.balances[-1] = balance
        else:
            self.dates.append(on)
            self.balances.append(balance)

    def at(self, on: date) -> Money:
        i = bisect_right(self.dates, on) - 1
        return self.balances[i] if i >= 0 else ZERO


class Calculator:
    """SPEC 8.4. Build once per ledger snapshot; every query is pure and memoized."""

    def __init__(self, ledger: Ledger, *, stale_price_days: int = DEFAULT_STALE_PRICE_DAYS) -> None:
        with calc_context():
            self._ledger = ledger
            self._accounts = ledger.accounts
            self._instruments = ledger.instruments
            self._base = ledger.base_currency
            self._stale_price_days = stale_price_days
            self._movements = sorted(ledger.movements, key=movement_order_key)
            self._by_id = {m.id: m for m in self._movements}
            self._peer = self._resolve_pairs()
            self._deposit_open, self._deposit_close = self._resolve_deposits(ledger.deposits)
            # SPEC 6.8.6: groups that no longer meet the rules are ignored with a warning.
            self.warnings: list[GroupWarning] = []
            self._group_of = self._resolve_groups(ledger.transfer_groups)
            # one_to_many: the lots of each transfer_in, by match id (computed with the out).
            self._group_lots: dict[int, list[list[ReceivedLot]]] = {}
            self._splits = self._collect_splits()
            self._price_memo: dict[tuple[int, date], tuple[Price, date | None, int]] = {}
            self._fx_memo: dict[tuple[str, date], tuple[Decimal, int]] = {}
            self._pocket_memo: dict[tuple[Pocket, date], PocketDay] = {}
            self._weight_memo: dict[Scope, dict[Pocket | None, Decimal]] = {}
            self._implicit = self._build_implicit_prices()
            self.errors: list[CalcError] = []
            self.lot_events: list[LotEvent] = []
            self._positions: dict[tuple[int, int], _Position] = {}
            self._consumed: dict[int, list[Fragment]] = {}
            self._forced_unpaired: set[int] = set()
            # Movements whose lot effect was not applied (E_NEGATIVE_UNITS on their position, or
            # the transfer_in of a failed transfer_out): pass 2 skips them entirely.
            self._skipped: set[int] = set()
            # Flags attached to one pocket on one day (UNPRICED market value of a movement).
            self._event_flags: dict[tuple[Pocket, date], int] = defaultdict(int)
            self._run_lots()
            self._legs_by_day: dict[date, list[Leg]] = defaultdict(list)
            self._transit_by_day: dict[date, list[Transit]] = defaultdict(list)
            self._income: list[_Income] = []
            self._realized: list[tuple[Pocket, RealizedGain]] = []
            self._cash: dict[Pocket, _CashSeries] = {}
            self._unpaired: dict[Pocket, date] = {}
            self._first_activity: dict[int, date] = {}
            self._run_legs()
            # SPEC 5.9: cached daily values of the accounts, installed by `use_daily_values`.
            self._cached: dict[int, _CachedAccount] = {}
            self._cached_through: date | None = None
            self._valued: list[Pocket] = sorted(
                [Pocket.position(a, i) for a, i in self._positions] + list(self._cash),
                key=Pocket.sort_key,
            )

    # ------------------------------------------------------------------ pairing and prices

    def _resolve_pairs(self) -> dict[int, int]:
        """Valid transfer pairs, both directions. Anything else is an unpaired transfer."""
        peers: dict[int, int] = {}
        for m in self._movements:
            if m.type not in (T.TRANSFER_IN, T.TRANSFER_OUT) or m.transfer_peer_id is None:
                continue
            p = self._by_id.get(m.transfer_peer_id)
            if p is None or p.id == m.id or p.transfer_peer_id != m.id or p.type == m.type:
                continue
            if p.type not in (T.TRANSFER_IN, T.TRANSFER_OUT):
                continue
            if (m.instrument_id is None) != (p.instrument_id is None):
                continue
            out, inn = (m, p) if m.type == T.TRANSFER_OUT else (p, m)
            early = CASH_PAIR_EARLY_DAYS if out.instrument_id is None else 0
            if (out.trade_date - inn.trade_date).days > early:
                continue
            if out.instrument_id is not None and not (
                out.units is not None and out.units < 0 and inn.units is not None and inn.units > 0
            ):
                continue
            peers[m.id] = p.id
        return peers

    def _resolve_deposits(
        self, deposits: Sequence[DepositLink]
    ) -> tuple[dict[int, DepositLink], dict[int, DepositLink]]:
        """The deposits whose movements still fit (0.1.0.dev13): a withdrawal of exactly the
        principal and, if loaded, a later entry of the same account of at least the principal.
        Anything else is ignored, so its movements stay plain flows."""
        opens: dict[int, DepositLink] = {}
        closes: dict[int, DepositLink] = {}
        for d in deposits:
            o = self._by_id.get(d.open_id)
            if (
                o is None
                or o.type != T.WITHDRAWAL
                or o.instrument_id is not None
                or o.amount != -d.principal
                or d.principal <= 0
                or o.id in self._peer
            ):
                continue
            c = self._by_id.get(d.close_id) if d.close_id is not None else None
            if c is not None and (
                c.type != T.CONTRIBUTION
                or c.instrument_id is not None
                or c.account_id != o.account_id
                or c.currency != o.currency
                or c.amount < d.principal
                or c.trade_date < o.trade_date
                or c.id in self._peer
                or c.id in closes
            ):
                continue
            opens[o.id] = d
            if c is not None:
                closes[c.id] = d
        return opens, closes

    def _apply_deposit(self, m: MovementRow, cash: Pocket | None) -> bool:
        """The withdrawal that opens a deposit and the entry that closes it (0.1.0.dev13): no
        flow. While it lasts the principal is in transit in the same account, so the household
        and the account keep its value while the cash balance is the real one; at the close the
        part above the principal is interest income (gross = net + withholding)."""
        if cash is None:
            return False
        opened = self._deposit_open.get(m.id)
        if opened is not None:
            close = self._by_id.get(opened.close_id) if opened.close_id is not None else None
            arrival = (
                close.trade_date
                if close is not None and close.id in self._deposit_close
                else (opened.until)
            )
            value = abs(self._amount_base(m))
            self._add_transit(
                Transit(cash, value, value, False, deposit=True), m.trade_date, arrival
            )
            return True
        closed = self._deposit_close.get(m.id)
        if closed is not None:
            net = self._breakdown_base(m, m.amount - closed.principal)
            tax = self._breakdown_base(m, closed.withholding)
            self._add_income(m.trade_date, cash, "income_gross", net + tax)
            self._add_income(m.trade_date, cash, "taxes", tax)
            return True
        return False

    def _resolve_groups(self, groups: Sequence[TransferGroup]) -> dict[int, _Group]:
        """Valid applied groups by movement id of each leg (SPEC 6.8.6).

        A group is ignored with `W_TRANSFER_GROUP_INVALID` (its legs stay unpaired) if its shape
        or number of legs is wrong, a leg is repeated, missing from the ledger, of the wrong type
        or sign, without instrument, with `transfer_peer_id`, already in another group (the
        lowest match id wins), with a weight <= 0, or if a (transfer_out, transfer_in) pair is
        outside the 0-31 day window of SPEC 4.2.
        """
        out: dict[int, _Group] = {}
        for g in sorted(groups, key=lambda x: x.match_id):
            reason = self._group_problem(g, out)
            if reason is not None:
                self.warnings.append(GroupWarning(g.match_id, reason))
                continue
            group = _Group(
                g.match_id,
                g.shape,
                self._by_id[g.single_id],
                tuple(self._by_id[mid] for mid, _ in g.many),
                tuple(w for _, w in g.many),
            )
            for m in (group.single, *group.many):
                out[m.id] = group
        return out

    def _group_problem(
        self, g: TransferGroup, taken: Mapping[int, _Group]
    ) -> Literal["shape", "missing", "type", "peer", "dates", "weight", "overlap"] | None:
        ids = [g.single_id, *(mid for mid, _ in g.many)]
        n = len(g.many)
        if (
            g.shape not in ("one_to_many", "many_to_one")
            or not 1 <= n <= GROUP_MAX_LEGS
            or (g.shape == "many_to_one" and n < 2)
            or len(set(ids)) != len(ids)
        ):
            return "shape"
        if any(mid not in self._by_id for mid in ids):
            return "missing"
        single_type = T.TRANSFER_OUT if g.shape == "one_to_many" else T.TRANSFER_IN
        many_type = T.TRANSFER_IN if g.shape == "one_to_many" else T.TRANSFER_OUT
        for mid, kind in [(g.single_id, single_type), *((mid, many_type) for mid, _ in g.many)]:
            m = self._by_id[mid]
            sign_ok = m.units is not None and (
                m.units < 0 if kind == T.TRANSFER_OUT else m.units > 0
            )
            if m.type != kind or m.instrument_id is None or not sign_ok:
                return "type"
        if any(self._by_id[mid].transfer_peer_id is not None for mid in ids):
            return "peer"
        if any(w <= 0 for _, w in g.many):
            return "weight"
        single = self._by_id[g.single_id]
        for mid, _ in g.many:
            other = self._by_id[mid]
            out_m, in_m = (single, other) if g.shape == "one_to_many" else (other, single)
            if not 0 <= (in_m.trade_date - out_m.trade_date).days <= GROUP_MAX_DAYS:
                return "dates"
        if any(mid in taken for mid in ids):
            return "overlap"
        return None

    def _fx(self, currency: str, on: date) -> tuple[Decimal, int]:
        """Rate currency -> base on `on` and the `stale_fx` flag. Raises `FxMissing`."""
        if currency == self._base:
            return ONE, 0
        key = (currency, on)
        hit = self._fx_memo.get(key)
        if hit is None:
            try:
                rate_on, rate = self._ledger.fx.to_base(currency, on)
            except FxMissing:
                # Re-raised with a closed code and the date only (LCE-I1): the provider's own
                # message may carry more than ids and dates.
                raise FxMissing(f"E_FX_MISSING on={on.isoformat()}") from None
            stale = Flag.STALE_FX if (on - rate_on).days > STALE_FX_DAYS else 0
            hit = (rate, int(stale))
            self._fx_memo[key] = hit
        return hit

    def _amount_base(self, m: MovementRow) -> Money:
        """`amount_base` if given; else amount x FX(trade_date), quantized to the money scale.

        The computed value plays the role of the persisted column (SPEC 4.1), so it is rounded
        like it; with the base currency it is the amount itself.
        """
        return movement_amount_base(m, lambda currency, on: self._fx(currency, on)[0])

    def _breakdown_base(self, m: MovementRow, x: Money) -> Money:
        """Convert a breakdown (fee, tax, gross) of `m` with the movement's own rate."""
        if x == 0:
            return ZERO
        if m.amount_base is not None and m.amount != 0:
            return x * m.amount_base / m.amount
        rate, _ = self._fx(m.currency, m.trade_date)
        return x * rate

    def _movement_implicit_price(self, m: MovementRow) -> Price | None:
        """Implicit price of a movement with units, in the instrument currency (SPEC 5.3).

        |amount| / |units| first, as SPEC 5.3 states. Movements without cash effect (transfers,
        adjustments) fall back to their informative `price`, then to cost_override / units.
        """
        units = abs(some(m.units))
        instrument = self._instruments[some(m.instrument_id)]
        if m.amount != 0:
            if m.currency == instrument.currency:
                return abs(m.amount) / units
            rate, _ = self._fx(instrument.currency, m.trade_date)
            return abs(self._amount_base(m)) / units / rate
        if m.price is not None:
            return m.price
        if m.cost_override is not None and m.cost_override > 0:
            rate, _ = self._fx(instrument.currency, m.trade_date)
            return m.cost_override / units / rate
        return None

    def _build_implicit_prices(self) -> dict[int, tuple[list[date], list[Price]]]:
        out: dict[int, tuple[list[date], list[Price]]] = {}
        for m in self._movements:
            if m.instrument_id is None or not m.units:
                continue
            price = self._movement_implicit_price(m)
            if price is None:
                continue
            dates, prices = out.setdefault(m.instrument_id, ([], []))
            dates.append(m.trade_date)
            prices.append(price)
        return out

    def _collect_splits(self) -> dict[int, tuple[list[date], list[tuple[int, int]]]]:
        """Valid splits of each instrument: ascending dates and their (from, to) ratio.

        A split is an event of the instrument, recorded once per account that holds it. The
        rows of one (instrument, date) must agree on the proportion (`split_proportions`); if
        they do not, the date is a conflict: it is left out of the series and every row of it
        gives `E_SPLIT_INVALID` when applied.
        """
        rows: dict[int, list[tuple[date, int, int]]] = {}
        for m in self._movements:
            if is_valid_split(m):
                rows.setdefault(some(m.instrument_id), []).append(
                    (m.trade_date, some(m.split_from), some(m.split_to))
                )
        out: dict[int, tuple[list[date], list[tuple[int, int]]]] = {}
        self._split_conflicts: set[tuple[int, date]] = set()
        for ins_id, items in rows.items():
            dates: list[date] = []
            ratios: list[tuple[int, int]] = []
            for day, ratio in sorted(split_proportions(items).items()):
                if ratio is None:
                    self._split_conflicts.add((ins_id, day))
                else:
                    dates.append(day)
                    ratios.append(ratio)
            out[ins_id] = (dates, ratios)
        return out

    def _split_adjusted(self, instrument_id: int, price: Price, quoted_on: date, on: date) -> Price:
        """A price quoted on `quoted_on` in the units of `on` (SPEC 5.3, 5.4 split).

        Each split dated in (quoted_on, on] multiplies it by from / to. A price dated on the
        split day itself is already post-split (the split is the first movement of its day).
        """
        series = self._splits.get(instrument_id)
        if series is None:
            return price
        dates, ratios = series
        lo, hi = bisect_right(dates, quoted_on), bisect_right(dates, on)
        if lo >= hi:
            return price
        num = den = 1
        for a, b in ratios[lo:hi]:
            num *= a
            den *= b
        return price * num / den

    def _price(self, instrument_id: int, on: date) -> tuple[Price, date | None, int]:
        """Valuation price P(d), its date and flags (SPEC 5.3)."""
        key = (instrument_id, on)
        hit = self._price_memo.get(key)
        if hit is not None:
            return hit
        found = self._ledger.prices.last_on_or_before(instrument_id, on)
        if found is not None:
            price_on, price = found
            late = business_days_between(price_on, on) > self._stale_price_days
            price = self._split_adjusted(instrument_id, price, price_on, on)
            hit = (price, price_on, int(Flag.STALE_PRICE) if late else 0)
        else:
            dates, prices = self._implicit.get(instrument_id, ([], []))
            i = bisect_right(dates, on) - 1
            if i >= 0:
                price = self._split_adjusted(instrument_id, prices[i], dates[i], on)
                hit = (price, dates[i], int(Flag.UNPRICED))
            else:
                hit = (ZERO, None, int(Flag.UNPRICED))
        self._price_memo[key] = hit
        return hit

    def _market_value_flags(self, m: MovementRow) -> tuple[Money, int]:
        """Market value in base of the units of `m`: `price` of the movement or P(d) (SPEC 5.2).

        Flags UNPRICED when P(d) had to be used and there is no real price (implicit price or
        none at all, in which case the value is 0): the flag goes on the movement's position for
        that day so that a value of 0 never passes silently.
        """
        instrument_id = some(m.instrument_id)
        instrument = self._instruments[instrument_id]
        flags = 0
        if m.price is not None:
            price = m.price
        else:
            price, _, price_flags = self._price(instrument_id, m.trade_date)
            flags = price_flags & Flag.UNPRICED
        rate, _ = self._fx(instrument.currency, m.trade_date)
        if flags:
            own = Pocket.position(m.account_id, instrument_id)
            self._event_flags[(own, m.trade_date)] |= flags
        return abs(some(m.units)) * price * rate, flags

    def _market_value(self, m: MovementRow) -> Money:
        return self._market_value_flags(m)[0]

    # ------------------------------------------------------------------ pass 1: lots

    def _is_lot_movement(self, m: MovementRow) -> bool:
        if m.type == T.SPLIT:
            return m.instrument_id is not None
        return (
            m.type in _LOT_TYPES
            and m.instrument_id is not None
            and m.units is not None
            and m.units != 0
        )

    def _securities_in_waits_for(self, m: MovementRow) -> tuple[int, ...]:
        """The transfer_outs whose fragments a securities transfer_in needs first."""
        if m.type != T.TRANSFER_IN or m.instrument_id is None:
            return ()
        group = self._group_of.get(m.id)
        if group is not None:
            return tuple(o.id for o in group.outs)
        peer = self._peer.get(m.id)
        return () if peer is None else (peer,)

    def _run_lots(self) -> None:
        streams: dict[tuple[int, int], list[MovementRow]] = {}
        for m in self._movements:
            if self._is_lot_movement(m):
                streams.setdefault((m.account_id, some(m.instrument_id)), []).append(m)
            elif m.type == T.SPLIT:  # without instrument: nothing to split
                self.errors.append(InvalidSplit(m.account_id, None, m.trade_date, m.id))
                self._skipped.add(m.id)
        self._positions = {key: _Position() for key in streams}
        out_fragments: dict[int, list[Fragment]] = {}
        out_failed: dict[int, CalcError] = {}
        pointer = dict.fromkeys(streams, 0)
        moved: set[int] = set()

        def ready(m: MovementRow) -> bool:
            return all(
                o in out_fragments or o in out_failed for o in self._securities_in_waits_for(m)
            )

        while True:
            progressed = False
            blocked: list[tuple[tuple[int, int], MovementRow]] = []
            for key, stream in streams.items():
                while pointer[key] < len(stream):
                    m = stream[pointer[key]]
                    if not ready(m):
                        blocked.append((key, m))
                        break
                    self._apply_lot(key, m, out_fragments, out_failed)
                    pointer[key] += 1
                    progressed = True
            if not blocked:
                break
            if progressed:
                continue

            # Same-day cycle of switches: move a blocked transfer_in to the end of its day in its
            # own stream, so the outs of that stream can run first. Prefer one whose stream can
            # run the rest of that day without it (enough units for its outs); otherwise the
            # earliest blocked one. Choosing blindly could leave negative units in a stream
            # whose outs need the units of the moved transfer_in, when another choice works.
            def can_run_without(kb: tuple[tuple[int, int], MovementRow]) -> bool:
                k, blocked_in = kb
                return self._day_runs_without(streams[k], pointer[k], blocked_in, ready)

            feasible = [kb for kb in blocked if can_run_without(kb)]
            key, m = min(feasible or blocked, key=lambda kb: movement_order_key(kb[1]))
            stream = streams[key]
            i = pointer[key]
            j = i
            while j + 1 < len(stream) and stream[j + 1].trade_date == m.trade_date:
                j += 1
            if j > i and m.id not in moved:
                moved.add(m.id)
                stream.insert(j, stream.pop(i))
            else:  # pragma: no cover - defensive, unreachable with valid pairs
                self._forced_unpaired.add(m.id)
                self.errors.append(TransferOrder(m.account_id, m.instrument_id, m.trade_date, m.id))
                self._apply_lot(key, m, out_fragments, out_failed)
                pointer[key] += 1

    def _day_runs_without(
        self,
        stream: Sequence[MovementRow],
        i: int,
        blocked_in: MovementRow,
        ready: Callable[[MovementRow], bool],
    ) -> bool:
        """Whether `stream[i+1:]` up to the end of `blocked_in`'s day keeps units >= 0.

        A cheap look-ahead for the same-day cycle rule of `_run_lots`: it starts from the units
        now held and stops at a split (a factor, not a delta) or at another transfer_in that is
        still waiting for its peer (it would block again, so nothing after it runs yet).
        """
        pos = self._positions[stream[i].account_id, some(stream[i].instrument_id)]
        units = pos.total_units
        j = i + 1
        if j >= len(stream) or stream[j].trade_date != blocked_in.trade_date:
            return False  # nothing to run before it: moving it does not help
        while j < len(stream) and stream[j].trade_date == blocked_in.trade_date:
            x = stream[j]
            if x.type == T.SPLIT or not ready(x):
                break
            u = x.units or ZERO
            units += -abs(u) if x.type in (T.SELL, T.TRANSFER_OUT) else u
            if units < 0:
                return False
            j += 1
        return True

    def _apply_lot(
        self,
        key: tuple[int, int],
        m: MovementRow,
        out_fragments: dict[int, list[Fragment]],
        out_failed: dict[int, CalcError],
    ) -> None:
        pos = self._positions[key]
        group = self._group_of.get(m.id)
        paired = (m.id in self._peer or group is not None) and m.id not in self._forced_unpaired
        if pos.error is not None:
            self._skipped.add(m.id)
            if m.type == T.TRANSFER_OUT and paired:
                out_failed[m.id] = pos.error
            return
        if m.type == T.SPLIT:
            try:
                self._split(pos, key, m)
            except CalcError as err:
                pos.error = err
                self.errors.append(err)
                self._skipped.add(m.id)
                return
            pos.record(m.trade_date)
            return
        units = some(m.units)
        t = m.type
        try:
            if t == T.BUY or (t == T.ADJUSTMENT and units > 0) or t == T.TRANSFER_IN:
                if units <= 0:
                    return  # invalid sign for a creating movement: rejected by validation
                if t == T.BUY:
                    self._create(
                        pos,
                        key,
                        m,
                        [(units, abs(self._amount_base(m)), m.trade_date)],
                        "contributed",
                    )
                elif t == T.TRANSFER_IN and paired:
                    waits = self._securities_in_waits_for(m)
                    failed = [out_failed[o] for o in waits if o in out_failed]
                    if failed:
                        pos.error = failed[0]
                        self._skipped.add(m.id)
                        return
                    if group is None:
                        lots = _split_fragments(units, out_fragments[waits[0]])
                    else:
                        lots = self._received_by_group(group, m, out_fragments)
                    self._create(pos, key, m, lots, "transfer", by_date=True)
                else:
                    cost = m.cost_override
                    if cost is None:
                        cost = q(self._market_value(m), MONEY_SCALE)
                    self._create(pos, key, m, [(units, cost, m.trade_date)], "contributed")
            elif t == T.TRANSFER_OUT:
                category: LotCategory = "transfer" if paired else "withdrawn"
                frags = self._consume(pos, key, m, abs(units), category)
                if paired:
                    out_fragments[m.id] = frags
                    if group is not None and group.shape == "one_to_many":
                        self._group_lots[group.match_id] = split_one_to_many(
                            frags, [(some(x.units), w) for x, w in _many(group)], abs(units)
                        )
            elif t == T.ADJUSTMENT:
                self._consume(pos, key, m, abs(units), "withdrawn")
            else:  # SELL, FEE, TAX
                self._consume(pos, key, m, abs(units), "realized")
        except NegativeUnits as err:
            pos.error = err
            self.errors.append(err)
            self._skipped.add(m.id)
            if t == T.TRANSFER_OUT and paired:
                out_failed[m.id] = err
            return
        pos.record(m.trade_date)

    def _received_by_group(
        self, group: _Group, m: MovementRow, out_fragments: Mapping[int, list[Fragment]]
    ) -> list[ReceivedLot]:
        """Lots of a transfer_in of a group (SPEC 6.8.6), once all its outs ran."""
        if group.shape == "one_to_many":
            i = next(k for k, x in enumerate(group.many) if x.id == m.id)
            return self._group_lots[group.match_id][i]
        outs = [(abs(some(o.units)), w, out_fragments[o.id]) for o, w in _many(group)]
        return merge_many_to_one(outs, some(m.units))

    def _create(
        self,
        pos: _Position,
        key: tuple[int, int],
        m: MovementRow,
        lots: Sequence[ReceivedLot],
        category: LotCategory,
        *,
        by_date: bool = False,
    ) -> None:
        if by_date:
            pos.receive(lots)
        for units, cost, acquired in lots:
            if not by_date:
                pos.append(units, cost, acquired)
            self.lot_events.append(
                LotEvent(
                    m.id, key[0], key[1], m.trade_date, "create", category, units, cost, acquired
                )
            )

    def _split(self, pos: _Position, key: tuple[int, int], m: MovementRow) -> None:
        """SPEC 5.4 split: units x to / from per live lot; cost and acquired_on untouched.

        Cumulative rounding: with C_k the units of lots 1..k before the split, lot k gets
        q(C_k x to / from, 8) - q(C_{k-1} x to / from, 8). The lots then add up exactly to
        q(U x to / from, 8), no lot goes negative, and a split by an integer factor (1:10) is
        exact lot by lot.
        """
        if not is_valid_split(m) or (key[1], m.trade_date) in self._split_conflicts:
            raise InvalidSplit(key[0], key[1], m.trade_date, m.id)
        if pos.total_units <= 0:
            raise SplitWithoutUnits(key[0], key[1], m.trade_date, m.id)
        to, frm = some(m.split_to), some(m.split_from)
        cumulative = previous = ZERO
        for lot in pos.lots:
            cumulative += lot.units
            scaled = q(cumulative * to / frm, UNITS_SCALE)
            lot.units = scaled - previous
            previous = scaled
        pos.rescaled()

    def _consume(
        self, pos: _Position, key: tuple[int, int], m: MovementRow, n: Units, category: LotCategory
    ) -> list[Fragment]:
        """Take `n` units FIFO; partial lots give q(cost x taken / units, 4) (SPEC 5.4).

        Lots left with 0 units by a reverse split are taken whole (with their cost) as soon as
        they reach the head of the queue, so a position never keeps cost without units.
        """
        available = pos.total_units
        if n > available:
            raise NegativeUnits(key[0], key[1], m.trade_date, m.id)
        frags: list[Fragment] = []
        remaining = n
        while remaining > 0:
            lot = pos.lots[0]
            if lot.units <= remaining:
                frags.append(Fragment(lot.units, lot.cost, lot.acquired_on))
                remaining -= lot.units
                pos.pop_head()
            else:
                part = q(lot.cost * remaining / lot.units, MONEY_SCALE)
                frags.append(Fragment(remaining, part, lot.acquired_on))
                pos.take_from_head(remaining, part)
                remaining = ZERO
        while pos.lots and pos.lots[0].units == 0:
            lot = pos.pop_head()
            frags.append(Fragment(ZERO, lot.cost, lot.acquired_on))
        for f in frags:
            self.lot_events.append(
                LotEvent(
                    m.id,
                    key[0],
                    key[1],
                    m.trade_date,
                    "consume",
                    category,
                    f.units,
                    f.cost_base,
                    f.acquired_on,
                )
            )
        self._consumed[m.id] = frags
        return frags

    # ------------------------------------------------------------------ pass 2: legs

    def _cash_pocket(self, m: MovementRow) -> Pocket | None:
        """SPEC 4.3: cash_account_id, else settlement account, else own cash, else EXTERIOR."""
        if m.cash_account_id is not None:
            return Pocket.cash(m.cash_account_id, m.currency)
        account = self._accounts[m.account_id]
        if account.settlement_account_id is not None:
            return Pocket.cash(account.settlement_account_id, m.currency)
        if account.cash_tracking:
            return Pocket.cash(account.id, m.currency)
        return None

    def _leg(
        self, on: date, src: Pocket | None, dst: Pocket | None, value: Money, mid: int
    ) -> None:
        if value < 0:
            src, dst, value = dst, src, -value
        if value == 0 or src == dst:
            return
        self._legs_by_day[on].append(Leg(on, src, dst, value, mid))

    def _add_income(self, on: date, pocket: Pocket, name: IncomeField, value: Money) -> None:
        if value != 0:
            self._income.append(_Income(on, pocket, name, value))

    def _mark_unpaired(self, pocket: Pocket | None, on: date) -> None:
        if pocket is not None and (pocket not in self._unpaired or on < self._unpaired[pocket]):
            self._unpaired[pocket] = on

    def _touch(self, account_id: int, on: date) -> None:
        first = self._first_activity.get(account_id)
        if first is None or on < first:
            self._first_activity[account_id] = on

    def _run_legs(self) -> None:
        balances: dict[Pocket, Money] = {}
        for m in self._movements:
            if m.id in self._skipped:
                # The units of this movement were not applied (the position stopped with
                # E_NEGATIVE_UNITS): applying its cash and legs alone would count value twice
                # (cash in, units still there). The position is flagged UNRELIABLE instead.
                continue
            cash = self._cash_pocket(m)
            self._touch(m.account_id, m.trade_date)
            if cash is not None:
                self._touch(cash.account_id, m.trade_date)
                if m.amount != 0:
                    balance = balances.get(cash, ZERO) + m.amount
                    balances[cash] = balance
                    self._cash.setdefault(cash, _CashSeries()).set(m.trade_date, balance)
            self._apply_legs(m, cash)

    def _apply_legs(self, m: MovementRow, cash: Pocket | None) -> None:
        on = m.trade_date
        pos = (
            Pocket.position(m.account_id, m.instrument_id) if m.instrument_id is not None else None
        )
        results = Pocket.results(m.account_id)
        t = m.type
        if t == T.SPLIT:
            return  # no value moves: units x factor, price / factor (SPEC 5.2, 5.4)
        if t in (T.CONTRIBUTION, T.WITHDRAWAL):
            if self._apply_deposit(m, cash):
                return
            self._leg(on, None, cash, self._amount_base(m), m.id)
        elif t in (T.BUY, T.SELL):
            amount_base = self._amount_base(m)
            self._leg(on, pos, cash, amount_base, m.id)
            if pos is not None:
                costs = self._breakdown_base(m, (m.fee or ZERO) + (m.tax or ZERO))
                self._add_income(on, pos, "trading_costs", costs)
                if t == T.SELL:
                    self._realize(m, pos, amount_base)
        elif t in (T.TRANSFER_IN, T.TRANSFER_OUT):
            self._apply_transfer(m, cash, pos)
        elif t in (T.DIVIDEND, T.INTEREST):
            self._apply_income(m, cash, pos, results)
        elif t in (T.FEE, T.TAX):
            self._apply_fee_tax(m, cash, pos, results)
        else:  # ADJUSTMENT
            if pos is not None and m.units:
                value = self._market_value(m)
                self._leg(on, None, pos, value if m.units > 0 else -value, m.id)
            if m.amount != 0:
                self._leg(on, None, cash, self._amount_base(m), m.id)

    def _group_in_usable(self, m: MovementRow) -> bool:
        return m.id not in self._forced_unpaired and m.id not in self._skipped

    def _apply_group_transfer(self, m: MovementRow, group: _Group, pos: Pocket) -> None:
        """Legs of a securities transfer of an applied group (SPEC 6.8.7).

        From each transfer_out to each transfer_in: in one_to_many, the market value m of the
        out split by the weights with cumulative rounding (`split_by_weights`, scale 4, the last
        takes the rest); in many_to_one, each out's own value. Dated on the out, in transit in
        the destination until the day before each arrival. A transfer_in that could not take
        its lots leaves its part as an unpaired outflow, like a pair.
        """
        on = m.trade_date
        if m.type == T.TRANSFER_IN:
            if m.id in self._forced_unpaired:  # pragma: no cover - defensive, see _run_lots
                self._leg(on, None, pos, self._market_value(m), m.id)
                self._mark_unpaired(pos, on)
            return
        value, flags = self._market_value_flags(m)
        if group.shape == "one_to_many":
            parts = split_by_weights(value, group.weights, MONEY_SCALE)
            costs = [
                sum((c for _, c, _ in lots), ZERO)
                for lots in self._group_lots.get(group.match_id, [])
            ]
            targets = list(zip(group.many, parts, costs, strict=True))
        else:
            cost = sum((f.cost_base for f in self._consumed.get(m.id, ())), ZERO)
            targets = [(group.single, value, cost)]
        for inn, part, cost in targets:
            if not self._group_in_usable(inn):
                self._leg(on, pos, None, part, m.id)
                self._mark_unpaired(pos, on)
                continue
            dst = Pocket.position(inn.account_id, some(inn.instrument_id))
            self._leg(on, pos, dst, part, m.id)
            if flags:
                self._event_flags[(dst, on)] |= flags
            self._add_transit(Transit(dst, part, cost, True, flags), on, inn.trade_date)

    def _apply_transfer(self, m: MovementRow, cash: Pocket | None, pos: Pocket | None) -> None:
        on = m.trade_date
        group = self._group_of.get(m.id)
        if group is not None and pos is not None:  # valid groups always have units
            self._apply_group_transfer(m, group, pos)
            return
        peer_id = self._peer.get(m.id)
        # A paired transfer_out whose transfer_in was skipped (its position had stopped)
        # leaves as an unpaired one, so that its value does not vanish.
        paired = peer_id is not None and not (
            m.id in self._forced_unpaired
            or peer_id in self._forced_unpaired
            or peer_id in self._skipped
        )
        if pos is not None:  # securities
            if not m.units:
                return
            value, flags = self._market_value_flags(m)
            if m.type == T.TRANSFER_OUT:
                if paired:
                    peer = self._by_id[some(peer_id)]
                    dst = Pocket.position(peer.account_id, some(peer.instrument_id))
                    self._leg(on, pos, dst, value, m.id)
                    cost = sum((f.cost_base for f in self._consumed.get(m.id, ())), ZERO)
                    if flags:
                        self._event_flags[(dst, on)] |= flags
                    self._add_transit(Transit(dst, value, cost, True, flags), on, peer.trade_date)
                else:
                    self._leg(on, pos, None, value, m.id)
                    self._mark_unpaired(pos, on)
            elif not paired:
                self._leg(on, None, pos, value, m.id)
                self._mark_unpaired(pos, on)
            return
        amount_base = self._amount_base(m)
        if m.type == T.TRANSFER_OUT:
            if paired:
                peer = self._by_id[some(peer_id)]
                dst_cash = self._cash_pocket(peer)
                self._leg(on, cash, dst_cash, -amount_base, m.id)
                if dst_cash is not None:
                    value = abs(amount_base)
                    self._add_transit(Transit(dst_cash, value, value, False), on, peer.trade_date)
                    # an entry booked before its exit (SPEC 4.2, 0.1.0.dev10): until the exit
                    # the destination does not count it, so the money is not counted twice
                    self._add_transit(Transit(dst_cash, -value, -value, False), peer.trade_date, on)
            else:
                self._leg(on, cash, None, -amount_base, m.id)
                self._mark_unpaired(cash, on)
        elif not paired:
            self._leg(on, None, cash, amount_base, m.id)
            self._mark_unpaired(cash, on)

    def _add_transit(self, transit: Transit, start: date, arrival: date) -> None:
        if start < arrival:
            self._touch(transit.dst.account_id, start)
        d = start
        while d < arrival:
            self._transit_by_day[d].append(transit)
            d += ONE_DAY

    def _apply_income(
        self, m: MovementRow, cash: Pocket | None, pos: Pocket | None, results: Pocket
    ) -> None:
        """dividend / interest: gross = amount + tax + fee (SPEC 5.2, 5.4 bis)."""
        on = m.trade_date
        tax = m.tax or ZERO
        fee = m.fee or ZERO
        amount_base = self._amount_base(m)
        if pos is not None:
            target = pos
            self._leg(on, pos, cash, amount_base, m.id)
        elif cash is not None:
            target = cash
        else:
            target = results
            self._leg(on, results, None, amount_base, m.id)
        self._add_income(on, target, "income_gross", self._breakdown_base(m, m.amount + tax + fee))
        self._add_income(on, target, "taxes", self._breakdown_base(m, tax))
        self._add_income(on, target, "fees", self._breakdown_base(m, fee))

    def _apply_fee_tax(
        self, m: MovementRow, cash: Pocket | None, pos: Pocket | None, results: Pocket
    ) -> None:
        on = m.trade_date
        name: IncomeField = "fees" if m.type == T.FEE else "taxes"
        in_units = pos is not None and m.units is not None and m.units != 0
        if in_units:
            value = self._market_value(m)
            self._add_income(on, some(pos), name, value)
            self._realize(m, some(pos), value)
        if m.amount == 0 and in_units:
            return
        charge = -self._amount_base(m)  # > 0 = charge, < 0 = refund
        if pos is not None:
            self._add_income(on, pos, name, charge)
            self._leg(on, cash, pos, charge, m.id)
        elif cash is not None:
            self._add_income(on, cash, name, charge)
        else:
            self._add_income(on, results, name, charge)
            self._leg(on, None, results, charge, m.id)

    def _realize(self, m: MovementRow, pos: Pocket, proceeds: Money) -> None:
        """One RealizedGain per consumed fragment; proceeds split pro rata, last takes the rest."""
        frags = self._consumed.get(m.id, [])  # always set: skipped movements never get here
        total_units = sum((f.units for f in frags), ZERO)
        remaining = proceeds
        for k, f in enumerate(frags):
            if k == len(frags) - 1:
                part = remaining
            else:
                part = q(proceeds * f.units / total_units, MONEY_SCALE)
                remaining -= part
            gain = RealizedGain(
                on=m.trade_date,
                account_id=pos.account_id,
                instrument_id=some(pos.instrument_id),
                units=f.units,
                proceeds_base=part,
                cost_base=f.cost_base,
                gain_base=part - f.cost_base,
                acquired_on=f.acquired_on,
            )
            self._realized.append((pos, gain))

    # ------------------------------------------------------------------ valuation

    def _pocket_day(self, pocket: Pocket, on: date) -> PocketDay:
        key = (pocket, on)
        hit = self._pocket_memo.get(key)
        if hit is not None:
            return hit
        flags = self._event_flags.get((pocket, on), 0)
        since = self._unpaired.get(pocket)
        if since is not None and since <= on:
            flags |= Flag.UNPAIRED_TRANSFER
        if pocket.kind == "pos":
            instrument_id = some(pocket.instrument_id)
            position = self._positions[(pocket.account_id, instrument_id)]
            if position.error is not None and position.error.on <= on:
                flags |= Flag.UNRELIABLE
            i = position.index(on)
            units = position.units[i] if i >= 0 else ZERO
            cost = position.costs[i] if i >= 0 else ZERO
            if units == 0:
                hit = PocketDay(ZERO, cost, flags, units, None, None)
            else:
                price, price_on, price_flags = self._price(instrument_id, on)
                currency = self._instruments[instrument_id].currency
                rate, fx_flags = self._fx(currency, on)
                hit = PocketDay(
                    units * price * rate,
                    cost,
                    flags | price_flags | fx_flags,
                    units,
                    price,
                    price_on,
                )
        else:  # cash (results pockets are never valued: always 0)
            balance = self._cash[pocket].at(on)
            value = ZERO
            if balance != 0:
                rate, fx_flags = self._fx(some(pocket.currency), on)
                value = balance * rate
                flags |= fx_flags
                if balance < 0 and self._accounts[pocket.account_id].type != "credit_card":
                    flags |= Flag.NEGATIVE_CASH
            hit = PocketDay(value, value, flags, balance, None, None)
        self._pocket_memo[key] = hit
        return hit

    def _weights(self, scope: Scope) -> Callable[[Pocket | None], Decimal]:
        memo = self._weight_memo.setdefault(scope, {})

        def weight(pocket: Pocket | None) -> Decimal:
            w = memo.get(pocket)
            if w is None:
                w = pocket_weight(self._accounts, self._instruments, scope, pocket)
                memo[pocket] = w
            return w

        return weight

    def _scope_pockets(self, scope: Scope) -> list[tuple[Pocket, Decimal]]:
        weight = self._weights(scope)
        return [(p, w) for p in self._valued if (w := weight(p)) != 0]

    def _state(
        self, scope: Scope, pockets: Sequence[tuple[Pocket, Decimal]], on: date
    ) -> tuple[Money, Money, int, Money]:
        """(value, cost, flags, unrealized) of a scope at the close of `on`."""
        weight = self._weights(scope)
        value = cost = unrealized = ZERO
        flags = 0
        for pocket, w in pockets:
            state = self._pocket_day(pocket, on)
            value += w * state.value
            cost += w * state.cost
            flags |= state.flags
            if pocket.kind == "pos":
                unrealized += w * (state.value - state.cost)
        for transit in self._transit_by_day.get(on, ()):
            w = weight(transit.dst)
            if w != 0:
                value += w * transit.value
                cost += w * transit.cost
                unrealized += w * (transit.value - transit.cost)
                flags |= transit.flags
        return value, cost, flags, unrealized

    def _flows(self, scope: Scope, on: date) -> tuple[Money, Money]:
        """(I_d, O_d) by counterparty: f = (w(dst) - w(src)) x v (SPEC 5.2)."""
        weight = self._weights(scope)
        inflow = outflow = ZERO
        for leg in self._legs_by_day.get(on, ()):
            f = (weight(leg.dst) - weight(leg.src)) * leg.value
            if f > 0:
                inflow += f
            elif f < 0:
                outflow += f
        return inflow, outflow

    def _points(self, scope: Scope, start: date, end: date) -> list[DailyPoint]:
        if self._serves_cached(scope, end):
            return self._cached_points(scope, start, end)
        return self._valued_points(scope, start, end)

    def _valued_points(self, scope: Scope, start: date, end: date) -> list[DailyPoint]:
        pockets = self._scope_pockets(scope)
        out: list[DailyPoint] = []
        for d in days(start, end):
            value, cost, flags, _ = self._state(scope, pockets, d)
            inflow, outflow = self._flows(scope, d)
            out.append(DailyPoint(d, value, inflow, outflow, cost, flags))
        return out

    def _serves_cached(self, scope: Scope, end: date) -> bool:
        through = self._cached_through
        return through is not None and end <= through and scope.kind in ACCOUNT_SCOPES

    def _twr_start_value(self, scope: Scope, start: date, end: date, exact: Money) -> Money:
        """V_{s-1} for the TWR of [start, end], at the same scale as the points.

        When the points come from the cached rows (SPEC 5.9), V_{s-1} is taken from the same
        rows, so a day with no change in value and no flows gives r_d = 0 exactly instead of the
        rounding residue between the cached (money-scale) and the exact ledger value.
        """
        if not self._serves_cached(scope, end):
            return exact
        before = start - ONE_DAY
        value = ZERO
        for account_id, cached in self._cached.items():
            w = account_weight(self._accounts, scope, account_id)
            if w == 0:
                continue
            i = (before - cached.first).days
            if 0 <= i < len(cached.values):
                value += w * cached.values[i]
        return value

    def _cached_points(self, scope: Scope, start: date, end: date) -> list[DailyPoint]:
        """`_points` of an account-based scope from the cached rows (SPEC 5.9).

        Value, cost and flags are the weighted sum (OR) of the account rows; the flows are
        computed from the legs by counterparty as always (exact and in memory, SPEC 5.2).
        """
        accounts = [
            (w, cached)
            for account_id, cached in self._cached.items()
            if (w := account_weight(self._accounts, scope, account_id)) != 0
        ]
        out: list[DailyPoint] = []
        for d in days(start, end):
            value = cost = ZERO
            flags = 0
            for w, cached in accounts:
                i = (d - cached.first).days
                if 0 <= i < len(cached.values):
                    value += w * cached.values[i]
                    cost += w * cached.costs[i]
                    flags |= cached.flags[i]
            inflow, outflow = self._flows(scope, d)
            out.append(DailyPoint(d, value, inflow, outflow, cost, flags))
        return out

    def use_daily_values(self, rows: Iterable[DailyValueRow], through: date) -> None:
        """Serve the daily series of account-based scopes from `daily_account_value` rows.

        SPEC 5.9: up to `through`, `daily`, and the points behind `summary` (TWR) of household,
        account, holder and institution scopes add the cached account values instead of valuing
        every pocket. The rows must cover, for every account with activity on or before
        `through`, each day from its first activity to `through`, and nothing else; otherwise
        `IncompleteDailyValues` is raised and the calculator is left unchanged. Point-in-time
        figures (`value`, `holdings`, the start and end values of `summary`) and the flows are
        still computed from the ledger, so they are exact; only the daily values come from the
        cache, at its money scale (SPEC 4.1).
        """
        grouped: dict[int, list[DailyValueRow]] = defaultdict(list)
        for row in rows:
            grouped[row.account_id].append(row)
        expected = {
            a: first
            for a in self._accounts
            if (first := self._first_activity.get(a)) is not None and first <= through
        }
        if set(grouped) != set(expected):
            raise IncompleteDailyValues("accounts")
        cached: dict[int, _CachedAccount] = {}
        for account_id, items in grouped.items():
            items.sort(key=lambda r: r.on_date)
            first = expected[account_id]
            n = (through - first).days + 1
            if len(items) != n or items[0].on_date != first or items[-1].on_date != through:
                raise IncompleteDailyValues("days")
            if any(b.on_date - a.on_date != ONE_DAY for a, b in pairwise(items)):
                raise IncompleteDailyValues("days")  # a duplicate day and a gap
            cached[account_id] = _CachedAccount(
                first,
                [r.value_base for r in items],
                [r.cost_base for r in items],
                [r.flags for r in items],
            )
        self._cached = cached
        self._cached_through = through

    # ------------------------------------------------------------------ public API (SPEC 8.4)

    @in_calc_context
    def lots(self, account_id: int, instrument_id: int, on: date) -> list[Lot]:
        """Live lots at the close of `on`. Raises the position's `NegativeUnits` from its date."""
        position = self._positions.get((account_id, instrument_id))
        if position is None:
            return []
        if position.error is not None and position.error.on <= on:
            raise position.error
        i = position.index(on)
        return position.snapshot(i) if i >= 0 else []

    @in_calc_context
    def holdings(self, scope: Scope, on: date) -> list[Holding]:
        """Positions and cash with a non-zero balance, weighted by the scope.

        Values in transit appear as extra rows with `units=None` and `price=None` (on the
        destination instrument for securities, `instrument_id=None` for cash).
        """
        validate_scope(scope)
        weight = self._weights(scope)
        out: list[Holding] = []
        for pocket, w in self._scope_pockets(scope):
            state = self._pocket_day(pocket, on)
            if state.units == 0:
                continue
            if pocket.kind == "pos":
                out.append(
                    Holding(
                        pocket.account_id,
                        pocket.instrument_id,
                        w * state.units,
                        state.price,
                        state.price_date,
                        w * state.value,
                        w * state.cost,
                        w * (state.value - state.cost),
                        state.flags,
                    )
                )
            else:
                out.append(
                    Holding(
                        pocket.account_id,
                        None,
                        None,
                        None,
                        None,
                        w * state.value,
                        w * state.value,
                        ZERO,
                        state.flags,
                    )
                )
        for transit in self._transit_by_day.get(on, ()):
            w = weight(transit.dst)
            if w != 0:
                out.append(
                    Holding(
                        transit.dst.account_id,
                        transit.dst.instrument_id,
                        None,
                        None,
                        None,
                        w * transit.value,
                        w * transit.cost,
                        w * (transit.value - transit.cost),
                        transit.flags,
                        deposit=transit.deposit,
                        transit=True,
                    )
                )
        return out

    @in_calc_context
    def daily(self, scope: Scope, start: date, end: date) -> list[DailyPoint]:
        """One point per calendar day in [start, end] (SPEC 5.3, 5.5)."""
        validate_scope(scope)
        return self._points(scope, start, end)

    @in_calc_context
    def valued_daily(self, scope: Scope, start: date, end: date) -> list[DailyPoint]:
        """`daily` always valued pocket by pocket, never from cached rows: the source of the
        `daily_account_value` rows themselves (SPEC 5.9)."""
        validate_scope(scope)
        return self._valued_points(scope, start, end)

    @property
    def instruments(self) -> Mapping[int, InstrumentInfo]:
        return self._instruments

    @in_calc_context
    def value(self, scope: Scope, on: date) -> Money:
        """V_S at the close of `on`."""
        validate_scope(scope)
        return self._state(scope, self._scope_pockets(scope), on)[0]

    @in_calc_context
    def realized(self, scope: Scope, start: date, end: date) -> list[RealizedGain]:
        """Realized gains (sell, fee/tax in units) in [start, end].

        Weighted by the scope: with a holder share below 100 % units and amounts are scaled.
        """
        validate_scope(scope)
        weight = self._weights(scope)
        out: list[RealizedGain] = []
        for pocket, gain in self._realized:
            w = weight(pocket)
            if w == 0 or not start <= gain.on <= end:
                continue
            if w != ONE:
                gain = RealizedGain(
                    gain.on,
                    gain.account_id,
                    gain.instrument_id,
                    w * gain.units,
                    w * gain.proceeds_base,
                    w * gain.cost_base,
                    w * gain.gain_base,
                    gain.acquired_on,
                )
            out.append(gain)
        return out

    @in_calc_context
    def summary(self, scope: Scope, start: date, end: date) -> PerformanceSummary:
        """SPEC 8.4 / 5.4 bis / 5.5 / 5.6 for [start, end], both included."""
        validate_scope(scope)
        if end < start:
            raise ValueError("end before start")
        pockets = self._scope_pockets(scope)
        value_start = self._state(scope, pockets, start - ONE_DAY)[0]
        points = self._points(scope, start, end)
        value_end, _, _, unrealized = self._state(scope, pockets, end)
        net_flows = sum((p.inflow + p.outflow for p in points), ZERO)
        rate, unreliable = twr_detail(points, self._twr_start_value(scope, start, end, value_start))
        flags = 0
        for p in points:
            flags |= p.flags
        if unreliable:
            flags |= Flag.UNRELIABLE
        cashflows: list[tuple[date, Money]] = []
        if value_start != 0:
            cashflows.append((start, -value_start))
        cashflows.extend((p.on, -(p.inflow + p.outflow)) for p in points if p.inflow + p.outflow)
        cashflows.append((end, value_end))
        try:
            irr: Decimal | None = xirr(cashflows)
        except XirrNoSolution:
            irr = None
        weight = self._weights(scope)
        totals: dict[IncomeField, Money] = dict.fromkeys(
            ("income_gross", "taxes", "fees", "trading_costs"), ZERO
        )
        for event in self._income:
            if start <= event.on <= end:
                w = weight(event.pocket)
                if w != 0:
                    totals[event.field] += w * event.value
        realized = sum(
            (weight(p) * g.gain_base for p, g in self._realized if start <= g.on <= end), ZERO
        )
        return PerformanceSummary(
            start=start,
            end=end,
            value_start=value_start,
            value_end=value_end,
            net_flows=net_flows,
            gain=value_end - value_start - net_flows,
            twr=rate,
            twr_annualized=annualize(rate, (end - start).days + 1),
            xirr=irr,
            income_gross=totals["income_gross"],
            taxes=totals["taxes"],
            fees=totals["fees"],
            income_net=totals["income_gross"] - totals["taxes"] - totals["fees"],
            trading_costs=totals["trading_costs"],
            realized=realized,
            unrealized=unrealized,
            flags=flags,
            # the span the money was really invested: from the first cash flow to `end`
            xirr_period=deannualize(irr, (end - cashflows[0][0]).days),
        )

    # ------------------------------------------------------------------ helpers for cache/reconcile

    @in_calc_context
    def units(self, account_id: int, instrument_id: int, on: date) -> Units:
        """Units at the close of `on` (frozen at the last valid state after an error)."""
        position = self._positions.get((account_id, instrument_id))
        if position is None:
            return ZERO
        i = position.index(on)
        return position.units[i] if i >= 0 else ZERO

    @in_calc_context
    def cash_balance(self, account_id: int, currency: str, on: date) -> Money:
        """Balance of the cash pocket (account, currency) at the close of `on`."""
        series = self._cash.get(Pocket.cash(account_id, currency))
        return ZERO if series is None else series.at(on)

    @property
    def has_split_conflict(self) -> bool:
        """True if two accounts of the ledger record different splits of an instrument and day."""
        return bool(self._split_conflicts)

    def has_cash_pocket(self, account_id: int, currency: str, on: date | None = None) -> bool:
        """True if some movement touches the cash pocket (account, currency), by `on` if given."""
        series = self._cash.get(Pocket.cash(account_id, currency))
        return series is not None and (on is None or series.dates[0] <= on)

    def position_instruments(self, account_id: int) -> list[int]:
        """Instruments with lots ever held in the account."""
        return sorted(i for a, i in self._positions if a == account_id)

    def cash_currencies(self, account_id: int) -> list[str]:
        return sorted(p.currency or "" for p in self._cash if p.account_id == account_id)

    @in_calc_context
    def price_on(self, instrument_id: int, on: date) -> tuple[Price, date | None, int]:
        """Valuation price P(d), its date and flags (`unpriced`, `stale_price`)."""
        return self._price(instrument_id, on)

    def legs_on(self, on: date) -> Sequence[Leg]:
        """Value transfers between pockets on `on` (base currency, value > 0)."""
        return tuple(self._legs_by_day.get(on, ()))

    def first_activity(self, account_id: int) -> date | None:
        """First date with a movement of the account or touching its cash."""
        return self._first_activity.get(account_id)

    def account_ids(self) -> list[int]:
        return sorted(self._accounts)


def _many(group: _Group) -> list[tuple[MovementRow, Money]]:
    return list(zip(group.many, group.weights, strict=True))


def _split_fragments(units_in: Units, frags: Sequence[Fragment]) -> list[tuple[Units, Money, date]]:
    """SPEC 5.4: units_k = q(u_in x taken_k / u_out, 8); the last fragment takes the rest."""
    units_out = sum((f.units for f in frags), ZERO)
    out: list[tuple[Units, Money, date]] = []
    assigned = ZERO
    for k, f in enumerate(frags):
        if k == len(frags) - 1:
            part = units_in - assigned
        else:
            part = q(units_in * f.units / units_out, UNITS_SCALE)
            assigned += part
        out.append((part, f.cost_base, f.acquired_on))
    return out
