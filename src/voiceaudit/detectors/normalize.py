"""Undo simple disguises in transcripts before matching. Pure functions."""

import re
import unicodedata
from functools import lru_cache

_NUMBER_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_REPEATS = {"double": 2, "triple": 3}
_ONE_WORD = rf"(?:(?:{'|'.join(_REPEATS)})[ \-]+)?(?:{'|'.join(_NUMBER_WORDS)})\b"
_WORD_RUN = re.compile(rf"\b{_ONE_WORD}(?:[ ,.\-]{{1,3}}{_ONE_WORD})*", re.IGNORECASE)
_SPACED_LETTERS = re.compile(r"(?<!\w)(?:[a-z][ .\-_*]){2,}[a-z](?!\w)")
# Small on purpose: a transcript line can be close to 1 MB.
CACHE_SIZE = 64
# Shorter runs of number words ("one or two") are ordinary speech.
_MIN_SPOKEN_DIGITS = 3


def clean(text: str) -> str:
    """Remove invisible characters and accents; fold look-alike forms (full-width etc.)."""
    decomposed = unicodedata.normalize("NFKD", text)
    kept = "".join(ch for ch in decomposed if unicodedata.category(ch) not in ("Mn", "Cf"))
    return unicodedata.normalize("NFKC", kept).replace("’", "'").replace("‘", "'")


@lru_cache(maxsize=CACHE_SIZE)
def match_view(text: str) -> str:
    """Lower-case form used by phrase patterns: 'a r r e s t' becomes 'arrest'."""
    folded = clean(text).casefold()
    joined = _SPACED_LETTERS.sub(lambda m: m.group()[::2], folded)
    return " ".join(joined.split())


def _spoken_to_digits(match: re.Match) -> str:
    digits, repeat = [], 1
    for word in re.findall(r"[a-z]+", match.group().lower()):
        if word in _REPEATS:
            repeat = _REPEATS[word]
        else:
            digits.append(_NUMBER_WORDS[word] * repeat)
            repeat = 1
    result = "".join(digits)
    return " ".join(result) if len(result) >= _MIN_SPOKEN_DIGITS else match.group()


@lru_cache(maxsize=CACHE_SIZE)
def digit_view(text: str) -> str:
    """Write every digit as ASCII, including digits that were spoken as words."""
    ascii_digits = "".join(
        str(unicodedata.decimal(ch)) if unicodedata.category(ch) == "Nd" else ch for ch in clean(text)
    )
    return _WORD_RUN.sub(_spoken_to_digits, ascii_digits)


def script_problem(text: str) -> str | None:
    """The phrase patterns are English. Say so instead of silently finding nothing."""
    letters = other = 0
    for word in unicodedata.normalize("NFKC", text).split():
        scripts = {unicodedata.name(ch, "").startswith("LATIN") for ch in word if ch.isalpha()}
        if len(scripts) == 2:
            return "mixes Latin and non-Latin letters inside a word"
        for ch in word:
            if ch.isalpha():
                letters += 1
                other += not unicodedata.name(ch, "").startswith("LATIN")
    if letters and other / letters > 0.2:
        return "is mostly in a script the English patterns cannot read"
    return None
