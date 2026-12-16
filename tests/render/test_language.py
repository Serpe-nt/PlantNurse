"""Images drawn in the reader's language (i18n.md; I1-render): Ukrainian at every size, every word fits,
no Latin word outside names and codes, and the cache key carries the language only when it is not English."""

from __future__ import annotations

import io
import re
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from functools import partial
from typing import Any

import pytest
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel

from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import (
    CareKind,
    Compass8,
    DecisionAction,
    GrowingMedium,
    HeightSource,
    Language,
    LightBand,
    PlantStatus,
    RenderKind,
    RoomKind,
    StandingRiskKind,
    UnavailableReason,
    Wall,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.render import (
    RENDER_SIZES,
    CareTick,
    LastWatering,
    LightSummary,
    NextAction,
    PlantCardInput,
    RenderResult,
    SpeciesLabel,
    StatusMark,
    TimelinePhoto,
)
from plantnurse.render import constants, copy, theme
from plantnurse.render.card import build_plant_card
from plantnurse.render.chart import PLOT, build_sun_chart
from plantnurse.render.constants import FONT_BOLD, FONT_REGULAR
from plantnurse.render.layout import Spec
from plantnurse.render.raster import rasterise
from plantnurse.render.roommap import build_room_map
from plantnurse.render.service import build_spec, cache_key
from plantnurse.render.timeline import build_health_timeline
from tests.render import factories as f
from tests.render.conftest import World

UK = Language.uk
EN = Language.en
LATIN_WORD = re.compile(r"[A-Za-z]+")
WALL_LETTERS = {"A", "B", "C", "D"}  # wall names are codes (Wall enum), the same in every language
ALLOWED_LATIN = WALL_LETTERS | {"OK"}
PARAMS: dict[str, object] = {
    "day": "x",
    "name": "x",
    "ml": 1,
    "action": "x",
    "verdict": "x",
    "count": 1,
    "facing": "x",
    "height": "1",
    "hours": 1,
    "start": "x",
    "end": "x",
}


def latin_words(spec: Spec) -> list[tuple[str, str]]:
    """(word, text) for every Latin-letter word the image draws, wall letters and OK aside."""
    return [
        (w, t.text)
        for t in spec.texts
        for w in LATIN_WORD.findall(t.text)
        if w not in ALLOWED_LATIN
    ]


def texts_of(spec: Spec, role: str) -> list[str]:
    return [t.text for t in spec.texts if t.role == role]


def uk_specs() -> dict[str, Spec]:
    """Worst cases of every image, with Cyrillic names so any Latin word is a missing translation."""
    plants = tuple(
        f.plant(
            n,
            x=0.5 + (n % 6) * 0.8 if n % 7 else None,
            y=0.6 + (n // 6) * 0.7 if n % 7 else None,
            band=[*LightBand, None][n % 5],
            name=f"Фікус {n}",
            scorch=n % 3 == 0,
        )
        for n in range(1, 31)
    )
    windows = tuple(f.window(w, wid=i + 1) for i, w in enumerate(Wall))
    ticks = tuple(
        CareTick(on=f.TODAY - timedelta(days=i * 3 + k), kind=kind)
        for k, kind in enumerate(CareKind)
        for i in range(3)
    )
    photos = tuple(
        TimelinePhoto(on=f.TODAY - timedelta(days=i * 8), photo=f.photo(i + 1)) for i in range(9)
    )
    sun = f.sun((80, 5), (120, 30), (180, 45), (240, 30), (280, 5))
    specs = {
        "card": build_plant_card(
            f.card(
                nickname="Вільгельміна із семи вікон і ще інших рослин",
                room_name="Спальня",
                species=SpeciesLabel(name="Нефролепіс", state="estimate"),
                risks=tuple(f.ALL_RISKS[:5]),
                light=LightSummary(band=LightBand.very_bright, scorch=True),
                status=PlantStatus.critical,
                archived=True,
                last_watering=LastWatering(on=f.TODAY, member_name="Анна", reported=False),
            ),
            UK,
        ),
        "card_plain": build_plant_card(
            f.card(
                nickname="Папороть",
                room_name="Спальня",
                species=SpeciesLabel(name=None, state="not_identified"),
                next_action=NextAction(action="water", amount_ml=250),
                last_watering=LastWatering(on=f.TODAY, member_name=None, reported=True),
                light=LightSummary(band=LightBand.too_dark),
            ),
            UK,
        ),
        "card_no_species": build_plant_card(
            f.card(
                nickname="Папороть",
                room_name="Спальня",
                species=SpeciesLabel(name="Нефролепіс", state="confirmed"),
                last_watering=LastWatering(on=f.TODAY, member_name="Анна", reported=False),
                light=LightSummary(band=None, no_species=True),
            ),
            UK,
        ),
        "map": build_room_map(
            f.room(name="Вітальня", rotation_deg=30, windows=windows, plants=plants, sun_path=sun),
            UK,
        ),
        "map_no_windows": build_room_map(
            f.room(name="Вітальня", plants=(f.plant(1, name="Фікус 1", scorch=True),)), UK
        ),
        "map_outdoor": build_room_map(
            f.room(name="Балкон", kind=RoomKind.outdoor, rotation_deg=200, plants=plants[:12]),
            UK,
        ),
        "chart": build_sun_chart(
            f.chart(
                nickname="Папороть",
                profile_reviewed=False,
                height_source=HeightSource.default,
                survival=1.2,
                good_growth=3.4,
            ),
            UK,
        ),
        "chart_no_species": build_sun_chart(
            f.chart(nickname="Папороть", light_class=None, survival=None, good_growth=None), UK
        ),
        "timeline": build_health_timeline(
            f.timeline(
                nickname="Папороть",
                photos=photos,
                care_ticks=ticks,
                status_changes=(
                    StatusMark(on=f.TODAY - timedelta(days=60), status=PlantStatus.stressed),
                    StatusMark(on=f.TODAY - timedelta(days=58), status=PlantStatus.critical),
                    StatusMark(on=f.TODAY - timedelta(days=20), status=PlantStatus.healthy),
                ),
            ),
            UK,
        ),
        "timeline_empty": build_health_timeline(f.timeline(nickname="Папороть"), UK),
    }
    for r in UnavailableReason:
        specs[f"chart_{r.value}"] = build_sun_chart(
            f.chart(nickname="Папороть", unavailable=r, months=(), growing_season_months=()), UK
        )
        specs[f"map_sun_{r.value}"] = build_room_map(
            f.room(name="Вітальня", sun_path_unavailable=r), UK
        )
    return specs


SPECS = uk_specs()


@pytest.mark.parametrize("name", sorted(SPECS))
def test_every_ukrainian_image_fits_and_has_no_latin_word(name: str) -> None:
    spec = SPECS[name]
    assert spec.texts
    assert spec.problems() == []  # inside the canvas, no two text boxes meet
    assert latin_words(spec) == []


@pytest.mark.parametrize("name", sorted(SPECS))
def test_no_ukrainian_text_is_cut_short(name: str) -> None:
    """Wrapping, shrinking and the short legend words did the work: no text ends in an ellipsis."""
    cut = [t.text for t in SPECS[name].texts if t.text.endswith("…") or "…" in t.text]
    assert cut == []


def test_the_words_of_every_catalog_key_differ_between_the_languages() -> None:
    for key in sorted(copy.CATALOG.keys()):
        assert copy.t(EN, key, **PARAMS) != copy.t(UK, key, **PARAMS), key


def test_every_code_has_a_word_in_both_languages() -> None:
    for lang in Language:
        for band in LightBand:
            assert copy.verdict_word(lang, band)
        for status in PlantStatus:
            assert copy.status_word(lang, status)
        for risk in StandingRiskKind:
            assert copy.risk_label(lang, risk)
        for kind in CareKind:
            assert copy.care_word(lang, kind)
        for reason in UnavailableReason:
            assert copy.unavailable_text(lang, reason)
            assert copy.sun_path_unavailable_text(lang, reason)
        for point in Compass8:
            assert copy.compass_word(lang, point)


def test_english_words_are_what_they_were() -> None:
    assert copy.verdict_word(EN, LightBand.too_dark) == "too dark"
    assert copy.compass_word(EN, Compass8.sw) == "SW"
    for reason in UnavailableReason:  # the old code swapped the first "Light " for "Sun path "
        assert copy.sun_path_unavailable_text(EN, reason) == theme.UNAVAILABLE_TEXT[reason].replace(
            "Light ", "Sun path ", 1
        )


def test_the_glossary_words_are_used() -> None:
    assert copy.status_word(UK, PlantStatus.healthy) == "Здорова"
    assert copy.status_word(UK, PlantStatus.stressed) == "У стресі"
    assert copy.status_word(UK, PlantStatus.critical) == "У критичному стані"
    assert copy.verdict_word(UK, LightBand.very_bright) == "дуже яскраве"
    assert copy.verdict_word(UK, LightBand.good) == "добре"
    assert copy.verdict_word(UK, LightBand.low) == "слабке"
    assert copy.t(UK, "verdict.none") == "без даних"
    assert copy.estimate(UK, "x") == "x (орієнтовно)"


def test_the_card_words_dates_and_estimate_in_ukrainian() -> None:
    plain = SPECS["card_plain"]
    assert texts_of(plain, "light") == ["Світло: надто темне (орієнтовно)"]
    assert texts_of(plain, "watering") == ["Полито приблизно вт, 1 груд. (за повідомленням)"]
    assert texts_of(plain, "next") == ["Далі: полив, близько 250 мл"]
    assert texts_of(plain, "species") == ["Вид не визначено"]
    assert texts_of(SPECS["card"], "species") == ["Нефролепіс (орієнтовно)"]
    assert texts_of(SPECS["card_no_species"], "light") == ["Світло: потрібен вид рослини"]


def test_the_member_name_stands_alone_on_the_card() -> None:
    spec = build_plant_card(
        f.card(
            last_watering=LastWatering(on=date(2026, 11, 28), member_name="Анна", reported=False)
        ),
        UK,
    )
    assert texts_of(spec, "watering") == ["Полито сб, 28 лист. (Анна)"]


def test_the_chart_words_numbers_and_estimates_in_ukrainian() -> None:
    chart = SPECS["chart"]
    texts = [t.text for t in chart.texts]
    assert "Значення світла орієнтовні" in texts
    assert "Пороги з неперевіреного профілю виду (орієнтовно)" in texts
    assert "Висоту не вказано (орієнтовно)" in texts
    assert "Середнє добове світло за місяць, моль/м²/добу (орієнтовно)" in texts
    assert "Горизонтальна площина на висоті крони (1,2 м)" in texts
    assert {"Виживання 1,2", "Добрий ріст 3,4"} == set(texts_of(chart, "threshold_label"))
    assert texts_of(SPECS["chart_no_species"], "no_thresholds") == [
        "Вид невідомий:",
        "порогів немає",
    ]


def test_the_wall_letters_are_the_only_latin_the_map_draws() -> None:
    words = {w for t in SPECS["map"].texts for w in LATIN_WORD.findall(t.text)}
    assert words <= WALL_LETTERS


def test_ukrainian_compass_on_the_map() -> None:
    spec = build_room_map(f.room(rotation_deg=30, windows=(f.window(Wall.C),)), UK)
    assert texts_of(spec, "window_label") == ["Пд-Зх"]  # 210 degrees: south-west
    assert {t.text for t in spec.texts if t.role.startswith("compass_")} == {"Пн", "Сх", "Пд", "Зх"}
    outdoor = SPECS["map_outdoor"]
    assert texts_of(outdoor, "facing") == ["Напрямок: Пд"]  # 200 degrees


def test_the_sun_path_reason_has_its_own_ukrainian_words() -> None:
    assert texts_of(SPECS["map_sun_no_location"], "note")[0] == (
        "Хід сонця недоступний: вкажіть місто в налаштуваннях"
    )


def test_month_labels_fit_their_column() -> None:
    col = PLOT.width / 12
    for current in (4, 12):  # the current month is drawn bold
        spec = build_sun_chart(f.chart(current_month=current), UK)
        assert max(t.box.width for t in spec.texts if t.role == "month") <= col


def test_legend_names_survive_the_long_ukrainian_suffix() -> None:
    entries = texts_of(SPECS["map"], "legend_entry")
    assert any("яскраво · опік" in e for e in entries)  # the short words, so the name keeps room
    assert "Фікус 3 · яскраво · опік" in entries
    assert "Фікус 30 · темно · опік" in entries


def test_care_labels_are_not_cut() -> None:
    labels = texts_of(SPECS["timeline"], "care_label")
    assert len(labels) == len(CareKind)
    assert not any(label.endswith("…") for label in labels)


def _glyph(font: ImageFont.FreeTypeFont, char: str) -> bytes:
    image = Image.new("L", (80, 80), 0)
    ImageDraw.Draw(image).text((10, 10), char, fill=255, font=font)
    return image.tobytes()


def test_the_bundled_fonts_cover_every_character_of_the_ukrainian_copy() -> None:
    chars = {c for key in sorted(copy.CATALOG.keys()) for c in copy.t(UK, key, **PARAMS)}
    chars |= {c for m in range(1, 13) for c in copy.day(UK, date(2026, m, 1), "month_short")}
    chars |= {c for d in range(7) for c in copy.day(UK, date(2026, 11, 2 + d), "day")}
    for path in (FONT_REGULAR, FONT_BOLD):
        font = ImageFont.truetype(str(path), 40)
        notdef = _glyph(font, chr(0xFFFF))
        gone = [c for c in sorted(chars) if not c.isspace() and _glyph(font, c) == notdef]
        assert gone == [], (path.name, gone)


def _sources() -> dict[str, bytes]:
    """Thumbnails the timeline asks for by hash: any small picture does."""
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 160, 130)).save(buf, "PNG")
    return {f"{n:064x}": buf.getvalue() for n in range(1, 12)}


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        (RenderKind.plant_card, "card"),
        (RenderKind.room_map, "map"),
        (RenderKind.sun_chart, "chart"),
        (RenderKind.health_timeline, "timeline"),
    ],
)
def test_each_image_is_drawn_in_ukrainian_at_its_size(kind: RenderKind, name: str) -> None:
    png = rasterise(SPECS[name], _sources())
    assert Image.open(io.BytesIO(png)).size == RENDER_SIZES[kind]


