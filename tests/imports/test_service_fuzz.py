"""Property and fuzz tests of the import service (hypothesis)."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select

from app.db import models as m
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions
from tests.imports.service_support import ADMIN, Env, add_profile, make_env, seed
from tests.imports.test_service import OPS_PROFILE
from tests.imports.test_service_kinds import CASH_PROFILE

_accounts = itertools.count(1)


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, int, int]]:
    env = next(make_env(Path(tmp_path_factory.mktemp("fuzz"))))
    seed(env)
    yield env, add_profile(env, OPS_PROFILE), add_profile(env, CASH_PROFILE)
    env.engine.dispose()


def _new_account(env: Env) -> int:
    with env.factory.begin() as s:
        inst = s.scalars(select(m.Institution)).one()
        acc = m.Account(
            institution_id=inst.id, name=f"A{next(_accounts)}", type=m.AccountType.CURRENT,
            currency="EUR", cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        s.add(acc)
        s.flush()
        return acc.id


def _movements(env: Env, account_id: int) -> int:
    with env.factory() as s:
        return int(
            s.scalar(
                select(func.count())
                .select_from(m.Movement)
                .where(m.Movement.account_id == account_id)
            )
            or 0
        )


@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    rows=st.lists(
        st.tuples(
            st.integers(0, 40),  # day offset
            st.sampled_from(["Coffee", "Salary invented", "Interest x", "Transfer to y"]),
            st.integers(1, 100_000),  # cents
            st.booleans(),
        ),
        min_size=1,
        max_size=25,
    )
)
def test_any_generated_statement_imports_once(
    shared: tuple[Env, int, int], rows: list[tuple[int, str, int, bool]]
) -> None:
    """Preview -> commit -> reimport: the second time adds no movement (criterion 3)."""
    env, _ops, cash_profile = shared
    account = _new_account(env)
    # Chronological file with a consistent balance, newest first (the profile says descending).
    ordered = sorted(rows, key=lambda r: r[0])
    balance = Decimal(0)
    lines = []
    for offset, text, cents, negative in ordered:
        amount = Decimal(cents) / 100 * (-1 if negative else 1)
        balance += amount
        day = date(2024, 1, 1) + timedelta(days=offset)
        lines.append(
            f"{day:%d/%m/%Y};{text};{amount:.2f}".replace(".", ",")
            + f";{balance:.2f}".replace(".", ",")
        )
    data = ("Date;Concept;Amount;Balance\n" + "\n".join(reversed(lines)) + "\n").encode()
    target = ImportTarget(account_id=account)
    try:
        pv = env.importer.preview(data, cash_profile, target, ADMIN)
    except ImportError_:
        assert env.leftovers() == []
        return
    assert env.leftovers() == []
    if not pv.can_commit:
        return  # e.g. a transfer with a zero amount; never half imported
    first = env.importer.commit(pv.batch_id, ADMIN)
    assert _movements(env, account) == first.movements
    again = env.importer.preview(data, cash_profile, target, ADMIN)
    assert again.counts["ok"] == 0
    again = env.importer.resolve(again.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    assert env.importer.commit(again.batch_id, ADMIN).movements == 0
    assert _movements(env, account) == first.movements
    env.importer.rollback(pv.batch_id, ADMIN)
    assert _movements(env, account) == 0


@settings(
    max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(data=st.binary(max_size=600) | st.text(max_size=400).map(str.encode))
def test_arbitrary_bytes_never_raise_anything_but_coded_errors(
    shared: tuple[Env, int, int], data: bytes
) -> None:
    env, ops, _cash = shared
    account = _new_account(env)
    try:
        pv = env.importer.preview(data, ops, ImportTarget(account_id=account), ADMIN)
    except ImportError_:
        pass
    else:
        assert pv.counts["ok"] >= 0
    assert env.leftovers() == []


@settings(
    max_examples=80, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    cells=st.lists(
        st.lists(
            st.text(
                alphabet=st.characters(
                    blacklist_categories=["Cs"], blacklist_characters=';\n\r"\x00'
                ),
                max_size=30,
            ),
            min_size=7,
            max_size=7,
        ),
        max_size=12,
    )
)
def test_random_rows_under_a_valid_header(
    shared: tuple[Env, int, int], cells: list[list[str]]
) -> None:
    env, ops, _cash = shared
    header = "Trade date;Operation;ISIN;Fund;Units;NAV;Net amount\n"
    data = (header + "\n".join(";".join(row) for row in cells)).encode()
    account = _new_account(env)
    try:
        pv = env.importer.preview(data, ops, ImportTarget(account_id=account), ADMIN)
    except ImportError_:
        return
    finally:
        assert env.leftovers() == []
    for issue in pv.issues:
        assert issue.code.startswith(("E_", "W_"))
    if pv.can_commit:
        env.importer.commit(pv.batch_id, ADMIN)
    else:
        env.importer.discard(pv.batch_id, ADMIN)
