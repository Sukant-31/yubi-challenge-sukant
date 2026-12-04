"""Mask identifiers in any input text that goes into a report.

Deliberately blunt: every number is masked, so the guarantee is simple to state
and test. Names and street addresses are NOT detected.
"""

import re

from voiceaudit.detectors.normalize import digit_view
from voiceaudit.detectors.pii import DIGIT_RUN, PAN

# Bounded repeats keep this linear on very long input.
_EMAIL = re.compile(r"[\w.+\-]{1,64}@[\w\-]{1,63}(?:\.[\w\-]{1,63}){1,5}")
MAX_EXCERPT = 200


def redact(text: str, limit: int = MAX_EXCERPT) -> str:
    masked = digit_view(text)
    masked = _EMAIL.sub("[email]", masked)
    masked = PAN.sub("[pan]", masked)
    masked = DIGIT_RUN.sub("[number]", masked)
    # Anything numeric that is not a decimal digit (e.g. Chinese numerals).
    masked = "".join("#" if ch.isnumeric() else ch for ch in masked)
    # Cut only after masking, so a cut can never expose half of an identifier.
    return masked if len(masked) <= limit else masked[:limit] + "..."
