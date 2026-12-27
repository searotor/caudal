"""Groups of texts that are the same counterparty (SPEC 16.2.7). Only keys are stored.

A text is what `text_key` names: the counterparty, or else the description, without numbers and
references. The user joins texts into a group, by accepting what `app.core.similarity` proposes,
and may take them apart again; what they take apart or dismiss is not proposed again.

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, only ``admin`` writes.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow import keys as text_keys
from app.cashflow.counted import counted_condition
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key, text_words
from app.core.roles import require_admin, require_viewer
from app.core.similarity import Text, TooManyTexts, similar_pairs
from app.core.suggest import significant_words
from app.core.textcheck import is_invisible
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.repository import balance_date

MAX_GROUP_KEYS: Final = 200
MAX_NAME: Final = 120
PROPOSALS_SHOWN: Final = 30
_CHUNK: Final = 900  # parameters of one query

E_UNKNOWN: Final = "E_COUNTERPARTY_UNKNOWN"
E_GROUP_NOT_FOUND: Final = "E_COUNTERPARTY_GROUP_NOT_FOUND"
E_TOO_MANY: Final = "E_COUNTERPARTY_TOO_MANY"


class CounterpartyError(CashflowDomainError):
    """A refused request; ``code`` is a closed ``E_*`` code."""


def effective_groups(session: Session) -> dict[str, int]:
    """`text_key` -> group id, for the keys that are in a group."""
    rows = session.execute(select(m.CounterpartyGroupKey.text_key, m.CounterpartyGroupKey.group_id))
    return {key: group for key, group in rows}


def movement_ids_for(
    session: Session,
    secret: bytes,
    *,
    text_key: str | None,
    group_id: int | None,
    ids: Sequence[int],
) -> list[int]:
    """Those of ``ids`` whose text is ``text_key`` or belongs to ``group_id``, in their order."""
    wanted = set() if text_key is None else {text_key}
    if group_id is not None:
        wanted.update(k for k, g in effective_groups(session).items() if g == group_id)
    if not wanted:
        return []
    keys: dict[tuple[str | None, str | None], str | None] = {}
    found: set[int] = set()
    for start in range(0, len(ids), _CHUNK):
        rows = session.execute(
            select(m.Movement.id, m.Movement.counterparty, m.Movement.description).where(
                m.Movement.id.in_(list(ids[start : start + _CHUNK]))
            )
        )
        for ident, party, concept in rows:
            if (party, concept) not in keys:
                keys[(party, concept)] = text_keys.text_key(secret, party, concept)
            if keys[(party, concept)] in wanted:
                found.add(ident)
    return [i for i in ids if i in found]


@dataclass
class _Info:
    """What the movements say of one `text_key`."""

    words: tuple[str, ...]
    label: str = ""  # the latest text, as written
    count: int = 0
    sides: Counter[str] = field(default_factory=Counter)

    @property
    def side(self) -> str:
        income, expense = self.sides["income"], self.sides["expense"]
        return "income" if income > expense else "expense" if expense > income else "both"


def _texts(session: Session, secret: bytes) -> dict[str, _Info]:
    """`text_key` -> what is known of it, over the counted movements."""
    rows = session.execute(
        select(
            m.Movement.counterparty,
            m.Movement.description,
            m.Movement.amount,
            m.Category.kind,
        )
        .outerjoin(m.Category, m.Category.id == m.Movement.category_id)
        .where(counted_condition())
        .order_by(balance_date(), m.Movement.id)
    )
    known: dict[tuple[str | None, str | None], tuple[str, tuple[str, ...], str] | None] = {}
    out: dict[str, _Info] = {}
    for party, concept, amount, kind in rows:
        if (party, concept) not in known:
            words = text_words(party, concept)
            written = party if significant_words(party) else concept
            known[(party, concept)] = (
                (cp_key(secret, " ".join(words), field="text"), words, written or "")
                if words
                else None
            )
        found = known[(party, concept)]
        if found is None:
            continue
        key, words, written = found
        info = out.get(key)
        if info is None:
            info = out[key] = _Info(words)
        info.label = written
        info.count += 1
        if kind == m.CategoryKindEnum.INCOME:
            info.sides["income"] += 1
        elif kind == m.CategoryKindEnum.EXPENSE:
            info.sides["expense"] += 1
        else:
            info.sides["income" if amount > 0 else "expense"] += 1
    return out


def plain_name(label: str) -> str:
    """A name for texts that differ in their references: `label` without the words that are one,
    and without what the request models refuse (imported texts may hold anything)."""
    clean = "".join(
        " " if unicodedata.category(c)[0] in "CZ" or is_invisible(c) else c for c in label
    )
    words = clean.split()
    return " ".join([w for w in words if sum(map(str.isdigit, w)) < 3] or words)[:MAX_NAME]


def _pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a < b else (b, a)


def _dismissed(session: Session) -> set[tuple[str, str]]:
    rows = session.execute(select(m.CounterpartyDismissal.key_a, m.CounterpartyDismissal.key_b))
    return {(a, b) for a, b in rows}


def _dismiss(session: Session, pairs: Iterable[tuple[str, str]]) -> int:
    new = {_pair(a, b) for a, b in pairs} - _dismissed(session)
    session.add_all(m.CounterpartyDismissal(key_a=a, key_b=b) for a, b in sorted(new))
    return len(new)


def _audit(
    session: Session, action: AuditAction, actor: Actor, group_id: int | None, **detail: int
) -> None:
    """Keys and dismissals are not audited table by table: ids and numbers only."""
    write_audit(
        session.connection(),
        action,
        object_type=None if group_id is None else "counterparty_group",
        object_id=group_id,
        detail=detail,
        actor=actor,
    )


class CounterpartiesService:
    def __init__(self, factory: sessionmaker[Session], *, secret: bytes) -> None:
        self._factory = factory
        self._secret = secret

    # ------------------------------------------------------------------ read

    def page(self, actor: Actor) -> dict[str, Any]:
        """The groups of the user and what is proposed to join. Proposals are computed here."""
        require_viewer(actor)
        with self._factory() as session:
            texts = _texts(session, self._secret)
            members = effective_groups(session)
            rows = session.execute(select(m.CounterpartyGroup.id, m.CounterpartyGroup.name))
            names = {ident: name for ident, name in rows}
            dismissed = _dismissed(session)
        groups: dict[int, list[str]] = {ident: [] for ident in names}
        for key, group in members.items():
            groups[group].append(key)

        def text(key: str) -> dict[str, Any]:
            info = texts.get(key)  # None: no movement has that text any more
            return {
                "key": key,
                "label": None if info is None else info.label,
                "count": 0 if info is None else info.count,
            }

        def unit(key: str) -> dict[str, Any]:
            group = members.get(key)
            keys = [key] if group is None else groups[group]
            found = sorted((text(k) for k in keys), key=lambda t: (-t["count"], t["key"]))
            return {
                "key": key,  # any of its keys names the whole unit
                "name": None if group is None else names[group],
                "texts": found,
                "count": sum(t["count"] for t in found),
            }

        try:
            pairs = similar_pairs([Text(k, i.words, i.side) for k, i in texts.items()])
            limited = False
        except TooManyTexts:
            pairs, limited = [], True
        proposals: list[dict[str, Any]] = []
        seen: set[frozenset[object]] = set()
        total = 0
        for pair in pairs:
            first, second = members.get(pair.first), members.get(pair.second)
            units = frozenset(
                (pair.first if first is None else first, pair.second if second is None else second)
            )
            if len(units) == 1 or units in seen:
                continue
            seen.add(units)
            a = [pair.first] if first is None else groups[first]
            b = [pair.second] if second is None else groups[second]
            if any(_pair(x, y) in dismissed for x, y in product(a, b)):
                continue
            total += 1
            if len(proposals) == PROPOSALS_SHOWN:
                continue
            one, two = unit(pair.first), unit(pair.second)
            # the name of a group, else the text with more movements
            best = max((one, two), key=lambda u: (u["name"] is not None, u["count"]))
            proposals.append(
                {
                    "first": one,
                    "second": two,
                    "name": best["name"] or plain_name(best["texts"][0]["label"] or ""),
                }
            )
        listed = []
        for ident, name in sorted(names.items(), key=lambda x: (x[1].casefold(), x[0])):
            found = sorted((text(k) for k in groups[ident]), key=lambda t: (-t["count"], t["key"]))
            listed.append(
                {
                    "id": ident,
                    "name": name,
                    "texts": found,
                    "count": sum(t["count"] for t in found),
                }
            )
        return {
            "groups": listed,
            "proposals": proposals,
            "more": total - len(proposals),
            "limited": limited,
        }

    # ------------------------------------------------------------------ write

    def merge(self, actor: Actor, keys: Collection[str], name: str) -> int:
        """Join the texts of ``keys``, with the whole groups they are already in; the id of the
        group (the oldest of them, else a new one)."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            members = effective_groups(session)
            wanted = set(keys)
            if len(wanted) < 2:
                raise CounterpartyError(E_UNKNOWN)
            unknown = wanted - set(members)
            if unknown and not unknown <= set(_texts(session, self._secret)):
                raise CounterpartyError(E_UNKNOWN)
            joined = sorted({members[k] for k in wanted if k in members})
            wanted.update(k for k, g in members.items() if g in joined)
            if len(wanted) > MAX_GROUP_KEYS:
                raise CounterpartyError(E_TOO_MANY)
            if joined:
                group = session.get_one(m.CounterpartyGroup, joined[0])
                group.name = name
            else:
                group = m.CounterpartyGroup(name=name)
                session.add(group)
                session.flush()
            for key in sorted(wanted):
                row = session.get(m.CounterpartyGroupKey, key)
                if row is None:
                    session.add(m.CounterpartyGroupKey(text_key=key, group_id=group.id))
                else:
                    row.group_id = group.id
            session.flush()  # the keys leave a group before it is deleted with its keys
            for ident in joined[1:]:
                session.delete(session.get_one(m.CounterpartyGroup, ident))
            for pair in combinations(sorted(wanted), 2):  # the user now says they are the same
                found = session.get(m.CounterpartyDismissal, pair)
                if found is not None:
                    session.delete(found)
            _audit(session, AuditAction.COUNTERPARTY_MERGE, actor, group.id, keys=len(wanted))
            return group.id

    def rename(self, actor: Actor, group_id: int, name: str) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._group(session, group_id).name = name

    def split(self, actor: Actor, group_id: int, keys: Collection[str]) -> None:
        """Take ``keys`` out of the group; a group left with one text is deleted."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            group = self._group(session, group_id)
            members = {k for k, g in effective_groups(session).items() if g == group_id}
            out = set(keys)
            if not out <= members:
                raise CounterpartyError(E_UNKNOWN)
            _dismiss(session, ((a, b) for a in out for b in members if a != b))
            if len(members - out) < 2:
                session.delete(group)
            else:
                for key in sorted(out):
                    session.delete(session.get_one(m.CounterpartyGroupKey, key))
            _audit(session, AuditAction.COUNTERPARTY_SPLIT, actor, group_id, keys=len(out))

    def delete(self, actor: Actor, group_id: int) -> None:
        """Take the whole group apart."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            group = self._group(session, group_id)
            members = sorted(k for k, g in effective_groups(session).items() if g == group_id)
            _dismiss(session, combinations(members, 2))
            session.delete(group)
            _audit(session, AuditAction.COUNTERPARTY_SPLIT, actor, group_id, keys=len(members))

    def dismiss(self, actor: Actor, first: str, second: str) -> None:
        """«These are not the same»: neither they nor the texts grouped with them."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            members = effective_groups(session)
            if first == second or not {first, second} - set(members) <= set(
                _texts(session, self._secret)
            ):
                raise CounterpartyError(E_UNKNOWN)

            def unit(key: str) -> list[str]:
                group = members.get(key)
                if group is None:
                    return [key]
                return [k for k, g in members.items() if g == group]

            a, b = unit(first), unit(second)
            if set(a) & set(b):
                raise CounterpartyError(E_UNKNOWN)
            added = _dismiss(session, product(a, b))
            _audit(session, AuditAction.COUNTERPARTY_DISMISS, actor, None, pairs=added)

    @staticmethod
    def _group(session: Session, group_id: int) -> m.CounterpartyGroup:
        group = session.get(m.CounterpartyGroup, group_id)
        if group is None:
            raise CounterpartyError(E_GROUP_NOT_FOUND)
        return group
