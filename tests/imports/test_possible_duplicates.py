"""Possible duplicates of the preview (SPEC 6.6.9). Invented files only."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import delete, func, select

from app.db import models as m
from app.imports import possible
from app.imports.possible import compare_texts, fold_text
from app.imports.types import ImportError_, ImportPreview, ImportTarget, PreviewDecisions, SourceRef
from tests.imports.service_support import ADMIN, Env, make_env
from tests.imports.test_grid_service import HEAD, cash_setup

OLD = "05/01/2025;Pago de Zorb. Motivo: cena;-12,50\n"
NEW = "05/01/2025;PAGO de Zorb Motivo  cena;-12,50\n"
THIRD = "05/01/2025;Pago de Zorb - Motivo, cena;-12,50\n"


@dataclass
class World:
    env: Env
    profile: int
    account: int

    def preview(self, *rows: str) -> ImportPreview:
        data = (HEAD + "".join(rows)).encode()
        target = ImportTarget(account_id=self.account)
        return self.env.importer.preview(data, self.profile, target, ADMIN)

    def decide(self, p: ImportPreview, **answers: list[str]) -> ImportPreview:
        return self.env.importer.resolve(p.batch_id, PreviewDecisions(**answers), ADMIN)  # type: ignore[arg-type]

    def commit(self, p: ImportPreview) -> int:
        if p.needs_dedupe_ack:
            self.env.importer.resolve(p.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
        return self.env.importer.commit(p.batch_id, ADMIN).movements

    def add(self, *rows: str) -> int:
        p = self.preview(*rows)
        self.commit(p)
        return p.batch_id

    def texts(self) -> list[str | None]:
        with self.env.factory() as s:
            return list(s.scalars(select(m.Movement.description).order_by(m.Movement.id)))

    def kept(self) -> int:
        with self.env.factory() as s:
            return s.scalar(select(func.count()).select_from(m.ImportSameRow)) or 0


@pytest.fixture
def w(tmp_path: Path) -> Iterator[World]:
    for env in make_env(tmp_path):
        profile, account, _ = cash_setup(env)
        yield World(env, profile, account)


def test_the_user_decides_and_nothing_is_confirmed_before(w: World) -> None:
    w.add(OLD)
    p = w.preview(NEW)
    [pair] = p.possible_duplicates
    assert (pair.answer, p.possible_undecided, p.can_commit) == (None, 1, False)
    assert pair.movement_id == 1
    assert "".join(t for t, _ in pair.new_text) == "PAGO de Zorb Motivo  cena"
    assert [t for t, changed in pair.old_text if changed] == ["ago", ". ", ": "]
    assert [i.code for i in p.issues] == ["W_POSSIBLE_DUPLICATE"]
    with pytest.raises(ImportError_, match="possible_duplicates"):
        w.commit(p)
    p = w.decide(p, distinct_rows=[pair.key])
    assert (p.can_commit, p.counts["ok"], p.issues) == (True, 1, [])
    p = w.decide(p, reset_rows=[pair.key])
    assert not p.can_commit
    p = w.decide(p, distinct_rows=[pair.key])
    assert w.commit(p) == 1
    assert (len(w.texts()), w.kept()) == (2, 0)
    # both are stored: neither text asks again
    again = w.preview(OLD, NEW)
    assert (again.counts["duplicate"], list(again.possible_duplicates)) == (2, [])


def test_the_same_one_is_skipped_and_remembered(w: World) -> None:
    first = w.add(OLD)
    p = w.preview(NEW, "06/01/2025;Otra cosa;-1,00\n")
    [pair] = p.possible_duplicates
    p = w.decide(p, same_rows=[pair.key])
    # what the user decided needs no "many duplicates" acknowledgement
    assert (p.counts["ok"], p.counts["duplicate"], p.needs_dedupe_ack) == (1, 1, False)
    assert w.commit(p) == 1
    assert (len(w.texts()), w.kept()) == (2, 1)
    later = w.preview(NEW, "07/01/2025;Nueva;-2,00\n")
    assert [x.remembered for x in later.possible_duplicates] == [True]
    assert (later.same_known, later.counts["ok"], later.can_commit) == (1, 1, True)
    # the kept movement is gone: its other text is a new movement again, never lost
    with w.env.factory.begin() as s:
        s.execute(delete(m.Movement).where(m.Movement.import_batch_id == first))
    alone = w.preview(NEW)
    assert (alone.same_known, alone.counts["ok"]) == (0, 1)


def test_reverting_the_import_forgets_the_answer(w: World) -> None:
    w.add(OLD)
    p = w.preview(NEW)
    w.commit(w.decide(p, same_rows=[p.possible_duplicates[0].key]))
    assert w.kept() == 1
    w.env.importer.rollback(p.batch_id, ADMIN)
    assert w.kept() == 0
    assert w.preview(NEW).possible_undecided == 1


def test_two_rows_of_one_statement_are_two_movements(w: World) -> None:
    w.add(OLD)
    both = w.preview(OLD, NEW)  # the bank lists both: the stored one is the first
    assert (list(both.possible_duplicates), both.counts["ok"]) == ([], 1)
    # one stored movement answers for one row only
    p = w.preview(NEW, THIRD)
    assert len(p.possible_duplicates) == 1
    w.commit(w.decide(p, same_rows=[p.possible_duplicates[0].key]))
    assert (len(w.texts()), w.kept()) == (2, 1)
    # remembered as the first one, but now the statement has both: it asks again
    p = w.preview(OLD, NEW)
    [pair] = p.possible_duplicates
    w.commit(w.decide(p, distinct_rows=[pair.key]))
    assert (len(w.texts()), w.kept()) == (3, 0)


@pytest.mark.parametrize(
    "row",
    [
        "05/01/2025;Pago de Zorb. Motivo: cenas;-12,50\n",  # other letters
        "05/01/2025;Pago de Zorb. Motivo: cena 2;-12,50\n",  # other figures
        "06/01/2025;Pago de Zorb Motivo cena;-12,50\n",  # other date
        "05/01/2025;Pago de Zorb Motivo cena;-12,51\n",  # other amount
        "05/01/2025;Pago de Zorb Motivo cena;12,50\n",  # other sign
    ],
)
def test_anything_else_does_not_ask(w: World, row: str) -> None:
    w.add(OLD)
    p = w.preview(row)
    assert (list(p.possible_duplicates), p.counts["ok"], p.can_commit) == ([], 1, True)


def test_another_account_does_not_ask(w: World) -> None:
    w.add(OLD)
    with w.env.factory.begin() as s:
        mine = s.get(m.Account, w.account)
        assert mine is not None
        other = m.Account(
            institution_id=mine.institution_id, name="Another", type=mine.type, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        s.add(other)
        s.flush()
        w.account = other.id
    assert list(w.preview(NEW).possible_duplicates) == []


def test_many_are_answered_at_once_and_unknown_ones_are_refused(w: World) -> None:
    def rows(sep: str) -> list[str]:
        return [f"{d:02}/02/2025;Zorb{sep}{d};-3,00\n" for d in range(1, 21)]

    w.add(*rows(": "))
    p = w.preview(*rows(" "))
    keys = [x.key for x in p.possible_duplicates]
    assert (len(keys), p.possible_undecided) == (20, 20)
    p = w.decide(p, same_rows=keys[:15], distinct_rows=keys[15:])
    assert (p.possible_undecided, p.counts["duplicate"], p.counts["ok"]) == (0, 15, 5)
    with pytest.raises(ImportError_, match="E_PREVIEW_STALE"):
        w.decide(p, same_rows=["a" * 64 + ":" + "b" * 64])
    with pytest.raises(ImportError_, match="E_RANGE"):
        w.decide(p, same_rows=["x"])
    with pytest.raises(ImportError_, match="E_PREVIEW_STALE"):
        w.decide(p, same_rows=keys[:1], distinct_rows=keys[:1])
    w.commit(p)
    assert w.kept() == 15
    assert w.preview(*rows(" ")).same_known == 15


def test_the_answer_of_a_preview_wins_over_what_another_one_remembered(w: World) -> None:
    w.add(OLD)
    first = w.preview(NEW)
    first = w.decide(first, distinct_rows=[first.possible_duplicates[0].key])
    second = w.preview(NEW, "06/01/2025;Otra cosa;-1,00\n")
    w.commit(w.decide(second, same_rows=[second.possible_duplicates[0].key]))
    assert w.kept() == 1
    assert w.commit(first) == 1  # said as distinct: imported, and the memory is corrected
    assert (len(w.texts()), w.kept()) == (3, 0)


def test_a_remembered_row_is_listed_and_can_be_corrected(w: World) -> None:
    w.add(OLD)
    p = w.preview(NEW)
    w.commit(w.decide(p, same_rows=[p.possible_duplicates[0].key]))
    p = w.preview(NEW)
    [row] = p.possible_duplicates
    assert (row.remembered, row.answer, row.movement_id, p.possible_undecided) == (
        True, "same", 1, 0,
    )  # fmt: skip
    assert "".join(t for t, _ in row.old_text) == "Pago de Zorb. Motivo: cena"
    p = w.decide(p, distinct_rows=[row.key])
    assert (p.same_known, p.counts["ok"], p.can_commit) == (0, 1, True)
    back = w.decide(p, reset_rows=[row.key])  # before confirming, nothing was forgotten
    assert (back.same_known, back.counts["ok"], w.kept()) == (1, 0, 1)
    p = w.decide(back, distinct_rows=[row.key])
    assert w.commit(p) == 1
    assert (len(w.texts()), w.kept()) == (2, 0)


def test_too_many_likely_movements_are_said_and_no_row_is_left_out(
    w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    w.add(OLD)
    monkeypatch.setattr(possible, "MAX_LIKELY", 0)
    p = w.preview(NEW)
    assert [i.code for i in p.issues] == ["W_POSSIBLE_TRUNCATED"]
    assert (list(p.possible_duplicates), p.counts["ok"], p.can_commit) == ([], 1, True)


def test_what_one_row_is_not_may_be_the_next_one(w: World) -> None:
    w.add(OLD)
    p = w.preview(NEW, THIRD)
    [first] = p.possible_duplicates
    p = w.decide(p, distinct_rows=[first.key])
    assert (p.possible_undecided, p.can_commit) == (1, False)  # now the other row is asked
    [other] = [x for x in p.possible_duplicates if x.answer is None]
    p = w.decide(p, same_rows=[other.key])
    assert (w.commit(p), w.kept()) == (1, 1)


def test_a_text_with_too_many_changes_is_marked_whole() -> None:
    new, old = compare_texts("Ab" * 200, "ab" * 200)
    assert (new, old) == ((("Ab" * 200, True),), (("ab" * 200, True),))


DAY = date(2025, 1, 5)
N = 20_000


def _row(n: int, text: str, bank_id: str | None, units: Decimal | None = None) -> possible.NewRow:
    return possible.NewRow(
        SourceRef(0, n, None), 1, f"{n:064x}", DAY, None, Decimal("-1.00"), "EUR", None, units,
        text, bank_id,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("stored", "new", "pairs"),
    [
        (lambda n: ("a.b", f"X{n}"), lambda n: ("a-b", f"Y{n}"), 0),  # the bank tells them apart
        (lambda n: ("a.b", None), lambda n: ("a.b", None), 0),  # the very same text
        (lambda n: ("a.b", None), lambda n: ("a-b", None), N),  # each one is used once
        (lambda n: ("a" + "." * (n % 400) + "b", f"X{n}"), lambda n: ("a-b", None), N),
        (lambda n: ("a" + "." * (n % 400) + "b", None), lambda n: ("a.b", f"Y{n}"), N - 50),
    ],
)
def test_a_hostile_file_takes_linear_time(
    monkeypatch: pytest.MonkeyPatch,
    stored: Callable[[int], tuple[str, str | None]],
    new: Callable[[int], tuple[str, str | None]],
    pairs: int,
) -> None:
    """SUB-D6: 100,000 rows against as many equal movements as are read, in every bad case."""
    base = possible._row_base(_row(0, "", None))
    kept = [
        (base, possible.Stored(f"{n:064x}", n, *stored(n)))
        for n in range(1, possible.MAX_LIKELY + 1)
    ]
    monkeypatch.setattr(possible, "_read", lambda *_: iter(kept))
    monkeypatch.setattr(possible, "_remembered", lambda *_: {})
    rows = [_row(n, *new(n)) for n in range(100_000)]
    start = time.process_time()
    plan = possible.plan_possible(None, rows, set(), lambda _: set(), {})  # type: ignore[arg-type]
    spent = time.process_time() - start
    assert not plan.truncated
    assert len(plan.pairs) == pairs
    answers: dict[str, possible.Answer] = {p.key: "distinct" for p in plan.pairs}
    start = time.process_time()
    possible.plan_possible(None, rows, set(), lambda _: set(), answers)  # type: ignore[arg-type]
    spent = max(spent, time.process_time() - start)
    assert spent < 6  # about 1 s; the square of this is hours


def test_another_number_of_units_is_another_operation(monkeypatch: pytest.MonkeyPatch) -> None:
    kept = possible._row_base(_row(0, "", None, Decimal("2")))
    monkeypatch.setattr(
        possible, "_read", lambda *_: iter([(kept, possible.Stored("f" * 64, 1, "a.b", None))])
    )
    monkeypatch.setattr(possible, "_remembered", lambda *_: {})
    for units, pairs in ((Decimal("3"), 0), (Decimal("2.00"), 1)):
        row = _row(1, "a-b", None, units)
        plan = possible.plan_possible(None, [row], set(), lambda _: set(), {})  # type: ignore[arg-type]
        assert len(plan.pairs) == pairs


TEXT = st.text(max_size=80)


@given(TEXT, st.data())
def test_texts_that_only_change_in_punctuation_are_compared_whole(
    base: str, data: st.DataObject
) -> None:
    marks = data.draw(st.lists(st.sampled_from(["", " ", ".", ": ", " - "]), max_size=81))
    other = "".join(c + (marks[i] if i < len(marks) else "") for i, c in enumerate(base))
    new, old = compare_texts(base, other)
    # nothing of either text is lost, whatever it holds
    assert fold_text("".join(t for t, _ in new)) == fold_text(base)
    assert fold_text("".join(t for t, _ in old)) == fold_text(other)
    if base == other:
        assert not any(changed for _, changed in (*new, *old))


@given(TEXT, TEXT)
def test_any_two_texts_can_be_compared(a: str, b: str) -> None:
    for parts, text in zip(compare_texts(a, b), (a, b), strict=True):
        assert fold_text("".join(t for t, _ in parts)) == fold_text(text)
