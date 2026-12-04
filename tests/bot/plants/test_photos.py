"""New photo and the photo list: attach, page, delete rules (brief steps 7 and 8)."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.bot.plants.callbacks import PhPageCb
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.bot_framework import PagedPlantParams, PlantParams
from plantnurse.domain.enums import PhotoSource, Role
from plantnurse.domain.ids import MemberId, PlantId
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, go, press
from tests.fakes.telegram import _jpeg


async def add_photo(h: Harness, actor: Actor, plant: PlantId, tag: str) -> int:
    att = await h.world.services.photos.add(
        actor,
        plant,
        _jpeg(gps=False),
        source=PhotoSource.timeline,
        operation_id=f"test-{tag}",
    )
    return int(att.id)


def helper_actor(h: Harness) -> Actor:
    return member_actor(MemberId(h.ids["anna"]), Role.helper)


async def open_photos(h: Harness, user: int, plant: PlantId) -> None:
    h.session.text(user, "/start")
    await h.pump()
    await press(h, user, pack_screen("pp", PagedPlantParams(plant_id=plant)))


async def test_a_photo_sent_on_the_new_photo_screen_joins_the_timeline(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pn", PlantParams(plant_id=plant)))
    h.session.photo(ADMIN)
    await go(h)
    (att,) = await h.world.services.photos.attachments(plant, limit=10)
    assert att.source is PhotoSource.timeline
    assert "Diagnose with this photo" in next(b.text for b in h.buttons(ADMIN))
    await h.tap_and_pump(ADMIN, "Diagnose with this photo")
    assert "What do you see" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")
    assert "1 attached" in h.screen(ADMIN).text


async def test_a_photo_with_no_screen_open_starts_add_plant(plants_harness: Harness) -> None:
    h = plants_harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    assert "Add a plant" in h.screen(ADMIN).text


async def test_the_photo_list_shows_one_photo_a_page_with_who_and_when(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    admin = await h.world.admin()
    await add_photo(h, admin, plant, "a")
    h.clock.advance(timedelta(hours=1))
    await add_photo(h, helper_actor(h), plant, "b")
    await open_photos(h, ADMIN, plant)
    shown = h.screen(ADMIN)
    assert shown.photo and "photo 1 of 2" in shown.text and "Anna" in shown.text
    await h.tap_and_pump(ADMIN, "Next")
    assert "photo 2 of 2" in h.screen(ADMIN).text and "Alex" in h.screen(ADMIN).text


async def test_the_confirmation_says_analyses_are_discarded_and_delete_removes(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await add_photo(h, await h.world.admin(), plant, "a")
    await open_photos(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Delete photo")
    assert "analyses" in h.screen(ADMIN).text.lower()
    assert "discarded" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Keep it")
    assert await h.world.services.photos.attachments(plant, limit=10)
    await h.tap_and_pump(ADMIN, "Delete photo")
    await h.tap_and_pump(ADMIN, "Yes, delete photo")
    assert await h.world.services.photos.attachments(plant, limit=10) == ()


async def test_a_helper_deletes_only_her_own_photo_and_only_within_a_day(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await add_photo(h, await h.world.admin(), plant, "admins")
    h.clock.advance(timedelta(minutes=5))
    await add_photo(h, helper_actor(h), plant, "hers")
    await open_photos(h, HELPER, plant)
    assert "photo 1 of 2" in h.screen(HELPER).text  # hers, the newest
    assert any("Delete photo" in b.text for b in h.buttons(HELPER))
    await h.tap_and_pump(HELPER, "Next")  # the admin's photo
    assert not any("Delete photo" in b.text for b in h.buttons(HELPER))
    h.clock.advance(timedelta(hours=25))
    await press(h, HELPER, pack_screen("pp", PagedPlantParams(plant_id=plant)))
    assert not any("Delete photo" in b.text for b in h.buttons(HELPER))


async def test_an_admin_can_delete_any_photo(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await add_photo(h, helper_actor(h), plant, "hers")
    h.clock.advance(timedelta(days=3))
    await open_photos(h, ADMIN, plant)
    assert any("Delete photo" in b.text for b in h.buttons(ADMIN))


async def test_leaving_a_photo_drops_its_delete_confirmation(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    admin = await h.world.admin()
    await add_photo(h, admin, plant, "a")
    h.clock.advance(timedelta(hours=1))
    await add_photo(h, admin, plant, "b")
    await open_photos(h, ADMIN, plant)
    await h.tap_and_pump(ADMIN, "Delete photo")
    assert "Delete this photo" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Back")  # leave the photo without answering
    await press(h, ADMIN, PhPageCb(plant_id=plant, page=0).pack())  # the card's Photos button
    assert "Delete this photo" not in h.screen(ADMIN).text
    assert "photo 1 of 2" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Next")
    assert "photo 2 of 2" in h.screen(ADMIN).text
    assert len(await h.world.services.photos.attachments(plant, limit=5)) == 2
