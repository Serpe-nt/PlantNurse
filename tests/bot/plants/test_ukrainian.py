"""Every plants screen and flow step drawn for a Ukrainian reader (i18n.md section 3, brief I1-bot-plants).

The sweep looks for Latin letters: a Ukrainian screen may carry names, a model id or "OK" and nothing else.
Texts the fakes mark with "[uk] " were asked for in Ukrainian from another package, so the sweep skips
them (the mark shows the call carried the reader's language).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pytest
from aiogram.methods import SendMessage

from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.text import rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import (
    CheckSoilParams,
    IntakeQuestionParams,
    NoParams,
    PagedPlantParams,
    PlantParams,
    ScreenParams,
    SoilWalkParams,
    TriageParams,
)
from plantnurse.domain.enums import (
    DiagnosisAction,
    Language,
    LazyFact,
    PlantStatus,
)
from plantnurse.domain.ids import PlantId, RoomId
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, bridge_ai, go, press, say
from tests.bot.plants.test_photos import add_photo
from tests.bot.plants.test_triage import plan_of, step
from tests.bot.snapshots.scenes import code
from tests.bot.snapshots.test_ukrainian import UK, leaks, members_in_ukrainian, names_in
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import (
    diagnose_output,
    diagnosis_content,
    identify_output,
    second_opinion_output,
)

CYRILLIC = re.compile("[А-ЩЬЮЯҐЄІЇа-щьюяґєії]")
UKR = Language.uk


def t(key: str, **params: Any) -> str:
    return COPY.t(UKR, key, **params)


AI_NAMES = {
    "Monstera deliciosa",
    "Pothos x",
    "Fiddle leaf fig",
    "Peace lily",
}  # typed or identified


@pytest.fixture
async def uk(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=["plants"])
    bridge_ai(h)
    await members_in_ukrainian(h, ADMIN, HELPER)
    return h


class Walk:
    """Opens screens and taps buttons by position (a Ukrainian label cannot be tapped by English text)."""

    def __init__(self, h: Harness, names: set[str]) -> None:
        self.h = h
        self.names = names | AI_NAMES
        self.found: list[str] = []

    def check(self, step_name: str, user: int = ADMIN) -> None:
        message = self.h.screen(user)
        shown = message.text + " ".join(b.text for row in message.rows for b in row)
        assert CYRILLIC.search(shown) or UK in shown, f"{step_name}: not Ukrainian: {shown[:80]!r}"
        words = leaks(message.text, self.names)
        for row in message.rows:
            for button in row:
                words += leaks(button.text, self.names)
        if words:
            self.found.append(f"{step_name}: {words} in {message.text[:80]!r}")

    def check_all(self, step_name: str, user: int = ADMIN) -> None:
        """Every message the bot sent the member, not only the live screen."""
        for message in self.h.session.messages(user):
            if not message.from_bot:
                continue
            words = leaks(message.text, self.names)
            for row in message.rows:
                for button in row:
                    words += leaks(button.text, self.names)
            if words:
                self.found.append(f"{step_name}: {words} in {message.text[:80]!r}")

    async def open(self, name: str, params: ScreenParams, user: int = ADMIN) -> None:
        from plantnurse.bot.ui.callbacks import pack_screen

        await press(self.h, user, pack_screen(code(self.h, name), params))
        self.check(f"{name} {type(params).__name__}", user)

    async def tap(self, index: int, label: str, user: int = ADMIN) -> None:
        buttons = [b for row in self.h.screen(user).rows for b in row]
        assert index < len(buttons), (label, [b.text for b in buttons])
        data = buttons[index].callback_data
        assert data is not None, buttons[index].text
        self.h.session.callback(user, self.h.screen(user).message_id, data)
        await go(self.h, user)
        self.check(label, user)

    async def tap_text(self, text: str, label: str | None = None, user: int = ADMIN) -> None:
        """Tap the button whose text holds `text` (taken from a catalog, so no Ukrainian is typed here)."""
        buttons = [b for row in self.h.screen(user).rows for b in row]
        found = [b for b in buttons if text in b.text]
        assert found, (
            f"no button {text!r} on {[b.text for b in buttons]}: {self.h.screen(user).text[:90]!r}"
        )
        assert found[0].callback_data is not None
        self.h.session.callback(user, self.h.screen(user).message_id, found[0].callback_data)
        await go(self.h, user)
        self.check(label or text, user)

    async def type(self, text: str, label: str, user: int = ADMIN) -> None:
        await say(self.h, user, text)
        self.check(label, user)

    def done(self) -> None:
        assert not self.found, "\n".join(self.found)


async def start(h: Harness) -> Walk:
    h.session.text(ADMIN, "/start")
    await h.pump()
    return Walk(h, await names_in(h))


async def test_the_add_plant_flow_is_in_ukrainian(uk: Harness) -> None:
    h = uk
    w = await start(h)
    before = {p.nickname for p in await h.world.services.inventory.plants()}
    h.ai.arrange.script(
        "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
    )
    await w.open("add_plant", NoParams())
    h.session.photo(ADMIN)
    await go(h)
    w.check("candidates")
    await w.tap(0, "candidate")
    await w.tap(0, "room")  # the where-question answered with the first room
    w.check_all("added")
    # not sure yet, a typed name, and "same as the last plant"
    h.ai.arrange.script(
        "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
    )
    await w.open("add_plant", NoParams())
    h.session.photo(ADMIN)
    await go(h)
    await w.tap(2, "none of these")
    w.check_all("typed name asked")
    await w.type("Fiddle leaf fig", "typed name")
    await w.tap(1, "room 2")
    await w.open("add_plant", NoParams())
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    w.check("identification unavailable")
    await w.tap(0, "type the name instead")
    await w.type("Peace lily", "typed after outage")
    w.check_all("add plant")
    added = {p.nickname for p in await h.world.services.inventory.plants()} - before
    assert "Monstera deliciosa" in added  # the first walk added the identified plant
    assert "Fiddle leaf fig" in added  # the typed name
    w.done()


# per fact: the taps (an int is a button position) and typed answers (a str) through every stage
LAZY_WALKS: dict[LazyFact, list[int | str]] = {
    LazyFact.spot: [1, 0],
    LazyFact.height: [4, "60", "40"],
    LazyFact.pot: [4, "25", 0, 0],  # a typed size first, then drainage and material
    LazyFact.medium: [0],
    LazyFact.last_watering: [1],
    LazyFact.new_to_home: [0],
}


async def test_every_lazy_question_stage_is_in_ukrainian(uk: Harness) -> None:
    h = uk
    w = await start(h)
    plant = PlantId(h.ids["aloe"])
    assert set(LAZY_WALKS) == set(LazyFact)
    for fact, walk in LAZY_WALKS.items():
        await w.open("intake_question", IntakeQuestionParams(plant_id=plant, fact=fact))
        for n, move in enumerate(walk):
            assert "❓" in h.screen(ADMIN).text, (fact, n)  # still on a question
            if isinstance(move, str):
                await w.type(move, f"{fact.value} typed {n}")
            else:
                await w.tap(move, f"{fact.value} stage {n}")
        w.check_all(fact.value)
    w.done()


async def test_check_soil_the_soil_walk_and_the_stale_lines_are_in_ukrainian(uk: Harness) -> None:
    h = uk
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await w.open("check_soil", CheckSoilParams(plant_id=plant))
    await w.tap(0, "a reading")
    w.check_all("check soil")
    await w.open("soil_walk", SoilWalkParams(room_id=RoomId(h.ids["living_room"])))
    for n in range(4):
        await w.tap(0, f"soil walk {n}")
    w.check_all("soil walk")
    w.done()


async def test_the_stale_lines_are_in_ukrainian_and_still_offer_the_record(uk: Harness) -> None:
    from plantnurse.domain.actor import member_actor
    from plantnurse.domain.enums import CareKind, Role, TaskKind
    from plantnurse.domain.ids import MemberId
    from plantnurse.domain.services import CareInput

    h = uk
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await w.open("check_soil", CheckSoilParams(plant_id=plant))
    await w.tap(0, "dry reading")
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    await h.world.services.care.log_care(
        anna, plant, CareInput(kind=CareKind.water, happened_at=h.clock.now())
    )
    await w.tap_text(t("read.btn_watered"), "stale: someone else watered")
    assert "Anna" in h.screen(ADMIN).text  # who acted
    labels = [b.text for row in h.screen(ADMIN).rows for b in row]
    assert t("read.btn_watered_too") in labels  # real care is never refused
    # an advice that changed: the occurrence is superseded before the tap
    other = PlantId(h.ids["fern"])
    await h.make_due("fern")
    await w.open("check_soil", CheckSoilParams(plant_id=other))
    await w.tap(0, "dry reading, fern")
    opened = [
        o for o in await h.world.services.tasks.open_for_plant(other) if o.kind is TaskKind.water
    ]
    await h.world.services.tasks.supersede(SYSTEM, opened[-1].id)
    await w.tap_text(t("read.btn_watered"), "stale: advice changed")
    assert t("read.btn_already_watered") in [b.text for row in h.screen(ADMIN).rows for b in row]
    w.check_all("stale")
    w.done()


async def test_log_care_is_in_ukrainian(uk: Harness) -> None:
    h = uk
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await w.open("log_care", PlantParams(plant_id=plant))
    for kind_index in (0, 1, 4):  # water, feed, clean leaves: each asks when, then records
        await w.tap(kind_index, f"care {kind_index}")
        await w.tap(0, f"care {kind_index} now")
        w.check_all("log care done")
        await w.tap_text(t("log.something_else"), "log something else")
    await w.tap(6, "pest check")
    await w.tap(0, "pest check found")
    await w.tap(0, "pest check when")
    await w.tap_text(t("log.something_else"), "log something else")
    await w.tap(7, "new growth")
    await w.tap(1, "new growth earlier")
    await w.tap_text(t("log.undo"), "undo")
    w.check_all("log care")
    w.done()


async def test_edit_chores_photos_and_new_photo_are_in_ukrainian(uk: Harness) -> None:
    from plantnurse.domain.enums import ChoreCadence, TaskKind

    h = uk
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await w.open("edit_plant", PlantParams(plant_id=plant))
    w.names |= {"Big", "Monty", "adansonii"}  # the names typed below
    await w.tap_text(t("edit.btn_rename").split(" ", 1)[1], "rename asked")
    await w.type("Big Monty", "renamed")
    await w.open("edit_plant", PlantParams(plant_id=plant))
    await w.tap_text(t("edit.btn_species").split(" ", 1)[1], "species asked")
    await w.type("Monstera adansonii", "species typed")
    await w.open("edit_plant", PlantParams(plant_id=plant))
    await w.tap_text(t("edit.btn_move").split(" ", 1)[1], "move asked")
    await w.tap(1, "moved")
    await w.open("edit_plant", PlantParams(plant_id=plant))
    await w.tap_text(t("edit.radiator").split("{")[0], "flag toggled")
    await w.tap_text(t("edit.archive").split(" ", 1)[1], "archived")
    inventory = h.world.services.inventory
    assert (await inventory.plant(plant)).archived_at is not None
    await w.open("edit_plant", PlantParams(plant_id=plant))
    await w.tap_text(t("edit.restore").split(" ", 1)[1], "restored")
    now = await inventory.plant(plant)
    assert (now.nickname, now.species_name) == ("Big Monty", "Monstera adansonii")
    assert now.archived_at is None and now.near_radiator is True
    assert now.placement is not None and now.placement.room_id != h.ids["living_room"]  # moved
    await w.open("edit_plant", PlantParams(plant_id=plant))
    await w.tap_text(t("edit.purge_final").split(" ", 1)[1], "purge asked")
    await w.tap_text(t("edit.purge_yes").split(" ", 1)[1], "purge confirm")
    await w.tap(1, "purge cancelled")  # Cancel
    assert plant in [p.id for p in await inventory.plants()]  # nothing was deleted
    # chores changed, then the chores screen and the back-to-normal line
    other = PlantId(h.ids["aloe"])
    admin = await h.world.admin()
    await h.world.engine.set_chore_cadence(admin, other, TaskKind.rotate, ChoreCadence.stopped)
    await h.world.engine.set_chore_cadence(admin, other, TaskKind.mist, ChoreCadence.half)
    await w.open("edit_chores", PlantParams(plant_id=other))
    await w.tap(0, "back to normal")
    # photos: the timeline, a delete question, the new-photo screen and an added photo
    await add_photo(h, admin, other, "a")
    await add_photo(h, admin, other, "b")
    await w.open("photos", PagedPlantParams(plant_id=other))
    assert h.screen(ADMIN).photo
    w.check_all("photos")
    await w.tap_text(t("photo.delete").split(" ", 1)[1], "photo delete asked")
    await w.tap_text(t("photo.keep"), "photo kept")
    await w.open("new_photo", PlantParams(plant_id=other))
    h.session.photo(ADMIN)
    await go(h)
    w.check("photo added")
    w.check_all("edit")
    w.done()


def translating(h: Harness) -> list[str]:
    """Make the translation service answer in Ukrainian; returns the English texts it was asked for."""
    asked: list[str] = []

    async def show(lang: Language, texts: Any) -> tuple[str, ...]:
        assert lang is Language.uk
        asked.extend(texts)
        return tuple(f"Переклад {len(asked)}" for _ in texts)

    h.ai.translations.show = show  # type: ignore[method-assign]
    return asked


async def test_triage_the_card_the_plan_and_the_opinion_are_in_ukrainian(uk: Harness) -> None:
    from plantnurse.bot.plants.callbacks import SoCb

    h = uk
    asked = translating(h)
    critical = diagnosis_content().model_copy(update={"suggested_status": PlantStatus.critical})
    output = diagnose_output().model_copy(update={"content": critical})
    h.ai.arrange.script("diagnose", ok(output))
    w = await start(h)
    plant = PlantId(h.ids["fern"])
    await w.open("triage", TriageParams())
    await w.open("triage", TriageParams(plant_id=plant))
    await w.tap(0, "symptom")
    await w.tap(1, "symptom 2")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(2, "a reading")  # the wet one: no watering advised
    w.check_all("triage reading")
    await w.tap_text(t("tri.diagnose_now"), "diagnose")
    w.check_all("triage done")
    card = next(m for m in h.session.messages(ADMIN) if m.from_bot and "діагноз" in m.text)
    assert critical.summary not in card.text and "Переклад" in card.text
    assert critical.summary in asked  # a stored AI text goes through the translation service
    # nothing the bot wrote itself, and nothing the engine or the advisor wrote, was sent for translation
    assert not [x for x in asked if x.startswith(UK)]
    rescue = next(b for row in card.rows for b in row if b.text == t("card.rescue"))
    await press(h, ADMIN, rescue.callback_data or "")
    assert t("tri.rescue_pending", name="Fern") in h.screen(ADMIN).text
    w.check("rescue pending")
    seen: list[Language] = []
    inner = plan_of(plant, step(0, DiagnosisAction.withhold_water, UK + "Let the soil dry out."))

    async def current_plan(plant_id: PlantId, lang: Language = Language.en) -> Any:
        seen.append(lang)
        view = await inner(plant_id)
        return view.model_copy(update={"standing_instructions": UK + "Keep it bright."})

    h.world.advisor.current_plan = current_plan  # type: ignore[method-assign]
    h.session.callback(ADMIN, card.message_id, rescue.callback_data or "")
    await go(h)
    w.check("rescue plan")
    assert seen == [Language.uk]  # the plan was asked for in the reader's language, and shown as is
    assert UK + "Let the soil dry out." in h.screen(ADMIN).text
    assert (
        UK + "Let the soil dry out." not in asked
    )  # the advisor's text is never sent to translation
    # the second opinion, admin only, a message of its own
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=False)))
    h.session.callback(ADMIN, card.message_id, SoCb(plant_id=plant).pack())
    await go(h)
    opinion = next(m for m in h.session.messages(ADMIN) if m.from_bot and "друга думка" in m.text)
    assert t("so.may_be_wrong") in opinion.text
    w.check_all("second opinion")
    w.done()


async def test_triage_when_the_diagnosis_is_unavailable_says_so_in_ukrainian(uk: Harness) -> None:
    h = uk
    h.ai.arrange.unavailable()
    w = await start(h)
    await w.open("triage", TriageParams(plant_id=PlantId(h.ids["monstera"])))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(t("tri.diagnose_now"), "diagnose")
    assert t("tri.unavailable") in h.screen(ADMIN).text
    w.done()


async def test_a_stored_translation_is_shown_and_an_english_reader_sees_english(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=["plants"])
    bridge_ai(h)
    await members_in_ukrainian(h, ADMIN)  # the admin reads Ukrainian, the helper English
    content = diagnosis_content()
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    h.ai.translations.stored[(Language.uk, content.summary)] = "Збережений переклад підсумку."
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await w.open("triage", TriageParams(plant_id=plant))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(t("tri.diagnose_now"), "diagnose")
    card = next(m for m in h.session.messages(ADMIN) if m.from_bot and "діагноз" in m.text)
    assert "Збережений переклад підсумку." in card.text and content.summary not in card.text
    assert any((Language.uk, content.causes[0].label) in h.ai.translations.queued for _ in [0])
    # the English reader gets the original, with no translation asked for
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    h.session.text(HELPER, "/start")
    await h.pump()
    from plantnurse.bot.ui.callbacks import pack_screen

    await press(h, HELPER, pack_screen(code(h, "triage"), TriageParams(plant_id=plant)))
    assert "Triage" in h.screen(HELPER).text and "Огляд" not in h.screen(HELPER).text


def lengthening(h: Harness, factor: float, extra: int) -> None:
    """Every translation comes back factor times as long as the English, plus extra characters."""

    async def show(lang: Language, texts: Any) -> tuple[str, ...]:
        return tuple(("а" * int(len(x) * factor + extra)) for x in texts)

    h.ai.translations.show = show  # type: ignore[method-assign]


@pytest.mark.parametrize(("factor", "extra"), [(1.5, 40), (6.0, 400)])
async def test_ukrainian_cards_and_captions_stay_within_the_limits(
    uk: Harness, factor: float, extra: int
) -> None:
    h = uk
    lengthening(h, factor, extra)
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await w.open("triage", TriageParams(plant_id=plant))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(t("tri.diagnose_now"), "diagnose")
    parts = [c for c in h.calls_of(SendMessage) if c.chat_id == ADMIN]
    assert parts and all(rendered_length(c.text or "") <= 4096 for c in parts)
    # a photo caption names the plant, the member and the source in the longest words
    admin = await h.world.admin()
    await add_photo(h, admin, plant, "a")
    await w.open("photos", PagedPlantParams(plant_id=plant))
    assert h.screen(ADMIN).photo and rendered_length(h.screen(ADMIN).text) <= 1024


# the texts that are only placeholders and marks, the same in both languages
UNCHANGED = {"q.head", "plan.head", "plan.step", "log.sentence"}


def test_every_plants_text_differs_between_the_languages_but_the_bare_templates() -> None:
    tables = COPY._tables  # the raw entries: plural forms are compared too
    same = {k for k in tables[Language.en] if tables[Language.en][k] == tables[Language.uk][k]}
    assert same == UNCHANGED, sorted(same ^ UNCHANGED)


def test_the_plural_texts_use_the_ukrainian_forms() -> None:
    assert [COPY.n(UKR, "home.facts", n) for n in (1, 2, 5, 11, 21)] == [
        "🌱 Для 1 рослини ще є факти, які можна додати",
        "🌱 Для 2 рослин ще є факти, які можна додати",
        "🌱 Для 5 рослин ще є факти, які можна додати",
        "🌱 Для 11 рослин ще є факти, які можна додати",
        "🌱 Для 21 рослини ще є факти, які можна додати",
    ]
    # 12 to 14 take the "many" form like 11, whatever the last digit
    assert COPY.n(UKR, "home.facts", 12).endswith("рослин ще є факти, які можна додати")


def test_the_ukrainian_plants_texts_hold_no_latin_words_but_the_example_species_name() -> None:
    bad: dict[str, list[str]] = {}
    for key in COPY.keys():  # noqa: SIM118 (a Catalog is not a mapping)
        entry = COPY._tables[Language.uk][key]
        for text in [entry] if isinstance(entry, str) else list(entry.values()):
            text = text.replace("Monstera deliciosa", " ").replace("Pl@ntNet", " ")
            words = re.findall(r"[A-Za-z]+", re.sub(r"\{[a-z_]+\}|<[^>]+>", " ", text))
            if words:
                bad.setdefault(key, []).extend(words)
    assert not bad, bad


async def test_the_plant_card_and_its_plants_line_are_in_ukrainian_within_the_limits(
    uk: Harness,
) -> None:
    h = uk
    w = await start(h)
    plant = PlantId(h.ids["aloe"])
    await w.open(
        "intake_question", IntakeQuestionParams(plant_id=plant, fact=LazyFact.last_watering)
    )
    await w.tap(1, "about a few days ago")  # a reported watering: the card says so
    container = h.app.container  # the first open of a card asks a fact: not under test here
    async with container.db.transaction() as session:
        await container.state_for("bot").set_if_absent(session, f"card_opened:{int(plant)}", {})
    await w.open("plant_card", PlantParams(plant_id=plant))
    card = h.screen(ADMIN)
    assert t("q.last_watering_line", when="", who="Alex").split(":")[0] in card.text
    assert rendered_length(card.text) <= (1024 if card.photo else 4096)
    w.check_all("plant card")
    w.done()


def spy_on_language(target: Any, name: str, calls: list[tuple[str, Language]]) -> None:
    original = getattr(target, name)

    async def spy(*args: Any, **kwargs: Any) -> Any:
        langs = [a for a in (*args, *kwargs.values()) if isinstance(a, Language)]
        calls.append((name, langs[0] if langs else Language.en))
        return await original(*args, **kwargs)

    setattr(target, name, spy)


async def test_the_readers_language_reaches_the_engine_and_the_care_advisor(uk: Harness) -> None:
    h = uk
    calls: list[tuple[str, Language]] = []
    spy_on_language(h.world.engine, "guarded_advice", calls)
    for name in ("check_wording", "technique_for"):
        spy_on_language(h.world.advisor, name, calls)
    w = await start(h)
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await w.open("check_soil", CheckSoilParams(plant_id=plant))
    assert UK + "How does the soil feel" in h.screen(ADMIN).text  # the advisor's wording, marked
    await w.tap(0, "a reading")
    assert UK in h.screen(ADMIN).text  # the technique line, marked
    await w.open("log_care", PlantParams(plant_id=plant))
    await w.tap(0, "water")
    await w.tap(0, "now")
    assert {name for name, _ in calls} >= {"guarded_advice", "check_wording", "technique_for"}
    # calls with no language only read a code (a check kind, a technique's method), never a text
    assert {name for name, lang in calls if lang is Language.uk} == {
        "guarded_advice",
        "check_wording",
        "technique_for",
    }
    w.done()
