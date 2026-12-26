"""Securities groups stored: scoped loads, rollback of a batch and undo (SPEC 6.8.13, T10).

Invented funds and amounts.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.calc.transfers import TransferGroup
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.matches import MatchService
from app.imports.transfer_groups import GroupKey
from app.imports.types import ImportError_, PreviewDecisions
from tests.imports.service_support import ADMIN, Env, count
from tests.imports.test_transfer_groups_import import file, line, movements, setup

D = Decimal


def two_batches(env: Env) -> tuple[int, int, int]:
    """Batch 1: the entry into F (with a cost_override). Batch 2: the exit and the entry into G.
    Returns the two batch ids and the id of the stored entry of batch 1."""
    pid, target = setup(env)
    first = env.importer.preview(
        file([line("2025-06-11", "IN", "F", "1000.00")]), pid, target, ADMIN
    )
    env.importer.commit(first.batch_id, ADMIN)
    with env.factory.begin() as s:
        stored = s.scalars(select(m.Movement)).one()
        stored.cost_override = D("900")
        stored_id = stored.id
    second = env.importer.preview(
        file(
            [
                line("2025-06-09", "OUT", "E", "1500.00"),
                line("2025-06-11", "IN", "G", "500.00"),
            ]
        ),
        pid,
        target,
        ADMIN,
    )
    env.importer.resolve(second.batch_id, PreviewDecisions(accept_all_matches=True), ADMIN)
    return first.batch_id, second.batch_id, stored_id


def test_rollback_of_the_batch_that_created_a_group(env: Env) -> None:
    first, second, stored_id = two_batches(env)
    env.importer.commit(second, ADMIN)
    assert count(env, m.MovementMatchLeg) == 3
    with pytest.raises(ImportError_) as exc:  # a leg of the first batch is in another's group
        env.importer.rollback(first, ADMIN)
    assert exc.value.code == "E_BATCH_HAS_MATCHES"
    env.importer.rollback(second, ADMIN)
    assert count(env, m.MovementMatchLeg) == 0 and count(env, m.MovementMatch) == 0
    [left] = movements(env)
    assert left.id == stored_id and left.cost_override == D("900")
    env.importer.rollback(first, ADMIN)
    assert count(env, m.Movement) == 0


def test_rollback_with_a_leg_in_a_group_of_the_screen(env: Env) -> None:
    first, second, stored_id = two_batches(env)
    env.importer.resolve(second, PreviewDecisions(revoke_group=_accepted(env, second)), ADMIN)
    env.importer.commit(second, ADMIN)
    before = {x.id: (x.type, x.cost_override, x.transfer_value) for x in movements(env)}
    out, g_in = sorted(i for i in before if i != stored_id)
    service = MatchService(env.factory, today=lambda: date(2025, 7, 1))
    match_id = service.apply_group(GroupKey("one_to_many", out, (stored_id, g_in)), ADMIN)

    # loads scoped to any account of the group bring the group
    with env.factory() as s:
        accounts = {x.account_id for x in s.scalars(select(m.Movement))}
    ledger = SqlLedgerRepository(env.factory).load(date(2025, 7, 1), frozenset(accounts))
    assert ledger.transfer_groups == (
        TransferGroup(match_id, "one_to_many", out, ((stored_id, D("1000")), (g_in, D("500")))),
    )
    for batch in (first, second):
        with pytest.raises(ImportError_) as exc:
            env.importer.rollback(batch, ADMIN)
        assert exc.value.code == "E_BATCH_HAS_MATCHES"

    service.undo(match_id, ADMIN)
    after = {x.id: (x.type, x.cost_override, x.transfer_value) for x in movements(env)}
    assert after == before and count(env, m.MovementMatchLeg) == 0
    env.importer.rollback(second, ADMIN)  # its dismissal goes with the batch
    env.importer.rollback(first, ADMIN)
    assert count(env, m.Movement) == 0 and count(env, m.MovementMatch) == 0


def test_a_scoped_load_brings_the_other_accounts_of_a_group(env: Env) -> None:
    _first, second, stored_id = two_batches(env)
    env.importer.commit(second, ADMIN)
    with env.factory.begin() as s:
        leg = s.get(m.Movement, stored_id)
        assert leg is not None
        source = s.get(m.Account, leg.account_id)
        assert source is not None
        other = m.Account(
            institution_id=source.institution_id,
            name="Invented second",
            type=source.type,
            currency="EUR",
            cash_tracking=False,
            counts_as_liquidity=False,
        )
        s.add(other)
        s.flush()
        leg.account_id, old, new = other.id, source.id, other.id
    repo = SqlLedgerRepository(env.factory)
    for seeds in ({old}, {new}):
        ledger = repo.load(date(2025, 7, 1), frozenset(seeds))
        assert {old, new} <= set(ledger.accounts) and len(ledger.transfer_groups) == 1


def _accepted(env: Env, batch_id: int) -> list[GroupKey]:
    return [g.key for g in env.importer.get_preview(batch_id, ADMIN).group_accepted]
