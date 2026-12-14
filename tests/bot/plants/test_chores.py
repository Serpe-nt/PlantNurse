"""Chores changed: the plant card line and Edit, Chores (care-rules.md 7.11)."""

from __future__ import annotations

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.enums import ChoreCadence, TaskKind
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, press


async def change(h: Harness, key: str, kind: TaskKind, cadence: ChoreCadence) -> PlantId:
    plant = PlantId(h.ids[key])
    await h.world.engine.set_chore_cadence(await h.world.admin(), plant, kind, cadence)
    return plant


async def open_screen(h: Harness, code: str, plant: PlantId) -> None:
    container = h.app.container  # the card's first-open question is not under test
    async with container.db.transaction() as session:
        await container.state_for("bot").set_if_absent(session, f"card_opened:{int(plant)}", {})
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen(code, PlantParams(plant_id=plant)))


async def test_the_card_has_one_line_for_the_changed_chores(plants_harness: Harness) -> None:
    h = plants_harness
    await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    plant = await change(h, "monstera", TaskKind.clean_leaves, ChoreCadence.half)
    await open_screen(h, "cc", plant)
    text = h.screen(ADMIN).text
    assert "Chores changed: rotate stopped, clean leaves half as often" in text
    assert text.count("Chores changed") == 1


async def test_the_card_has_no_line_when_nothing_changed(plants_harness: Harness) -> None:
    h = plants_harness
    await open_screen(h, "cc", PlantId(h.ids["monstera"]))
    assert "Chores changed" not in h.screen(ADMIN).text


async def test_edit_shows_chores_only_for_a_plant_with_a_changed_chore(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await open_screen(h, "pe", PlantId(h.ids["aloe"]))
    assert not any("Chores" in b.text for b in h.buttons(ADMIN))
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.half)
    await open_screen(h, "pe", plant)
    assert any("Chores" in b.text for b in h.buttons(ADMIN))


async def test_back_to_normal_sets_the_chore_back_and_back_returns_to_edit(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await change(h, "monstera", TaskKind.mist, ChoreCadence.half)
    await open_screen(h, "pe", plant)
    await h.tap_and_pump(ADMIN, "Chores")
    text = h.screen(ADMIN).text
    assert "Rotate: stopped" in text and "Mist: half as often" in text
    await h.tap_and_pump(ADMIN, "Rotate: back to normal")
    assert await h.world.engine.chore_cadences(plant) == {TaskKind.mist: ChoreCadence.half}
    assert "Rotate" not in h.screen(ADMIN).text.split("Chores", 1)[1]
    await h.tap_and_pump(ADMIN, "Mist: back to normal")
    assert "No chore has been changed" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Back")
    assert any("Rename" in b.text for b in h.buttons(ADMIN))  # the Edit menu
    assert not any("Chores" in b.text for b in h.buttons(ADMIN))


async def test_a_refused_back_to_normal_shows_a_plain_line(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await change(h, "monstera", TaskKind.rotate, ChoreCadence.stopped)
    await open_screen(h, "pe", plant)
    await h.tap_and_pump(ADMIN, "Chores")

    async def gone(*_a: object, **_k: object) -> None:
        raise NotFound("plant", int(plant))

    h.world.engine.set_chore_cadence = gone  # type: ignore[method-assign]
    await h.tap_and_pump(ADMIN, "Rotate: back to normal")
    assert "That plant is no longer here." in h.screen(ADMIN).text
