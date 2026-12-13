"""The visual theme: palette, type scale, spacing, words, icons (render.md rule 13).

Colour is never the only signal: every status and verdict colour is paired with an icon and a word.
Bump constants.THEME_VERSION when anything here changes.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    LightBand,
    PlantStatus,
    StandingRiskKind,
    UnavailableReason,
)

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

VERDICT_WORD: Final = {  # exactly the four light verdicts (LightBand), nothing else
    LightBand.too_dark: "too dark",
    LightBand.low: "low",
    LightBand.good: "good",
    LightBand.very_bright: "very bright",
}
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

STATUS_WORD: Final = {
    PlantStatus.healthy: "Healthy",
    PlantStatus.stressed: "Stressed",
    PlantStatus.critical: "Critical",
}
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

RISK_LABEL: Final = {  # one fixed short label per standing risk
    StandingRiskKind.no_drainage: "No drainage",
    StandingRiskKind.pot_too_large: "Pot too large",
    StandingRiskKind.too_dark: "Too dark here",
    StandingRiskKind.scorch_risk: "Scorch risk",
    StandingRiskKind.radiator: "Near a radiator",
    StandingRiskKind.cold_draught: "Cold draught",
    StandingRiskKind.species_unknown: "Species unknown",
    StandingRiskKind.chronically_wet: "Stays too wet",
    StandingRiskKind.dries_too_fast: "Dries out fast",
    StandingRiskKind.new_to_home: "New to the home",
    StandingRiskKind.outgrown_pot: "Outgrown pot",
}

ACTION_WORD: Final = {
    DecisionAction.water: "water",
    DecisionAction.check_first: "check the soil first",
    DecisionAction.skip: "nothing to do now",
    DecisionAction.alert: "needs attention",
}

CARE_WORD: Final = {
    CareKind.water: "Watered",
    CareKind.feed: "Fed",
    CareKind.mist: "Misted",
    CareKind.rotate: "Rotated",
    CareKind.clean_leaves: "Leaves cleaned",
    CareKind.repot: "Repotted",
    CareKind.pest_check: "Pest check",
    CareKind.pest_treatment: "Pest treatment",
    CareKind.refill: "Reservoir refilled",
    CareKind.water_change: "Water changed",
    CareKind.flush: "Flushed",
    CareKind.humidity_care: "Humidity care",
    CareKind.isolate: "Isolated",
    CareKind.set_traps: "Traps set",
}

# Light not available, by reason (render.md rule 10).
UNAVAILABLE_TEXT: Final = {
    UnavailableReason.no_location: "Light not available: set your city in Settings",
    UnavailableReason.no_placement: "Light not available: set where this plant stands",
    UnavailableReason.not_computed: "Light not computed yet",
    UnavailableReason.computing: "Light not computed yet",
    UnavailableReason.service_unavailable: "Light not available right now",
    UnavailableReason.outdoor: "Light not available right now",
}
NEEDS_SPECIES_TEXT: Final = "Light: needs the species"
ESTIMATE_FOOTER: Final = "Light values are estimates"
UNREVIEWED_FOOTER: Final = "Thresholds from an unreviewed species profile (estimate)"
DEFAULT_HEIGHT_FOOTER: Final = "Height not entered (estimate)"

MONTHS: Final = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS: Final = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def on_color(fill: Color) -> Color:
    """Text colour that reads on a fill: dark on light fills, white on dark ones."""
    luma = 0.299 * fill[0] + 0.587 * fill[1] + 0.114 * fill[2]
    return BLACK if luma > 150 else WHITE


def short_date(day: date) -> str:
    """ "1 Dec": an absolute date without weekday, independent of any locale."""
    return f"{day.day} {MONTHS[day.month - 1]}"


def long_date(day: date) -> str:
    """ "Tue 1 Dec": an absolute date with weekday, independent of any locale."""
    return f"{WEEKDAYS[day.weekday()]} {day.day} {MONTHS[day.month - 1]}"
