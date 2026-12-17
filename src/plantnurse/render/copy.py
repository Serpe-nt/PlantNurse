"""Every word a render image draws, in English and Ukrainian (i18n.md). One catalog for the package.

English is byte-identical to the words the renderers drew before catalogs existed; Ukrainian follows the
glossary of i18n.md section 7. Names (plants, rooms, members) are filled in as they are and never inflected.
Units and the wall letters A-D are codes and stay Latin. A key is "<group>.<code>"; the code is an enum value.
"""

from __future__ import annotations

from datetime import date

from plantnurse.domain.enums import (
    CareKind,
    Compass8,
    DecisionAction,
    GrowingMedium,
    Language,
    LightBand,
    PlantStatus,
    StandingRiskKind,
    UnavailableReason,
)
from plantnurse.i18n import Catalog, DateStyle, fmt_date, fmt_number, labelled_estimate

EN: dict[str, str] = {
    # the four light verdicts (LightBand), nothing else
    "verdict.too_dark": "too dark",
    "verdict.low": "low",
    "verdict.good": "good",
    "verdict.very_bright": "very bright",
    "verdict_short.too_dark": "too dark",  # the legend's fallback words for a narrow column
    "verdict_short.low": "low",
    "verdict_short.good": "good",
    "verdict_short.very_bright": "very bright",
    "verdict.none": "no data",  # the legend's short word when a plant has no verdict
    "verdict.unavailable": "light not available",
    "legend.scorch": "scorch",
    "legend.scorch_short": "scorch",
    "status.healthy": "Healthy",
    "status.stressed": "Stressed",
    "status.critical": "Critical",
    "risk.no_drainage": "No drainage",
    "risk.pot_too_large": "Pot too large",
    "risk.too_dark": "Too dark here",
    "risk.scorch_risk": "Scorch risk",
    "risk.radiator": "Near a radiator",
    "risk.cold_draught": "Cold draught",
    "risk.species_unknown": "Species unknown",
    "risk.chronically_wet": "Stays too wet",
    "risk.dries_too_fast": "Dries out fast",
    "risk.new_to_home": "New to the home",
    "risk.outgrown_pot": "Outgrown pot",
    "action.water": "water",
    "action.check_first": "check the soil first",
    "action.check_first_bark": "check the bark first",  # medium is bark
    "action.check_first_reservoir": "check the reservoir first",  # medium is clay pebbles
    "action.skip": "nothing to do now",
    "action.alert": "needs attention",
    "care.water": "Watered",
    "care.feed": "Fed",
    "care.mist": "Misted",
    "care.rotate": "Rotated",
    "care.clean_leaves": "Leaves cleaned",
    "care.repot": "Repotted",
    "care.pest_check": "Pest check",
    "care.pest_treatment": "Pest treatment",
    "care.refill": "Reservoir refilled",
    "care.water_change": "Water changed",
    "care.flush": "Flushed",
    "care.humidity_care": "Humidity care",
    "care.isolate": "Isolated",
    "care.set_traps": "Traps set",
    # light not available, by reason (render.md rule 10)
    "unavailable.no_location": "Light not available: set your city in Settings",
    "unavailable.no_placement": "Light not available: set where this plant stands",
    "unavailable.not_computed": "Light not computed yet",
    "unavailable.computing": "Light not computed yet",
    "unavailable.service_unavailable": "Light not available right now",
    "unavailable.outdoor": "Light not available right now",
    # the same reasons for the room map's sun path
    "sun_path.no_location": "Sun path not available: set your city in Settings",
    "sun_path.no_placement": "Sun path not available: set where this plant stands",
    "sun_path.not_computed": "Sun path not computed yet",
    "sun_path.computing": "Sun path not computed yet",
    "sun_path.service_unavailable": "Sun path not available right now",
    "sun_path.outdoor": "Sun path not available right now",
    "needs_species": "Light: needs the species",
    "footer.estimate": "Light values are estimates",
    "footer.unreviewed": "Thresholds from an unreviewed species profile",
    "footer.height": "Height not entered",
    # compass points; the rose uses n, e, s, w
    "compass.n": "N",
    "compass.ne": "NE",
    "compass.e": "E",
    "compass.se": "SE",
    "compass.s": "S",
    "compass.sw": "SW",
    "compass.w": "W",
    "compass.nw": "NW",
    # plant card
    "card.species_none": "Species not identified",
    "card.watering_unknown": "Last watering not known",
    "card.watered": "Watered {day}",
    "card.watered_by": "Watered {day} by {name}",
    "card.watered_reported": "Watered around {day} (reported)",
    "card.archived_note": "Archived: no care advice",
    "card.archived": "Archived",
    "card.next": "Next: {action}",
    "card.next_amount": ", about {ml} ml",
    "card.light": "Light: {verdict}",
    "card.scorch": "Scorch risk",
    "card.risks": "Open risks",
    "card.more": "+{count} more",
    # room map
    "map.subtitle": "Top-down plan: wall A at the top, B right, C bottom, D left",
    "map.subtitle_outdoor": "Outdoor space, no floor plan",
    "map.faces": "Faces {facing}",
    "map.north_note": "The arrow shows north",
    "map.outdoor": "Outdoor",
    "map.sun_path": "Orange line: the path of the sun on {day}",
    "map.no_sunrise": "The sun does not rise on {day}",
    "map.no_windows": "No windows entered",
    "map.plants": "Plants",
    "map.no_plants": "No plants here",
    "map.unplaced": "Position not set",
    "map.more": "+{count} more",
    # sun chart
    "chart.title": "Light through the year",
    "chart.subtitle": "Mean daily light per month, in mol/m²/day",
    "chart.legend_level": "Level plane at canopy height ({height} m)",
    "chart.legend_season": "Growing season: the six brightest months (the verdict is judged on these)",
    "chart.legend_tilted": "Diamond: facing the window (tilted plane, extra information)",
    "chart.month_1": "Jan",  # bar-axis labels: no dot, the column is narrow
    "chart.month_2": "Feb",
    "chart.month_3": "Mar",
    "chart.month_4": "Apr",
    "chart.month_5": "May",
    "chart.month_6": "Jun",
    "chart.month_7": "Jul",
    "chart.month_8": "Aug",
    "chart.month_9": "Sep",
    "chart.month_10": "Oct",
    "chart.month_11": "Nov",
    "chart.month_12": "Dec",
    "chart.now": "Now",
    "chart.good_growth": "Good growth",
    "chart.survival": "Survival",
    "chart.no_species": "No species:",
    "chart.no_thresholds": "no thresholds",
    "chart.sun_title": "Direct sun, hours per day",
    "chart.hours": "{hours} h",
    # health timeline
    "timeline.title": "Health timeline, {start} to {end}",
    "timeline.photos": "Photos",
    "timeline.no_photos": "No photos in this period",
    "timeline.status": "Status",
    "timeline.health": "Health",
    "timeline.care": "Care",
    "timeline.no_care": "No care logged in this period",
}

