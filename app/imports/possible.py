"""Possible duplicates in the import preview (SPEC 6.6.9, 1.0.2).

Some banks write the same movement with another punctuation in a later statement. The fingerprint
of a row includes its text, so such a row is not a duplicate for Caudal. When account, date, value
date and amount are those of a stored movement and the text only changes in punctuation, spaces or
case, the preview shows both and the user decides: distinct (imported) or the same (a duplicate).
Nothing is decided on its own and no stored fingerprint changes.

What is remembered is only "this key is that key" (``import_same_row``), never a text. The preview
lists the rows it skips by memory, and answering "distinct" there corrects it. A movement imported
as distinct has its own key, so that answer needs no memory.

The search is linear: every stored movement is taken out of its slot once (SUB-D6). Above the
limits nothing is searched and the preview says so (``W_POSSIBLE_TRUNCATED``).
"""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict, defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Final, Literal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.textnorm import normalize_text
from app.db import models as m
from app.imports.match_original import MatchOriginal
from app.imports.types import ImportError_, SourceRef

Answer = Literal["same", "distinct"]
MAX_SHOWN: Final = 200  # pairs of each kind (undecided, decided, remembered) sent to the page
MAX_PARTS: Final = 60  # above this, a text is marked whole: the page stays small
MAX_READ: Final = 200_000  # stored movements read for one preview
MAX_LIKELY: Final = 20_000  # of them, those with the account, dates and amount of a row
_CHUNK: Final = 400
_CENTS: Final = Decimal("0.0001")  # the scale of a stored amount
_UNITS: Final = Decimal("0.00000001")
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
_KEY = re.compile(r"[0-9a-f]{64}:[0-9a-f]{64}\Z")

Parts = tuple[tuple[str, bool], ...]  # (text, does it differ in the other side?)


@dataclass(frozen=True, slots=True)
class PossibleDuplicate:
    """A row of the file and the stored movement it may be."""

    key: str  # "<key of the row>:<key of the movement>"
    ref: SourceRef
    account_id: int
    trade_date: date
    value_date: date | None
    amount: Decimal
    currency: str
    movement_id: int | None  # None: a line kept in a match (SPEC 6.6.5)
    new_text: Parts
    old_text: Parts
    answer: Answer | None
    remembered: bool = False  # answered in an earlier import


@dataclass(frozen=True, slots=True)
class Pair:
    """A row and the key of a stored movement, before its texts are compared for the page."""

    row: NewRow
    kept: str
    stored: Stored | None  # None: a remembered one, not read yet
    answer: Answer | None
    remembered: bool = False

    @property
    def key(self) -> str:
        return f"{self.row.key}:{self.kept}"

    @property
    def at(self) -> tuple[int, int]:
        return self.row.ref.sheet, self.row.ref.row


@dataclass(frozen=True, slots=True)
class NewRow:
    """What this module needs of a row that is about to be imported."""

    ref: SourceRef
    account_id: int
    key: str
    trade_date: date
    value_date: date | None
    amount: Decimal
    currency: str
    instrument_id: int | None
    units: Decimal | None
    description: str | None
    external_id: str | None


@dataclass(frozen=True, slots=True)
class Stored:
    key: str
    movement_id: int | None
    description: str | None
    external_id: str | None


# account, date, value date, amount, currency, instrument, units
_Base = tuple[int, date, date | None, Decimal, str, int | None, Decimal | None]


@lru_cache(maxsize=4096)
def _fold(ch: str) -> str:
    """The letters and digits of ``ch`` without case; "" for anything else."""
    text = unicodedata.normalize("NFKC", ch.casefold())
    return "".join(c for c in text if unicodedata.category(c)[0] in "LNM")


def fold_text(value: str | None) -> str:
    """``value`` without punctuation, spaces or case. Accents do count."""
    if not value:
        return ""
    if value.isascii():  # the same, much faster
        return _NOT_ALNUM.sub("", value.lower())
    return "".join(map(_fold, unicodedata.normalize("NFC", value)))


def _pieces(value: str) -> tuple[list[str], list[str]]:
    """The letters and digits of a text and what goes before each of them (and at the end)."""
    letters, gaps, gap = [], [], ""
    for ch in value:
        if _fold(ch):
            letters.append(ch)
            gaps.append(gap)
            gap = ""
        else:
            gap += ch
    return letters, [*gaps, gap]


def _joined(pieces: Iterable[tuple[str, bool]]) -> Parts:
    out: list[tuple[str, bool]] = []
    for text, changed in pieces:
        if not text:
            continue
        if out and out[-1][1] == changed:
            out[-1] = (out[-1][0] + text, changed)
        else:
            out.append((text, changed))
    return tuple(out)


