"""Matching: specificity of a profile ``match`` and detection of internal transfers and charges.

1. Specificity of ``match`` (IMPORT_PROFILES 17 bis, THREAT_MODEL COM-S1). The evaluation of
   ``match`` against a file lives in ``app.imports.match`` (used by the import service). The
   catalog rule ``match_is_specific``: three distinct non generic headers; or two distinct headers
   with one non generic; or four distinct headers at a fixed header row; or one non generic anchor
   cell (1.0.0rc6: statements often carry the institution only as a logo). The list of generic
   headers is fixed in code.
2. Detection of internal transfers and investment charges (SPEC 6.6, phase 7): the pure core
   ``find_matches`` that the import preview and the "Posibles traspasos" screen share. It only
   proposes; it has no database, no float and no I/O, and it is deterministic (the result does not
   depend on the order of the input).
"""

from __future__ import annotations

import re
from bisect import bisect_left
from collections.abc import Iterator, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from app.core.types import Money
from app.imports.profile import ImportProfile, MatchCell
from app.imports.rules import transfer_days
from app.imports.textnorm import normalize_text
from app.imports.types import ImportError_, SourceRef

MIN_SPECIFIC_HEADERS: Final = 3
MIN_ANCHOR_CHARS: Final = 4
MIN_HEADERS_FIXED_ROW: Final = 4

# Headers that appear in almost any statement (es/en), already normalised (casefold, no accent
# folding because accents count). A header in this list never counts towards specificity.
GENERIC_HEADERS: Final[frozenset[str]] = frozenset(
    normalize_text(h)
    for h in (
        "fecha", "date", "importe", "amount", "concepto", "concept", "descripcion",
        "descripción", "description", "saldo", "balance", "tipo", "type", "divisa", "currency",
        "moneda", "cantidad", "quantity", "units", "unidades", "participaciones", "precio",
        "price", "valor", "value", "referencia", "reference", "detalle", "detail", "details",
        "total", "nombre", "name", "debe", "haber", "debit", "credit", "cargo", "abono",
        "isin", "ticker", "codigo", "código", "code", "operacion", "operación", "operation",
        "id", "numero", "número", "number", "cuenta", "account", "estado", "status",
        "producto", "product", "titulos", "títulos", "fecha valor", "value date",
        "fecha operacion", "fecha operación", "trade date", "transaction date",
        "settlement date", "fecha de operacion", "fecha de operación", "movimiento",
        "movement", "ingreso", "gasto", "income", "expense", "nota", "note", "notes",
        "observaciones", "remarks", "comments", "comentarios", "contrato", "contract",
        "importe total", "total amount", "net amount", "importe neto", "comision",
        "comisión", "fee", "fees", "impuestos", "tax", "taxes", "ccy", "cur",
        # common variants of the above (security review of 1.0.0rc6)
        "fecha contable", "fecha de valor", "f. valor", "f. operacion", "f. operación",
        "fecha de la operacion", "fecha de la operación", "fecha liquidacion",
        "fecha liquidación", "fecha de liquidacion", "fecha de liquidación",
        "posted date", "posting date", "booking date", "importe (eur)", "importe eur",
        "importe (€)", "amount (eur)", "amount eur", "saldo disponible", "saldo (eur)",
        "balance (eur)", "available balance", "concepto ampliado", "categoria", "categoría",
        "category", "subcategoria", "subcategoría", "subcategory",
    )
)  # fmt: skip


def specific_headers(headers: Sequence[str]) -> int:
    """Number of distinct non generic headers (after normalisation)."""
    names = {normalize_text(h) for h in headers}
    return sum(1 for n in names if n and n not in GENERIC_HEADERS)


def _anchor_ok(cell: MatchCell) -> bool:
    text = normalize_text(cell.equals if cell.equals is not None else cell.starts_with or "")
    return len(text) >= MIN_ANCHOR_CHARS and text not in GENERIC_HEADERS


def match_is_specific(profile: ImportProfile) -> bool:
    """COM-S1: >= 3 non generic headers, one non generic anchor cell, >= 2 headers with one non
    generic, or >= 4 distinct headers at a fixed row (the file type always has to match too)."""
    spec = profile.match
    if spec is None:
        return False
    if specific_headers(spec.headers) >= MIN_SPECIFIC_HEADERS:
        return True
    if any(_anchor_ok(c) for c in spec.cells):
        return True
    distinct = len({normalize_text(h) for h in spec.headers} - {""})
    if distinct >= 2 and specific_headers(spec.headers) >= 1:
        return True
    header = profile.table.header
    fixed = not isinstance(header, str) and header.row is not None
    return fixed and distinct >= MIN_HEADERS_FIXED_ROW


