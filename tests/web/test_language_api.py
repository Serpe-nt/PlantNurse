"""The Mini App API in the member's language (i18n.md sections 3-6; web-api.md 10.1).

The engine, care advisor and Render fakes mark their texts "[uk] " when asked for Ukrainian, so a
caller that forgot to pass the reader's language shows up. Texts the web package reads straight from a
store go through Translations.show: FakeTranslations returns a stored translation, else the English
text, which it queues."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest

from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import Translations
from plantnurse.domain.engine import ExtraTask
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    Language,
    LightClass,
    ObservationKind,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    TaskKind,
    TaskResponse,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import TASK_RESPONSES, ReadingInput
from plantnurse.web.api.heatmap import legend_of
from plantnurse.web.copy import COPY
from plantnurse.web.screen_models import response_options
from tests.fakes.ai_routes import FakeAI, build_fake_ai
from tests.fakes.factories import decision
from tests.fakes.household import HELPER_TELEGRAM_ID, HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.screen_fixtures import Json, ScreenApi, Screens, make_screens, make_task

TODAY = date(2026, 12, 1)
LATIN = re.compile(r"[A-Za-z]")
UK = "[uk] "


class Lang:
    """The screens, the fake translations and the two members: Alex (admin, English), Anna (helper)."""

    def __init__(self, screens: Screens, ai: FakeAI) -> None:
        self.screens = screens
        self.ai = ai

    async def anna(self) -> Actor:
        return await self.screens.world.services.users.resolve(HELPER_TELEGRAM_ID)

    async def speak(self, who: str, language: Language) -> None:
        actor = await self.screens.world.admin() if who == "admin" else await self.anna()
        await self.screens.world.services.users.set_language(actor, language)


@pytest.fixture
async def lang(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Lang:
    screens = await make_screens(web, fake_services, canonical_household)
    ai = build_fake_ai(web.clock)
    screens.app.container.provide(Translations, ai.translations)
    return Lang(screens, ai)


async def board(api: ScreenApi) -> Json:
    return await api.ok(await api.get("/api/dashboard"))


def labels_of(item: Json) -> dict[str, str]:
    return {(o["observation"] or o["response"]): o["label"] for o in item["responses"]}


async def test_me_returns_the_members_language(lang: Lang) -> None:
    async with lang.screens.session("admin") as admin, lang.screens.session("helper") as anna:
        assert (await admin.ok(await admin.get("/api/me")))["language"] == "en"
        assert (await anna.ok(await anna.get("/api/me")))["language"] == "en"
        await lang.speak("helper", Language.uk)
        assert (await anna.ok(await anna.get("/api/me")))["language"] == "uk"
        assert (await admin.ok(await admin.get("/api/me")))["language"] == "en"


async def test_response_labels_follow_the_readers_language(lang: Lang) -> None:
    for kind in (TaskKind.water, TaskKind.pest_check, TaskKind.follow_up, TaskKind.rotate):
        await make_task(lang.screens, "monstera", kind)
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("admin") as alex, lang.screens.session("helper") as anna:
        english = {i["kind"]: labels_of(i) for i in (await board(alex))["due"]}
        ukrainian = {i["kind"]: labels_of(i) for i in (await board(anna))["due"]}
    assert english["water"]["watered"] == "Watered" and english["rotate"]["done"] == "Done"
    assert english["follow_up"]["better"] == "Better"
    assert ukrainian["water"]["watered"] == "Полито" and ukrainian["rotate"]["done"] == "Готово"
    assert ukrainian["pest_check"] == {
        "nothing_found": "Нічого не знайдено",
        "found_something": "Щось знайдено",
    }
    assert ukrainian["follow_up"]["better"] == "Краще"
    # the answers of a check come from the care advisor, which was given the language
    assert [v for k, v in ukrainian["water"].items() if k != "watered"]
    assert all(v.startswith(UK) for k, v in ukrainian["water"].items() if k != "watered")


def test_every_observation_and_response_has_ukrainian_wording() -> None:
    for kind in (TaskKind.follow_up, TaskKind.photo_request, TaskKind.risk_fix, TaskKind.rotate):
        for option in response_options(kind, None, Language.uk):
            assert not LATIN.search(option.label), option.label
    for observation in ObservationKind:
        assert COPY.t(Language.uk, f"observation.{observation.value}")
    offered = {r for responses in TASK_RESPONSES.values() for r in responses}
    for response in offered - {
        TaskResponse.photo_sent,
        TaskResponse.reading,
        TaskResponse.observed,
    }:
        assert COPY.t(Language.uk, f"response.{response.value}")


def test_the_ukrainian_catalog_has_no_latin_words_outside_units() -> None:
    for key in sorted(COPY.keys()):
        text = COPY.t(Language.uk, key, edge="1", low="1", high="2", phrase="x")
        assert not LATIN.search(text.replace("x", "")), (key, text)


async def test_plant_detail_texts_come_in_the_readers_language(lang: Lang) -> None:
    ids, world = lang.screens.ids, lang.screens.world
    pid = PlantId(ids["calathea"])
    await world.advisor_arrange.settle()
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("admin") as alex, lang.screens.session("helper") as anna:
        english = await alex.ok(await alex.get(f"/api/plants/{pid}"))
        ukrainian = await anna.ok(await anna.get(f"/api/plants/{pid}"))
    assert english["standing_risks"] and not english["best_spot"]["text"].startswith(UK)
    assert all(r["fix"].startswith(UK) for r in ukrainian["standing_risks"])
    assert ukrainian["best_spot"]["text"] == UK + english["best_spot"]["text"]
    assert (
        ukrainian["advice"]["advice"]["technique"] == UK + english["advice"]["advice"]["technique"]
    )
    assert ukrainian["check"]["question"] == UK + english["check"]["question"]
    assert all(a["label"].startswith(UK) for a in ukrainian["check"]["answers"])


async def test_stored_decision_texts_go_through_translations_for_a_ukrainian_member(
    lang: Lang,
) -> None:
    ids, world, translations = lang.screens.ids, lang.screens.world, lang.ai.translations
    pid = PlantId(ids["monstera"])
    made = decision(plant_id=pid, action=DecisionAction.water, local_date=TODAY).model_copy(
        update={
            "reason": "The soil is dry.",
            "technique_hint": "Water slowly.",
            "question": "Is the top dry?",
            "extra_tasks": (ExtraTask(kind=TaskKind.rotate, due_in_days=1, note="Turn it."),),
        }
    )
    await world.decisions_arrange.store(made)
    translations.stored[(Language.uk, "The soil is dry.")] = "Ґрунт сухий."
    translations.stored[(Language.uk, "Turn it.")] = "Поверніть."
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("admin") as alex, lang.screens.session("helper") as anna:
        english = (await alex.ok(await alex.get(f"/api/plants/{pid}")))["decision"]["decision"]
        assert translations.queued == []  # an English member never touches the cache
        ukrainian = (await anna.ok(await anna.get(f"/api/plants/{pid}")))["decision"]["decision"]
    assert (
        english["reason"] == "The soil is dry." and english["extra_tasks"][0]["note"] == "Turn it."
    )
    assert ukrainian["reason"] == "Ґрунт сухий."
    assert ukrainian["extra_tasks"][0]["note"] == "Поверніть."
    # no translation yet: the English text stays and is queued (never invented, never an error)
    assert (
        ukrainian["technique_hint"] == "Water slowly."
        and ukrainian["question"] == "Is the top dry?"
    )
    assert (Language.uk, "Water slowly.") in translations.queued
    assert ukrainian["action"] == english["action"] and ukrainian["due_on"] == english["due_on"]


async def test_plant_and_species_names_are_returned_as_stored_and_never_queued(lang: Lang) -> None:
    ids, translations = lang.screens.ids, lang.ai.translations
    pid = PlantId(ids["monstera"])
    plant = await lang.screens.world.services.inventory.plant(pid)
    assert plant.species_name
    translations.stored[(Language.uk, plant.species_name)] = "Монстера"
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("helper") as anna:
        detail = await anna.ok(await anna.get(f"/api/plants/{pid}"))
        listed = await anna.ok(await anna.get("/api/plants"))
    assert detail["facts"]["species_name"] == plant.species_name
    assert detail["facts"]["plant"]["nickname"] == plant.nickname
    shown = {p["plant"]["plant_id"]: p["species_name"] for p in listed["plants"]}
    assert shown[pid] == plant.species_name
    assert (Language.uk, plant.species_name) not in translations.queued


async def test_timeline_reasons_written_by_a_person_are_not_translated(lang: Lang) -> None:
    world, translations = lang.screens.world, lang.ai.translations
    pid = PlantId(lang.screens.ids["monstera"])
    await world.services.health.set_status(
        SYSTEM, pid, PlantStatus.stressed, reason="Leaf spots found.", source=StatusSource.diagnosis
    )
    world.clock.advance(timedelta(hours=1))
    await world.services.health.set_status(
        await world.admin(), pid, PlantStatus.healthy, reason="drooping", source=StatusSource.admin
    )
    translations.stored[(Language.uk, "Leaf spots found.")] = "Знайдено плями на листі."
    translations.stored[(Language.uk, "drooping")] = "не має бути"
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("helper") as anna:
        body = await anna.ok(await anna.get(f"/api/plants/{pid}/timeline"))
    assert [i["reason"] for i in body["items"]] == ["Знайдено плями на листі.", "drooping"]
    assert (Language.uk, "drooping") not in translations.queued


async def test_an_accepted_suggestion_reason_is_translated_for_a_ukrainian_reader(
    lang: Lang,
) -> None:
    world, translations = lang.screens.world, lang.ai.translations
    pid = PlantId(lang.screens.ids["monstera"])
    await world.services.health.set_status(
        await world.admin(),
        pid,
        PlantStatus.stressed,
        reason="Upgrade accepted.",
        source=StatusSource.suggestion,
    )
    translations.stored[(Language.uk, "Upgrade accepted.")] = "Покращення прийнято."
    await lang.speak("helper", Language.uk)
    async with lang.screens.session("helper") as anna:
        body = await anna.ok(await anna.get(f"/api/plants/{pid}/timeline"))
    assert [i["reason"] for i in body["items"]] == ["Покращення прийнято."]


async def test_a_stale_completion_answers_in_the_readers_language(lang: Lang) -> None:
    world, pid = lang.screens.world, PlantId(lang.screens.ids["monstera"])
    water = await make_task(lang.screens, "monstera", TaskKind.water)
    await lang.speak("admin", Language.uk)
    async with lang.screens.session("admin") as alex:
        item = next(i for i in (await board(alex))["due"] if i["occurrence_id"] == water)
        option = next(o for o in item["responses"] if o["response"] == "watered")
        await world.services.care.record_reading(
            await lang.anna(),
            pid,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.wet),
        )
        stale = await alex.ok(
            await alex.post(
                f"/api/occurrences/{water}/complete",
                {
                    "seen_care_revision": item["care_state_revision"],
                    "response": option["response"],
                    "operation_id": "lang-stale-1",
                },
            )
        )
    assert stale["outcome"] == "advice_changed" and stale["can_override"] is True
    assert stale["evidence"] and all(e["summary"].startswith(UK) for e in stale["evidence"])
    assert all(e["summary"].startswith(UK) for e in stale["advice"]["advice"]["evidence"])
    assert stale["state"]["items"][0]["responses"][0]["label"] == "Полито"


async def test_the_heatmap_legend_is_in_the_readers_language(lang: Lang) -> None:
    screens = lang.screens
    room = RoomId(screens.ids["living_room"])
    await screens.light.request_heatmap(room)
    await screens.light.process_heatmap_queue()
    await lang.speak("helper", Language.uk)
    async with screens.session("admin") as alex, screens.session("helper") as anna:
        english = (await alex.ok(await alex.get(f"/api/rooms/{room}/heatmap")))["legend"]
        ukrainian = (await anna.ok(await anna.get(f"/api/rooms/{room}/heatmap")))["legend"]
    assert english[0]["label"].startswith("Under ") and ukrainian[0]["label"].startswith(
        "Менше ніж "
    )
    for en, uk in zip(english, ukrainian, strict=True):
        assert (en["index"], en["min_dli"], en["max_dli"], en["reaches"]) == (
            uk["index"],
            uk["min_dli"],
            uk["max_dli"],
            uk["reaches"],
        )
        assert not LATIN.search(uk["label"]), uk["label"]
    assert ukrainian[-1]["label"].endswith("повне сонце")


async def test_legend_numbers_use_a_decimal_comma_in_ukrainian(lang: Lang) -> None:
    english, ukrainian = (legend_of(lang.screens.light, x) for x in (Language.en, Language.uk))
    assert any("." in b.label for b in english)
    assert not any("." in b.label for b in ukrainian)
    assert any("," in b.label for b in ukrainian)
    assert {b.reaches for b in ukrainian[1:]} == set(LightClass)


async def test_the_other_screens_keep_working_for_a_ukrainian_member(lang: Lang) -> None:
    await lang.speak("helper", Language.uk)
    pid = lang.screens.ids["monstera"]
    async with lang.screens.session("helper") as anna:
        for path in (
            "/api/dashboard",
            "/api/household",
            "/api/rooms",
            "/api/plants",
            f"/api/plants/{pid}/light/monthly",
        ):
            assert (await anna.get(path)).status_code == 200, path
