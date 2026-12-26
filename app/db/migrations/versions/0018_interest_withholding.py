"""Whether the interest of an account arrives net or gross (the user's answer).

``account.interest_withholding``: ``unknown`` (every existing account), ``net`` or ``gross``.
Plain ``ADD COLUMN`` / ``DROP COLUMN`` with an inline CHECK: ``account`` is referenced with
``ON DELETE RESTRICT`` by many tables and cannot be rebuilt. Downgrade forgets the answers.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE account ADD COLUMN interest_withholding TEXT DEFAULT 'unknown' NOT NULL "
            "CONSTRAINT ck_account_interest_withholding_enum "
            "CHECK (interest_withholding IN ('unknown', 'net', 'gross'))"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE account DROP COLUMN interest_withholding"))
