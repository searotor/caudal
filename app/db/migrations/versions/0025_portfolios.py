"""Own portfolios, their targets, what an order costs and what to compare with (1.1).

New tables: `reference`, `reference_part`, `portfolio`, `portfolio_position`, `portfolio_target`
and `account_broker_fee`. `instrument.annual_cost_pct` is a plain ADD COLUMN. No row there is
changes and no portfolio is created: the user creates them.

Downgrade drops what was added, and with it the portfolios and what was typed in them.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

_NEW_TABLES = (
    "portfolio_target",
    "portfolio_position",
    "account_broker_fee",
    "portfolio",
    "reference_part",
    "reference",
)


def upgrade() -> None:
    op.create_table(
        "reference",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("annual_rate_pct", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'fixed') = (annual_rate_pct IS NOT NULL)",
            name=op.f("ck_reference_rate_iff_fixed"),
        ),
        sa.CheckConstraint("kind IN ('mix', 'fixed')", name=op.f("ck_reference_kind_enum")),
        sa.CheckConstraint(
            "annual_rate_pct IS NULL OR CAST(annual_rate_pct AS REAL) BETWEEN -20 AND 100",
            name=op.f("ck_reference_rate_range"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_reference_name_len")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reference")),
        sa.UniqueConstraint("name", name=op.f("uq_reference_name")),
    )
    op.create_table(
        "portfolio",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("band_points", sa.Text(), server_default="5.0000", nullable=False),
        sa.Column("band_ratio", sa.Text(), server_default="0.2500", nullable=False),
        sa.Column("max_sale_cost", sa.Text(), server_default="0.0000", nullable=False),
        sa.Column("price_buffer_pct", sa.Text(), server_default="0.0000", nullable=False),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("archived_at", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(band_points AS REAL) >= 0 AND CAST(band_points AS REAL) <= 100",
            name=op.f("ck_portfolio_band_points_range"),
        ),
        sa.CheckConstraint(
            "CAST(band_ratio AS REAL) >= 0 AND CAST(band_ratio AS REAL) <= 1",
            name=op.f("ck_portfolio_band_ratio_range"),
        ),
        sa.CheckConstraint(
            "CAST(max_sale_cost AS REAL) >= 0", name=op.f("ck_portfolio_max_sale_cost_nonneg")
        ),
        sa.CheckConstraint(
            "CAST(price_buffer_pct AS REAL) >= 0 AND CAST(price_buffer_pct AS REAL) <= 20",
            name=op.f("ck_portfolio_price_buffer_range"),
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_portfolio_name_len")),
        sa.ForeignKeyConstraint(
            ["reference_id"],
            ["reference.id"],
            name=op.f("fk_portfolio_reference_id_reference"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_portfolio")),
        sa.UniqueConstraint("name", name=op.f("uq_portfolio_name")),
    )
    op.create_index("ix_portfolio_reference", "portfolio", ["reference_id"], unique=False)
    op.create_table(
        "reference_part",
        sa.Column("reference_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("weight_pct", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "CAST(weight_pct AS REAL) > 0 AND CAST(weight_pct AS REAL) <= 100",
            name=op.f("ck_reference_part_weight_range"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_reference_part_instrument_id_instrument"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reference_id"],
            ["reference.id"],
            name=op.f("fk_reference_part_reference_id_reference"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("reference_id", "instrument_id", name=op.f("pk_reference_part")),
    )
    op.create_index(
        "ix_reference_part_instrument", "reference_part", ["instrument_id"], unique=False
    )
    op.create_table(
        "account_broker_fee",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("fixed", sa.Text(), server_default="0.0000", nullable=False),
        sa.Column("pct", sa.Text(), server_default="0.0000", nullable=False),
        sa.Column("minimum", sa.Text(), server_default="0.0000", nullable=False),
        sa.CheckConstraint(
            "CAST(fixed AS REAL) >= 0", name=op.f("ck_account_broker_fee_fixed_nonneg")
        ),
        sa.CheckConstraint(
            "CAST(minimum AS REAL) >= 0", name=op.f("ck_account_broker_fee_minimum_nonneg")
        ),
        sa.CheckConstraint(
            "CAST(pct AS REAL) >= 0 AND CAST(pct AS REAL) <= 100",
            name=op.f("ck_account_broker_fee_pct_range"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_account_broker_fee_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_account_broker_fee")),
    )
    op.create_table(
        "portfolio_position",
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_portfolio_position_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_portfolio_position_instrument_id_instrument"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_id"],
            ["portfolio.id"],
            name=op.f("fk_portfolio_position_portfolio_id_portfolio"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("account_id", "instrument_id", name=op.f("pk_portfolio_position")),
    )
    op.create_index(
        "ix_portfolio_position_instrument", "portfolio_position", ["instrument_id"], unique=False
    )
    op.create_index(
        "ix_portfolio_position_portfolio", "portfolio_position", ["portfolio_id"], unique=False
    )
    op.create_table(
        "portfolio_target",
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("target_pct", sa.Text(), nullable=True),
        sa.Column("min_buy", sa.Text(), server_default="0.0000", nullable=False),
        sa.Column("fractional", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("tax_free_switch", sa.Boolean(), nullable=True),
        sa.Column("buy_account_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "CAST(min_buy AS REAL) >= 0", name=op.f("ck_portfolio_target_min_buy_nonneg")
        ),
        sa.CheckConstraint(
            "fractional IN (0, 1)", name=op.f("ck_portfolio_target_fractional_bool")
        ),
        sa.CheckConstraint(
            "target_pct IS NULL OR CAST(target_pct AS REAL) >= 0 AND CAST(target_pct AS REAL) <= 100",
            name=op.f("ck_portfolio_target_target_range"),
        ),
        sa.CheckConstraint(
            "tax_free_switch IS NULL OR tax_free_switch IN (0, 1)",
            name=op.f("ck_portfolio_target_tax_free_switch_bool"),
        ),
        sa.ForeignKeyConstraint(
            ["buy_account_id"],
            ["account.id"],
            name=op.f("fk_portfolio_target_buy_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instrument.id"],
            name=op.f("fk_portfolio_target_instrument_id_instrument"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_id"],
            ["portfolio.id"],
            name=op.f("fk_portfolio_target_portfolio_id_portfolio"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("portfolio_id", "instrument_id", name=op.f("pk_portfolio_target")),
    )
    op.create_index(
        "ix_portfolio_target_account", "portfolio_target", ["buy_account_id"], unique=False
    )
    op.create_index(
        "ix_portfolio_target_instrument", "portfolio_target", ["instrument_id"], unique=False
    )
    op.execute(
        sa.text(
            "ALTER TABLE instrument ADD COLUMN annual_cost_pct TEXT"
            " CONSTRAINT ck_instrument_annual_cost_range"
            " CHECK (annual_cost_pct IS NULL OR CAST(annual_cost_pct AS REAL) BETWEEN 0 AND 20)"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE instrument DROP COLUMN annual_cost_pct"))
    for table in _NEW_TABLES:
        op.drop_table(table)
