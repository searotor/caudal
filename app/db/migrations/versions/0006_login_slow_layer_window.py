"""login slow layer window (phase 5 review): `app_user.slow_failures` and `last_failed_at`

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21

The persistent per-account login delay counts only the failures of the last 24 hours (F5d-B1),
like the in-memory copy kept for unknown accounts. `failed_logins` stays the lifetime-of-the-streak
counter shown after the next sign-in (ASVS 2.2.3); `slow_failures` is the windowed counter of the
delay and `last_failed_at` the time of the last failure that fed it. Plain `ADD COLUMN` /
`DROP COLUMN` (`app_user` is referenced by other tables, so it is not rebuilt).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE app_user ADD COLUMN slow_failures INTEGER DEFAULT '0' NOT NULL")
    )
    op.execute(sa.text("ALTER TABLE app_user ADD COLUMN last_failed_at TEXT"))
    # Existing streaks start their window at the last known delay end (or never).
    op.execute(
        sa.text(
            "UPDATE app_user SET slow_failures = failed_logins, last_failed_at = next_attempt_at"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE app_user DROP COLUMN last_failed_at"))
    op.execute(sa.text("ALTER TABLE app_user DROP COLUMN slow_failures"))
