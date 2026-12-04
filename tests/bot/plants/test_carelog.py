"""Care logging: every kind, a when, symptom gone and Undo (brief step 6)."""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.enums import CareKind, CheckResult, SymptomKind
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, assert_clean, go, press

ZONE = ZoneInfo("Europe/Berlin")
KINDS = [
    ("Water", CareKind.water),
    ("Feed", CareKind.feed),
    ("Mist", CareKind.mist),
    ("Rotate", CareKind.rotate),
    ("Clean leaves", CareKind.clean_leaves),
    ("Repot", CareKind.repot),
]


async def open_log(h: Harness, key: str = "monstera") -> PlantId:
    plant = PlantId(h.ids[key])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    return plant


@pytest.mark.parametrize(("label", "kind"), KINDS)
async def test_each_kind_of_care_is_recorded_once_with_undo(
    plants_harness: Harness, label: str, kind: CareKind
) -> None:
    h = plants_harness
    plant = await open_log(h)
    await h.tap_and_pump(ADMIN, label)
    assert "when did it happen" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Now")
    entries = await h.world.services.care.entries(plant)
    assert [e.kind for e in entries] == [kind]
    assert "Logged" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "↩ Undo")
    assert await h.world.services.care.entries(plant) == ()


async def test_a_pest_check_records_only_what_was_found(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h)
    await h.tap_and_pump(ADMIN, "Pest check")
    await h.tap_and_pump(ADMIN, "Found something")
    await h.tap_and_pump(ADMIN, "Now")
    (entry,) = await h.world.services.care.entries(plant)
    assert entry.kind is CareKind.pest_check and entry.check_result is CheckResult.found_something
    assert any("Triage" in b.text for b in h.buttons(ADMIN))


async def test_new_growth_is_recorded(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h)
    await h.tap_and_pump(ADMIN, "New growth")
    await h.tap_and_pump(ADMIN, "Now")
    assert "new growth" in h.screen(ADMIN).text
    assert len(await h.world.services.health.growth(plant)) == 1


async def test_when_options_set_the_time(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h)
    now = h.clock.now()
    await h.tap_and_pump(ADMIN, "Mist")
    await h.tap_and_pump(ADMIN, "Yesterday")
    await h.tap_and_pump(ADMIN, "Log something else")
    await h.tap_and_pump(ADMIN, "Rotate")
    await h.tap_and_pump(ADMIN, "Earlier today")
    mist, rotate = sorted(await h.world.services.care.entries(plant), key=lambda e: e.kind.value)
    assert mist.kind is CareKind.mist and rotate.kind is CareKind.rotate
    assert now - mist.happened_at >= timedelta(hours=12)
    assert timedelta(0) < now - rotate.happened_at < timedelta(hours=12)


async def test_feeding_a_critical_plant_is_recorded_not_refused(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h, "calathea")  # the canonical critical plant
    await h.tap_and_pump(ADMIN, "Feed")
    await h.tap_and_pump(ADMIN, "Now")
    assert [e.kind for e in await h.world.services.care.entries(plant)] == [CareKind.feed]
    assert "Logged" in h.screen(ADMIN).text


async def test_symptom_gone_closes_each_open_symptom(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    admin = await h.world.admin()
    await h.world.services.health.record_symptom(admin, plant, SymptomKind.yellowing)
    await open_log(h)
    await h.tap_and_pump(ADMIN, "Yellowing is gone")
    await h.tap_and_pump(ADMIN, "Now")
    assert await h.world.services.health.open_symptoms(plant) == ()


async def test_a_cancelled_log_leaves_nothing_behind(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h)
    await h.tap_and_pump(ADMIN, "Water")
    await h.tap_and_pump(ADMIN, "Cancel")
    assert await h.world.services.care.entries(plant) == ()
    assert "Log care" in h.screen(ADMIN).text
    await assert_clean(h)


@pytest.mark.parametrize("label", ["New growth", "Mist"])
async def test_the_same_care_logged_twice_from_one_screen_is_two_entries(
    plants_harness: Harness, label: str
) -> None:
    h = plants_harness
    plant = await open_log(h)
    for round_ in range(2):
        await h.tap_and_pump(ADMIN, label)
        await h.tap_and_pump(ADMIN, "Now")
        if round_ == 0:
            await h.tap_and_pump(ADMIN, "Log something else")
    health, care = h.world.services.health, h.world.services.care
    count = (
        len(await health.growth(plant)) if label == "New growth" else len(await care.entries(plant))
    )
    assert count == 2
    await h.tap_and_pump(ADMIN, "↩ Undo")  # the Undo belongs to the second entry
    left = (
        len(await health.growth(plant)) if label == "New growth" else len(await care.entries(plant))
    )
    assert left == 1


async def test_a_replayed_now_update_logs_once(plants_harness: Harness) -> None:
    h = plants_harness
    plant = await open_log(h)
    await h.tap_and_pump(ADMIN, "New growth")
    update = h.tap(ADMIN, "Now")
    await go(h)
    h.issued.remove(update)  # the same query is delivered twice on purpose
    h.session.repeat(update)
    await go(h)
    assert len(await h.world.services.health.growth(plant)) == 1