# -- the cache key ----------------------------------------------------------------------------------


def _old_key(kind: RenderKind, data: BaseModel) -> str:
    return content_hash(
        {
            "kind": kind,
            "renderer_version": constants.RENDERER_VERSIONS[kind],
            "theme_version": constants.THEME_VERSION,
            "libraries": dict(constants.LIBRARY_VERSIONS),
            "input": data,
        }
    )


INPUTS: list[tuple[RenderKind, BaseModel]] = [
    (RenderKind.plant_card, f.card()),
    (RenderKind.room_map, f.room()),
    (RenderKind.sun_chart, f.chart()),
    (RenderKind.health_timeline, f.timeline()),
]


@pytest.mark.parametrize(("kind", "data"), INPUTS)
def test_the_english_key_is_the_old_key_and_the_ukrainian_one_differs(
    kind: RenderKind, data: BaseModel
) -> None:
    assert cache_key(kind, data) == _old_key(kind, data) == cache_key(kind, data, EN)
    uk = cache_key(kind, data, UK)
    assert uk != _old_key(kind, data)
    assert len(uk) == 64 and uk == uk.lower() and uk == cache_key(kind, data, UK)


@pytest.mark.parametrize(("kind", "data"), INPUTS)
def test_the_language_changes_the_words_and_nothing_else(kind: RenderKind, data: BaseModel) -> None:
    en, uk = build_spec(kind, data, EN), build_spec(kind, data, UK)
    assert build_spec(kind, data) == en
    assert [t.text for t in en.texts] != [t.text for t in uk.texts]


