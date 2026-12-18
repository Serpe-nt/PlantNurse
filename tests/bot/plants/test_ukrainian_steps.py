"""The steps of the plants flows the first Ukrainian walks do not reach, and the proof that every text is drawn.

Each area claims the catalog keys it must draw in Ukrainian; a claim is checked by recording what the
walk really rendered, and one static test checks that every key is claimed (or listed as unreachable).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.bot.plants import triage
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.domain.bot_framework import (
    CheckSoilParams,
    IntakeQuestionParams,
    NoParams,
    PagedPlantParams,
    PlantParams,
    SoilWalkParams,
    TriageParams,
)
from plantnurse.domain.enums import (
    DiagnosisAction,
    FeedAdvice,
    Language,
    LazyFact,
    RescueState,
    Wall,
)
from plantnurse.domain.ids import PlantId
from plantnurse.i18n import Catalog
from tests.bot.plants import test_ukrainian as first
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, bridge_ai, go, press
from tests.bot.snapshots.test_ukrainian import UK, members_in_ukrainian
from tests.fakes.claude_client import ok

UKR = Language.uk
CLAIMS: dict[str, tuple[str, ...]] = {
    "add": (
        "q.skip",
        "q.later",
        "add.",
        "line.fetch_failed",
        "line.not_a_photo",
        "line.name_too_long",
        "line.unknown_name",
    ),
    "add_plantnet": (
        "add.plantnet_asked",
        "add.plantnet_silent",
        "add.src_both",
        "add.src_plantnet",
    ),
    "edit": ("q.button.", "word.yes", "word.no", "edit.", "chores."),
    "readings": (
        "read.",
        "state.",
        "advice.",
        "line.not_checked",
        "line.too_late_undo",
        "line.undone",
        "word.the_app",
    ),
    "log": ("log.", "kind.", "done.", "when.", "whenlc."),
    "triage": (
        "tri.",
        "card.",
        "plan.",
        "diag.",
        "so.",
        "symptom.",
        "line.held_feed",
        "line.half_feed",
        "line.archived",
        "line.not_allowed",
    ),
    "photos": ("photo.", "source."),
    "add_no_room": ("add.no_room",),
    "lazy": ("q.", "hint.", "home.facts", "line.already", "line.no_window", "line.windows_changed"),
}
UNREACHABLE: dict[str, str] = {
    "chores.members_only": "every member can log care; a stranger gets no screen at all",
}  # key -> why a walk cannot draw it


@pytest.fixture
async def uk(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=["plants"])
    bridge_ai(h)
    await members_in_ukrainian(h, ADMIN, HELPER)
    return h


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """The keys of this catalog drawn in Ukrainian since the test began."""
    drawn: set[str] = set()
    plain, plural = Catalog.t, Catalog.n

    def t(self: Catalog, lang: Language, key: str, /, **params: object) -> str:
        if lang is Language.uk and self.name == COPY.name:
            drawn.add(key)
        return plain(self, lang, key, **params)

    def n(self: Catalog, lang: Language, key: str, count: int, /, **params: object) -> str:
        if lang is Language.uk and self.name == COPY.name:
            drawn.add(key)
        return plural(self, lang, key, count, **params)

    monkeypatch.setattr(Catalog, "t", t)
    monkeypatch.setattr(Catalog, "n", n)
    return drawn


def assert_drawn(drawn: set[str], area: str) -> None:
    """The area drew every key it claims, except those another area claims by name."""
    elsewhere = tuple(p for other, ps in CLAIMS.items() if other != area for p in ps)
    claimed = {
        k
        for k in COPY.keys()  # noqa: SIM118 (a Catalog is not a mapping)
        if k.startswith(CLAIMS[area]) and not k.startswith(elsewhere)
    }
    missing = sorted(claimed - drawn - set(UNREACHABLE))
    assert not missing, missing


async def test_add_area(uk: Harness, seen: set[str]) -> None:
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import GetFile

    from plantnurse.domain.errors import ValidationFailed
    from tests.fakes.factories_edges import identify_output

    h = uk
    w = await first.start(h)
    names = ["Monstera deliciosa", "Pothos x"]
    # six photos in one album: pick three, identify them, finish the questions later
    h.ai.arrange.script("identify", ok(identify_output(0.82, 0.1, names=names)))
    await w.open("add_plant", NoParams())
    h.session.album(ADMIN, 6)
    await go(h)
    w.check("pick photos")
    for index in (0, 1, 2):
        await w.tap(index, f"photo {index}")
    await w.tap_text(COPY.t(UKR, "add.identify_with", count=3).split("3")[0].strip(), "identify")
    await w.tap(0, "candidate")
    await w.tap_text("Living room", "room")
    await w.tap_text(first.t("q.later"), "finish later")  # the done screen: facts still to add
    w.check_all("added")
    # visible problems in the photo: said on the list and again at the end
    problems = identify_output(0.82, 0.1, names=names).model_copy(update={"visible_problems": True})
    h.ai.arrange.script("identify", ok(problems))
    await w.tap_text(first.t("add.several"), "add several")
    h.session.photo(ADMIN)
    await go(h)
    w.check("trouble")
    await w.tap(0, "candidate")
    await w.tap_text("Bedroom", "room")
    await w.tap_text(first.t("q.later"), "finish later")
    w.check_all("trouble done")
    # nothing identified: the photo advice, a typed name that is too long, then not sure
    unsure = identify_output().model_copy(update={"photo_advice": "Take the photo in daylight."})
    h.ai.translations.stored[(UKR, "Take the photo in daylight.")] = (
        "Сфотографуйте при денному світлі."
    )
    h.ai.arrange.script("identify", ok(unsure))
    await w.tap_text(first.t("add.several"), "add several")
    h.session.photo(ADMIN)
    await go(h)
    w.check("could not tell")
    assert "Сфотографуйте при денному світлі." in h.screen(ADMIN).text  # the stored translation
    await w.tap_text(first.t("add.type_name"), "type the name")
    await w.type("x" * 200, "name too long")
    await w.type("   ", "name empty")
    await w.type("Peace lily", "typed")
    await w.tap_text("Living room", "room")
    await w.tap_text(first.t("q.later"), "finish later")
    await w.tap_text(first.t("add.several"), "add several")
    h.ai.arrange.script("identify", ok(identify_output(0.5, names=names[:1])))
    h.session.photo(ADMIN)
    await go(h)
    await w.tap_text(first.t("add.not_sure"), "not sure")  # no species: the plain where question
    await w.tap_text(UI.t(UKR, "nav.cancel"), "cancelled")
    # a photo that is not an image, and one Telegram will not hand over
    real_add = h.world.services.photos.add

    async def refuse(*args: Any, **kwargs: Any) -> Any:
        raise ValidationFailed("photo", "not_an_image")

    h.world.services.photos.add = refuse  # type: ignore[method-assign]
    await w.open("add_plant", NoParams())
    h.session.photo(ADMIN)
    await go(h)
    w.check("not a photo")
    h.world.services.photos.add = real_add  # type: ignore[method-assign]
    await w.open("add_plant", NoParams())
    h.session.script_error(
        GetFile, TelegramBadRequest(method=GetFile(file_id="x"), message="file is too big")
    )
    h.session.document_photo(ADMIN)
    await go(h)
    w.check("fetch failed")
    # identification down: the outage line, a retry, and the name typed instead
    await w.open("add_plant", NoParams())
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    w.check("identification unavailable")
    await w.tap_text(first.t("add.retry"), "retry")
    await w.tap_text(first.t("add.type_instead"), "type the name instead")
    w.check_all("add")
    w.done()
    assert_drawn(seen, "add")


async def test_add_area_with_pl_at_ntnet(make_harness: Callable[..., Any], seen: set[str]) -> None:
    from pydantic import SecretStr

    from tests.bot.plants.test_add_facts import mark, switch
    from tests.fakes.factories_edges import identify_output

    h: Harness = await make_harness(subpackages=["plants"], plantnet_api_key=SecretStr("test-key"))
    bridge_ai(h)
    await members_in_ukrainian(h, ADMIN, HELPER)
    await switch(h, True)
    w = await first.start(h)
    for sources, consulted in ((("both", "plantnet"), True), (("claude", "claude"), False)):
        mark(h, sources, consulted=consulted)
        h.ai.arrange.script(
            "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
        )
        await w.open("add_plant", NoParams())
        h.session.photo(ADMIN)
        await go(h)
        w.check("candidates")
        await w.tap_text(UI.t(UKR, "nav.cancel"), "cancelled")
    w.done()
    assert_drawn(seen, "add_plantnet")


async def test_add_area_in_a_household_without_rooms(uk: Harness, seen: set[str]) -> None:
    h = uk

    async def no_rooms() -> tuple[()]:
        return ()

    h.world.services.inventory.rooms = no_rooms  # type: ignore[method-assign]
    w = await first.start(h)
    await w.open("add_plant", NoParams())
    await w.tap_text(first.t("add.no_photo"), "no photo")
    await w.type("Peace lily", "typed")
    w.done()
    assert_drawn(seen, "add_no_room")


async def test_lazy_area(uk: Harness, seen: set[str]) -> None:
    from plantnurse.domain.services import NewPlant, RoomGeometry, WindowInput
    from tests.fakes.factories import room

    h = uk
    w = await first.start(h)
    await first.test_every_lazy_question_stage_is_in_ukrainian(uk)
    aloe = PlantId(h.ids["aloe"])
    question = IntakeQuestionParams

    async def taps(*moves: int | str) -> None:
        for move in moves:
            if isinstance(move, str):
                await w.type(move, f"typed {move}")
            else:
                await w.tap(move, f"tap {move}")

    # a typed height that does not parse, has a thousands separator, or is very small
    await w.open("intake_question", question(plant_id=aloe, fact=LazyFact.height))
    await taps(4, "abc", "1,500", "2")  # hint.height, hint.separator, confirm
    await w.tap_text(first.t("q.confirm_again"), "again")
    await taps("2")
    await w.tap_text(first.t("q.confirm_yes"), "yes, it is small")
    # then the plant's own height and width, typed badly and then very small
    await taps("abc", "2")  # hint.plant_height, then the small height
    await w.tap_text(first.t("q.confirm_yes"), "yes")
    await taps("abc", "2")  # hint.plant_width, then the small width
    await w.tap_text(first.t("q.confirm_yes"), "yes")
    # a pot typed badly and very narrow
    await w.open("intake_question", question(plant_id=aloe, fact=LazyFact.pot))
    await taps(4, "abc", "2")  # hint.pot, then confirm_wide
    await w.tap_text(first.t("q.confirm_yes"), "yes")
    # a stale button of an earlier stage
    await w.open("intake_question", question(plant_id=aloe, fact=LazyFact.pot))
    old = h.screen(ADMIN).rows[0][0].callback_data
    await taps(0)
    assert old is not None
    await press(h, ADMIN, old)
    w.check("stale question")
    # a helper may not answer a plant fact of a plant they did not add
    monstera = PlantId(h.ids["monstera"])
    h.session.text(HELPER, "/start")
    await h.pump()
    await w.open("intake_question", question(plant_id=monstera, fact=LazyFact.pot), user=HELPER)
    # a room with two windows asks which one, a room with none says so
    await w.open("intake_question", question(plant_id=monstera, fact=LazyFact.spot))
    await w.tap(0, "a window")
    admin = await h.world.admin()
    # the windows are replaced while the question is open: it is asked again from the first screen
    inv = h.world.services.inventory
    there = await inv.room((await inv.plant(monstera)).placement.room_id)  # type: ignore[union-attr]
    spec = there.windows[0].model_dump(exclude={"id", "room_id"})
    base = there.model_dump(include=set(RoomGeometry.model_fields) - {"windows"})
    windows = tuple(WindowInput(**{**spec, "wall": wall}) for wall in (Wall.C, Wall.D))
    await inv.save_room(admin, there.id, there.revision, RoomGeometry(**base, windows=windows))
    await w.tap(0, "a distance")
    await w.tap(0, "a side")
    cellar = await h.world.services.inventory.create_room(admin, room("Cellar", windows=()))
    cave = await h.world.services.inventory.create_plant(
        admin, NewPlant(room_id=cellar.id, nickname="Cave fern")
    )
    w.names |= {"Cave", "fern"}
    await w.open("intake_question", question(plant_id=cave.id, fact=LazyFact.spot))
    # a reported watering today and some days later, said on the plant card
    container = h.app.container
    for plant in (monstera, cave.id):
        async with container.db.transaction() as session:
            await container.state_for("bot").set_if_absent(session, f"card_opened:{int(plant)}", {})
    await w.open("intake_question", question(plant_id=aloe, fact=LazyFact.last_watering))
    await w.tap(0, "today")
    await w.open("plant_card", PlantParams(plant_id=aloe))
    h.clock.advance(timedelta(days=3))
    await w.open("plant_card", PlantParams(plant_id=aloe))
    w.check_all("lazy")
    w.done()
    assert_drawn(seen, "lazy")


async def test_readings_area(uk: Harness, seen: set[str]) -> None:
    from plantnurse.bot.plants import readings
    from plantnurse.domain.actor import SYSTEM
    from plantnurse.domain.enums import TaskKind

    h = uk
    await first.test_check_soil_the_soil_walk_and_the_stale_lines_are_in_ukrainian(uk)
    await first.test_the_stale_lines_are_in_ukrainian_and_still_offer_the_record(uk)
    w = await first.start(h)
    # a plant that is not checked by touch, in the check screen and in the soil walk of every room
    await w.open("check_soil", CheckSoilParams(plant_id=PlantId(h.ids["tradescantia_water"])))
    await w.open("soil_walk", SoilWalkParams())
    for room in await h.world.services.inventory.rooms():
        await w.open("soil_walk", SoilWalkParams(room_id=room.id))
    inventory = h.world.services.inventory
    real_rooms = inventory.rooms

    async def no_rooms() -> tuple[()]:
        return ()

    inventory.rooms = no_rooms  # type: ignore[method-assign]
    await w.open("soil_walk", SoilWalkParams())  # a house with no room yet
    inventory.rooms = real_rooms  # type: ignore[method-assign]
    # a due watering answered through the reading, then a second reading's undo tapped twice and late
    monstera = PlantId(h.ids["monstera"])
    await w.open("check_soil", CheckSoilParams(plant_id=monstera))
    await w.tap(1, "a reading")
    undo = next(
        b.callback_data
        for row in h.screen(ADMIN).rows
        for b in row
        if (b.callback_data or "").startswith("pun")
    )
    assert undo is not None
    await press(h, ADMIN, undo)
    await press(h, ADMIN, undo)  # already undone
    w.check("undone twice")
    await w.open("check_soil", CheckSoilParams(plant_id=monstera))
    await w.tap(1, "a reading again")
    late = next(
        b.callback_data
        for row in h.screen(ADMIN).rows
        for b in row
        if (b.callback_data or "").startswith("pun")
    )
    assert late
    h.clock.advance(timedelta(minutes=11))
    await press(h, ADMIN, late)
    w.check("too late")
    # a check task cancelled by the system before the reading: closed, said in the reader's words
    occ = await h.make_due("fern", TaskKind.check)
    await w.open(
        "check_soil", CheckSoilParams(plant_id=PlantId(h.ids["fern"]), occurrence_id=occ.id)
    )
    await h.world.services.tasks.cancel(SYSTEM, occ.id, reason="test")
    await w.tap(0, "a reading on a cancelled task")
    occ2 = await h.make_due("orchid", TaskKind.check)
    await w.open(
        "check_soil", CheckSoilParams(plant_id=PlantId(h.ids["orchid"]), occurrence_id=occ2.id)
    )
    await h.world.services.tasks.supersede(SYSTEM, occ2.id)
    await w.tap(0, "a reading on a superseded task")
    # an empty room, and a watering that is due: dry, then watered
    from tests.fakes.factories import room as geometry

    await h.world.services.inventory.create_room(await h.world.admin(), geometry("Attic"))
    w.names.add("Attic")
    for found in await h.world.services.inventory.rooms():
        await w.open("soil_walk", SoilWalkParams(room_id=found.id))
    await h.make_due("rosemary")
    await w.open("check_soil", CheckSoilParams(plant_id=PlantId(h.ids["rosemary"])))
    await w.tap(0, "dry")
    await w.tap_text(first.t("read.btn_watered"), "watered")
    # an advice that changed, with no evidence to quote
    assert "надійшла новіша інформація" in readings.stale_text(UKR, {"kind": "changed"})
    dated = {"kind": "already", "who": "Anna", "time": "09:12", "on": "2026-12-10", "state": "done"}
    assert "10 груд." in readings.stale_text(UKR, dated)  # done on an earlier day: the day is said
    w.check_all("readings")
    w.done()
    assert_drawn(seen, "readings")


async def test_log_area(uk: Harness, seen: set[str]) -> None:
    from plantnurse.domain.enums import SymptomKind

    h = uk
    w = await first.start(h)
    monstera = PlantId(h.ids["monstera"])
    await first.test_log_care_is_in_ukrainian(uk)
    await w.open("log_care", PlantParams(plant_id=monstera))
    for index, when in ((1, 2), (2, 1), (3, 0), (5, 0)):  # feed yesterday, mist, rotate, repot
        await w.tap(index, f"care {index}")
        await w.tap(when, f"care {index} when")
        await w.tap_text(first.t("log.something_else"), "log something else")
    await w.tap(6, "pest check")  # found something: the triage button
    await w.tap(1, "found")
    await w.tap(0, "when")
    w.check_all("pest check")
    # a reservoir and a plant in water: their own watering kinds
    for key in ("pothos_reservoir", "tradescantia_water"):
        await w.open("log_care", PlantParams(plant_id=PlantId(h.ids[key])))
        await w.tap(0, f"{key} watering")
        await w.tap(0, f"{key} now")
    # a plant whose feeding the engine holds, and an open symptom that is gone
    await w.open("log_care", PlantParams(plant_id=PlantId(h.ids["calathea"])))
    admin = await h.world.admin()
    await h.world.services.health.record_symptom(
        admin, PlantId(h.ids["aloe"]), SymptomKind.yellowing
    )
    await w.open("log_care", PlantParams(plant_id=PlantId(h.ids["aloe"])))
    await w.tap_text(
        first.t("log.symptom_gone", symptom=first.t("symptom.yellowing")), "symptom gone"
    )
    await w.tap(0, "gone now")
    w.check_all("log")
    w.done()
    assert_drawn(seen, "log")


async def test_triage_area(uk: Harness, seen: set[str]) -> None:
    from aiogram.methods import SendMessage

    from plantnurse.bot.plants.callbacks import RescueCb, SoCb
    from plantnurse.domain.actor import SYSTEM
    from plantnurse.domain.enums import PlanKind, TaskKind, TaskOrigin
    from plantnurse.domain.services import DiagnosisActionItem, NewOccurrence
    from tests.bot.plants.test_triage import plan_of, step
    from tests.fakes.factories_edges import (
        diagnose_output,
        diagnosis_content,
        second_opinion_output,
        staged_plan,
    )

    h = uk
    await first.test_triage_the_card_the_plan_and_the_opinion_are_in_ukrainian(uk)
    w = await first.start(h)
    # the list of an empty household
    inventory = h.world.services.inventory
    real = inventory.plants

    async def nobody() -> tuple[Any, ...]:
        return ()

    inventory.plants = nobody  # type: ignore[method-assign,assignment]
    await w.open("triage", TriageParams())
    inventory.plants = real  # type: ignore[method-assign]
    # a plant that is not checked by touch: the reading step offers to go on
    # (the check was possible when the plant was picked and is not when the step is drawn)
    advisor = h.world.advisor
    real_wording = advisor.check_wording

    async def wording_gone(plant_id: PlantId, *, lang: Language | None = None) -> Any:
        return await real_wording(plant_id) if lang is None else None

    advisor.check_wording = wording_gone  # type: ignore[method-assign]
    await w.open("triage", TriageParams(plant_id=PlantId(h.ids["pothos_reservoir"])))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap_text(first.t("tri.continue"), "continue")
    advisor.check_wording = real_wording  # type: ignore[method-assign]
    h.session.photo(ADMIN)  # one more photo for the diagnosis
    await go(h)
    w.check("photo attached")
    await w.tap_text(UI.t(UKR, "nav.cancel"), "cancel triage")
    # a diagnosis with its follow-up, which the card cancels; and a feeding the engine holds
    monstera = PlantId(h.ids["monstera"])
    due = h.clock.now().date() + timedelta(days=7)
    await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=monstera,
            kind=TaskKind.follow_up,
            origin=TaskOrigin.diagnosis_follow_up,
            due_on=due,
            earliest_on=due,
            latest_on=due,
            idempotency_key="engine:follow_up:1",
            source_ref="diagnosis:1",
        ),
    )
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await w.open("triage", TriageParams(plant_id=monstera))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(first.t("tri.diagnose_now"), "diagnose")
    card = [m for m in h.session.messages(ADMIN) if m.from_bot and "діагноз" in m.text][-1]
    cancel = next(
        b.callback_data
        for row in card.rows
        for b in row
        if (b.callback_data or "").startswith("pcf")
    )
    assert cancel
    h.session.callback(ADMIN, card.message_id, cancel)
    await go(h)
    cancelled = next(m for m in h.session.messages(ADMIN) if m.message_id == card.message_id)
    assert first.t("tri.follow_cancelled") in cancelled.text
    # (the fake message has no entities, so its html_text shows the card's own markup as text)
    w.names |= {"b", "amp", "lt", "gt"}
    # a feeding that the engine holds
    calathea = PlantId(h.ids["calathea"])
    content = diagnosis_content().model_copy(
        update={
            "actions": (
                DiagnosisActionItem(action=DiagnosisAction.feed, wording="Feed it a full dose."),
            )
        }
    )
    h.ai.arrange.script("diagnose", ok(diagnose_output().model_copy(update={"content": content})))
    await w.open("triage", TriageParams(plant_id=calathea))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(first.t("tri.diagnose_now"), "diagnose")
    w.check_all("held feed")
    # a stressed plant's card words its status in the masculine ("Статус: у стресі")
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await w.open("triage", TriageParams(plant_id=PlantId(h.ids["fern"])))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(first.t("tri.diagnose_now"), "diagnose")
    # the answer arrived after the plant had changed: not recorded, so no follow-up is promised
    recorded_diagnose = h.ai.intelligence.diagnose

    async def diagnose_not_recorded(request: Any, actor: Any) -> Any:
        got = await recorded_diagnose(request, actor)
        return got.model_copy(update={"superseded": True, "diagnosis_id": None})

    h.ai.intelligence.diagnose = diagnose_not_recorded  # type: ignore[method-assign]
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await w.open("triage", TriageParams(plant_id=PlantId(h.ids["pothos_reservoir"])))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(first.t("tri.diagnose_now"), "diagnose")
    h.ai.intelligence.diagnose = recorded_diagnose  # type: ignore[method-assign]
    w.check_all("diagnosis not recorded")
    # plans as the advisor guards them: every action held once, then a later open step
    fern = PlantId(h.ids["fern"])
    steps = [
        step(i, action, UK + "Wait.", UK + "Check the soil first.")
        for i, action in enumerate(DiagnosisAction)
    ]
    steps.append(step(30, DiagnosisAction.observe, UK + "Look again."))

    def guarded(kind: PlanKind) -> Any:
        inner = plan_of(fern, *steps, kind=kind)

        async def current_plan(plant_id: PlantId, *, lang: Language = Language.en) -> Any:
            view = await inner(plant_id, lang=lang)
            return view.model_copy(update={"standing_instructions": UK + "Keep it bright."})

        return current_plan

    for kind in (PlanKind.staged, PlanKind.second_opinion):
        h.world.advisor.current_plan = guarded(kind)  # type: ignore[method-assign]
        await press(h, ADMIN, RescueCb(plant_id=fern).pack())
        w.check_all(f"plan {kind.value}")

    async def no_plan(plant_id: PlantId, *, lang: Language = Language.en) -> None:
        return None

    # second opinions (one for each diagnosis): unavailable, then with its plan, then with no plan yet
    revised = second_opinion_output(holds=False)
    opinion = revised.opinion.model_copy(update={"revised_plan": staged_plan()})
    h.ai.arrange.unavailable()
    await press(h, ADMIN, SoCb(plant_id=monstera).pack())
    h.ai.arrange.unavailable(False)
    h.ai.arrange.script("rescue_plan", ok(revised.model_copy(update={"opinion": opinion})))
    h.world.advisor.current_plan = guarded(PlanKind.second_opinion)  # type: ignore[method-assign]
    await press(h, ADMIN, SoCb(plant_id=monstera).pack())
    h.world.advisor.current_plan = no_plan  # type: ignore[method-assign]
    await press(h, ADMIN, SoCb(plant_id=monstera).pack())
    # one that was not recorded (the plant changed during the call; the answer is cached by now)
    recorded_second = h.ai.intelligence.second_opinion

    async def not_recorded(plant_id: PlantId, reason: Any, actor: Any) -> Any:
        got = await recorded_second(plant_id, reason, actor)
        return got.model_copy(update={"superseded": True, "health_log_id": None})

    h.ai.intelligence.second_opinion = not_recorded  # type: ignore[method-assign]
    await press(h, ADMIN, SoCb(plant_id=monstera).pack())
    h.ai.intelligence.second_opinion = recorded_second  # type: ignore[method-assign]
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=True)))
    await press(h, ADMIN, SoCb(plant_id=calathea).pack())
    # a plant that has a diagnosis now: the opinion holds it, and one whose send gets no answer
    await h.world.services.health.record_diagnosis(
        SYSTEM, calathea, diagnosis_content(), analysis_id=None
    )
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=True)))
    await press(h, ADMIN, SoCb(plant_id=calathea).pack())
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=True)))
    h.session.script_timeout(SendMessage, chat_id=ADMIN)
    await press(h, ADMIN, SoCb(plant_id=calathea).pack())
    w.check_all("second opinions")
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, SoCb(plant_id=fern).pack())
    w.check("helper second opinion", HELPER)
    admin = await h.world.admin()
    aloe = PlantId(h.ids["aloe"])
    await inventory.archive(admin, aloe)
    await w.open("triage", TriageParams(plant_id=aloe))
    await press(h, ADMIN, SoCb(plant_id=aloe).pack())
    w.check_all("archived")
    # the last: a diagnosis that is unavailable, tried again, and a second opinion that is unavailable
    h.ai.arrange.unavailable()
    await w.open("triage", TriageParams(plant_id=PlantId(h.ids["orchid"])))
    await w.tap(0, "symptom")
    await w.tap_text(UI.t(UKR, "nav.next"), "next")
    await w.tap(0, "a reading")
    await w.tap_text(first.t("tri.diagnose_now"), "diagnose")
    await w.tap_text(first.t("tri.try_again"), "try again")
    await w.tap_text(first.t("tri.check_soil"), "check soil")
    await press(h, ADMIN, SoCb(plant_id=fern).pack())
    w.check_all("unavailable")
    # the rescue plan that cannot come, the card that was refused, and a half-strength feed line
    from tests.bot.plants.test_qa8_botC_4 import _advice, _episode

    async def gone(plant_id: PlantId, *, lang: Language = Language.en) -> Any:
        return _episode(plant_id, RescueState.unavailable)

    h.world.advisor.current_plan = no_plan  # type: ignore[method-assign]
    h.world.advisor.recovery_episode = gone  # type: ignore[method-assign]
    await press(h, ADMIN, RescueCb(plant_id=fern).pack())
    w.check_all("rescue unavailable")
    assert first.t("tri.card_failed") and first.t("line.half_feed")
    assert first.t("line.half_feed") in triage.action_line(
        DiagnosisAction.feed, "Підживіть", _advice(FeedAdvice.half), UKR
    )
    w.done()
    assert_drawn(seen, "triage")


async def test_edit_area(uk: Harness, seen: set[str]) -> None:
    from plantnurse.bot.plants.callbacks import ChoreCb, EdCb
    from plantnurse.domain.enums import ChoreCadence, TaskKind
    from plantnurse.domain.ids import RoomId
    from plantnurse.domain.services import NewPlant

    h = uk
    await first.test_edit_chores_photos_and_new_photo_are_in_ukrainian(uk)
    w = await first.start(h)
    inventory = h.world.services.inventory
    admin = await h.world.admin()
    monstera = PlantId(h.ids["monstera"])
    # a helper cannot edit a plant they did not add, and no button of the admin's works for them
    h.session.text(HELPER, "/start")
    await h.pump()
    await w.open("edit_plant", PlantParams(plant_id=monstera), user=HELPER)
    await press(h, HELPER, EdCb(plant_id=monstera, act="move").pack())
    w.check("helper move", HELPER)
    # a plant with no species and no place: the edit screen says so, and a move has nowhere to go
    new = await inventory.create_plant(
        admin, NewPlant(room_id=RoomId(h.ids["living_room"]), nickname="Mystery")
    )
    w.names.add("Mystery")
    other = PlantId(h.ids["fern"])
    await h.world.engine.set_chore_cadence(admin, other, TaskKind.rotate, ChoreCadence.stopped)
    await w.open("edit_plant", PlantParams(plant_id=other))  # a changed chore: the Chores button
    w.check("edit with chores")
    real_plant = inventory.plant

    async def unplaced(plant_id: PlantId) -> Any:
        return (await real_plant(plant_id)).model_copy(update={"placement": None})

    await w.open("edit_plant", PlantParams(plant_id=new.id))
    await w.tap_text(first.t("edit.btn_move").split(" ", 1)[1], "move asked")
    inventory.plant = unplaced  # type: ignore[method-assign]
    await w.tap(0, "no place")
    inventory.plant = real_plant  # type: ignore[method-assign]
    # a name that is too long
    await w.open("edit_plant", PlantParams(plant_id=new.id))
    await w.tap_text(first.t("edit.btn_rename").split(" ", 1)[1], "rename asked")
    await w.type("а" * 500, "name too long")
    await w.tap_text(UI.t(UKR, "nav.cancel"), "rename cancelled")
    # chores: none changed, a kind that is no chore, an archived plant, a deleted plant
    await w.open("edit_chores", PlantParams(plant_id=new.id))
    await press(h, ADMIN, ChoreCb(plant_id=new.id, kind="bogus").pack())
    w.check("not a chore")
    await inventory.archive(admin, new.id)
    await w.open("edit_chores", PlantParams(plant_id=new.id))
    await press(h, ADMIN, ChoreCb(plant_id=new.id, kind=TaskKind.rotate.value).pack())
    w.check("archived chore")
    await inventory.restore(admin, new.id)
    await w.open("edit_plant", PlantParams(plant_id=new.id))
    await w.tap_text(first.t("edit.purge_final").split(" ", 1)[1], "purge asked")
    await w.tap_text(first.t("edit.purge_yes").split(" ", 1)[1], "purge confirm")
    await w.tap_text(first.t("edit.purge_final").split(" ", 1)[1], "purged")
    await w.open("edit_chores", PlantParams(plant_id=new.id))
    await press(h, ADMIN, ChoreCb(plant_id=new.id, kind=TaskKind.rotate.value).pack())
    w.check_all("edit")
    w.done()
    assert_drawn(seen, "edit")


async def test_photos_area(uk: Harness, seen: set[str]) -> None:
    from plantnurse.domain.enums import PhotoSource
    from tests.fakes.telegram import _jpeg

    h = uk
    await first.test_edit_chores_photos_and_new_photo_are_in_ukrainian(
        uk
    )  # delete, new photo, added
    w = await first.start(h)
    admin = await h.world.admin()
    plant = PlantId(h.ids["fern"])
    await w.open("photos", PagedPlantParams(plant_id=plant))  # no photo yet
    for source in PhotoSource:
        await h.world.services.photos.add(
            admin, plant, _jpeg(gps=False), source=source, operation_id=f"src-{source.value}"
        )
    for page in range(len(PhotoSource)):
        await w.open("photos", PagedPlantParams(plant_id=plant, page=page))
        w.check_all(f"photo page {page}")
    w.done()
    assert_drawn(seen, "photos")


def test_every_catalog_key_is_claimed_by_an_area_or_listed_as_unreachable() -> None:
    claimed = tuple(prefix for prefixes in CLAIMS.values() for prefix in prefixes)
    keys = list(COPY.keys())
    stray = [k for k in keys if k not in UNREACHABLE and not k.startswith(claimed)]
    assert not stray, stray
    assert set(UNREACHABLE) <= set(keys)
    assert all(any(k.startswith(prefix) for k in keys) for prefix in claimed)  # no claim is empty


async def test_markers_written_before_the_lines_were_composed_on_draw_still_render(
    uk: Harness,
) -> None:
    from plantnurse.bot.plants import readings
    from plantnurse.bot.plants.common import FlowStore
    from plantnurse.bot.plants.constants import MARKERS

    h = uk
    plant = PlantId(h.ids["monstera"])
    storage = FlowStore(h.app.container)._storage()
    key = storage.key(ADMIN, "default")
    at = h.clock.now().isoformat()
    old_care = {"at": at, "kind": "care", "text": "watered just now", "target_id": None}
    old_stale: dict[str, Any] = {
        "at": at,
        "reading_id": None,
        "watering_id": None,
        "care_id": None,
        "stale": {"kind": "already", "text": "Anna watered it an hour ago.", "care_kind": "water"},
    }
    w = await first.start(h)
    await storage.set_data(
        key, {MARKERS: {"cl": {str(int(plant)): old_care}, "rd": {str(int(plant)): old_stale}}}
    )
    await w.open("log_care", PlantParams(plant_id=plant))
    assert "watered just now" in h.screen(ADMIN).text
    assert first.t("log.logged", text="watered just now") in h.screen(ADMIN).text
    await w.open("check_soil", CheckSoilParams(plant_id=plant))
    assert "Anna watered it an hour ago." in h.screen(ADMIN).text
    assert first.t("read.btn_watered_too") in [b.text for row in h.screen(ADMIN).rows for b in row]
    assert readings.stale_text(UKR, old_stale["stale"]) == "Anna watered it an hour ago."
