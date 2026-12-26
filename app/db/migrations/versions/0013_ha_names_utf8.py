"""Names of Home Assistant users read again as UTF-8 (0.1.0.dev11).

The ingress headers with the user name and display name were decoded as latin-1, so a stored
«José» reads «JosÃ©». A value is repaired only when its latin-1 bytes are valid UTF-8 and
different; anything else is kept. Downgrade keeps the repaired names (they are correct).
"""

from __future__ import annotations

import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def repaired(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        fixed = value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    # the same cleaning as the headers get (control and format characters out, 64 at most)
    clean = "".join(
        c for c in unicodedata.normalize("NFC", fixed) if unicodedata.category(c)[0] != "C"
    )
    return clean.strip()[:64] or None


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, ha_username, display_name FROM ha_user")).all()
    for pk, username, display in rows:
        new_username, new_display = repaired(username), repaired(display)
        if (new_username, new_display) != (username, display):
            bind.execute(
                sa.text("UPDATE ha_user SET ha_username = :u, display_name = :d WHERE id = :i"),
                {"u": new_username, "d": new_display, "i": pk},
            )


def downgrade() -> None:
    pass
