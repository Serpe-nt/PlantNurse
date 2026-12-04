"""History: the care list with readings, and Void for the admin."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.bot.insights.callbacks import VoidCb, VoidKind
from plantnurse.bot.insights.history import VoidParams
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import PagedPlantParams
from plantnurse.domain.enums import CareKind, CheckKind, ReadingLevel, Role
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.insights.conftest import (
    ADMIN,
    HELPER,
    Harness,
    labels,
    open_screen,
    press,
    prime_render,
)

FERN = 6


async def arrange(h: Harness) -> tuple[int, int]:
    """One watering by Anna and one soil reading by Sam on the fern; returns their IDs."""
    care = h.world.services.care
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    watered = await care.log_care(anna, PlantId(FERN), CareInput(kind=CareKind.water))
    h.clock.advance(timedelta(minutes=5))
    reading = await care.record_reading(
        anna, PlantId(FERN), ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
    )
    await prime_render(h, FERN)
    return int(watered.entry.id), int(reading.reading.id)


def count_voids(h: Harness) -> list[Any]:
    calls: list[Any] = []
    original = h.world.services.care.void

    async def void(actor: Any, target: Any) -> Any:
        calls.append(target)
        return await original(actor, target)

    h.world.services.care.void = void  # type: ignore[method-assign]
    return calls


async def open_history(h: Harness, user: int) -> str:
    await open_screen(h, user, "iy", PagedPlantParams(plant_id=PlantId(FERN)))
    return h.screen(user).text


async def test_history_lists_care_and_readings_with_who_and_when(ih: Harness) -> None:
    await arrange(ih)
    text = await open_history(ih, ADMIN)
    assert "Watered" in text and "Soil check" in text
    assert "by Anna" in text and "07:55" not in text


async def test_the_admin_voids_a_reading_once_and_it_stays_listed_as_voided(ih: Harness) -> None:
    _, reading_id = await arrange(ih)
    voids = count_voids(ih)
    await open_history(ih, ADMIN)
    await ih.tap_and_pump(ADMIN, "Void: Soil check")
    assert "Void this entry?" in ih.screen(ADMIN).text and voids == []  # a confirmation first
    await ih.tap_and_pump(ADMIN, "Void entry")
    assert len(voids) == 1 and voids[0].kind == "reading" and voids[0].id == reading_id
    text = ih.screen(ADMIN).text
    assert "voided" in text and "Soil check" in text  # still listed, marked
    assert not any("Void: Soil check" in x for x in labels(ih, ADMIN))
    assert any("Void: Watered" in x for x in labels(ih, ADMIN))


async def test_the_admin_can_void_a_care_entry_of_any_age(ih: Harness) -> None:
    entry_id, _ = await arrange(ih)
    ih.clock.advance(timedelta(days=200))
    voids = count_voids(ih)
    await open_history(ih, ADMIN)
    await ih.tap_and_pump(ADMIN, "Void: Watered")
    await ih.tap_and_pump(ADMIN, "Void entry")
    assert [v.id for v in voids] == [entry_id]


async def test_a_helper_sees_no_void_and_a_crafted_callback_is_refused(ih: Harness) -> None:
    entry_id, reading_id = await arrange(ih)
    voids = count_voids(ih)
    await open_history(ih, HELPER)
    assert not any("Void" in x for x in labels(ih, HELPER))
    await press(
        ih,
        HELPER,
        VoidCb(kind=VoidKind.care, entry_id=entry_id, plant_id=FERN, ok=True).pack(),
    )
    assert voids == []
    assert "Only the household admin" in ih.screen(HELPER).text
    await press(
        ih,
        HELPER,
        pack_screen(
            "iv", VoidParams(kind=VoidKind.reading, entry_id=reading_id, plant_id=PlantId(FERN))
        ),
    )
    assert voids == [] and "Only the household admin" in ih.screen(HELPER).text
