"""Categories of the rows of an import preview (SPEC 5.10, 6 step 6b, 8.2).

For every "ok" row of a ``transactions`` or ``cash`` batch that is categorizable (its account has
``track_cashflow``, it has no instrument and its type is ``contribution``, ``withdrawal``,
``interest``, ``fee`` or ``tax``) the preview proposes a category:

* the user's override of the preview (``PreviewDecisions.category_overrides``), stored as
  ``manual``; an override of ``None`` means «no category and no rules» (also ``manual``);
* else the first active rule that fits (``RuleMatcher``), stored as ``rule`` with the rule id;
* else, or when that rule points at a category with subcategories, nothing.

Nothing here logs a text, a rule value or a category (THREAT_MODEL LCE-I4). ``propose_categories``
runs at every derivation of the preview (``Importer._assemble``) and at commit, so the commit
writes exactly what the preview showed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cashflow.assignable import assignable_category_ids, rule_matcher
from app.core.categorize import CATEGORIZABLE_TYPES, CategorizableRow
from app.core.types import Money
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.assemble import BatchState, Item
from app.imports.types import ImportError_, ParsedCashLine, ParsedMovement, RowCategory

MAX_OVERRIDES: Final = 20_000  # stored overrides per batch


def is_candidate(it: Item) -> bool:
    """An "ok" row of a movement or cash batch that has an account, no instrument and an
    income/expense type. The ``track_cashflow`` flag of the account is checked separately."""
    row = it.parsed
    if it.status != "ok" or it.account_id is None:
        return False
    if not isinstance(row, ParsedMovement | ParsedCashLine):
        return False
    if row.type not in CATEGORIZABLE_TYPES:
        return False
    return (
        it.instrument_id is None
        and not it.new_instrument
        and getattr(row, "instrument", None) is None
    )


def overrides_of(state: BatchState) -> dict[tuple[int, int], int | None]:
    """The stored overrides by (sheet, row); a later answer replaces an earlier one."""
    out: dict[tuple[int, int], int | None] = {}
    for sheet, row, category in state.categories:
        out[(int(sheet), int(row))] = None if category is None else int(category)
    return out


def check_override_count(n: int) -> None:
    if n > MAX_OVERRIDES:
        raise ImportError_("E_TOO_MANY_OVERRIDES")


def merge_overrides(state: BatchState, answers: Mapping[tuple[int, int], int | None]) -> None:
    """Record the overrides of one answer, each replacing an earlier one of the same row.

    Linear in the stored overrides plus the new ones (one dict, one rewrite of the list), and
    bounded: more than ``MAX_OVERRIDES`` in the answer or in the result is ``E_TOO_MANY_OVERRIDES``
    (THREAT_MODEL F4b-M1). Nothing is stored when it is refused.
    """
    check_override_count(len(answers))
    merged = overrides_of(state)
    merged.update(answers)
    check_override_count(len(merged))
    state.categories = [[sheet, row, category] for (sheet, row), category in merged.items()]


def propose_categories(
    repo: SqlLedgerRepository,
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    items: Iterable[Item],
    *,
    strict: bool = False,
) -> None:
    """Set ``Item.category`` of every categorizable row (None on the others).

    ``strict`` (commit) rejects an override whose category was archived or does not exist any
    more (``E_CATEGORY_ARCHIVED``); in a preview such an override is ignored and the rules decide.
    One whose category got subcategories since is ignored in both: the proposals are then not the
    ones the user saw, and the commit says so (``E_PREVIEW_STALE``).
    """
    if batch.kind not in (m.BatchKind.TRANSACTIONS, m.BatchKind.CASH):
        return
    candidates = [it for it in items if is_candidate(it)]
    if not candidates:
        return
    account_ids = {int(it.account_id) for it in candidates if it.account_id is not None}
    tracked = set(
        session.scalars(
            select(m.Account.id).where(
                m.Account.id.in_(account_ids), m.Account.track_cashflow.is_(True)
            )
        )
    )
    overrides = overrides_of(state)
    wanted = {c for c in overrides.values() if c is not None}
    usable: set[int] = set()
    if wanted:
        usable = set(
            session.scalars(
                select(m.Category.id).where(
                    m.Category.id.in_(wanted), m.Category.archived_at.is_(None)
                )
            )
        )
        if strict and usable != wanted:
            raise ImportError_("E_CATEGORY_ARCHIVED")
        usable &= assignable_category_ids(session)
    matcher = rule_matcher(repo, session)
    for it in candidates:
        if it.account_id not in tracked:
            continue
        key = it.key
        if key in overrides and (overrides[key] is None or overrides[key] in usable):
            it.category = RowCategory(overrides[key], "manual", None)
            continue
        row = it.parsed
        if not isinstance(row, ParsedMovement | ParsedCashLine):  # pragma: no cover - candidates
            continue
        hit = matcher.match(
            CategorizableRow(int(it.account_id), row.amount, row.description, row.counterparty)
        )
        it.category = (
            RowCategory(None)
            if hit is None or hit.needs_child
            else RowCategory(hit.category_id, "rule", hit.id)
        )


def row_amount(it: Item) -> Money:
    """Amount of a row as the file gives it, in the row's own currency (``Item.currency``)."""
    row = it.parsed
    return row.amount if isinstance(row, ParsedMovement | ParsedCashLine) else Decimal(0)


def summarize(
    items: Iterable[Item],
) -> tuple[Mapping[tuple[int | None, str], Money], int, int]:
    """(Σ amount by (proposed category, currency), categorizable rows, rows without category).

    Amounts of different currencies are never added together: each currency has its own total.
    """
    totals: dict[tuple[int | None, str], Money] = {}
    n = missing = 0
    for it in items:
        if it.category is None or it.status != "ok":
            continue
        n += 1
        cid = it.category.category_id
        if cid is None:
            missing += 1
        key = (cid, it.currency or "")
        totals[key] = totals.get(key, Decimal(0)) + row_amount(it)
    return totals, n, missing


def category_fingerprint(items: Iterable[Item]) -> str:
    """Digest of what the preview proposes (row, category, source, rule), no texts or amounts.

    It is stored at every preview or answer and compared at commit: if the rules or categories
    changed meanwhile so that the proposals differ, the commit is refused (``E_PREVIEW_STALE``)
    and the user looks at the preview again, as with ``E_BULK_STALE``.
    """
    digest = hashlib.sha256()
    for it in items:
        if it.category is None or it.status != "ok":
            continue
        c = it.category
        digest.update(repr((it.key, c.category_id, c.source, c.rule_id)).encode())
    return digest.hexdigest()
