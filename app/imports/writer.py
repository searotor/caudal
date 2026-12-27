"""The writes of a commit (SPEC 6 step 8): what an assembled, ready batch leaves in the database.

``_Writer`` runs inside the transaction of ``Importer.commit``, which owns the checks before it,
the audit row and the cache. Nothing here logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Final, cast

from sqlalchemy import NotNullable, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.types import Actor
from app.db import models as m
from app.db.models import (
    BatchKind,
    MovementOrigin,
    PriceSourceKind,
)
from app.imports.assemble import (
    Assembly,
    BatchState,
    Item,
    PairSide,
)
from app.imports.batch import chronological
from app.imports.group_preview import GroupPlan
from app.imports.group_store import record_group, record_group_dismissal
from app.imports.match_preview import MatchPlan, file_info
from app.imports.matches import FileRowInfo, MatchService
from app.imports.opening_move import detach_openings
from app.imports.reconciliation import store_cash_snapshots
from app.imports.resolve import (
    ALIAS_MAX,
    InstrumentDecision,
    alias_texts,
    identity_text,
)
from app.imports.textnorm import normalize_text
from app.imports.types import (
    ImportError_,
    InstrumentKey,
    ParsedCashLine,
    ParsedMovement,
    ParsedPosition,
    ParsedPrice,
    SourceRef,
)
from app.prices.store import WriteOutcome, write_price

_INSERT_CHUNK: Final = 1000


def _accounts_of_instruments(session: Session, instruments: dict[int, date]) -> dict[int, date]:
    """Accounts that hold each instrument, with the first date its prices changed."""
    out: dict[int, date] = {}
    for ins_id, day in instruments.items():
        for account_id in session.scalars(
            select(m.Movement.account_id).where(m.Movement.instrument_id == ins_id).distinct()
        ):
            if account_id not in out or day < out[account_id]:
                out[account_id] = day
    return out


@dataclass(slots=True)
class _Result:
    batch_id: int
    movements: int = 0
    positions: int = 0
    prices: int = 0
    created_instruments: int = 0
    paired_transfers: int = 0
    cash_snapshots: int = 0
    matches_applied: int = 0
    matches_dismissed: int = 0
    groups_applied: int = 0
    groups_dismissed: int = 0
    earliest_date: date | None = None
    moved_openings: list[dict[str, Any]] = field(default_factory=list)  # to restore on rollback


class _Writer:
    """Writes an assembled, ready batch inside the commit transaction."""

    def __init__(
        self,
        session: Session,
        batch: m.ImportBatch,
        state: BatchState,
        asm: Assembly,
        matches: MatchService,
        actor: Actor,
        edited_rows: frozenset[tuple[int, int]] = frozenset(),
    ) -> None:
        self.edited_rows = edited_rows
        self.s = session
        self.batch = batch
        self.state = state
        self.asm = asm
        self.matches = matches
        self.actor = actor
        self._touched: dict[int, date] = {}
        self.result = _Result(batch.id)
        self._new_ids: dict[str, int] = {}
        self._accounts: set[int] = set()
        self._price_days: dict[int, date] = {}

    def write(self) -> _Result:
        self._instruments()
        self._aliases()
        self.result.moved_openings = detach_openings(self.s, self.asm.opening_moves)
        ids = self._movements()
        self._pairs(ids)
        self._internal_matches(ids)
        self._groups(ids)
        self._positions()
        self._cash_snapshots()
        self._prices()
        return self.result

    def cache_accounts(self) -> set[int]:
        out = set(self._accounts)
        out |= set(self._touched)  # stored movements changed by the matches of 6.6
        for day in self._touched.values():
            self._note_date(day)
        if self._price_days:
            first = min(self._price_days.values())
            held = _accounts_of_instruments(self.s, self._price_days)
            out |= set(held)
            self._note_date(first)
        return out

    def _note_date(self, day: date) -> None:
        current = self.result.earliest_date
        if current is None or day < current:
            self.result.earliest_date = day

    # ------------------------------------------------------------------ instruments, aliases

    def _used_new(self) -> dict[str, InstrumentDecision]:
        wanted: dict[str, InstrumentDecision] = {}
        for it in self.asm.items:
            if it.status != "ok" or not it.new_instrument:
                continue
            row = it.parsed
            key = getattr(row, "instrument", None)
            if isinstance(key, InstrumentKey):
                ident = identity_text(key)
                decision = self.state.instruments.get(ident)
                if decision is not None and decision.new is not None:
                    wanted[ident] = decision
        return wanted

    def _instruments(self) -> None:
        for ident, decision in self._used_new().items():
            new = decision.new
            if new is None:  # pragma: no cover - filtered by _used_new
                continue
            obj = m.Instrument(
                isin=new.isin,
                ticker=new.ticker,
                other_code=new.other_code,
                name=new.name,
                kind=new.kind,
                asset_class=new.asset_class,
                currency=new.currency,
            )
            self.s.add(obj)
            try:
                self.s.flush()
            except IntegrityError:
                raise ImportError_("E_INSTRUMENT_EXISTS") from None
            self._new_ids[ident] = obj.id
            self.result.created_instruments += 1

    def _aliases(self) -> None:
        """Remember the answers as ``account_alias`` / ``instrument_alias`` of the profile."""
        pid = self.batch.profile_id
        have_acc = set(
            self.s.scalars(select(m.AccountAlias.alias).where(m.AccountAlias.profile_id == pid))
        )
        for ref, account_id in self.state.accounts.items():
            alias = normalize_text(ref)[:ALIAS_MAX]
            if alias and alias not in have_acc and self._used_ref(ref):
                self.s.add(m.AccountAlias(account_id=account_id, alias=alias, profile_id=pid))
                have_acc.add(alias)
        have_ins = set(
            self.s.scalars(
                select(m.InstrumentAlias.alias).where(m.InstrumentAlias.profile_id == pid)
            )
        )
        for ident, decision in self.state.instruments.items():
            if decision.discard:
                continue
            target = decision.instrument_id if decision.new is None else self._new_ids.get(ident)
            if target is None:
                continue
            texts = alias_texts(decision.key)
            if texts and texts[0] not in have_ins:
                self.s.add(m.InstrumentAlias(instrument_id=target, alias=texts[0], profile_id=pid))
                have_ins.add(texts[0])
        self.s.flush()

    def _used_ref(self, ref: str) -> bool:
        return any(
            getattr(it.parsed, "account_ref", None) == ref
            for it in self.asm.items
            if it.status in ("ok", "duplicate")
        )

    # ------------------------------------------------------------------ movements

    def _instrument_id(self, it: Item) -> int | None:
        if it.instrument_id is not None:
            return it.instrument_id
        key = getattr(it.parsed, "instrument", None)
        if it.new_instrument and isinstance(key, InstrumentKey):
            return self._new_ids.get(identity_text(key))
        return None

    def _movements(self) -> dict[tuple[int, int], int]:
        rows = [
            it
            for it in self.asm.items
            if it.status == "ok" and self.batch.kind.value in ("transactions", "cash")
        ]
        order = str(self.state.opts.get("order", "unknown"))
        # Inserted in the order of the file, so the ids of a batch give its row order back
        # (SPEC 6.8.4); ``seq`` is the chronological order.
        sequence = {
            it.key: seq for seq, it in enumerate(chronological(rows, order, lambda it: it.sheet))
        }
        ids: dict[tuple[int, int], int] = {}
        by_slot: dict[tuple[int, str], tuple[int, int]] = {}
        values: list[dict[str, Any]] = []
        for it in rows:
            row = it.parsed
            if row is None or isinstance(row, ParsedPosition | ParsedPrice):  # pragma: no cover
                continue
            values.append(
                {
                    "account_id": it.account_id,
                    "instrument_id": self._instrument_id(it),
                    "type": it.converted_type or row.type,  # an accepted transfer leg (6.6.3)
                    "trade_date": row.trade_date,
                    "value_date": row.value_date,
                    "seq": sequence[it.key],
                    "units": row.units if isinstance(row, ParsedMovement) else None,
                    "price": row.price if isinstance(row, ParsedMovement) else None,
                    "amount": row.amount,
                    "currency": it.currency,
                    "amount_base": row.amount_base if isinstance(row, ParsedMovement) else None,
                    "transfer_value": (
                        row.transfer_value if isinstance(row, ParsedMovement) else None
                    ),
                    "cash_account_id": None,
                    "fee": row.fee if isinstance(row, ParsedMovement) else None,
                    "tax": row.tax if isinstance(row, ParsedMovement) else None,
                    "cost_override": None,
                    "description": row.description,
                    "counterparty": row.counterparty,
                    "external_id": row.external_id,
                    "dedupe_key": it.final_key,
                    "transfer_peer_id": None,
                    "import_batch_id": self.batch.id,
                    "origin": MovementOrigin.PROFILE,
                    "split_from": row.split_from if isinstance(row, ParsedMovement) else None,
                    "split_to": row.split_to if isinstance(row, ParsedMovement) else None,
                    "category_id": None if it.category is None else it.category.category_id,
                    "category_source": (
                        None
                        if it.category is None or it.category.source is None
                        else m.CategorySource(it.category.source)
                    ),
                    "category_rule_id": None if it.category is None else it.category.rule_id,
                    "edited_row": it.key in self.edited_rows,
                }
            )
            by_slot[(int(it.account_id or 0), it.final_key or "")] = it.key
            self._accounts.add(int(it.account_id or 0))
            self._note_date(row.trade_date)
        for start in range(0, len(values), _INSERT_CHUNK):
            chunk = values[start : start + _INSERT_CHUNK]
            returned = self.s.execute(
                insert(m.Movement).returning(
                    m.Movement.id, m.Movement.account_id, NotNullable(m.Movement.dedupe_key)
                ),
                chunk,
            )
            for new_id, account_id, key in returned:
                ids[by_slot[(account_id, key)]] = new_id
        self.result.movements = len(values)
        return ids

    def _pairs(self, ids: dict[tuple[int, int], int]) -> None:
        def resolve(side: PairSide) -> int | None:
            if isinstance(side, int):
                return side
            return ids.get((side.sheet, side.row))

        for a, b in self.asm.accepted:
            first, second = resolve(a), resolve(b)
            if first is None or second is None:
                continue
            free = self.s.scalars(
                select(m.Movement.id).where(
                    m.Movement.id.in_([first, second]), m.Movement.transfer_peer_id.is_(None)
                )
            ).all()
            if len(free) != 2:
                continue
            self.s.execute(
                update(m.Movement).where(m.Movement.id == first).values(transfer_peer_id=second)
            )
            self.s.execute(
                update(m.Movement).where(m.Movement.id == second).values(transfer_peer_id=first)
            )
            self.result.paired_transfers += 1

    # ------------------------------------------------------------------ securities groups

    def _groups(self, ids: dict[tuple[int, int], int]) -> None:
        """The accepted and dismissed securities pairs and groups (SPEC 6.8.8 steps 2 to 4)."""
        plan: GroupPlan | None = self.asm.groups
        if plan is None or not (plan.accepted or plan.dismissed):
            return

        def movement_of(ref: object) -> int:
            if isinstance(ref, SourceRef):
                return ids[(ref.sheet, ref.row)]
            return int(cast("int", ref))

        def exists(ref: object) -> bool:
            return not isinstance(ref, SourceRef) or (ref.sheet, ref.row) in ids

        for accepted in plan.accepted:
            group = accepted.group
            refs = (group.key.single, *group.key.many)
            for ref in refs:
                if not isinstance(ref, SourceRef):  # a stored leg: its account is recomputed
                    leg = plan.legs[ref]
                    self._touch(leg.account_id, leg.trade_date)
            if len(group.key.many) == 1:  # a pair is written as today
                first, second = movement_of(refs[0]), movement_of(refs[1])
                for mine, other in ((first, second), (second, first)):
                    self.s.execute(
                        update(m.Movement)
                        .where(m.Movement.id == mine)
                        .values(transfer_peer_id=other)
                    )
                self.result.paired_transfers += 1
                continue
            record_group(
                self.s,
                group,
                movement_of=movement_of,
                sources=dict(zip(refs, accepted.sources, strict=True)),
                batch_id=self.batch.id,
                origin="import",
                actor=self.actor,
            )
            self.result.groups_applied += 1
        for group in plan.dismissed:
            if all(exists(r) for r in (group.key.single, *group.key.many)) and (
                record_group_dismissal(
                    self.s,
                    group,
                    movement_of=movement_of,
                    batch_id=self.batch.id,
                    origin="import",
                    actor=self.actor,
                )
            ):
                self.result.groups_dismissed += 1

    def _touch(self, account_id: int, day: date) -> None:
        if account_id not in self._touched or day < self._touched[account_id]:
            self._touched[account_id] = day

    # ------------------------------------------------------------------ internal matches

    def _file_rows(self) -> dict[SourceRef, FileRowInfo]:
        """The rows of the file that take part in a pair, as they would be without the match.
        An absorbed line keeps the slot it would have had in the chronological order."""
        order = str(self.state.opts.get("order", "unknown"))
        cash = [
            it
            for it in self.asm.items
            if (it.status == "ok" or it.absorbed) and isinstance(it.parsed, ParsedCashLine)
        ]
        out: dict[SourceRef, FileRowInfo] = {}
        written = 0
        for it in chronological(cash, order, lambda x: x.sheet):
            out[it.ref] = file_info(it, written)
            if not it.absorbed:
                written += 1
        return out

    def _internal_matches(self, ids: dict[tuple[int, int], int]) -> None:
        plan: MatchPlan | None = self.asm.matches
        if plan is None or not (plan.accepted or plan.dismissed):
            return
        written = {SourceRef(sheet, row, None): new for (sheet, row), new in ids.items()}
        rows = self._file_rows()
        for pair in plan.accepted:
            self.matches.apply_in(
                self.s, pair.key, batch_id=self.batch.id, written=written, actor=self.actor,
                file_rows=rows, touched=self._touched, expected_action=pair.action,
            )  # fmt: skip
            self.result.matches_applied += 1
        for key in plan.dismissed:
            if self.matches.dismiss_in(
                self.s, key, batch_id=self.batch.id, written=written, actor=self.actor
            ):
                self.result.matches_dismissed += 1

    # ------------------------------------------------------------------ positions

    def _positions(self) -> None:
        if self.batch.kind is not BatchKind.POSITIONS:
            return
        groups: dict[tuple[int, date], list[Item]] = {}
        for it in self.asm.items:
            row = it.parsed
            if it.status == "ok" and row is not None and hasattr(row, "as_of"):
                groups.setdefault((int(it.account_id or 0), row.as_of), []).append(it)
        complete = bool(self.state.opts.get("complete", False))
        for (account_id, as_of), members in sorted(groups.items()):
            snapshot = m.PositionSnapshot(
                account_id=account_id,
                as_of=as_of,
                complete=complete,
                import_batch_id=self.batch.id,
            )
            self.s.add(snapshot)
            self.s.flush()
            lines = []
            for it in members:
                row = it.parsed
                lines.append(
                    {
                        "snapshot_id": snapshot.id,
                        "instrument_id": self._instrument_id(it)
                        if getattr(row, "instrument", None) is not None
                        else None,
                        "units": getattr(row, "units", None),
                        "price": getattr(row, "price", None),
                        "price_date": getattr(row, "price_date", None),
                        "value": getattr(row, "value", None),
                        "cost": getattr(row, "cost", None),
                        "currency": it.currency,
                    }
                )
            self.s.execute(insert(m.DeclaredPosition), lines)
            self.result.positions += len(lines)

    def _cash_snapshots(self) -> None:
        """The last balance of a cash statement is stored as a snapshot (SPEC 5.7)."""
        if self.batch.kind is not BatchKind.CASH or not self.asm.cash_balances:
            return
        self.result.cash_snapshots = store_cash_snapshots(
            self.s,
            self.batch.id,
            [(b.account_id, b.currency, b.as_of, b.balance) for b in self.asm.cash_balances],
        )

    # ------------------------------------------------------------------ prices

    def _prices(self) -> None:
        keep = str(self.state.opts.get("on_conflict", "replace")) == "keep"
        for plan in sorted(self.asm.prices, key=lambda p: (p.instrument_id, p.on)):
            if plan.outcome == "kept":
                continue
            instrument = self.s.get(m.Instrument, plan.instrument_id)
            if instrument is None:  # pragma: no cover - checked by the assembly
                continue
            written = write_price(
                self.s,
                instrument,
                plan.on,
                plan.price,
                source=PriceSourceKind.IMPORT,
                import_batch_id=self.batch.id,
                fill_only=keep and self.batch.kind is BatchKind.PRICES,
            )
            if written.outcome in (WriteOutcome.NEW, WriteOutcome.REPLACED):
                self.result.prices += 1
                first = self._price_days.get(plan.instrument_id)
                if first is None or plan.on < first:
                    self._price_days[plan.instrument_id] = plan.on