def compare_texts(new: str | None, old: str | None) -> tuple[Parts, Parts]:
    """Both texts in parts, marking what is not the same in the other. Linear in their length."""
    a, b = (unicodedata.normalize("NFC", x or "") for x in (new, old))
    (la, ga), (lb, gb) = _pieces(a), _pieces(b)
    if [_fold(x) for x in la] != [_fold(x) for x in lb]:
        return _joined([(a, False)]), _joined([(b, False)])

    def side(
        letters: list[str], gaps: list[str], others: list[str], other_gaps: list[str]
    ) -> Iterator[tuple[str, bool]]:
        for i, gap in enumerate(gaps):
            yield gap, gap != other_gaps[i]
            if i < len(letters):
                yield letters[i], letters[i] != others[i]

    new_parts, old_parts = _joined(side(la, ga, lb, gb)), _joined(side(lb, gb, la, ga))
    if max(len(new_parts), len(old_parts)) > MAX_PARTS:
        return _joined([(a, True)]), _joined([(b, True)])
    return new_parts, old_parts


def _chunks[T](values: Sequence[T]) -> Iterator[Sequence[T]]:
    for i in range(0, len(values), _CHUNK):
        yield values[i : i + _CHUNK]


def _remembered(session: Session, rows: Sequence[NewRow]) -> dict[tuple[int, str], str]:
    t = m.ImportSameRow
    found: dict[tuple[int, str], str] = {}
    for chunk in _chunks(sorted({r.key for r in rows})):
        for account_id, key, kept in session.execute(
            select(t.account_id, t.dedupe_key, t.kept_key).where(t.dedupe_key.in_(chunk))
        ):
            found[(account_id, key)] = kept
    return found


def _base(
    account_id: int,
    trade_date: date,
    value_date: date | None,
    amount: Decimal,
    currency: str,
    instrument_id: int | None = None,
    units: Decimal | None = None,
) -> _Base:
    return (
        account_id, trade_date, value_date, amount.quantize(_CENTS), currency, instrument_id,
        None if units is None else units.quantize(_UNITS),
    )  # fmt: skip


def _row_base(r: NewRow) -> _Base:
    return _base(
        r.account_id, r.trade_date, r.value_date, r.amount, r.currency, r.instrument_id, r.units
    )


def _line(text: str | None) -> tuple[_Base, Stored] | None:
    """The line an applied match keeps, with the key it had."""
    line = MatchOriginal.model_validate_json(text).absorbed if text else None
    if line is None or line.dedupe_key is None:
        return None
    base = _base(line.account_id, line.trade_date, line.value_date, line.amount, line.currency)
    return base, Stored(line.dedupe_key, None, line.description, line.external_id)


def _read(session: Session, rows: Sequence[NewRow]) -> Iterator[tuple[_Base, Stored]]:
    """The imported movements on the days of ``rows``, and the lines an applied match keeps."""
    days: dict[int, set[date]] = defaultdict(set)
    for r in rows:
        days[r.account_id].add(r.trade_date)
    mv, mt = m.Movement, m.MovementMatch
    for account_id, wanted in sorted(days.items()):
        for chunk in _chunks(sorted(wanted)):
            for x in session.execute(
                select(
                    mv.id, mv.dedupe_key, mv.trade_date, mv.value_date, mv.amount, mv.currency,
                    mv.instrument_id, mv.units, mv.description, mv.external_id,
                )
                .where(
                    mv.account_id == account_id,
                    mv.trade_date.in_(chunk),
                    mv.dedupe_key.is_not(None),
                )
                .order_by(mv.id)
                .limit(MAX_READ + 1)
            ):  # fmt: skip
                yield (
                    _base(
                        account_id, x.trade_date, x.value_date, x.amount, x.currency,
                        x.instrument_id, x.units,
                    ),
                    Stored(x.dedupe_key, x.id, x.description, x.external_id),
                )  # fmt: skip
            for text in session.scalars(
                select(mt.original)
                .where(
                    mt.status == m.MatchStatus.APPLIED,
                    mt.absorbed_account_id == account_id,
                    mt.absorbed_dedupe_key.is_not(None),
                    func.json_extract(mt.original, "$.absorbed.trade_date").in_(
                        [d.isoformat() for d in chunk]
                    ),
                )
                .order_by(mt.id)
                .limit(MAX_READ + 1)
            ):
                kept = _line(text)
                if kept is not None:
                    yield kept


