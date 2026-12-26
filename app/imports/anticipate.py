"""Anticipated reconciliation of a preview (SPEC 5.7, 8.2 ``ImportPreview.reconciliation``).

* ``positions``: each declared snapshot of the batch against the ledger as it is now.
* ``cash`` with a balance column: the last balance of the file against the computed cash once the
  previewed (``ok``) movements are applied to the ledger. The movements are only added in memory.

Reads only; nothing is stored and nothing is logged.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date

from sqlalchemy.orm import Session

from app.core.calc import Calculator
from app.core.calc.model import DeclaredLine, DeclaredSnapshot, MovementRow
from app.core.types import MOVEMENT_DAY_ORDER, MovementType
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.assemble import Assembly, BatchState, Item
from app.imports.reconciliation import run_reconcile
from app.imports.types import (
    CashBalanceCheck,
    ParsedCashLine,
    ParsedPosition,
    PreviewReconciliation,
    SourceRef,
)
from app.prices.settings import reconciliation_tolerances

_SYNTHETIC_SEQ = 10**9  # after every stored movement of the same day and type


def anticipate(
    repo: SqlLedgerRepository,
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
) -> PreviewReconciliation | None:
    if batch.kind is m.BatchKind.POSITIONS:
        return _positions(repo, session, state, asm)
    if batch.kind is m.BatchKind.CASH and asm.cash_balances:
        return _cash(repo, session, asm)
    return None


def _positions(
    repo: SqlLedgerRepository, session: Session, state: BatchState, asm: Assembly
) -> PreviewReconciliation | None:
    groups: dict[tuple[int, date], list[DeclaredLine]] = defaultdict(list)
    unresolved = 0
    for it in asm.items:
        if it.status not in ("ok", "duplicate") or not isinstance(it.parsed, ParsedPosition):
            continue
        row = it.parsed
        if it.account_id is None:
            continue
        if row.instrument is not None and it.instrument_id is None:
            unresolved += 1  # an instrument the batch still has to create
            continue
        groups[(it.account_id, row.as_of)].append(_line(it, row))
    if not groups:
        return (
            PreviewReconciliation("positions", unresolved_lines=unresolved) if unresolved else None
        )
    complete = bool(state.opts.get("complete", False))
    snapshots = [
        DeclaredSnapshot(0, account_id, as_of, complete, lines)
        for (account_id, as_of), lines in sorted(groups.items())
    ]
    extra = frozenset(
        x.instrument_id for snap in snapshots for x in snap.lines if x.instrument_id is not None
    )
    ledger = repo.load(
        max(s.as_of for s in snapshots),
        frozenset(s.account_id for s in snapshots),
        session=session,
        extra_instruments=extra,
        dates="movement",
    )
    tol = reconciliation_tolerances(session)
    reports = [run_reconcile(ledger, snap, tol) for snap in snapshots]
    return PreviewReconciliation("positions", reports=reports, unresolved_lines=unresolved)


def _line(it: Item, row: ParsedPosition) -> DeclaredLine:
    return DeclaredLine(
        instrument_id=it.instrument_id,
        units=row.units,
        price=row.price,
        price_date=row.price_date,
        value=row.value,
        currency=it.currency,
        cost=row.cost,
    )


def _cash(repo: SqlLedgerRepository, session: Session, asm: Assembly) -> PreviewReconciliation:
    balances = sorted(asm.cash_balances, key=lambda b: (b.account_id, b.currency))
    ledger = repo.load(
        max(b.as_of for b in balances),
        frozenset(b.account_id for b in balances),
        session=session,
        dates="movement",
    )
    added: list[MovementRow] = []
    synthetic: dict[SourceRef, int] = {}  # row of the file -> id of its in-memory movement
    for number, it in enumerate(asm.items):
        row = it.parsed
        if it.status != "ok" or not isinstance(row, ParsedCashLine) or it.account_id is None:
            continue
        synthetic[it.ref] = -(number + 1)
        added.append(
            MovementRow(
                id=-(number + 1),
                account_id=it.account_id,
                instrument_id=None,
                type=it.converted_type or row.type,
                trade_date=row.trade_date,
                seq=_SYNTHETIC_SEQ + number,
                units=None,
                price=None,
                amount=row.amount,
                currency=it.currency,
                amount_base=None,
                fee=None,
                tax=None,
                cost_override=None,
                cash_account_id=None,
                transfer_peer_id=None,
            )
        )
    moving = {move.movement_id for move in asm.opening_moves}  # replaced by the new opening
    stored = _with_matches(
        session, [r for r in ledger.movements if r.id not in moving], asm, synthetic, added
    )
    movements = sorted(
        [*stored, *added],
        key=lambda r: (r.trade_date, MOVEMENT_DAY_ORDER[r.type], r.seq, r.id),
    )
    calc = Calculator(replace(ledger, movements=movements))
    tol = reconciliation_tolerances(session)
    checks = []
    for b in balances:
        computed = calc.cash_balance(b.account_id, b.currency, b.as_of)
        checks.append(
            CashBalanceCheck(
                b.account_id,
                b.currency,
                b.as_of,
                b.balance,
                computed,
                abs(b.balance - computed) <= tol.cash,
            )
        )
    return PreviewReconciliation("cash", balances=checks)


def _with_matches(
    session: Session,
    stored: list[MovementRow],
    asm: Assembly,
    synthetic: dict[SourceRef, int],
    added: list[MovementRow],
) -> list[MovementRow]:
    """The ledger as it will be once the accepted internal matches (SPEC 6.6.3) are applied.

    A charge ``link`` loads the operation on the cash of the line's account (the line itself is
    not written: it is not in ``added``); a transfer turns a stored leg into ``transfer_in`` /
    ``transfer_out`` paired with its counterpart.
    """
    plan = asm.matches
    if plan is None or not plan.accepted:
        return stored
    by_id = {r.id: r for r in stored}
    extra = -(10**6)  # ids of the in-memory cash effects of operations out of scope
    for pair in plan.accepted:
        key = pair.key
        if key.kind == "charge":
            op = by_id.get(key.first) if isinstance(key.first, int) else None
            line = plan.considered.get(key.second) if isinstance(key.second, SourceRef) else None
            row = None if line is None else line.parsed
            if (
                isinstance(row, ParsedCashLine)
                and line is not None
                and op is not None
                and op.currency != line.currency
            ):
                # another currency: the operation is restated as what the line paid
                op = replace(op, amount=row.amount, currency=line.currency, amount_base=None)
                by_id[op.id] = op
            if pair.action == "link" and line is not None and isinstance(key.first, int):
                if op is not None:
                    by_id[op.id] = replace(op, cash_account_id=line.account_id)
                else:  # the operation's account is out of the loaded scope: its cash effect only
                    stored_op = session.get(m.Movement, key.first)
                    if stored_op is not None:
                        extra -= 1
                        by_id[extra] = _cash_effect(stored_op, line.account_id, extra)
            continue
        first = synthetic.get(key.first) if isinstance(key.first, SourceRef) else key.first
        second = synthetic.get(key.second) if isinstance(key.second, SourceRef) else key.second
        if first is None or second is None:
            continue
        for ref, new_type, peer in (
            (key.first, MovementType.TRANSFER_OUT, second),
            (key.second, MovementType.TRANSFER_IN, first),
        ):
            if isinstance(ref, int) and ref in by_id:
                by_id[ref] = replace(by_id[ref], type=new_type, transfer_peer_id=peer)
    mates: dict[int, int] = {}  # id of a file leg -> id of its stored mate
    for pair in plan.accepted:
        if pair.key.kind != "transfer":
            continue
        a_id = synthetic.get(pair.key.first) if isinstance(pair.key.first, SourceRef) else None
        b_id = synthetic.get(pair.key.second) if isinstance(pair.key.second, SourceRef) else None
        if a_id is not None and isinstance(pair.key.second, int):
            mates[a_id] = pair.key.second
        if b_id is not None and isinstance(pair.key.first, int):
            mates[b_id] = pair.key.first
    for i, row in enumerate(added):  # the file's legs of a transfer point at their stored mate
        if row.id in mates:
            added[i] = replace(row, transfer_peer_id=mates[row.id])
    return list(by_id.values())


def _cash_effect(op: m.Movement, account_id: int, row_id: int) -> MovementRow:
    """The cash effect of an operation on the account that will pay it, as a plain cash row."""
    kind = MovementType.CONTRIBUTION if op.amount > 0 else MovementType.WITHDRAWAL
    return MovementRow(
        id=row_id,
        account_id=account_id,
        instrument_id=None,
        type=kind,
        trade_date=op.trade_date,
        seq=_SYNTHETIC_SEQ,
        units=None,
        price=None,
        amount=op.amount,
        currency=op.currency,
        amount_base=None,
        fee=None,
        tax=None,
        cost_override=None,
        cash_account_id=None,
        transfer_peer_id=None,
    )
