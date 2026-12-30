"""SQLAlchemy implementation of `LedgerRepository` (SPEC 8.5)."""

from __future__ import annotations

import json
import threading
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import (
    ROUND_HALF_EVEN,
    Context,
    Decimal,
    DivisionByZero,
    InvalidOperation,
    Overflow,
)
from functools import cache
from typing import Any, Final, Literal, cast

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    case,
    delete,
    exists,
    func,
    insert,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.core.calc.deposits import withholding
from app.core.calc.engine import movement_order_key
from app.core.calc.model import (
    AccountInfo,
    CategoryInfo,
    DepositLink,
    FxMissing,
    InstrumentInfo,
    Ledger,
    MovementRow,
    PlannedItemInfo,
)
from app.core.calc.transfers import GroupShape, TransferGroup
from app.core.categorize import CATEGORIZABLE_TYPES, CategoryRuleSpec
from app.core.types import (
    CASH_PAIR_EARLY_DAYS,
    MOVEMENT_DAY_ORDER,
    AssetClass,
    InstrumentKind,
    Money,
    MovementType,
    Price,
    Rate,
)
from app.db import models as m

_FX_CONTEXT = Context(
    prec=34, rounding=ROUND_HALF_EVEN, traps=[InvalidOperation, DivisionByZero, Overflow]
)
_ONE = Decimal(1)
DEFAULT_BASE_CURRENCY = "EUR"
_IN_CHUNK = 500


class BisectPriceSeries:
    """Prices per instrument sorted by date; `last_on_or_before` is O(log n)."""

    def __init__(self, rows: Iterable[tuple[int, date, Decimal]]) -> None:
        grouped: dict[int, list[tuple[date, Decimal]]] = {}
        for instrument_id, on_date, price in rows:
            grouped.setdefault(instrument_id, []).append((on_date, price))
        self._dates: dict[int, list[date]] = {}
        self._prices: dict[int, list[Price]] = {}
        for instrument_id, series in grouped.items():
            series.sort(key=lambda t: t[0])
            self._dates[instrument_id] = [d for d, _ in series]
            self._prices[instrument_id] = [p for _, p in series]

    def last_on_or_before(self, instrument_id: int, d: date) -> tuple[date, Price] | None:
        dates = self._dates.get(instrument_id)
        if not dates:
            return None
        i = bisect_right(dates, d)
        if i == 0:
            return None
        return dates[i - 1], self._prices[instrument_id][i - 1]


class EcbFxSeries:
    """Exchange rates per EUR (ECB convention). SPEC 4.2 `fx_rate`.

    The rate X -> base on date d is ``per_eur(base, d') / per_eur(X, d')`` where d' is the last
    date <= d with data for both currencies; ``per_eur(EUR) = 1`` on every date.
    """

    def __init__(self, base_currency: str, rows: Iterable[tuple[str, date, Decimal]]) -> None:
        self.base_currency = base_currency
        grouped: dict[str, list[tuple[date, Decimal]]] = {}
        for currency, on_date, per_eur in rows:
            grouped.setdefault(currency, []).append((on_date, per_eur))
        self._dates: dict[str, list[date]] = {}
        self._rates: dict[str, list[Decimal]] = {}
        for currency, series in grouped.items():
            series.sort(key=lambda t: t[0])
            self._dates[currency] = [d for d, _ in series]
            self._rates[currency] = [r for _, r in series]

    def _last(self, currency: str, d: date) -> date | None:
        dates = self._dates.get(currency)
        if not dates:
            return None
        i = bisect_right(dates, d)
        return dates[i - 1] if i else None

    def _per_eur(self, currency: str, d: date) -> Decimal:
        return self._rates[currency][bisect_right(self._dates[currency], d) - 1]

    def to_base(self, currency: str, d: date) -> tuple[date, Rate]:
        base = self.base_currency
        if currency == base:
            return d, _ONE
        # Last date <= d with data for every non-EUR currency involved.
        needed = [c for c in (currency, base) if c != "EUR"]
        day = d
        while True:
            lasts = [self._last(c, day) for c in needed]
            if any(x is None for x in lasts):
                raise FxMissing(f"no exchange rate for {currency}->{base} on or before {d}")
            earliest = min(x for x in lasts if x is not None)
            if all(x == earliest for x in lasts):
                day = earliest
                break
            day = earliest
        per_x = _ONE if currency == "EUR" else self._per_eur(currency, day)
        per_b = _ONE if base == "EUR" else self._per_eur(base, day)
        return day, _FX_CONTEXT.divide(per_b, per_x)


