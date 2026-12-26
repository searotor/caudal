"""Resolution, decisions, hostile input and housekeeping of the import service."""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db import models as m
from app.imports.sandbox import ReaderSandbox
from app.imports.service import Importer
from app.imports.types import (
    ImportError_,
    ImportTarget,
    InstrumentKey,
    NewInstrument,
    PreviewDecisions,
    SourceRef,
)
from tests.imports.service_support import ADMIN, TODAY, Env, add_profile, count, seed
from tests.imports.test_service import OPS_FILE, OPS_PROFILE

D = Decimal

REF_PROFILE = """\
schema: 1
name: Invented multi-account operations
kind: transactions
match: {headers: ["When", "Portfolio", "Op", "Qty", "Fund name"]}
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}}
columns:
  date: "When"
  account_ref: "Portfolio"
  type: "Op"
  name: "Fund name"
  units: "Qty"
  amount: "Total"
formats: {date: ["%Y-%m-%d"]}
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "B", type: buy}
    - {equals: "S", type: sell}
"""

REF_FILE = (
    b"When;Portfolio;Op;Qty;Fund name;Total\n"
    b"2024-01-10;P-1;B;10;Qz Alpha Fund;50.00\n"
    b"2024-01-11;P-1;B;4;Some Unknown Fund;20.00\n"
    b"2024-01-12;P-1;S;2;Qz Alpha Fund;11.00\n"
)


def test_accounts_and_instruments_are_asked_then_remembered(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, REF_PROFILE)
    pv = env.importer.preview(REF_FILE, pid, ImportTarget(), ADMIN)
    assert pv.unresolved_accounts == ["P-1"]
    assert not pv.can_commit
    unknown = InstrumentKey(name="Some Unknown Fund")
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(account_aliases={"P-1": ids["funds"]}), ADMIN
    )
    assert pv.unresolved_accounts == []
    assert set(pv.unresolved_instruments) == {InstrumentKey(name="Qz Alpha Fund"), unknown}

    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(pv.batch_id, PreviewDecisions(account_aliases={"P-1": 999}), ADMIN)
    assert exc.value.code == "E_ACCOUNT_NOT_FOUND"
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(instrument_aliases={unknown: 999}), ADMIN
        )
    assert exc.value.code == "E_INSTRUMENT_UNKNOWN"

    new = NewInstrument("Some Unknown Fund", "QZ0000000025", None, None, "EUR", "fund", "equity")
    pv = env.importer.resolve(
        pv.batch_id,
        PreviewDecisions(
            instrument_aliases={InstrumentKey(name="Qz Alpha Fund"): ids["fa"], unknown: new}
        ),
        ADMIN,
    )
    assert pv.can_commit and pv.unresolved_instruments == []
    result = env.importer.commit(pv.batch_id, ADMIN)
    assert (result.movements, result.created_instruments) == (3, 1)
    with env.factory() as s:
        created = s.scalars(select(m.Instrument).where(m.Instrument.isin == "QZ0000000025")).one()
        rows = list(s.scalars(select(m.Movement).order_by(m.Movement.trade_date)))
        assert [r.instrument_id for r in rows] == [ids["fa"], created.id, ids["fa"]]
        assert [r.account_id for r in rows] == [ids["funds"]] * 3
        aliases = {a.alias for a in s.scalars(select(m.InstrumentAlias))}
        assert aliases == {"qz alpha fund", "some unknown fund"}
        assert [a.alias for a in s.scalars(select(m.AccountAlias))] == ["p-1"]

    # The next import of the same format needs no questions: the answers were remembered.
    more = REF_FILE.replace(b"2024-01-1", b"2024-02-1")
    nxt = env.importer.preview(more, pid, ImportTarget(), ADMIN)
    assert nxt.unresolved_accounts == [] and nxt.unresolved_instruments == []
    assert nxt.can_commit and nxt.counts["ok"] == 3


