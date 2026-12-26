"""movement_match: accepted and dismissed internal transfers and investment charges (SPEC 4.2, 6.6)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-22

New table only: `CREATE TABLE` / `DROP TABLE`, no existing table is rebuilt. Downgrade drops the
table: accepted matches and dismissals are lost (the converted movements keep their converted
state; undo them from the screen before downgrading if the original values are needed).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "movement_match",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=True),
        sa.Column("first_id", sa.Integer(), nullable=False),
        sa.Column("second_id", sa.Integer(), nullable=True),
        sa.Column("original", sa.Text(), nullable=True),
        sa.Column("absorbed_account_id", sa.Integer(), nullable=True),
        sa.Column("absorbed_dedupe_key", sa.Text(), nullable=True),
        sa.Column("absorbed_batch_id", sa.Integer(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('transfer', 'charge')", name=op.f("ck_movement_match_kind_enum")
        ),
        sa.CheckConstraint(
            "status IN ('applied', 'dismissed')", name=op.f("ck_movement_match_status_enum")
        ),
        sa.CheckConstraint(
            "action IS NULL OR action IN ('ignore', 'link')",
            name=op.f("ck_movement_match_action_enum"),
        ),
        sa.CheckConstraint(
            "(action IS NOT NULL) = (kind = 'charge' AND status = 'applied')",
            name=op.f("ck_movement_match_action_iff_applied_charge"),
        ),
        sa.CheckConstraint(
            "(kind <> 'transfer' OR second_id IS NOT NULL)"
            " AND (NOT (kind = 'charge' AND status = 'dismissed') OR second_id IS NOT NULL)"
            " AND (NOT (kind = 'charge' AND status = 'applied') OR second_id IS NULL)",
            name=op.f("ck_movement_match_second_id_rules"),
        ),
        sa.CheckConstraint(
            "(original IS NOT NULL) = (status = 'applied')"
            " AND (original IS NULL OR (json_valid(original) AND length(original) <= 8192))",
            name=op.f("ck_movement_match_original_iff_applied"),
        ),
        sa.CheckConstraint(
            "absorbed_dedupe_key IS NULL OR (length(absorbed_dedupe_key) = 64"
            " AND absorbed_dedupe_key NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_movement_match_absorbed_dedupe_key_fmt"),
        ),
        sa.ForeignKeyConstraint(
            ["first_id"],
            ["movement.id"],
            name=op.f("fk_movement_match_first_id_movement"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["second_id"],
            ["movement.id"],
            name=op.f("fk_movement_match_second_id_movement"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["absorbed_account_id"],
            ["account.id"],
            name=op.f("fk_movement_match_absorbed_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["absorbed_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_movement_match_absorbed_batch_id_import_batch"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["import_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_movement_match_import_batch_id_import_batch"),
            ondelete="RESTRICT",
        ),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ux_match_dismissed",
        "movement_match",
        ["kind", "first_id", "second_id"],
        unique=True,
        sqlite_where=sa.text("status = 'dismissed'"),
    )
    op.create_index(
        "ux_match_charge_applied",
        "movement_match",
        ["first_id"],
        unique=True,
        sqlite_where=sa.text("kind = 'charge' AND status = 'applied'"),
    )
    op.create_index("ix_match_second", "movement_match", ["second_id"])
    op.create_index("ix_match_batch", "movement_match", ["import_batch_id"])
    op.create_index("ix_match_absorbed_batch", "movement_match", ["absorbed_batch_id"])
    op.create_index(
        "ix_match_tombstone",
        "movement_match",
        ["absorbed_account_id", "absorbed_dedupe_key"],
        sqlite_where=sa.text("absorbed_dedupe_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_table("movement_match")
