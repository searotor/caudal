"""Resolution of accounts and instruments against the database (SPEC 6 step 5).

Instruments are found by ISIN, then ticker, then ``other_code``, then ``instrument_alias`` (the
normalised name, or any other identifier the file gives). A candidate whose ISIN differs from the
ISIN of the key is never accepted. An identifier shared by two instruments is ambiguous and stays
unresolved. Accounts: the target chosen at upload, else ``account_alias``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as m
from app.imports.store import key_from_json, key_to_json
from app.imports.textnorm import normalize_text
from app.imports.types import InstrumentKey, NewInstrument

ALIAS_MAX: Final = 200


class InstrumentRow(NamedTuple):
    id: int
    isin: str | None
    currency: str


def identity(key: InstrumentKey) -> tuple[str | None, str | None, str | None, str | None]:
    """Normalised identity of a key: two keys with the same identity are the same instrument."""
    return (
        key.isin,
        (key.ticker or "").casefold() or None,
        (key.other_code or "").casefold() or None,
        normalize_text(key.name or "") or None,
    )


def identity_text(key: InstrumentKey) -> str:
    return json.dumps(identity(key), separators=(",", ":"))


def label_of(key: InstrumentKey) -> str:
    """The identifier shown in totals: the strongest one the file gives."""
    return key.isin or key.ticker or key.other_code or key.name or "?"


def alias_texts(key: InstrumentKey) -> list[str]:
    """Normalised texts under which a key may be stored as an alias, strongest last-resort first."""
    out: list[str] = []
    for text in (key.name, key.other_code, key.ticker, key.isin):
        if text:
            norm = normalize_text(text)[:ALIAS_MAX]
            if norm and norm not in out:
                out.append(norm)
    return out


# The account of the rows of a trial preview without an account: no real account has id 0.
TRIAL_ACCOUNT_ID: Final = 0


@dataclass(frozen=True, slots=True)
class AccountRow:
    id: int
    currency: str
    cash_tracking: bool
    settlement_account_id: int | None

    @property
    def cash_external(self) -> bool:
        """SPEC 4.3: no settlement account and no cash of its own (without ``cash_account_id``)."""
        return self.settlement_account_id is None and not self.cash_tracking


class AccountIndex:
    """All accounts and the aliases that apply to a profile (profile aliases win)."""

    def __init__(self, session: Session, profile_id: int | None) -> None:
        self.rows: dict[int, AccountRow] = {
            r.id: AccountRow(r.id, r.currency, bool(r.cash_tracking), r.settlement_account_id)
            for r in session.execute(
                select(
                    m.Account.id,
                    m.Account.currency,
                    m.Account.cash_tracking,
                    m.Account.settlement_account_id,
                )
            )
        }
        self.aliases: dict[str, int] = {}
        for alias, account_id, pid in session.execute(
            select(m.AccountAlias.alias, m.AccountAlias.account_id, m.AccountAlias.profile_id)
        ):
            if pid is None:
                self.aliases.setdefault(alias, account_id)
            elif pid == profile_id:
                self.aliases[alias] = account_id

    def lookup(self, ref: str, decisions: Mapping[str, int]) -> int | None:
        found = self.aliases.get(normalize_text(ref))
        if found is None:
            found = decisions.get(ref)
        return found if found in self.rows else None


class InstrumentIndex:
    def __init__(self, session: Session, profile_id: int | None) -> None:
        self.rows: dict[int, InstrumentRow] = {}
        self._isin: dict[str, int] = {}
        self._ticker: dict[str, list[int]] = {}
        self._other: dict[str, list[int]] = {}
        for r in session.execute(
            select(
                m.Instrument.id,
                m.Instrument.isin,
                m.Instrument.ticker,
                m.Instrument.other_code,
                m.Instrument.currency,
            )
        ):
            self.rows[r.id] = InstrumentRow(r.id, r.isin, r.currency)
            if r.isin:
                self._isin[r.isin] = r.id
            if r.ticker:
                self._ticker.setdefault(r.ticker.casefold(), []).append(r.id)
            if r.other_code:
                self._other.setdefault(r.other_code.casefold(), []).append(r.id)
        self._aliases: dict[str, int] = {}
        for alias, instrument_id, pid in session.execute(
            select(
                m.InstrumentAlias.alias,
                m.InstrumentAlias.instrument_id,
                m.InstrumentAlias.profile_id,
            )
        ):
            if pid is None:
                self._aliases.setdefault(alias, instrument_id)
            elif pid == profile_id:
                self._aliases[alias] = instrument_id

    def _compatible(self, key: InstrumentKey, instrument_id: int) -> bool:
        isin = self.rows[instrument_id].isin
        return not (key.isin and isin and key.isin != isin)

    def lookup(self, key: InstrumentKey) -> int | None:
        """The instrument id for ``key``, or ``None`` (unknown or ambiguous)."""
        if key.isin and key.isin in self._isin:
            return self._isin[key.isin]
        for value, table in ((key.ticker, self._ticker), (key.other_code, self._other)):
            if value:
                ids = table.get(value.casefold(), [])
                if len(ids) == 1 and self._compatible(key, ids[0]):
                    return ids[0]
        for text in alias_texts(key):
            found = self._aliases.get(text)
            if found is not None and found in self.rows and self._compatible(key, found):
                return found
        return None


# --------------------------------------------------------------------------- decisions


@dataclass(frozen=True, slots=True)
class InstrumentDecision:
    """``instrument_id`` (existing), ``new`` (to create at commit) or ``discard``."""

    key: InstrumentKey
    instrument_id: int | None = None
    new: NewInstrument | None = None
    discard: bool = False


def new_to_json(new: NewInstrument) -> dict[str, Any]:
    return {
        "name": new.name,
        "isin": new.isin,
        "ticker": new.ticker,
        "other_code": new.other_code,
        "currency": new.currency,
        "kind": new.kind,
        "asset_class": new.asset_class,
    }


def new_from_json(data: Mapping[str, Any]) -> NewInstrument:
    return NewInstrument(
        name=str(data["name"]),
        isin=data.get("isin"),
        ticker=data.get("ticker"),
        other_code=data.get("other_code"),
        currency=str(data["currency"]),
        kind=data.get("kind", "other"),
        asset_class=data.get("asset_class", "other"),
    )


def decision_to_json(d: InstrumentDecision) -> dict[str, Any]:
    out: dict[str, Any] = {"key": key_to_json(d.key)}
    if d.discard:
        out["discard"] = True
    elif d.new is not None:
        out["new"] = new_to_json(d.new)
    else:
        out["id"] = d.instrument_id
    return out


def decision_from_json(data: Mapping[str, Any]) -> InstrumentDecision:
    key = key_from_json(data["key"])
    if data.get("discard"):
        return InstrumentDecision(key, discard=True)
    if "new" in data:
        return InstrumentDecision(key, new=new_from_json(data["new"]))
    return InstrumentDecision(key, instrument_id=int(data["id"]))
