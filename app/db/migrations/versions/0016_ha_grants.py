"""Levels given in advance to Home Assistant users (0.1.0.dev14).

``ha_grant`` holds a «viewer» level for a Home Assistant user who has never opened Caudal, by id
or by username. A new table only: a downgrade drops it (the grants not used yet are lost, the
levels already applied stay).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ha_grant",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ha_user_id", sa.Text(), nullable=True),
        sa.Column("ha_username", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "ha_user_id IS NULL OR (length(ha_user_id) = 32 AND ha_user_id NOT GLOB '*[^0-9a-f]*')",
            name=op.f("ck_ha_grant_ha_user_id_fmt"),
        ),
        sa.CheckConstraint(
            "ha_username IS NULL OR length(ha_username) BETWEEN 1 AND 64",
            name=op.f("ck_ha_grant_username_len"),
        ),
        sa.CheckConstraint(
            "(ha_user_id IS NULL) <> (ha_username IS NULL)", name=op.f("ck_ha_grant_one_key")
        ),
        sa.CheckConstraint("role = 'viewer'", name=op.f("ck_ha_grant_role_viewer")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ha_grant")),
        sa.UniqueConstraint("ha_user_id", name=op.f("uq_ha_grant_ha_user_id")),
        sa.UniqueConstraint("ha_username", name=op.f("uq_ha_grant_ha_username")),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("ha_grant")
