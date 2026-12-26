"""Run modes (SPEC 8.6): Home Assistant Ingress or standalone. There is no mode without auth."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.textcheck import is_invisible


class Mode(StrEnum):
    INGRESS = "ingress"
    STANDALONE = "standalone"


class TlsMode(StrEnum):
    """Standalone TLS modes (SPEC 9.2); ``off`` is loopback only: there is no HTTP-on-LAN mode."""

    OFF = "off"
    PROXY = "proxy"
    CERT = "cert"
    SELF_SIGNED = "self-signed"


PROXY_IP: Final = "172.30.32.2"  # the Supervisor's Ingress proxy; a constant on purpose
LOOPBACK_HOSTS: Final = ("localhost", "127.0.0.1", "[::1]")
LOOPBACK_IPS: Final = frozenset({"127.0.0.1", "::1"})
MAX_ADMIN_NAMES: Final = 50
_INGRESS_PATH_RE: Final = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]{1,128}")
_HA_USER_ID_RE: Final = re.compile(r"[0-9a-f]{32}")


MAX_NAME_CHARS: Final = 64


def ha_name_key(value: str) -> str:
    """A username as Home Assistant compares it: ``strip().casefold()``, nothing else."""
    return value.strip().casefold()


def normalize_name(value: str) -> str:
    """The NFKC form of a name. For HA users it never binds or grants anything: a presented name
    that matches only after folding is a lookalike and is reported as a conflict (audit H-1)."""
    return unicodedata.normalize("NFKC", value).strip().casefold()


_NAME_PUNCTUATION: Final = frozenset({"Nd", "Pc", "Pd", "Po"})


def is_name_char(char: str) -> bool:
    """A character a plain username may hold: a letter, a decimal digit, punctuation that joins,
    dashes or other punctuation, or the ASCII space. An allowlist (audit H4-3): marks, symbols,
    other spaces and everything invisible are left out, whatever a font would draw for them."""
    if char == " ":
        return True
    category = unicodedata.category(char)
    return (category[0] == "L" or category in _NAME_PUNCTUATION) and not is_invisible(char)


def is_plain_name(value: str) -> bool:
    """Whether a HA username may bind an option admin or take a grant (audit H2-2, H4-3): only
    ``is_name_char`` characters, already NFC, and its key the same after NFKC. Anyone else is
    granted by the 32-character user id."""
    name = value.strip()
    key = ha_name_key(name)
    return (
        1 <= len(name) <= MAX_NAME_CHARS
        and len(key) <= MAX_NAME_CHARS
        and all(is_name_char(c) for c in name)
        and unicodedata.is_normalized("NFC", name)
        and normalize_name(key) == key
    )


class _OptionsFile(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)

    admins: list[str] = Field(default_factory=list, max_length=MAX_ADMIN_NAMES)
    accept_new_keys: bool = False

    @field_validator("admins")
    @classmethod
    def _names(cls, value: list[str]) -> list[str]:
        # What 0.1.0.dev14 refused stops the start; anything it accepted never does.
        for name in value:
            clean = normalize_name(name)
            if not 1 <= len(clean) <= MAX_NAME_CHARS or any(
                unicodedata.category(c)[0] == "C" for c in clean
            ):
                raise ValueError("admin name")
        return value


@dataclass(frozen=True)
class AddonOptions:
    """``/data/options.json`` of the add-on; only Home Assistant administrators edit it."""

    admins: tuple[str, ...]  # normalised HA usernames (9.1) that may bind an administrator
    # Entries that are not plain names (``is_plain_name``): they bind nobody. Position in the
    # option (from 1) and the form 0.1.0.dev14 stored, so that a binding made then still counts.
    refused: tuple[tuple[int, str], ...] = ()
    accept_new_keys: bool = False  # see `app/db/datadir.py`


def load_addon_options(path: Path) -> AddonOptions | None:
    """The add-on options, or None if the file does not exist. Invalid content is an error."""
    try:
        raw = path.read_text("utf-8")
    except FileNotFoundError:
        return None
    try:
        parsed = _OptionsFile.model_validate(json.loads(raw))
    except (ValidationError, ValueError):
        raise ValueError("E_ADDON_OPTIONS") from None
    admins: dict[str, None] = {}  # in order, without repeats
    refused: list[tuple[int, str]] = []
    for position, name in enumerate(parsed.admins, start=1):
        if is_plain_name(name):
            admins[ha_name_key(name)] = None
        else:
            refused.append((position, normalize_name(name)))
    return AddonOptions(
        admins=tuple(admins), refused=tuple(refused), accept_new_keys=parsed.accept_new_keys
    )


def detect_mode(env: Mapping[str, str], addon_options: AddonOptions | None) -> Mode:
    """INGRESS only if ``SUPERVISOR_TOKEN`` and the add-on options exist (THREAT_MODEL ING-T1)."""
    if env.get("SUPERVISOR_TOKEN") and addon_options is not None:
        return Mode.INGRESS
    return Mode.STANDALONE


def valid_ingress_path(value: str | None) -> str | None:
    """``X-Ingress-Path`` validated with the fixed rule of SPEC 9, or None."""
    if value is not None and _INGRESS_PATH_RE.fullmatch(value):
        return value
    return None


def valid_ha_user_id(value: str | None) -> str | None:
    if value is not None and _HA_USER_ID_RE.fullmatch(value):
        return value
    return None