# --------------------------------------------------------------------------- transfers and charges
# SPEC 6.6: detection of internal transfers and investment charges. Pure and deterministic.

MATCH_MAX_DAYS: Final = 5  # date window (IMPORT_PROFILES 15 ``max_days`` default)
MATCH_DATE_SLACK: Final = 7  # extra search window so a value date apart from its trade date counts
MATCH_LOOKUP_MAX: Final = 5_000  # stored movements one preview query may read
SCAN_MAX: Final = 20_000  # stored movements the screen reads
SCAN_MAX_SPAN_DAYS: Final = 731  # widest window of the screen
AMBIGUOUS_SHOWN: Final = 5  # candidates shown per ambiguous leg
MATCH_PAIR_BUDGET: Final = 200_000  # pairs ``find_matches`` may evaluate before giving up
# A charge in another currency (6.6.1): how far the line may be from the operation converted at
# the rate of its date (the bank's spread and the rate of the moment). Never proposed by itself.
MATCH_FX_TOLERANCE: Final = Decimal("0.02")

MatchKind = Literal["transfer", "charge"]
ChargeAction = Literal["ignore", "link"]
MatchSideRef = SourceRef | int  # a row of the preview or the id of a stored movement

_SIDE_RE: Final = r"(?:m[0-9]{1,15}|r[0-9]{1,6}\.[0-9]{1,9})"
_KEY_RE: Final = re.compile(rf"(transfer|charge):({_SIDE_RE}):({_SIDE_RE})")


def format_side(side: MatchSideRef) -> str:
    """``m<id>`` for a stored movement, ``r<sheet>.<row>`` for a row of the preview."""
    return f"m{side}" if isinstance(side, int) else f"r{side.sheet}.{side.row}"


def parse_side(text: str) -> MatchSideRef:
    if re.fullmatch(_SIDE_RE, text) is None:
        raise ImportError_("E_RANGE", "key")
    if text[0] == "m":
        return int(text[1:])
    sheet, row = text[1:].split(".")
    return SourceRef(int(sheet), int(row), None)


@dataclass(frozen=True, slots=True)
class MatchKey:
    """Identifies a pair inside a batch or on the screen. ``first``: the outgoing leg of a
    ``transfer`` and the operation of a ``charge``; ``second``: the incoming leg or the line."""

    kind: MatchKind
    first: MatchSideRef
    second: MatchSideRef

    def format(self) -> str:
        return f"{self.kind}:{format_side(self.first)}:{format_side(self.second)}"


def parse_match_key(text: str) -> MatchKey:
    """``"<kind>:<side>:<side>"`` with a fixed form; anything else is ``E_RANGE`` (400)."""
    found = _KEY_RE.fullmatch(text) if isinstance(text, str) and len(text) <= 80 else None
    if found is None:
        raise ImportError_("E_RANGE", "key")
    kind: MatchKind = "transfer" if found.group(1) == "transfer" else "charge"
    first, second = parse_side(found.group(2)), parse_side(found.group(3))
    if first == second or (
        kind == "charge" and not isinstance(first, int) and not isinstance(second, int)
    ):
        raise ImportError_("E_RANGE", "key")  # a charge has a stored side
    return MatchKey(kind, first, second)


@dataclass(frozen=True, slots=True)
class CashLeg:
    """An eligible cash leg (6.6.1), already filtered. ``amount`` is not zero."""

    ref: MatchSideRef
    account_id: int
    trade_date: date
    amount: Money
    currency: str
    value_date: date | None = None  # also compared in a transfer (0.1.0.dev10)


@dataclass(frozen=True, slots=True)
class InvestmentOp:
    """An eligible operation (6.6.1), already filtered."""

    movement_id: MatchSideRef  # a row of a securities preview too (0.1.0.dev12)
    account_id: int
    trade_date: date
    amount: Money
    currency: str
    pocket_account_id: int | None  # P(o): the account whose cash it uses; None = EXTERIOR
    linkable: bool  # P(o) is EXTERIOR with cash_account_id NULL, no cash and no settlement
    # ``amount`` in the other cash currencies at the rate of the trade date
    converted: tuple[tuple[str, Money], ...] = ()


