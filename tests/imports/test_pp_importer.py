"""PortfolioPerformanceImporter: preview, commit, discard and rollback (SPEC 6.1, 8.2)."""

from __future__ import annotations

import dataclasses
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.imports.pp.importer import MAX_UPLOAD_BYTES, PP_LIMITS, PortfolioPerformanceImporter
from app.imports.pp.types import PpAccountMapping, PpMapping
from app.imports.sandbox import ReaderSandbox
from app.imports.types import (
    FileLimitExceeded,
    ImportError_,
    NewInstitution,
    NewInstrument,
    SourceRef,
)
from tests.imports.pp_support import (
    ADMIN,
    VIEWER,
    Doc,
    PpEnv,
    default_mapping,
)

pytest_plugins = ["tests.imports.pp_fixtures"]


def count(env: PpEnv, model: type) -> int:
    with env.factory() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)


def small_doc() -> Doc:
    doc = Doc()
    sec = doc.security(
        "Fondo QZ Uno",
        isin="QZ0000000009",
        ticker="QZONE",
        prices=(("2024-01-02", 1_000_000_000), ("2024-01-03", 1_010_000_000)),
    )
    cash = doc.account("Caja QZ")
    port = doc.portfolio("Cartera QZ", cash)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.trade(
        port,
        cash,
        sec,
        "BUY",
        "2024-01-02T10:30",
        10_100,
        1_000_000_000,
        units=(doc.unit("FEE", "EUR", 100),),
    )
    other = doc.account("Caja 2")
    doc.transfer(
        "account-transfer", cash, other, "2024-01-03T10:00", "2024-01-04T10:00", 5000, 5000
    )
    return doc


