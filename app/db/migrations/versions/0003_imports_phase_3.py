"""imports (phase 3): movement type `split`

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-20

Sections (more phase 3 tables can be added below as their own `_upgrade_*` / `_downgrade_*`
pair; `upgrade` runs them in order and `downgrade` in reverse order):

1. `movement.split` (SPEC 4.3, 5.4; phase 3 criterion 17; decision 8): `split` in the type
   CHECK, columns `split_from` / `split_to` and their CHECK constraints.
2. `import_batch.state` (SPEC 6 steps 5-8): the decisions taken in a preview (account and
   instrument associations, accepted transfer pairs, acknowledgements) and the batch level
   warnings, as JSON text. It is a plain `ADD COLUMN` / `DROP COLUMN`: `import_batch` is referenced
   with `ON DELETE CASCADE` by `import_row`, `price` and `position_snapshot`, so rebuilding it
   would delete their rows (see the warning on `movement` above).
3. `price_replaced`: the price an import batch replaced, to restore it on rollback. A new table
   (`CREATE TABLE` / `DROP TABLE`), so `price` is not rebuilt.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_TYPES_0002 = (
    "'contribution', 'withdrawal', 'buy', 'sell', 'transfer_in', 'transfer_out', 'dividend', "
    "'interest', 'fee', 'tax', 'adjustment'"
)
_TYPES_0003 = _TYPES_0002 + ", 'split'"
_SPLIT_RATIO_MAX = 1_000_000
# A batch rebuild recreates the table from reflection, which does not keep AUTOINCREMENT.
_TABLE_KWARGS = {
    "sqlite_autoincrement": True
}  # frozen copy of app.core.types.SPLIT_RATIO_MAX at this revision


def _split_term(col: str) -> str:
    return (
        f"{col} IS NULL OR (typeof({col}) = 'integer' AND {col} BETWEEN 1 AND {_SPLIT_RATIO_MAX})"
    )


_SPLIT_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "ck_movement_split_ratio_set",
        "(type = 'split') = (split_from IS NOT NULL AND split_to IS NOT NULL)",
    ),
    ("ck_movement_split_from_range", _split_term("split_from")),
    ("ck_movement_split_to_range", _split_term("split_to")),
    (
        "ck_movement_split_not_one",
        "split_from IS NULL OR split_to IS NULL OR split_from <> split_to",
    ),
    (
        "ck_movement_split_shape",
        "type <> 'split' OR (instrument_id IS NOT NULL AND units IS NULL AND price IS NULL"
        " AND CAST(amount AS REAL) = 0"
        " AND (amount_base IS NULL OR CAST(amount_base AS REAL) = 0)"
        " AND fee IS NULL AND tax IS NULL AND cost_override IS NULL"
        " AND cash_account_id IS NULL AND transfer_peer_id IS NULL)",
    ),
)


def _sequence() -> int | None:
    value = (
        op.get_bind()
        .execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = 'movement'"))
        .scalar()
    )
    return None if value is None else int(value)


def _restore_sequence(seq: int | None) -> None:
    """Keep the AUTOINCREMENT high-water mark: ids of deleted movements are never reused."""
    if seq is None:
        return
    bind = op.get_bind()
    updated = bind.execute(
        sa.text("UPDATE sqlite_sequence SET seq = max(seq, :seq) WHERE name = 'movement'"),
        {"seq": seq},
    ).rowcount
    if not updated:
        bind.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES ('movement', :seq)"),
            {"seq": seq},
        )


def _rebuild_movement() -> tuple[list[tuple[int, int]], int | None]:
    return _peers(), _sequence()


def _after_rebuild(state: tuple[list[tuple[int, int]], int | None]) -> None:
    _restore_peers(state[0])
    _restore_sequence(state[1])


def _peers() -> list[tuple[int, int]]:
    rows = op.get_bind().execute(
        sa.text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
    )
    return [(r[0], r[1]) for r in rows]


def _restore_peers(peers: list[tuple[int, int]]) -> None:
    """Rewrite transfer_peer_id after a batch rebuild of `movement`.

    With `PRAGMA foreign_keys=ON` (set on every connection, and not switchable inside the
    migration transaction) the rebuild drops the old table, and that implicit DELETE fires the
    self-referencing `ON DELETE SET NULL` on the copied rows. The pairs are read before the
    rebuild and written back here.
    """
    bind = op.get_bind()
    for movement_id, peer_id in peers:
        bind.execute(
            sa.text("UPDATE movement SET transfer_peer_id = :peer WHERE id = :id"),
            {"peer": peer_id, "id": movement_id},
        )


# --------------------------------------------------------------------------- 1. movement.split


def _upgrade_movement_split() -> None:
    state = _rebuild_movement()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.add_column(sa.Column("split_from", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("split_to", sa.Integer(), nullable=True))
        batch.drop_constraint(op.f("ck_movement_type_enum"), type_="check")
        batch.create_check_constraint(op.f("ck_movement_type_enum"), f"type IN ({_TYPES_0003})")
        for name, sql in _SPLIT_CHECKS:
            batch.create_check_constraint(op.f(name), sql)
    _after_rebuild(state)


def _downgrade_movement_split() -> None:
    # Splits cannot be expressed before this revision: they are removed with the columns.
    op.execute("DELETE FROM movement WHERE type = 'split'")
    state = _rebuild_movement()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        for name, _sql in reversed(_SPLIT_CHECKS):
            batch.drop_constraint(op.f(name), type_="check")
        batch.drop_constraint(op.f("ck_movement_type_enum"), type_="check")
        batch.create_check_constraint(op.f("ck_movement_type_enum"), f"type IN ({_TYPES_0002})")
        batch.drop_column("split_to")
        batch.drop_column("split_from")
    _after_rebuild(state)


# --------------------------------------------------------------------------- 2. import_batch.state


def _upgrade_import_batch_state() -> None:
    op.add_column(
        "import_batch",
        sa.Column("state", sa.Text(), server_default="{}", nullable=False),
    )


def _downgrade_import_batch_state() -> None:
    # Native DROP COLUMN (SQLite >= 3.35): a batch rebuild would cascade-delete child rows.
    op.execute("ALTER TABLE import_batch DROP COLUMN state")


# --------------------------------------------------------------------------- 3. price_replaced


def _upgrade_price_replaced() -> None:
    op.create_table(
        "price_replaced",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("batch_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("price", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("needs_review", sa.Boolean(), nullable=False),
        sa.Column("prev_batch_id", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_price_replaced_currency_fmt"),
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'csv', 'import', 'provider')",
            name=op.f("ck_price_replaced_source_enum"),
        ),
        sa.CheckConstraint("CAST(price AS REAL) > 0", name=op.f("ck_price_replaced_price_pos")),
        sa.CheckConstraint(
            "needs_review IN (0, 1)", name=op.f("ck_price_replaced_needs_review_bool")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["import_batch.id"],
            name=op.f("fk_price_replaced_batch_id_import_batch"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_price_replaced_instrument_id_instrument"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_replaced")),
        sa.UniqueConstraint(
            "batch_id", "instrument_id", "on_date", name=op.f("uq_price_replaced_batch_id")
        ),
    )


def _downgrade_price_replaced() -> None:
    op.drop_table("price_replaced")


# --------------------------------------------------------------------------- entry points


def upgrade() -> None:
    _upgrade_movement_split()
    _upgrade_import_batch_state()
    _upgrade_price_replaced()


def downgrade() -> None:
    _downgrade_price_replaced()
    _downgrade_import_batch_state()
    _downgrade_movement_split()
