"""Readings, the soil walk, Watered and Undo (brief steps 3 and 4)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.bot.plants.callbacks import ReadOccCb
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.bot_framework import CheckSoilParams, SoilWalkParams
from plantnurse.domain.enums import CareKind, ReadingMeaning, Role, TaskKind, TaskState
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.services import CareInput
from tests.bot.plants.conftest import ADMIN, Harness, go, press


async def open_check(h: Harness, key: str, user: int = ADMIN) -> None:
    h.session.text(user, "/start")
    await h.pump()
    await press(h, user, pack_screen("pk", CheckSoilParams(plant_id=PlantId(h.ids[key]))))


async def open_walk(h: Harness, room: str = "living_room") -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pw", SoilWalkParams(room_id=RoomId(h.ids[room]))))


async def test_check_screen_uses_the_advisor_wording_for_each_medium_and_class(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    for key in ("fern", "monstera", "aloe", "orchid", "pothos_reservoir"):
        await open_check(h, key)
        wording = await h.world.advisor.check_wording(PlantId(h.ids[key]))
        assert wording is not None
        text = h.screen(ADMIN).text
        assert wording.question in text and wording.method_hint in text
        labels = [b.text for b in h.buttons(ADMIN)]
        assert labels[:3] == [a.label for a in wording.answers]


async def test_a_water_culture_plant_offers_no_reading(plants_harness: Harness) -> None:
    h = plants_harness
    await open_check(h, "tradescantia_water")
    assert "Not checked" in h.screen(ADMIN).text
    assert not [b for b in h.buttons(ADMIN) if (b.callback_data or "").startswith("prd")]


async def test_a_reading_records_only_a_reading_with_undo_and_advice(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Moist")
    care = h.world.services.care
    readings = await care.readings(plant)
    assert len(readings) == 1 and readings[0].meaning is ReadingMeaning.not_ready
    assert await care.entries(plant) == ()  # no care entry
    text = h.screen(ADMIN).text
    assert "Recorded: Moist" in text and "<b>Now:</b>" in text
    assert "↩ Undo reading" in [b.text for b in h.buttons(ADMIN)]
    await h.tap_and_pump(ADMIN, "Undo reading")
    assert await care.readings(plant) == ()
    assert "Recorded" not in h.screen(ADMIN).text


async def test_a_dry_reading_offers_a_separate_watered_action(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Dry")
    care = h.world.services.care
    assert await care.entries(plant) == ()  # the reading alone waters nothing
    assert "Watered" in next(b.text for b in h.buttons(ADMIN))
    await h.tap_and_pump(ADMIN, "Watered")
    entries = await care.entries(plant)
    assert [e.kind for e in entries] == [CareKind.water]


async def test_a_stale_watered_shows_what_changed_and_still_offers_i_watered_it_too(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Dry")
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    from plantnurse.domain.services import CareInput

    await h.world.services.care.log_care(
        anna, plant, CareInput(kind=CareKind.water, happened_at=h.clock.now())
    )
    await h.tap_and_pump(ADMIN, "Watered")
    text = h.screen(ADMIN).text
    assert "Anna" in text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert any("I watered it too" in label or "already watered" in label for label in labels)


async def test_soil_walk_gives_each_plant_its_own_reading_and_undo(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await open_walk(h)
    assert "Soil walk" in h.screen(ADMIN).text
    care = h.world.services.care
    for label in ("1 · Dry", "3 · Wet", "4 · Fine"):
        await h.tap_and_pump(ADMIN, label)
    for key in ("calathea", "orchid", "pothos_reservoir"):
        assert len(await care.readings(PlantId(h.ids[key]))) == 1
    assert len(await care.readings(PlantId(h.ids["monstera"]))) == 0
    assert await care.entries(PlantId(h.ids["calathea"])) == ()  # no bulk, no care entry
    undo = [b.text for b in h.buttons(ADMIN) if "Undo" in b.text]
    assert undo == ["1 · ↩ Undo reading", "3 · ↩ Undo reading", "4 · ↩ Undo reading"]
    await h.tap_and_pump(ADMIN, "3 · ↩ Undo reading")
    assert len(await care.readings(PlantId(h.ids["orchid"]))) == 0
    assert len(await care.readings(PlantId(h.ids["calathea"]))) == 1


async def test_soil_walk_pages_by_rendered_length(plants_harness: Harness) -> None:
    h = await _many_plants(plants_harness)
    await open_walk(h, "test_room")
    assert any("Next" in b.text for b in h.buttons(ADMIN))
    assert len(h.screen(ADMIN).text) <= 4096


async def _many_plants(h: Harness) -> Harness:
    from plantnurse.domain.enums import Compass8, ObstructionPreset, WindowSizePreset
    from plantnurse.domain.services import NewPlant

    admin = await h.world.admin()
    inventory = h.world.services.inventory
    room = await inventory.quick_room(
        admin,
        "Test room",
        Compass8.s,
        window=WindowSizePreset.medium,
        obstruction=ObstructionPreset.open_sky,
    )
    h.ids = {**h.ids, "test_room": int(room.id)}
    for i in range(12):
        await inventory.create_plant(
            admin, NewPlant(room_id=room.id, nickname=f"Long named plant number {i}")
        )
    return h


async def test_a_reading_taken_again_after_an_undo_is_a_new_reading(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Moist")
    await h.tap_and_pump(ADMIN, "Undo reading")
    assert await h.world.services.care.readings(plant) == ()
    await h.tap_and_pump(ADMIN, "Moist")
    assert len(await h.world.services.care.readings(plant)) == 1


async def test_watered_again_after_an_undo_is_a_new_entry(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Dry")
    await h.tap_and_pump(ADMIN, "Watered")
    await h.tap_and_pump(ADMIN, "Undo watering")
    assert await h.world.services.care.entries(plant) == ()
    await h.tap_and_pump(ADMIN, "Another reading")  # the card keeps the Dry reading after the undo
    await h.tap_and_pump(ADMIN, "Dry")
    await h.tap_and_pump(ADMIN, "Watered")
    assert len(await h.world.services.care.entries(plant)) == 1


async def test_a_reading_answered_from_a_task_resolves_it_with_the_seen_revision(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    occ = await h.make_due("monstera", TaskKind.check)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h,
        ADMIN,
        pack_screen("pk", CheckSoilParams(plant_id=plant, occurrence_id=occ.id)),
    )
    button = h.button(ADMIN, "Moist")
    assert button.callback_data is not None
    seen = ReadOccCb.unpack(button.callback_data)
    assert seen.occurrence_id == occ.id
    assert seen.rev == (await h.world.services.inventory.plant(plant)).care_state_revision
    tasks = h.world.services.tasks
    complete = tasks.complete
    passed: list[int] = []

    async def spy(
        actor: Actor, occurrence_id: OccurrenceId, seen: int, *args: Any, **kw: Any
    ) -> Any:
        passed.append(seen)
        return await complete(actor, occurrence_id, seen, *args, **kw)

    tasks.complete = spy  # type: ignore[method-assign,assignment]
    update = h.tap(ADMIN, "Moist")
    await go(h)
    assert passed == [seen.rev]  # the revision the screen showed is the seen_care_revision
    assert (await tasks.get(occ.id)).state is TaskState.done
    assert len(await h.world.services.care.readings(plant)) == 1
    h.issued.remove(update)  # the same query is delivered twice on purpose
    h.session.repeat(update)
    await go(h)
    assert len(await h.world.services.care.readings(plant)) == 1


async def test_a_task_reading_is_accepted_although_care_changed_meanwhile(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    occ = await h.make_due("monstera", TaskKind.check)
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant, occurrence_id=occ.id)))
    old = h.button(ADMIN, "Moist").callback_data
    assert old is not None
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    await h.world.services.care.log_care(anna, plant, CareInput(kind=CareKind.mist))
    await press(h, ADMIN, old)  # a reading is a person's observation: never refused
    assert len(await h.world.services.care.readings(plant)) == 1


async def test_a_superseded_must_do_watering_is_advice_changed_and_i_already_watered_it_records_once(
    plants_harness: Harness,
) -> None:
    from plantnurse.domain.actor import SYSTEM

    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await h.make_due("monstera")
    await open_check(h, "monstera")
    await h.tap_and_pump(ADMIN, "Dry")
    opened = [
        o for o in await h.world.services.tasks.open_for_plant(plant) if o.kind is TaskKind.water
    ]
    await h.world.services.tasks.supersede(SYSTEM, opened[-1].id)
    await h.tap_and_pump(ADMIN, "Watered")
    assert "The advice has changed" in h.screen(ADMIN).text
    assert "closed (superseded)" not in h.screen(ADMIN).text
    data = h.button(ADMIN, "I already watered it").callback_data
    assert data is not None
    mid = h.screen(ADMIN).message_id
    for _ in range(2):
        h.session.callback(ADMIN, mid, data)
        h.clock.advance(timedelta(seconds=2))
        await h.pump()
    entries = [e for e in await h.world.services.care.entries(plant) if e.voided_at is None]
    assert [e.kind for e in entries] == [CareKind.water]
    assert (await h.world.services.tasks.get(opened[-1].id)).state is TaskState.superseded
