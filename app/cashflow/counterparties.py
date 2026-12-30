"""Groups of texts that are the same counterparty (SPEC 16.2.7). Only keys are stored.

A text is what `text_key` names: the counterparty, or else the description, without numbers and
references. The user joins texts into a group, by accepting what `app.core.similarity` proposes,
and may take them apart again; what they take apart or dismiss is not proposed again.

A group made of other groups keeps them inside (`parent_id`), so that undoing it gives back the
groups there were. Only the outermost one counts: the rest of the application never sees the others.

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, only ``admin`` writes.
"""

from __future__ import annotations

import threading
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Any, Final

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow import keys as text_keys
from app.cashflow.counted import counted_condition
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key, text_words
from app.core.roles import require_admin, require_viewer
from app.core.similarity import Text, TooManyTexts, similar_pairs
from app.core.suggest import significant_words
from app.core.textcheck import is_invisible
from app.core.textnorm import search_fold
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.generation_cache import GenerationCache
from app.db.repository import balance_date

MAX_GROUP_KEYS: Final = 200
MAX_NAME: Final = 120
PROPOSALS_SHOWN: Final = 30
UNITS_SHOWN: Final = 50  # texts and groups offered to join by hand
_CHUNK: Final = 900  # parameters of one query

E_UNKNOWN: Final = "E_COUNTERPARTY_UNKNOWN"
E_GROUP_NOT_FOUND: Final = "E_COUNTERPARTY_GROUP_NOT_FOUND"
E_TOO_MANY: Final = "E_COUNTERPARTY_TOO_MANY"


class CounterpartyError(CashflowDomainError):
    """A refused request; ``code`` is a closed ``E_*`` code."""


def effective_groups(session: Session) -> dict[str, int]:
    """`text_key` -> id of its outermost group, for the keys that are in a group."""
    tree = _Tree(session)
    return {key: tree.root(group) for group, keys in tree.own.items() for key in keys}


class _Tree:
    """The groups and what is directly inside each one."""

    def __init__(self, session: Session) -> None:
        self.parent: dict[int, int | None] = {}
        self.children: dict[int, list[int]] = {}
        self.own: dict[int, set[str]] = {}
        groups = session.execute(
            select(m.CounterpartyGroup.id, m.CounterpartyGroup.parent_id).order_by(
                m.CounterpartyGroup.id
            )
        )
        for ident, parent in groups:
            self.parent[ident] = parent
            self.own[ident] = set()
            self.children.setdefault(ident, [])
            if parent is not None:
                self.children.setdefault(parent, []).append(ident)
        keys = session.execute(
            select(m.CounterpartyGroupKey.text_key, m.CounterpartyGroupKey.group_id)
        )
        for key, group in keys:
            self.own[group].add(key)

    def root(self, ident: int) -> int:
        while (parent := self.parent[ident]) is not None:
            ident = parent
        return ident

    def inside(self, ident: int) -> list[int]:
        """The group and those inside it, the outer ones first."""
        found = [ident]
        for group in found:
            found.extend(self.children[group])
        return found

    def keys(self, ident: int) -> set[str]:
        return {key for group in self.inside(ident) for key in self.own[group]}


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


def dismissed_pairs(session: Session) -> set[tuple[str, str]]:
    """The texts the user said are not the same, each pair in order."""
    rows = session.execute(select(m.CounterpartyDismissal.key_a, m.CounterpartyDismissal.key_b))
    return {(a, b) for a, b in rows}


def _dismiss(session: Session, pairs: Iterable[tuple[str, str]]) -> int:
    new = {_pair(a, b) for a, b in pairs} - dismissed_pairs(session)
    session.add_all(m.CounterpartyDismissal(key_a=a, key_b=b) for a, b in sorted(new))
    return len(new)


