"""Bulk decisions in "Posibles traspasos" (SPEC 6.6.4 bis): every safe proposal of a window at
once, the marked ones, doubtful ones only with confirmation, and undoing several."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.imports import matches
from app.imports.matches import MatchError, MatchService
from app.imports.matching import MatchKey, MatchProposal
from tests.imports.service_support import ADMIN, VIEWER
from tests.imports.test_match_service import MARCH, keys, page, svc, transfer, world

__all__ = ["svc", "world"]  # fixtures


def applied(svc: MatchService) -> set[MatchKey]:
    return keys(page(svc, "applied"))


def test_every_safe_proposal_at_once(svc: MatchService, world: dict[str, int]) -> None:
    proposed = keys(page(svc))
    done = svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    assert (done.applied, done.skipped) == (3, 0)
    assert page(svc, "applied").total == len(proposed) == 3
    assert page(svc).total == 0
    assert page(svc, "ambiguous").total == 2  # ambiguous legs are never chosen in bulk


def test_only_the_marked_ones(svc: MatchService, world: dict[str, int]) -> None:
    one = transfer(world, "r1", "m1")
    gone = MatchKey("transfer", world["r2"], 999_999)  # not proposed: skipped, nothing fails
    done = svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], keys=[one.format(), gone.format()])
    assert (done.applied, done.skipped) == (1, 1)
    assert applied(svc) == {one}


def test_a_doubtful_one_needs_the_confirmation(
    svc: MatchService, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = MatchService._groups

    def doubtful(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [
            (leg, [MatchProposal(p.key, p.action, p.days, doubtful=True) for p in group])
            for leg, group in real(*args, **kwargs)
        ]

    monkeypatch.setattr(MatchService, "_groups", staticmethod(doubtful))
    key = transfer(world, "r1", "m1").format()
    safe = svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    assert safe.applied == 0  # "every safe one" never takes a doubtful one
    with pytest.raises(MatchError) as err:
        svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], keys=[key])
    assert err.value.code == "E_GROUP_NEEDS_ACK"
    assert svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], keys=[key], ack=True).applied == 1


def test_all_or_nothing(
    svc: MatchService, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}
    real = matches.apply_pair

    def failing(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 2:
            raise MatchError("E_MATCH_STALE")
        return real(*args, **kwargs)

    monkeypatch.setattr(matches, "apply_pair", failing)
    with pytest.raises(MatchError):
        svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    assert applied(svc) == set()  # the first one was rolled back with the rest


def test_undo_several(svc: MatchService, world: dict[str, int], env) -> None:  # type: ignore[no-untyped-def]
    svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    ids = [r.match_id for r in page(svc, "applied").rows]
    assert svc.undo_many([i for i in ids if i is not None], ADMIN) == 3
    assert applied(svc) == set() and page(svc, "dismissed").total == 3
    with env.factory() as s:
        live = s.scalar(
            select(func.count())
            .select_from(m.MovementMatch)
            .where(m.MovementMatch.status == m.MatchStatus.APPLIED)
        )
    assert live == 0


def test_levels_limits_and_truncation(
    svc: MatchService, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(PermissionError):
        svc.apply_many(VIEWER, start=MARCH[0], end=MARCH[1], all_safe=True)
    with pytest.raises(PermissionError):
        svc.undo_many([1], VIEWER)
    monkeypatch.setattr(matches, "BULK_MAX", 2)
    with pytest.raises(Exception) as err:
        svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    assert getattr(err.value, "code", None) == "E_RANGE"
    monkeypatch.setattr(matches, "BULK_MAX", 500)
    monkeypatch.setattr(matches, "SCAN_MAX", 5)
    with pytest.raises(MatchError) as trunc:
        svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    assert trunc.value.code == "E_SCAN_TRUNCATED"


def test_what_an_import_leaves_undecided(svc: MatchService, world: dict[str, int]) -> None:
    window = svc.batch_window(world["batch"], ADMIN)
    assert window is not None and window[0] <= MARCH[0] + timedelta(days=10)
    assert svc.batch_window(999_999, ADMIN) is None
    before = svc.pending(ADMIN, start=window[0], end=window[1])
    assert (before.safe, before.doubtful, before.ambiguous, before.truncated) == (3, 0, 2, False)
    svc.apply_many(ADMIN, start=window[0], end=window[1], all_safe=True)
    after = svc.pending(VIEWER, start=window[0], end=window[1])  # a viewer reads it too
    assert (after.safe, after.ambiguous) == (0, 2)


def test_undo_several_checks_every_id_first(svc: MatchService, world: dict[str, int]) -> None:
    svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], all_safe=True)
    ids = [r.match_id for r in page(svc, "applied").rows if r.match_id is not None]
    with pytest.raises(MatchError) as err:
        svc.undo_many([*ids, 999_999], ADMIN)
    assert err.value.code == "E_MATCH_NOT_FOUND"
    assert page(svc, "applied").total == 3  # nothing was undone


def test_pending_takes_a_bounded_window(svc: MatchService, world: dict[str, int]) -> None:
    with pytest.raises(MatchError) as err:
        svc.pending(ADMIN, start=MARCH[0] - timedelta(days=2000), end=MARCH[1])
    assert err.value.code == "E_SCAN_RANGE"


def test_a_sale_credit_is_counted_once_after_ignoring_its_line(
    svc: MatchService,
    world: dict[str, int],
    env,  # type: ignore[no-untyped-def]
) -> None:
    """A sale settled into C (+13.32 by the operation) and the same +13.32 as a stored statement
    line of C: the proposal ignores the line, so the credit stays once, through the operation."""
    from decimal import Decimal

    from tests.imports.cashflow_support import add_movements

    sale, line = add_movements(
        env,
        [
            {"account": world["S"], "type": "sell", "day": "2025-03-27", "amount": "13.32",
             "instrument_id": world["fund"], "units": Decimal("-1"), "price": Decimal("13.32")},
            {"account": world["C"], "type": "contribution", "day": "2025-03-27",
             "amount": "13.32", "description": "Invented sale credit"},
        ],
    )  # fmt: skip
    proposal = next(r for r in page(svc).rows if r.key == MatchKey("charge", sale, line))
    assert proposal.action == "ignore"
    svc.apply_many(ADMIN, start=MARCH[0], end=MARCH[1], keys=[proposal.key.format()])
    with env.factory() as s:
        assert s.get(m.Movement, line) is None  # the duplicate credit is gone
        assert s.get(m.Movement, sale) is not None  # the operation still brings it to C
