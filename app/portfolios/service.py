"""The portfolios of the user, their positions and targets, the fees of the brokers, the yearly
cost of the instruments and the references (SPEC 16.4.2). Names and amounts: never in logs or
audit.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import HOUSEHOLD, Engine
from app.core.calc.allocation import FeeRule
from app.core.calc.flags import Flag
from app.core.calc.numeric import HUNDRED, ZERO, calc_context
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import (
    POSITIONS_SCOPE_MAX,
    Actor,
    InstrumentKind,
    Money,
    Pct,
    Rate,
    Scope,
    Units,
    positions_scope,
)
from app.db import models as m
from app.db.audit import acting_as
from app.db.types import utc_now_text
from app.portfolios.scopes import positions_in
from app.portfolios.types import Missing, ReportScope

Group = Literal["funds", "listed", "other"]  # only for the eyes (SPEC 16.4.2)
GROUP_OF: Mapping[str, Group] = {
    "fund": "funds", "stock": "listed", "etf": "listed", "etc": "listed",
    "bond": "other", "pension_plan": "other", "other": "other",
}  # fmt: skip
GROUPS: Final[tuple[Group, ...]] = ("funds", "listed", "other")
Position = tuple[int, int]  # account, instrument


class PortfolioError(ValueError):
    """`code`: E_NOT_FOUND, E_PORTFOLIO_NAME (taken), E_PORTFOLIO_POSITION (in another one, or not
    a position), E_PORTFOLIO_TARGETS (neither all empty nor 100 in all), E_PORTFOLIO_BUY_ACCOUNT
    (wanted, not held and without an account to buy it in), E_REFERENCE_PARTS, E_REFERENCE_NAME,
    E_PORTFOLIO_VALUE (out of range), E_PORTFOLIO_SCOPE_LIMIT (more positions than one scope)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PortfolioInput:
    name: str
    band_points: Pct = Decimal(5)
    band_ratio: Decimal = Decimal("0.25")
    max_sale_cost: Money = Decimal(0)
    price_buffer_pct: Pct = Decimal(0)
    reference_id: int | None = None


@dataclass(frozen=True)
class TargetInput:
    instrument_id: int
    target_pct: Pct | None
    min_buy: Money = Decimal(0)
    fractional: bool = False
    tax_free_switch: bool | None = None
    buy_account_id: int | None = None


@dataclass(frozen=True)
class ReferenceInput:
    """`parts` of a mix, instrument -> weight; or the yearly rate of a fixed one."""

    name: str
    parts: Mapping[int, Pct] | None = None
    annual_rate_pct: Pct | None = None


@dataclass(frozen=True)
class ReferenceView:
    id: int
    name: str
    parts: Mapping[int, Pct]
    annual_rate_pct: Pct | None
    portfolios: int  # that use it


@dataclass(frozen=True)
class PositionView:
    """A position of a portfolio, or an instrument with a target that is not held (units 0)."""

    account_id: int | None
    instrument_id: int
    kind: InstrumentKind
    group: Group
    units: Units
    value: Money | None  # None: no price or no exchange rate
    cost: Money | None  # None as the value
    price_on: date | None
    pct: Pct | None  # of the whole portfolio
    flags: int = 0


@dataclass(frozen=True)
class GroupTotal:
    group: Group
    value: Money
    cost: Money
    pct: Pct


@dataclass(frozen=True)
class PortfolioRow:
    id: int
    name: str
    archived: bool
    positions: int
    value: Money
    cost: Money
    has_targets: bool


@dataclass(frozen=True)
class PortfolioDetail:
    id: int
    settings: PortfolioInput
    archived: bool
    scope: Scope | None  # None: it has no positions
    value: Money
    cost: Money
    unrealized: Money
    twr: Rate | None  # since its first movement, as `xirr` and `points`
    xirr: Rate | None
    positions: Sequence[PositionView]
    groups: Sequence[GroupTotal]  # in the order funds, listed, other; only those there are
    targets: Mapping[int, TargetInput]
    points: Sequence[tuple[date, Money, Money]]  # day, value, cost
    missing: Sequence[Missing] = ()


@dataclass(frozen=True)
class Proposal:
    """A portfolio for a securities account that has none: created with a button."""

    account_id: int
    positions: int


