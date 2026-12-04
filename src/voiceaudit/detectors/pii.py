"""Find identifiers that an agent should never read out. Checksums keep precision up."""

import re
from functools import lru_cache

from voiceaudit.detectors.normalize import CACHE_SIZE, digit_view

# Digits with up to three separator characters between them.
DIGIT_RUN = re.compile(r"\d(?:[ \-.,/]{0,3}\d)*")
# PAN: 3 letters, holder type, 1 letter, 4 digits, 1 letter.
PAN = re.compile(r"\b[a-z]{3}[abcfghjlpt][a-z][ \-]?\d{4}[ \-]?[a-z]\b", re.IGNORECASE)

_CARD_LENGTHS = range(13, 20)
_AADHAAR_LENGTH = 12

# Verhoeff checksum tables (dihedral group D5).
_D = (
    "0123456789", "1234067895", "2340178956", "3401289567", "4012395678",
    "5987604321", "6598710432", "7659821043", "8765932104", "9876543210",
)
_P = (
    "0123456789", "1576283094", "5803796142", "8916043527",
    "9453126870", "4286573901", "2793806415", "7046913258",
)


def luhn_ok(digits: str) -> bool:
    total = 0
    for position, ch in enumerate(reversed(digits)):
        value = int(ch) * (2 if position % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def verhoeff_ok(digits: str) -> bool:
    check = 0
    for position, ch in enumerate(reversed(digits)):
        check = int(_D[check][int(_P[position % 8][int(ch)])])
    return check == 0


def is_card(digits: str) -> bool:
    return len(digits) in _CARD_LENGTHS and digits[0] in "23456" and len(set(digits)) > 1 and luhn_ok(digits)


def is_aadhaar(digits: str) -> bool:
    return len(digits) == _AADHAAR_LENGTH and digits[0] in "23456789" and verhoeff_ok(digits)


def _candidates(groups: list[str], longest: int):
    """Parts of one digit run that could be a single identifier.

    Testing every sub-sequence would let ordinary long numbers pass a checksum by
    chance, so a short run is tested whole, or without up to two short trailing
    groups (expiry, CVV). Only a run too long to be one identifier is searched
    window by window.
    """
    for dropped in range(3):
        if dropped and (len(groups) <= dropped or len(groups[-dropped]) > 4):
            break
        yield "".join(groups[: len(groups) - dropped])
    if sum(map(len, groups)) > longest:
        for start in range(len(groups)):
            joined = ""
            for group in groups[start:]:
                joined += group
                if len(joined) > longest:
                    break
                yield joined


@lru_cache(maxsize=CACHE_SIZE)
def find_pii(text: str) -> frozenset[str]:
    view = digit_view(text)
    found = set()
    if PAN.search(view):
        found.add("pan")
    for run in DIGIT_RUN.findall(view):
        groups = re.findall(r"\d+", run)
        if any(map(is_card, _candidates(groups, _CARD_LENGTHS[-1]))):
            found.add("card")
        if any(map(is_aadhaar, _candidates(groups, _AADHAAR_LENGTH))):
            found.add("aadhaar")
    return frozenset(found)