def _across(units: Sequence[Collection[str]]) -> Iterator[tuple[str, str]]:
    """Every pair of texts that are in two different units."""
    for one, two in combinations(units, 2):
        yield from product(one, two)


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
        self._page: GenerationCache[
            None, tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]
        ] = GenerationCache(1)
        self._one = threading.Lock()  # comparing the texts is slow: one request does it

    # ------------------------------------------------------------------ read

    def page(self, actor: Actor, search: str = "") -> dict[str, Any]:
        """The groups of the user, what is proposed to join, and the texts that can be joined by
        hand: those that contain any of the words of ``search`` separated by commas."""
        require_viewer(actor)
        with self._one:
            data, units = self._page.get(None, self._build_page)
        wanted = [w for part in search.split(",") if (w := search_fold(part.strip()))]
        found = [u for text, u in units if not wanted or any(w in text for w in wanted)]
        return {
            **data,
            "units": found[:UNITS_SHOWN],
            "more_units": max(0, len(found) - UNITS_SHOWN),
        }

    def _build_page(self) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
        """What the page shows, and every unit with the text it is searched by. It is kept until
        the next write and shared between requests: only to be read."""
        with self._factory() as session:
            texts = _texts(session, self._secret)
            members = effective_groups(session)
            rows = session.execute(
                select(m.CounterpartyGroup.id, m.CounterpartyGroup.name).where(
                    m.CounterpartyGroup.parent_id.is_(None)
                )
            )
            names = {ident: name for ident, name in rows}
            nested = set(session.scalars(select(m.CounterpartyGroup.parent_id)))
            dismissed = dismissed_pairs(session)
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
                    "nested": ident in nested,  # undoing it gives back the groups inside
                }
            )
        singles = [unit(k) for k in texts if k not in members]
        found_units = [
            (
                search_fold(" ".join([u["name"] or "", *(t["label"] or "" for t in u["texts"])])),
                {"key": u["key"], "name": u["name"], "count": u["count"],
                 "label": u["texts"][0]["label"], "texts": len(u["texts"])},
            )
            for u in [*singles, *(unit(keys[0]) for keys in groups.values() if keys)]
        ]  # fmt: skip
        found_units.sort(key=lambda x: (-x[1]["count"], x[0], x[1]["key"]))
        data = {
            "groups": listed,
            "proposals": proposals,
            "more": total - len(proposals),
            "limited": limited,
        }
        return data, found_units

    # ------------------------------------------------------------------ write

    def merge(self, actor: Actor, keys: Collection[str], name: str) -> int:
        """Join the texts of ``keys``, with the whole groups they are already in; the id of the
        group. Groups that are joined stay inside a new one."""
        require_admin(actor)
        wanted = set(keys)
        if len(wanted) < 2:
            raise CounterpartyError(E_UNKNOWN)
        known = self._known(wanted)
        with acting_as(actor), self._factory.begin() as session:
            members = effective_groups(session)
            if not wanted <= known | set(members):
                raise CounterpartyError(E_UNKNOWN)
            joined = sorted({members[k] for k in wanted if k in members})
            loose = wanted - set(members)
            wanted.update(k for k, g in members.items() if g in joined)
            if len(wanted) > MAX_GROUP_KEYS:
                raise CounterpartyError(E_TOO_MANY)
            if len(joined) == 1 and not loose:  # already together: only the name
                group = session.get_one(m.CounterpartyGroup, joined[0])
                group.name = name
            else:
                group = m.CounterpartyGroup(name=name)
                session.add(group)
                session.flush()
                for ident in joined:
                    session.get_one(m.CounterpartyGroup, ident).parent_id = group.id
                session.add_all(
                    m.CounterpartyGroupKey(text_key=key, group_id=group.id) for key in sorted(loose)
                )
            session.execute(  # the user now says they are the same
                delete(m.CounterpartyDismissal).where(
                    m.CounterpartyDismissal.key_a.in_(wanted),
                    m.CounterpartyDismissal.key_b.in_(wanted),
                )
            )
            _audit(session, AuditAction.COUNTERPARTY_MERGE, actor, group.id, keys=len(wanted))
            return group.id

    def rename(self, actor: Actor, group_id: int, name: str) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._group(session, group_id).name = name

    def split(self, actor: Actor, group_id: int, keys: Collection[str]) -> None:
        """Take ``keys`` out of the group. A group inside it that is taken out whole is a group
        again; what is left with one text is no longer a group."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._group(session, group_id)
            tree = _Tree(session)
            members, out = tree.keys(group_id), set(keys)
            if not out <= members:
                raise CounterpartyError(E_UNKNOWN)
            if out == members:
                self._take_apart(session, tree, group_id)
            else:
                units: list[set[str]] = []
                pending = list(tree.children[group_id])
                for ident in pending:
                    inside = tree.keys(ident)
                    if inside <= out:
                        units.append(inside)
                        self._move(session, tree, ident, None)
                    else:
                        pending.extend(tree.children[ident])
                alone = out - set().union(*units)
                units.extend({key} for key in alone)
                _dismiss(session, _across([*units, members - out]))
                for ident in tree.inside(group_id):
                    for key in sorted(tree.own[ident] & alone):
                        session.delete(session.get_one(m.CounterpartyGroupKey, key))
                    tree.own[ident] -= alone
                session.flush()
                self._tidy(session, tree, group_id)
            _audit(session, AuditAction.COUNTERPARTY_SPLIT, actor, group_id, keys=len(out))

    def delete(self, actor: Actor, group_id: int) -> None:
        """Undo the group: the groups inside it are groups again and its other texts go alone."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._group(session, group_id)
            tree = _Tree(session)
            size = len(tree.keys(group_id))
            self._take_apart(session, tree, group_id)
            _audit(session, AuditAction.COUNTERPARTY_SPLIT, actor, group_id, keys=size)

    @staticmethod
    def _move(session: Session, tree: _Tree, ident: int, parent: int | None) -> None:
        session.get_one(m.CounterpartyGroup, ident).parent_id = parent
        before = tree.parent[ident]
        if before is not None:
            tree.children[before].remove(ident)
        if parent is not None:
            tree.children[parent].append(ident)
        tree.parent[ident] = parent

    def _take_apart(self, session: Session, tree: _Tree, group_id: int) -> None:
        inner = list(tree.children[group_id])
        units = [*(tree.keys(ident) for ident in inner), *({key} for key in tree.own[group_id])]
        _dismiss(session, _across(units))
        for ident in inner:
            self._move(session, tree, ident, None)
        session.flush()  # they leave the group before it is deleted
        session.delete(session.get_one(m.CounterpartyGroup, group_id))  # with its own texts

    def _tidy(self, session: Session, tree: _Tree, group_id: int) -> None:
        """No group is left with a single text or only another group inside."""
        for ident in reversed(tree.inside(group_id)):  # the inner ones first
            parent, inner, own = tree.parent[ident], tree.children[ident], tree.own[ident]
            if len(inner) + len(own) > 1:
                continue
            if parent is not None:
                for key in own:
                    session.get_one(m.CounterpartyGroupKey, key).group_id = parent
                tree.own[parent] |= own
                tree.children[parent].remove(ident)
            for child in list(inner):
                self._move(session, tree, child, parent)
            session.flush()
            session.delete(session.get_one(m.CounterpartyGroup, ident))
            session.flush()

    def dismiss(self, actor: Actor, first: str, second: str) -> None:
        """«These are not the same»: neither they nor the texts grouped with them."""
        require_admin(actor)
        known = self._known({first, second})
        with acting_as(actor), self._factory.begin() as session:
            members = effective_groups(session)
            if first == second or not {first, second} <= known | set(members):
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

    def tell_apart(self, actor: Actor, keys: Collection[str]) -> None:
        """«They are not the same bill»: none of ``keys`` with any other, but those already
        joined."""
        require_admin(actor)
        wanted = set(keys)
        if len(wanted) < 2:
            raise CounterpartyError(E_UNKNOWN)
        with acting_as(actor), self._factory.begin() as session:
            members = effective_groups(session)
            units: dict[object, set[str]] = {}
            for key in wanted:
                units.setdefault(members.get(key, key), set()).add(key)
            added = _dismiss(session, _across(list(units.values())))
            _audit(session, AuditAction.COUNTERPARTY_DISMISS, actor, None, pairs=added)

    def follow(self, actor: Actor, texts: Mapping[str, int]) -> int:
        """Keep in their group the new texts of a bill the user joined before (SPEC 16.3.15);
        how many. They can be taken out like any other, and then they are not added again."""
        require_admin(actor)
        if not texts:
            return 0
        done = 0
        with acting_as(actor), self._factory.begin() as session:
            tree = _Tree(session)
            taken = set().union(*tree.own.values())
            size = {g: len(tree.keys(g)) for g in tree.own if tree.parent[g] is None}
            for text, group in sorted(texts.items()):
                if text in taken or not 0 < size.get(group, 0) < MAX_GROUP_KEYS:
                    continue
                session.add(m.CounterpartyGroupKey(text_key=text, group_id=group))
                size[group] += 1
                done += 1
            if done:
                _audit(session, AuditAction.COUNTERPARTY_MERGE, actor, None, keys=done)
        return done

    def _known(self, keys: set[str]) -> set[str]:
        """Those of ``keys`` that are in a group or in a movement. The book is read here, before
        the transaction that writes, so that no other write waits for it."""
        with self._factory() as session:
            grouped = set(effective_groups(session))
            if keys <= grouped:
                return keys
            return keys & (grouped | set(_texts(session, self._secret)))

    @staticmethod
    def _group(session: Session, group_id: int) -> m.CounterpartyGroup:
        group = session.get(m.CounterpartyGroup, group_id)
        if group is None or group.parent_id is not None:
            raise CounterpartyError(E_GROUP_NOT_FOUND)
        return group