# --------------------------------------------------------------------------- what is written


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


_Name = Annotated[PlainText, Field(min_length=1, max_length=80)]
_Amount = Annotated[Decimal, Field(ge=0, max_digits=15, decimal_places=4)]
_Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]
_Id = Annotated[int, Field(gt=0)]


class _Portfolio(_Strict):
    name: _Name
    band_points: _Percent
    band_ratio: Annotated[Decimal, Field(ge=0, le=1, decimal_places=4)]
    max_sale_cost: _Amount
    price_buffer_pct: Annotated[Decimal, Field(ge=0, le=20, decimal_places=4)]
    reference_id: _Id | None


class _Target(_Strict):
    instrument_id: _Id
    target_pct: _Percent | None
    min_buy: _Amount
    fractional: bool
    tax_free_switch: bool | None
    buy_account_id: _Id | None


class _Reference(_Strict):
    name: _Name
    parts: dict[_Id, Annotated[Decimal, Field(gt=0, le=100, decimal_places=4)]] | None
    annual_rate_pct: Annotated[Decimal, Field(ge=-20, le=100, decimal_places=4)] | None


class _Fee(_Strict):
    fixed: _Amount
    pct: _Percent
    minimum: _Amount


class _AnnualCost(_Strict):
    pct: Annotated[Decimal, Field(ge=0, le=20, decimal_places=4)] | None


def _checked[M: _Strict](model: type[M], values: Mapping[str, Any]) -> M:
    try:
        return model.model_validate(dict(values))
    except ValidationError:  # its text carries what was typed
        raise PortfolioError("E_PORTFOLIO_VALUE") from None


# --------------------------------------------------------------------------- what is held


@dataclass(frozen=True)
class Held:
    """A position today. What is on its way to it, in a switch, is in its value and its cost."""

    units: Units
    value: Money
    cost: Money
    price_on: date | None
    flags: int

    @property
    def priced(self) -> bool:
        """With a real price, not the one of its last movement."""
        return not self.flags & Flag.UNPRICED


def held_today(engine: Engine) -> dict[Position, Held]:
    out: dict[Position, Held] = {}
    with calc_context():
        for h in engine.calc.holdings(HOUSEHOLD, engine.today):
            if h.instrument_id is None:
                continue
            key = (h.account_id, h.instrument_id)
            old = out.get(key, Held(ZERO, ZERO, ZERO, None, 0))
            out[key] = Held(
                old.units + (h.units or ZERO),
                old.value + h.value_base,
                old.cost + (h.cost_base or ZERO),
                h.price_date or old.price_on,
                old.flags | h.flags,
            )
    return out


def left_out(session: Session, engine: Engine) -> set[Position]:
    """The positions of the accounts that the engine leaves out for lack of an exchange rate."""
    accounts = engine.gaps.account_ids
    if not accounts:
        return set()
    rows = session.execute(
        select(m.Movement.account_id, m.Movement.instrument_id)
        .where(m.Movement.account_id.in_(accounts), m.Movement.instrument_id.is_not(None))
        .distinct()
    )
    return {(account, instrument) for account, instrument in rows if instrument is not None}


def _found[R](session: Session, model: type[R], key: int) -> R:
    row = session.get(model, key)
    if row is None:
        raise PortfolioError("E_NOT_FOUND")
    return row


def _settings(row: m.Portfolio) -> PortfolioInput:
    return PortfolioInput(
        row.name,
        row.band_points,
        row.band_ratio,
        row.max_sale_cost,
        row.price_buffer_pct,
        row.reference_id,
    )


def _targets(session: Session, portfolio_id: int) -> dict[int, TargetInput]:
    rows = session.scalars(
        select(m.PortfolioTarget)
        .where(m.PortfolioTarget.portfolio_id == portfolio_id)
        .order_by(m.PortfolioTarget.instrument_id)
    )
    return {
        x.instrument_id: TargetInput(
            x.instrument_id,
            x.target_pct,
            x.min_buy,
            x.fractional,
            x.tax_free_switch,
            x.buy_account_id,
        )
        for x in rows
    }


def _positions(session: Session, portfolio_id: int) -> dict[Position, m.PortfolioPosition]:
    rows = session.scalars(
        select(m.PortfolioPosition).where(m.PortfolioPosition.portfolio_id == portfolio_id)
    )
    return {(x.account_id, x.instrument_id): x for x in rows}


