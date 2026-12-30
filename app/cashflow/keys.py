"""Counterparty keys (SPEC 5.11): a keyed hash, so that no counterparty text ever travels in a
URL, a log or the table of planned items (THREAT_MODEL WEB-I2)."""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Final, Literal

from app.core.suggest import significant_words
from app.core.textnorm import normalize_text, search_fold

# «Nº Recibo», «N.º de factura», «Num. recibo», «Receipt no.», «Invoice number»: what follows is
# the number of that receipt, and it may have letters that change every month. Folded text.
_NUMBERED: Final = re.compile(
    r"\b(?:(?:n\.?\s?[o\u00b0]|n|num|numero|number)[.:\s]{0,3}(?:del?\s)?(?:recibo|factura)"
    r"|(?:receipt|invoice)\s(?:no|number|num|nr))\b"
)
# where the number ends: the next label. What comes after it names the charge again.
_NEXT_LABEL: Final = re.compile(
    r"\b(?:ref|refer|referencia|reference|mandato|mandate|concepto|emisor|acreedor|creditor"
    r"|titular)\b"
)
_GENERIC: Final = frozenset(
    {
        "recibo", "recibos", "adeudo", "adeudos", "cargo", "cargos", "pago", "pagos", "factura",
        "domiciliado", "domiciliacion", "sepa", "direct", "debit", "receipt", "invoice",
        "payment", "bill", "de", "del", "la", "el", "por", "su", "core", "transferencia",
        "transfer", "compra", "purchase", "cuota", "abono", "ingreso", "suministro", "suministros",
        "servicio", "servicios", "service", "tarjeta", "card", "bizum", "orden", "order",
        "operacion", "movimiento", "devolucion", "anulacion", "refund", "domiciliada", "periodico",
        "mensual", "monthly", "periodica", "cobro", "gasto", "liquidacion", "emitida", "emitido",
        "recibida", "recibido", "favor", "con", "en", "a", "al", "los", "las", "to", "from", "the",
        "of", "for", "by", "with", "charge", "seguro", "poliza", "online", "web",
    }
)  # fmt: skip
_LABELS: Final = frozenset(
    {"ref", "refer", "referencia", "reference", "mandato", "mandate", "concepto", "emisor",
     "acreedor", "creditor", "titular", "sa", "sl", "sau", "slu", "no", "num", "numero", "number"}
)  # fmt: skip
_MAX_TEXT: Final = 500  # as `significant_words`


def without_receipt_number(value: str | None) -> str | None:
    """``value`` without the number of the receipt, for texts that carry one with letters: the
    charge of each month has another. Only what is between «Nº recibo» and the next label goes,
    and with nothing that names the charge before it, only the words that look like a code."""
    if not value:
        return value
    text = search_fold(value[:_MAX_TEXT])
    found = _NUMBERED.search(text)
    if found is None:
        return value
    before, after = text[: found.start()], text[found.end() :]
    label = _NEXT_LABEL.search(after)
    number, rest = (
        (after, "") if label is None else (after[: label.start()], after[label.start() :])
    )
    if not any(c.isdigit() for c in number):  # «no recibo…» says something else
        return value
    if not set(significant_words(before)) - _GENERIC:
        # nothing before says whose it is: it may be said after the number
        words = number.split()
        number = " ".join(w for w in words[1:] if not any(c.isdigit() for c in w))
        rest = f"{number} {rest}"
    return f"{before} {rest}"


def text_words(counterparty: str | None, description: str | None) -> tuple[str, ...]:
    """The words that name a group of movements: those of the counterparty, or else of the
    description, without numbers and references. Empty when there are none."""
    return significant_words(without_receipt_number(counterparty)) or significant_words(
        without_receipt_number(description)
    )


def naming_words(counterparty: str | None, description: str | None) -> tuple[str, ...]:
    """The words of `text_words` that say whose the charge is: neither «receipt» nor «mandate»,
    which are in those of every company."""
    return tuple(
        w for w in text_words(counterparty, description) if w not in _GENERIC and w not in _LABELS
    )


def text_key_before(secret: bytes, counterparty: str | None, description: str | None) -> str | None:
    """`text_key` as it was up to 1.1.0, with the letters of the receipt numbers. Only to find
    what was stored with it (`app.budget.upgrade`)."""
    words = significant_words(counterparty) or significant_words(description)
    return cp_key(secret, " ".join(words), field="text") if words else None


def text_key(secret: bytes, counterparty: str | None, description: str | None) -> str | None:
    """Key of the counterparty, or else of the description, without numbers and references: the
    charges of the same service with a different reference each time share it (SPEC 5.8.3)."""
    words = text_words(counterparty, description)
    return cp_key(secret, " ".join(words), field="text") if words else None


def cp_key(secret: bytes, text: str, *, field: Literal["cp", "desc", "text"] = "cp") -> str:
    """HMAC-SHA256(secret.key, field + NUL + normalized text), 64 hex characters."""
    message = f"{field}\x00{normalize_text(text)}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()
