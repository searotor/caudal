"""Withholding per deposit, rules by country and account, and the user's choice of charge.

``deposit.withholding_pct``: every existing deposit gets the percentage of the settings at the
time of the upgrade (none if the setting is empty or 0), so its figures do not change and a later
change of the setting no longer touches it. ``withholding_rule`` starts with Spain (19 % from
2026-01-01 on interest, dividends and funds); the user edits or deletes it. ``interest_link``
keeps the charges chosen or refused by hand. Downgrade drops the column and both tables.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

_SEEDED = ("interest", "dividend", "fund")


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE deposit ADD COLUMN withholding_pct TEXT "
            "CONSTRAINT ck_deposit_withholding_range CHECK "
            "(withholding_pct IS NULL OR CAST(withholding_pct AS REAL) BETWEEN 0 AND 100)"
        )
    )
    _backfill()
    rules = op.create_table(
        "withholding_rule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("basis", sa.Text(), nullable=False),
        sa.Column("withholds", sa.Boolean(), nullable=False),
        sa.Column("from_amount", sa.Text(), nullable=False),
        sa.Column("rate_pct", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(country IS NULL AND account_id IS NOT NULL) "
            "OR (country IS NOT NULL AND account_id IS NULL)",
            name=op.f("ck_withholding_rule_one_scope"),
        ),
        sa.CheckConstraint(
            "country IS NULL OR (length(country) = 2 AND country NOT GLOB '*[^A-Z]*')",
            name=op.f("ck_withholding_rule_country_fmt"),
        ),
        sa.CheckConstraint(
            "kind IN ('interest', 'dividend', 'fund', 'government_debt')",
            name=op.f("ck_withholding_rule_kind_enum"),
        ),
        sa.CheckConstraint(
            "basis IN ('payment', 'year')", name=op.f("ck_withholding_rule_basis_enum")
        ),
        sa.CheckConstraint(
            "withholds IN (0, 1)", name=op.f("ck_withholding_rule_withholds_bool")
        ),
        sa.CheckConstraint(
            "CAST(from_amount AS REAL) >= 0", name=op.f("ck_withholding_rule_from_nonneg")
        ),
        sa.CheckConstraint(
            "CAST(rate_pct AS REAL) BETWEEN 0 AND 100",
            name=op.f("ck_withholding_rule_rate_range"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["account.id"],
            name=op.f("fk_withholding_rule_account_id_account"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_withholding_rule")),
        sqlite_autoincrement=True,
    )  # fmt: skip
    op.create_index(
        "ux_withholding_rule_key",
        "withholding_rule",
        [
            sa.text("coalesce(country, '')"),
            sa.text("coalesce(account_id, 0)"),
            "kind",
            "effective_from",
            "from_amount",
        ],
        unique=True,
    )
    op.create_table(
        "interest_link",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("interest_movement_id", sa.Integer(), nullable=False),
        sa.Column("charge_movement_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "charge_movement_id IS NULL OR charge_movement_id <> interest_movement_id",
            name=op.f("ck_interest_link_not_itself"),
        ),
        sa.ForeignKeyConstraint(
            ["interest_movement_id"], ["movement.id"],
            name=op.f("fk_interest_link_interest_movement_id_movement"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["charge_movement_id"], ["movement.id"],
            name=op.f("fk_interest_link_charge_movement_id_movement"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interest_link")),
        sa.UniqueConstraint(
            "interest_movement_id", name=op.f("uq_interest_link_interest_movement_id")
        ),
        sa.UniqueConstraint(
            "charge_movement_id", name=op.f("uq_interest_link_charge_movement_id")
        ),
        sqlite_autoincrement=True,
    )  # fmt: skip
    op.bulk_insert(
        rules,
        [
            {
                "country": "ES",
                "account_id": None,
                "kind": kind,
                "effective_from": date(2026, 1, 1),
                "basis": "payment",
                "withholds": True,
                "from_amount": "0.0000",
                "rate_pct": "19.0000",
                "created_at": "2026-01-01T00:00:00Z",
                "created_by": "system:",
            }
            for kind in _SEEDED
        ],
        multiinsert=False,
    )


def _backfill() -> None:
    bind = op.get_bind()
    raw = bind.execute(
        sa.text("SELECT value FROM setting WHERE key = :key"), {"key": "deposit_withholding_pct"}
    ).scalar()
    if raw is None:
        return
    try:
        value = Decimal(str(json.loads(raw)))
    except (ValueError, ArithmeticError):
        return
    if value.is_finite() and 0 < value < 100:
        bind.execute(
            sa.text("UPDATE deposit SET withholding_pct = :pct"),
            {"pct": format(value.quantize(Decimal("0.0001")), "f")},
        )


def downgrade() -> None:
    op.drop_table("interest_link")
    op.drop_index("ux_withholding_rule_key", table_name="withholding_rule")
    op.drop_table("withholding_rule")
    op.execute(sa.text("ALTER TABLE deposit DROP COLUMN withholding_pct"))
