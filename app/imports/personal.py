"""Personal-data detector for import profiles (IMPORT_PROFILES 17 bis, THREAT_MODEL PER-I1, COM-I1).

Fixed code, not configurable from a profile. It looks at every string of a profile for IBANs
(with check digits), runs of 8 or more digits, Spanish NIF/NIE (with control letter), e-mail
addresses and the aliases of the installation's holders. It reports the key path and the kind
of data and NEVER returns, logs or raises with the matched value.

Strict mode (catalog CI) additionally flags phone numbers (digits with separators, reported as
``digits``) and a short fixed list of very common given names (reported as ``holder_alias``).
All matching is linear in the text length (no backtracking patterns over unbounded input).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal

from app.imports.profile import ImportProfile
from app.imports.textnorm import fold_accents
from app.imports.types import PersonalDataHit

Kind = Literal["iban", "digits", "nif_nie", "email", "holder_alias"]

# IBAN length per country (ISO 13616). A candidate needs the exact length and a valid mod-97.
_IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22,
    "BR": 29, "BY": 28, "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28,
    "EE": 20, "EG": 29, "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23,
    "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IQ": 23, "IS": 26,
    "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20, "LU": 20,
    "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18,
    "NO": 15, "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24,
    "SC": 31, "SE": 24, "SI": 19, "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23, "TN": 24,
    "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}  # fmt: skip

_NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_NIF_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:([XYZxyz])([0-9]{7})|([0-9]{8}))[ \-]?([A-Za-z])(?![0-9A-Za-z])"
)
_DIGITS_RE = re.compile(r"[0-9]{8,}")
_PHONE_RE = re.compile(r"(?<![0-9])(?:\+|00)?[0-9](?:[ .\-]?[0-9]){8,}(?![0-9])")
_EMAIL_LOCAL = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._%+-")
_EMAIL_DOMAIN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-")
_IBAN_SKIP = frozenset(" -\u00a0")
_MIN_ALIAS_LEN = 3

# Very common given names (es/en), strict mode only. Ambiguous common words are left out.
_COMMON_NAMES = frozenset(
    {
        "antonio",
        "manuel",
        "jose",
        "francisco",
        "david",
        "juan",
        "javier",
        "daniel",
        "carlos",
        "miguel",
        "rafael",
        "pedro",
        "angel",
        "alejandro",
        "fernando",
        "sergio",
        "pablo",
        "jorge",
        "alberto",
        "luis",
        "ramon",
        "enrique",
        "andres",
        "diego",
        "adrian",
        "maria",
        "carmen",
        "josefa",
        "isabel",
        "ana",
        "laura",
        "cristina",
        "marta",
        "lucia",
        "elena",
        "paula",
        "sara",
        "raquel",
        "beatriz",
        "james",
        "john",
        "robert",
        "michael",
        "william",
        "richard",
        "thomas",
        "charles",
        "christopher",
        "matthew",
        "anthony",
        "mary",
        "patricia",
        "jennifer",
        "linda",
        "elizabeth",
        "barbara",
        "susan",
        "jessica",
        "sarah",
        "karen",
        "nancy",
    }
)

Span = tuple[int, int]


def _iban_spans(text: str) -> list[Span]:
    comp: list[str] = []
    index: list[int] = []
    for pos, ch in enumerate(text):
        if ch in _IBAN_SKIP:
            continue
        # One position per character (upper() can expand ß, ǰ, ﬁ); an IBAN is ASCII.
        comp.append(ch.upper() if ch.isascii() else "\0")
        index.append(pos)
    joined = "".join(comp)
    spans: list[Span] = []
    i = 0
    while i + 4 <= len(joined):
        length = _IBAN_LENGTHS.get(joined[i : i + 2])
        if (
            length is not None
            and i + length <= len(joined)
            and joined[i + 2 : i + 4].isdigit()
            and joined[i + 2 : i + 4].isascii()
        ):
            window = joined[i : i + length]
            if window.isascii() and window.isalnum() and _mod97_ok(window):
                spans.append((index[i], index[i + length - 1] + 1))
                i += length
                continue
        i += 1
    return spans


def _mod97_ok(iban: str) -> bool:
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def _nif_spans(text: str) -> list[Span]:
    spans: list[Span] = []
    for m in _NIF_RE.finditer(text):
        prefix, nie_digits, nif_digits, letter = m.groups()
        if prefix is not None:
            number = int(str("XYZ".index(prefix.upper())) + nie_digits)
        else:
            number = int(nif_digits)
        if _NIF_LETTERS[number % 23] == letter.upper():
            spans.append(m.span())
    return spans


def _email_spans(text: str) -> list[Span]:
    spans: list[Span] = []
    start = 0
    while (at := text.find("@", start)) != -1:
        left = at
        while left > 0 and text[left - 1] in _EMAIL_LOCAL:
            left -= 1
        right = at + 1
        while right < len(text) and text[right] in _EMAIL_DOMAIN:
            right += 1
        domain = text[at + 1 : right].strip(".-")
        if left < at and "." in domain and all(domain.split(".")):
            spans.append((left, right))
        start = at + 1
    return spans


def _digit_spans(text: str, strict: bool) -> list[Span]:
    spans = [m.span() for m in _DIGITS_RE.finditer(text)]
    if strict:
        spans += [m.span() for m in _PHONE_RE.finditer(text)]
    return spans


def _overlaps(span: Span, others: Sequence[Span]) -> bool:
    return any(span[0] < o[1] and o[0] < span[1] for o in others)


def _word_in(haystack: str, needle: str) -> bool:
    start = 0
    while (pos := haystack.find(needle, start)) != -1:
        before = haystack[pos - 1] if pos > 0 else " "
        end = pos + len(needle)
        after = haystack[end] if end < len(haystack) else " "
        if not before.isalnum() and not after.isalnum():
            return True
        start = pos + 1
    return False


def _has_alias(text: str, aliases: Sequence[str]) -> bool:
    folded = fold_accents(text)
    return any(_word_in(folded, alias) for alias in aliases)


def _has_common_name(text: str) -> bool:
    folded = fold_accents(text)
    words = re.split(r"[^a-z0-9]+", folded)
    return any(word in _COMMON_NAMES for word in words)


def _prepare_aliases(holder_names: Sequence[str]) -> list[str]:
    out = []
    for name in holder_names:
        folded = fold_accents(name)
        if len(folded) >= _MIN_ALIAS_LEN:
            out.append(folded)
    return out


def _kinds_in(text: str, aliases: Sequence[str], strict: bool) -> list[Kind]:
    if not text:
        return []
    kinds: list[Kind] = []
    iban = _iban_spans(text)
    nif = _nif_spans(text)
    email = _email_spans(text)
    if iban:
        kinds.append("iban")
    if nif:
        kinds.append("nif_nie")
    if email:
        kinds.append("email")
    covered = [*iban, *nif, *email]
    if any(not _overlaps(span, covered) for span in _digit_spans(text, strict)):
        kinds.append("digits")
    if _has_alias(text, aliases) or (strict and _has_common_name(text)):
        kinds.append("holder_alias")
    return kinds


def scan_text(
    text: str, key_path: str, holder_names: Sequence[str] = (), strict: bool = False
) -> list[PersonalDataHit]:
    """Scan free text (``meta.yaml``, a sample, YAML comments) as if it were one profile string."""
    aliases = _prepare_aliases(holder_names)
    return [PersonalDataHit(key_path, kind) for kind in _kinds_in(text, aliases, strict)]


def _walk(
    value: Any, path: str, aliases: Sequence[str], strict: bool, out: list[PersonalDataHit]
) -> None:
    if isinstance(value, str):
        out.extend(PersonalDataHit(path, kind) for kind in _kinds_in(value, aliases, strict))
    elif isinstance(value, dict):
        for key, child in value.items():
            _walk(child, f"{path}.{key}" if path else str(key), aliases, strict, out)
    elif isinstance(value, list | tuple):
        for i, child in enumerate(value):
            _walk(child, f"{path}[{i}]", aliases, strict, out)


def scan_personal_data(
    profile: ImportProfile, holder_names: Sequence[str], strict: bool = False
) -> list[PersonalDataHit]:
    """Report where a profile holds personal data (key path and kind; never the value).

    ``holder_names`` are the ``display_name``/alias of the installation's holders. Paths refer to
    the canonical form of the profile (``columns.date.header`` even if written as a plain string).
    ``strict=True`` is the catalog CI mode: every hit fails, and phones and common given names
    are also flagged.
    """
    aliases = _prepare_aliases(holder_names)
    hits: list[PersonalDataHit] = []
    _walk(profile.to_canonical_data(), "", aliases, strict, hits)
    return hits


def iban_spans(text: str) -> list[Span]:
    """Character spans of the IBAN-shaped sequences of ``text`` (used by the row parser)."""
    return _iban_spans(text)
