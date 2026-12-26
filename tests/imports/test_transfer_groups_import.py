"""Securities transfers 1-to-N through the importer (SPEC 6.8, criteria T2, T7, T8 and T11).

Invented funds, amounts and profile.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import insert, select

from app.core.types import MovementType
from app.db import models as m
from app.imports import group_preview
from app.imports.group_screen import scan_groups
from app.imports.group_store import Valuer, stored_group_legs
from app.imports.matches import MatchError, MatchService
from app.imports.transfer_groups import GroupKey, find_transfer_groups
from app.imports.types import ImportError_, ImportPreview, ImportTarget, PreviewDecisions, SourceRef
from tests.imports.service_support import ADMIN, Env, add_profile, count, seed

D = Decimal

PROFILE = """\
schema: 1
name: Invented fund switches
kind: transactions
match:
  headers: ["Trade date", "Operation", "ISIN", "Net amount"]
file: {type: csv, encoding: utf-8, delimiter: ";"}
table: {header: {row: 1}, order: ORDER}
columns:
  date: "Trade date"
  type: "Operation"
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  price: "NAV"
  amount: "Net amount"
formats: {date: ["%Y-%m-%d"]}
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "BUY", type: buy}
    - {equals: "IN", type: transfer_in}
    - {equals: "OUT", type: transfer_out}