UK: dict[str, str] = {
    "verdict.too_dark": "надто темне",
    "verdict.low": "слабке",
    "verdict.good": "добре",
    "verdict.very_bright": "дуже яскраве",
    "verdict_short.too_dark": "темно",
    "verdict_short.low": "слабо",
    "verdict_short.good": "добре",
    "verdict_short.very_bright": "яскраво",
    "verdict.none": "без даних",  # shorter than the glossary's "немає даних": the legend column is narrow
    "verdict.unavailable": "світло недоступне",
    "legend.scorch": "ризик опіку",
    "legend.scorch_short": "опік",
    "status.healthy": "Здорова",
    "status.stressed": "У стресі",
    "status.critical": "У критичному стані",
    "risk.no_drainage": "Немає дренажу",
    "risk.pot_too_large": "Завеликий горщик",
    "risk.too_dark": "Тут надто темно",
    "risk.scorch_risk": "Ризик опіку",
    "risk.radiator": "Біля батареї",
    "risk.cold_draught": "Холодний протяг",
    "risk.species_unknown": "Вид невідомий",
    "risk.chronically_wet": "Надто вологий ґрунт",
    "risk.dries_too_fast": "Швидко висихає",
    "risk.new_to_home": "Нова вдома",
    "risk.outgrown_pot": "Горщик затісний",
    "action.water": "полив",
    "action.check_first": "спершу перевірити ґрунт",
    "action.check_first_bark": "спершу перевірити кору",
    "action.check_first_reservoir": "спершу перевірити резервуар",
    "action.skip": "наразі нічого робити",
    "action.alert": "потрібна увага",
    "care.water": "Полив",
    "care.feed": "Підживлення",
    "care.mist": "Обприскування",
    "care.rotate": "Поворот",
    "care.clean_leaves": "Протирання листя",
    "care.repot": "Пересадка",
    "care.pest_check": "Огляд на шкідників",
    "care.pest_treatment": "Обробка від шкідників",
    "care.refill": "Долив резервуара",
    "care.water_change": "Заміна води",
    "care.flush": "Промивання ґрунту",
    "care.humidity_care": "Вологість",
    "care.isolate": "Ізоляція",
    "care.set_traps": "Пастки",
    "unavailable.no_location": "Світло недоступне: вкажіть місто в налаштуваннях",
    "unavailable.no_placement": "Світло недоступне: вкажіть, де стоїть ця рослина",
    "unavailable.not_computed": "Світло ще не розраховано",
    "unavailable.computing": "Світло ще не розраховано",
    "unavailable.service_unavailable": "Світло зараз недоступне",
    "unavailable.outdoor": "Світло зараз недоступне",
    "sun_path.no_location": "Хід сонця недоступний: вкажіть місто в налаштуваннях",
    "sun_path.no_placement": "Хід сонця недоступний: вкажіть, де стоїть ця рослина",
    "sun_path.not_computed": "Хід сонця ще не розраховано",
    "sun_path.computing": "Хід сонця ще не розраховано",
    "sun_path.service_unavailable": "Хід сонця зараз недоступний",
    "sun_path.outdoor": "Хід сонця зараз недоступний",
    "needs_species": "Світло: потрібен вид рослини",
    "footer.estimate": "Значення світла орієнтовні",
    "footer.unreviewed": "Пороги з неперевіреного профілю виду",
    "footer.height": "Висоту не вказано",
    "compass.n": "Пн",
    "compass.ne": "Пн-Сх",
    "compass.e": "Сх",
    "compass.se": "Пд-Сх",
    "compass.s": "Пд",
    "compass.sw": "Пд-Зх",
    "compass.w": "Зх",
    "compass.nw": "Пн-Зх",
    "card.species_none": "Вид не визначено",
    "card.watering_unknown": "Останній полив невідомий",
    "card.watered": "Полито {day}",
    "card.watered_by": "Полито {day} ({name})",
    "card.watered_reported": "Полито приблизно {day} (за повідомленням)",
    "card.archived_note": "В архіві: порад з догляду немає",
    "card.archived": "В архіві",
    "card.next": "Далі: {action}",
    "card.next_amount": ", близько {ml} мл",
    "card.light": "Світло: {verdict}",
    "card.scorch": "Ризик опіку",
    "card.risks": "Відкриті ризики",
    "card.more": "+{count} ще",
    "map.subtitle": "Вигляд зверху: стіна A вгорі, B праворуч, C внизу, D ліворуч",
    "map.subtitle_outdoor": "Просто неба, без плану кімнати",
    "map.faces": "Напрямок: {facing}",
    "map.north_note": "Стрілка вказує на північ",
    "map.outdoor": "Надворі",
    "map.sun_path": "Помаранчева лінія: шлях сонця: {day}",
    "map.no_sunrise": "Сонце не сходить: {day}",
    "map.no_windows": "Вікон не вказано",
    "map.plants": "Рослини",
    "map.no_plants": "Тут немає рослин",
    "map.unplaced": "Місце не вказано",
    "map.more": "+{count} ще",
    "chart.title": "Світло протягом року",
    "chart.subtitle": "Середнє добове світло за місяць, моль/м²/добу",
    "chart.legend_level": "Горизонтальна площина на висоті крони ({height} м)",
    "chart.legend_season": "Сезон росту: шість найяскравіших місяців (за ними оцінюють світло)",
    "chart.legend_tilted": "Ромб: до вікна (нахилена площина, додаткова інформація)",
    "chart.month_1": "січ",
    "chart.month_2": "лют",
    "chart.month_3": "бер",
    "chart.month_4": "квіт",
    "chart.month_5": "трав",
    "chart.month_6": "черв",
    "chart.month_7": "лип",
    "chart.month_8": "серп",
    "chart.month_9": "вер",
    "chart.month_10": "жовт",
    "chart.month_11": "лист",
    "chart.month_12": "груд",
    "chart.now": "Зараз",
    "chart.good_growth": "Добрий ріст",
    "chart.survival": "Виживання",
    "chart.no_species": "Вид невідомий:",
    "chart.no_thresholds": "порогів немає",
    "chart.sun_title": "Пряме сонце, годин на день",
    "chart.hours": "{hours} год",
    "timeline.title": "Історія здоровʼя, з {start} по {end}",
    "timeline.photos": "Фото",
    "timeline.no_photos": "Фото за цей період немає",
    "timeline.status": "Стан",
    "timeline.health": "Здоровʼя",
    "timeline.care": "Догляд",
    "timeline.no_care": "Догляду за цей період не записано",
}

