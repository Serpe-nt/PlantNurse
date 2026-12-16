"""Languages: catalogs, plurals, dates and numbers in English and Ukrainian (i18n.md section 2).

English output is byte-identical to what the packages wrote before catalogs existed (i18n.md rule 3.2).
Escaping is the caller's job: a catalog text is filled with already-escaped parameters.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from string import Formatter
from typing import Literal

from plantnurse.domain.enums import Language

type PluralForm = Literal["one", "few", "many", "other"]
type Plural = Mapping[PluralForm, str]
type Entry = str | Plural

# Forms a plural entry must have, per language (CLDR cardinal categories for whole numbers).
PLURAL_FORMS: Mapping[Language, frozenset[str]] = {
    Language.en: frozenset({"one", "other"}),
    Language.uk: frozenset({"one", "few", "many"}),
}


# The Ukrainian apostrophe is U+02BC everywhere (i18n.md section 7); U+2019 or ' inside a word is refused.
WRONG_APOSTROPHE = re.compile(r"[А-Яа-яІіЇїЄєҐґ]['\u2019][А-Яа-яІіЇїЄєҐґ]")


def _texts(entry: Entry) -> tuple[str, ...]:
    return (entry,) if isinstance(entry, str) else tuple(entry.values())


def _fields(text: str) -> frozenset[str]:
    return frozenset(name for _, name, _, _ in Formatter().parse(text) if name is not None)


def _entry_fields(entry: Entry) -> frozenset[str]:
    if isinstance(entry, str):
        return _fields(entry)
    sets = {_fields(text) for text in entry.values()}
    return sets.pop() if len(sets) == 1 else frozenset({"<forms differ>"})


def _fill(lang: Language, text: str, params: Mapping[str, object]) -> str:
    if lang is not Language.en:  # English stays byte-identical (rule 3.2)
        # A sentence dot right after a value that already ends in one ("1 груд.") is dropped.
        for name, value in params.items():
            if str(value).endswith("."):
                text = text.replace("{" + name + "}.", "{" + name + "}")
    return text.format(**params)


class Catalog:
    """One package's texts in both languages. Checked when built: a broken catalog raises at import."""

    def __init__(self, name: str, en: Mapping[str, Entry], uk: Mapping[str, Entry]) -> None:
        self.name = name
        self._tables: dict[Language, Mapping[str, Entry]] = {Language.en: en, Language.uk: uk}
        problems: list[str] = []
        if missing := sorted(set(en) - set(uk)):
            problems.append(f"missing in uk: {missing}")
        if extra := sorted(set(uk) - set(en)):
            problems.append(f"not in en: {extra}")
        for key in sorted(set(en) & set(uk)):
            a, b = en[key], uk[key]
            if isinstance(a, str) != isinstance(b, str):
                problems.append(f"{key}: plural in one language only")
                continue
            for lang, entry in ((Language.en, a), (Language.uk, b)):
                if not isinstance(entry, str) and set(entry) != PLURAL_FORMS[lang]:
                    problems.append(
                        f"{key}: {lang} forms {sorted(entry)}, need {sorted(PLURAL_FORMS[lang])}"
                    )
            if _entry_fields(a) != _entry_fields(b) or "<forms differ>" in _entry_fields(a):
                problems.append(f"{key}: placeholders differ")
            if any(WRONG_APOSTROPHE.search(text) for text in _texts(b)):
                problems.append(f"{key}: use the apostrophe ʼ (U+02BC)")
        if problems:
            raise ValueError(f"catalog {name}: " + "; ".join(problems))

    def keys(self) -> frozenset[str]:
        return frozenset(self._tables[Language.en])

    def t(self, lang: Language, key: str, /, **params: object) -> str:
        entry = self._tables[lang][key]
        if not isinstance(entry, str):
            raise TypeError(f"{self.name}.{key} is a plural: use n()")
        return _fill(lang, entry, params) if params else entry

    def n(self, lang: Language, key: str, count: int, /, **params: object) -> str:
        entry = self._tables[lang][key]
        if isinstance(entry, str):
            raise TypeError(f"{self.name}.{key} is not a plural: use t()")
        return _fill(lang, entry[plural_category(lang, count)], {"count": count, **params})


ESTIMATE_WORD: Mapping[Language, str] = {Language.en: "estimate", Language.uk: "орієнтовно"}


