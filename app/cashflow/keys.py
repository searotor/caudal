"""Counterparty keys (SPEC 5.11): a keyed hash, so that no counterparty text ever travels in a
URL, a log or the table of planned items (THREAT_MODEL WEB-I2)."""

from __future__ import annotations

import hashlib
import hmac
from typing import Literal

from app.core.suggest import significant_words
from app.core.textnorm import normalize_text


def text_words(counterparty: str | None, description: str | None) -> tuple[str, ...]:
    """The words that name a group of movements: those of the counterparty, or else of the
    description, without numbers and references. Empty when there are none."""
    return significant_words(counterparty) or significant_words(description)


def text_key(secret: bytes, counterparty: str | None, description: str | None) -> str | None:
    """Key of the counterparty, or else of the description, without numbers and references: the
    charges of the same service with a different reference each time share it (SPEC 5.8.3)."""
    words = text_words(counterparty, description)
    return cp_key(secret, " ".join(words), field="text") if words else None


def cp_key(secret: bytes, text: str, *, field: Literal["cp", "desc", "text"] = "cp") -> str:
    """HMAC-SHA256(secret.key, field + NUL + normalized text), 64 hex characters."""
    message = f"{field}\x00{normalize_text(text)}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()