def test_preview_describes_the_file_and_stores_a_batch(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    assert preview.format_version == 70 and preview.can_commit and preview.issues == []
    assert [
        (a.pp_key, a.kind, a.name, a.currency, a.reference_account_key) for a in preview.accounts
    ] == [
        ("account:1", "cash", "Caja QZ", "EUR", None),
        ("account:2", "cash", "Caja 2", "EUR", None),
        ("portfolio:1", "portfolio", "Cartera QZ", "EUR", "account:1"),
    ]
    sec = preview.securities[0]
    assert (sec.pp_key, sec.name, sec.isin, sec.ticker, sec.currency, sec.price_count) == (
        "security:1",
        "Fondo QZ Uno",
        "QZ0000000009",
        "QZONE",
        "EUR",
        2,
    )
    assert preview.counts["contribution"] == 1 and preview.counts["buy"] == 1
    assert preview.counts["transfer_in"] == 1 and preview.counts["transfer_out"] == 1
    assert preview.counts["prices"] == 2 and preview.deliveries == []
    with pp_env.factory() as s:
        batch = s.get(m.ImportBatch, preview.batch_id)
        assert batch is not None
        assert batch.source is m.BatchSource.PORTFOLIO_PERFORMANCE
        assert batch.status is m.BatchStatus.PREVIEW and batch.kind is m.BatchKind.PORTFOLIO
        assert batch.file_name == "portfolio-performance.xml" and len(batch.file_sha256) == 64
    assert count(pp_env, m.Movement) == 0 and count(pp_env, m.Account) == 0
    assert pp_env.tmp_dir.exists() and list(pp_env.tmp_dir.iterdir()) == []


def test_preview_requires_an_admin(pp_env: PpEnv) -> None:
    tmp = pp_env.upload(small_doc().bytes())
    with pytest.raises(PermissionError):
        pp_env.importer.preview(tmp, VIEWER)
    assert list(pp_env.tmp_dir.iterdir()) == []  # the file is deleted even when refused


@pytest.mark.parametrize(
    ("data", "code", "detail"),
    [
        (b"PORTFOLIO" + b"\x00" * 100, "E_PP_FORMAT", "encrypted"),
        (b"a;b\n1;2\n", "E_PP_FORMAT", "not_pp"),
        (b"<html><table><tr><td>x</td></tr></table></html>", "E_PP_FORMAT", "not_pp"),
        (b"PK\x03\x04" + b"\x00" * 100, "E_PP_FORMAT", "not_pp"),
        (b"\x00\x01\x02", "E_PP_FORMAT", "not_pp"),
        (Doc(version=71).bytes(), "E_PP_VERSION", None),
        (b"<client><version>70</version>", "E_PP_FORMAT", "xml"),
    ],
)
def test_preview_refuses_other_files(
    pp_env: PpEnv, data: bytes, code: str, detail: str | None
) -> None:
    with pytest.raises(ImportError_) as caught:
        pp_env.preview(data)
    assert caught.value.code == code
    if detail is not None:
        assert caught.value.detail == detail
    assert count(pp_env, m.ImportBatch) == 0
    assert list(pp_env.tmp_dir.iterdir()) == []


def test_upload_limit_is_50_mib(pp_env: PpEnv) -> None:
    assert MAX_UPLOAD_BYTES == 50 * 2**20 == PP_LIMITS.max_bytes
    tmp = pp_env.upload(small_doc().bytes())
    with pytest.raises(FileLimitExceeded):
        pp_env.importer.preview(dataclasses.replace(tmp, size=MAX_UPLOAD_BYTES + 1), ADMIN)
    assert list(pp_env.tmp_dir.iterdir()) == []


def test_commit_writes_everything_in_one_transaction(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    result = pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    assert (
        result.status,
        result.movements,
        result.prices,
        result.created_instruments,
        result.paired_transfers,
        result.positions,
    ) == ("committed", 4, 2, 1, 1, 0)
    assert result.earliest_date == date(2024, 1, 1)
    with pp_env.factory() as s:
        accounts = {a.name: a for a in s.scalars(select(m.Account))}
        assert set(accounts) == {"Caja QZ", "Caja 2", "Cartera QZ"}
        cash, port = accounts["Caja QZ"], accounts["Cartera QZ"]
        assert cash.cash_tracking and cash.settlement_account_id is None
        assert cash.type is m.AccountType.CURRENT and cash.counts_as_liquidity
        assert not port.cash_tracking and port.settlement_account_id == cash.id
        assert port.type is m.AccountType.BROKERAGE and port.currency == "EUR"
        assert result.affected_accounts == frozenset(a.id for a in accounts.values())
        buy = s.scalar(select(m.Movement).where(m.Movement.type == m.MovementType.BUY))
        assert buy is not None
        assert (buy.account_id, buy.units, buy.price, buy.amount, buy.fee, buy.currency) == (
            port.id,
            Decimal(10),
            Decimal(10),
            Decimal("-101"),
            Decimal(1),
            "EUR",
        )
        assert buy.amount_base == Decimal("-101") and buy.cash_account_id is None
        assert buy.trade_date == date(2024, 1, 2) and buy.dedupe_key is not None
        assert buy.import_batch_id == preview.batch_id
        assert buy.origin is m.MovementOrigin.PORTFOLIO_PERFORMANCE
        batch = s.get(m.ImportBatch, preview.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.COMMITTED
        assert batch.committed_at is not None
        instrument = s.scalar(select(m.Instrument))
        assert instrument is not None and (instrument.isin, instrument.ticker) == (
            "QZ0000000009",
            "QZONE",
        )
        prices = list(s.scalars(select(m.Price).order_by(m.Price.on_date)))
        assert [(p.on_date, p.price, p.source, p.import_batch_id) for p in prices] == [
            (date(2024, 1, 2), Decimal(10), m.PriceSourceKind.IMPORT, preview.batch_id),
            (date(2024, 1, 3), Decimal("10.1"), m.PriceSourceKind.IMPORT, preview.batch_id),
        ]
        audit = s.scalar(select(m.AuditLog).where(m.AuditLog.action == "import.commit"))
        assert audit is not None and "Caja" not in (audit.detail or "")
    assert count(pp_env, m.ImportRow) == 0


def test_commit_twice_and_import_twice(pp_env: PpEnv) -> None:
    data = small_doc().bytes()
    first = pp_env.preview(data)
    pp_env.importer.commit(first.batch_id, default_mapping(first), ADMIN)
    with pytest.raises(ImportError_) as again:
        pp_env.importer.commit(first.batch_id, default_mapping(first), ADMIN)
    assert again.value.code == "E_BATCH_STATE"
    second = pp_env.preview(data)  # same file, same names: nothing is written twice
    before = (count(pp_env, m.Movement), count(pp_env, m.Account), count(pp_env, m.Price))
    with pytest.raises(ImportError_) as clash:
        pp_env.importer.commit(second.batch_id, default_mapping(second), ADMIN)
    assert clash.value.code == "E_NAME_CONFLICT"
    assert before == (count(pp_env, m.Movement), count(pp_env, m.Account), count(pp_env, m.Price))
    with pp_env.factory() as s:
        batch = s.get(m.ImportBatch, second.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.PREVIEW


def test_a_batch_with_errors_cannot_be_committed(pp_env: PpEnv) -> None:
    doc = small_doc()
    doc.cash(doc.accounts.children[0], "WHATEVER", "2024-01-02", 100)
    preview = pp_env.preview(doc.bytes())
    assert not preview.can_commit
    assert [(i.ref, i.code, i.field) for i in preview.issues] == [
        (SourceRef(4, 4), "E_PP_TYPE", "type")
    ]
    with pp_env.factory() as s:
        row = s.get(m.ImportRow, (preview.batch_id, 4, 4))
        assert row is not None and row.status is m.RowStatus.ERROR
        assert (row.error_code, row.error_field) == ("E_PP_TYPE", "type")
    with pytest.raises(ImportError_) as caught:
        pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    assert caught.value.code == "E_BATCH_HAS_ERRORS"
    assert count(pp_env, m.Movement) == 0


def test_the_mapping_must_be_complete_and_consistent(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    good = default_mapping(preview)

    def fails(mapping: PpMapping, code: str) -> None:
        with pytest.raises(ImportError_) as caught:
            pp_env.importer.commit(preview.batch_id, mapping, ADMIN)
        assert caught.value.code == code
        assert count(pp_env, m.Account) == 0 and count(pp_env, m.Institution) == 0

    fails(
        dataclasses.replace(
            good, accounts={k: v for k, v in good.accounts.items() if k != "portfolio:1"}
        ),
        "E_MAPPING_ACCOUNT",
    )
    fails(dataclasses.replace(good, securities={}), "E_MAPPING_SECURITY")
    inst = NewInstitution("X")
    fails(
        dataclasses.replace(
            good, accounts={**good.accounts, "account:1": PpAccountMapping(inst, "nonsense", {})}
        ),
        "E_MAPPING_ACCOUNT_TYPE",
    )
    fails(
        dataclasses.replace(
            good, accounts={**good.accounts, "account:1": PpAccountMapping(inst, "brokerage", {})}
        ),
        "E_MAPPING_ACCOUNT_TYPE",
    )  # a cash account is not a portfolio
    fails(
        dataclasses.replace(
            good, accounts={**good.accounts, "portfolio:1": PpAccountMapping(inst, "current", {})}
        ),
        "E_MAPPING_ACCOUNT_TYPE",
    )
    fails(
        dataclasses.replace(
            good,
            accounts={
                **good.accounts,
                "account:1": PpAccountMapping(inst, "current", {1: Decimal(60)}),
            },
        ),
        "E_MAPPING_HOLDERS",
    )
    fails(
        dataclasses.replace(
            good, accounts={**good.accounts, "account:1": PpAccountMapping(99, "current", {})}
        ),
        "E_MAPPING_INSTITUTION",
    )


def test_holders_existing_institution_and_existing_instrument(pp_env: PpEnv) -> None:
    with pp_env.factory.begin() as s:
        inst = m.Institution(name="Banco Previo")
        h1 = m.Holder(display_name="Titular Uno", sensor_slug="uno")
        h2 = m.Holder(display_name="Titular Dos", sensor_slug="dos")
        existing = m.Instrument(
            isin="QZ0000000009", name="Ya existe", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add_all([inst, h1, h2, existing])
        s.flush()
        inst_id, holders, instrument_id = inst.id, (h1.id, h2.id), existing.id
        s.add(
            m.Price(
                instrument_id=instrument_id,
                on_date=date(2024, 1, 2),
                price=Decimal("9.5"),
                currency="EUR",
                source=m.PriceSourceKind.MANUAL,
            )
        )
    preview = pp_env.preview(small_doc().bytes())
    mapping = default_mapping(preview)
    mapping = dataclasses.replace(
        mapping,
        accounts={
            k: PpAccountMapping(
                inst_id, v.account_type, {holders[0]: Decimal(50), holders[1]: Decimal(50)}
            )
            for k, v in mapping.accounts.items()
        },
        securities={"security:1": instrument_id},
    )
    result = pp_env.importer.commit(preview.batch_id, mapping, ADMIN)
    assert result.created_instruments == 0 and result.prices == 1  # the manual price is kept
    with pp_env.factory() as s:
        assert count(pp_env, m.Institution) == 1
        assert count(pp_env, m.AccountHolder) == 6
        manual = s.scalar(select(m.Price).where(m.Price.on_date == date(2024, 1, 2)))
        assert manual is not None and manual.source is m.PriceSourceKind.MANUAL
        assert manual.price == Decimal("9.5")


def test_instrument_conflicts(pp_env: PpEnv) -> None:
    with pp_env.factory.begin() as s:
        existing = m.Instrument(
            isin="QZ0000000009", name="Ya existe", kind="fund", asset_class="equity", currency="USD"
        )
        s.add(existing)
        s.flush()
        instrument_id = existing.id
    preview = pp_env.preview(small_doc().bytes())
    good = default_mapping(preview)
    with pytest.raises(ImportError_) as same_isin:
        pp_env.importer.commit(preview.batch_id, good, ADMIN)
    assert same_isin.value.code == "E_INSTRUMENT_EXISTS"
    with pytest.raises(ImportError_) as currency:
        pp_env.importer.commit(
            preview.batch_id,
            dataclasses.replace(good, securities={"security:1": instrument_id}),
            ADMIN,
        )
    assert currency.value.code == "E_INSTRUMENT_CURRENCY"
    with pytest.raises(ImportError_) as missing:
        pp_env.importer.commit(
            preview.batch_id, dataclasses.replace(good, securities={"security:1": 4242}), ADMIN
        )
    assert missing.value.code == "E_MAPPING_SECURITY"
    assert count(pp_env, m.Movement) == 0 and count(pp_env, m.Account) == 0


def test_new_instrument_kind_and_asset_class_come_from_the_mapping(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    mapping = default_mapping(preview)
    mapping = dataclasses.replace(
        mapping,
        securities={
            "security:1": NewInstrument(
                name="Fondo QZ Uno",
                isin="QZ0000000009",
                ticker=None,
                other_code=None,
                currency="EUR",
                kind="fund",
                asset_class="equity",
            )
        },
    )
    pp_env.importer.commit(preview.batch_id, mapping, ADMIN)
    with pp_env.factory() as s:
        instrument = s.scalar(select(m.Instrument))
        assert instrument is not None and (instrument.kind, instrument.asset_class) == (
            "fund",
            "equity",
        )


def test_deliveries_need_a_decision(pp_env: PpEnv) -> None:
    doc = Doc()
    cash = doc.account("Caja")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", cash)
    doc.delivery(port, sec, "DELIVERY_INBOUND", "2024-01-02", 5050, 500_000_000)
    doc.delivery(port, sec, "DELIVERY_OUTBOUND", "2024-02-02", 2000, 100_000_000)
    preview = pp_env.preview(doc.bytes())
    assert preview.deliveries == [SourceRef(4, 1), SourceRef(4, 2)]
    with pytest.raises(ImportError_) as caught:
        pp_env.importer.commit(
            preview.batch_id, dataclasses.replace(default_mapping(preview), deliveries={}), ADMIN
        )
    assert caught.value.code == "E_PP_DELIVERY_UNDECIDED"
    mapping = default_mapping(
        preview, deliveries={SourceRef(4, 1): "transfer", SourceRef(4, 2): "adjustment"}
    )
    pp_env.importer.commit(preview.batch_id, mapping, ADMIN)
    with pp_env.factory() as s:
        rows = list(s.scalars(select(m.Movement).order_by(m.Movement.trade_date)))
        assert [
            (r.type, r.units, r.amount, r.cost_override, r.transfer_peer_id, r.description)
            for r in rows
        ] == [
            (m.MovementType.TRANSFER_IN, Decimal(5), Decimal(0), Decimal("50.5"), None, None),
            (
                m.MovementType.ADJUSTMENT,
                Decimal(-1),
                Decimal(0),
                None,
                None,
                "Portfolio Performance",
            ),
        ]


def test_trade_booked_to_another_cash_account(pp_env: PpEnv) -> None:
    doc = Doc()
    main, other = doc.account("Principal"), doc.account("Otra")
    sec = doc.security("Fondo", isin="QZ0000000009")
    port = doc.portfolio("Cartera", main)
    doc.trade(port, other, sec, "BUY", "2024-01-02", 5000, 100_000_000)
    preview = pp_env.preview(doc.bytes())
    pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    with pp_env.factory() as s:
        ids = {a.name: a.id for a in s.scalars(select(m.Account))}
        movement = s.scalar(select(m.Movement))
        assert movement is not None
        assert (movement.account_id, movement.cash_account_id) == (ids["Cartera"], ids["Otra"])


def test_foreign_currency_movements_keep_the_account_currency(pp_env: PpEnv) -> None:
    doc = Doc(base="EUR")
    cash = doc.account("Caja USD", "USD")
    sec = doc.security("Acción USD", "USD", isin="QZ0000000017")
    port = doc.portfolio("Cartera USD", cash)
    doc.trade(port, cash, sec, "BUY", "2024-01-02", 9000, 1_000_000_000, currency="USD")
    preview = pp_env.preview(doc.bytes())
    pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    with pp_env.factory() as s:
        movement = s.scalar(select(m.Movement))
        assert movement is not None
        assert (movement.currency, movement.amount, movement.amount_base, movement.price) == (
            "USD",
            Decimal("-90"),
            None,
            Decimal(9),
        )
        account = s.scalar(select(m.Account).where(m.Account.name == "Cartera USD"))
        assert account is not None and account.currency == "USD"


def test_rollback_and_discard(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    pp_env.importer.rollback(preview.batch_id, ADMIN)
    assert count(pp_env, m.Movement) == 0 and count(pp_env, m.Price) == 0
    # The empty accounts and the institution the batch created go; the instrument stays.
    assert count(pp_env, m.Account) == 0 and count(pp_env, m.Institution) == 0
    assert count(pp_env, m.Instrument) == 1
    with pp_env.factory() as s:
        batch = s.get(m.ImportBatch, preview.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.ROLLED_BACK
        assert (
            s.scalar(select(m.AuditLog).where(m.AuditLog.action == "import.rollback")) is not None
        )
    with pytest.raises(ImportError_) as twice:
        pp_env.importer.rollback(preview.batch_id, ADMIN)
    assert twice.value.code == "E_BATCH_STATE"
    other = pp_env.preview(small_doc().bytes())
    pp_env.importer.discard(other.batch_id, ADMIN)
    assert count(pp_env, m.ImportRow) == 0
    with pytest.raises(ImportError_):
        pp_env.importer.commit(other.batch_id, default_mapping(other), ADMIN)
    with pytest.raises(PermissionError):
        pp_env.importer.rollback(other.batch_id, VIEWER)
    with pytest.raises(ImportError_) as unknown:
        pp_env.importer.discard(9999, ADMIN)
    assert unknown.value.code == "E_BATCH_NOT_FOUND"


def test_batches_of_other_sources_are_not_touched(pp_env: PpEnv) -> None:
    with pp_env.factory.begin() as s:
        batch = m.ImportBatch(
            source=m.BatchSource.PRICE_CSV,
            kind=m.BatchKind.PRICES,
            file_sha256="0" * 64,
            file_name="x.csv",
            file_size=1,
            status=m.BatchStatus.PREVIEW,
            counts="{}",
            created_by="user:1",
        )
        s.add(batch)
        s.flush()
        batch_id = batch.id
    preview = pp_env.preview(small_doc().bytes())
    with pytest.raises(ImportError_) as caught:
        pp_env.importer.commit(batch_id, default_mapping(preview), ADMIN)
    assert caught.value.code == "E_BATCH_NOT_FOUND"


def test_logs_carry_codes_and_counts_only(pp_env: PpEnv, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="caudal"):
        preview = pp_env.preview(small_doc().bytes())
        pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
        with pytest.raises(ImportError_):
            pp_env.preview(Doc(version=99).bytes())
    text = " ".join(
        f"{r.getMessage()} {json.dumps(getattr(r, 'fields', {}), default=str)}"
        for r in caplog.records
    )
    for secret in ("Caja", "Cartera", "Fondo", "QZ0000000009", "101", "100000"):
        assert secret not in text
    assert "import.pp_commit" in text and "import.pp_preview_failed" in text


def test_real_sandbox_process(tmp_path: Path) -> None:
    """The same preview through the spawned, limited child process."""
    from tests.imports.pp_support import make_pp_env

    gen = make_pp_env(tmp_path / "env")
    env = next(gen)
    try:
        importer = PortfolioPerformanceImporter(env.factory, env.tmp, ReaderSandbox(env.tmp_dir))
        preview = importer.preview(env.upload(small_doc().bytes()), ADMIN)
        assert preview.can_commit and preview.counts["buy"] == 1
        hostile = Doc()
        a = hostile.securities.add("security")
        a.target = a
        with pytest.raises(ImportError_) as caught:
            importer.preview(env.upload(hostile.bytes()), ADMIN)
        assert (caught.value.code, caught.value.detail) == ("E_PP_FORMAT", "ref_cycle")
        bomb = b'<!DOCTYPE client [<!ENTITY a "x">]><client>&a;</client>'
        with pytest.raises(ImportError_) as forbidden:  # not even sniffed as a PP file
            importer.preview(env.upload(bomb), ADMIN)
        assert (forbidden.value.code, forbidden.value.detail) == ("E_PP_FORMAT", "not_pp")
        deep = b"<client>" + b"<a>" * 70 + b"</a>" * 70 + b"</client>"
        with pytest.raises(FileLimitExceeded) as limit:
            importer.preview(env.upload(deep), ADMIN)
        assert (limit.value.code, limit.value.detail) == ("E_FILE_LIMIT", "depth")
        assert list(env.tmp_dir.iterdir()) == []
    finally:
        gen.close()


def test_pair_ids_and_idempotent_dedupe_keys(pp_env: PpEnv) -> None:
    preview = pp_env.preview(small_doc().bytes())
    pp_env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    with pp_env.factory() as s:
        keys = [k for (k,) in s.execute(select(m.Movement.dedupe_key))]
        assert len(keys) == len(set(keys)) == 4 and all(k and len(k) == 64 for k in keys)
