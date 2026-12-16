"""plantnurse.i18n (i18n.md sections 2 and 8)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.enums import Language
from plantnurse.i18n import Catalog, fmt_date, fmt_number, labelled_estimate, plural_category

EN, UK = Language.en, Language.uk


def test_plural_categories() -> None:
    uk = {
        0: "many",
        1: "one",
        2: "few",
        4: "few",
        5: "many",
        11: "many",
        12: "many",
        14: "many",
        21: "one",
        22: "few",
        25: "many",
        101: "one",
        111: "many",
    }
    for count, form in uk.items():
        assert plural_category(UK, count) == form, count
        assert plural_category(EN, count) == ("one" if count == 1 else "other"), count


def test_catalog_formats_and_pluralises() -> None:
    c = Catalog(
        "demo",
        en={"hi": "Hello, {name}", "days": {"one": "{count} day", "other": "{count} days"}},
        uk={
            "hi": "Привіт, {name}",
            "days": {"one": "{count} день", "few": "{count} дні", "many": "{count} днів"},
        },
    )
    assert c.t(EN, "hi", name="Anna") == "Hello, Anna"
    assert c.t(UK, "hi", name="Anna") == "Привіт, Anna"
    assert [c.n(UK, "days", k) for k in (1, 3, 5, 21)] == ["1 день", "3 дні", "5 днів", "21 день"]
    assert c.n(EN, "days", 1) == "1 day" and c.n(EN, "days", 0) == "0 days"
    with pytest.raises(TypeError):
        c.t(EN, "days")
    with pytest.raises(TypeError):
        c.n(EN, "hi", 2)


@pytest.mark.parametrize(
    ("en", "uk", "problem"),
    [
        ({"a": "x"}, {}, "missing in uk"),
        ({}, {"a": "x"}, "not in en"),
        ({"a": "{n} x"}, {"a": "x"}, "placeholders differ"),
        (
            {"a": {"one": "{count}", "other": "{count}"}},
            {"a": "{count}"},
            "plural in one language only",
        ),
        (
            {"a": {"one": "{count}", "other": "{count}"}},
            {"a": {"one": "{count}", "few": "{count}"}},
            "uk forms",
        ),
        (
            {"a": {"one": "1", "other": "{count}"}},
            {"a": {"one": "{count}", "few": "{count}", "many": "{count}"}},
            "placeholders differ",
        ),
    ],
)
def test_a_broken_catalog_raises_when_built(en: dict, uk: dict, problem: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError, match=problem):
        Catalog("broken", en=en, uk=uk)


def test_the_ukrainian_apostrophe_is_one_character() -> None:
    Catalog("ok", {"a": "health"}, {"a": "здоровʼя"})
    for wrong in ("здоров'я", "здоров\u2019я"):
        with pytest.raises(ValueError, match="apostrophe"):
            Catalog("x", {"a": "health"}, {"a": wrong})
    Catalog(
        "quote", {"a": "'{name}'"}, {"a": "'{name}'"}
    )  # a quote mark next to a placeholder is fine


def test_a_sentence_dot_after_an_abbreviated_date_is_not_doubled() -> None:
    cat = Catalog("dots", {"a": "Due {day}. Go"}, {"a": "На {day}. Далі"})
    d = fmt_date(UK, date(2027, 1, 1), "day")
    assert cat.t(UK, "a", day=d) == f"На {d} Далі"  # "пт, 1 січ. Далі", not "січ.. Далі"
    assert cat.t(UK, "a", day="5 травня") == "На 5 травня. Далі"
    assert cat.t(EN, "a", day="Fri 1 Jan.") == "Due Fri 1 Jan.. Go"  # English is never touched


def test_english_styles_match_strftime_for_every_day_of_a_year() -> None:
    d = date(2026, 1, 1)
    while d.year == 2026:
        assert fmt_date(EN, d) == f"{d:%a} {d.day} {d:%b}"
        assert fmt_date(EN, d, "day_short") == f"{d.day} {d:%b}"
        assert fmt_date(EN, d, "day_long") == f"{d.day} {d:%B}"
        assert fmt_date(EN, d, "month") == f"{d:%B} {d.year}"
        assert fmt_date(EN, d, "month_name") == f"{d:%B}"
        assert fmt_date(EN, d, "month_of") == f"{d:%B}"
        assert fmt_date(EN, d, "month_short") == f"{d:%b}"
        assert fmt_date(EN, d, "weekday") == f"{d:%A}"
        assert fmt_date(EN, d, "weekday_short") == f"{d:%a}"
        for style in (
            "day",
            "day_short",
            "day_long",
            "month",
            "month_name",
            "month_of",
            "month_short",
            "weekday",
            "weekday_short",
        ):
            assert not any("a" <= c.lower() <= "z" for c in fmt_date(UK, d, style)), (d, style)
        d += timedelta(days=1)


def test_date_styles() -> None:
    d = date(2026, 12, 1)  # a Tuesday
    assert [fmt_date(EN, d, s) for s in ("day", "day_long", "month", "weekday")] == [
        "Tue 1 Dec",
        "1 December",
        "December 2026",
        "Tuesday",
    ]
    assert [fmt_date(UK, d, s) for s in ("day", "day_long", "month", "weekday")] == [
        "вт, 1 груд.",
        "1 грудня",
        "грудень 2026",
        "вівторок",
    ]
    assert [
        fmt_date(UK, d, s) for s in ("day_short", "month_name", "month_short", "weekday_short")
    ] == [
        "1 груд.",
        "грудень",
        "груд.",
        "вт",
    ]
    assert fmt_date(UK, date(2026, 7, 1), "month_of") == "липня"


def test_estimate_label() -> None:
    assert labelled_estimate(EN, "About 400 ml") == "About 400 ml (estimate)"
    assert labelled_estimate(UK, "Близько 400 мл") == "Близько 400 мл (орієнтовно)"


def test_numbers() -> None:
    assert fmt_number(EN, 1.25, 1) == "1.2" or fmt_number(EN, 1.25, 1) == "1.3"
    assert fmt_number(UK, 2.5, 1) == "2,5"
    assert fmt_number(EN, -0.4) == "0" and fmt_number(UK, -0.04, 1) == "0,0"
    assert fmt_number(EN, -3.0) == "-3" and fmt_number(UK, 1234.5, 1) == "1234,5"
    for v in (0.5, 2.0, 12.25, 1e-5, 3.0e7, -0.0):
        assert fmt_number(EN, v, None) == (f"{v:g}" if v != 0 else "0")
    assert fmt_number(UK, 12.25, None) == "12,25"
