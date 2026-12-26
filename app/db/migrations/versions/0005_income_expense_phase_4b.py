"""income, expense and saving (phase 4b): categories, rules and cash flow tracking

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20

Sections (more phase 4b changes can be added below as their own `_upgrade_*` / `_downgrade_*`
pair; `upgrade` runs them in order and `downgrade` in reverse order):

1. `category` and `category_rule` (SPEC 4.2) and the initial set of categories (two levels,
   `system_key` only; the names come from the translation catalog, `app.db.category_catalog`).
   New tables: `CREATE TABLE` / `DROP TABLE`. The 500 rule limit is a service limit.
2. `account.track_cashflow` (SPEC 4.2): plain `ADD COLUMN` / `DROP COLUMN` with inline CHECKs.
   `account` is referenced with `ON DELETE RESTRICT` by many tables: rebuilding it would fail
   or lose rows (see the warning in 0003). Backfill: 1 in `current`, `savings` and `credit_card`
   accounts with own cash, 0 in the rest.
3. `movement.category_id` / `category_source` / `category_rule_id` (SPEC 4.3) with their CHECKs
   and `ix_movement_category_date`. `movement` is rebuilt (batch mode): see the warning on
   transfer pairs and the AUTOINCREMENT high-water mark in 0003; the same helpers are repeated
   here (a revision file is standalone).
4. `planned_expense.category_id` (SPEC 4.2). `planned_expense` is not referenced by any table,
   so a batch rebuild is safe.

Downgrade drops the categories, the rules and the three kinds of column (assignments are lost;
`track_cashflow` is not recoverable by older revisions, which do not know it).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_TABLE_KWARGS = {"sqlite_autoincrement": True}

# Frozen copy of the initial set at this revision (key, sort order is the position).
_SEED_KEYS: tuple[str, ...] = (
    "income.salary",
    "income.self_employment",
    "income.pension_benefits",
    "income.interest",
    "income.refunds",
    "income.other",
    "expense.housing",
    "expense.housing.rent_mortgage",
    "expense.housing.utilities",
    "expense.housing.community_fees",
    "expense.housing.maintenance",
    "expense.food",
    "expense.food.groceries",
    "expense.food.restaurants",
    "expense.transport",
    "expense.transport.fuel",
    "expense.transport.public_transport",
    "expense.transport.vehicle",
    "expense.health",
    "expense.education",
    "expense.leisure",
    "expense.leisure.subscriptions",
    "expense.leisure.travel",
    "expense.shopping",
    "expense.insurance",
    "expense.taxes",
    "expense.bank_fees",
    "expense.gifts_donations",
    "expense.other",
    "internal.own_assets",
)

_MOVEMENT_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "ck_movement_category_source_enum",
        "category_source IS NULL OR category_source IN ('manual', 'rule')",
    ),
    ("ck_movement_category_source_set", "category_id IS NULL OR category_source IS NOT NULL"),
    (
        "ck_movement_category_rule_source",
        "category_rule_id IS NULL OR category_source = 'rule'",
    ),
)


def _peers() -> list[tuple[int, int]]:
    rows = op.get_bind().execute(
        sa.text("SELECT id, transfer_peer_id FROM movement WHERE transfer_peer_id IS NOT NULL")
    )
    return [(r[0], r[1]) for r in rows]


def _sequence() -> int | None:
    value = (
        op.get_bind()
        .execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = 'movement'"))
        .scalar()
    )
    return None if value is None else int(value)


def _restore(peers: list[tuple[int, int]], seq: int | None) -> None:
    """The rebuild drops `movement`: its implicit DELETE fires the self-referencing SET NULL."""
    bind = op.get_bind()
    for movement_id, peer_id in peers:
        bind.execute(
            sa.text("UPDATE movement SET transfer_peer_id = :peer WHERE id = :id"),
            {"peer": peer_id, "id": movement_id},
        )
    if seq is None:
        return
    updated = bind.execute(
        sa.text("UPDATE sqlite_sequence SET seq = max(seq, :seq) WHERE name = 'movement'"),
        {"seq": seq},
    ).rowcount
    if not updated:
        bind.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES ('movement', :seq)"),
            {"seq": seq},
        )


# --------------------------------------------------------------------------- 1. categories


def _upgrade_categories() -> None:
    op.create_table(
        "category",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("system_key", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('income', 'expense', 'internal')", name=op.f("ck_category_kind_enum")
        ),
        sa.CheckConstraint(
            "system_key IS NULL OR (length(system_key) BETWEEN 1 AND 40"
            " AND system_key NOT GLOB '*[^a-z0-9_.]*')",
            name=op.f("ck_category_system_key_fmt"),
        ),
        sa.CheckConstraint(
            "name IS NULL OR length(name) BETWEEN 1 AND 60", name=op.f("ck_category_name_len")
        ),
        sa.CheckConstraint(
            "name IS NOT NULL OR system_key IS NOT NULL", name=op.f("ck_category_name_or_key")
        ),
        sa.CheckConstraint(
            "parent_id IS NULL OR parent_id <> id", name=op.f("ck_category_parent_not_self")
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["category.id"],
            name=op.f("fk_category_parent_id_category"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("system_key", name=op.f("uq_category_system_key")),
    )
    op.create_index(
        "ux_category_name",
        "category",
        [sa.text("coalesce(parent_id, 0)"), sa.text("lower(name)")],
        unique=True,
        sqlite_where=sa.text("name IS NOT NULL"),
    )
    op.create_index("ix_category_parent", "category", ["parent_id"])
    op.create_table(
        "category_rule",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("op", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("sign", sa.Text(), server_default="any", nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "typeof(priority) = 'integer' AND priority BETWEEN 1 AND 100000",
            name=op.f("ck_category_rule_priority_range"),
        ),
        sa.CheckConstraint(
            "field IN ('description', 'counterparty')", name=op.f("ck_category_rule_field_enum")
        ),
        sa.CheckConstraint(
            "op IN ('equals', 'starts_with', 'contains')", name=op.f("ck_category_rule_op_enum")
        ),
        sa.CheckConstraint(
            "length(value) BETWEEN 1 AND 100", name=op.f("ck_category_rule_value_len")
        ),
        sa.CheckConstraint(
            "sign IN ('any', 'positive', 'negative')", name=op.f("ck_category_rule_sign_enum")
        ),
        sa.CheckConstraint("active IN (0, 1)", name=op.f("ck_category_rule_active_bool")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_category_rule_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_category_rule_category_id_category"),
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_category_rule_order", "category_rule", ["active", "priority", "id"])
    op.create_index("ix_category_rule_category", "category_rule", ["category_id"])
    _seed_categories()


def _seed_categories() -> None:
    bind = op.get_bind()
    ids: dict[str, int] = {}
    for order, key in enumerate(_SEED_KEYS):
        kind = key.split(".", 1)[0]
        parent = key.rsplit(".", 1)[0] if key.count(".") == 2 else None
        result = bind.execute(
            sa.text(
                "INSERT INTO category (parent_id, kind, system_key, sort_order) "
                "VALUES (:parent, :kind, :key, :order)"
            ),
            {
                "parent": None if parent is None else ids[parent],
                "kind": kind,
                "key": key,
                "order": order,
            },
        )
        ids[key] = int(result.lastrowid)


def _downgrade_categories() -> None:
    op.drop_index("ix_category_rule_category", table_name="category_rule")
    op.drop_index("ix_category_rule_order", table_name="category_rule")
    op.drop_table("category_rule")
    # Children first: the self-reference is ON DELETE RESTRICT and the DROP deletes row by row.
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM category WHERE parent_id IS NOT NULL"))
    bind.execute(sa.text("DELETE FROM category"))
    op.drop_index("ix_category_parent", table_name="category")
    op.drop_index("ux_category_name", table_name="category")
    op.drop_table("category")


# --------------------------------------------------------------------------- 2. account


def _upgrade_account() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE account ADD COLUMN track_cashflow BOOLEAN DEFAULT '0' NOT NULL "
            "CONSTRAINT ck_account_track_cashflow_valid "
            "CHECK (track_cashflow IN (0, 1) AND (track_cashflow = 0 OR cash_tracking = 1))"
        )
    )
    op.execute(
        sa.text(
            "UPDATE account SET track_cashflow = 1 "
            "WHERE type IN ('current', 'savings', 'credit_card') AND cash_tracking = 1"
        )
    )


def _downgrade_account() -> None:
    op.execute(sa.text("ALTER TABLE account DROP COLUMN track_cashflow"))


# --------------------------------------------------------------------------- 3. movement


def _create_opening_index() -> None:
    op.create_index(
        "ux_movement_opening",
        "movement",
        ["account_id", sa.text("ifnull(instrument_id, 0)"), "currency"],
        unique=True,
        sqlite_where=sa.text("reconciliation_kind = 'opening'"),
    )


def _upgrade_movement() -> None:
    # The rebuild does not reflect expression indexes: drop `ux_movement_opening` and recreate it.
    op.drop_index("ux_movement_opening", table_name="movement")
    peers, seq = _peers(), _sequence()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.add_column(
            sa.Column(
                "category_id",
                sa.Integer(),
                sa.ForeignKey(
                    "category.id",
                    name=op.f("fk_movement_category_id_category"),
                    ondelete="SET NULL",
                ),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("category_source", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column(
                "category_rule_id",
                sa.Integer(),
                sa.ForeignKey(
                    "category_rule.id",
                    name=op.f("fk_movement_category_rule_id_category_rule"),
                    ondelete="SET NULL",
                ),
                nullable=True,
            )
        )
        for name, sql in _MOVEMENT_CHECKS:
            batch.create_check_constraint(op.f(name), sql)
        batch.create_index("ix_movement_category_date", ["category_id", "trade_date"])
    _restore(peers, seq)
    _create_opening_index()


def _downgrade_movement() -> None:
    op.drop_index("ux_movement_opening", table_name="movement")
    peers, seq = _peers(), _sequence()
    with op.batch_alter_table("movement", table_kwargs=_TABLE_KWARGS) as batch:
        batch.drop_index("ix_movement_category_date")
        for name, _sql in reversed(_MOVEMENT_CHECKS):
            batch.drop_constraint(op.f(name), type_="check")
        batch.drop_column("category_rule_id")
        batch.drop_column("category_source")
        batch.drop_column("category_id")
    _restore(peers, seq)
    _create_opening_index()


# --------------------------------------------------------------------------- 4. planned expense


def _upgrade_planned_expense() -> None:
    with op.batch_alter_table("planned_expense") as batch:
        batch.add_column(
            sa.Column(
                "category_id",
                sa.Integer(),
                sa.ForeignKey(
                    "category.id",
                    name=op.f("fk_planned_expense_category_id_category"),
                    ondelete="SET NULL",
                ),
                nullable=True,
            )
        )


def _downgrade_planned_expense() -> None:
    with op.batch_alter_table("planned_expense") as batch:
        batch.drop_column("category_id")


# --------------------------------------------------------------------------- entry points


def upgrade() -> None:
    _upgrade_categories()
    _upgrade_account()
    _upgrade_movement()
    _upgrade_planned_expense()


def downgrade() -> None:
    _downgrade_planned_expense()
    _downgrade_movement()
    _downgrade_account()
    _downgrade_categories()