@dataclass(frozen=True)
class DailyAccountValueRow:
    account_id: int
    on_date: date
    value_base: Money
    cost_base: Money
    flags: int


@dataclass(frozen=True)
class DailyFlowRow:
    on_date: date
    from_account_id: int | None
    to_account_id: int | None
    value_base: Money


def _chunks(ids: Sequence[int]) -> Iterable[Sequence[int]]:
    for i in range(0, len(ids), _IN_CHUNK):
        yield ids[i : i + _IN_CHUNK]


_generation_lock = threading.Lock()
_generation = 0


def bump_cache_generation() -> None:
    """Mark that cached rows were (or are being) invalidated: a refill that started earlier must
    not install what it computed (F5d-B3)."""
    global _generation
    with _generation_lock:
        _generation += 1


def cache_generation() -> int:
    with _generation_lock:
        return _generation


# The date a movement counts on (1.0.1). The movement date (`trade_date`) orders the statement and
# is the one of reconciliation and of the duplicate check; the value date, when the bank gives
# one, is when the money takes effect: balance, interest and Budget. Purchases, sales and anything
# else that moves units count on their movement date.
DateBasis = Literal["value", "movement"]
_VALUE_DATED_CASH: Final = (
    MovementType.CONTRIBUTION,
    MovementType.WITHDRAWAL,
    MovementType.INTEREST,
    MovementType.DIVIDEND,
    MovementType.FEE,
    MovementType.TAX,
    MovementType.TRANSFER_IN,
    MovementType.TRANSFER_OUT,
)
_VALUE_DATED_OF_A_SECURITY: Final = (MovementType.DIVIDEND, MovementType.INTEREST)


VALUE_DATE_MAX_DAYS = 366


def _own_date(movement: Any) -> ColumnElement[date]:
    """The value date of the row, or its movement date without one or if it is a mistake."""
    apart = func.abs(func.julianday(movement.value_date) - func.julianday(movement.trade_date))
    return cast(
        ColumnElement[date],
        case((apart <= VALUE_DATE_MAX_DAYS, movement.value_date), else_=movement.trade_date),
    )


@cache  # the same expression every time: building it costs more than many of its queries
def balance_date() -> ColumnElement[date]:
    """SQL form of the date a movement counts on: its value date, or the movement date without one.

    Two movements that only make sense together keep their movement dates if their value dates
    would break them: a transfer whose entry would come more than `CASH_PAIR_EARLY_DAYS` days
    before its exit (the engine would no longer pair them) and a deposit that would close before
    it opens. So does a movement whose dates are more than a year apart: that value date is a
    mistake of the file, and it would start the history of the account there."""
    out, inn = aliased(m.Movement), aliased(m.Movement)
    late = func.julianday(_own_date(out)) - func.julianday(_own_date(inn))
    pair = (
        out.transfer_peer_id == inn.id,
        out.type == MovementType.TRANSFER_OUT,
        out.instrument_id.is_(None),
        late > CASH_PAIR_EARLY_DAYS,
    )
    opens, closes = aliased(m.Movement), aliased(m.Movement)
    deposit = (
        opens.id == m.Deposit.open_movement_id,
        closes.id == m.Deposit.close_movement_id,
        _own_date(closes) < _own_date(opens),
    )
    broken = union_all(
        select(out.id).where(*pair),
        select(inn.id).where(*pair),
        select(opens.id).where(*deposit),
        select(closes.id).where(*deposit),
    )
    value_dated = and_(
        m.Movement.value_date.is_not(None),
        or_(
            and_(m.Movement.instrument_id.is_(None), m.Movement.type.in_(_VALUE_DATED_CASH)),
            m.Movement.type.in_(_VALUE_DATED_OF_A_SECURITY),
        ),
        m.Movement.id.not_in(broken),
    )
    return cast(
        ColumnElement[date], case((value_dated, _own_date(m.Movement)), else_=m.Movement.trade_date)
    )


