"""Term deposits inside a cash account (0.1.0.dev13).

``deposit`` joins the withdrawal that opens a deposit and the entry that closes it. Nothing
existing changes: a new table only, so a downgrade drops it (the movements stay as they are and count
again as plain flows).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deposit",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("open_movement_id", sa.Integer(), nullable=False),
        sa.Column("close_movement_id", sa.Integer(), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("principal", sa.Text(), nullable=False),
        sa.Column("opened_on", sa.Date(), nullable=False),
        sa.Column("matures_on", sa.Date(), nullable=False),
        sa.Column("rate_pct", sa.Text(), nullable=True),
        sa.Column("gross_interest", sa.Text(), nullable=True),
        sa.Column("renewed_from_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency NOT GLOB '*[^A-Z]*'",
            name=op.f("ck_deposit_currency_fmt"),
        ),
        sa.CheckConstraint("CAST(principal AS REAL) > 0", name=op.f("ck_deposit_principal_pos")),
        sa.CheckConstraint("matures_on > opened_on", name=op.f("ck_deposit_dates_order")),
        sa.CheckConstraint(
            "rate_pct IS NULL OR CAST(rate_pct AS REAL) BETWEEN 0 AND 100",
            name=op.f("ck_deposit_rate_range"),
        ),
        sa.CheckConstraint(
            "gross_interest IS NULL OR CAST(gross_interest AS REAL) >= 0",
            name=op.f("ck_deposit_gross_nonneg"),
        ),
        sa.CheckConstraint(
            "renewed_from_id IS NULL OR renewed_from_id <> id",
            name=op.f("ck_deposit_not_renewal_of_self"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["account.id"], name=op.f("fk_deposit_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["open_movement_id"], ["movement.id"],
            name=op.f("fk_deposit_open_movement_id_movement"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["close_movement_id"], ["movement.id"],
            name=op.f("fk_deposit_close_movement_id_movement"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["renewed_from_id"], ["deposit.id"],
            name=op.f("fk_deposit_renewed_from_id_deposit"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deposit")),
        sa.UniqueConstraint("open_movement_id", name=op.f("uq_deposit_open_movement_id")),
        sa.UniqueConstraint("close_movement_id", name=op.f("uq_deposit_close_movement_id")),
        sa.UniqueConstraint("renewed_from_id", name=op.f("uq_deposit_renewed_from_id")),
        sqlite_autoincrement=True,
    )  # fmt: skip
    op.create_index("ix_deposit_account", "deposit", ["account_id", "opened_on"])


def downgrade() -> None:
    op.drop_index("ix_deposit_account", table_name="deposit")
    op.drop_table("deposit")
