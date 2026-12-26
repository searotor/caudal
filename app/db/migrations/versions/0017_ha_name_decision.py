"""What a Home Assistant username looked like at its last visit (audit H4-1).

``ha_user.looks_like`` and ``ha_user.plain`` hold the decision taken from the whole header, so the
list of users no longer works it out from the shown (escaped and shortened) name. Existing rows
get both, as well as the stored text allows (audit H5-1), until their next visit writes them from
the header. ``ha_user`` is rebuilt (batch mode): no other
table references it.
"""

from __future__ import annotations

import re
import unicodedata

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

# A copy of the rules of `app.auth` as they are at this revision (a revision file is standalone).
_ESCAPE = re.compile(r"\\(?:u([0-9a-f]{4})|U([0-9a-f]{8}))")
_INVISIBLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x2800, 0x2800),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)  # fmt: skip


def _invisible(char: str) -> bool:
    return any(low <= ord(char) <= high for low, high in _INVISIBLE)


def _name_char(char: str) -> bool:
    category = unicodedata.category(char)
    return char == " " or (
        (category[0] == "L" or category in ("Nd", "Pc", "Pd", "Po")) and not _invisible(char)
    )


def _decoded(found: re.Match[str]) -> str:
    code = int(found.group(1) or found.group(2), 16)
    return chr(code) if code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF else found.group()


def decision(stored: str | None) -> tuple[str | None, bool]:
    """(looks_like, plain) of a stored username."""
    if stored is None:
        return None, False
    name = _ESCAPE.sub(_decoded, stored).strip()
    seen = unicodedata.normalize("NFKC", "".join(c for c in name if not _invisible(c)))
    seen = "".join(c for c in seen if _name_char(c))
    looks = unicodedata.normalize("NFC", seen.casefold()).strip()
    key = name.casefold()
    plain = (
        0 < len(name) <= 64
        and len(key) <= 64
        and all(_name_char(c) for c in name)
        and unicodedata.is_normalized("NFC", name)
        and unicodedata.normalize("NFKC", key).strip().casefold() == key
    )
    return (looks if 0 < len(looks) <= 64 else None), plain


def upgrade() -> None:
    with op.batch_alter_table("ha_user") as batch:
        batch.add_column(sa.Column("looks_like", sa.Text(), nullable=True))
        batch.add_column(sa.Column("plain", sa.Boolean(), server_default="0", nullable=False))
        batch.create_check_constraint(
            op.f("ck_ha_user_looks_like_len"), "looks_like IS NULL OR length(looks_like) <= 64"
        )
        batch.create_check_constraint(op.f("ck_ha_user_plain_bool"), "plain IN (0, 1)")
    bind = op.get_bind()
    for pk, username in bind.execute(sa.text("SELECT id, ha_username FROM ha_user")).all():
        looks, plain = decision(username)
        bind.execute(
            sa.text("UPDATE ha_user SET looks_like = :looks, plain = :plain WHERE id = :id"),
            {"looks": looks, "plain": plain, "id": pk},
        )


def downgrade() -> None:
    with op.batch_alter_table("ha_user") as batch:
        batch.drop_constraint(op.f("ck_ha_user_plain_bool"), type_="check")
        batch.drop_constraint(op.f("ck_ha_user_looks_like_len"), type_="check")
        batch.drop_column("plain")
        batch.drop_column("looks_like")