def first_day(trade_date: date, value_date: date | None) -> date:
    """The earliest day a movement can count on: from there on the cached values may change."""
    return trade_date if value_date is None else min(trade_date, value_date)


class SqlLedgerRepository:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    # ----------------------------------------------------------------- related accounts

    @staticmethod
    def _related_accounts(session: Session, seeds: frozenset[int]) -> frozenset[int]:
        """Transitive closure of accounts whose results can depend on each other.

        Links: `settlement_account_id`, `movement.cash_account_id` (cash effect lands in another
        account), `transfer_peer_id` and the legs of an applied securities group (FIFO lots move
        between accounts).
        """
        edges: dict[int, set[int]] = {}

        def link(a: int, b: int) -> None:
            edges.setdefault(a, set()).add(b)
            edges.setdefault(b, set()).add(a)

        for acc_id, settle in session.execute(
            select(m.Account.id, m.Account.settlement_account_id).where(
                m.Account.settlement_account_id.is_not(None)
            )
        ):
            if settle is not None:
                link(acc_id, settle)
        for acc_id, cash in session.execute(
            select(m.Movement.account_id, m.Movement.cash_account_id)
            .where(m.Movement.cash_account_id.is_not(None))
            .distinct()
        ):
            if cash is not None:
                link(acc_id, cash)
        peer = aliased(m.Movement)
        for a, b in session.execute(
            select(m.Movement.account_id, peer.account_id)
            .join(peer, m.Movement.transfer_peer_id == peer.id)
            .distinct()
        ):
            link(a, b)
        leg = aliased(m.Movement)
        first_of: dict[int, int] = {}
        for match_id, account_id in session.execute(
            select(m.MovementMatchLeg.match_id, leg.account_id)
            .join(leg, leg.id == m.MovementMatchLeg.movement_id)
            .distinct()
        ):
            link(first_of.setdefault(match_id, account_id), account_id)

        seen = set(seeds)
        stack = list(seeds)
        while stack:
            for nxt in edges.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return frozenset(seen)

    # ----------------------------------------------------------------- load

    def load(
        self,
        until: date,
        account_ids: frozenset[int] | None = None,
        *,
        session: Session | None = None,
        extra_instruments: frozenset[int] = frozenset(),
        dates: DateBasis = "value",
    ) -> Ledger:
        """Build the immutable ledger up to `until` (inclusive).

        With `account_ids`, the ledger contains those accounts plus every account linked to them
        (settlement, cash account, transfer peers; transitively), so results for the requested
        accounts are exact. With `session` the read happens in that session (it sees its own
        pending writes); otherwise in a new one. `extra_instruments` adds instruments (and their
        prices) that no loaded movement uses, e.g. the lines of a declared position.

        Each movement carries in `trade_date` the date it counts on (`balance_date`). Comparing
        with what the bank declares needs `dates="movement"`: a statement balance follows the
        movement dates.
        """
        if session is not None:
            return self._load(session, until, account_ids, extra_instruments, dates)
        with self._factory() as own:
            return self._load(own, until, account_ids, extra_instruments, dates)

    def _load(
        self,
        session: Session,
        until: date,
        account_ids: frozenset[int] | None,
        extra_instruments: frozenset[int],
        dates: DateBasis,
    ) -> Ledger:
        base = self._base_currency(session)
        scope = (
            None if account_ids is None else self._related_accounts(session, frozenset(account_ids))
        )
        accounts = self._load_accounts(session, scope)
        movements = self._load_movements(session, until, scope, dates)
        instrument_ids = {mv.instrument_id for mv in movements if mv.instrument_id is not None}
        instrument_ids |= extra_instruments
        instruments = self._load_instruments(
            session, None if scope is None else frozenset(instrument_ids)
        )
        prices = self._load_prices(
            session, until, None if scope is None else frozenset(instrument_ids)
        )
        fx = EcbFxSeries(base, self._load_fx(session, until))
        return Ledger(
            base_currency=base,
            accounts=accounts,
            instruments=instruments,
            movements=movements,
            prices=prices,
            fx=fx,
            transfer_groups=self._load_transfer_groups(session, scope),
            deposits=load_deposit_links(session, until, scope, dates),
        )

    @staticmethod
    def _load_transfer_groups(
        session: Session, scope: frozenset[int] | None
    ) -> tuple[TransferGroup, ...]:
        """The applied securities groups (SPEC 6.8.11): ordinal 0 is the single leg, the rest
        follow by ordinal with their frozen weight. With a `scope` (closed over the accounts of
        every group, `_related_accounts`), only the groups with a leg in it."""
        match, leg = m.MovementMatch, m.MovementMatchLeg
        rows = session.execute(
            select(
                leg.match_id, match.shape, leg.ordinal, leg.movement_id, leg.weight,
                m.Movement.account_id,
            )
            .join(match, match.id == leg.match_id)
            .join(m.Movement, m.Movement.id == leg.movement_id)
            .where(
                match.kind == m.MatchKind.SECURITY_TRANSFER,
                match.status == m.MatchStatus.APPLIED,
            )
            .order_by(leg.match_id, leg.ordinal)
        )  # fmt: skip
        shapes: dict[int, GroupShape] = {}
        singles: dict[int, int] = {}
        many: dict[int, list[tuple[int, Money]]] = {}
        wanted: set[int] = set()
        for match_id, shape, ordinal, movement_id, weight, account_id in rows:
            shapes[match_id] = "one_to_many" if shape == "one_to_many" else "many_to_one"
            if ordinal == 0:
                singles[match_id] = movement_id
            else:
                many.setdefault(match_id, []).append((movement_id, weight))
            if scope is None or account_id in scope:
                wanted.add(match_id)
        return tuple(
            TransferGroup(i, shapes[i], singles[i], tuple(many.get(i, ())))
            for i in sorted(wanted)
            if i in singles
        )

    # ------------------------------------------------------------------ income and expenses (4b)

    def load_categories(self, *, session: Session | None = None) -> dict[int, CategoryInfo]:
        """Every category (archived ones too: they still classify old movements), by id."""
        if session is not None:
            return self._load_categories(session)
        with self._factory() as own:
            return self._load_categories(own)

    @staticmethod
    def _load_categories(session: Session) -> dict[int, CategoryInfo]:
        return {
            c.id: CategoryInfo(id=c.id, parent_id=c.parent_id, kind=c.kind.value)
            for c in session.scalars(select(m.Category).order_by(m.Category.id))
        }

    def load_category_rules(self, *, session: Session | None = None) -> list[CategoryRuleSpec]:
        """Active rules in evaluation order (priority, then id)."""
        if session is not None:
            return self._load_category_rules(session)
        with self._factory() as own:
            return self._load_category_rules(own)

    @staticmethod
    def _load_category_rules(session: Session) -> list[CategoryRuleSpec]:
        stmt = (
            select(m.CategoryRule)
            .where(m.CategoryRule.active.is_(True))
            .order_by(m.CategoryRule.priority, m.CategoryRule.id)
        )
        return [
            CategoryRuleSpec(
                id=r.id,
                priority=r.priority,
                field=r.field.value,
                op=r.op.value,
                value=r.value,
                sign=r.sign.value,
                account_id=r.account_id,
                category_id=r.category_id,
            )
            for r in session.scalars(stmt)
        ]

    def load_planned_items(self, *, session: Session | None = None) -> list[PlannedItemInfo]:
        if session is not None:
            return self._load_planned_items(session)
        with self._factory() as own:
            return self._load_planned_items(own)

    @staticmethod
    def _load_planned_items(session: Session) -> list[PlannedItemInfo]:
        return [
            planned_item_info(p)
            for p in session.scalars(select(m.PlannedItem).order_by(m.PlannedItem.id))
        ]

    @staticmethod
    def _base_currency(session: Session) -> str:
        raw = session.execute(
            select(m.Setting.value).where(m.Setting.key == "base_currency")
        ).scalar_one_or_none()
        if raw is None:
            return DEFAULT_BASE_CURRENCY
        value = json.loads(raw)
        if not isinstance(value, str) or len(value) != 3:
            raise ValueError("invalid base_currency setting")
        return value

    @staticmethod
    def _load_accounts(session: Session, scope: frozenset[int] | None) -> dict[int, AccountInfo]:
        stmt: Select[m.Account] = select(m.Account).order_by(m.Account.id)
        if scope is not None:
            stmt = stmt.where(m.Account.id.in_(scope))
        accounts = session.scalars(stmt).all()
        shares: dict[int, dict[int, Decimal]] = {}
        for acc_id, holder_id, pct in session.execute(
            select(m.AccountHolder.account_id, m.AccountHolder.holder_id, m.AccountHolder.share_pct)
        ):
            shares.setdefault(acc_id, {})[holder_id] = pct
        return {
            a.id: AccountInfo(
                id=a.id,
                institution_id=a.institution_id,
                type=a.type.value,
                currency=a.currency,
                cash_tracking=a.cash_tracking,
                settlement_account_id=a.settlement_account_id,
                shares=shares.get(a.id, {}),
                counts_as_liquidity=a.counts_as_liquidity,
                maturity_on=a.maturity_on,
                track_cashflow=a.track_cashflow,
            )
            for a in accounts
        }

    def by_movement_date(self, household: Ledger, until: date, *, session: Session) -> Ledger:
        """What ``load(until, dates="movement")`` gives, from the ledger of the whole household
        already read up to `until` by value date. Only the movements with another date are read.
        If no movement has one, the ledger given comes back as it is, also what is after `until`."""
        day = balance_date()
        booked: dict[int, date] = {
            movement_id: on
            for movement_id, on in session.execute(
                select(m.Movement.id, m.Movement.trade_date).where(
                    day != m.Movement.trade_date,
                    or_(day <= until, m.Movement.trade_date <= until),
                )
            )
        }
        if not booked:
            return household
        rows = [
            replace(x, trade_date=booked[x.id]) if x.id in booked else x
            for x in household.movements
        ]
        later = booked.keys() - {x.id for x in household.movements}  # value date after `until`
        for chunk in _chunks(sorted(later)):
            rows += self._load_movements(session, until, None, "movement", ids=chunk)
        return replace(
            household,
            movements=sorted((x for x in rows if x.trade_date <= until), key=movement_order_key),
            deposits=load_deposit_links(session, until, None, "movement"),
        )

    @staticmethod
    def _load_movements(
        session: Session,
        until: date,
        scope: frozenset[int] | None,
        dates: DateBasis,
        *,
        ids: Sequence[int] | None = None,
    ) -> list[MovementRow]:
        # Plain columns, not ORM objects: no identity map or attribute instrumentation for
        # thousands of rows (the ledger is loaded on every summary computation, SPEC 12).
        # The order of the columns is the order of the `MovementRow` fields.
        day = _day_column(dates)
        stmt: Select[*tuple[Any, ...]] = select(
            m.Movement.id,
            m.Movement.account_id,
            m.Movement.instrument_id,
            m.Movement.type,
            day,
            m.Movement.seq,
            m.Movement.units,
            m.Movement.price,
            m.Movement.amount,
            m.Movement.currency,
            m.Movement.amount_base,
            m.Movement.fee,
            m.Movement.tax,
            m.Movement.cost_override,
            m.Movement.cash_account_id,
            m.Movement.transfer_peer_id,
            m.Movement.split_from,
            m.Movement.split_to,
        ).where(day <= until)
        if scope is not None:
            stmt = stmt.where(m.Movement.account_id.in_(scope))
        if ids is not None:
            stmt = stmt.where(m.Movement.id.in_(ids))
        rows = [MovementRow(*r) for r in session.execute(stmt)]
        rows.sort(key=lambda r: (r.trade_date, MOVEMENT_DAY_ORDER[r.type], r.seq, r.id))
        return rows

    @staticmethod
    def _load_instruments(
        session: Session, ids: frozenset[int] | None
    ) -> dict[int, InstrumentInfo]:
        stmt = select(m.Instrument).order_by(m.Instrument.id)
        if ids is not None:
            stmt = stmt.where(m.Instrument.id.in_(ids))
        return {
            i.id: InstrumentInfo(
                id=i.id,
                currency=i.currency,
                kind=cast(InstrumentKind, i.kind),
                asset_class=cast(AssetClass, i.asset_class),
            )
            for i in session.scalars(stmt)
        }

    @staticmethod
    def _load_prices(
        session: Session, until: date, ids: frozenset[int] | None
    ) -> BisectPriceSeries:
        stmt = select(m.Price.instrument_id, m.Price.on_date, m.Price.price).where(
            m.Price.needs_review.is_(False), m.Price.on_date <= until
        )
        if ids is not None:
            stmt = stmt.where(m.Price.instrument_id.in_(ids))
        return BisectPriceSeries((i, d, p) for i, d, p in session.execute(stmt))

    @staticmethod
    def _load_fx(session: Session, until: date) -> list[tuple[str, date, Decimal]]:
        stmt = select(m.FxRate.currency, m.FxRate.on_date, m.FxRate.per_eur).where(
            m.FxRate.on_date <= until
        )
        return [(c, d, r) for c, d, r in session.execute(stmt)]

    # ----------------------------------------------------------------- cache

    def invalidate_cache(
        self,
        account_ids: frozenset[int],
        from_date: date,
        *,
        instrument_ids: frozenset[int] = frozenset(),
    ) -> None:
        """Delete cached rows (see `_invalidate_cache`) and bump the invalidation generation
        before and after, so a refill that computed from an older ledger discards its rows."""
        bump_cache_generation()
        try:
            self._invalidate_cache(account_ids, from_date, instrument_ids=instrument_ids)
        finally:
            bump_cache_generation()

    def _invalidate_cache(
        self,
        account_ids: frozenset[int],
        from_date: date,
        *,
        instrument_ids: frozenset[int] = frozenset(),
    ) -> None:
        """Delete cached rows with `on_date >= from_date` for the accounts and their related ones.

        Related = linked accounts (see `_related_accounts`), the accounts that hold an
        instrument of the change (see `_instrument_accounts`), and the counterparties that
        appear in cached `daily_flow` rows touching them. `instrument_ids` names instruments of
        movements that no longer exist (a deletion, or the old instrument of an edit).
        """
        with self._factory.begin() as session:
            scope = self._related_accounts(session, frozenset(account_ids))
            for chunk in _chunks(sorted(scope)):  # a value date before the movement date
                earlier = session.scalar(
                    select(func.min(m.Movement.value_date)).where(
                        m.Movement.account_id.in_(chunk), m.Movement.trade_date >= from_date
                    )
                )
                if earlier is not None and earlier < from_date:
                    from_date = earlier
            shared = self._instrument_accounts(session, scope, from_date, instrument_ids)
            if shared - scope:
                scope = self._related_accounts(session, scope | shared)
            counterparties: set[int] = set()
            for chunk in _chunks(sorted(scope)):
                for from_id, to_id in session.execute(
                    select(m.DailyFlow.from_account_id, m.DailyFlow.to_account_id).where(
                        m.DailyFlow.on_date >= from_date,
                        or_(
                            m.DailyFlow.from_account_id.in_(chunk),
                            m.DailyFlow.to_account_id.in_(chunk),
                        ),
                    )
                ):
                    counterparties.update(x for x in (from_id, to_id) if x is not None)
            if counterparties - scope:
                scope = self._related_accounts(session, scope | counterparties)
            for chunk in _chunks(sorted(scope)):
                session.execute(
                    delete(m.DailyAccountValue).where(
                        m.DailyAccountValue.account_id.in_(chunk),
                        m.DailyAccountValue.on_date >= from_date,
                    )
                )
                session.execute(
                    delete(m.DailyFlow).where(
                        m.DailyFlow.on_date >= from_date,
                        or_(
                            m.DailyFlow.from_account_id.in_(chunk),
                            m.DailyFlow.to_account_id.in_(chunk),
                        ),
                    )
                )

    @staticmethod
    def _instrument_accounts(
        session: Session, scope: frozenset[int], from_date: date, extra: frozenset[int]
    ) -> frozenset[int]:
        """Accounts holding an instrument moved in `scope` on or after `from_date` (or in
        `extra`).

        A movement of an instrument changes the value of that instrument in every account: its
        implicit price values the positions without a price (SPEC 5.3), and a split rescales the
        prices of the instrument on and after its date (SPEC 5.4).
        """
        instruments = set(extra)
        for chunk in _chunks(sorted(scope)):
            instruments.update(
                i
                for i in session.scalars(
                    select(m.Movement.instrument_id)
                    .where(
                        m.Movement.account_id.in_(chunk),
                        m.Movement.trade_date >= from_date,
                        m.Movement.instrument_id.is_not(None),
                    )
                    .distinct()
                )
                if i is not None
            )
        accounts: set[int] = set()
        for chunk in _chunks(sorted(instruments)):
            accounts.update(
                session.scalars(
                    select(m.Movement.account_id)
                    .where(m.Movement.instrument_id.in_(chunk))
                    .distinct()
                )
            )
        return frozenset(accounts)

    def clear_cache(self) -> None:
        """Delete the whole cache: a change that affects every value (base currency, the
        `stale_price_days` flags)."""
        with self._factory.begin() as session:
            session.execute(delete(m.DailyAccountValue))
            session.execute(delete(m.DailyFlow))

    def write_daily_values(self, rows: Sequence[DailyAccountValueRow]) -> None:
        if not rows:
            return
        payload = [
            {
                "account_id": r.account_id,
                "on_date": r.on_date,
                "value_base": r.value_base,
                "cost_base": r.cost_base,
                "flags": r.flags,
            }
            for r in rows
        ]
        with self._factory.begin() as session:
            session.execute(insert(m.DailyAccountValue).prefix_with("OR REPLACE"), payload)

    def write_daily_flows(self, rows: Sequence[DailyFlowRow]) -> None:
        if not rows:
            return
        payload = [
            {
                "on_date": r.on_date,
                "from_account_id": r.from_account_id,
                "to_account_id": r.to_account_id,
                "value_base": r.value_base,
            }
            for r in rows
        ]
        with self._factory.begin() as session:
            session.execute(insert(m.DailyFlow).prefix_with("OR REPLACE"), payload)


