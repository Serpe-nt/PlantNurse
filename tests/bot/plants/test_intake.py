"""Lean intake: Add plant by photo, album, typed name or "same as the last plant" (brief step 1)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from aiogram.methods import SendChatAction

from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S, WORKING_LINE
from plantnurse.domain.ai import IdentifyOutput
from plantnurse.domain.enums import GrowingMedium, PhotoSource, PotSize
from plantnurse.domain.services import PlantFactsUpdate
from tests.bot.plants.conftest import ADMIN, Harness, go, say
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output


def script_identify(h: Harness, out: IdentifyOutput | None = None) -> None:
    h.ai.arrange.script(
        "identify", ok(out or identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
    )


async def start(h: Harness, user: int = ADMIN) -> None:
    h.session.text(user, "/start")
    await h.pump()
    await h.tap_and_pump(user, "Add plant")


async def all_plants(h: Harness) -> list[str]:
    return [p.nickname for p in await h.world.services.inventory.plants()]


async def test_a_photo_a_candidate_and_a_room_make_a_plant_in_three_taps(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    script_identify(h)
    before = len(await all_plants(h))
    h.session.photo(ADMIN)
    await go(h)
    assert "Is it one of these" in h.screen(ADMIN).text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert any("82%" in label for label in labels)
    assert "None of these (type a name)" in labels and "Not sure yet" in labels
    await h.tap_and_pump(ADMIN, "82%")
    assert "Where does" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Living room")
    plants = await h.world.services.inventory.plants()
    assert len(plants) == before + 1
    new = max(plants, key=lambda p: int(p.id))
    assert new.species_name and "Monstera" in new.species_name
    assert "Added" in h.screen(ADMIN).text
    atts = await h.world.services.photos.attachments(new.id, limit=10)
    assert len(atts) == 1 and atts[0].source is PhotoSource.identification


async def test_not_sure_yet_makes_a_plant_without_a_species(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    before = len(await all_plants(h))
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "Not sure yet")
    await h.tap_and_pump(ADMIN, "Bedroom")
    plants = await h.world.services.inventory.plants()
    assert len(plants) == before + 1
    assert max(plants, key=lambda p: int(p.id)).species_key is None


async def test_none_of_these_asks_for_a_typed_name(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "None of these")
    assert "Type the plant" in h.screen(ADMIN).text
    await say(h, ADMIN, "Monstera deliciosa")
    assert "Where does" in h.screen(ADMIN).text


async def test_when_identification_is_unavailable_the_name_can_be_typed(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    assert "cannot identify" in h.screen(ADMIN).text
    assert "Type the name instead" in next(b.text for b in h.buttons(ADMIN))
    await h.tap_and_pump(ADMIN, "Type the name instead")
    await say(h, ADMIN, "Fiddle leaf fig")
    await h.tap_and_pump(ADMIN, "Living room")
    assert "Added" in h.screen(ADMIN).text and "Fiddle leaf fig" in await all_plants(h)


async def test_add_without_a_photo_works_with_identification_unavailable(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.unavailable()
    await start(h)
    await h.tap_and_pump(ADMIN, "Add without a photo")
    await say(h, ADMIN, "Peace lily")
    await h.tap_and_pump(ADMIN, "Bedroom")
    assert "Added" in h.screen(ADMIN).text


async def test_same_as_the_last_plant_copies_room_pot_and_medium(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "82%")
    await h.tap_and_pump(ADMIN, "Bedroom")
    first = max(await h.world.services.inventory.plants(), key=lambda p: int(p.id))
    await h.tap_and_pump(ADMIN, "Finish later")
    await h.tap_and_pump(ADMIN, "Add several")
    await h.world.services.inventory.update_facts(
        await h.world.admin(),
        first.id,
        PlantFactsUpdate(medium=GrowingMedium.bark, pot_size=PotSize.large),
    )
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "82%")
    assert "Same as the last plant" in next(b.text for b in h.buttons(ADMIN))
    await h.tap_and_pump(ADMIN, "Same as the last plant")
    plants = await h.world.services.inventory.plants()
    second = max(plants, key=lambda p: int(p.id))
    first = await h.world.services.inventory.plant(first.id)  # as it was updated
    assert second.id != first.id
    assert second.placement is not None and first.placement is not None
    assert second.placement.room_id == first.placement.room_id
    assert second.medium == first.medium and second.pot_size == first.pot_size


async def test_a_six_photo_album_is_one_plant_with_three_identified_photos_and_six_kept(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    script_identify(h)
    updates = h.session.album(ADMIN, 6)
    h.session.enqueue(updates[2])  # one update delivered twice
    await go(h)
    assert "Pick up to 3" in h.screen(ADMIN).text
    for i in (1, 2, 3):
        await h.tap_and_pump(ADMIN, f"📷 {i}")
    await h.tap_and_pump(ADMIN, "Identify with 3")
    assert h.ai.arrange.api_calls("identify") == 1
    await h.tap_and_pump(ADMIN, "82%")
    before = len(await all_plants(h))
    await h.tap_and_pump(ADMIN, "Living room")
    plants = await h.world.services.inventory.plants()
    assert len(plants) == before + 1
    new = max(plants, key=lambda p: int(p.id))
    assert len(await h.world.services.photos.attachments(new.id, limit=20)) == 6


async def test_cancel_leaves_no_flow_state_and_one_live_screen(plants_harness: Harness) -> None:
    h = plants_harness
    script_identify(h)
    h.session.photo(ADMIN)
    await go(h)
    await h.tap_and_pump(ADMIN, "Cancel")
    assert await plants_flow_state(h) is None
    live = [msg for msg in h.session.messages(ADMIN) if msg.from_bot and msg.rows]
    assert len(live) == 1


async def plants_flow_state(h: Harness) -> str | None:
    from plantnurse.bot.plants.common import FlowStore

    return await FlowStore(h.app.container).state(ADMIN)


async def test_a_slow_identification_shows_a_working_line_and_repeats_the_chat_action(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    gate = asyncio.Event()
    real = h.ai.intelligence.identify

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        return await real(*args, **kwargs)

    h.ai.intelligence.identify = slow  # type: ignore[method-assign]
    script_identify(h)
    h.session.photo(ADMIN)
    for _ in range(40):  # let the bot reach the held call
        await asyncio.sleep(0.02)
    h.clock.advance(timedelta(seconds=2))  # past the per-chat edit spacing
    await asyncio.sleep(0.1)
    assert WORKING_LINE in h.screen(ADMIN).text
    first = len(h.calls_of(SendChatAction))
    assert first >= 1
    for _ in range(2):
        h.clock.advance(timedelta(seconds=WORKING_ACTION_INTERVAL_S))
        await asyncio.sleep(0.05)
    assert len(h.calls_of(SendChatAction)) > first
    gate.set()
    await go(h)
    assert "Is it one of these" in h.screen(ADMIN).text
    assert WORKING_LINE not in h.screen(ADMIN).text