def test_instrument_resolution_order_and_conflicts(env: Env) -> None:
    ids = seed(env)
    with env.factory.begin() as s:
        s.add(
            m.Instrument(
                ticker="QZTWO", name="Two", kind="etf", asset_class="equity", currency="EUR"
            )
        )
        s.add(
            m.Instrument(
                other_code="OC-1", name="Three", kind="other", asset_class="other", currency="EUR"
            )
        )
    profile = """\
schema: 1
name: Invented by code
kind: transactions
file: {type: csv, delimiter: ";"}
table: {header: {row: 1}}
columns: {date: "d", type: "t", isin: "isin", ticker: "tk", other_code: "oc", units: "u", amount: "a"}
formats: {date: ["%Y-%m-%d"]}
types: {rules: [{equals: "B", type: buy}]}
"""
    pid = add_profile(env, profile)
    data = (
        b"d;t;isin;tk;oc;u;a\n"
        b"2024-01-01;B;QZ0000000009;;;1;1\n"  # ISIN
        b"2024-01-02;B;;QZTWO;;1;1\n"  # ticker
        b"2024-01-03;B;;;OC-1;1;1\n"  # other code
        b"2024-01-04;B;QZ0000000025;QZTWO;;1;1\n"  # ticker of another ISIN-less instrument: accepted
        b"2024-01-05;B;QZ0000000017;;;1;1\n"
    )
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.unresolved_instruments == [] and pv.can_commit
    # A ticker that belongs to an instrument with a different ISIN is not accepted.
    with env.factory.begin() as s:
        s.add(
            m.Instrument(
                isin="QZ0000000033",
                ticker="QZONE",
                name="One",
                kind="etf",
                asset_class="equity",
                currency="EUR",
            )
        )
    clash = b"d;t;isin;tk;oc;u;a\n2024-01-01;B;QZ0000000025;QZONE;;1;1\n"
    pv = env.importer.preview(clash, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.unresolved_instruments == [InstrumentKey(isin="QZ0000000025", ticker="QZONE")]
    # A ticker shared by two instruments (other exchanges) is ambiguous.
    with env.factory.begin() as s:
        s.add(
            m.Instrument(
                ticker="QZDUP",
                exchange_mic="XAAA",
                name="D1",
                kind="etf",
                asset_class="equity",
                currency="EUR",
            )
        )
        s.add(
            m.Instrument(
                ticker="QZDUP",
                exchange_mic="XBBB",
                name="D2",
                kind="etf",
                asset_class="equity",
                currency="EUR",
            )
        )
    dup = b"d;t;isin;tk;oc;u;a\n2024-01-01;B;;QZDUP;;1;1\n"
    pv = env.importer.preview(dup, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert len(pv.unresolved_instruments) == 1


def test_new_instrument_is_validated(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, REF_PROFILE)
    pv = env.importer.preview(REF_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    key = InstrumentKey(name="Some Unknown Fund")

    def refused(new: NewInstrument) -> tuple[str, str | None]:
        with pytest.raises(ImportError_) as exc:
            env.importer.resolve(
                pv.batch_id, PreviewDecisions(instrument_aliases={key: new}), ADMIN
            )
        return exc.value.code, exc.value.detail

    assert refused(NewInstrument("x", "QZ0000000026", None, None, "EUR")) == ("E_ISIN", "isin")
    assert refused(NewInstrument("x", "QZ0000000009", None, None, "EUR")) == (
        "E_INSTRUMENT_EXISTS",
        "isin",
    )
    assert refused(NewInstrument("x", None, "bad ticker", None, "EUR")) == ("E_RANGE", "ticker")
    assert refused(NewInstrument("", None, "QZNEW", None, "EUR")) == ("E_RANGE", "name")
    assert refused(NewInstrument("x", None, "QZNEW", None, "eur")) == ("E_CURRENCY", "currency")
    assert refused(NewInstrument("x", None, None, None, "EUR", "fund")) == ("E_REQUIRED", "isin")
    assert refused(NewInstrument("x", None, "QZNEW", None, "EUR", "bogus")) == ("E_RANGE", "kind")  # type: ignore[arg-type]
    ok = NewInstrument("Other", None, None, None, "EUR", "other", "other")
    env.importer.resolve(pv.batch_id, PreviewDecisions(instrument_aliases={key: ok}), ADMIN)


# ------------------------------------------------------------------ pairs


def test_pairs_must_be_valid_and_can_be_revoked(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    pv = env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    key = pv.group_proposals[0].key
    out_ref, [in_ref] = key.single, key.many
    assert isinstance(out_ref, SourceRef) and isinstance(in_ref, SourceRef)
    bad_pair = (SourceRef(1, 2, None), in_ref)  # a purchase is not a transfer
    with pytest.raises(ImportError_) as exc:
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accepted_transfer_pairs=[bad_pair]), ADMIN
        )
    assert exc.value.code == "E_PAIR_TYPES"
    with pytest.raises(ImportError_):  # the same leg twice
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accepted_transfer_pairs=[(out_ref, out_ref)]), ADMIN
        )
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accepted_transfer_pairs=[(out_ref, in_ref)]), ADMIN
    )
    assert pv.accepted_transfer_pairs == [(out_ref, in_ref)] and pv.group_proposals == []
    with pytest.raises(ImportError_):  # a leg cannot be in two pairs
        env.importer.resolve(
            pv.batch_id, PreviewDecisions(accepted_transfer_pairs=[(out_ref, in_ref)]), ADMIN
        )
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(revoked_transfer_pairs=[(out_ref, in_ref)]), ADMIN
    )
    assert pv.accepted_transfer_pairs == [] and [g.key for g in pv.group_proposals] == [key]
    assert (
        env.importer.commit(pv.batch_id, ADMIN).paired_transfers == 0
    )  # proposals alone pair nothing