def _day_column(dates: DateBasis) -> ColumnElement[date]:
    if dates == "value":
        return balance_date()
    return cast(ColumnElement[date], m.Movement.trade_date)


def planned_item_info(p: m.PlannedItem) -> PlannedItemInfo:
    return PlannedItemInfo(
        id=p.id,
        direction=p.direction.value,
        amount=p.amount,
        amount_min=p.amount_min,
        amount_max=p.amount_max,
        fixed=p.amount_kind is m.AmountKind.FIXED,
        currency=p.currency,
        first_due=p.first_due,
        recurrence=p.recurrence.value,
        months=frozenset() if p.months is None else frozenset(int(x) for x in p.months.split(",")),
        until=p.until,
        tracked_from=p.tracked_from,
        category_id=p.category_id,
        account_id=p.account_id,
        counterparty_key=p.counterparty_key,
        active=p.active,
        # that of a detected item is who pays it; one made by hand only has what it replaces
        any_payer=p.counterparty_key is not None and p.origin is m.PlannedOrigin.MANUAL,
    )


def load_fx_series(session: Session, base_currency: str) -> EcbFxSeries:
    """Every stored exchange rate (reports and forecast also convert future-dated rows)."""
    rows = session.execute(select(m.FxRate.currency, m.FxRate.on_date, m.FxRate.per_eur))
    return EcbFxSeries(base_currency, ((c, d, r) for c, d, r in rows))


