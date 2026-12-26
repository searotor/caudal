"""A trial preview of a profile needs no account (IMPORT_PROFILES 17 bis, 0.1.0.dev10): it reads
the file, its dates, amounts and types, says that duplicates were not looked for, and can still
verify the profile. A real import keeps asking for the account."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import models as m
from app.imports.types import ImportError_, ImportTarget
from tests.imports.service_support import ADMIN, Env, add_profile, seed
from tests.imports.test_adapt_profile import page
from tests.imports.test_service_kinds import CASH_PROFILE, STATEMENT


def _codes(pv) -> set[str]:  # type: ignore[no-untyped-def]
    return {i.code for i in pv.issues}


def test_a_cash_trial_without_account(env: Env) -> None:
    seed(env)
    pid = add_profile(env, CASH_PROFILE)
    with pytest.raises(ImportError_) as exc:  # a real import still needs it
        env.importer.preview(STATEMENT, pid, ImportTarget(), ADMIN)
    assert exc.value.code == "E_ACCOUNT_REQUIRED"
    pv = env.importer.preview(STATEMENT, pid, ImportTarget(), ADMIN, trial=True)
    assert pv.counts["ok"] == 5 and pv.counts["error"] == 0 and pv.counts["duplicate"] == 0
    assert "W_TRIAL_NO_ACCOUNT" in _codes(pv)
    with pytest.raises(ImportError_):
        env.importer.commit(pv.batch_id, ADMIN)  # a trial is never committed
    with env.factory() as s:  # not even once the profile is verified
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        row.status = m.ProfileStatus.VERIFIED
        s.commit()
    with pytest.raises(ImportError_) as refused:
        env.importer.commit(pv.batch_id, ADMIN)
    assert refused.value.code == "E_TRIAL_NO_ACCOUNT"
    with env.factory() as s:
        assert list(s.scalars(select(m.Movement))) == []


def test_an_operations_trial_without_account(env: Env) -> None:
    from tests.imports.test_adapt_profile import XLSX_PROFILE

    seed(env)
    pid = add_profile(env, XLSX_PROFILE)
    adapted = env.importer.adapt_profile(page(), pid, ADMIN)
    pv = env.importer.preview(page(), adapted, ImportTarget(), ADMIN, trial=True)
    assert pv.counts["ok"] == 5 and pv.counts["error"] == 0
    amounts = [abs(v) for k, v in pv.totals.items() if k.startswith("amount:")]
    assert Decimal("1100.00") in amounts
    assert "W_TRIAL_NO_ACCOUNT" in _codes(pv)
