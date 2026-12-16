# ruff: noqa: RUF001  (the en dashes of the normative texts)
"""Ukrainian: every text the care package composes comes in the reader's language (i18n.md, I1 stage 2).

The sweep rule: a text drawn in Ukrainian holds no word in Latin letters except names, units and codes.
Names here are Cyrillic or are not part of the checked fields; the one code is the letter of a wall.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import pytest
from pydantic import BaseModel

from plantnurse.care.copy import CARE
from plantnurse.care.spots import spot_words
from plantnurse.care.technique import _amount_note
from plantnurse.care.wording import RISK_TEXT, pattern_text, risk_text
from plantnurse.domain.care_advisor import CheckWording
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CheckKind,
    Compass8,
    DiagnosisAction,
    Drainage,
    GrowingMedium,
    HeatmapSpotKind,
    IssueKey,
    Language,
    ObservationKind,
    ObstructionPreset,
    PestType,
    PlantStatus,
    PotSize,
    RoomKind,
    StandingRiskKind,
    TaskKind,
    Wall,
    WateringSensitivity,
    WindowSizePreset,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import Room, RoomGeometry, WindowInput
from plantnurse.i18n import fmt_date
from tests.care.conftest import BERLIN, CareWorld
from tests.care.stubs import LightScript, plan_of, rated
from tests.care.test_health_h1a import sign
from tests.care.test_pests import infect, run_rounds
from tests.care.test_recovery import critical_plant, jobs
from tests.care.test_report import build_november
from tests.fakes.lang import TEXT_FIELDS

UK, EN = Language.uk, Language.en
LATIN = re.compile(r"[A-Za-z]+")
CYRILLIC = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")
WALL_LETTER = re.compile(r"стіни [A-D]\b")  # a room without windows names its walls by letter
PLACEHOLDER = re.compile(r"\{[a-z_]+\}")
JUNE = date(2027, 6, 15)
JANUARY = date(2027, 1, 15)
A = DiagnosisAction


def texts_of(value: object) -> list[str]:
    """Every display text in a DTO or a collection of them."""
    if isinstance(value, BaseModel):
        found: list[str] = []
        for name in type(value).model_fields:
            field = getattr(value, name)
            if isinstance(field, str) and name in TEXT_FIELDS:
                found.append(field)
            elif isinstance(field, (BaseModel, tuple, list)):
                found += texts_of(field)
        return found
    if isinstance(value, (tuple, list)):
        return [t for v in value for t in texts_of(v)]
    return []


def assert_ukrainian(*values: object) -> list[str]:
    """The sweep: Ukrainian words only, within 200 characters, nothing left in English."""
    found = texts_of(values)
    assert found, "nothing drawn"
    for text in found:
        assert CYRILLIC.search(text), text
        assert not LATIN.findall(WALL_LETTER.sub("", text)), text
        assert len(text) <= 200, text
        assert not text.startswith("[uk] ")
    return found


def day(d: date) -> str:
    return fmt_date(UK, d, "day")


async def uk_home(w: CareWorld) -> tuple[RoomId, int]:
    """A room with a Cyrillic name and its one window."""
    room = await w.inventory.quick_room(
        w.admin, "Вітальня", Compass8.s,
        window=WindowSizePreset.medium, obstruction=ObstructionPreset.open_sky,
    )  # fmt: skip
    return room.id, room.windows[0].id


# -- the catalog ----------------------------------------------------------------------------------


def test_every_ukrainian_entry_is_ukrainian_and_fits() -> None:
    tables = CARE._tables[UK]
    assert len(tables) == len(CARE.keys()) == 138
    for key, entry in tables.items():
        for form in [entry] if isinstance(entry, str) else entry.values():
            bare = PLACEHOLDER.sub("", form)
            assert not LATIN.findall(bare), (key, form)
            assert CYRILLIC.search(bare) or key == "spot.words", (key, form)
            assert len(bare) <= 200, key


@pytest.mark.parametrize(
    ("count", "text"),
    [
        (1, "Перший 1 день тут, потім — остаточне місце."),
        (2, "Перші 2 дні тут, потім — остаточне місце."),
        (5, "Перші 5 днів тут, потім — остаточне місце."),
        (11, "Перші 11 днів тут, потім — остаточне місце."),
        (21, "Перший 21 день тут, потім — остаточне місце."),
    ],
)
def test_counts_use_the_ukrainian_plural_forms(count: int, text: str) -> None:
    assert CARE.n(UK, "spot.step", count) == text
    assert CARE.n(EN, "spot.step", 1) == "First 1 day here, then the final spot."


# -- standing risks, patterns ----------------------------------------------------------------------


async def test_every_risk_kind_has_its_two_texts_in_both_languages() -> None:
    for kind in StandingRiskKind:
        assert risk_text(EN, kind) == RISK_TEXT[kind]
        explanation, fix = risk_text(UK, kind)
        assert CYRILLIC.search(explanation) and CYRILLIC.search(fix)
        assert len(explanation) <= 200 and len(fix) <= 200


async def test_risks_come_in_the_readers_language_and_the_stored_fix_stays_english(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no, species_known=False, new_to_home_on=w.today)
    await w.advisor.evaluate_risks(pid)
    await w.drain()
    uk = await w.advisor.standing_risks(pid, lang=UK)
    en = await w.advisor.standing_risks(pid)
    assert {r.kind for r in uk} >= {
        StandingRiskKind.no_drainage,
        StandingRiskKind.species_unknown,
        StandingRiskKind.new_to_home,
    }
    assert [(r.risk_id, r.kind, r.trigger) for r in uk] == [
        (r.risk_id, r.kind, r.trigger) for r in en
    ]
    assert_ukrainian(uk)
    for risk in uk:
        assert (risk.explanation, risk.fix) == risk_text(UK, risk.kind)
    assert (await w.advisor.standing_risks(pid, lang=EN)) == en
    assert assert_ukrainian(await w.advisor.open_risks(lang=UK))
    # what is stored in the task keeps English
    fix = next(o for o in await w.kinds(pid, TaskKind.risk_fix))
    assert (fix.payload or {})["text"] == RISK_TEXT[StandingRiskKind(fix.payload["risk_kind"])][1]


async def test_a_room_pattern_says_its_cause_in_ukrainian(world: CareWorld) -> None:
    w = world
    room_id, _ = await uk_home(w)
    a, b = await w.plant(room_id=room_id), await w.plant(room_id=room_id)
    await sign(w, a)
    await sign(w, b)
    (pattern,) = await w.advisor.room_patterns(lang=UK)
    assert pattern.text == f"{CARE.t(UK, 'pattern.lead')} {CARE.t(UK, 'pattern.unknown')}"
    assert_ukrainian(pattern)
    assert (await w.advisor.room_patterns(room_id))[0].text.startswith("Several plants here")
    for cause in (
        "radiator",
        "cold_draught",
        "too_dark",
        "scorch_risk",
        "dry_heated_air",
        "unknown",
    ):
        assert len(pattern_text(UK, cause)) <= 200


# -- technique and check wording --------------------------------------------------------------------


async def test_technique_in_ukrainian_for_every_method_and_note(world: CareWorld) -> None:
    w = world
    soak = await w.plant(saucer=True, drainage=Drainage.unknown, crown_rot_prone=False)
    en = await w.advisor.technique_for(soak)
    uk = await w.advisor.technique_for(soak, lang=UK)
    lo, hi = en.amount_min_ml, en.amount_max_ml
    assert uk.text == f"Приблизно {lo}–{hi} мл: щедро полийте й дайте воді стекти."
    assert (
        [n.key for n in uk.notes]
        == [n.key for n in en.notes]
        == [
            "technique.note.drainage_unknown",
            "technique.note.saucer",
        ]
    )
    assert uk.notes[1].text == "Через 15 хвилин вилийте воду з піддонка."
    assert (uk.method, uk.amount_min_ml, uk.empty_saucer) == (en.method, lo, True)

    guess = await w.plant(pot_size=PotSize.unknown, water_quality_sensitive=True)
    est = await w.advisor.technique_for(guess, lang=UK)
    en_est = await w.advisor.technique_for(guess)
    assert est.amount_is_estimate
    assert est.text == (
        f"Приблизно {en_est.amount_min_ml}–{en_est.amount_max_ml} мл (орієнтовно): "
        "щедро полийте й дайте воді стекти."
    )
    assert est.notes[-1].text == "Використовуйте дощову або фільтровану воду кімнатної температури."

    bottom = await w.plant(crown_rot_prone=True)
    assert (await w.advisor.technique_for(bottom, lang=UK)).text.startswith("Приблизно ")
    assert "полив знизу" in (await w.advisor.technique_for(bottom, lang=UK)).text
    small = await w.plant(drainage=Drainage.no)
    sm = await w.advisor.technique_for(small, lang=UK)
    assert sm.text.endswith("поливайте повільно, малими порціями.")
    assert (
        sm.notes[0].text
        == "У цьому горщику немає дренажного отвору: дивіться його постійний ризик."
    )
    bark = await w.plant(medium=GrowingMedium.bark)
    reservoir = await w.plant(medium=GrowingMedium.clay_pebbles_reservoir)
    water = await w.plant(medium=GrowingMedium.water_culture)
    gnats = await w.plant()
    await infect(w, gnats, PestType.fungus_gnats)
    drawn = [
        uk, est, await w.advisor.technique_for(bottom, lang=UK), sm,
        await w.advisor.technique_for(bark, lang=UK),
        await w.advisor.technique_for(reservoir, lang=UK),
        await w.advisor.technique_for(water, lang=UK),
        await w.advisor.technique_for(gnats, lang=UK),
    ]  # fmt: skip
    assert (
        drawn[-1].notes[-1].text
        == "Грибні комарики: перед поливом дайте верхнім 2–3 см підсохнути."
    )
    assert_ukrainian(drawn)
    assert await w.advisor.technique_for(soak, lang=EN) == en


def test_the_learned_amount_says_why_in_ukrainian() -> None:
    assert _amount_note(1.15, UK) == "Кількість збільшено на 15%: раніше ґрунт висихав надто рано."
    assert (
        _amount_note(0.85, UK) == "Кількість зменшено на 15%: ґрунт надто довго залишався вологим."
    )
    assert _amount_note(1.15, EN) == "Amount tuned up 15%: it dried out early before."
    assert _amount_note(1.0, UK) is None


def shape(wording: CheckWording) -> list[Any]:
    return [
        wording.check_kind,
        wording.key,
        [(a.level, a.meaning, a.not_yet_label is None) for a in wording.answers],
    ]


async def test_check_wording_in_ukrainian_keeps_the_meaning_of_every_answer(
    world: CareWorld,
) -> None:
    w = world
    combos = [
        (GrowingMedium.soil, WateringSensitivity.moisture_loving),
        (GrowingMedium.soil, WateringSensitivity.average),
        (GrowingMedium.soil, WateringSensitivity.drought_tolerant),
        (GrowingMedium.bark, None),
        (GrowingMedium.clay_pebbles_reservoir, None),
    ]
    drawn = []
    for medium, sensitivity in combos:
        for diameter in (None, 10.0, 18.0, 30.0):
            uk = w.advisor.check_wording_for(medium, sensitivity, pot_diameter_cm=diameter, lang=UK)
            en = w.advisor.check_wording_for(medium, sensitivity, pot_diameter_cm=diameter)
            assert uk is not None and en is not None and shape(uk) == shape(en)
            assert uk.note is None and uk.method_hint != en.method_hint
            drawn.append(uk)
    assert {c.check_kind for c in drawn} == set(CheckKind) - {CheckKind.reservoir} | {
        CheckKind.reservoir
    }
    assert w.advisor.check_wording_for(GrowingMedium.water_culture, None, lang=UK) is None
    assert_ukrainian(drawn)
    soil = w.advisor.check_wording_for(GrowingMedium.soil, WateringSensitivity.average, lang=UK)
    assert soil is not None
    assert (
        soil.answers[1].not_yet_label == "Ще ні: вологий" and soil.answers[0].not_yet_label is None
    )


async def test_the_gnat_note_comes_in_the_readers_language(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await infect(w, pid, PestType.fungus_gnats)
    uk = await w.advisor.check_wording(pid, lang=UK)
    en = await w.advisor.check_wording(pid)
    assert en is not None and en.note == "Fungus gnats: let the top 2–3 cm dry before watering."
    assert (
        uk is not None
        and uk.note == "Грибні комарики: перед поливом дайте верхнім 2–3 см підсохнути."
    )
    assert_ukrainian(uk)


# -- light advice -----------------------------------------------------------------------------------


async def test_spot_words_in_ukrainian(world: CareWorld) -> None:
    w = world

    async def hall(*windows: WindowInput) -> Room:
        return await w.inventory.create_room(
            w.admin,
            RoomGeometry(
                name="Hall", kind=RoomKind.indoor, width_m=4.0, depth_m=4.0, height_m=2.5,
                rotation_deg=0.0, windows=windows,
            ),
        )  # fmt: skip

    def win(offset: float = 1.0) -> WindowInput:
        return WindowInput(wall=Wall.A, offset_m=offset, width_m=1.5, height_m=1.4, sill_m=0.8)

    room = await hall(win())
    wid = room.windows[0].id

    def words(x: float, y: float, h: float = 0.8, kind: Any = HeatmapSpotKind.wall_band) -> str:
        return spot_words(room, rated(room.id, x, y, 3.0, kind=kind, height=h, window_id=wid), UK)

    assert words(1.75, 3.9, kind=HeatmapSpotKind.sill) == "Hall: на підвіконні північного вікна"
    assert words(1.75, 3.5) == "Hall: біля північного вікна, на рівні столу"
    assert words(1.75, 2.9) == "Hall: приблизно за метр від північного вікна, на рівні столу"
    assert words(1.75, 1.5, 1.2) == "Hall: приблизно за 2,5 м від північного вікна, на рівні полиці"
    assert (
        words(3.8, 3.5, 0.3) == "Hall: біля північного вікна, праворуч від нього, на рівні підлоги"
    )
    assert words(0.1, 3.5) == "Hall: біля північного вікна, ліворуч від нього, на рівні столу"
    two = await hall(win(0.2), win(2.3))
    spot = rated(two.id, 3.0, 3.8, 3.0, kind=HeatmapSpotKind.sill, window_id=two.windows[1].id)
    assert spot_words(two, spot, UK) == "Hall: на підвіконні північного вікна 2"
    bare = await hall()
    assert (
        spot_words(bare, rated(bare.id, 1.0, 2.0, 3.0, height=0.8), UK)
        == "Hall: приблизно 1 м від стіни D"
    )
    # the English words are the ones the package always wrote
    assert (
        spot_words(two, spot)
        == spot_words(two, spot, EN)
        == "Hall: on the sill of the north window 2"
    )


async def test_best_spot_in_ukrainian_for_every_outcome(
    world: CareWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world
    room_id, window_id = await uk_home(w)
    advice = []
    # outdoor and not available
    outdoor = await w.plant(outdoor=True)
    out = await w.advisor.best_spot(outdoor, lang=UK)
    assert out.text == "Порівняння місць стосується лише кімнатних рослин."
    unknown = await w.plant(room_id=room_id)  # no light script: Light has no answer
    assert (
        await w.advisor.best_spot(unknown, lang=UK)
    ).text == "Поради щодо світла поки недоступні."
    advice += [out, await w.advisor.best_spot(unknown, lang=UK)]
    # June: move with a step, a scorch warning, fine, no adequate spot, hold in place
    w.set_today(JUNE)
    moving, fine, none, hold = [await w.plant(room_id=room_id) for _ in range(4)]
    w.light.scripts[moving] = LightScript(
        dli=1.2,
        spring_scorch=frozenset({7}),
        candidates=[
            rated(room_id, 2.0, 2.0, 4.0, window_id=window_id),
            rated(room_id, 1.0, 1.0, 2.6, kind=HeatmapSpotKind.wall_band),
        ],
    )
    w.light.scripts[fine] = LightScript(dli=4.0)
    w.light.scripts[none] = LightScript(
        dli=0.3, candidates=[rated(room_id, 2, 2, 0.5, window_id=window_id)]
    )
    w.light.scripts[hold] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 4.0, window_id=window_id)]
    )
    await w.set_status(hold, PlantStatus.stressed)
    await w.drain()
    go = await w.advisor.best_spot(moving, lang=UK)
    assert go.text == "Кращі місця для цієї рослини:"
    assert go.spots[0].place.words == "Вітальня: на підвіконні південного вікна"
    assert go.spots[0].step is not None
    assert go.spots[0].step.text == "Перші 7 днів тут, потім — остаточне місце."
    assert go.scorch_warning == (
        "З липня це місце отримує сильне пряме сонце; відсуньте рослину від вікна заздалегідь."
    )
    advice += [go]
    for pid, text in (
        (fine, "Це місце їй підходить."),
        (none, "У вашому домі немає місця, достатньо світлого для цієї рослини."),
        (
            hold,
            "Поки що залиште її на місці: переставляння на початку одужання — додатковий стрес.",
        ),
    ):
        got = await w.advisor.best_spot(pid, lang=UK)
        assert got.text == text
        advice.append(got)
    # January: only compared
    w.set_today(JANUARY)
    cmp_only, brightest = await w.plant(room_id=room_id), await w.plant(room_id=room_id)
    w.light.scripts[cmp_only] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 0.9, window_id=window_id)]
    )
    w.light.scripts[brightest] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 0.7, window_id=window_id)]
    )
    only = await w.advisor.best_spot(cmp_only, lang=UK)
    assert only.text == "Світліші місця, які у вас є:"
    top = await w.advisor.best_spot(brightest, lang=UK)
    assert top.text == "Це найсвітліше місце, яке у вас є."
    advice += [only, top]
    assert_ukrainian(advice)
    # English, asked for or not, is what it always was
    assert (await w.advisor.best_spot(brightest, lang=EN)) == await w.advisor.best_spot(brightest)
    assert (await w.advisor.best_spot(brightest)).text == "This is the brightest spot you have."


async def test_the_seasonal_advice_task_keeps_its_english_text(world: CareWorld) -> None:
    from plantnurse.care.handlers import Handlers

    w = world
    w.set_today(date(2027, 3, 15))
    room_id, _ = await uk_home(w)
    pid = await w.plant(room_id=room_id)
    w.light.scripts[pid] = LightScript(dli=4.0, spring_scorch=frozenset({4}))
    await Handlers(w.advisor).job_daily(w.clock.now())
    (task,) = await w.kinds(pid, TaskKind.seasonal_advice)
    assert (task.payload or {})["text"] == (
        "From April this spot gets strong direct sun; consider moving it back."
    )


# -- pests ------------------------------------------------------------------------------------------


async def test_the_pest_protocol_in_ukrainian(world: CareWorld) -> None:
    w = world
    mites, gnats = await w.plant(), await w.plant()
    await infect(w, mites, PestType.spider_mites)
    await infect(w, gnats, PestType.fungus_gnats)
    due = day(w.today)
    view = await w.advisor.active_pest_protocol(mites, lang=UK)
    assert view is not None and view.text == (
        f"Павутинні кліщі: обробка 1 із 3, запланована на {due} Тримайте рослину окремо від інших."
    )  # the short date ends in its own dot ("1 груд."), so the sentence adds none
    traps = await w.advisor.active_pest_protocol(gnats, lang=UK)
    assert traps is not None
    assert (
        traps.text
        == "Грибні комарики: розставте пастки й дайте верхнім 2–3 см підсохнути перед поливом."
    )
    en = await w.advisor.active_pest_protocol(mites)
    assert en is not None and en.text.startswith("Spider mites: treatment round 1 of 3 due ")
    await run_rounds(w, mites, 3, 5)
    clean = await w.advisor.active_pest_protocol(mites, lang=UK)
    assert clean is not None and clean.text == (
        "Павутинні кліщі: обробку завершено, чистих оглядів — 0 із 2. Тримайте рослину окремо від інших."
    )
    assert_ukrainian(view, traps, clean)


def test_every_pest_type_has_a_name_in_both_languages() -> None:
    for pest in PestType:
        assert CARE.t(UK, f"pest.{pest.value}") and CARE.t(EN, f"pest.{pest.value}")


# -- recovery, plans, upgrades ------------------------------------------------------------------------


async def test_a_plan_comes_in_ukrainian_and_model_text_goes_through_translations(
    world: CareWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world
    w.ai.rescue_script = plan_of(
        (0, A.water, "Water lightly."),
        (0, A.feed, "Feed it."),
        (1, A.repot, "Repot it."),
        (2, A.move, "Move it."),
        (7, A.observe, "Look on day 7", ObservationKind.better),
    )
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    store = w.translations.stored
    store[(UK, "Keep it calm.")] = "Не турбуйте її."
    # the model's wording has no translation yet: it stays English and is queued
    plan = await w.advisor.current_plan(pid, lang=UK)
    english = await w.advisor.current_plan(pid)
    assert plan is not None and english is not None
    assert (UK, "Look on day 7") in w.translations.queued
    by_action = {s.action: s for s in plan.steps}
    assert (
        by_action[A.observe].wording == "Look on day 7"
        and plan.standing_instructions == "Не турбуйте її."
    )
    store[(UK, "Look on day 7")] = "Огляд на сьомий день"
    plan = await w.advisor.current_plan(pid, lang=UK)
    assert plan is not None
    by_action = {s.action: s for s in plan.steps}
    assert by_action[A.observe].wording == "Огляд на сьомий день"
    assert [s.action for s in plan.steps] == [s.action for s in english.steps]
    assert [s.held for s in plan.steps] == [s.held for s in english.steps]
    # the steps care holds are worded by care, in the reader's language
    assert by_action[A.repot].held and by_action[A.repot].wording == CARE.t(UK, "plan.repot_held")
    assert by_action[A.move].held and by_action[A.move].held_reason == CARE.t(UK, "plan.move_held")
    assert by_action[A.repot].held_reason == by_action[A.repot].wording
    assert_ukrainian(plan.steps[:1], [s for s in plan.steps if s.held])
    # English readers never reach the translation service
    w.translations.queued.clear()
    await w.advisor.current_plan(pid)
    assert w.translations.queued == []


async def test_the_language_reaches_the_engine_from_the_plan(
    world: CareWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world
    engine = w.container.get(Engine)
    seen: list[Language] = []
    real = engine.guarded_advice

    async def spy(plant_id: PlantId, *, lang: Language = EN) -> Any:
        seen.append(lang)
        return await real(plant_id, lang=lang)

    monkeypatch.setattr(engine, "guarded_advice", spy)
    w.ai.rescue_script = plan_of((0, A.water, "Water lightly."))
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    seen.clear()
    await w.advisor.current_plan(pid, lang=UK)
    await w.advisor.current_plan(pid)
    assert seen == [UK, EN]


async def test_a_plan_made_from_a_diagnosis_words_its_own_checkpoints_in_ukrainian(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await w.diagnose(pid, issue_key=IssueKey.other)
    await w.drain()
    plan = await w.advisor.current_plan(pid, lang=UK)
    assert plan is not None and plan.steps
    assert {s.wording for s in plan.steps} == {"Подивіться, який вигляд має рослина."}
    assert {s.wording for s in (await w.advisor.current_plan(pid) or plan).steps} == {
        "Check how it looks."
    }
    # the stored task keeps its English wording
    checkpoints = await w.kinds(pid, TaskKind.rescue_checkpoint)
    assert {(o.payload or {})["wording"] for o in checkpoints} == {"Check how it looks."}
    assert_ukrainian(plan.steps)


async def test_the_upgrade_suggestion_in_ukrainian(world: CareWorld) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=15)
    await jobs(w)
    uk = await w.advisor.upgrade_suggestion(pid, lang=UK)
    en = await w.advisor.upgrade_suggestion(pid)
    assert uk is not None and en is not None and uk.key == en.key == "upgrade.stressed"
    when = day(uk.positive_sign_at.astimezone(BERLIN).date())
    assert uk.text == (
        f"Новий приріст ({when}) і вже 14 днів немає нових симптомів: позначити як «у стресі»?"
    )
    assert en.text.startswith("New growth on ") and "14 days" in en.text
    assert (uk.from_status, uk.to_status, uk.suggested_at) == (
        en.from_status,
        en.to_status,
        en.suggested_at,
    )
    assert_ukrainian(uk)
    assert CARE.n(UK, "upgrade.photo", 14, when="вт, 1 груд.", status="здорова") == (
        "Краще фото (вт, 1 груд.) і вже 14 днів немає нових симптомів: позначити як «здорова»?"
    )


# -- the monthly report -----------------------------------------------------------------------------


async def test_the_report_headline_and_notice_are_composed_for_the_reader(world: CareWorld) -> None:
    w = world
    await build_november(w)
    w.set_today(date(2026, 12, 1))
    built = await w.advisor.build_report("2026-11")
    assert built.headline == "November: 2 recovering, 4 stable, 1 declining."  # stored in English
    uk = await w.advisor.latest_report(lang=UK)
    en = await w.advisor.latest_report()
    assert uk is not None and en is not None
    assert uk.headline == "Звіт за листопад: одужують — 2, стабільні — 4, погіршуються — 1."
    assert en.headline == built.headline
    assert uk.model_copy(update={"headline": en.headline}) == en
    notice = await w.advisor.report_ready(lang=UK)
    assert notice is not None and notice.line == (
        "Місячний звіт про ваші рослини готовий — відкрийте його на сторінці «Головна»."
    )
    ready = await w.advisor.report_ready()
    assert (
        ready is not None
        and ready.line == "Your monthly plant report is ready — open it from Home."
    )
    assert_ukrainian(uk, notice)
    await w.advisor.mark_announced("2026-11")
    assert await w.advisor.report_ready(lang=UK) is None


async def test_the_headline_keeps_its_figures_when_a_plant_is_purged(world: CareWorld) -> None:
    w = world
    month = await build_november(w)
    w.set_today(date(2026, 12, 1))
    built = await w.advisor.build_report("2026-11")
    before = await w.advisor.latest_report()
    assert before is not None and len(before.plants) == len(built.plants)
    await w.advisor.reports.purge_plant(month.stable)
    after_en = await w.advisor.latest_report()
    after_uk = await w.advisor.latest_report(lang=UK)
    assert after_en is not None and after_uk is not None
    assert len(after_en.plants) == len(built.plants) - 1  # the plant's line went
    assert after_en.headline == built.headline == "November: 2 recovering, 4 stable, 1 declining."
    assert after_uk.headline == "Звіт за листопад: одужують — 2, стабільні — 4, погіршуються — 1."


async def test_empty_standing_instructions_stay_empty(world: CareWorld) -> None:
    w = world
    w.ai.rescue_script = plan_of((0, A.observe, "Look.", ObservationKind.better)).model_copy(
        update={"standing_instructions": ""}
    )
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    for lang in (EN, UK):
        plan = await w.advisor.current_plan(pid, lang=lang)
        assert plan is not None and plan.standing_instructions == ""


async def test_spots_that_read_the_same_collapse_by_what_they_say_not_by_their_text(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    room_id, window_id = await uk_home(w)
    pid = await w.plant(room_id=room_id)
    w.light.scripts[pid] = LightScript(
        dli=0.8,
        candidates=[
            rated(room_id, 2.0, 2.0, 4.0, window_id=window_id),
            rated(room_id, 2.01, 2.0, 3.9, window_id=window_id),  # the same words: dropped
            rated(room_id, 1.0, 1.0, 3.0, kind=HeatmapSpotKind.wall_band),
        ],
    )
    for lang in (EN, UK):
        advice = await w.advisor.best_spot(pid, lang=lang)
        assert [s.place.growing_season_dli for s in advice.spots] == [4.0, 3.0]


@pytest.mark.parametrize(
    ("medium", "en", "uk"),
    [
        (GrowingMedium.bark, "Check the bark first", "Спершу перевірте кору"),
        (GrowingMedium.soil, "Check the soil first", "Спершу перевірте ґрунт"),
        (GrowingMedium.unknown, "Check the soil first", "Спершу перевірте ґрунт"),
    ],
)
async def test_the_held_water_step_names_the_bark_only_for_bark(
    world: CareWorld, medium: GrowingMedium, en: str, uk: str
) -> None:
    w = world
    w.ai.rescue_script = plan_of((0, A.water, "Water lightly."))
    pid = await w.plant(status=PlantStatus.critical, medium=medium)
    await w.watering(pid, w.clock.now())  # just watered: the guarded advice is not to water
    await jobs(w)
    for lang, expected in ((EN, en), (UK, uk)):
        plan = await w.advisor.current_plan(pid, lang=lang)
        assert plan is not None
        step = plan.steps[0]
        assert step.held and step.wording == expected
