"""price providers (phase 2): daily request accounting

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_usage",
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("on_date", sa.Date(), nullable=False),
        sa.Column("requests", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint("requests >= 0", name=op.f("ck_provider_usage_requests_nonneg")),
        sa.PrimaryKeyConstraint("provider", "on_date", name=op.f("pk_provider_usage")),
    )
    with op.batch_alter_table("instrument_price_source") as batch:
        batch.add_column(sa.Column("last_attempt_on", sa.Date(), nullable=True))
        batch.add_column(sa.Column("reload_from", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("instrument_price_source") as batch:
        batch.drop_column("reload_from")
        batch.drop_column("last_attempt_on")
    op.drop_table("provider_usage")
