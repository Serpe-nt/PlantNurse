# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""Display-ready texts of the care package: risks, check wording, technique notes (care-advisor.md 1).

Section 4 strings and the outdoor not_available text are normative; the rest is starting wording.
"""

from __future__ import annotations

from datetime import date

from plantnurse.care import constants as k
from plantnurse.domain.care_advisor import CheckAnswer, CheckWording
from plantnurse.domain.enums import (
    CheckKind,
    GrowingMedium,
    ReadingLevel,
    ReadingMeaning,
    StandingRiskKind,
    WateringSensitivity,
)

K = StandingRiskKind
RISK_TEXT: dict[StandingRiskKind, tuple[str, str]] = {
    K.no_drainage: (
        "Water cannot drain out of this pot, so the roots can sit in water.",
        "Repot into a pot with a drainage hole, or water in small measured amounts.",
    ),
    K.pot_too_large: (
        "The pot is much larger than the plant, so the soil stays wet for long (estimate).",
        "Repot into a pot about 2–5 cm wider than the root ball at the next repot.",
    ),
    K.too_dark: (
        "Even in the brightest months this spot gets less light than the plant needs to survive (estimate).",
        "Move it to a brighter spot; see Light for where.",
    ),
    K.scorch_risk: (
        "Strong direct sun here can burn the leaves (estimate).",
        "Move it back from the window or shade it at midday; see Light.",
    ),
    K.radiator: (
        "It stands next to a radiator during the heating season: hot, dry air.",
        "Move it at least a metre away from the radiator until spring.",
    ),
    K.cold_draught: (
        "Frost is forecast and a window that is opened for airing is close by (estimate).",
        "Keep that window closed or move the plant away from it while it is freezing.",
    ),
    K.species_unknown: (
        "The species is unknown, so care uses cautious general rules.",
        "Send a clear photo or type its name to identify it.",
    ),
    K.chronically_wet: (
        "The soil was still wet at the due day in two cycles in a row (estimate).",
        "Check drainage and pot size; water only when the check says dry.",
    ),
    K.dries_too_fast: (
        "The soil dried out early twice in recent cycles (estimate).",
        "Check whether the pot is too small or the spot too hot; a larger pot may help.",
    ),
    K.new_to_home: (
        "New plants can bring pests with them.",
        "Keep it a little apart and check it for pests at one and two weeks.",
    ),
    K.outgrown_pot: (
        "The plant is more than three times as tall as its pot is wide, so the roots have likely filled the pot (estimate).",
        "Repot into a pot about 2–5 cm wider in spring, when it starts growing again.",
    ),
}
# is_estimate per kind (care-advisor.md 2.1); a diagnosis-noticed risk is always an estimate
ESTIMATE_KINDS = frozenset(
    {
        K.pot_too_large,
        K.too_dark,
        K.scorch_risk,
        K.cold_draught,
        K.chronically_wet,
        K.dries_too_fast,
        K.outgrown_pot,
    }
)

GNAT_NOTE = "Fungus gnats: let the top 2–3 cm dry before watering."
OUTDOOR_TEXT = "Spot comparison is for indoor plants."
UNAVAILABLE_TEXT = "Light advice is not available yet."
REPORT_LINE = "Your monthly plant report is ready — open it from Home."
REPOT_HELD = "Repotting adds stress to a struggling plant."
MOVE_HELD = "Keep it in one place for the first two weeks."
WATER_HELD = "Check the soil first"
FEED_HELD = "No feeding for now"
CHECKPOINT_WORDING = "Check how it looks."
PHOTO_TEXT = "Progress photo, same angle as last time."
RISK_PHOTO_TEXT = "Monthly photo, same angle as last time, to see how it copes."
AMOUNT_UP = "Amount tuned up {p}%: it dried out early before."
AMOUNT_DOWN = "Amount tuned down {p}%: the soil stayed wet too long."
PATTERN_LEAD = "Several plants here show problems at once."
PATTERN_TEXT = {
    "radiator": "The likely cause is the radiator: move them at least a metre away until spring.",
    "cold_draught": "The likely cause is cold air from the window: keep it closed while it is freezing.",
    "too_dark": "The likely cause is too little light: see Light for brighter spots.",
    "scorch_risk": "The likely cause is strong sun: move them back from the window at midday.",
    "dry_heated_air": "The likely cause is dry heated air: group them and raise the humidity.",
    "unknown": "Look for a shared cause: heating, draughts, light or pests.",
}


def date_text(day: date) -> str:
    """ "Thu 3 Dec", household-local (care-advisor.md 1 rule 1)."""
    return f"{day:%a} {day.day} {day:%b}"


def month_name(month: int) -> str:
    return date(2000, month, 1).strftime("%B")


_L, _M = ReadingLevel, ReadingMeaning


def _row(
    rows: list[tuple[ReadingLevel, ReadingMeaning, str, str | None]],
) -> tuple[CheckAnswer, CheckAnswer, CheckAnswer]:
    a, b, c = (
        CheckAnswer(level=lv, meaning=m, label=label, not_yet_label=nyl)
        for lv, m, label, nyl in rows
    )
    return a, b, c


_WET = (_L.wet, _M.veto, "Wet", "Not yet: wet")
ROWS: dict[CheckKind, tuple[str, str, tuple[CheckAnswer, CheckAnswer, CheckAnswer]]] = {
    CheckKind.top_2cm: (
        "Top 2 cm",
        "How does the top 2 cm of soil feel?",
        _row(
            [
                (_L.dry, _M.ready, "Dry", None),
                (_L.still_moist, _M.not_ready, "Still moist", "Not yet: still moist"),
                _WET,
            ]
        ),
    ),
    CheckKind.finger_depth: (
        "A finger deep",
        "How does the soil feel a finger deep (the top third of the pot)?",
        _row(
            [
                (_L.dry, _M.ready, "Dry", None),
                (_L.moist, _M.not_ready, "Moist", "Not yet: moist"),
                _WET,
            ]
        ),
    ),
    CheckKind.whole_pot: (
        "Whole pot",
        "Is the soil dry all the way to the bottom of the pot?",
        _row(
            [
                (_L.dry_through, _M.ready, "Dry through", None),
                (_L.moist_below, _M.not_ready, "Moist below", "Not yet: moist below"),
                _WET,
            ]
        ),
    ),
    CheckKind.bark_weight: (
        "Pot weight and roots",
        "How heavy is the pot, and what colour are the roots?",
        _row(
            [
                (_L.light_silvery, _M.ready, "Light and silvery", None),
                (
                    _L.heavy_or_green,
                    _M.not_ready,
                    "Still heavy or green",
                    "Not yet: still heavy or green",
                ),
                _WET,
            ]
        ),
    ),
    CheckKind.reservoir: (
        "Reservoir",
        "How full is the reservoir?",
        _row(
            [
                (_L.empty, _M.ready, "Empty", None),
                (_L.low, _M.ready, "Low", None),
                (_L.fine, _M.veto, "Fine", "Not yet: reservoir fine"),
            ]
        ),
    ),
}
FIXED_HINTS = {
    CheckKind.whole_pot: "Push a wooden skewer to the bottom, or lift the pot.",
    CheckKind.bark_weight: "Lift the pot and look at the roots through the clear pot.",
    CheckKind.reservoir: "Look at the water level indicator.",
}


def check_kind_of(
    medium: GrowingMedium, sensitivity: WateringSensitivity | None
) -> CheckKind | None:
    """None for water culture (never checked); unknown medium is soil, unknown class is average."""
    if medium is GrowingMedium.water_culture:
        return None
    if medium is GrowingMedium.bark:
        return CheckKind.bark_weight
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return CheckKind.reservoir
    if sensitivity is WateringSensitivity.moisture_loving:
        return CheckKind.top_2cm
    if sensitivity is WateringSensitivity.drought_tolerant:
        return CheckKind.whole_pot
    return CheckKind.finger_depth


def method_hint(kind: CheckKind, diameter: float | None) -> str:
    if kind in FIXED_HINTS:
        return FIXED_HINTS[kind]
    if diameter is None:
        return "Use a finger, or a wooden skewer in a deep pot."
    if diameter < k.HINT_SHALLOW_CM:
        return "Use a finger."
    if diameter <= k.HINT_DEEP_CM:
        return "Use a wooden skewer."
    return "Use a wooden skewer, or lift the pot."


def wording_for(
    medium: GrowingMedium,
    sensitivity: WateringSensitivity | None,
    diameter: float | None,
    note: str | None = None,
) -> CheckWording | None:
    kind = check_kind_of(medium, sensitivity)
    if kind is None:
        return None
    short, question, answers = ROWS[kind]
    return CheckWording(
        check_kind=kind,
        key=f"check.{kind.value}",
        short=short,
        question=question,
        answers=answers,
        method_hint=method_hint(kind, diameter),
        note=note,
    )
