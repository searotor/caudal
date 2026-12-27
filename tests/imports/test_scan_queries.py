"""The scan of "Posibles traspasos" asks the same questions whatever the years and the rows.

A scan in pieces reads its universe once (``Universe``, ``StoredGroupLegs``); each piece must see
exactly what the query of that piece alone gives. Invented data.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, select

from app.db import models as m
from app.imports.group_store import StoredGroupLegs, Valuer, stored_group_legs
from app.imports.match_universe import Universe, dismissed_pairs, stored_legs, stored_ops
from app.imports.matches import MatchService
from app.imports.matching import SCAN_MAX_SPAN_DAYS
from app.imports.newest import NewestFirst
from tests.imports.recon_support import MT, add, extend_seed
from tests.imports.service_support import ADMIN, Env, add_profile, make_env
from tests.imports.test_overview_queries import statements
from tests.imports.test_transfer_groups_import import profile

D = Decimal
END = date(2025, 12, 1)
SPAN = 400  # days of the invented history


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, dict[str, int]]]:
    for env in make_env(tmp_path_factory.mktemp("scan")):
        ids = extend_seed(env)
        ids["profile"] = add_profile(env, profile(transfers="transfers: {max_days: 4}\n"))
        with env.factory.begin() as s:
            for day in range(0, SPAN + 60, 17):
                on = END - timedelta(days=day)
                s.add(m.FxRate(currency="USD", on_date=on, per_eur=D("1.25"), source="ecb"))
        yield env, ids


def _fill(env: Env, ids: dict[str, int], rng: random.Random, days: int, rows: int) -> None:
    with env.factory.begin() as s:
        batches = []
        for n in range(3):
            batch = m.ImportBatch(
                source=m.BatchSource.PROFILE, profile_id=ids["profile"] if n else None,
                profile_sha256="0" * 64, kind=m.BatchKind.TRANSACTIONS, file_sha256=f"{n:064d}",
                file_name="invented", file_size=1, status=m.BatchStatus.COMMITTED, counts="{}",
                created_by="user:1", state="{}",
            )  # fmt: skip
            s.add(batch)
            s.flush()
            batches.append(batch.id)
        for day in range(0, days + 60, 3):
            if rng.random() < 0.6:
                s.add(
                    m.Price(
                        instrument_id=rng.choice([ids["fa"], ids["fb"]]),
                        on_date=END - timedelta(days=day), price=D(rng.randrange(5, 9)),
                        currency="EUR", source=m.PriceSourceKind.MANUAL, needs_review=rng.random() < 0.2,
                    )
                )  # fmt: skip
        for n in range(rows):
            kind = rng.choice(["leg", "leg", "op", "security", "security"])
            sign = rng.choice([1, -1])
            batch_id = rng.choice([None, *batches])
            row = m.Movement(
                trade_date=END - timedelta(days=rng.randrange(days)), seq=n,
                amount=D(sign * rng.randrange(1, 9) * 100),
                currency=rng.choice(["EUR", "EUR", "USD"]), import_batch_id=batch_id,
                origin=m.MovementOrigin.MANUAL if batch_id is None
                else m.MovementOrigin.PORTFOLIO_PERFORMANCE if batch_id == batches[0]
                else m.MovementOrigin.PROFILE,
            )  # fmt: skip
            if kind == "leg":
                row.account_id = rng.choice([ids["cash"], ids["cash2"]])
                row.type = MT.CONTRIBUTION if sign > 0 else MT.WITHDRAWAL
            elif kind == "op":
                row.account_id = rng.choice([ids["cash"], ids["funds"]])
                row.instrument_id, row.units = ids["fa"], D(-sign * 10)
                row.type = MT.SELL if sign > 0 else MT.BUY
            else:
                row.account_id = rng.choice([ids["funds"], ids["funds2"]])
                row.instrument_id = rng.choice([ids["fa"], ids["fb"], ids["fc"]])
                row.units, row.amount = D(sign * rng.randrange(1, 9) * 10), D(0)
                row.type = MT.TRANSFER_IN if sign > 0 else MT.TRANSFER_OUT
                row.price = rng.choice([None, None, D(7)])
                row.transfer_value = rng.choice([None, D(350)])
            s.add(row)


def _clear(env: Env) -> None:
    with env.factory.begin() as s:
        for model in (m.MovementMatch, m.Movement, m.ImportBatch, m.Price):
            s.execute(delete(model))


@settings(max_examples=40, deadline=None)
@given(seed=st.integers(0, 2**32), width=st.integers(5, 150), limit=st.sampled_from([4, 1000]))
def test_each_piece_sees_what_its_own_query_gives(
    book: tuple[Env, dict[str, int]], seed: int, width: int, limit: int
) -> None:
    env, ids = book
    _clear(env)
    rng = random.Random(seed)
    _fill(env, ids, rng, SPAN, 60)
    margin = timedelta(days=rng.randrange(0, 32))
    start = END - timedelta(days=SPAN)
    pieces = []
    last = END
    while last >= start:
        first = max(start, last - timedelta(days=width))
        pieces.append((first - margin, last + margin))
        last = first - timedelta(days=1)
    with env.factory() as session:
        universe = Universe(session, start - margin, END + margin)
        groups = StoredGroupLegs(session, start - margin, END + margin)
        open_pairs = open_groups = True
        for window in pieces:
            if open_pairs:
                legs = stored_legs(session, days=window)
                ops = stored_ops(session, days=window)
                found = universe.window(*window, limit)
                if len(legs) + len(ops) > limit:
                    assert found is None
                    open_pairs = False
                else:
                    assert found == (legs, ops)
            if open_groups:
                rows, _full = stored_group_legs(session, valuer=Valuer(session), days=window)
                _rows, full = stored_group_legs(
                    session, valuer=Valuer(session), days=window, limit=limit + 1
                )
                seen = groups.window(*window, limit)
                if full:
                    assert seen is None
                    open_groups = False
                else:
                    assert seen == rows
        universe.close()
        groups.close()


def test_more_years_and_rows_ask_nothing_more(env: Env) -> None:
    ids = extend_seed(env)
    ids["profile"] = add_profile(env, profile())
    service = MatchService(env.factory, today=lambda: END)

    def ask() -> dict[str, int]:
        with statements(env) as ran:
            page, _counts = service.page_with_counts(ADMIN, start=None, end=None)
            older = service.older(ADMIN, before=END - timedelta(days=366))
        assert not page.truncated
        assert older is not None and older.count
        return dict(ran)

    with env.factory.begin() as s:
        s.add(m.FxRate(currency="USD", on_date=date(2014, 1, 1), per_eur=D("1.25"), source="ecb"))
    _fill(env, ids, random.Random(1), 2 * SCAN_MAX_SPAN_DAYS, 700)
    few = ask()
    _clear(env)
    _fill(env, ids, random.Random(2), 5 * SCAN_MAX_SPAN_DAYS, 3000)
    # more dismissed pairs than fit in one list of ids
    with env.factory.begin() as s:
        mine = [add_id for (add_id,) in s.query(m.Movement.id).limit(1200)]
        for first, second in zip(mine[::2], mine[1::2], strict=True):
            s.add(
                m.MovementMatch(
                    kind=m.MatchKind.TRANSFER, status=m.MatchStatus.DISMISSED, first_id=first,
                    second_id=second, created_by="user:1",
                )
            )  # fmt: skip
    many = ask()
    assert sum(many.values()) == sum(few.values())
    with env.factory() as session:
        assert len(dismissed_pairs(session)) == 600


def test_a_page_over_the_limit_is_still_truncated(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.imports import matches

    ids = extend_seed(env)
    for n in range(6):  # one every two years: each piece has few, all together are over the limit
        add(env, account=ids["cash"], type=MT.WITHDRAWAL, amount=D(-5),
            day=END - timedelta(days=n * 731))  # fmt: skip
    monkeypatch.setattr(matches, "SCAN_MAX", 3)
    service = MatchService(env.factory, today=lambda: END)
    start = END - timedelta(days=5 * 731)
    assert not service.page(ADMIN, start=start, end=END).truncated
    for n in range(4):
        add(env, account=ids["cash"], type=MT.WITHDRAWAL, amount=D(-6), seq=n,
            day=END - timedelta(days=1400))  # fmt: skip
    assert service.page(ADMIN, start=start, end=END).truncated


def test_the_limit_of_a_window_also_counts_the_rows_kept_from_the_last_one(
    book: tuple[Env, dict[str, int]],
) -> None:
    """The room for securities changes from piece to piece: five rows fit in the first window (10),
    and those same five do not fit in the second one (4), though it reads no new row."""
    env, ids = book
    _clear(env)
    for n in range(5):
        add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=END, amount=Decimal(10), seq=n)
    with env.factory() as session:
        rows = NewestFirst(session, select(m.Movement.id, m.Movement.trade_date))
        held, full = rows.window(END - timedelta(days=1), END, 10)
        assert (len(held), full) == (5, False)
        assert rows.window(END - timedelta(days=9), END, 4) == ([], True)