def test_ambiguous_transfers_are_not_proposed(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    entry = b"2024-02-02;IN;QZ0000000017;Qz Beta Fund;10;6.00;60.00\n"
    buy = b"2024-02-02;BUY;QZ0000000009;Qz Alpha Fund;1;5.00;5.00\n"
    # neither entry is next to the exit, so the order of the rows says nothing
    data = OPS_FILE.replace(entry, buy + entry) + entry.replace(b"02-02", b"02-03")
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.group_proposals == [] and len(pv.group_ambiguous) == 1
    out_ref = pv.group_ambiguous[0].single
    assert len(pv.group_ambiguous[0].options) == 2 and isinstance(out_ref, SourceRef)
    chosen = SourceRef(1, 8, None)
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accepted_transfer_pairs=[(out_ref, chosen)]), ADMIN
    )
    assert pv.accepted_transfer_pairs == [(out_ref, chosen)] and not pv.group_ambiguous


def test_the_order_of_the_file_picks_the_adjacent_entry(env: Env) -> None:
    """SPEC 6.8.4: an exact contiguous block is chosen although another entry also fits."""
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    data = OPS_FILE + b"2024-02-03;IN;QZ0000000017;Qz Beta Fund;10;6.00;60.00\n"
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    [proposal] = pv.group_proposals
    assert proposal.by_row_order and not pv.group_ambiguous
    assert (proposal.key.single, proposal.key.many) == (
        SourceRef(1, 4, None),
        (SourceRef(1, 5, None),),
    )