def base_currency(session: Session) -> str:
    return SqlLedgerRepository._base_currency(session)


DEFAULT_HORIZON_MONTHS = 12


def liquidity_horizon_months(session: Session) -> int:
    """The ``liquidity_horizon_months`` setting (SPEC 5.8): 1-120, 12 when absent or invalid."""
    row = session.get(m.Setting, "liquidity_horizon_months")
    if row is None:
        return DEFAULT_HORIZON_MONTHS
    try:
        value = json.loads(row.value)
    except ValueError:
        return DEFAULT_HORIZON_MONTHS
    if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 120:
        return value
    return DEFAULT_HORIZON_MONTHS


def load_deposit_links(
    session: Session, until: date, scope: frozenset[int] | None, dates: DateBasis = "value"
) -> tuple[DepositLink, ...]:
    """The deposits for the engine (0.1.0.dev13): a closing entry after `until` is not in the
    ledger, so such a deposit lasts until the day after `until`. The withholding is the gross
    interest minus the net one when the gross is known, else the percentage of the deposit."""
    query = select(
        m.Deposit.open_movement_id,
        m.Deposit.close_movement_id,
        m.Deposit.principal,
        m.Deposit.gross_interest,
        m.Deposit.withholding_pct,
        _day_column(dates),
        m.Movement.amount,
        m.Deposit.matures_on,
        m.Deposit.account_id,
        m.Deposit.currency,
    ).outerjoin(
        m.Movement,
        and_(
            m.Movement.id == m.Deposit.close_movement_id,
            m.Movement.type == MovementType.CONTRIBUTION,
        ),
    )
    opened = select(m.Movement.id).where(
        _day_column(dates) <= until, m.Movement.type == MovementType.WITHDRAWAL
    )
    query = query.where(m.Deposit.open_movement_id.in_(opened))
    if scope is not None:
        query = query.where(m.Deposit.account_id.in_(sorted(scope)))
    out: list[DepositLink] = []
    for row in session.execute(query.order_by(m.Deposit.id)):
        open_id, close_id, principal, gross, pct, closed_on, amount, matures, account, ccy = row
        if close_id is not None and closed_on is not None and closed_on <= until:
            tax = withholding(amount - principal, gross, pct)
            out.append(DepositLink(open_id, close_id, principal, closed_on, tax, matures,
                                   account, ccy))  # fmt: skip
        else:
            back = until + timedelta(days=1)
            out.append(
                DepositLink(open_id, None, principal, back, matures_on=matures,
                            account_id=account, currency=ccy)
            )  # fmt: skip
    return tuple(out)


