"""The visual theme: palette, type scale, spacing, words, icons (render.md rule 13).

Colour is never the only signal: every status and verdict colour is paired with an icon and a word.
The words themselves live in render/copy.py; the English constants here are for callers without a language.
Bump constants.THEME_VERSION when anything here changes.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    Language,
    LightBand,
    PlantStatus,
    StandingRiskKind,
    UnavailableReason,
)
from plantnurse.i18n import fmt_date
from plantnurse.render import copy

type Color = tuple[int, int, int] | tuple[int, int, int, int]

# palette
BACKGROUND: Final[Color] = (247, 245, 238)  # flat page colour when no backdrop art is approved
PANEL: Final[Color] = (255, 255, 255)  # cards and panels
PANEL_SOFT: Final[Color] = (255, 255, 255, 232)  # panel over backdrop art, a little see-through
INK: Final[Color] = (33, 41, 37)  # main text
MUTED: Final[Color] = (98, 108, 102)  # secondary text
LINE: Final[Color] = (205, 208, 200)  # hairlines, axes, empty slots
ACCENT: Final[Color] = (46, 125, 84)  # titles, bars, the theme green
WINDOW: Final[Color] = (79, 148, 205)  # windows on the room map
FLOOR: Final[Color] = (236, 232, 220)  # room floor
WALL: Final[Color] = (70, 76, 72)  # room walls
SUN: Final[Color] = (230, 150, 30)  # sun path and the direct-sun series
WHITE: Final[Color] = (255, 255, 255)
BLACK: Final[Color] = (20, 24, 22)
GOOD_LINE: Final[Color] = (46, 125, 84)  # good-growth threshold line
SURVIVAL_LINE: Final[Color] = (192, 57, 43)  # survival threshold line
UNKNOWN: Final[Color] = (138, 143, 150)  # no verdict available

# type scale (pixels at the final image size)
SIZE_TITLE: Final[int] = 52
SIZE_HEADING: Final[int] = 36
SIZE_BODY: Final[int] = 30
SIZE_SMALL: Final[int] = 24
SIZE_TINY: Final[int] = 20
SIZE_MIN: Final[int] = 16  # the smallest text any image draws

# spacing and shape
MARGIN: Final[int] = 48  # outer margin of every image
GAP: Final[int] = 16  # default gap between blocks
RADIUS: Final[int] = 28  # corner radius of panels and photos

# The English words, for callers and tests that hold no language; images are drawn through render.copy.
VERDICT_WORD: Final = {
    band: copy.verdict_word(Language.en, band) for band in LightBand
}  # exactly the four verdicts
VERDICT_COLOR: Final[dict[LightBand, Color]] = {
    LightBand.too_dark: (84, 99, 140),
    LightBand.low: (232, 176, 56),
    LightBand.good: (46, 125, 84),
    LightBand.very_bright: (226, 108, 40),
}
VERDICT_ICON: Final = {
    LightBand.too_dark: "down",
    LightBand.low: "half",
    LightBand.good: "check",
    LightBand.very_bright: "sun",
}
SCORCH_COLOR: Final[Color] = (190, 40, 40)  # scorch warning, always with a warning icon

STATUS_WORD: Final = {s: copy.status_word(Language.en, s) for s in PlantStatus}
STATUS_COLOR: Final[dict[PlantStatus, Color]] = {
    PlantStatus.healthy: (46, 125, 84),
    PlantStatus.stressed: (201, 138, 27),
    PlantStatus.critical: (192, 57, 43),
}
STATUS_ICON: Final = {
    PlantStatus.healthy: "check",
    PlantStatus.stressed: "warn",
    PlantStatus.critical: "cross",
}

RISK_LABEL: Final = {
    k: copy.risk_label(Language.en, k) for k in StandingRiskKind
}  # one fixed short label each

ACTION_WORD: Final = {a: copy.action_word(Language.en, a) for a in DecisionAction}

CARE_WORD: Final = {k: copy.care_word(Language.en, k) for k in CareKind}

# Light not available, by reason (render.md rule 10), and the footers, in English.
UNAVAILABLE_TEXT: Final = {r: copy.unavailable_text(Language.en, r) for r in UnavailableReason}
NEEDS_SPECIES_TEXT: Final = copy.t(Language.en, "needs_species")
ESTIMATE_FOOTER: Final = copy.t(Language.en, "footer.estimate")
UNREVIEWED_FOOTER: Final = copy.estimate(Language.en, copy.t(Language.en, "footer.unreviewed"))
DEFAULT_HEIGHT_FOOTER: Final = copy.estimate(Language.en, copy.t(Language.en, "footer.height"))


def _linear(v: int) -> float:
    s = v / 255
    return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4


def _luminance(c: Color) -> float:
    """WCAG relative luminance."""
    return 0.2126 * _linear(c[0]) + 0.7152 * _linear(c[1]) + 0.0722 * _linear(c[2])


def contrast_ratio(a: Color, b: Color) -> float:
    """WCAG contrast ratio of two colours, 1 to 21."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def on_color(fill: Color) -> Color:
    """Text colour that reads on a fill: whichever of dark and white has the higher WCAG contrast."""
    return BLACK if contrast_ratio(BLACK, fill) >= contrast_ratio(WHITE, fill) else WHITE


def short_date(day: date, lang: Language = Language.en) -> str:
    """ "1 Dec": an absolute date without weekday, independent of any locale."""
    return fmt_date(lang, day, "day_short")


def long_date(day: date, lang: Language = Language.en) -> str:
    """ "Tue 1 Dec": an absolute date with weekday, independent of any locale."""
    return fmt_date(lang, day, "day")