CATALOG = Catalog("render", EN, UK)

_EN = Language.en


def t(lang: Language, key: str, /, **params: object) -> str:
    return CATALOG.t(lang, key, **params)


def verdict_word(lang: Language, band: LightBand) -> str:
    return t(lang, f"verdict.{band.value}")


def status_word(lang: Language, status: PlantStatus) -> str:
    return t(lang, f"status.{status.value}")


def risk_label(lang: Language, kind: StandingRiskKind) -> str:
    return t(lang, f"risk.{kind.value}")


def action_word(
    lang: Language, action: DecisionAction, medium: GrowingMedium = GrowingMedium.unknown
) -> str:
    """A bark plant's check names the bark and a clay-pebble plant's the reservoir; soil and unknown
    media keep the soil wording."""
    if action is DecisionAction.check_first and medium is GrowingMedium.bark:
        return t(lang, "action.check_first_bark")
    if action is DecisionAction.check_first and medium is GrowingMedium.clay_pebbles_reservoir:
        return t(lang, "action.check_first_reservoir")
    return t(lang, f"action.{action.value}")


def care_word(lang: Language, kind: CareKind) -> str:
    return t(lang, f"care.{kind.value}")


def unavailable_text(lang: Language, reason: UnavailableReason) -> str:
    return t(lang, f"unavailable.{reason.value}")


def sun_path_unavailable_text(lang: Language, reason: UnavailableReason) -> str:
    return t(lang, f"sun_path.{reason.value}")


def compass_word(lang: Language, point: Compass8) -> str:
    return t(lang, f"compass.{point.value}")


def estimate(lang: Language, text: str) -> str:
    """The text as a labelled estimate: "<text> (estimate)"."""
    return labelled_estimate(lang, text)


def number(lang: Language, value: float) -> str:
    """A threshold or axis value with at most one decimal and no trailing zero: "2.5", "3", "0"."""
    text = f"{value:.1f}".rstrip("0").rstrip(".") or "0"
    return fmt_number(lang, float(text), None)


def day(lang: Language, d: date, style: DateStyle = "day") -> str:
    return fmt_date(lang, d, style)