TRANSFERS
"""
HEADER = "Trade date;Operation;ISIN;Fund;Units;NAV;Net amount\n"
ISINS = {
    "E": "QZ0000000009",
    "F": "QZ0000000017",
    "G": "QZ0000000025",
    "H": "QZ0000000033",
    "K": "QZ0000000041",
}


def profile(order: str = "unknown", transfers: str = "") -> str:
    return PROFILE.replace("ORDER", order).replace("TRANSFERS", transfers)


def line(day: str, op: str, fund: str, amount: str, units: str = "10", nav: str = "") -> str:
    return f"{day};{op};{ISINS[fund]};Qz {fund} Fund;{units};{nav};{amount}\n"


def file(rows: Iterable[str]) -> bytes:
    return (HEADER + "".join(rows)).encode()


def example(fifth: str = "500.00") -> bytes:
    """SPEC 6.8.14."""
    return file(
        [
            line("2025-06-11", "IN", "F", "1000.00"),
            line("2025-06-11", "IN", "G", "500.00"),
            line("2025-06-09", "OUT", "E", "1500.00", "30"),
            line("2025-06-11", "IN", "F", "1000.00"),
            line("2025-06-11", "IN", "H", fifth),
            line("2025-06-09", "OUT", "K", "1500.00", "30"),
        ]
    )


def _instrument(letter: str) -> m.Instrument:
    return m.Instrument(
        isin=ISINS[letter],
        name=f"Qz {letter} Fund",
        kind="fund",
        asset_class="equity",
        currency="EUR",
    )


def setup(env: Env, text: str | None = None) -> tuple[int, ImportTarget]:
    ids = seed(env)
    with env.factory.begin() as s:
        for letter in ("G", "H", "K"):
            s.add(_instrument(letter))
    return add_profile(env, text or profile()), ImportTarget(account_id=ids["funds"])


def preview(env: Env, data: bytes, text: str | None = None) -> ImportPreview:
    pid, target = setup(env, text)
    return env.importer.preview(data, pid, target, ADMIN)


def movements(env: Env) -> list[m.Movement]:
    with env.factory() as s:
        return list(s.scalars(select(m.Movement).order_by(m.Movement.id)))


def row(number: int) -> SourceRef:
    return SourceRef(1, number, None)


def keys(pv: ImportPreview) -> list[str]:
    return [g.key.format() for g in pv.group_proposals]


# ------------------------------------------------------------------ T8


def test_the_example_shows_two_groups_and_commits_them(env: Env) -> None:
    pv = preview(env, example())
    assert not pv.transfer_proposals and pv.can_commit
    assert [(g.by_row_order, g.quality, g.doubtful) for g in pv.group_proposals] == [
        (True, "exact", False),
        (True, "exact", False),
    ]
    rows = env.importer.group_rows(pv.batch_id, ADMIN)
    first = rows.proposals[0]
    assert first.single.value == D("1500.00") and first.single.value_source == "declared"
    assert [x.value for x in first.many] == [D("500.0000"), D("1000.0000")]
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_all_matches=True), ADMIN)
    assert len(pv.group_accepted) == 2 and not pv.group_proposals
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.groups_applied, result.paired_transfers) == (2, 0)
    written = movements(env)
    assert all(x.transfer_peer_id is None and x.amount == 0 for x in written)
    with env.factory() as s:
        matches = list(s.scalars(select(m.MovementMatch).order_by(m.MovementMatch.id)))
        legs = list(
            s.scalars(
                select(m.MovementMatchLeg)
                .where(m.MovementMatchLeg.match_id == matches[0].id)
                .order_by(m.MovementMatchLeg.ordinal)
            )
        )
        audit = [
            a.detail or ""
            for a in s.scalars(select(m.AuditLog).where(m.AuditLog.action == "match.apply"))
        ]
    assert [(x.kind, x.status, x.shape, x.quality) for x in matches] == [
        (m.MatchKind.SECURITY_TRANSFER, m.MatchStatus.APPLIED, "one_to_many", "exact")
    ] * 2
    assert matches[0].residual == 0 and matches[0].compare_currency == "EUR"
    assert matches[0].import_batch_id == pv.batch_id
    assert [(x.role, x.ordinal, x.weight, x.value_source) for x in legs] == [
        ("out", 0, D("1500"), "declared"),
        ("in", 1, D("500"), "declared"),
        ("in", 2, D("1000"), "declared"),
    ]
    assert legs[0].movement_id == matches[0].first_id == written[2].id
    assert len(audit) == 2 and all('"legs":3' in a and "1500" not in a for a in audit)


def test_committing_without_decisions_writes_unpaired_legs(env: Env) -> None:
    pv = preview(env, example())
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.movements, result.groups_applied, result.paired_transfers) == (6, 0, 0)
    assert count(env, m.MovementMatch) == 0
    assert all(x.transfer_peer_id is None for x in movements(env))


def test_doubtful_needs_ack_and_a_dismissal_is_recorded(env: Env) -> None:
    pv = preview(env, example(fifth="492.50"))
    [first] = pv.group_proposals
    [other] = pv.group_ambiguous
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_group=[first.key]), ADMIN)
    [doubtful] = pv.group_proposals
    assert (doubtful.quality, doubtful.doubtful) == ("near", True)
    assert doubtful.key.identity() == other.options[0].key.identity()
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_all_matches=True), ADMIN)
    assert len(pv.group_accepted) == 1  # "accept all" never takes a doubtful one
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(pv.batch_id, PreviewDecisions(accept_group=[doubtful.key]), ADMIN)
    assert exc.value.code == "E_GROUP_NEEDS_ACK"
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(dismiss_group=[doubtful.key]), ADMIN)
    assert pv.group_dismissed == [doubtful.key] and not pv.group_proposals
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(revoke_group=[doubtful.key]), ADMIN)
    assert not pv.group_dismissed and len(pv.group_proposals) == 1
    pv = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(accept_group=[doubtful.key], ack_group=[doubtful.key]),
        ADMIN,
    )
    assert len(pv.group_accepted) == 2
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.groups_applied == 2
    with env.factory() as s:
        saved = [(x.quality, x.residual) for x in s.scalars(select(m.MovementMatch))]
    assert sorted(saved) == [("exact", D("0")), ("near", D("-7.5"))]


def test_dismissed_group_is_written_as_dismissed(env: Env) -> None:
    pv = preview(env, example())
    key = pv.group_proposals[0].key
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(dismiss_group=[key]), ADMIN)
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.groups_dismissed == 1
    with env.factory() as s:
        [saved] = list(s.scalars(select(m.MovementMatch)))
    assert saved.status is m.MatchStatus.DISMISSED and saved.legs_key and saved.original is None


def test_composing_by_hand(env: Env) -> None:
    data = file(
        [
            line("2025-06-09", "OUT", "E", "1000.00"),
            line("2025-06-10", "BUY", "E", "5.00"),
            *[line("2025-06-11", "IN", "F", f"{n}.00") for n in range(1, 14)],
            line("2025-06-11", "IN", "G", "1100.10"),
            line("2025-06-11", "IN", "H", "1080.00"),
        ]
    )
    pv = preview(env, data)
    single, candidates = env.importer.group_candidates(pv.batch_id, row(2), ADMIN)
    assert single.value == D("1000.00") and 0 < len(candidates) <= 50
    over = GroupKey("one_to_many", row(2), (row(17),))
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accept_group=[over], ack_group=[over]), ADMIN
        )
    assert exc.value.code == "E_GROUP_MISMATCH"
    many = GroupKey("one_to_many", row(2), tuple(row(n) for n in range(4, 17)))
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(pv.batch_id, PreviewDecisions(accept_group=[many]), ADMIN)
    assert exc.value.code == "E_GROUP_INVALID"
    hand = GroupKey("one_to_many", row(2), (row(18),))
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(pv.batch_id, PreviewDecisions(accept_group=[hand]), ADMIN)
    assert exc.value.code == "E_GROUP_NEEDS_ACK"
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accept_group=[hand], ack_group=[hand]), ADMIN
    )
    [accepted] = pv.group_accepted
    assert accepted.quality == "manual"
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.paired_transfers == 1 and count(env, m.MovementMatch) == 0  # a pair


def _near_pair() -> bytes:
    return file(
        [line("2025-06-09", "OUT", "E", "1000.00"), line("2025-06-11", "IN", "F", "1002.00")]
    )


def test_a_near_pair_composed_by_hand_is_manual_in_the_preview(env: Env) -> None:
    pv = preview(env, _near_pair())
    [proposal] = pv.group_proposals
    assert proposal.quality == "near" and not proposal.doubtful
    key = proposal.key
    with pytest.raises(ImportError_) as exc:  # the same legs, ticked by hand
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accept_group=[key], composed_group=[key]), ADMIN
        )
    assert exc.value.code == "E_GROUP_NEEDS_ACK"
    pv = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(accept_group=[key], composed_group=[key], ack_group=[key]),
        ADMIN,
    )
    [accepted] = pv.group_accepted
    assert accepted.quality == "manual"
    assert env.importer.commit(pv.batch_id, ADMIN).paired_transfers == 1


def test_an_exact_group_composed_by_hand_needs_no_ack(env: Env) -> None:
    pv = preview(env, example())
    key = pv.group_proposals[0].key
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accept_group=[key], composed_group=[key]), ADMIN
    )
    [accepted] = pv.group_accepted
    assert accepted.quality == "exact"


def test_a_near_pair_composed_by_hand_is_manual_on_the_screen(env: Env) -> None:
    pv = preview(env, _near_pair())
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        [proposal] = scan_groups(s, date(2025, 6, 1), date(2025, 6, 30), room=100).proposals
    assert proposal.quality == "near" and not proposal.doubtful
    service = MatchService(env.factory, today=lambda: date(2025, 7, 1))
    with pytest.raises(MatchError) as exc:  # no signature: composed by hand
        service.apply_group(proposal.key, ADMIN)
    assert exc.value.code == "E_GROUP_NEEDS_ACK"
    by_hand = service.apply_group(proposal.key, ADMIN, ack=True)
    service.undo(by_hand, ADMIN)
    # the proposal row itself keeps its automatic class
    offered = service.apply_group(proposal.key, ADMIN, signature=proposal.signature)
    with env.factory() as s:
        saved = s.get(m.MovementMatch, offered)
        assert saved is not None and saved.quality == "near"


def test_a_stored_leg_changed_after_the_preview_is_stale(env: Env) -> None:
    pid, target = setup(env)
    first = env.importer.preview(
        file([line("2025-06-09", "OUT", "E", "1500.00")]), pid, target, ADMIN
    )
    env.importer.commit(first.batch_id, ADMIN)
    pv = env.importer.preview(
        file(
            [
                line("2025-06-11", "IN", "F", "1000.00"),
                line("2025-06-11", "IN", "G", "500.00"),
            ]
        ),
        pid,
        target,
        ADMIN,
    )
    [group] = pv.group_proposals
    assert isinstance(group.key.single, int)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_group=[group.key]), ADMIN)
    with env.factory.begin() as s:
        stored = s.get(m.Movement, group.key.single)
        assert stored is not None
        stored.transfer_value = D("1400")
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert exc.value.code == "E_MATCH_STALE"
    assert count(env, m.Movement) == 1 and count(env, m.MovementMatch) == 0


def test_a_stored_cost_override_is_kept_in_original(env: Env) -> None:
    pid, target = setup(env)
    first = env.importer.preview(
        file([line("2025-06-11", "IN", "F", "1000.00")]), pid, target, ADMIN
    )
    env.importer.commit(first.batch_id, ADMIN)
    with env.factory.begin() as s:
        stored = s.scalars(select(m.Movement)).one()
        stored.cost_override = D("900")
        stored_id = stored.id
    pv = env.importer.preview(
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
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(accept_all_matches=True), ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        saved = s.scalars(select(m.MovementMatch)).one()
        leg = s.get(m.Movement, stored_id)
    assert leg is not None and leg.cost_override is None
    assert f'{{"id":{stored_id},"cost_override":"900.0000"}}' in (saved.original or "")


# ------------------------------------------------------------------ T2 and row order


@pytest.mark.parametrize("order", ["ascending", "descending", "unknown"])
def test_ids_follow_the_file_and_seq_the_chronology(env: Env, order: str) -> None:
    data = file(
        [
            line("2025-06-03", "IN", "F", "30.00"),
            line("2025-06-02", "OUT", "E", "20.00"),
            line("2025-06-01", "BUY", "G", "10.00"),
        ]
    )
    pv = preview(env, data, profile(order))
    env.importer.commit(pv.batch_id, ADMIN)
    written = movements(env)
    assert [x.trade_date.day for x in written] == [3, 2, 1]
    assert [x.seq for x in written] == ([2, 1, 0] if order == "descending" else [0, 1, 2])
    with env.factory() as s:
        legs, _full = stored_group_legs(s, valuer=Valuer(s))
    assert [x.leg.order for x in legs] == [(pv.batch_id, 0, 1), (pv.batch_id, 0, 2)]


def test_transfer_value_is_unsigned_and_only_on_securities_transfers(env: Env) -> None:
    data = file(
        [
            line("2025-06-09", "OUT", "E", "-1500.00"),
            line("2025-06-11", "IN", "F", "", nav="50.00"),
            line("2025-06-11", "IN", "G", "0", nav="50.00"),
            line("2025-06-11", "BUY", "H", "75.00"),
        ]
    )
    pv = preview(env, data)
    env.importer.commit(pv.batch_id, ADMIN)
    written = movements(env)
    assert [x.transfer_value for x in written] == [D("1500"), None, None, None]
    assert [x.amount for x in written] == [D("0"), D("0"), D("0"), D("-75")]


# ------------------------------------------------------------------ T7 and T11


@pytest.mark.parametrize(
    ("transfers", "entry", "found"),
    [
        ("", "2025-06-19", True),  # no max_days: 10
        ("", "2025-06-20", False),
        ("transfers: {pair_by: amount}", "2025-06-19", True),
        ("transfers: {pair_by: amount, max_days: 15}", "2025-06-24", True),
        ("transfers: {pair_by: amount, max_days: 15}", "2025-06-25", False),
    ],
)
def test_the_window_comes_from_the_profile(
    env: Env, transfers: str, entry: str, found: bool
) -> None:
    data = file([line("2025-06-09", "OUT", "E", "100.00"), line(entry, "IN", "F", "100.00")])
    pv = preview(env, data, profile(transfers=transfers))
    assert bool(pv.group_proposals) is found


def test_the_screen_window_follows_the_profile_of_the_batch_and_old_data_is_doubtful(
    env: Env,
) -> None:
    pid, target = setup(env, profile(transfers="transfers: {pair_by: amount, max_days: 15}"))
    data = file(
        [
            line("2025-06-09", "OUT", "E", "987.00", nav="98.70"),
            line("2025-06-21", "IN", "F", "998.00", nav="99.80"),
        ]
    )
    pv = env.importer.preview(data, pid, target, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)

    def proposals() -> list[tuple[str, int]]:
        with env.factory() as s:
            legs = [x.leg for x in stored_group_legs(s, valuer=Valuer(s))[0]]
        return [(g.quality, g.days) for g in find_transfer_groups(legs).proposals]

    def set_values(values: tuple[Decimal | None, Decimal | None]) -> None:
        with env.factory.begin() as s:
            for movement, value in zip(
                s.scalars(select(m.Movement).order_by(m.Movement.id)), values, strict=True
            ):
                movement.transfer_value = value

    set_values((None, None))  # imported before this version: estimated, only doubtful
    assert proposals() == [("estimated", 12)]
    set_values((D("987"), D("987")))
    assert proposals() == [("exact", 12)]
    # entered by hand (no batch): the default of 10 days
    with env.factory.begin() as s:
        for movement in s.scalars(select(m.Movement)):
            movement.import_batch_id = None
            movement.origin = m.MovementOrigin.MANUAL
            movement.edited_row = False
    assert proposals() == []
    with env.factory.begin() as s:
        entry = s.scalars(select(m.Movement).order_by(m.Movement.id.desc())).first()
        assert entry is not None
        entry.trade_date = date(2025, 6, 19)
    assert proposals() == [("exact", 10)]


# ------------------------------------------------------------------ cost (preview, commit, screen)


def test_a_file_with_too_many_legs_is_not_searched(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(group_preview, "MAX_GROUP_FILE_LEGS", 5)
    pv = preview(env, example())
    assert pv.groups_truncated and not pv.group_proposals and not pv.group_ambiguous
    assert any(i.code == "W_MATCH_TRUNCATED" for i in pv.issues)
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.movements, result.groups_applied) == (6, 0)


def test_the_screen_over_thousands_of_legs_of_one_value_is_fast(env: Env) -> None:
    ids = seed(env)
    start = date(1900, 1, 1)
    rows = [
        {
            "account_id": ids["funds"],
            "instrument_id": ids["fa"],
            "type": MovementType.TRANSFER_OUT if i % 2 == 0 else MovementType.TRANSFER_IN,
            "trade_date": start + timedelta(days=40 * (i // 2) + (0 if i % 2 == 0 else 35)),
            "seq": 0,
            "units": D(-1) if i % 2 == 0 else D(1),
            "amount": D(0),
            "transfer_value": D(100),
            "currency": "EUR",
            "origin": m.MovementOrigin.MANUAL,
        }
        for i in range(10_000)
    ]
    with env.factory.begin() as s:
        s.execute(insert(m.Movement), rows)
    with env.factory() as s:
        started = time.perf_counter()
        found = scan_groups(s, start, date(2999, 1, 1), room=20_000)
        elapsed = time.perf_counter() - started
    assert not found.too_many and not found.proposals
    assert elapsed < 10  # about 1 s on the reference machine, nearly all of it reading
