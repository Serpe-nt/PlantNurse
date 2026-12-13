"""Typed sizes: what a member may type for a pot and for the plant itself, in centimetres."""

from __future__ import annotations

import math
import re
from typing import Final

SIZE_MIN_CM: Final = 1.0  # smallest number accepted in any typed size
POT_MAX_CM: Final = 200.0  # largest pot width, depth or height (the services' limit)
PLANT_HEIGHT_MAX_CM: Final = 1000.0  # tallest plant (the services' limit)
PLANT_WIDTH_MAX_CM: Final = 500.0  # widest canopy accepted
PLANT_HEIGHT_CONFIRM_BELOW_CM: Final = (
    5.0  # a typed plant height under this is asked about before it is kept
)
POT_WIDTH_CONFIRM_BELOW_CM: Final = 4.0  # likewise a typed pot width
SEPARATOR_HINT: Final = "Please type it without a separator, like 1000."
POT_HINT: Final = "Please type the size in cm, like 18 x 16 (width x height)."
PLANT_HEIGHT_HINT: Final = "Please type the height in cm, a number from 1 to 1000."
PLANT_WIDTH_HINT: Final = "Please type the width in cm, a number from 1 to 500."

_NUMBER = r"(\d+(?:[.,]\d+)?)"
_THOUSANDS = re.compile(r"\d,\d{3}(?!\d)")  # 1,000 read as a decimal would be 1 cm
_POT = re.compile(rf"{_NUMBER}(?:\s*[x\u00d7*]\s*{_NUMBER}){{0,2}}\s*(?:cm)?", re.IGNORECASE)
_ONE = re.compile(rf"{_NUMBER}\s*(?:cm)?", re.IGNORECASE)


def has_separator(text: str) -> bool:
    """A comma followed by exactly three digits: a thousands separator, not a decimal."""
    return _THOUSANDS.search(text) is not None


def _num(raw: str) -> float:
    return float(raw.replace(",", "."))


def parse_pot(text: str) -> tuple[float, float | None] | None:
    """'W', 'W x H' (round) or 'W x D x H' (square or rectangular) to (diameter cm, height cm or None)."""
    text = text.strip()
    if _POT.fullmatch(text) is None or has_separator(text):
        return None
    values = [_num(n) for n in re.findall(_NUMBER, text)]
    if not all(SIZE_MIN_CM <= v <= POT_MAX_CM for v in values):
        return None
    if len(values) == 3:  # the round pot of equal area: 2 * sqrt(W * D / pi)
        width = round(2 * math.sqrt(values[0] * values[1] / math.pi), 1)
        if width > POT_MAX_CM:
            return None
        return width, values[2]
    return values[0], values[1] if len(values) == 2 else None


def parse_cm(text: str, maximum: float) -> float | None:
    """One number of centimetres from 1 to maximum, or None."""
    found = _ONE.fullmatch(text.strip())
    if found is None or has_separator(text):
        return None
    value = _num(found.group(1))
    return value if SIZE_MIN_CM <= value <= maximum else None