def labelled_estimate(lang: Language, text: str) -> str:
    """'<text> (estimate)': for a value the caller knows is an estimate (never decided by reading text)."""
    return f"{text} ({ESTIMATE_WORD[lang]})"


def plural_category(lang: Language, count: int) -> PluralForm:
    """CLDR cardinal category of a whole number."""
    n = abs(count)
    if lang is Language.en:
        return "one" if n == 1 else "other"
    if n % 10 == 1 and n % 100 != 11:
        return "one"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "few"
    return "many"


_EN_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_EN_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_EN_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_UK_DAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "нд")
_UK_WEEKDAYS = ("понеділок", "вівторок", "середа", "четвер", "пʼятниця", "субота", "неділя")
_UK_MONTHS_NOM = (
    "січень",
    "лютий",
    "березень",
    "квітень",
    "травень",
    "червень",
    "липень",
    "серпень",
    "вересень",
    "жовтень",
    "листопад",
    "грудень",
)
_UK_MONTHS_GEN = (
    "січня",
    "лютого",
    "березня",
    "квітня",
    "травня",
    "червня",
    "липня",
    "серпня",
    "вересня",
    "жовтня",
    "листопада",
    "грудня",
)
_UK_MONTHS_NOM_SHORT = (
    "січ.",
    "лют.",
    "бер.",
    "квіт.",
    "трав.",
    "черв.",
    "лип.",
    "серп.",
    "вер.",
    "жовт.",
    "лист.",
    "груд.",
)
_UK_MONTHS_SHORT = (
    "січ.",
    "лют.",
    "бер.",
    "квіт.",
    "трав.",
    "черв.",
    "лип.",
    "серп.",
    "вер.",
    "жовт.",
    "лист.",
    "груд.",
)


type DateStyle = Literal[
    "day",
    "day_short",
    "day_long",
    "month",
    "month_name",
    "month_of",
    "month_short",
    "weekday",
    "weekday_short",
]


def fmt_date(lang: Language, d: date, style: DateStyle = "day") -> str:
    """en: 'Tue 1 Dec', '1 Dec', '1 December', 'December 2026', 'December', 'December', 'Dec', 'Tuesday', 'Tue'.
    uk: 'вт, 1 груд.', '1 груд.', '1 грудня', 'грудень 2026', 'грудень', 'грудня', 'груд.', 'вівторок', 'вт'.
    month_of is the month alone after "from"/"until" ("з грудня"); en it equals month_name."""
    wd, m = d.weekday(), d.month - 1
    if lang is Language.en:
        return {
            "day": f"{_EN_DAYS[wd]} {d.day} {_EN_MONTHS[m][:3]}",
            "day_short": f"{d.day} {_EN_MONTHS[m][:3]}",
            "day_long": f"{d.day} {_EN_MONTHS[m]}",
            "month": f"{_EN_MONTHS[m]} {d.year}",
            "month_name": _EN_MONTHS[m],
            "month_of": _EN_MONTHS[m],
            "month_short": _EN_MONTHS[m][:3],
            "weekday": _EN_WEEKDAYS[wd],
            "weekday_short": _EN_DAYS[wd],
        }[style]
    return {
        "day": f"{_UK_DAYS[wd]}, {d.day} {_UK_MONTHS_SHORT[m]}",
        "day_short": f"{d.day} {_UK_MONTHS_SHORT[m]}",
        "day_long": f"{d.day} {_UK_MONTHS_GEN[m]}",
        "month": f"{_UK_MONTHS_NOM[m]} {d.year}",
        "month_name": _UK_MONTHS_NOM[m],
        "month_of": _UK_MONTHS_GEN[m],
        "month_short": _UK_MONTHS_NOM_SHORT[m],
        "weekday": _UK_WEEKDAYS[wd],
        "weekday_short": _UK_DAYS[wd],
    }[style]


def fmt_number(lang: Language, value: float, digits: int | None = 0) -> str:
    """Fixed decimals (digits=None: Python's general format, as `f"{value:g}"`); no thousands separator;
    a decimal comma in Ukrainian; never '-0'."""
    text = f"{value:g}" if digits is None else f"{value:.{digits}f}"
    if text.startswith("-") and not text.strip("-0."):
        text = text[1:]
    return text.replace(".", ",") if lang is Language.uk else text