class PortfolioService:
    def __init__(self, factory: sessionmaker[Session], engine: Callable[[Actor], Engine]) -> None:
        self._factory = factory
        self._engine = engine

    # ------------------------------------------------------------------ reading (V)

    def rows(self, actor: Actor) -> Sequence[PortfolioRow]:
        """By name, the archived ones last."""
        require_viewer(actor)
        held = held_today(self._engine(actor))
        with self._factory() as session:
            portfolios = session.scalars(select(m.Portfolio)).all()
            members: dict[int, list[Held]] = {x.id: [] for x in portfolios}
            for x in session.scalars(select(m.PortfolioPosition)):
                if (found := held.get((x.account_id, x.instrument_id))) is not None:
                    members[x.portfolio_id].append(found)
            aimed = set(
                session.scalars(
                    select(m.PortfolioTarget.portfolio_id).where(
                        m.PortfolioTarget.target_pct.is_not(None)
                    )
                )
            )
        with calc_context():
            return [
                PortfolioRow(
                    x.id,
                    x.name,
                    x.archived_at is not None,
                    len(members[x.id]),
                    sum((h.value for h in members[x.id]), ZERO),
                    sum((h.cost for h in members[x.id]), ZERO),
                    x.id in aimed,
                )
                for x in sorted(
                    portfolios, key=lambda p: (p.archived_at is not None, p.name.casefold())
                )
            ]

    def proposals(self, actor: Actor) -> Sequence[Proposal]:
        """One for each account with positions, while none of them is in a portfolio."""
        require_viewer(actor)
        held = held_today(self._engine(actor))
        with self._factory() as session:
            used = set(session.scalars(select(m.PortfolioPosition.account_id)))
        count: dict[int, int] = {}
        for account_id, _ in held:
            if account_id not in used:
                count[account_id] = count.get(account_id, 0) + 1
        return [Proposal(a, n) for a, n in sorted(count.items())]

    def plan_inputs(
        self, actor: Actor, portfolio_id: int
    ) -> tuple[PortfolioInput, Mapping[int, TargetInput]]:
        """The settings of a portfolio and its targets, without its figures."""
        require_viewer(actor)
        with self._factory() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            return _settings(row), _targets(session, portfolio_id)

    def detail(self, actor: Actor, portfolio_id: int) -> PortfolioDetail:
        """What was sold out is in the return and the chart, not in the list of positions."""
        require_viewer(actor)
        engine = self._engine(actor)
        held = held_today(engine)
        with self._factory() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            targets = _targets(session, portfolio_id)
            members = set(_positions(session, portfolio_id))
            ever = positions_in(session, engine, ReportScope("portfolio", portfolio_id))
            missing = [
                Missing("fx", instrument, account)
                for account, instrument in sorted(members & left_out(session, engine))
            ]
        now = {key: held[key] for key in sorted(ever) if key in held}
        wanted = [i for i in targets if all(i != instrument for _, instrument in now)]
        for (account, instrument), h in now.items():
            if h.flags & Flag.UNRELIABLE:
                missing.append(Missing("negative_units", instrument, account, engine.today))
            if not h.priced:
                missing.append(Missing("price", instrument, account, engine.today))
        with calc_context():
            total = sum((h.value for h in now.values()), ZERO)
            cost = sum((h.cost for h in now.values()), ZERO)
            views = [self._view(engine, key, h, total) for key, h in now.items()]
            views += [self._not_held(engine, i) for i in wanted]
        scope = positions_scope(ever) if ever else None
        twr, xirr, points = self._history(engine, scope, ever)
        return PortfolioDetail(
            id=row.id,
            settings=_settings(row),
            archived=row.archived_at is not None,
            scope=scope,
            value=total,
            cost=cost,
            unrealized=total - cost,
            twr=twr,
            xirr=xirr,
            positions=views,
            groups=_groups(views, total),
            targets=targets,
            points=points,
            missing=missing,
        )

    @staticmethod
    def _view(engine: Engine, key: Position, h: Held, total: Money) -> PositionView:
        kind = engine.ledger.instruments[key[1]].kind
        valued = h.priced or h.price_on is not None or h.value != 0
        return PositionView(
            account_id=key[0],
            instrument_id=key[1],
            kind=kind,
            group=GROUP_OF[kind],
            units=h.units,
            value=h.value if valued else None,
            cost=h.cost if valued else None,
            price_on=h.price_on,
            pct=(h.value * HUNDRED / total if total else ZERO) if valued else None,
            flags=h.flags,
        )

    @staticmethod
    def _not_held(engine: Engine, instrument_id: int) -> PositionView:
        kind = engine.ledger.instruments[instrument_id].kind
        _, price_on, flags = engine.calc.price_on(instrument_id, engine.today)
        return PositionView(
            None, instrument_id, kind, GROUP_OF[kind], ZERO, ZERO, ZERO, price_on, ZERO, flags
        )

    @staticmethod
    def _history(
        engine: Engine, scope: Scope | None, ever: Mapping[Position, Decimal]
    ) -> tuple[Rate | None, Rate | None, Sequence[tuple[date, Money, Money]]]:
        first = min(
            (
                x.trade_date
                for x in engine.ledger.movements
                if x.instrument_id is not None and (x.account_id, x.instrument_id) in ever
            ),
            default=None,
        )
        if scope is None or first is None:
            return None, None, ()
        figures = engine.period(scope, first, engine.today)
        daily = engine.calc.daily(scope, first, engine.today)
        return figures.twr, figures.xirr, [(p.on, p.value, p.cost) for p in daily]

    def free_positions(self, actor: Actor) -> Sequence[Position]:
        """(account, instrument) held today and in no portfolio."""
        require_viewer(actor)
        held = held_today(self._engine(actor))
        with self._factory() as session:
            return sorted(set(held) - self._taken(session))

    @staticmethod
    def _taken(session: Session) -> set[Position]:
        rows = session.execute(
            select(m.PortfolioPosition.account_id, m.PortfolioPosition.instrument_id)
        )
        return {(account, instrument) for account, instrument in rows}

    def references(self, actor: Actor) -> Sequence[ReferenceView]:
        require_viewer(actor)
        with self._factory() as session:
            rows = session.scalars(select(m.Reference)).all()
            parts: dict[int, dict[int, Pct]] = {x.id: {} for x in rows}
            for part in session.scalars(
                select(m.ReferencePart).order_by(m.ReferencePart.instrument_id)
            ):
                parts[part.reference_id][part.instrument_id] = part.weight_pct
            used = {
                reference: n
                for reference, n in session.execute(
                    select(m.Portfolio.reference_id, func.count()).group_by(
                        m.Portfolio.reference_id
                    )
                )
            }
        return [
            ReferenceView(x.id, x.name, parts[x.id], x.annual_rate_pct, used.get(x.id, 0))
            for x in sorted(rows, key=lambda r: r.name.casefold())
        ]

    def broker_fee(self, actor: Actor, account_id: int) -> FeeRule | None:
        """In the currency of the account; None: not written."""
        require_viewer(actor)
        with self._factory() as session:
            _found(session, m.Account, account_id)
            row = session.get(m.AccountBrokerFee, account_id)
            return None if row is None else FeeRule(row.fixed, row.pct, row.minimum)

    # ------------------------------------------------------------------ writing (A)

    def create(self, actor: Actor, data: PortfolioInput) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            return self._create(session, data).id

    def create_from_account(self, actor: Actor, account_id: int, name: str) -> int:
        """With all the positions of the account that are in no portfolio, also those sold out:
        what they gained is part of the result."""
        require_admin(actor)
        engine = self._engine(actor)
        with acting_as(actor), self._factory.begin() as session:
            _found(session, m.Account, account_id)
            ever = {(account_id, i) for i in engine.calc.position_instruments(account_id)}
            free = ever - self._taken(session)
            if not free:
                raise PortfolioError("E_PORTFOLIO_POSITION")
            row = self._create(session, PortfolioInput(name))
            self._join(session, row.id, free)
            return row.id

    def _create(self, session: Session, data: PortfolioInput) -> m.Portfolio:
        row = m.Portfolio(**self._portfolio_values(session, data, None))
        session.add(row)
        session.flush()
        return row

    @staticmethod
    def _portfolio_values(
        session: Session, data: PortfolioInput, portfolio_id: int | None
    ) -> dict[str, Any]:
        values = _checked(_Portfolio, asdict(data)).model_dump()
        same = session.scalar(select(m.Portfolio.id).where(m.Portfolio.name == values["name"]))
        if same not in (None, portfolio_id):
            raise PortfolioError("E_PORTFOLIO_NAME")
        if values["reference_id"] is not None:
            _found(session, m.Reference, values["reference_id"])
        return values

    @staticmethod
    def _join(session: Session, portfolio_id: int, positions: set[Position]) -> None:
        for account_id, instrument_id in sorted(positions):
            session.add(
                m.PortfolioPosition(
                    account_id=account_id, instrument_id=instrument_id, portfolio_id=portfolio_id
                )
            )

    def update(self, actor: Actor, portfolio_id: int, data: PortfolioInput) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            for key, value in self._portfolio_values(session, data, portfolio_id).items():
                setattr(row, key, value)

    def archive(self, actor: Actor, portfolio_id: int, archived: bool) -> None:
        """An archived portfolio lets its positions go."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            if archived == (row.archived_at is not None):
                return
            row.archived_at = utc_now_text() if archived else None
            if archived:
                for x in _positions(session, portfolio_id).values():
                    session.delete(x)

    def delete(self, actor: Actor, portfolio_id: int) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            # one by one: a cascade of the database is not in the audit
            for x in _positions(session, portfolio_id).values():
                session.delete(x)
            self._drop_targets(session, portfolio_id)
            session.flush()
            session.delete(row)

    @staticmethod
    def _drop_targets(session: Session, portfolio_id: int, keep: Sequence[int] = ()) -> None:
        for x in session.scalars(
            select(m.PortfolioTarget).where(
                m.PortfolioTarget.portfolio_id == portfolio_id,
                m.PortfolioTarget.instrument_id.not_in(keep),
            )
        ):
            session.delete(x)

    def set_positions(self, actor: Actor, portfolio_id: int, positions: Sequence[Position]) -> None:
        """All the positions of today. Those of the portfolio that were sold out, or that cannot
        be read for lack of an exchange rate, stay: they are not in the list to choose from."""
        require_admin(actor)
        engine = self._engine(actor)
        held = held_today(engine)
        chosen = set(positions)
        with acting_as(actor), self._factory.begin() as session:
            row = _found(session, m.Portfolio, portfolio_id)
            old = _positions(session, portfolio_id)
            new = chosen - set(old)
            known = {
                (account, i)
                for account in {a for a, _ in new}
                for i in engine.calc.position_instruments(account)
            }
            if new and (row.archived_at is not None or new - known or new & self._taken(session)):
                raise PortfolioError("E_PORTFOLIO_POSITION")
            gone = {key for key in old if key in held and key not in chosen}
            if len(old) - len(gone) + len(new) > POSITIONS_SCOPE_MAX:
                raise PortfolioError("E_PORTFOLIO_VALUE")
            for key in gone:
                session.delete(old[key])
            self._join(session, portfolio_id, new)

    def set_targets(self, actor: Actor, portfolio_id: int, targets: Sequence[TargetInput]) -> None:
        """All of them: an instrument that is not here loses its target."""
        require_admin(actor)
        rows = {x.instrument_id: _checked(_Target, asdict(x)) for x in targets}
        aims = [x.target_pct for x in rows.values() if x.target_pct is not None]
        if len(rows) != len(targets) or (
            aims and (len(aims) != len(rows) or sum(aims, ZERO) != HUNDRED)
        ):
            raise PortfolioError("E_PORTFOLIO_TARGETS")
        held = held_today(self._engine(actor))
        with acting_as(actor), self._factory.begin() as session:
            _found(session, m.Portfolio, portfolio_id)
            mine = {i for a, i in _positions(session, portfolio_id) if (a, i) in held}
            self._drop_targets(session, portfolio_id, list(rows))
            for x in rows.values():
                _found(session, m.Instrument, x.instrument_id)
                if x.buy_account_id is not None:
                    _found(session, m.Account, x.buy_account_id)
                elif x.target_pct and x.instrument_id not in mine:
                    raise PortfolioError("E_PORTFOLIO_BUY_ACCOUNT")
                row = session.get(m.PortfolioTarget, (portfolio_id, x.instrument_id))
                if row is None:
                    session.add(m.PortfolioTarget(portfolio_id=portfolio_id, **x.model_dump()))
                    continue
                for key, value in x.model_dump(exclude={"instrument_id"}).items():
                    setattr(row, key, value)

    def save_reference(
        self, actor: Actor, data: ReferenceInput, reference_id: int | None = None
    ) -> int:
        """A mix or a fixed rate, never both; the weights of a mix add up to 100."""
        require_admin(actor)
        parts = None if data.parts is None else dict(data.parts)
        checked = _checked(
            _Reference,
            {"name": data.name, "parts": parts, "annual_rate_pct": data.annual_rate_pct},
        )
        weights = checked.parts or {}
        if (checked.annual_rate_pct is None) != bool(weights) or (
            weights and sum(weights.values(), ZERO) != HUNDRED
        ):
            raise PortfolioError("E_REFERENCE_PARTS")
        with acting_as(actor), self._factory.begin() as session:
            same = session.scalar(select(m.Reference.id).where(m.Reference.name == checked.name))
            if same not in (None, reference_id):
                raise PortfolioError("E_REFERENCE_NAME")
            kind = m.ReferenceKind.MIX if weights else m.ReferenceKind.FIXED
            if reference_id is None:
                row = m.Reference(
                    name=checked.name, kind=kind, annual_rate_pct=checked.annual_rate_pct
                )
                session.add(row)
            else:
                row = _found(session, m.Reference, reference_id)
                row.name, row.kind = checked.name, kind
                row.annual_rate_pct = checked.annual_rate_pct
            session.flush()
            old = {x.instrument_id: x for x in self._parts(session, row.id)}
            for instrument_id in old.keys() - weights.keys():
                session.delete(old[instrument_id])
            for instrument_id, weight in weights.items():
                _found(session, m.Instrument, instrument_id)
                if instrument_id in old:
                    old[instrument_id].weight_pct = weight
                else:
                    session.add(
                        m.ReferencePart(
                            reference_id=row.id, instrument_id=instrument_id, weight_pct=weight
                        )
                    )
            return row.id

    @staticmethod
    def _parts(session: Session, reference_id: int) -> Sequence[m.ReferencePart]:
        return session.scalars(
            select(m.ReferencePart).where(m.ReferencePart.reference_id == reference_id)
        ).all()

    def delete_reference(self, actor: Actor, reference_id: int) -> None:
        """The portfolios that used it are left without one."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = _found(session, m.Reference, reference_id)
            for portfolio in session.scalars(
                select(m.Portfolio).where(m.Portfolio.reference_id == reference_id)
            ):
                portfolio.reference_id = None
            for part in self._parts(session, reference_id):
                session.delete(part)
            session.flush()
            session.delete(row)

    def set_broker_fee(self, actor: Actor, account_id: int, fee: FeeRule | None) -> None:
        require_admin(actor)
        checked = None if fee is None else _checked(_Fee, asdict(fee))
        with acting_as(actor), self._factory.begin() as session:
            _found(session, m.Account, account_id)
            row = session.get(m.AccountBrokerFee, account_id)
            if checked is None:
                if row is not None:
                    session.delete(row)
            elif row is None:
                session.add(m.AccountBrokerFee(account_id=account_id, **checked.model_dump()))
            else:
                for key, value in checked.model_dump().items():
                    setattr(row, key, value)

    def set_annual_cost(self, actor: Actor, instrument_id: int, pct: Pct | None) -> None:
        require_admin(actor)
        checked = _checked(_AnnualCost, {"pct": pct})
        with acting_as(actor), self._factory.begin() as session:
            _found(session, m.Instrument, instrument_id).annual_cost_pct = checked.pct


def _groups(views: Sequence[PositionView], total: Money) -> list[GroupTotal]:
    out: list[GroupTotal] = []
    with calc_context():
        for group in GROUPS:
            mine = [x for x in views if x.group == group]
            if mine:
                value = sum((x.value or ZERO for x in mine), ZERO)
                cost = sum((x.cost or ZERO for x in mine), ZERO)
                out.append(
                    GroupTotal(group, value, cost, value * HUNDRED / total if total else ZERO)
                )
    return out
