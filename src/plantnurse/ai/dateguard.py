"""The date guard: A, R and B never carry a date or a clock time (ai-routes.md 3.6 rule 4).

Fenced values are stored user or model text and are not scanned. Rejection raises; nothing is stripped.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import strip_fences

_MONTHS = (
    "Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    "Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
)
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("iso_date", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    # "March 3", "March 3rd", "March 2026", "3 March", "3rd of March"
    (
        "written_date",
        re.compile(
            rf"\b(?:{_MONTHS})\.?\s+(?:\d{{1,2}}(?:st|nd|rd|th)?|\d{{4}})\b"
            rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\b"
        ),
    ),
    ("clock_time", re.compile(r"\b\d{1,2}:\d{2}\b")),
)


def check(part: str, text: str, allow: Sequence[str] = ()) -> None:
    """Raise DateGuardViolation when `text` (outside fences and allow-listed phrases) holds a date."""
    scanned = strip_fences(text)
    for phrase in allow:
        scanned = scanned.replace(phrase, " ")
    for kind, pattern in _PATTERNS:
        if pattern.search(scanned):
            raise DateGuardViolation(part, kind)