def test_same_rows_in_a_file_get_an_ordinal(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    row = b"2024-05-01;BUY;QZ0000000009;Qz Alpha Fund;1;5.00;5.00\n"
    data = OPS_FILE + row + row
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.counts["ok"] == 7 and any(i.code == "W_DEDUPE_ORDINAL" for i in pv.issues)
    env.importer.commit(pv.batch_id, ADMIN)
    again = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert again.counts["duplicate"] == 7 and again.counts["ok"] == 0


def test_dedupe_ack_threshold(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    target = ImportTarget(account_id=ids["funds"])
    env.importer.commit(env.importer.preview(OPS_FILE, pid, target, ADMIN).batch_id, ADMIN)
    extra = OPS_FILE + b"2024-05-01;BUY;QZ0000000009;Qz Alpha Fund;1;5.00;5.00\n"
    pv = env.importer.preview(extra, pid, target, ADMIN)
    assert pv.counts == {"ok": 1, "duplicate": 5, "skipped": 0, "ignored": 0, "error": 0}
    assert pv.dedupe_ratio == D("0.8333") and pv.needs_dedupe_ack and not pv.can_commit
    assert any(i.code == "W_DEDUPE_HIGH" for i in pv.issues)
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert (exc.value.code, exc.value.detail) == ("E_BATCH_NOT_READY", "dedupe")
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    assert env.importer.commit(pv.batch_id, ADMIN).movements == 1
    assert count(env, m.Movement) == 6


# ------------------------------------------------------------------ errors and hygiene


def test_unknown_type_stops_with_row_and_field_and_never_logs_the_text(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    secret = "WIRE-TRANSFER-SENTINEL"
    data = OPS_FILE + f"2024-04-01;{secret};QZ0000000009;Qz Alpha Fund;1;5.00;5.00\n".encode()
    with caplog.at_level(logging.DEBUG):
        pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
        with pytest.raises(ImportError_) as exc:
            env.importer.commit(pv.batch_id, ADMIN)
    assert not pv.can_commit and pv.counts["error"] == 1
    issue = next(i for i in pv.issues if i.code == "E_UNKNOWN_TYPE")
    assert (issue.ref.sheet, issue.ref.row, issue.field) == (1, 7, "type")
    assert pv.unknown_type_texts == [secret]  # shown to the user in the preview...
    assert secret not in caplog.text and "SENTINEL" not in caplog.text  # ...never logged
    assert secret not in str(exc.value)
    assert env.leftovers() == []
    assert count(env, m.Movement) == 0
    # The texts are not kept once the batch is closed.
    env.importer.discard(pv.batch_id, ADMIN)
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.DISCARDED and batch.state == "{}"


def test_tmp_is_empty_after_every_failure(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    target = ImportTarget(account_id=ids["funds"])
    with pytest.raises(ImportError_) as e1:  # content that is not a CSV profile's type
        env.importer.preview(b"PK\x03\x04[Content_Types].xml" + b"\0" * 50, pid, target, ADMIN)
    assert e1.value.code == "E_FILE_PROFILE_TYPE"
    with pytest.raises(ImportError_) as e2:
        env.importer.preview(b"<html><table><tr><td>1</td></tr></table></html>", pid, target, ADMIN)
    assert e2.value.code == "E_FILE_PROFILE_TYPE"
    with pytest.raises(ImportError_) as e3:  # header not found
        env.importer.preview(b"nothing;useful\n1;2\n", pid, target, ADMIN)
    assert e3.value.code in {"E_COLUMN_NOT_FOUND", "E_HEADER_NOT_FOUND"}
    with pytest.raises(ImportError_) as e4:  # no account
        env.importer.preview(OPS_FILE, pid, ImportTarget(), ADMIN)
    assert e4.value.code == "E_ACCOUNT_REQUIRED"
    with pytest.raises(ImportError_) as e5:
        env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=999), ADMIN)
    assert e5.value.code == "E_ACCOUNT_NOT_FOUND"
    with pytest.raises(ImportError_):
        env.importer.preview(OPS_FILE, 999, target, ADMIN)
    tight = Importer(env.factory, env.tmp, env.importer._sandbox, today=lambda: TODAY)
    tight._limits = type(tight._limits)(max_bytes=10)
    with pytest.raises(ImportError_) as e6:
        tight.preview(OPS_FILE, pid, target, ADMIN)
    assert e6.value.code == "E_FILE_LIMIT"
    assert env.leftovers() == [] and count(env, m.ImportBatch) == 0


def test_a_tmp_file_passed_in_is_deleted_too(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    tmp = env.tmp.write([OPS_FILE], 10_000)
    assert len(env.leftovers()) == 1
    env.importer.preview(tmp, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert env.leftovers() == []
    tmp = env.tmp.write([OPS_FILE], 10_000)
    with pytest.raises(ImportError_):
        env.importer.preview(tmp, 999, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert env.leftovers() == []


def test_states_and_confirmation_binding(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    pv = env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN, expected_sha256="0" * 64)
    assert exc.value.code == "E_FILE_HASH_MISMATCH"
    with pytest.raises(ImportError_) as missing:
        env.importer.commit(999, ADMIN)
    assert missing.value.code == "E_BATCH_NOT_FOUND"
    with pytest.raises(ImportError_) as early:
        env.importer.rollback(pv.batch_id, ADMIN)  # still a preview
    assert early.value.code == "E_BATCH_STATE"
    env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    for call in (
        lambda: env.importer.commit(pv.batch_id, ADMIN),
        lambda: env.importer.discard(pv.batch_id, ADMIN),
        lambda: env.importer.resolve(pv.batch_id, PreviewDecisions(), ADMIN),
        lambda: env.importer.get_preview(pv.batch_id, ADMIN),
    ):
        with pytest.raises(ImportError_) as exc2:
            call()
        assert exc2.value.code == "E_BATCH_STATE"
    env.importer.rollback(pv.batch_id, ADMIN)
    with pytest.raises(ImportError_):
        env.importer.rollback(pv.batch_id, ADMIN)


def test_previews_expire_after_24_hours(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    old = env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    new = env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    with env.factory.begin() as s:
        batch = s.get(m.ImportBatch, old.batch_id)
        assert batch is not None
        batch.created_at = "2024-01-01T00:00:00.000Z"
    assert env.importer.expire_previews() == 1
    with env.factory() as s:
        first, second = s.get(m.ImportBatch, old.batch_id), s.get(m.ImportBatch, new.batch_id)
        assert first is not None and first.status is m.BatchStatus.EXPIRED
        assert second is not None and second.status is m.BatchStatus.PREVIEW
    assert env.importer.get_preview(new.batch_id, ADMIN).counts["ok"] == 5


def test_audit_cache_and_logs_of_commit_and_rollback(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    with env.factory.begin() as s:
        s.add(m.DailyAccountValue(account_id=ids["funds"], on_date=date(2024, 2, 1),
                                  value_base=D("1"), cost_base=D("1"), flags=0))  # fmt: skip
    with caplog.at_level(logging.DEBUG):
        pv = env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
        env.importer.commit(pv.batch_id, ADMIN)
        assert count(env, m.DailyAccountValue) == 0  # invalidated from the earliest date
        with env.factory.begin() as s:
            s.add(m.DailyAccountValue(account_id=ids["funds"], on_date=date(2024, 2, 1),
                                      value_base=D("1"), cost_base=D("1"), flags=0))  # fmt: skip
        env.importer.rollback(pv.batch_id, ADMIN)
    assert count(env, m.DailyAccountValue) == 0
    with env.factory() as s:
        audit = list(s.scalars(select(m.AuditLog).where(m.AuditLog.object_type == "import_batch")))
    actions = [a.action for a in audit]
    assert "import.commit" in actions and "import.rollback" in actions
    detail = next(a.detail for a in audit if a.action == "import.commit")
    assert detail is not None and '"movements":5' in detail  # counts only
    for text in ("Alpha", "QZ0000000009", "ops.csv", "50.00"):
        assert text not in caplog.text
        assert all(text not in (a.detail or "") for a in audit)


# ------------------------------------------------------------------ proposals and sandbox


def test_profiles_are_proposed_only_when_verified_and_matching(env: Env) -> None:
    seed(env)
    good = add_profile(env, OPS_PROFILE)
    add_profile(
        env, OPS_PROFILE.replace("Invented fund operations", "Unverified twin"), verified=False
    )
    add_profile(
        env,
        OPS_PROFILE.replace("Invented fund operations", "Other headers").replace(
            '"Net amount"]', '"Missing"]'
        ),
    )
    from tests.imports.test_service_kinds import CASH_PROFILE

    add_profile(env, CASH_PROFILE)  # a cash statement profile does not match an operations file
    proposed = env.importer.propose_profiles(OPS_FILE, ADMIN)
    assert [p.profile_id for p in proposed] == [good]
    assert proposed[0].kind == "transactions" and len(proposed[0].sha256) == 64
    assert env.leftovers() == []
    assert env.importer.propose_profiles(b"unrelated;text\n1;2\n", ADMIN) == []
    assert env.importer.propose_profiles(b"<client><x/></client>", ADMIN) == []
    with pytest.raises(PermissionError):
        env.importer.propose_profiles(
            OPS_FILE, type(ADMIN)("user", "9", type(ADMIN.role)("viewer"))
        )


def test_preview_with_the_real_sandbox(env: Env) -> None:
    """One end-to-end run through the child process (spawn): the rest use the in-process reader."""
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    real = Importer(env.factory, env.tmp, ReaderSandbox(env.tmp_dir), today=lambda: TODAY)
    pv = real.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert pv.counts["ok"] == 5 and pv.can_commit and env.leftovers() == []
    assert real.propose_profiles(OPS_FILE, ADMIN)[0].profile_id == pid


def test_an_edited_profile_row_is_not_used(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    with env.factory.begin() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        row.yaml = row.yaml.replace("BUY", "PURCHASE")  # edited without verification
    with pytest.raises(ImportError_) as exc:
        env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"


def test_a_failure_in_the_middle_of_the_commit_leaves_nothing(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.imports.test_service_kinds import HOLDINGS, POSITIONS_PROFILE

    ids = seed(env)
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["funds"], as_of=date(2024, 3, 1))
    pv = env.importer.preview(HOLDINGS, pid, target, ADMIN)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr("app.imports.service.write_price", boom)
    with pytest.raises(RuntimeError):
        env.importer.commit(pv.batch_id, ADMIN)
    assert count(env, m.PositionSnapshot) == 0 and count(env, m.DeclaredPosition) == 0
    assert count(env, m.Price) == 0
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.PREVIEW
    assert count(env, m.ImportRow) > 0  # still previewable, and retryable
    monkeypatch.undo()
    assert env.importer.commit(pv.batch_id, ADMIN).positions == 3


def test_two_previews_of_the_same_file_commit_once(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    target = ImportTarget(account_id=ids["funds"])
    first = env.importer.preview(OPS_FILE, pid, target, ADMIN)
    second = env.importer.preview(OPS_FILE, pid, target, ADMIN)
    env.importer.commit(first.batch_id, ADMIN)
    with pytest.raises(ImportError_) as exc:  # the duplicates are found again at commit time
        env.importer.commit(second.batch_id, ADMIN)
    assert exc.value.code == "E_BATCH_NOT_READY"
    assert count(env, m.Movement) == 5


def test_a_new_instrument_is_proposed_in_the_currency_of_its_rows(env: Env) -> None:
    ids = seed(env)
    profile = REF_PROFILE.replace('  amount: "Total"\n', '  amount: "Total"\n  currency: "Ccy"\n')
    profile = profile.replace("multi-account operations", "operations with currency")
    pid = add_profile(env, profile)
    data = b"When;Portfolio;Op;Qty;Fund name;Total;Ccy\n2024-01-10;P-1;B;10;Qz Dollar Fund;50;USD\n"
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN)
    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(account_aliases={"P-1": ids["funds"]}), ADMIN
    )
    assert pv.unresolved_instruments == [InstrumentKey(name="Qz Dollar Fund")]
    assert pv.unresolved_currencies == ["USD"]
