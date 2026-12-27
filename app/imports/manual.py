"""Manual entry of movements (SPEC 4.3, phase 3 criterion 8).

``ManualMovements`` creates, edits and deletes movements with ``origin = 'manual'`` and the rules
of SPEC 4.3 (``app.imports.rules``), plus the checks that need the database: the accounts and the
instrument exist, the cash account tracks cash, no sale or fee may leave negative units and a split
needs units on its day. Errors are ``MovementError`` with a closed ``code`` and the ``field``.
Every change runs in one transaction, is audited by the mechanical audit listener
(``movement.create`` / ``update`` / ``delete``: ids and column names, never values) and invalidates
the cache from the earliest affected date. Only an ``admin`` writes.

Transfers: ``create_transfer`` makes the two legs of a paired transfer (securities or cash) at once;
``pair`` and ``unpair`` act on existing movements. ``update`` refuses a change that would leave an
existing pair invalid (``E_PAIR_INVALID``): unpair first.

``set_note`` and ``set_extraordinary`` write what the user adds about a movement, whatever it is
(imported, linked or locked): no figure of the ledger depends on it, so nothing is refused or
recomputed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any, Final, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.numeric import q
from app.core.categorize import CATEGORIZABLE_TYPES
from app.core.numbers import DOMAIN_LIMIT
from app.core.textcheck import has_unsafe_chars
from app.core.types import MOVEMENT_DAY_ORDER, Actor, MovementType
from app.db import models as m
from app.db.audit import acting_as
from app.db.models import MovementOrigin
from app.db.repository import SqlLedgerRepository, first_day
from app.imports.matches import guard_movement, in_group
from app.imports.rules import MovementDraft, PairLeg, check_movement, pairing_error
from app.imports.types import ImportError_
from app.imports.values import clean_text
from app.logging import log_event
from app.prices.settings import local_today_factory, require_admin
from app.prices.validate import CURRENCY_RE

_log = logging.getLogger("caudal.movements")

MT = MovementType
MIN_DATE: Final = date(1900, 1, 1)
OPERATION_DAYS_AHEAD: Final = 7
MAX_DESCRIPTION: Final = 500
MAX_COUNTERPARTY: Final = 120
MAX_EXTERNAL_ID: Final = 100
MAX_NOTE: Final = 500
MAX_MARKED: Final = 500  # movements per batch, as when a category is assigned
TRANSFER_VALUE_MIN: Final = Decimal("0.01")
TRANSFER_VALUE_MAX: Final = Decimal(10**12)
UNITS_TOLERANCE: Final = Decimal("0.000001")
UNITS_SCALE: Final = 8  # as the engine: units are kept to 8 decimals
_NEW_ID: Final = 2**62  # sorts after every stored id on the same day


class MovementError(ImportError_):
    """A rejected manual movement: ``code`` (closed list) and the ``field`` at fault."""

    def __init__(self, code: str, field: str | None = None) -> None:
        super().__init__(code, field)
        self.field = field


@dataclass(frozen=True, slots=True)
class MovementInput:
    """The values of a movement as SPEC 4.2 stores them (signed effects, base units).

    ``amount`` is the effect on the cash pocket in ``currency`` (default: the account's currency);
    ``units`` the effect on the units of the account. See SPEC 4.3 for the sign of each type.
    """

    account_id: int
    type: MovementType
    trade_date: date
    amount: Decimal = Decimal(0)
    currency: str | None = None
    instrument_id: int | None = None
    units: Decimal | None = None
    price: Decimal | None = None
    value_date: date | None = None
    amount_base: Decimal | None = None
    cash_account_id: int | None = None
    fee: Decimal | None = None
    tax: Decimal | None = None
    cost_override: Decimal | None = None
    description: str | None = None
    counterparty: str | None = None
    external_id: str | None = None
    split_from: int | None = None
    split_to: int | None = None
    transfer_value: Decimal | None = None  # securities transfers only (SPEC 6.8.2), unsigned
    keep_transfer_value: bool = False  # an edit that did not send it


# --------------------------------------------------------------------------- field checks


def _number(value: object, scale: int, field: str) -> Decimal | None:
    """A ``Decimal`` with at most ``scale`` decimals and ``|x| < 10^15``; floats are refused."""
    if value is None:
        return None
    if not isinstance(value, Decimal) or not value.is_finite():
        raise MovementError("E_NUMBER", field)
    if abs(value) >= DOMAIN_LIMIT:
        raise MovementError("E_RANGE", field)
    exponent = value.normalize().as_tuple().exponent
    if isinstance(exponent, int) and -exponent > scale:
        raise MovementError("E_SCALE", field)
    return value


def _required_number(value: object, scale: int, field: str) -> Decimal:
    number = _number(value, scale, field)
    if number is None:
        raise MovementError("E_REQUIRED", field)
    return number


def _day(value: object, field: str, latest: date) -> date | None:
    if value is None:
        return None
    if type(value) is not date:  # a datetime is not a date here
        raise MovementError("E_DATE", field)
    if not MIN_DATE <= value <= latest:
        raise MovementError("E_DATE_RANGE", field)
    return value


def _text(value: str | None, limit: int, field: str, *, mask: bool = True) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise MovementError("E_TEXT", field)
    clean = clean_text(value, limit, mask_iban=mask)
    if clean is None:
        return None
    if clean.truncated:
        raise MovementError("E_RANGE", field)
    return clean.text


def _ratio(value: object, field: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int:
        raise MovementError("E_SPLIT_RATIO", field)
    return value


# --------------------------------------------------------------------------- units timeline


def _violations(
    rows: Sequence[
        tuple[date, int, int, int, MovementType, Decimal | None, int | None, int | None]
    ],
) -> tuple[set[int], set[int]]:
    """Ids whose running units go negative and ids of splits that find no units, in day order."""
    negative: set[int] = set()
    unfunded: set[int] = set()
    running = Decimal(0)
    with localcontext() as ctx:
        ctx.prec = 40
        for _, _, _, row_id, mtype, units, sf, st in sorted(rows):
            if mtype is MT.SPLIT:
                if running <= UNITS_TOLERANCE:
                    unfunded.add(row_id)
                elif sf and st:
                    running = q(running * Decimal(st) / Decimal(sf), UNITS_SCALE)
                continue
            if units is not None:
                running += units
                if running < -UNITS_TOLERANCE:
                    negative.add(row_id)
    return negative, unfunded


def _check_units(
    session: Session,
    data: dict[str, Any],
    seq: int,
    exclude_id: int | None,
) -> None:
    """SPEC 4.3: a sale, transfer or fee cannot leave negative units; a split needs units."""
    mtype: MovementType = data["type"]
    if data["instrument_id"] is None or (data["units"] is None and mtype is not MT.SPLIT):
        return
    stored = [
        (r.trade_date, MOVEMENT_DAY_ORDER[r.type], r.seq, r.id, r.type, r.units, r.sf, r.st)
        for r in session.execute(
            select(
                m.Movement.id,
                m.Movement.trade_date,
                m.Movement.type,
                m.Movement.seq,
                m.Movement.units,
                m.Movement.split_from.label("sf"),
                m.Movement.split_to.label("st"),
            ).where(
                m.Movement.account_id == data["account_id"],
                m.Movement.instrument_id == data["instrument_id"],
            )
        )
    ]
    # What was already wrong before this change does not block it: only new problems do.
    base_negative, base_unfunded = _violations(stored)
    rows = [row for row in stored if row[3] != exclude_id]
    new = (
        data["trade_date"],
        MOVEMENT_DAY_ORDER[mtype],
        seq,
        _NEW_ID,
        mtype,
        data["units"],
        data["split_from"],
        data["split_to"],
    )
    negative, unfunded = _violations([*rows, new])
    if _NEW_ID in unfunded:
        raise MovementError("E_SPLIT_NO_UNITS", "instrument_id")
    if unfunded - base_unfunded:  # a sale or transfer that leaves a later split without units
        raise MovementError("E_SPLIT_NO_UNITS", "units")
    # The edited row keeps its identity: it was already counted in the baseline.
    same = _NEW_ID if exclude_id is None else exclude_id
    negative = {same if i == _NEW_ID else i for i in negative}
    if negative - base_negative:
        raise MovementError("E_NEGATIVE_UNITS", "units")


# --------------------------------------------------------------------------- service


class ManualMovements:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ validation

    def _prepare(
        self, session: Session, data: MovementInput, *, has_peer: bool, exclude_id: int | None
    ) -> dict[str, Any]:
        """Validate ``data`` against SPEC 4.3 and the database; return the column values."""
        today = self._today()
        if not isinstance(data.type, MovementType):
            raise MovementError("E_RANGE", "type")
        trade_date = _day(data.trade_date, "trade_date", today + timedelta(OPERATION_DAYS_AHEAD))
        if trade_date is None:
            raise MovementError("E_REQUIRED", "trade_date")
        value_date = _day(data.value_date, "value_date", today + timedelta(days=366))
        units = _number(data.units, 8, "units")
        price = _number(data.price, 8, "price")
        amount = _required_number(data.amount, 4, "amount")
        amount_base = _number(data.amount_base, 4, "amount_base")
        fee = _number(data.fee, 4, "fee")
        tax = _number(data.tax, 4, "tax")
        cost_override = _number(data.cost_override, 4, "cost_override")
        split_from, split_to = (
            _ratio(data.split_from, "split_from"),
            _ratio(data.split_to, "split_to"),
        )
        transfer_value = _number(data.transfer_value, 4, "transfer_value")
        if transfer_value is not None:
            if not _is_securities_transfer(data.type, data.instrument_id):
                raise MovementError("E_FIELD_NOT_ALLOWED", "transfer_value")
            if not TRANSFER_VALUE_MIN <= transfer_value <= TRANSFER_VALUE_MAX:
                raise MovementError("E_RANGE", "transfer_value")
        description = _text(data.description, MAX_DESCRIPTION, "description")
        counterparty = _text(data.counterparty, MAX_COUNTERPARTY, "counterparty")
        external_id = _text(data.external_id, MAX_EXTERNAL_ID, "external_id", mask=False)

        account = session.get(m.Account, data.account_id)
        if account is None:
            raise MovementError("E_NOT_FOUND", "account_id")
        currency = data.currency if data.currency is not None else account.currency
        if not isinstance(currency, str) or CURRENCY_RE.fullmatch(currency) is None:
            raise MovementError("E_CURRENCY", "currency")
        if data.instrument_id is not None and session.get(m.Instrument, data.instrument_id) is None:
            raise MovementError("E_NOT_FOUND", "instrument_id")
        if data.cash_account_id is not None:
            cash = session.get(m.Account, data.cash_account_id)
            if cash is None:
                raise MovementError("E_NOT_FOUND", "cash_account_id")
            if not cash.cash_tracking:
                raise MovementError("E_CASH_ACCOUNT", "cash_account_id")
        cash_external = (
            data.cash_account_id is None
            and account.settlement_account_id is None
            and not account.cash_tracking
        )
        draft = MovementDraft(
            type=data.type,
            has_instrument=data.instrument_id is not None,
            units=units,
            price=price,
            amount=amount,
            amount_base=amount_base,
            fee=fee,
            tax=tax,
            cost_override=cost_override,
            cash_account_id=data.cash_account_id,
            has_peer=has_peer,
            description=description,
            split_from=split_from,
            split_to=split_to,
        )
        violations = check_movement(draft, cash_external=cash_external)
        if violations:
            raise MovementError(*violations[0])
        return {
            "account_id": data.account_id,
            "instrument_id": data.instrument_id,
            "type": data.type,
            "trade_date": trade_date,
            "value_date": value_date,
            "units": units,
            "price": price,
            "amount": amount,
            "currency": currency,
            "amount_base": amount_base,
            "cash_account_id": data.cash_account_id,
            "fee": fee,
            "tax": tax,
            "cost_override": cost_override,
            "description": description,
            "counterparty": counterparty,
            "external_id": external_id,
            "split_from": split_from,
            "split_to": split_to,
            "transfer_value": transfer_value,
        }

    @staticmethod
    def _next_seq(session: Session, account_id: int, day: date) -> int:
        last = session.scalar(
            select(func.max(m.Movement.seq)).where(
                m.Movement.account_id == account_id, m.Movement.trade_date == day
            )
        )
        return 0 if last is None else int(last) + 1

    @staticmethod
    def _leg(values: dict[str, Any]) -> PairLeg:
        return PairLeg(
            values["type"],
            values["instrument_id"] is not None,
            values["units"],
            values["amount"],
            values["currency"],
            values["trade_date"],
            values.get("value_date"),
        )

    @staticmethod
    def _leg_of(mv: m.Movement) -> PairLeg:
        return PairLeg(
            mv.type,
            mv.instrument_id is not None,
            mv.units,
            mv.amount,
            mv.currency,
            mv.trade_date,
            mv.value_date,
        )

    def _invalidate(
        self, accounts: set[int], earliest: date, gone: frozenset[int] = frozenset()
    ) -> None:
        """`gone`: instruments of movement values that no longer exist (see `invalidate_cache`)."""
        if accounts:
            SqlLedgerRepository(self._factory).invalidate_cache(
                frozenset(accounts), earliest, instrument_ids=gone
            )

    # ------------------------------------------------------------------ create

    def create(self, data: MovementInput, actor: Actor) -> int:
        """Add one movement; returns its id."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            values = self._prepare(session, data, has_peer=False, exclude_id=None)
            seq = self._next_seq(session, data.account_id, values["trade_date"])
            _check_units(session, values, seq, None)
            mv = m.Movement(**values, seq=seq, origin=MovementOrigin.MANUAL)
            session.add(mv)
            session.flush()
            movement_id = mv.id
            accounts = _cache_accounts(values)
            day = values["trade_date"]
        self._invalidate(accounts, day)
        return movement_id

    def create_transfer(
        self, out: MovementInput, inn: MovementInput, actor: Actor
    ) -> tuple[int, int]:
        """Add a paired transfer (``transfer_out`` and ``transfer_in``, securities or cash)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            first = self._prepare(session, out, has_peer=True, exclude_id=None)
            second = self._prepare(session, inn, has_peer=True, exclude_id=None)
            if first["type"] is not MT.TRANSFER_OUT:
                raise MovementError("E_PAIR_INVALID", "type")
            if (code := pairing_error(self._leg(first), self._leg(second))) is not None:
                raise MovementError(code, "type")
            seq_out = self._next_seq(session, out.account_id, first["trade_date"])
            _check_units(session, first, seq_out, None)
            a = m.Movement(**first, seq=seq_out, origin=MovementOrigin.MANUAL)
            session.add(a)
            session.flush()
            seq_in = self._next_seq(session, inn.account_id, second["trade_date"])
            _check_units(session, second, seq_in, None)
            b = m.Movement(**second, seq=seq_in, origin=MovementOrigin.MANUAL)
            session.add(b)
            session.flush()
            a.transfer_peer_id = b.id
            b.transfer_peer_id = a.id
            session.flush()
            ids = (a.id, b.id)
            accounts = _cache_accounts(first) | _cache_accounts(second)
            day = min(first["trade_date"], second["trade_date"])
        self._invalidate(accounts, day)
        return ids

    # ------------------------------------------------------------------ update / delete

    def update(self, movement_id: int, data: MovementInput, actor: Actor) -> None:
        """Replace the values of a movement (imported ones included). Keeps its pair if valid."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            mv = session.get(m.Movement, movement_id)
            if mv is None:
                raise MovementError("E_NOT_FOUND", "id")
            if data.keep_transfer_value and _is_securities_transfer(data.type, data.instrument_id):
                data = replace(data, transfer_value=mv.transfer_value)
            old_account, old_day = mv.account_id, mv.trade_date
            old_first = first_day(mv.trade_date, mv.value_date)
            old_instrument = _instruments(mv.instrument_id)
            old_cash = _cache_accounts(
                {"account_id": mv.account_id, "cash_account_id": mv.cash_account_id}
            )
            values = self._prepare(
                session, data, has_peer=mv.transfer_peer_id is not None, exclude_id=movement_id
            )
            # Provenance and markers are not editable: the account, the date, the type, the
            # instrument and the currency of a reconciliation movement are what the snapshot
            # declared (F4-B2).
            if (
                values["account_id"] != mv.account_id
                or values["type"] is not mv.type
                or values["trade_date"] != mv.trade_date
                or values["amount"] != mv.amount
                or values["currency"] != mv.currency
                or values["cash_account_id"] != mv.cash_account_id
            ):
                guard_movement(session, movement_id)  # SPEC 6.6.5: E_MOVEMENT_HAS_MATCH
            if in_group(session, movement_id) and any(
                values[name] != getattr(mv, name) for name in GROUP_LOCKED
            ):
                raise MovementError("E_MOVEMENT_HAS_MATCH", "id")  # SPEC 6.8.13
            if (
                values["account_id"] != mv.account_id
                or values["type"] is not mv.type
                or values["instrument_id"] != mv.instrument_id
                or values["amount"] != mv.amount
                or values["currency"] != mv.currency
            ):
                _guard_loan_link(session, movement_id)  # SPEC 5.13.7
            if any(
                values[name] != getattr(mv, name)
                for name in ("account_id", "type", "instrument_id", "amount", "currency",
                             "trade_date")
            ):  # fmt: skip
                _guard_deposit(session, movement_id)  # 0.1.0.dev13
            _guard_advance(session, movement_id, values)  # SPEC 16.3.10
            if mv.origin is MovementOrigin.RECONCILIATION and (
                values["account_id"] != mv.account_id
                or values["trade_date"] != mv.trade_date
                or values["type"] is not mv.type
                or values["instrument_id"] != mv.instrument_id
                or values["currency"] != mv.currency
            ):
                raise MovementError("E_RECONCILIATION_LOCKED", "account_id")
            if mv.transfer_peer_id is not None:
                peer = session.get(m.Movement, mv.transfer_peer_id)
                if peer is not None and (
                    code := pairing_error(self._leg(values), self._leg_of(peer))
                ):
                    raise MovementError(code, "type")
            seq = mv.seq
            if (values["account_id"], values["trade_date"]) != (old_account, old_day):
                seq = self._next_seq(session, values["account_id"], values["trade_date"])
            _check_units(session, values, seq, movement_id)
            if mv.cost_estimated and values["cost_override"] != mv.cost_override:
                mv.cost_estimated = False  # the user supplied the cost: the warning goes away
            for name, value in values.items():
                setattr(mv, name, value)
            mv.seq = seq
            target = session.get(m.Account, values["account_id"])
            if mv.category_id is not None and not (
                target is not None
                and target.track_cashflow
                and mv.instrument_id is None
                and mv.type in CATEGORIZABLE_TYPES
            ):
                # No longer an income or an expense: a category on it would feed no statistic
                # and could not be changed from the UI (SPEC 5.10).
                mv.category_id = None
                mv.category_source = None
                mv.category_rule_id = None
            session.flush()
            accounts = old_cash | _cache_accounts(values)
            day = min(old_first, values["trade_date"])
        self._invalidate(accounts, day, old_instrument)

    def delete(self, movement_id: int, actor: Actor) -> None:
        """Delete a movement; its peer (if any) stays, unpaired."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            mv = session.get(m.Movement, movement_id)
            if mv is None:
                raise MovementError("E_NOT_FOUND", "id")
            guard_movement(session, movement_id)  # SPEC 6.6.5: E_MOVEMENT_HAS_MATCH
            accounts = _cache_accounts(
                {"account_id": mv.account_id, "cash_account_id": mv.cash_account_id}
            )
            day = first_day(mv.trade_date, mv.value_date)
            gone = _instruments(mv.instrument_id)
            if mv.transfer_peer_id is not None:
                peer = session.get(m.Movement, mv.transfer_peer_id)
                if peer is not None:
                    peer.transfer_peer_id = None
                    accounts.add(peer.account_id)
                    session.flush()
            session.delete(mv)
        self._invalidate(accounts, day, gone)

    # ------------------------------------------------------------------ note and mark

    def set_note(self, movement_id: int, note: str | None, actor: Actor) -> bool:
        """Write (or, blank, remove) the note of a movement; whether it has one now."""
        require_admin(actor)
        text = "\n".join((note or "").splitlines()).strip() or None
        if text is not None and (len(text) > MAX_NOTE or has_unsafe_chars(text, multiline=True)):
            raise MovementError("E_RANGE" if len(text) > MAX_NOTE else "E_TEXT_CHARS", "note")
        with acting_as(actor), self._factory.begin() as session:
            mv = session.get(m.Movement, movement_id)
            if mv is None:
                raise MovementError("E_NOT_FOUND", "id")
            mv.note = text
        log_event(_log, logging.INFO, "movement.note", movement_id=movement_id)
        return text is not None

    def set_extraordinary(
        self, movement_ids: Sequence[int], value: Literal["yes", "no"] | None, actor: Actor
    ) -> int:
        """Set movements apart (``yes``), say they are ordinary (``no``) or forget it (``None``).
        All or nothing; returns how many."""
        require_admin(actor)
        ids = sorted(set(movement_ids))
        if not ids:
            raise MovementError("E_BATCH_EMPTY", "ids")
        if len(ids) > MAX_MARKED:
            raise MovementError("E_BATCH_TOO_LARGE", "ids")
        with acting_as(actor), self._factory.begin() as session:
            found = session.scalars(select(m.Movement).where(m.Movement.id.in_(ids))).all()
            if len(found) != len(ids):
                raise MovementError("E_NOT_FOUND", "ids")
            for mv in found:
                mv.extraordinary = value
        log_event(_log, logging.INFO, "movement.extraordinary", n=len(ids))
        return len(ids)

    # ------------------------------------------------------------------ pairing

    def pair(self, first_id: int, second_id: int, actor: Actor) -> None:
        """Pair two unpaired transfers (SPEC 4.2 rules: kind, amounts, dates)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            a, b = session.get(m.Movement, first_id), session.get(m.Movement, second_id)
            if a is None or b is None or a.id == b.id:
                raise MovementError("E_NOT_FOUND", "id")
            if a.transfer_peer_id is not None or b.transfer_peer_id is not None:
                raise MovementError("E_PAIR_INVALID", "transfer_peer_id")
            if in_group(session, a.id) or in_group(session, b.id):
                raise MovementError("E_MOVEMENT_HAS_MATCH", "id")  # SPEC 6.8.13
            if pairing_error(self._leg_of(a), self._leg_of(b)) is not None:
                raise MovementError("E_PAIR_INVALID", "type")
            a.transfer_peer_id = b.id
            session.flush()
            b.transfer_peer_id = a.id
            accounts = {a.account_id, b.account_id}
            day = min(a.trade_date, b.trade_date)
        self._invalidate(accounts, day)

    def unpair(self, movement_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            mv = session.get(m.Movement, movement_id)
            if mv is None:
                raise MovementError("E_NOT_FOUND", "id")
            if mv.transfer_peer_id is None:
                raise MovementError("E_PAIR_INVALID", "transfer_peer_id")
            guard_movement(session, movement_id)  # SPEC 6.6.5: E_MOVEMENT_HAS_MATCH
            peer = session.get(m.Movement, mv.transfer_peer_id)
            accounts = {mv.account_id}
            day = mv.trade_date
            mv.transfer_peer_id = None
            if peer is not None:
                peer.transfer_peer_id = None
                accounts.add(peer.account_id)
                day = min(day, peer.trade_date)
        self._invalidate(accounts, day)


# What the legs of an applied securities group cannot change (SPEC 6.8.13).
GROUP_LOCKED: Final = (
    "account_id", "instrument_id", "type", "trade_date", "units", "currency", "transfer_value",
    "cost_override",
)  # fmt: skip


def _is_securities_transfer(mtype: MovementType, instrument_id: int | None) -> bool:
    return instrument_id is not None and mtype in (MT.TRANSFER_IN, MT.TRANSFER_OUT)


def _guard_loan_link(session: Session, movement_id: int) -> None:
    """``E_MOVEMENT_HAS_LOAN_LINK``: the stored split of the payment would no longer add up.
    Deleting the movement is allowed: the link goes with it (ON DELETE CASCADE)."""
    linked = session.scalar(
        select(m.LoanPaymentLink.id)
        .where(
            m.LoanPaymentLink.movement_id == movement_id,
            m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        )
        .limit(1)
    )
    if linked is not None:
        raise MovementError("E_MOVEMENT_HAS_LOAN_LINK", "id")


def _guard_deposit(session: Session, movement_id: int) -> None:
    """``E_MOVEMENT_HAS_DEPOSIT``: the movement opens or closes a deposit, whose principal, dates
    and interest come from it. Deleting it is allowed (the deposit goes, or reopens)."""
    found = session.scalar(
        select(m.Deposit.id)
        .where(
            (m.Deposit.open_movement_id == movement_id)
            | (m.Deposit.close_movement_id == movement_id)
        )
        .limit(1)
    )
    if found is not None:
        raise MovementError("E_MOVEMENT_HAS_DEPOSIT", "id")


def _guard_advance(session: Session, movement_id: int, values: dict[str, Any]) -> None:
    """``E_ADVANCE_MOVEMENT``: a movement of an advance has to stay an entry or a charge of money
    in the currency of the advance. Its amount may change, and then the advance shows what is
    pending again."""
    currency = session.scalar(
        select(m.Advance.currency)
        .join(m.AdvanceItem, m.AdvanceItem.advance_id == m.Advance.id)
        .where(m.AdvanceItem.movement_id == movement_id)
    )
    if currency is None:
        return
    if values["currency"] != currency:
        raise MovementError("E_ADVANCE_MOVEMENT", "currency")
    if values["type"] not in CATEGORIZABLE_TYPES or values["instrument_id"] is not None:
        raise MovementError("E_ADVANCE_MOVEMENT", "type")


def _instruments(instrument_id: int | None) -> frozenset[int]:
    return frozenset() if instrument_id is None else frozenset({instrument_id})


def _cache_accounts(values: dict[str, Any]) -> set[int]:
    """Accounts whose cached values a movement touches (its account and its cash account)."""
    out = {int(values["account_id"])}
    if values.get("cash_account_id") is not None:
        out.add(int(values["cash_account_id"]))
    return out


__all__ = ["ManualMovements", "MovementError", "MovementInput"]