@dataclass(frozen=True, slots=True)
class MatchProposal:
    key: MatchKey
    action: ChargeAction | None  # only in a charge
    days: int  # |difference in days| between the two sides
    doubtful: bool = False  # different currencies: the administrator has to choose it


@dataclass(frozen=True, slots=True)
class AmbiguousLeg:
    ref: MatchSideRef
    candidates: Sequence[MatchProposal]  # at most AMBIGUOUS_SHOWN, ordered by days and then ref


@dataclass(frozen=True, slots=True)
class MatchResult:
    proposals: Sequence[MatchProposal]  # newest ``first`` date first, then id / row descending
    ambiguous: Sequence[AmbiguousLeg]
    truncated: bool = False  # the pair budget ran out: nothing is proposed (W_MATCH_TRUNCATED)


class _OverBudget(Exception):
    """The number of evaluated pairs reached ``MATCH_PAIR_BUDGET``."""


Element = CashLeg | InvestmentOp


def _ref_of(x: Element) -> MatchSideRef:
    return x.ref if isinstance(x, CashLeg) else x.movement_id


def ref_order(ref: MatchSideRef) -> tuple[int, int, int]:
    """Total order of sides: stored ids first, then rows by sheet and row."""
    return (0, ref, 0) if isinstance(ref, int) else (1, ref.sheet, ref.row)


def _transfer(a: CashLeg, b: CashLeg, max_days: int, early_days: int = 0) -> MatchProposal | None:
    if a.amount < 0 < b.amount:
        out, inn = a, b
    elif b.amount < 0 < a.amount:
        out, inn = b, a
    else:
        return None
    if out.account_id == inn.account_id or out.currency != inn.currency:
        return None
    if inn.amount != -out.amount:
        return None
    # a proposal takes an entry booked before its exit only if a value date puts them in order
    # (without that it would make the book of 6.6.7 ambiguous); a pair by hand may (rules)
    delta = transfer_days(
        out.trade_date, out.value_date, inn.trade_date, inn.value_date, max_days, early_days
    )
    if delta is None:
        return None
    return MatchProposal(MatchKey("transfer", out.ref, inn.ref), None, delta)


def _charge(op: InvestmentOp, leg: CashLeg, max_days: int) -> MatchProposal | None:
    if op.amount == 0 or leg.amount == 0:
        return None
    doubtful = op.currency != leg.currency
    if doubtful:
        expected = dict(op.converted).get(leg.currency)
        if (
            expected is None
            or (expected < 0) != (leg.amount < 0)
            or abs(leg.amount - expected) > abs(expected) * MATCH_FX_TOLERANCE
        ):
            return None
    elif op.amount != leg.amount:
        return None
    delta = abs((leg.trade_date - op.trade_date).days)
    if delta > max_days:
        return None
    action: ChargeAction
    if op.pocket_account_id is not None and op.pocket_account_id == leg.account_id:
        action = "ignore"
    elif op.pocket_account_id is None and op.linkable:
        action = "link"
    else:
        return None  # the operation already says where the money comes from
    return MatchProposal(MatchKey("charge", op.movement_id, leg.ref), action, delta, doubtful)


def relation(
    a: Element, b: Element, *, max_days: int = MATCH_MAX_DAYS, early_days: int = 0
) -> MatchProposal | None:
    """T (two legs) or C (operation and leg) of 6.6.1, symmetric; None if unrelated.

    ``early_days``: how many days before its exit the entry of a transfer may be dated (only a
    pair made by hand, ``MatchService.pair_cash``)."""
    if isinstance(a, CashLeg) and isinstance(b, CashLeg):
        return _transfer(a, b, max_days, early_days)
    if isinstance(a, InvestmentOp) and isinstance(b, CashLeg):
        return _charge(a, b, max_days)
    if isinstance(a, CashLeg) and isinstance(b, InvestmentOp):
        return _charge(b, a, max_days)
    return None


