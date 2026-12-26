"""Declared figures the user accepted from Caudal's own calculation.

``declared_position.accepted_bulk``: the units of the line were not read on the bank's screen and
typed one by one, they are Caudal's, accepted all at once ("Accept the units Caudal calculates").
Plain ``ADD COLUMN`` / ``DROP COLUMN`` with an inline CHECK. Downgrade forgets the origin; the
figures stay.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE declared_position ADD COLUMN accepted_bulk BOOLEAN DEFAULT '0' NOT NULL "
            "CONSTRAINT ck_declared_position_accepted_bulk_bool CHECK (accepted_bulk IN (0, 1))"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE declared_position DROP COLUMN accepted_bulk"))