async def test_a_ukrainian_image_is_drawn_once_and_cached_under_its_own_key(world: World) -> None:
    pid, room = world.ids["monstera"], world.ids["living_room"]
    calls: list[Callable[..., Awaitable[RenderResult]]] = [
        partial(world.render.plant_card, pid),
        partial(world.render.room_map, room),
        partial(world.render.sun_chart, pid),
        partial(world.render.health_timeline, pid, 30),
    ]
    for call in calls:
        english = await call(lang=EN)
        assert await call(lang=EN) == english
        before = len(world.draws)
        first = await call(lang=UK)
        second = await call(lang=UK)
        assert len(world.draws) == before + 1  # one drawing, then a hit
        assert second == first and first.key != english.key and first.path != english.path
        assert (first.width, first.height) == RENDER_SIZES[first.kind]
        assert first.path.read_bytes() != english.path.read_bytes()
        assert Image.open(first.path).size == RENDER_SIZES[first.kind]


async def test_a_lost_ukrainian_file_is_drawn_again_and_the_file_id_stays(world: World) -> None:
    pid = world.ids["monstera"]
    first = await world.render.plant_card(pid, lang=UK)
    await world.render.set_file_id(first.key, "F-uk")
    data = first.path.read_bytes()
    first.path.unlink()
    again = await world.render.plant_card(pid, lang=UK)
    assert again.key == first.key and again.telegram_file_id == "F-uk"
    assert again.path.read_bytes() == data


