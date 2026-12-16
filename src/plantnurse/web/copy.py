"""Texts the web package composes itself, in both languages (i18n.md rule 3.1).

Everything else a member reads comes from the engine, the care advisor or the stored texts, in the
reader's language already. Keys are dotted: response.<TaskResponse>, observation.<ObservationKind>,
light.class.<LightClass>, legend.*."""

from __future__ import annotations

from typing import Final

from plantnurse.domain.enums import Language, LightClass, ObservationKind, TaskResponse
from plantnurse.i18n import Catalog, fmt_number

EN_DASH: Final = chr(0x2013)  # the range separator of the legend labels

COPY: Final = Catalog(
    "web",
    en={
        "response.watered": "Watered",
        "response.done": "Done",
        "response.nothing_found": "Nothing found",
        "response.found_something": "Found something",
        "response.not_now": "Not now",
        "response.acknowledged": "Acknowledge",
        "observation.same": "Same",
        "observation.better": "Better",
        "observation.worse": "Worse",
        "observation.new_growth": "New growth",
        "observation.symptom_gone": "Symptom gone",
        "light.class.low_light": "low-light plants",
        "light.class.medium": "medium-light plants",
        "light.class.bright_indirect": "bright indirect light",
        "light.class.some_direct_sun": "some direct sun",
        "light.class.full_sun": "full sun",
        "legend.under": "Under {edge} mol/m²/day · too dark for most plants",
        "legend.range": "{low}" + EN_DASH + "{high} · {phrase}",
        "legend.top": "{low}+ · {phrase}",
    },
    uk={
        "response.watered": "Полито",
        "response.done": "Готово",
        "response.nothing_found": "Нічого не знайдено",
        "response.found_something": "Щось знайдено",
        "response.not_now": "Не зараз",
        "response.acknowledged": "Підтвердити",
        "observation.same": "Без змін",
        "observation.better": "Краще",
        "observation.worse": "Гірше",
        "observation.new_growth": "Новий ріст",
        "observation.symptom_gone": "Симптом зник",
        "light.class.low_light": "рослини для слабкого світла",
        "light.class.medium": "рослини для помірного світла",
        "light.class.bright_indirect": "яскраве розсіяне світло",
        "light.class.some_direct_sun": "трохи прямого сонця",
        "light.class.full_sun": "повне сонце",
        "legend.under": "Менше ніж {edge} моль/м²/добу · замало світла для більшості рослин",
        "legend.range": "{low}" + EN_DASH + "{high} · {phrase}",
        "legend.top": "{low}+ · {phrase}",
    },
)


def response_label(lang: Language, response: TaskResponse) -> str:
    return COPY.t(lang, f"response.{response.value}")


def observation_label(lang: Language, observation: ObservationKind) -> str:
    return COPY.t(lang, f"observation.{observation.value}")


def legend_label(
    lang: Language, low: float, high: float | None, light_class: LightClass | None
) -> str:
    """One legend bin's label; numbers in the shortest form (1.5, 3, 15), a decimal comma in Ukrainian."""
    if light_class is None:
        return COPY.t(lang, "legend.under", edge=fmt_number(lang, high or 0.0, None))
    phrase = COPY.t(lang, f"light.class.{light_class.value}")
    first = fmt_number(lang, low, None)
    if high is None:
        return COPY.t(lang, "legend.top", low=first, phrase=phrase)
    return COPY.t(lang, "legend.range", low=first, high=fmt_number(lang, high, None), phrase=phrase)
