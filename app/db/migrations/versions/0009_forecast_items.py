"""planned_item replaces planned_expense; planned_link and forecast_dismissal (SPEC 4.2, 5.8)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22

Every `planned_expense` row is copied to `planned_item` with the same id as a fixed expense and
the old table is dropped. Downgrade is **lossy**: only expense items whose recurrence is not
`months` come back (id and original columns, `amount` = the expected one); planned income,
ranges, concrete months, links and dismissals are lost.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


# `months` is exactly the ascending list of the distinct values 1-12 it names.
_MONTHS_CANONICAL = (
    "months IS NULL OR months = rtrim("
    + " || ".join(
        f"CASE WHEN instr(',' || months || ',', ',{n},') > 0 THEN '{n},' ELSE '' END"
        for n in range(1, 13)
    )
    + ", ',')"
)


def upgrade() -> None:
    op.create_table(
        "planned_item",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("amount_kind", sa.Text(), nullable=False, server_default="fixed"),
        sa.Column("amount_min", sa.Text(), nullable=True),
        sa.Column("amount_max", sa.Text(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("holder_id", sa.Integer(), nullable=True),
        sa.Column("first_due", sa.Date(), nullable=False),
        sa.Column("recurrence", sa.Text(), nullable=False),
        sa.Column("months", sa.Text(), nullable=True),
        sa.Column("until", sa.Date(), nullable=True),
        sa.Column("tracked_from", sa.Date(), nullable=False),
        sa.Column("counterparty_key", sa.Text(), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False, server_default="manual"),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')", name=op.f("ck_planned_item_direction_enum")
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_planned_item_name_len")),
        sa.CheckConstraint("CAST(amount AS REAL) > 0", name=op.f("ck_planned_item_amount_pos")),
        sa.CheckConstraint(
            "amount_kind IN ('fixed', 'variable')", name=op.f("ck_planned_item_amount_kind_enum")
        ),
        sa.CheckConstraint(
            "amount_min IS NULL OR CAST(amount_min AS REAL) >= 0",
            name=op.f("ck_planned_item_amount_min_nonneg"),
        ),
        sa.CheckConstraint(
            "amount_max IS NULL OR CAST(amount_max AS REAL) > 0",
            name=op.f("ck_planned_item_amount_max_pos"),
        ),
        sa.CheckConstraint(
            "amount_kind <> 'fixed' OR (amount_min IS NULL AND amount_max IS NULL)",
            name=op.f("ck_planned_item_fixed_without_range"),
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_planned_item_currency_fmt"),
        ),
        sa.CheckConstraint(
            "recurrence IN ('none', 'monthly', 'quarterly', 'semiannual', 'yearly', 'months')",
            name=op.f("ck_planned_item_recurrence_enum"),
        ),
        sa.CheckConstraint(
            "(recurrence = 'months') = (months IS NOT NULL)",
            name=op.f("ck_planned_item_months_iff_recurrence"),
        ),
        sa.CheckConstraint(
            "months IS NULL OR length(months) BETWEEN 1 AND 26",
            name=op.f("ck_planned_item_months_len"),
        ),
        sa.CheckConstraint(
            _MONTHS_CANONICAL,
            name=op.f("ck_planned_item_months_fmt"),
        ),
        sa.CheckConstraint(
            "until IS NULL OR until >= first_due",
            name=op.f("ck_planned_item_until_after_first"),
        ),
        sa.CheckConstraint(
            "counterparty_key IS NULL OR (length(counterparty_key) = 64"
            " AND counterparty_key NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_planned_item_counterparty_key_fmt"),
        ),
        sa.CheckConstraint(
            "origin IN ('manual', 'detected')", name=op.f("ck_planned_item_origin_enum")
        ),
        sa.CheckConstraint("active IN (0, 1)", name=op.f("ck_planned_item_active_bool")),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_planned_item_category_id_category"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_planned_item_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_planned_item_holder_id_holder"),
            ondelete="RESTRICT",
        ),
    )
    op.create_index("ix_planned_item_active", "planned_item", ["active", "direction"])
    op.create_index("ix_planned_item_category", "planned_item", ["category_id"])
    op.create_index(
        "ix_planned_item_cp",
        "planned_item",
        ["counterparty_key"],
        sqlite_where=sa.text("counterparty_key IS NOT NULL"),
    )
    op.create_table(
        "planned_link",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('applied', 'dismissed')", name=op.f("ck_planned_link_status_enum")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["planned_item.id"],
            name=op.f("fk_planned_link_item_id_planned_item"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movement.id"],
            name=op.f("fk_planned_link_movement_id_movement"),
            ondelete="CASCADE",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ux_plink_movement",
        "planned_link",
        ["movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'applied'"),
    )
    op.create_index(
        "ux_plink_occurrence",
        "planned_link",
        ["item_id", "due_on"],
        unique=True,
        sqlite_where=sa.text("status = 'applied'"),
    )
    op.create_index(
        "ux_plink_dismissed",
        "planned_link",
        ["item_id", "due_on", "movement_id"],
        unique=True,
        sqlite_where=sa.text("status = 'dismissed'"),
    )
    op.create_index("ix_plink_movement", "planned_link", ["movement_id"])
    op.create_table(
        "forecast_dismissal",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("group_kind", sa.Text(), nullable=False),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "direction IN ('income', 'expense')",
            name=op.f("ck_forecast_dismissal_direction_enum"),
        ),
        sa.CheckConstraint(
            "group_kind IN ('counterparty', 'category')",
            name=op.f("ck_forecast_dismissal_group_kind_enum"),
        ),
        sa.CheckConstraint(
            "length(group_key) BETWEEN 1 AND 64",
            name=op.f("ck_forecast_dismissal_group_key_len"),
        ),
        sa.UniqueConstraint(
            "direction",
            "group_kind",
            "group_key",
            name=op.f("uq_forecast_dismissal_direction"),
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO planned_item (id, direction, name, amount, amount_kind, currency,"
            " category_id, holder_id, first_due, recurrence, until, tracked_from, origin,"
            " active, created_at, updated_at)"
            " SELECT id, 'expense', name, amount, 'fixed', currency, category_id, holder_id,"
            " first_due, recurrence, until, :today, 'manual', active, created_at, updated_at"
            " FROM planned_expense"
        ).bindparams(today=datetime.now(UTC).date().isoformat())
    )
    op.drop_table("planned_expense")


def downgrade() -> None:
    op.create_table(
        "planned_expense",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("amount", sa.Text(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("first_due", sa.Date(), nullable=False),
        sa.Column("recurrence", sa.Text(), nullable=False),
        sa.Column("until", sa.Date(), nullable=True),
        sa.Column("holder_id", sa.Integer(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_planned_expense_currency_fmt"),
        ),
        sa.CheckConstraint(
            "recurrence IN ('none', 'monthly', 'quarterly', 'semiannual', 'yearly')",
            name=op.f("ck_planned_expense_recurrence_enum"),
        ),
        sa.CheckConstraint("CAST(amount AS REAL) > 0", name=op.f("ck_planned_expense_amount_pos")),
        sa.CheckConstraint("active IN (0, 1)", name=op.f("ck_planned_expense_active_bool")),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 80", name=op.f("ck_planned_expense_name_len")
        ),
        sa.CheckConstraint(
            "until IS NULL OR until >= first_due", name=op.f("ck_planned_expense_until_after_first")
        ),
        sa.ForeignKeyConstraint(
            ["holder_id"],
            ["holder.id"],
            name=op.f("fk_planned_expense_holder_id_holder"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["category.id"],
            name=op.f("fk_planned_expense_category_id_category"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_planned_expense")),
    )
    op.execute(
        sa.text(
            "INSERT INTO planned_expense (id, name, amount, currency, first_due, recurrence,"
            " until, holder_id, active, created_at, updated_at, category_id)"
            " SELECT id, name, amount, currency, first_due, recurrence, until, holder_id,"
            " active, created_at, updated_at, category_id FROM planned_item"
            " WHERE direction = 'expense' AND recurrence <> 'months'"
        )
    )
    op.drop_table("planned_link")
    op.drop_table("forecast_dismissal")
    op.drop_table("planned_item")
