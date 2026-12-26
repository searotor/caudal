"""Day count of the interest-only installments of a loan (0.1.0.dev12).

``loan.grace_day_count``: NULL means the day count of the loan, so every existing loan keeps its
schedule. A plain ADD COLUMN: rebuilding ``loan`` would cascade to its events and links.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "loan",
        sa.Column(
            "grace_day_count",
            sa.Text(),
            sa.CheckConstraint(
                "grace_day_count IS NULL OR grace_day_count IN ('30_360', 'act_365', 'act_360')",
                name="ck_loan_grace_day_count_enum",
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("loan", "grace_day_count")
