"""The same bill with a text that changes a little each time (SPEC 16.3.15): pure, it only
proposes. The rule is general, without the words of any company or bank: the exact same amount,
once a month, for three months in a row, with texts that share at least half of their words.

What the user answers is what is learned. A "yes" joins the texts into a counterparty group, and
from then on the next charge that looks like those of the group is taken as one more of them
(`follow_groups`), which asks for more: it is not a question. A "no" tells the texts apart, and
they are not asked about again.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import combinations
from typing import Final

from app.core.calc.cashflow import add_months, month_start
from app.core.calc.forecast import RECUR_MAX_PER_MONTH, RECUR_TOLERANCE
from app.core.calc.model import CountedRow, Direction
from app.core.calc.numeric import ONE, in_calc_context
from app.core.calc.recurring import (
    MONTHLY_MIN,
    SERIES_MONTHS,
    VARIABLE_DAYS,
    RecurringSeries,
    day_gap,
    month_of,
    usual_day,
)

TEXT_PAIR_BUDGET: Final = 100_000  # pairs of texts looked at in a book; with more, no question
_PREFIX: Final = 4  # letters of a word that the bank cut short
_FOLLOW_MONTHS: Final = 2  # since the last charge: one of them may be missing
_FOLLOW_TEXTS: Final = 24  # the last texts of a bill, to compare a new one with them
_MAX_TEXTS: Final = 200  # texts with the same amount: with more, nothing is said of it
_MAX_FAMILY: Final = 60  # texts of one bill: two years of them, and a few more
_RECENT_MONTHS: Final = 2  # the last charge is at most this old, or it is over
_TWIN_DAYS: Final = 75  # two months and some days

Pair = tuple[str, str]  # two texts the user told apart, in order
Words = frozenset[str]


@dataclass(frozen=True)
class MonthlyGuess:
    """Charges of the same amount that look like one monthly bill: a question."""

    direction: Direction
    currency: str
    amount: Decimal  # without sign, in `currency`
    keys: tuple[str, ...]  # the texts to join, by their key
    movements: tuple[int, ...]  # by date


class _Budget:
    """Pairs of texts that may still be looked at."""

    def __init__(self) -> None:
        self.left = TEXT_PAIR_BUDGET

    def take(self, n: int) -> bool:
        if n > self.left:
            self.left = 0
            return False
        self.left -= n
        return True


@dataclass
class _Bill:
    """A monthly bill of a group, as it goes on."""

    key: str
    day: int
    per_month: int
    start: date  # the last month of what is known of it
    charges: dict[date, list[Decimal]]  # month -> amounts, without sign
    core: Words  # in every text of the group
    keys: list[str]
    texts: list[Words] = field(default_factory=list)


def _cut(a: str, b: str) -> bool:
    """One of the words is the other one cut short."""
    return min(len(a), len(b)) >= _PREFIX and (a.startswith(b) or b.startswith(a))


def _alike(first: Words, second: Words) -> bool:
    if not first or not second:
        return False
    whole = len(first) + len(second)
    if 4 * min(len(first), len(second)) < whole:
        return False
    common = len(first & second)
    if 4 * common >= whole:
        return True
    left: dict[str, list[str]] = defaultdict(list)
    for word in sorted(second - first):
        left[word[:_PREFIX]].append(word)
    for word in sorted(first - second):
        near = left.get(word[:_PREFIX], [])
        found = next((x for x in near if _cut(x, word)), None)
        if found is not None:
            near.remove(found)
            common += 1
    return 4 * common >= whole


def alike(a: Sequence[str], b: Sequence[str]) -> bool:
    """Two texts share at least half of their words; one that was cut short is the same."""
    return _alike(frozenset(a), frozenset(b))


def _has(words: Words, wanted: str) -> bool:
    return wanted in words or any(_cut(w, wanted) for w in words)


def _core(texts: Iterable[Words]) -> Words:
    """The words that are in every text: the name, without what changes."""
    core: Words | None = None
    for words in texts:
        core = words if core is None else frozenset(w for w in core if _has(words, w))
        if not core:
            break
    return core or frozenset()


def _told_apart(keys: Sequence[str], apart: AbstractSet[Pair]) -> bool:
    if not apart:
        return False
    return any((a, b) in apart for a, b in combinations(sorted(keys), 2))


def _near(amount: Decimal, usual: Decimal) -> bool:
    return abs(amount - usual) <= RECUR_TOLERANCE * usual


# --------------------------------------------------------------------------- after a yes


@in_calc_context
def follow_groups(
    rows: Sequence[CountedRow],
    series: Sequence[RecurringSeries],
    groups: Mapping[str, str],
    words: Mapping[str, Sequence[str]],
    apart: AbstractSet[Pair] = frozenset(),
) -> dict[str, str]:
    """`text_key` -> key of the group it goes on with: the user joined the texts of a monthly
    bill, and this is its next charge with yet another text. It has the words that all of them
    have, much the same amount and day, and comes in a month the bill has not been charged in; so
    does every later charge with that text. Those from before what the bill has (a text that says
    the month, a year ago) may be of another amount. Month by month, the nearest day goes first."""
    members: dict[str, list[str]] = defaultdict(list)
    for joined, group in groups.items():
        if joined in words:
            members[group].append(joined)
    bills: dict[tuple[Direction, str], list[_Bill]] = defaultdict(list)
    for s in series:
        if s.key[0] != "group" or s.periodicity != "monthly" or not members[s.key[1]]:
            continue
        keys = members[s.key[1]]
        charged: dict[date, list[Decimal]] = defaultdict(list)
        for c in s.charges:
            charged[c.month].append(c.amount)
        texts = [frozenset(words[k]) for k in keys]
        bills[(s.direction, s.currency)].append(
            _Bill(s.key[1], s.day, s.per_period, max(charged), charged, _core(texts), keys, texts)
        )
    if not bills:
        return {}
    steady = {s.key[1] for s in series if s.periodicity != "yearly"}
    loose: dict[tuple[Direction, str], dict[str, list[CountedRow]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for r in sorted(rows, key=lambda r: (r.on, r.movement_id)):
        text = r.text_key
        if text and r.value > 0 and text not in groups and text not in steady and words.get(text):
            loose[(r.side, r.currency)][text].append(r)
    out: dict[str, str] = {}
    budget = _Budget()
    for line, mine in bills.items():
        _follow(mine, loose.get(line, {}), words, apart, out, budget)
    return out


def _follow(
    bills: Sequence[_Bill],
    loose: Mapping[str, Sequence[CountedRow]],
    words: Mapping[str, Sequence[str]],
    apart: AbstractSet[Pair],
    out: dict[str, str],
    budget: _Budget,
) -> None:
    # charges by calendar month, and in it by amount
    starts: dict[date, list[tuple[Decimal, str]]] = defaultdict(list)
    for text, found in loose.items():
        for r in found:
            starts[month_start(r.on)].append((abs(r.amount), text))
    for entries in starts.values():
        entries.sort()
    if not starts:
        return
    month, last = add_months(min(b.start for b in bills), 1), add_months(max(starts), 1)
    while month <= last:
        picks: list[tuple[int, Decimal, str, date, str, _Bill]] = []
        for bill in bills:
            usual = _usual(bill, month)
            if not usual:
                continue
            for text in _starting(starts, month, usual):
                if text in out or not budget.take(1):
                    continue
                since = _since(bill, loose[text])
                if since and _goes_on(bill, text, loose[text], month, words, apart, budget):
                    r = since[0]
                    gap = min(abs(abs(r.amount) - x) for x in usual)
                    picks.append((day_gap(r.on.day, bill.day), gap, bill.key, r.on, text, bill))
        picks.sort(key=lambda p: p[:5])
        for *_, text, bill in picks:
            if text in out or not _free(bill, loose[text]):
                continue
            out[text] = bill.key
            for r in loose[text]:
                bill.charges.setdefault(month_of(r.on, bill.day), []).append(abs(r.amount))
            bill.keys.append(text)
            bill.texts.append(frozenset(words[text]))
        month = add_months(month, 1)


def _usual(bill: _Bill, month: date) -> list[Decimal]:
    """What it was charged before `month`; nothing if the bill has nothing to go on there."""
    if month <= bill.start or len(bill.charges.get(month, ())) >= bill.per_month:
        return []
    for k in range(1, _FOLLOW_MONTHS + 1):
        if found := bill.charges.get(add_months(month, -k)):
            return found
    return []


def _starting(
    starts: Mapping[date, Sequence[tuple[Decimal, str]]], month: date, usual: Sequence[Decimal]
) -> list[str]:
    """The texts charged around `month` with an amount like those of `usual`."""
    out: dict[str, None] = {}
    for k in (-1, 0, 1):
        entries = starts.get(add_months(month, k), ())
        for amount in usual:
            low = bisect_left(entries, (amount * (ONE - RECUR_TOLERANCE), ""))
            high = bisect_right(entries, amount * (ONE + RECUR_TOLERANCE), key=lambda x: x[0])
            out.update((text, None) for _, text in entries[low:high])
    return list(out)


def _since(bill: _Bill, found: Sequence[CountedRow]) -> list[CountedRow]:
    """The charges of a text after the last one that the user joined."""
    return [r for r in found if month_of(r.on, bill.day) > bill.start]


def _free(bill: _Bill, found: Sequence[CountedRow]) -> bool:
    """Every charge of a text falls in a month in which the bill lacks one."""
    counts = Counter(month_of(r.on, bill.day) for r in found)
    return all(n + len(bill.charges.get(m, ())) <= bill.per_month for m, n in counts.items())


def _goes_on(
    bill: _Bill,
    text: str,
    found: Sequence[CountedRow],
    month: date,
    words: Mapping[str, Sequence[str]],
    apart: AbstractSet[Pair],
    budget: _Budget,
) -> bool:
    since = _since(bill, found)
    if month_of(since[0].on, bill.day) != month or not _free(bill, found):
        return False
    usual = _usual(bill, month)
    # with one word in common, or none, the name says little: the amount has to be the same
    exact = len(bill.core) < 2
    for r in found:
        if day_gap(r.on.day, bill.day) > VARIABLE_DAYS:
            return False
    for r in since:
        amount = abs(r.amount)
        if not any(amount == x if exact else _near(amount, x) for x in usual):
            return False
    mine = frozenset(words[text])
    if not all(_has(mine, w) for w in bill.core):
        return False
    if any((min(text, k), max(text, k)) in apart for k in bill.keys):
        return False
    recent = bill.texts[-_FOLLOW_TEXTS:]
    return budget.take(len(recent)) and any(_alike(mine, t) for t in recent)


# --------------------------------------------------------------------------- the question


def joined_bills(
    series: Sequence[RecurringSeries],
    groups: Mapping[str, str],
    words: Mapping[str, Sequence[str]],
) -> list[MonthlyGuess]:
    """The monthly bills that the user has already joined, as they are now."""
    members: dict[str, list[str]] = defaultdict(list)
    for text, group in groups.items():
        if text in words:
            members[group].append(text)
    return [
        MonthlyGuess(
            direction=s.direction,
            currency=s.currency,
            amount=s.charges[-1].amount,
            keys=tuple(members[s.key[1]]),
            movements=tuple(c.movement_id for c in s.charges),
        )
        for s in series
        if s.key[0] == "group" and s.periodicity == "monthly" and members[s.key[1]]
    ]


@in_calc_context
def monthly_guesses(
    rows: Sequence[CountedRow],
    month: date,
    series: Sequence[RecurringSeries],
    groups: Mapping[str, str],
    words: Mapping[str, Sequence[str]],
    apart: AbstractSet[Pair] = frozenset(),
) -> tuple[list[MonthlyGuess], frozenset[int]]:
    """(what may be one monthly bill, the movements that are not a yearly charge).

    The first ones are asked about, over the complete months before `month`. The second ones are
    those and any other with a twin a month or two away: whatever the user answers, or before
    there are three of them, a charge that has come again is not a yearly one. Beyond
    `TEXT_PAIR_BUDGET` nothing more is found; what has fewer texts goes first."""
    month = month_start(month)
    first = add_months(month, -SERIES_MONTHS)
    known = {s.key[1] for s in series if s.periodicity != "yearly"} | set(groups.values())
    same: dict[tuple[Direction, str, Decimal], list[CountedRow]] = defaultdict(list)
    for r in rows:
        if r.text_key is not None and r.value > 0 and r.on >= first and words.get(r.text_key):
            same[(r.side, r.currency, abs(r.amount))].append(r)
    guesses: list[MonthlyGuess] = []
    repeated: set[int] = set()
    budget = _Budget()
    texts_of = {k: sorted({r.text_key or "" for r in found}) for k, found in same.items()}
    for line in sorted(same, key=lambda k: (len(texts_of[k]), k)):
        side, currency, amount = line
        found, texts = same[line], texts_of[line]
        if not 1 < len(texts) <= _MAX_TEXTS or not _with_a_twin(found):
            continue
        if not budget.take(len(texts) * (len(texts) - 1) // 2):
            break
        sets = {t: frozenset(words[t]) for t in texts}
        for together in _families(texts, sets):
            if len({groups.get(t, t) for t in together}) < 2:
                continue
            members = set(together)
            mine = sorted(
                (r for r in found if r.text_key in members), key=lambda r: (r.on, r.movement_id)
            )
            repeated |= _with_a_twin(mine)
            if len(together) > _MAX_FAMILY:
                continue
            for bill in _bills(mine, groups, known):
                keys = sorted({r.text_key or "" for part in bill for r in part})
                if (
                    len({groups.get(k, k) for k in keys}) > 1
                    and any(_every_month([r for r in part if r.on < month], month) for part in bill)
                    and not _told_apart(keys, apart)
                    and _core(sets[k] for k in keys)
                ):
                    asked = sorted(
                        (r for part in bill for r in part if r.on < month),
                        key=lambda r: (r.on, r.movement_id),
                    )
                    guesses.append(
                        MonthlyGuess(
                            side,
                            currency,
                            amount,
                            tuple(keys),
                            tuple(r.movement_id for r in asked),
                        )
                    )
    guesses.sort(key=lambda g: (g.direction, -g.amount, g.keys))
    return guesses, frozenset(repeated)


@in_calc_context
def dearer_next_charges(
    rows: Sequence[CountedRow],
    guesses: Sequence[MonthlyGuess],
    last_on: Mapping[int, date],
    words: Mapping[str, Sequence[str]],
) -> set[int]:
    """Those of `rows` that are the next charge of a monthly bill, asked about or already joined,
    dearer or cheaper by a little: not a yearly one. `last_on` has the date of
    the last movement of each."""
    if len(rows) * len(guesses) > TEXT_PAIR_BUDGET:
        return set()
    out: set[int] = set()
    cores: dict[int, Words] = {}
    for r in rows:
        mine = frozenset(words.get(r.text_key or "", ()))
        for n, g in enumerate(guesses):
            if (
                (g.direction, g.currency) != (r.side, r.currency)
                or not _near(abs(r.amount), g.amount)
                or not timedelta(0) < r.on - last_on[g.movements[-1]] <= timedelta(days=_TWIN_DAYS)
            ):
                continue
            if n not in cores:
                cores[n] = _core(frozenset(words[k]) for k in g.keys)
            if cores[n] and all(_has(mine, w) for w in cores[n]):
                out.add(r.movement_id)
                break
    return out


def _with_a_twin(rows: Sequence[CountedRow]) -> set[int]:
    """Those that have another one of the same amount a month or two away."""
    day = usual_day([r.on.day for r in rows])
    months = {r.movement_id: month_of(r.on, day) for r in rows}
    near = set(months.values())
    around = {m: any(add_months(m, k) in near for k in (-2, -1, 1, 2)) for m in near}
    return {ident for ident, month in months.items() if around[month]}


def _bills(
    rows: Sequence[CountedRow], groups: Mapping[str, str], known: AbstractSet[str]
) -> list[list[list[CountedRow]]]:
    """`rows`, by date, as bills of one charge a month: two alike in the same month are of two.

    What is already known as one (a group, a text that repeats by itself) is one of them; each of
    the others goes to the one that has nothing that month and is paid on the nearest day. Those
    that share a text come together, as they can only be joined together: two equal bills whose
    text says the month. Nothing if there are more than two new ones, which is a shop."""
    fixed: dict[str, list[CountedRow]] = defaultdict(list)
    loose: list[CountedRow] = []
    for r in rows:
        unit = groups.get(r.text_key or "", r.text_key or "")
        if unit in known:
            fixed[unit].append(r)
        else:
            loose.append(r)
    bills = [fixed[unit] for unit in sorted(fixed)]
    days = [usual_day([r.on.day for r in bill]) for bill in bills]
    months = [{month_of(r.on, day) for r in bill} for bill, day in zip(bills, days, strict=True)]
    new = len(bills)
    of_text: dict[str, set[int]] = defaultdict(set)
    for r in loose:
        text = r.text_key or ""
        free = [n for n in range(len(bills)) if month_of(r.on, days[n]) not in months[n]]
        own = [n for n in free if n in of_text[text]]
        if of_text[text] and not own:  # another one like it: of a new bill, not of a known one
            free = [n for n in free if n >= new]
        n = min(own or free, key=lambda x: (day_gap(r.on.day, days[x]), x), default=-1)
        if n < 0:
            if len(bills) - new == RECUR_MAX_PER_MONTH:
                return []
            n = len(bills)
            bills.append([])
            days.append(r.on.day)
            months.append(set())
        of_text[text].add(n)
        bills[n].append(r)
        months[n].add(month_of(r.on, days[n]))
    parent = {n: n for n in range(len(bills))}
    for shared in of_text.values():
        low = min(_root(parent, n) for n in shared)
        for n in shared:
            parent[_root(parent, n)] = low
    out: dict[int, list[list[CountedRow]]] = defaultdict(list)
    for n, bill in enumerate(bills):
        out[_root(parent, n)].append(sorted(bill, key=lambda r: (r.on, r.movement_id)))
    return list(out.values())


def _every_month(rows: Sequence[CountedRow], month: date) -> bool:
    """The last three months in a row, once in each month of the last year, near the same day,
    and not over yet."""
    if not rows:
        return False
    day = usual_day([r.on.day for r in rows])
    counts = Counter(month_of(r.on, day) for r in rows)
    last = max(counts)
    recent = [r for r in rows if month_of(r.on, day) > add_months(last, -12)]
    return (
        last >= add_months(month, -_RECENT_MONTHS)
        and all(add_months(last, -k) in counts for k in range(MONTHLY_MIN))
        and all(counts[month_of(r.on, day)] == 1 for r in recent)
        and all(day_gap(r.on.day, day) <= VARIABLE_DAYS for r in recent)
    )


def _root[T](parent: dict[T, T], x: T) -> T:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def _families(texts: Sequence[str], words: Mapping[str, Words]) -> list[list[str]]:
    """The texts that are alike, directly or through another one."""
    parent = {t: t for t in texts}
    for a, b in combinations(texts, 2):
        x, y = _root(parent, a), _root(parent, b)
        if x != y and _alike(words[a], words[b]):
            parent[max(x, y)] = min(x, y)
    out: dict[str, list[str]] = defaultdict(list)
    for t in texts:
        out[_root(parent, t)].append(t)
    return [found for found in out.values() if len(found) > 1]
