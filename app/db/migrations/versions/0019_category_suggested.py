"""Which categories the user took from a suggestion.

``movement.category_suggested``: the category is the user's (``category_source = 'manual'``, so
every rule that protects a manual category protects it too) and it came from accepting a learned
suggestion. A flag instead of a third ``category_source``: changing that CHECK means rebuilding
``movement``, which many tables reference. Plain ``ADD COLUMN`` / ``DROP COLUMN`` with an inline
CHECK. Downgrade forgets the origin; the categories stay.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE movement ADD COLUMN category_suggested BOOLEAN DEFAULT '0' NOT NULL "
            "CONSTRAINT ck_movement_category_suggested_bool CHECK (category_suggested IN (0, 1))"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE movement DROP COLUMN category_suggested"))
