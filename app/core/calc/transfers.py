"""Cost split of applied securities transfer groups, one to many and many to one (SPEC 6.8.6).

Pure, no database and no float. Every public function runs in `CALC_CONTEXT` (SPEC 5.1).

- `split_by_weights`: cumulative rounding of a total by frozen weights. With C_i = w_1 + … + w_i
  and W = C_n, part i is q(total × C_i / W) − q(total × C_{i−1} / W) (multiply before dividing),
  and the last part takes the rest, so Σ parts = total exactly.
- `split_one_to_many`: each FIFO fragment of the transfer_out is split by the weights of the
  transfer_ins (cost), and each transfer_in splits its own units by the units of the fragments
  (SPEC 5.4 rule per entry). Acquisition dates are kept.
- `merge_many_to_one`: the units of the single transfer_in are split between the transfer_outs
  by their weights, then inside each transfer_out by its fragments; every fragment keeps its
  cost and date. The lots come out ordered by acquisition date (stable).
- `insert_by_date`: stable insertion of received lots into a FIFO queue by acquisition date.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol

from app.core.calc.numeric import MONEY_SCALE, UNITS_SCALE, ZERO, in_calc_context, q
from app.core.types import Money, Units

GroupShape = Literal["one_to_many", "many_to_one"]

GROUP_MAX_LEGS = 12  # SPEC 6.8.1: legs of the multiple side of a group
GROUP_MAX_DAYS = 31  # SPEC 4.2: maximum days between a transfer_out and its transfer_in

W_TRANSFER_GROUP_INVALID = "W_TRANSFER_GROUP_INVALID"

ReceivedLot = tuple[Units, Money, date]  # (units, cost_base, acquired_on)


class _FragmentLike(Protocol):
    """A FIFO fragment of a transfer_out (`app.core.calc.engine.Fragment`)."""

    @property
    def units(self) -> Units: ...
    @property
    def cost_base(self) -> Money: ...
    @property
    def acquired_on(self) -> date: ...


class _Dated(Protocol):
    @property
    def acquired_on(self) -> date: ...


@dataclass(frozen=True)
class TransferGroup:
    """An applied `security_transfer` group as the `Ledger` reads it (SPEC 6.8.11).

    `single_id` is the transfer_out (one_to_many) or the transfer_in (many_to_one); `many` are
    the legs of the other side with their frozen weight (`movement_match_leg.weight`), in
    `ordinal` order. A screen-applied pair is a one_to_many group of one leg.
    """

    match_id: int
    shape: GroupShape
    single_id: int
    many: tuple[tuple[int, Money], ...]  # (movement_id, weight) by ordinal


@dataclass(frozen=True)
class GroupWarning:
    """A group ignored by the engine (SPEC 6.8.6): its legs are treated as unpaired.

    Only the match id and closed codes (LCE-I1): never amounts, units or names.
    """

    match_id: int
    reason: Literal[
        "shape",  # unknown shape, wrong number of legs or repeated legs
        "missing",  # a leg is not in the ledger
        "type",  # a leg changed its type, sign or lost its instrument
        "peer",  # a leg has transfer_peer_id
        "dates",  # a (transfer_out, transfer_in) pair outside the 0-31 day window of 4.2
        "weight",  # a weight <= 0
        "overlap",  # a leg is already in another applied group
    ]
    code: str = W_TRANSFER_GROUP_INVALID


def _cumulative_parts(total: Money, weights: Sequence[Money], scale: int) -> list[Money]:
    """Cumulative rounding by weights; the last part takes the rest (Σ = total exactly)."""
    if not weights:
        raise ValueError("E_GROUP_NO_WEIGHTS")
    if any(w <= 0 for w in weights):
        raise ValueError("E_GROUP_WEIGHT")
    whole = sum(weights, ZERO)
    parts: list[Money] = []
    cumulative = ZERO
    previous = ZERO
    for w in weights[:-1]:
        cumulative += w
        rounded = q(total * cumulative / whole, scale)
        parts.append(rounded - previous)
        previous = rounded
    parts.append(total - previous)
    return parts


def _units_by_fragments(units: Units, taken: Sequence[Units], units_out: Units) -> list[Units]:
    """SPEC 5.4: q(units × taken_k / units_out, 8); the last fragment takes the rest."""
    out: list[Units] = []
    assigned = ZERO
    for k, t in enumerate(taken):
        if k == len(taken) - 1:
            out.append(units - assigned)
        else:
            part = q(units * t / units_out, UNITS_SCALE)
            out.append(part)
            assigned += part
    return out


@in_calc_context
def split_by_weights(
    total: Money, weights: Sequence[Money], scale: int = MONEY_SCALE
) -> list[Money]:
    """Split `total` by `weights` with cumulative rounding to `scale` (SPEC 6.8.6, 6.8.7).

    Part i = q(total × C_i / W, scale) − q(total × C_{i−1} / W, scale); the last part is
    total − q(total × C_{n−1} / W, scale), so Σ parts = total exactly (also when `total` has more
    decimals than `scale`, as an unquantized market value). Raises `ValueError` without weights
    or with a weight <= 0.
    """
    return _cumulative_parts(total, weights, scale)


@in_calc_context
def split_one_to_many(
    fragments: Sequence[_FragmentLike],
    ins: Sequence[tuple[Units, Money]],
    units_out: Units,
) -> list[list[ReceivedLot]]:
    """Lots of each transfer_in of a one_to_many group (SPEC 6.8.6 «1 a N»).

    `fragments` are the FIFO fragments of the transfer_out (in queue order), `ins` the
    (u_i, w_i) of each transfer_in by ordinal and `units_out` = u_out > 0. Returns, for each
    transfer_in, one lot per fragment: units q(u_i × t_j / u_out, 8) with the rest in the last
    fragment, cost c_ij = q(c_j × C_i / W, 4) − q(c_j × C_{i−1} / W, 4) with the rest in the last
    transfer_in, and date d_j. Σ_i c_ij = c_j exactly and Σ_j units_ij = u_i exactly.
    """
    if not fragments or not ins:
        raise ValueError("E_GROUP_EMPTY")
    if units_out <= 0:
        raise ValueError("E_GROUP_UNITS")
    weights = [w for _, w in ins]
    taken = [f.units for f in fragments]
    costs = [_cumulative_parts(f.cost_base, weights, MONEY_SCALE) for f in fragments]
    out: list[list[ReceivedLot]] = []
    for i, (units_in, _) in enumerate(ins):
        units = _units_by_fragments(units_in, taken, units_out)
        out.append([(units[j], costs[j][i], f.acquired_on) for j, f in enumerate(fragments)])
    return out


@in_calc_context
def merge_many_to_one(
    outs: Sequence[tuple[Units, Money, Sequence[_FragmentLike]]],
    units_in: Units,
) -> list[ReceivedLot]:
    """Lots of the transfer_in of a many_to_one group (SPEC 6.8.6 «N a 1»).

    `outs` are the (u_o, w_o, F_o) of each transfer_out by ordinal (u_o > 0, its FIFO fragments
    in queue order). Units of the transfer_in are split between the outs by weight
    (u'_o = q(u × C_o / W, 8) − q(u × C_{o−1} / W, 8), the rest in the last), then inside each
    out by its fragments (SPEC 5.4 rule). Each lot keeps the cost and date of its fragment. The
    result is ordered by acquisition date, stable by ordinal and fragment order.
    """
    if not outs:
        raise ValueError("E_GROUP_EMPTY")
    shares = _cumulative_parts(units_in, [w for _, w, _ in outs], UNITS_SCALE)
    lots: list[tuple[date, int, int, ReceivedLot]] = []
    for o, ((units_out, _, frags), share) in enumerate(zip(outs, shares, strict=True)):
        if not frags:
            raise ValueError("E_GROUP_EMPTY")
        if units_out <= 0:
            raise ValueError("E_GROUP_UNITS")
        units = _units_by_fragments(share, [f.units for f in frags], units_out)
        for j, f in enumerate(frags):
            lots.append((f.acquired_on, o, j, (units[j], f.cost_base, f.acquired_on)))
    lots.sort(key=lambda x: (x[0], x[1], x[2]))
    return [lot for _, _, _, lot in lots]


def insertion_index(queue: Sequence[_Dated], acquired_on: date) -> int:
    """Index where a lot acquired on `acquired_on` goes (SPEC 6.8.6): behind every lot with a
    date <= its own and in front of the first later one. Scans from the tail, so appending to a
    queue whose lots are all older costs O(1)."""
    i = len(queue)
    while i > 0 and queue[i - 1].acquired_on > acquired_on:
        i -= 1
    return i


def insert_by_date[L: _Dated](queue: list[L], new: Sequence[L]) -> None:
    """Insert `new` into the FIFO `queue` by acquisition date, stable (SPEC 6.8.6).

    Each new lot goes behind the live lots with a date <= its own (including the new ones
    inserted before it) and in front of the first with a later date, so equal dates keep the
    order of `new` (ordinal of the entry, then fragment order).
    """
    for lot in new:
        queue.insert(insertion_index(queue, lot.acquired_on), lot)