async def test_the_english_card_is_unchanged_by_a_ukrainian_one(world: World) -> None:
    pid = world.ids["monstera"]
    before = await world.render.plant_card(pid)
    await world.render.plant_card(pid, lang=UK)
    after = await world.render.plant_card(pid)
    assert after == before and after.path.read_bytes() == before.path.read_bytes()


@pytest.mark.parametrize(
    ("lang", "medium", "words"),
    [
        (Language.en, GrowingMedium.bark, "check the bark first"),
        (Language.uk, GrowingMedium.bark, "спершу перевірити кору"),
        (Language.en, GrowingMedium.soil, "check the soil first"),
        (Language.en, GrowingMedium.unknown, "check the soil first"),
        (Language.uk, GrowingMedium.soil, "спершу перевірити ґрунт"),
        (Language.uk, GrowingMedium.unknown, "спершу перевірити ґрунт"),
    ],
)
def test_a_bark_check_names_the_bark_on_the_card(
    lang: Language, medium: GrowingMedium, words: str
) -> None:
    assert copy.action_word(lang, DecisionAction.check_first, medium) == words
    inp = f.card(next_action=NextAction(action=DecisionAction.check_first, medium=medium))
    assert words in str(texts_of(build_plant_card(inp, lang), "next"))


def test_the_medium_leaves_other_actions_alone() -> None:
    for lang in (Language.en, Language.uk):
        assert copy.action_word(lang, DecisionAction.water, GrowingMedium.bark) == copy.action_word(
            lang, DecisionAction.water
        )


@pytest.mark.parametrize(
    ("medium", "words"),
    [
        (GrowingMedium.bark, "Next: check the bark first"),
        (GrowingMedium.soil, "Next: check the soil first"),
        (GrowingMedium.unknown, "Next: check the soil first"),
    ],
)
async def test_the_resolver_hands_the_plants_medium_to_the_card(
    world: World, monkeypatch: pytest.MonkeyPatch, medium: GrowingMedium, words: str
) -> None:
    pid = world.ids["monstera"]
    world.services.store.set_plant(pid, medium=medium)
    engine = world.fake.engine
    real = engine.guarded_advice

    async def check_first(plant_id: PlantId, **kw: Any) -> Any:
        advice = await real(plant_id, **kw)
        return advice.model_copy(update={"action": DecisionAction.check_first})

    monkeypatch.setattr(engine, "guarded_advice", check_first)
    resolved = await world.render._resolver.plant_card(pid)
    assert isinstance(resolved.data, PlantCardInput) and resolved.data.next_action is not None
    assert resolved.data.next_action.medium is medium
    assert texts_of(build_plant_card(resolved.data), "next") == [words]
