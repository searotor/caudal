"""Which charge is the withholding of which interest (pure; no text of the movements is read).

A bank may pay interest gross and charge the withholding afterwards as a movement of its own. A
charge in the same account, dated from the day of the interest up to `WINDOW_DAYS` later, is
taken as its withholding. Each charge answers for one interest only. When the usual withholding
is known, the charge that agrees with it wins; a charge not marked as a tax is only taken then.
What the user decided is given apart and is never changed.
"""

from __future__ import annotations

from bisect import bisect_left, insort
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Final

from app.core.calc.numeric import calc_context
from app.core.calc.withholding import is_usual

WINDOW_DAYS: Final = 7
# A charge above this share of the interest is some other tax paid from the same account.
MAX_SHARE: Final = Decimal("0.5")
_GONE: Final = Decimal("Infinity")  # the amount of a charge already given to an interest


@dataclass(frozen=True)
class Entry:
    id: int
    account_id: int
    on: date
    amount: Decimal  # positive, in the base currency (a charge too)
    expected: Decimal | None = None  # of an interest: the usual withholding, if known
    strong_only: bool = False  # of a charge: nothing says it is a tax but its amount


class _Charges:
    """The free charges of one account. Every search costs the logarithm of how many there are,
    so a month with thousands of small interests does not take the square of them."""

    def __init__(self, charges: Sequence[Entry]) -> None:
        self._all = sorted(charges, key=lambda e: (e.on, e.id))
        self._place = {c.id: i for i, c in enumerate(self._all)}
        self._days = [c.on for c in self._all]
        self._by_amount: dict[date, list[tuple[Decimal, int]]] = {}
        for c in self._all:
            insort(self._by_amount.setdefault(c.on, []), (c.amount, c.id))
        # A tree of minimums: the leaves are the charges marked as a tax, by date.
        self._size = 1 << len(self._all).bit_length()
        self._least = [_GONE] * (2 * self._size)
        for i, c in enumerate(self._all):
            if not c.strong_only:
                self._least[self._size + i] = c.amount
        for i in range(self._size - 1, 0, -1):
            self._least[i] = min(self._least[2 * i], self._least[2 * i + 1])

    def nearest(self, on: date, expected: Decimal, limit: Decimal) -> Entry | None:
        """The charge of the window, up to `limit`, whose amount is nearest to `expected`; the
        oldest one if two are as near."""
        best: tuple[Decimal, date, int] | None = None
        for days in range(WINDOW_DAYS + 1):
            day = on + timedelta(days=days)
            amounts = self._by_amount.get(day)
            if not amounts:
                continue
            above = bisect_left(amounts, (min(expected, limit), 0))
            sides = [amounts[above]] if above < len(amounts) else []
            if above:
                # the first of the charges with the amount just below
                sides.append(amounts[bisect_left(amounts, (amounts[above - 1][0], 0))])
            for amount, i in sides:
                key = (abs(amount - expected), day, i)
                if amount <= limit and (best is None or key < best):
                    best = key
        return None if best is None else self._all[self._place[best[2]]]

    def oldest(self, on: date, limit: Decimal) -> Entry | None:
        """The oldest charge of the window marked as a tax, up to `limit`."""
        i = self._size + bisect_left(self._days, on)
        while self._least[i] > limit:
            while i & 1:  # a right branch: go on with what follows its parent
                i >>= 1
            if i == 0:
                return None
            i += 1
        while i < self._size:
            i *= 2
            if self._least[i] > limit:
                i += 1
        found = self._all[i - self._size]
        return found if found.on <= on + timedelta(days=WINDOW_DAYS) else None

    def take(self, charge: Entry) -> None:
        amounts = self._by_amount[charge.on]
        del amounts[bisect_left(amounts, (charge.amount, charge.id))]
        i = self._size + self._place[charge.id]
        self._least[i] = _GONE
        while i > 1:
            i >>= 1
            self._least[i] = min(self._least[2 * i], self._least[2 * i + 1])


def match_withholdings(
    interests: Iterable[Entry],
    charges: Iterable[Entry],
    decided: Mapping[int, Entry | None] | None = None,
    taken: frozenset[int] = frozenset(),
) -> dict[int, Entry]:
    """{interest id: its charge}. `decided` is the user's choice per interest (a charge or
    none) and `taken` the charges chosen by hand anywhere: none of them is matched again. Then
    every interest takes a charge that agrees with its expected withholding (the oldest
    interest first), and the rest take the oldest free charge marked as a tax that fits."""
    decided = decided or {}
    used = set(taken) | {c.id for c in decided.values() if c is not None}
    by_account: dict[int, list[Entry]] = {}
    for charge in charges:
        if charge.id not in used and charge.amount > 0:
            by_account.setdefault(charge.account_id, []).append(charge)
    free = {account: _Charges(own) for account, own in by_account.items()}
    found = {i: c for i, c in decided.items() if c is not None}
    ordered = [
        i
        for i in sorted(interests, key=lambda e: (e.on, e.id))
        if i.id not in decided and i.account_id in free
    ]
    with calc_context():
        for interest in ordered:
            expected = interest.expected
            if not expected:
                continue
            mine = free[interest.account_id]
            near = mine.nearest(interest.on, expected, interest.amount * MAX_SHARE)
            # What agrees is what is near enough: if the nearest does not, none does.
            if near is not None and is_usual(near.amount, expected, interest.amount):
                found[interest.id] = near
                mine.take(near)
        for interest in ordered:
            if interest.id in found:
                continue
            mine = free[interest.account_id]
            old = mine.oldest(interest.on, interest.amount * MAX_SHARE)
            if old is not None:
                found[interest.id] = old
                mine.take(old)
    return found
