"""Display-ready texts of the care package: risks, check wording, technique notes (care-advisor.md 1).

The words live in `care/copy.py`; this module picks them for a reader's language. Section 4 strings and
the outdoor not_available text are normative in English; the rest is starting wording.
"""

from __future__ import annotations

from datetime import date

from plantnurse.care import constants as k
from plantnurse.care.copy import CARE
from plantnurse.domain.care_advisor import CheckAnswer, CheckWording
from plantnurse.domain.enums import (
    CheckKind,
    GrowingMedium,
    Language,
    ReadingLevel,
    ReadingMeaning,
    StandingRiskKind,
    WateringSensitivity,
)
from plantnurse.i18n import fmt_date

EN = Language.en  # what is stored, hashed or sent to the AI is English (i18n.md rule 3.8)
K = StandingRiskKind


def risk_text(lang: Language, kind: StandingRiskKind) -> tuple[str, str]:
    """(explanation, fix) of a standing risk."""
    return CARE.t(lang, f"risk.{kind.value}.explanation"), CARE.t(lang, f"risk.{kind.value}.fix")


# English texts, for the places that store them (task payloads) and for the tests that name them
RISK_TEXT: dict[StandingRiskKind, tuple[str, str]] = {kind: risk_text(EN, kind) for kind in K}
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

PATTERN_LEAD = CARE.t(EN, "pattern.lead")
PATTERN_TEXT = {
    cause: CARE.t(EN, f"pattern.{cause}")
    for cause in (*k.PATTERN_CAUSES, "dry_heated_air", "unknown")
}
REPOT_HELD = CARE.t(EN, "plan.repot_held")


def pattern_text(lang: Language, cause: str) -> str:
    return f"{CARE.t(lang, 'pattern.lead')} {CARE.t(lang, f'pattern.{cause}')}"


def date_text(lang: Language, day: date) -> str:
    """ "Thu 3 Dec", household-local (care-advisor.md 1 rule 1)."""
    return fmt_date(lang, day, "day")


def month_name(lang: Language, month: int) -> str:
    """The month alone, as a name: "December", "грудень"."""
    return fmt_date(lang, date(2000, month, 1), "month_name")


def month_of(lang: Language, month: int) -> str:
    """The month alone after "from": "July", "липня"."""
    return fmt_date(lang, date(2000, month, 1), "month_of")


_L, _M = ReadingLevel, ReadingMeaning
# (level, meaning) of the three answers of each check, in order (care-rules.md 1)
ROWS: dict[CheckKind, tuple[tuple[ReadingLevel, ReadingMeaning], ...]] = {
    CheckKind.top_2cm: ((_L.dry, _M.ready), (_L.still_moist, _M.not_ready), (_L.wet, _M.veto)),
    CheckKind.finger_depth: ((_L.dry, _M.ready), (_L.moist, _M.not_ready), (_L.wet, _M.veto)),
    CheckKind.whole_pot: (
        (_L.dry_through, _M.ready),
        (_L.moist_below, _M.not_ready),
        (_L.wet, _M.veto),
    ),
    CheckKind.bark_weight: (
        (_L.light_silvery, _M.ready),
        (_L.heavy_or_green, _M.not_ready),
        (_L.wet, _M.veto),
    ),
    CheckKind.reservoir: ((_L.empty, _M.ready), (_L.low, _M.ready), (_L.fine, _M.veto)),
}
FIXED_HINTS = {
    CheckKind.whole_pot: "hint.whole_pot",
    CheckKind.bark_weight: "hint.bark_weight",
    CheckKind.reservoir: "hint.reservoir",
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


def method_hint(kind: CheckKind, diameter: float | None, lang: Language = EN) -> str:
    if kind in FIXED_HINTS:
        return CARE.t(lang, FIXED_HINTS[kind])
    if diameter is None:
        return CARE.t(lang, "hint.finger_or_skewer")
    if diameter < k.HINT_SHALLOW_CM:
        return CARE.t(lang, "hint.finger")
    if diameter <= k.HINT_DEEP_CM:
        return CARE.t(lang, "hint.skewer")
    return CARE.t(lang, "hint.skewer_or_lift")


def wording_for(
    medium: GrowingMedium,
    sensitivity: WateringSensitivity | None,
    diameter: float | None,
    *,
    gnats: bool = False,
    lang: Language = EN,
) -> CheckWording | None:
    kind = check_kind_of(medium, sensitivity)
    if kind is None:
        return None
    a, b, c = (
        CheckAnswer(
            level=level,
            meaning=meaning,
            label=CARE.t(lang, f"answer.{level.value}"),
            not_yet_label=None
            if meaning is ReadingMeaning.ready
            else CARE.t(lang, f"not_yet.{level.value}"),
        )
        for level, meaning in ROWS[kind]
    )
    return CheckWording(
        check_kind=kind,
        key=f"check.{kind.value}",
        short=CARE.t(lang, f"check.{kind.value}.short"),
        question=CARE.t(lang, f"check.{kind.value}.question"),
        answers=(a, b, c),
        method_hint=method_hint(kind, diameter, lang),
        note=CARE.t(lang, "gnat_note") if gnats else None,
    )