def deposit_withholding_pct(session: Session) -> Decimal | None:
    """The percentage a new deposit starts with (setting, empty or 0 = none). Each deposit keeps
    its own (0020), so changing it never alters one already created."""
    raw = session.scalar(select(m.Setting.value).where(m.Setting.key == "deposit_withholding_pct"))
    if raw is None:
        return None
    try:
        value = Decimal(str(json.loads(raw)))
    except (ValueError, ArithmeticError):
        return None
    return value if 0 < value < 100 else None


def foreign_movements() -> Select[int]:
    """The movements of an advance to justify without own part (SPEC 16.3.10): all their money is
    someone else's, so they are not income or expenses and have nothing to categorize."""
    zero = Decimal(0)
    return select(m.AdvanceItem.movement_id).where(
        m.AdvanceItem.own_amount == zero, m.AdvanceItem.closing_amount == zero
    )


def categorizable_condition() -> ColumnElement[bool]:
    """SQL form of ``is_categorizable`` (SPEC 5.10): a type of ``CATEGORIZABLE_TYPES``, no
    instrument, and an account with ``track_cashflow``. The only definition for filters. The
    withdrawal that opens a deposit is not a flow, so it is left out (0.1.0.dev13), like the
    money of others."""
    return (
        m.Movement.type.in_(sorted(CATEGORIZABLE_TYPES, key=lambda t: t.value))
        & m.Movement.instrument_id.is_(None)
        & exists().where(m.Account.id == m.Movement.account_id, m.Account.track_cashflow.is_(True))
        & m.Movement.id.not_in(select(m.Deposit.open_movement_id))
        & m.Movement.id.not_in(foreign_movements())
    )


def uncategorized_condition() -> ColumnElement[bool]:
    """A categorizable movement without category (SPEC 5.10). The closing entry of a deposit
    counts as interest whatever its category, and what is linked to a loan (payments, early
    repayments and disbursements) as debt, interest and fees: they have nothing to categorize."""
    closes = select(m.Deposit.close_movement_id).where(m.Deposit.close_movement_id.is_not(None))
    of_loans = select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
    )
    return (
        m.Movement.category_id.is_(None)
        & categorizable_condition()
        & m.Movement.id.not_in(closes)
        & m.Movement.id.not_in(of_loans)
    )