class _Dated[T: (CashLeg, InvestmentOp)]:
    """Elements of one (currency, amount) sorted by date, to find a date window by bisection."""

    __slots__ = ("days", "items")

    def __init__(self, items: list[T]) -> None:
        items.sort(key=lambda x: (x.trade_date, ref_order(_ref_of(x))))
        self.items: list[T] = items
        self.days = [x.trade_date for x in items]

    def outward(self, day: date, max_days: int) -> Iterator[T]:
        """The elements within ``max_days`` of ``day``, nearest date first (the earlier date
        first on a tie; the order inside a date is the canonical one)."""
        right = bisect_left(self.days, day)
        left = right - 1
        n = len(self.items)
        while True:
            gap_left = (day - self.days[left]).days if left >= 0 else None
            gap_right = (self.days[right] - day).days if right < n else None
            if gap_left is not None and (gap_right is None or gap_left <= gap_right):
                if gap_left > max_days:
                    return
                yield self.items[left]
                left -= 1
            elif gap_right is not None:
                if gap_right > max_days:
                    return
                yield self.items[right]
                right += 1
            else:
                return


def _index[T: (CashLeg, InvestmentOp)](items: list[T]) -> dict[tuple[str, Decimal], _Dated[T]]:
    grouped: dict[tuple[str, Decimal], list[T]] = {}
    for x in items:
        grouped.setdefault((x.currency, x.amount), []).append(x)
    return {k: _Dated(v) for k, v in grouped.items()}


