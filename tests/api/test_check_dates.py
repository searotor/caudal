"""Checking an account whose movements have two dates, and links beyond the next seven days
(1.0.2). Invented data."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.imports.reconciliation import ReconciliationError

from .conftest import Harness
from .test_category_suggestions import post
from .test_paid_early import _item
from .test_value_date import _account, _get, _move

HTML = {"Accept": "text/html"}


def _booked_later(h: Harness) -> int:
    """1000.00, and 30.00 spent today that the bank books in two days."""
    today, account = h.services.today(), _account(h)
    _move(h, account, today - timedelta(days=9), "1000.00")
    _move(h, account, today + timedelta(days=2), "-30.00", today)
    return account


def _check(h: Harness, account: int, cash: str) -> dict[str, Any]:
    body = {"as_of": h.services.today().isoformat(), "cash": cash}
    r = post(h, "admin", f"/accounts/{account}/check", body)
    assert r.status_code in (200, 201), r.text
    found: dict[str, Any] = _get(h, f"/accounts/{account}")["check"]
    return found


def test_stored_values_are_compared_by_value_date(ingress: Harness) -> None:
    h = ingress
    account, today = _booked_later(h), h.services.today()

    def stored() -> int:
        findings = _get(h, f"/accounts/{account}/check")["findings"]
        return next(f["count"] for f in findings if f["code"] == "stored_values")

    with h.services.factory.begin() as s:
        s.query(m.DailyAccountValue).filter_by(account_id=account).delete()
        s.add(
            m.DailyAccountValue(
                account_id=account,
                on_date=today,
                value_base=Decimal(970),
                cost_base=Decimal(970),
                flags=0,
            )
        )
    assert stored() == 0
    with h.services.factory.begin() as s:
        row = s.scalars(select(m.DailyAccountValue).filter_by(account_id=account)).one()
        row.value_base = Decimal(1000)
    assert stored() == 1


def test_a_typed_balance_is_right_by_either_date(ingress: Harness) -> None:
    h = ingress
    account = _booked_later(h)
    figures = _get(h, f"/accounts/{account}/check")["figures"]
    assert (Decimal(figures["cash"]), Decimal(figures["cash_booked"])) == (970, 1000)
    page = h.call("admin", "GET", f"/accounts/{account}/check", headers=HTML).text
    assert "970" in page and "Por fecha del movimiento" in page
    for cash in ("970.00", "1000.00"):
        check = _check(h, account, cash)
        assert (check["status"], check["cash"]) == ("ok", []), cash
    _check(h, account, "970.00")
    [status] = h.services.reconciler.overview([account])
    [line] = h.services.reconciler.report(status.snapshot_id).lines
    assert line.by_value_date and line.computed_cash == 970
    # nothing to settle: an adjustment would break a right balance
    with pytest.raises(ReconciliationError, match="E_NOTHING_TO_ADJUST"):
        h.services.reconciler.adjust(status.snapshot_id, SYSTEM_ACTOR)
    check = _check(h, account, "985.00")
    assert check["status"] == "diff" and Decimal(check["cash"][0]["amount"]) == -15


def test_a_statement_follows_the_movement_date_only(ingress: Harness) -> None:
    h = ingress
    account = _booked_later(h)
    _check(h, account, "970.00")
    with h.services.factory.begin() as s:
        batch = m.ImportBatch(
            source="profile",
            kind="cash",
            file_sha256="0" * 64,
            file_name="invented.csv",
            file_size=1,
            status="committed",
            counts="{}",
            created_by="test",
        )
        s.add(batch)
        s.flush()
        s.scalars(select(m.PositionSnapshot)).one().import_batch_id = batch.id
    [status] = h.services.reconciler.overview([account])
    assert status.status == "diff"


def test_a_date_settled_far_ahead_is_listed_and_can_be_undone(ingress: Harness) -> None:
    h = ingress
    today, account = h.services.today(), _account(h)
    due = today + timedelta(days=40)
    item = _item(h, due)
    movement = _move(h, account, today - timedelta(days=1), "2000.00")
    key = {"item_id": item, "due": due.isoformat(), "movement_id": movement}
    assert post(h, "admin", "/forecast/settle", key).status_code == 200
    applied = f"/budget/{today:%Y-%m}?section=applied"
    [row] = _get(h, applied)["links"]["rows"]
    assert row["due"] == due.isoformat()
    # the page of the date itself undoes it
    query = f"/budget/{today:%Y-%m}?item_id={item}&due={due}"
    assert _get(h, query)["settle"]["link_id"] == row["id"]
    undo = f"/forecast/links/{row['id']}/undo"
    assert f'{undo}"' in h.call("admin", "GET", query, headers=HTML).text
    assert post(h, "admin", undo, {}).status_code == 200
    again = _get(h, query)["settle"]
    assert again["linked"] is again["link_id"] is None
    assert [x["id"] for x in again["movements"]] == [movement]
    assert _get(h, applied)["links"]["counts"]["applied"] == 0
    dismissed = f"/budget/{today:%Y-%m}?section=dismissed"
    assert _get(h, dismissed)["links"]["counts"]["dismissed"] == 1
    assert "no se vuelven a proponer" in h.call("admin", "GET", dismissed, headers=HTML).text
