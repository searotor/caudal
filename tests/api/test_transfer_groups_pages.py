"""The pages and fragments of securities groups render, and the preview's resolve body takes the
group decisions (SPEC 6.8.8, 6.8.12). Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.db import models as m
from app.imports.profile import ImportProfile
from tests.api.conftest import Harness, build_harness
from tests.api.test_transfer_groups_routes import JSON, get, post, seed
from tests.imports.test_transfer_groups_import import example, profile

TODAY = date(2026, 6, 22)


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.INGRESS, app_options={"today": lambda: TODAY})
    yield harness
    harness.services.engine.dispose()


def page(h: Harness, path: str, *, who: str = "admin", **headers: str) -> str:
    response = h.call(who, "GET", path, headers=headers)
    assert response.status_code == 200, (path, response.status_code, response.text[:400])
    return str(response.text)


def pages(h: Harness, *, who: str = "admin") -> None:
    for section in ("proposals", "ambiguous", "applied", "dismissed"):
        path = f"/transfers/candidates?kind=security&section={section}"
        assert page(h, path, who=who)
        assert page(h, path, who=who, **{"HX-Request": "true"})


def test_screen_pages_render_in_every_state(h: Harness) -> None:
    book = seed(h)
    pages(h)
    pages(h, who="viewer")
    assert page(h, f"/transfers/groups/compose?single={book.out}", **{"HX-Request": "true"})
    match_id = post(h, "/transfers/groups/apply", {"key": book.key})["id"]
    pages(h)
    post(h, f"/transfers/matches/{match_id}/undo")
    pages(h)


def test_ambiguous_legs_render(h: Harness) -> None:
    book = seed(h)
    with h.services.factory.begin() as s:  # a twin of one entry: two ways to add up
        twin = s.get(m.Movement, book.g_in)
        assert twin is not None
        s.add(
            m.Movement(
                account_id=twin.account_id,
                instrument_id=twin.instrument_id,
                type=twin.type,
                trade_date=twin.trade_date,
                units=twin.units,
                amount=twin.amount,
                transfer_value=twin.transfer_value,
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )
    data = get(h, "/transfers/candidates?kind=security&section=ambiguous")
    [entry] = data["ambiguous_groups"]
    assert len(entry["options"]) == 2 and not entry["limited"]
    pages(h)


def test_preview_with_groups_and_resolve_body(h: Harness) -> None:
    text = ImportProfile.from_yaml(profile())
    with h.services.factory.begin() as s:
        institution = m.Institution(name="Invented Bank")
        s.add(institution)
        s.flush()
        account = m.Account(
            institution_id=institution.id,
            name="Invented funds",
            type=m.AccountType.FUND_ACCOUNT,
            currency="EUR",
            cash_tracking=False,
            counts_as_liquidity=False,
        )
        row = m.ImportProfile(
            name=text.name,
            kind=m.ProfileKind.TRANSACTIONS,
            schema_version=1,
            yaml=text.to_yaml(),
            sha256=text.sha256(),
            status=m.ProfileStatus.VERIFIED,
        )
        s.add_all([account, row])
        s.flush()
        account_id, profile_id = account.id, row.id
    sent = h.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(profile_id), "account_id": str(account_id)},
        files={"file": ("switch.csv", example(fifth="492.50"), "text/csv")},
        headers=dict(JSON),
    )
    assert sent.status_code == 200, sent.text
    batch = sent.json()["batch_id"]
    path = f"/import/{batch}"
    # the instruments of the file must exist before the groups matter to the pages
    preview = get(h, path)["preview"]
    groups: dict[str, Any] = preview["group_rows"]
    assert "group_proposals" not in preview
    [first] = groups["proposals"]
    [ambiguous] = groups["ambiguous"]
    assert first["key_text"].startswith("one_to_many:s1r4:")
    assert page(h, path)
    single = ambiguous["single"]["ref_text"]
    composed = get(h, f"{path}/groups/compose?single={single}")
    assert composed["batch_id"] == batch and composed["candidates"]
    assert page(h, f"{path}/groups/compose?single={single}", **{"HX-Request": "true"})
    bad = h.call("admin", "GET", f"{path}/groups/compose?single=SECRET", headers=dict(JSON))
    assert bad.status_code == 400 and "SECRET" not in bad.text

    refused = post(h, f"{path}/resolve", {"accept_group": ["nope"]}, status=400)
    assert refused["error"] == "E_BODY_INVALID"
    answer = post(h, f"{path}/resolve", {"accept_group": [first["key_text"]]})
    [doubtful] = answer["group_rows"]["proposals"]
    assert doubtful["doubtful"] and doubtful["quality"] == "near"
    body = {"accept_group": [doubtful["key_text"]]}
    assert post(h, f"{path}/resolve", body, status=400)["error"] == "E_GROUP_NEEDS_ACK"
    done = post(h, f"{path}/resolve", {**body, "ack_group": body["accept_group"]})
    assert len(done["group_rows"]["accepted"]) == 2
    assert page(h, path)
    post(h, f"{path}/resolve", {"revoke_group": body["accept_group"]})
    dismissed = post(h, f"{path}/resolve", {"dismiss_group": body["accept_group"]})
    assert len(dismissed["group_rows"]["dismissed"]) == 1
    assert page(h, path)