def find_matches(
    legs: Sequence[CashLeg],
    ops: Sequence[InvestmentOp],
    *,
    dismissed: AbstractSet[MatchKey] = frozenset(),
    taken: AbstractSet[MatchSideRef] = frozenset(),
    require_file_side: bool = False,
    max_days: int = MATCH_MAX_DAYS,
) -> MatchResult:
    """Proposals and ambiguous legs of 6.6.2 over a universe of legs and operations.

    ``N(x)`` is the set of elements related to ``x`` (T or C), without the dismissed pairs and the
    ``taken`` elements. A pair is proposed iff each side is the only candidate of the other. A
    side with several candidates is ambiguous (at most ``AMBIGUOUS_SHOWN`` shown). With
    ``require_file_side`` (the import preview) a pair needs at least one row of the file (a
    ``SourceRef``), but pairs between two stored movements still make others ambiguous.
    Pure, deterministic and independent of the order of the input; grouping by currency and
    amount keeps it near O(n log n).
    """
    live_legs = [x for x in legs if x.amount != 0 and x.ref not in taken]
    live_ops = [o for o in ops if o.amount != 0 and o.movement_id not in taken]
    by_amount = _index(live_legs)
    ops_by_amount = _index(live_ops)
    keep = AMBIGUOUS_SHOWN + 1  # enough to tell none / one / several and to show the nearest
    budget = [MATCH_PAIR_BUDGET]

    candidates: dict[MatchSideRef, dict[MatchSideRef, MatchProposal]] = {}
    when: dict[MatchSideRef, date] = {}

    def scan(x: Element, group: _Dated[CashLeg] | _Dated[InvestmentOp] | None) -> None:
        """Add the nearest valid candidates of ``x`` found in ``group`` (at most ``keep``)."""
        if group is None:
            return
        found = candidates.setdefault(_ref_of(x), {})
        taken_here = 0
        for y in group.outward(x.trade_date, max_days + MATCH_DATE_SLACK):
            budget[0] -= 1
            if budget[0] < 0:
                raise _OverBudget
            proposal = relation(x, y, max_days=max_days)
            if proposal is None or proposal.key in dismissed:
                continue
            found[_ref_of(y)] = proposal
            taken_here += 1
            if taken_here >= keep:
                return

    try:
        for leg in live_legs:
            when[leg.ref] = leg.trade_date
            scan(leg, by_amount.get((leg.currency, -leg.amount)))
            scan(leg, ops_by_amount.get((leg.currency, leg.amount)))
        for op in live_ops:
            when[op.movement_id] = op.trade_date
            scan(op, by_amount.get((op.currency, op.amount)))
        # other currencies, only between elements without an exact candidate
        exact = {ref for ref, found in candidates.items() if found}
        foreign = [o for o in live_ops if o.converted and o.movement_id not in exact]
        if foreign:
            grouped: dict[str, list[CashLeg]] = {}
            for leg in live_legs:
                if leg.ref not in exact:
                    grouped.setdefault(leg.currency, []).append(leg)
            dated = {currency: _Dated(items) for currency, items in grouped.items()}
        for op in foreign:
            for currency, _amount in op.converted:
                group = dated.get(currency)
                for leg in group.outward(op.trade_date, max_days) if group else ():
                    budget[0] -= 1
                    if budget[0] < 0:
                        raise _OverBudget
                    proposal = relation(op, leg, max_days=max_days)
                    if proposal is None or proposal.key in dismissed:
                        continue
                    candidates.setdefault(op.movement_id, {})[leg.ref] = proposal
                    candidates.setdefault(leg.ref, {})[op.movement_id] = proposal
    except _OverBudget:
        return MatchResult([], [], truncated=True)
    for ref, found in candidates.items():
        if len(found) > keep:  # two sources of one element: keep the nearest
            nearest = sorted(found.values(), key=lambda p: (p.days, *_second_order(p, ref)))
            candidates[ref] = {
                (p.key.second if p.key.first == ref else p.key.first): p for p in nearest[:keep]
            }

    def with_file_side(x: MatchSideRef, y: MatchSideRef) -> bool:
        return not require_file_side or isinstance(x, SourceRef) or isinstance(y, SourceRef)

    # Same day on both sides (6.6.2): among several candidates, a pair at 0 days is proposed when
    # it is the only one at 0 days for each of its two sides, for example two equal buys on
    # consecutive days, each with its charge on the same day. Such a pair is never one of the
    # pairs proposed below (those have a single candidate on both sides).
    def zero_day(ref: MatchSideRef) -> list[MatchSideRef]:
        return [o for o, p in candidates.get(ref, {}).items() if p.days == 0 and not p.doubtful]

    same_day: dict[MatchSideRef, MatchSideRef] = {}
    for ref, found in candidates.items():
        zero = zero_day(ref)
        if len(zero) != 1 or ref_order(ref) >= ref_order(zero[0]):
            continue
        other = zero[0]
        if zero_day(other) != [ref] or (len(found) == 1 and len(candidates[other]) == 1):
            continue
        if with_file_side(ref, other):
            same_day[ref], same_day[other] = other, ref
    if same_day:
        # Only when every element related to them, directly or not, gets its own same-day pair:
        # one out and six equal ins, one of them the same day, stay ambiguous.
        parent: dict[MatchSideRef, MatchSideRef] = {}

        def root(x: MatchSideRef) -> MatchSideRef:
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for ref, found in candidates.items():
            for other in found:
                a, b = root(ref), root(other)
                if a != b:
                    parent[max(a, b, key=ref_order)] = min(a, b, key=ref_order)
        incomplete = {root(x) for x in parent if x not in same_day}
        same_day = {x: y for x, y in same_day.items() if root(x) not in incomplete}

    proposals: list[MatchProposal] = [
        candidates[ref][other]
        for ref, other in same_day.items()
        if ref_order(ref) < ref_order(other)
    ]
    ambiguous: list[tuple[MatchSideRef, list[MatchProposal]]] = []
    for ref, found in candidates.items():
        if ref in same_day:  # its whole group is paired: nothing else relates to it
            continue
        if len(found) == 1:
            ((other, proposal),) = found.items()
            back = candidates.get(other, {})
            if proposal.doubtful:
                # never proposed: listed once, under its line, for the administrator to choose
                if len(back) == 1 and ref == proposal.key.second and with_file_side(ref, other):
                    ambiguous.append((ref, [proposal]))
            elif (
                len(back) == 1
                and ref in back
                and ref_order(ref) < ref_order(other)  # each pair once
                and with_file_side(ref, other)
            ):
                proposals.append(proposal)
        elif len(found) > 1:
            shown = sorted(
                (p for other, p in found.items() if with_file_side(ref, other)),
                key=lambda p: (p.days, *_second_order(p, ref)),
            )[:AMBIGUOUS_SHOWN]
            if shown:
                ambiguous.append((ref, shown))

    def first_date(p: MatchProposal) -> tuple[date, tuple[int, int, int]]:
        return (when[p.key.first], ref_order(p.key.first))

    proposals.sort(key=first_date, reverse=True)
    ambiguous.sort(key=lambda a: (when[a[0]], ref_order(a[0])), reverse=True)
    return MatchResult(proposals, [AmbiguousLeg(ref, shown) for ref, shown in ambiguous])


def _second_order(p: MatchProposal, ref: MatchSideRef) -> tuple[int, int, int]:
    """Order of the candidate (the side of the pair that is not ``ref``)."""
    other = p.key.second if p.key.first == ref else p.key.first
    return ref_order(other)
