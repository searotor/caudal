"""The bank charge of a buy or sell in the preview of a securities batch (0.1.0.dev12).

The charge line is already stored (a statement of the cash account imported before); accepting
the pair in the preview absorbs that line into the new operation at the commit, as the screen
«Posibles traspasos» does. Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.imports.manual import ManualMovements, MovementInput
from app.imports.matches import MatchError
from app.imports.matching import MatchKey, parse_match_key
from app.imports.types import ImportTarget, PreviewDecisions, SourceRef
from tests.imports.service_support import ADMIN, Env, add_profile, seed
from tests.imports.test_service import OPS_PROFILE

D = Decimal
FILE = (
    b"Trade date;Operation;ISIN;Fund;Units;NAV;Net amount\n"
    b"2024-05-06;BUY;QZ0000000009;Qz Alpha Fund;10;5.00;50.00\n"
    b"2024-05-20;BUY;QZ0000000017;Qz Beta Fund;3;10.00;30.00\n"
)
BUY = SourceRef(1, 2, None)  # the first buy, row 2 of the file


def charge(env: Env, account: int, day: date, amount: str, memo: str) -> int:
    manual = ManualMovements(env.factory, today=lambda: date(2026, 12, 20))
    data = MovementInput(account, MovementType.WITHDRAWAL, day, D(amount), description=memo)
    return manual.create(data, ADMIN)


def preview(env: Env, ids: dict[str, int]):  # type: ignore[no-untyped-def]
    pid = add_profile(env, OPS_PROFILE)
    return env.importer.preview(FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)


def movements(env: Env) -> list[tuple[int, str, Decimal, int | None]]:
    with env.factory() as s:
        rows = s.execute(
            select(m.Movement.account_id, m.Movement.type, m.Movement.amount,
                   m.Movement.cash_account_id).order_by(m.Movement.trade_date)
        ).all()  # fmt: skip
    return [(a, str(t.value), amt, c) for a, t, amt, c in rows]


def test_a_stored_charge_is_proposed_and_absorbed_at_the_commit(env: Env) -> None:
    ids = seed(env)
    line = charge(env, ids["cash"], date(2024, 5, 7), "-50.00", "Invented fund order")
    pv = preview(env, ids)
    key = MatchKey("charge", BUY, line)
    assert [p.key for p in pv.internal_matches] == [key]
    assert pv.internal_matches[0].action == "link"
    assert parse_match_key(key.format()) == key
    rows = env.importer.match_rows(pv.batch_id, ADMIN)
    assert rows.proposals[0].first.type is MovementType.BUY
    assert rows.proposals[0].second.movement_id == line
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_matches=[key]), ADMIN)
    assert not pv.internal_matches and pv.can_commit
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.matches_applied == 1
    # the line is gone and the buy is paid from the cash account
    assert movements(env) == [
        (ids["funds"], "buy", D("-50.00"), ids["cash"]),
        (ids["funds"], "buy", D("-30.00"), None),
    ]
    # undoing the import gives the stored line back
    env.importer.rollback(pv.batch_id, ADMIN)
    assert movements(env) == [(ids["cash"], "withdrawal", D("-50.00"), None)]


def test_two_lines_of_the_same_amount_are_ambiguous(env: Env) -> None:
    ids = seed(env)
    first = charge(env, ids["cash"], date(2024, 5, 6), "-50.00", "Invented fund order")
    second = charge(env, ids["cash"], date(2024, 5, 8), "-50.00", "Invented card payment")
    pv = preview(env, ids)
    assert not pv.internal_matches
    (leg,) = pv.ambiguous_matches
    assert {c.key.second for c in leg.candidates} == {first, second}
    chosen = MatchKey("charge", BUY, first)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_matches=[chosen]), ADMIN)
    assert env.importer.commit(pv.batch_id, ADMIN).matches_applied == 1
    with env.factory() as s:
        assert s.get(m.Movement, first) is None
        assert s.get(m.Movement, second) is not None


def test_a_dismissed_charge_is_remembered(env: Env) -> None:
    ids = seed(env)
    line = charge(env, ids["cash"], date(2024, 5, 6), "-50.00", "Invented fund order")
    pv = preview(env, ids)
    key = MatchKey("charge", BUY, line)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(dismiss_matches=[key]), ADMIN)
    assert not pv.internal_matches
    assert env.importer.commit(pv.batch_id, ADMIN).matches_dismissed == 1
    with env.factory() as s:
        assert s.get(m.Movement, line) is not None


def test_a_line_changed_after_accepting_stops_the_commit(env: Env) -> None:
    ids = seed(env)
    line = charge(env, ids["cash"], date(2024, 5, 6), "-50.00", "Invented fund order")
    pv = preview(env, ids)
    key = MatchKey("charge", BUY, line)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_matches=[key]), ADMIN)
    ManualMovements(env.factory, today=lambda: date(2026, 12, 20)).update(
        line,
        MovementInput(ids["cash"], MovementType.WITHDRAWAL, date(2024, 5, 6), D("-49.00")),
        ADMIN,
    )
    with pytest.raises(MatchError) as err:
        env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert err.value.code == "E_MATCH_STALE"


def test_a_pair_without_a_stored_side_is_refused() -> None:
    from app.imports.types import ImportError_

    with pytest.raises(ImportError_):
        parse_match_key("charge:r1.2:r1.3")