@dataclass(slots=True)
class _Slot:
    """The stored movements a row may be, by their text and by the identifier of the bank.

    One movement is in two queues, so it is dropped from each when it comes out already used. An
    ``OrderedDict`` because taking the first of a ``dict`` gets slower as its first ones go."""

    # external id (None: whatever it is) -> exact text -> movements
    queues: dict[str | None, OrderedDict[str, deque[Stored]]] = field(default_factory=dict)

    def add(self, s: Stored) -> None:
        text = normalize_text(s.description or "")
        for bank_id in {None, s.external_id or ""}:
            texts = self.queues.setdefault(bank_id, OrderedDict())
            texts.setdefault(text, deque()).append(s)

    def take(self, row: NewRow, used: set[tuple[int, str]]) -> Stored | None:
        """A free movement with another text. The bank tells apart two different identifiers."""
        mine = normalize_text(row.description or "")
        for bank_id in (row.external_id, "") if row.external_id else (None,):
            texts = self.queues.get(bank_id, OrderedDict())
            while len(texts) > (mine in texts):
                text = next(t for t in texts if t != mine)
                found = self._next(texts, text, row.account_id, used)
                if found is not None:
                    return found
        return None

    @staticmethod
    def _next(
        texts: OrderedDict[str, deque[Stored]],
        text: str,
        account_id: int,
        used: set[tuple[int, str]],
    ) -> Stored | None:
        queue = texts[text]
        while queue:
            s = queue.popleft()
            if (account_id, s.key) not in used:
                if not queue:
                    del texts[text]
                return s
        del texts[text]
        return None


def _slots(session: Session, rows: Sequence[NewRow]) -> dict[tuple[_Base, str], _Slot] | None:
    """The stored movements that differ from a row in the text at most; ``None``: too many."""
    wanted = {_row_base(r) for r in rows}
    found: dict[tuple[_Base, str], _Slot] = defaultdict(_Slot)
    likely = 0
    for n, (base, s) in enumerate(_read(session, rows), 1):
        if n > MAX_READ:
            return None
        if base not in wanted:
            continue
        likely += 1
        if likely > MAX_LIKELY:
            return None
        found[(base, fold_text(s.description))].add(s)
    return found


@dataclass(frozen=True, slots=True)
class PossiblePlan:
    pairs: tuple[Pair, ...] = ()
    known: tuple[Pair, ...] = ()  # the user already said it is that movement: skipped
    forget: tuple[tuple[int, str], ...] = ()  # remembered, but now answered as distinct
    truncated: bool = False  # too many stored movements: nothing was searched

    @property
    def undecided(self) -> int:
        return sum(1 for p in self.pairs if p.answer is None)


def _take(
    slot: _Slot, row: NewRow, used: set[tuple[int, str]], answers: dict[str, Answer]
) -> Pair | None:
    s = slot.take(row, used)
    if s is None:
        return None
    used.add((row.account_id, s.key))
    return Pair(row, s.key, s, answers.get(f"{row.key}:{s.key}"))


def plan_possible(
    session: Session,
    rows: Sequence[NewRow],
    taken: set[tuple[int, str]],
    exists: Callable[[set[str]], set[tuple[int, str]]],
    answers: dict[str, Answer],
) -> PossiblePlan:
    """Pair the new ``rows`` with stored movements, each movement with one row at most.

    ``taken``: (account, key) of the movements that another row of the file already is, exactly;
    ``exists`` says which keys are stored. A remembered answer counts only while the movement it
    names is stored and no other row of this file is that movement: two rows in one statement
    are two movements for the bank, so the question is asked again. An answer of this preview
    always wins over what is remembered, whenever that was written.
    """
    if not rows:
        return PossiblePlan()
    used = set(taken)
    remembered = _remembered(session, rows)
    alive = exists(set(remembered.values())) if remembered else set()
    told_apart = {k.split(":")[0] for k, v in answers.items() if v == "distinct"}
    known: list[Pair] = []
    pairs: list[Pair] = []
    forget: list[tuple[int, str]] = []
    open_rows: list[NewRow] = []
    for r in rows:
        kept = remembered.get((r.account_id, r.key))
        if kept is None or (r.account_id, kept) not in alive:
            open_rows.append(r)
            continue
        answer = answers.get(f"{r.key}:{kept}")
        if answer == "distinct":
            forget.append((r.account_id, r.key))
        elif (r.account_id, kept) not in used and r.key not in told_apart:
            known.append(Pair(r, kept, None, "same", remembered=True))
            used.add((r.account_id, kept))
            continue
        used.add((r.account_id, kept))
        pairs.append(Pair(r, kept, None, answer))
    slots = _slots(session, open_rows)
    # what a row is said not to be may still be another row of the file: a second round asks those
    freed: dict[tuple[_Base, str], _Slot] = defaultdict(_Slot)
    alone: list[tuple[NewRow, tuple[_Base, str]]] = []
    for r in open_rows if slots else ():
        where = (_row_base(r), fold_text(r.description))
        slot = slots.get(where) if slots else None
        if slot is None:
            continue
        pair = _take(slot, r, used, answers)
        if pair is None:
            alone.append((r, where))
            continue
        pairs.append(pair)
        if pair.answer == "distinct" and pair.stored is not None:
            used.discard((r.account_id, pair.kept))
            freed[where].add(pair.stored)
    for r, where in alone if freed else ():
        pair = _take(freed[where], r, used, answers) if where in freed else None
        if pair is None:
            continue
        pairs.append(pair)
        if pair.answer == "distinct" and pair.stored is not None:
            used.discard((r.account_id, pair.kept))
            freed[where].add(pair.stored)
    pairs.sort(key=lambda p: p.at)
    return PossiblePlan(tuple(pairs), tuple(known), tuple(forget), slots is None)


