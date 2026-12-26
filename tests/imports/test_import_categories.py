"""Categories in the import flow: proposals, overrides, commit and minimization (phase 4b 5b, 6)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.cashflow.categories import Categories, RuleInput
from app.db import models as m
from app.imports import categorize_rows
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions, SourceRef
from tests.imports.cashflow_support import category_ids
from tests.imports.service_support import ADMIN, VIEWER, Env, add_profile
from tests.imports.test_personal import make_iban

REPO = Path(__file__).resolve().parents[2]
CARD_PROFILE = (REPO / "demo" / "profiles" / "tarjeta_credito_csv.yaml").read_text("utf-8")
IBAN = make_iban("ES", "0" * 19 + "7")  # invented, valid check digits; built at run time
IBAN_SPACED = " ".join(IBAN[i : i + 4] for i in range(0, len(IBAN), 4))

HEADER = "Fecha,Referencia,Operación,Concepto,Comercio,Importe,Saldo\n"
ROWS = [
    "04/01/2021,R-1,COMPRA,Cuota streaming ficticia,Streaming Ficticio SL,-9.99,-249.99",
    f"06/01/2021,R-2,COMPRA,Pago a {IBAN_SPACED} ficticio,{IBAN},-20.00,-269.99",
    "10/01/2021,R-3,DEVOLUCION,Devolucion cuota,Streaming Ficticio SL,5.00,-264.99",
    "25/01/2021,R-4,LIQUIDACION,Liquidacion mensual,,264.99,0.00",
]
CSV = (HEADER + "\n".join(ROWS) + "\n").encode()


@pytest.fixture
def world(env: Env) -> dict[str, int]:
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        card = m.Account(
            institution_id=inst.id, name="Card", type=m.AccountType.CREDIT_CARD, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        plain = m.Account(
            institution_id=inst.id, name="Plain", type=m.AccountType.BROKERAGE, currency="EUR",
            cash_tracking=True, counts_as_liquidity=False,
        )  # fmt: skip
        s.add_all([card, plain])
        s.flush()
        ids = {"card": card.id, "plain": plain.id}
    ids["profile"] = add_profile(env, CARD_PROFILE)
    return ids


@pytest.fixture
def cats(env: Env) -> dict[str, int]:
    return category_ids(env.factory)


def preview(env: Env, world: dict[str, int], account: str = "card") -> int:
    pv = env.importer.preview(
        CSV, world["profile"], ImportTarget(account_id=world[account]), ADMIN, file_name="x.csv"
    )
    return pv.batch_id


def rules(env: Env, world: dict[str, int], cats: dict[str, int]) -> tuple[int, int]:
    svc = Categories(env.factory)
    subs = svc.create_rule(
        RuleInput(
            "counterparty", "equals", "Streaming Ficticio SL", cats["expense.leisure.subscriptions"]
        ),
        ADMIN,
    )
    other = svc.create_rule(
        RuleInput("description", "starts_with", "devolucion", cats["income.refunds"], sign="positive",
                  account_id=world["card"], priority=5),
        ADMIN,
    )  # fmt: skip
    return subs, other


def test_the_preview_proposes_by_rule_and_commit_stores_it(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    subs, other = rules(env, world, cats)
    batch = preview(env, world)
    pv = env.importer.get_preview(batch, ADMIN)
    assert (pv.categorizable, pv.uncategorized) == (3, 1)  # the settlement is a transfer
    assert dict(pv.category_totals) == {
        (cats["expense.leisure.subscriptions"], "EUR"): Decimal("-9.99"),
        (cats["income.refunds"], "EUR"): Decimal("5.00"),
        (None, "EUR"): Decimal("-20.00"),
    }
    rows = env.importer.preview_rows(batch, ADMIN)
    assert [(r.trade_date.day, r.category.source, r.category.rule_id) for r in rows] == [
        (4, "rule", subs), (6, None, None), (10, "rule", other),
    ]  # fmt: skip
    result = env.importer.commit(batch, ADMIN, expected_sha256=pv.file_sha256)
    assert result.movements == 5  # four rows and the opening balance
    with env.factory() as s:
        stored = {
            mv.external_id: mv
            for mv in s.scalars(select(m.Movement).where(m.Movement.external_id.is_not(None)))
        }
    assert stored["R-1"].category_id == cats["expense.leisure.subscriptions"]
    assert stored["R-1"].category_source is m.CategorySource.RULE
    assert stored["R-1"].category_rule_id == subs
    assert stored["R-2"].category_id is None
    assert stored["R-2"].category_source is None
    assert stored["R-3"].category_rule_id == other
    assert stored["R-4"].category_id is None  # a transfer is never categorized


def test_an_override_is_stored_as_manual_and_later_answers_replace_earlier_ones(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    rules(env, world, cats)
    batch = preview(env, world)
    first = env.importer.preview_rows(batch, ADMIN)
    r1, r2, r3 = (r.ref for r in first)
    env.importer.resolve(
        batch, PreviewDecisions(category_overrides={r1: cats["expense.health"], r2: None}), ADMIN
    )
    env.importer.resolve(
        batch, PreviewDecisions(category_overrides={r2: cats["expense.shopping"]}), ADMIN
    )
    rows = {r.ref: r.category for r in env.importer.preview_rows(batch, ADMIN)}
    assert (rows[r1].source, rows[r1].category_id, rows[r1].rule_id) == (
        "manual", cats["expense.health"], None,
    )  # fmt: skip
    assert rows[r2].category_id == cats["expense.shopping"]
    assert rows[r3].source == "rule"
    pv = env.importer.get_preview(batch, ADMIN)
    assert pv.uncategorized == 0
    # a manual removal beats the rule and counts as uncategorized
    pv = env.importer.resolve(batch, PreviewDecisions(category_overrides={r3: None}), ADMIN)
    assert pv.uncategorized == 1
    env.importer.commit(batch, ADMIN)
    with env.factory() as s:
        stored = {
            mv.external_id: mv
            for mv in s.scalars(select(m.Movement).where(m.Movement.external_id.is_not(None)))
        }
    assert stored["R-1"].category_source is m.CategorySource.MANUAL
    assert stored["R-1"].category_rule_id is None
    assert stored["R-2"].category_id == cats["expense.shopping"]
    assert (stored["R-3"].category_id, stored["R-3"].category_source) == (
        None,
        m.CategorySource.MANUAL,
    )


def test_overrides_are_validated_and_ignored_where_a_row_is_not_categorizable(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    batch = preview(env, world)
    rows = env.importer.preview_rows(batch, ADMIN)
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(
            batch, PreviewDecisions(category_overrides={rows[0].ref: 99999}), ADMIN
        )
    assert err.value.code == "E_CATEGORY_NOT_FOUND"
    svc = Categories(env.factory)
    spare = svc.create_category("Temporal", ADMIN, kind="expense")
    svc.archive_category(spare, ADMIN)
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(
            batch, PreviewDecisions(category_overrides={rows[0].ref: spare}), ADMIN
        )
    assert err.value.code == "E_CATEGORY_ARCHIVED"
    # the settlement row (a transfer) takes no category: its override has no effect
    pv = env.importer.resolve(
        batch,
        PreviewDecisions(category_overrides={SourceRef(1, 5, None): cats["expense.health"]}),
        ADMIN,
    )
    assert pv.categorizable == 3
    # a category archived after the override makes the commit refuse it (and write nothing)
    live = svc.create_category("Efimera", ADMIN, kind="expense")
    env.importer.resolve(batch, PreviewDecisions(category_overrides={rows[0].ref: live}), ADMIN)
    svc.archive_category(live, ADMIN)
    with pytest.raises(ImportError_) as err:
        env.importer.commit(batch, ADMIN)
    assert err.value.code == "E_CATEGORY_ARCHIVED"
    with env.factory() as s:
        assert s.scalars(select(m.Movement)).first() is None
    assert env.importer.get_preview(batch, ADMIN).categorizable == 3  # the preview still works


def test_accounts_without_track_cashflow_get_no_category(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    rules(env, world, cats)
    batch = preview(env, world, "plain")  # a brokerage account: track_cashflow = 0
    pv = env.importer.get_preview(batch, ADMIN)
    assert (pv.categorizable, pv.uncategorized, dict(pv.category_totals)) == (0, 0, {})
    assert env.importer.preview_rows(batch, ADMIN) == []
    env.importer.commit(batch, ADMIN)
    with env.factory() as s:
        assert all(mv.category_id is None for mv in s.scalars(select(m.Movement)))


def test_inactive_rules_do_not_propose(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    subs, _other = rules(env, world, cats)
    svc = Categories(env.factory)
    svc.update_rule(
        subs,
        RuleInput(
            "counterparty", "equals", "Streaming Ficticio SL", cats["expense.health"], active=False
        ),
        ADMIN,
    )
    pv = env.importer.get_preview(preview(env, world), ADMIN)
    assert pv.uncategorized == 2


def test_paging_limits_and_roles(env: Env, world: dict[str, int]) -> None:
    batch = preview(env, world)
    assert len(env.importer.preview_rows(batch, ADMIN, offset=1, limit=1)) == 1
    assert env.importer.preview_rows(batch, ADMIN, offset=10) == []
    for kw in ({"limit": 0}, {"limit": 1001}, {"offset": -1}):
        with pytest.raises(ImportError_):
            env.importer.preview_rows(batch, ADMIN, **kw)  # type: ignore[arg-type]
    with pytest.raises(PermissionError):
        env.importer.preview_rows(batch, VIEWER)
    with pytest.raises(PermissionError):
        env.importer.resolve(batch, PreviewDecisions(), VIEWER)


def test_the_override_list_is_bounded(
    env: Env, world: dict[str, int], cats: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(categorize_rows, "MAX_OVERRIDES", 2)
    batch = preview(env, world)
    for row in (1, 2):
        env.importer.resolve(
            batch,
            PreviewDecisions(
                category_overrides={SourceRef(1, row + 1, None): cats["expense.other"]}
            ),
            ADMIN,
        )
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(
            batch,
            PreviewDecisions(category_overrides={SourceRef(1, 9, None): cats["expense.other"]}),
            ADMIN,
        )
    assert err.value.code == "E_TOO_MANY_OVERRIDES"


def test_an_iban_in_the_counterparty_or_description_is_stored_masked(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    """Criterion 5b: an invented IBAN built at run time is stored as «…» + its last 4 characters,
    in the preview and in the movement, and the rules see the masked text."""
    svc = Categories(env.factory)
    svc.create_rule(
        RuleInput("counterparty", "equals", f"\u2026{IBAN[-4:]}", cats["expense.gifts_donations"]),
        ADMIN,
    )
    batch = preview(env, world)
    rows = env.importer.preview_rows(batch, ADMIN)
    iban_row = rows[1]
    assert iban_row.counterparty == f"\u2026{IBAN[-4:]}"
    assert iban_row.description == f"Pago a \u2026{IBAN[-4:]} ficticio"
    assert iban_row.category.category_id == cats["expense.gifts_donations"]
    env.importer.commit(batch, ADMIN)
    with env.factory() as s:
        texts = [f"{mv.description}|{mv.counterparty}" for mv in s.scalars(select(m.Movement))]
    assert not any(IBAN in t or IBAN_SPACED in t or IBAN[:-4] in t for t in texts)


# ---------------------------------------------------------------- phase 4b close (review fixes)


def test_20000_overrides_resolve_in_linear_time(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    """F4b-M1: the overrides are merged once, not rebuilt for each one (it took 18 s)."""
    import os
    import time

    batch = preview(env, world)
    big = {SourceRef(1, 1000 + i, None): cats["expense.other"] for i in range(20_000)}
    started = time.perf_counter()
    env.importer.resolve(batch, PreviewDecisions(category_overrides=big), ADMIN)
    elapsed = time.perf_counter() - started
    assert elapsed < 2.0 * float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    # one more distinct row is over the bound, and nothing is stored when it is refused
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(
            batch,
            PreviewDecisions(category_overrides={SourceRef(1, 99_999, None): None}),
            ADMIN,
        )
    assert err.value.code == "E_TOO_MANY_OVERRIDES"


def test_an_answer_with_more_overrides_than_the_bound_is_refused_before_anything_else(
    env: Env, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(categorize_rows, "MAX_OVERRIDES", 3)
    batch = preview(env, world)
    # unknown category ids: the size is checked first, so the code is the size one
    many = {SourceRef(1, 50 + i, None): 10_000_000 + i for i in range(4)}
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(batch, PreviewDecisions(category_overrides=many), ADMIN)
    assert err.value.code == "E_TOO_MANY_OVERRIDES"


def test_overrides_validate_every_category_with_one_query(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    batch = preview(env, world)
    rows = env.importer.preview_rows(batch, ADMIN)
    with pytest.raises(ImportError_) as err:
        env.importer.resolve(
            batch,
            PreviewDecisions(
                category_overrides={rows[0].ref: cats["expense.other"], rows[1].ref: 9_999_999}
            ),
            ADMIN,
        )
    assert err.value.code == "E_CATEGORY_NOT_FOUND"
    assert env.importer.get_preview(batch, ADMIN).uncategorized == 3  # nothing was stored


def test_commit_is_refused_when_the_rules_changed_since_the_preview(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    """F4b-B5: the user must commit what they saw."""
    batch = preview(env, world)
    first = env.importer.get_preview(batch, ADMIN)
    assert first.uncategorized == 3
    Categories(env.factory).create_rule(
        RuleInput("counterparty", "equals", "Streaming Ficticio SL", cats["expense.other"]), ADMIN
    )
    with pytest.raises(ImportError_) as err:
        env.importer.commit(batch, ADMIN)
    assert err.value.code == "E_PREVIEW_STALE"
    with env.factory() as s:
        assert (
            s.scalars(select(m.Movement).where(m.Movement.external_id.is_not(None))).first() is None
        )
    # looking at the preview again takes the new proposals as the ones the user saw
    again = env.importer.get_preview(batch, ADMIN)
    assert again.uncategorized == 1
    assert env.importer.commit(batch, ADMIN, expected_sha256=again.file_sha256).movements == 5


def test_a_rule_that_changes_nothing_does_not_stale_the_preview(
    env: Env, world: dict[str, int], cats: dict[str, int]
) -> None:
    batch = preview(env, world)
    env.importer.get_preview(batch, ADMIN)
    Categories(env.factory).create_rule(
        RuleInput("counterparty", "equals", "nobody here", cats["expense.other"]), ADMIN
    )
    assert env.importer.commit(batch, ADMIN).movements == 5


def test_pages_of_the_preview_rows_assemble_the_batch_once(
    env: Env, world: dict[str, int], cats: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """S7: the next pages come from the rows assembled for this state of the batch."""
    rules(env, world, cats)
    batch = preview(env, world)
    env.importer.get_preview(batch, ADMIN)
    calls = 0
    original = type(env.importer)._assemble

    def counting(self: object, *a: object, **kw: object) -> object:
        nonlocal calls
        calls += 1
        return original(self, *a, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(type(env.importer), "_assemble", counting)
    everything = env.importer.preview_rows(batch, ADMIN)
    assert [r.ref for r in env.importer.preview_rows(batch, ADMIN, offset=1, limit=1)] == [
        everything[1].ref
    ]
    assert env.importer.preview_rows(batch, ADMIN, offset=2, limit=5) == everything[2:]
    assert calls == 1
    # an answer changes the state: the next page is derived again
    env.importer.resolve(
        batch, PreviewDecisions(category_overrides={everything[0].ref: None}), ADMIN
    )
    calls = 0
    env.importer.preview_rows(batch, ADMIN)
    assert calls >= 1


def _cash_item(row: int, amount: str, currency: str, category: int | None) -> categorize_rows.Item:
    from datetime import date

    from app.core.types import MovementType
    from app.imports.types import ParsedCashLine, RowCategory

    parsed = ParsedCashLine(
        SourceRef(1, row, None), None, MovementType.WITHDRAWAL, date(2025, 1, 2), None,
        Decimal(amount), currency, None, None, None, None, f"k{row}",
    )  # fmt: skip
    it = categorize_rows.Item(1, row, None, ("ok", None, None), parsed, None, False, False, None)
    it.currency = currency
    it.category = RowCategory(category, "rule" if category else None, None)
    return it


def test_the_totals_of_the_preview_never_add_two_currencies() -> None:
    """S5: the same category in EUR and USD gives two totals, and an amount_base is not mixed in."""
    items = [
        _cash_item(1, "-10.00", "EUR", 7),
        _cash_item(2, "-5.50", "EUR", 7),
        _cash_item(3, "-20.00", "USD", 7),
        _cash_item(4, "-1.00", "USD", None),
    ]
    totals, n, missing = categorize_rows.summarize(items)
    assert dict(totals) == {
        (7, "EUR"): Decimal("-15.50"),
        (7, "USD"): Decimal("-20.00"),
        (None, "USD"): Decimal("-1.00"),
    }
    assert (n, missing) == (4, 1)