def _kept_rows(session: Session, pairs: Sequence[Pair]) -> dict[tuple[int, str], Stored]:
    """The movements of remembered ``pairs``, to show their text."""
    mv, mt = m.Movement, m.MovementMatch
    found: dict[tuple[int, str], Stored] = {}
    for chunk in _chunks(sorted({p.kept for p in pairs})):
        for text in session.scalars(
            select(mt.original).where(
                mt.status == m.MatchStatus.APPLIED, mt.absorbed_dedupe_key.in_(chunk)
            )
        ):
            line = _line(text)
            if line is not None:
                found[(line[0][0], line[1].key)] = line[1]
        for x in session.execute(
            select(mv.account_id, mv.id, mv.dedupe_key, mv.description, mv.external_id).where(
                mv.dedupe_key.in_(chunk)
            )
        ):
            if x.dedupe_key is not None:
                found[(x.account_id, x.dedupe_key)] = Stored(
                    x.dedupe_key, x.id, x.description, x.external_id
                )
    return found


def shown(session: Session, plan: PossiblePlan) -> list[PossibleDuplicate]:
    """What the page lists: the undecided first, then the decided and the remembered ones."""
    pairs = [
        *[p for p in plan.pairs if p.answer is None][:MAX_SHOWN],
        *[p for p in plan.pairs if p.answer is not None][:MAX_SHOWN],
        *plan.known[:MAX_SHOWN],
    ]
    kept = _kept_rows(session, [p for p in pairs if p.stored is None])
    out = []
    for p in pairs:
        r = p.row
        s = p.stored or kept.get((r.account_id, p.kept))
        new_text, old_text = compare_texts(r.description, s.description if s else None)
        out.append(
            PossibleDuplicate(
                p.key, r.ref, r.account_id, r.trade_date, r.value_date, r.amount, r.currency,
                s.movement_id if s else None, new_text, old_text, p.answer, p.remembered,
            )
        )  # fmt: skip
    return out


def check_keys(keys: Iterable[str]) -> None:
    if not all(_KEY.match(k) for k in keys):
        raise ImportError_("E_RANGE", "possible_duplicate")


def apply_answers(
    answers: dict[str, Answer],
    plan: PossiblePlan,
    *,
    same: Sequence[str],
    distinct: Sequence[str],
    reset: Sequence[str],
) -> dict[str, Answer]:
    """The stored answers after these ones. A pair the preview does not show is refused."""
    check_keys([*same, *distinct, *reset])
    current = {p.key for p in (*plan.pairs, *plan.known)}
    if not current.issuperset([*same, *distinct]) or set(same) & set(distinct):
        raise ImportError_("E_PREVIEW_STALE")
    out = {k: v for k, v in answers.items() if k in current and k not in set(reset)}
    out.update(dict.fromkeys(same, "same"))
    out.update(dict.fromkeys(distinct, "distinct"))
    return out


def remember(session: Session, batch_id: int, plan: PossiblePlan) -> int:
    """Inside the commit: keep the rows the user said are a stored movement. Returns how many."""
    t = m.ImportSameRow
    for account_id, key in plan.forget:
        session.execute(delete(t).where(t.account_id == account_id, t.dedupe_key == key))
    same = [p for p in plan.pairs if p.answer == "same"]
    for p in same:
        account_id, key = p.row.account_id, p.row.key
        session.execute(delete(t).where(t.account_id == account_id, t.dedupe_key == key))
        session.add(t(batch_id=batch_id, account_id=account_id, dedupe_key=key, kept_key=p.kept))
    session.flush()
    return len(same)


def forget_batch(session: Session, batch_id: int) -> None:
    session.execute(delete(m.ImportSameRow).where(m.ImportSameRow.batch_id == batch_id))


__all__ = [
    "MAX_SHOWN",
    "Answer",
    "NewRow",
    "PossibleDuplicate",
    "PossiblePlan",
    "apply_answers",
    "compare_texts",
    "fold_text",
    "forget_batch",
    "plan_possible",
    "remember",
    "shown",
]
