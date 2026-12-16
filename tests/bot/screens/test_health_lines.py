"""Plant card and Today: the amount note and the shared-cause lines (H3, owner decision 2026-12-13)."""

from __future__ import annotations

from datetime import date

from plantnurse.domain.care_advisor import RoomPattern
from plantnurse.domain.enums import Language
from plantnurse.domain.ids import PlantId
from tests.bot.conftest import ADMIN, Harness

TEXT = "Several plants here show problems at once. Look for a shared cause."


async def pattern_for(h: Harness, *keys: str, text: str = TEXT) -> RoomPattern:
    plants = [await h.world.services.inventory.plant(PlantId(h.ids[k])) for k in keys]
    assert plants[0].placement is not None
    pattern = RoomPattern(
        room_id=plants[0].placement.room_id,
        plant_ids=tuple(sorted(p.id for p in plants)),
        since=date(2026, 12, 1),
        cause="unknown",
        text=text,
    )
    h.world.advisor.arranged_patterns.append(pattern)
    return pattern


async def card(h: Harness, name: str) -> str:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, name)
    return h.screen(ADMIN).text


async def test_the_card_shows_the_amount_note_when_there_is_one(harness: Harness) -> None:
    h = harness
    real = h.world.advisor.technique_for

    async def tuned(plant_id: PlantId, *, lang: Language = Language.en) -> object:
        return (await real(plant_id)).model_copy(
            update={"amount_note": "Amount tuned up 15%: it dried out early before."}
        )

    h.world.advisor.technique_for = tuned  # type: ignore[method-assign,assignment]
    assert "Amount tuned up 15%: it dried out early before." in await card(h, "Fern")


async def test_the_card_has_no_amount_line_without_a_note(harness: Harness) -> None:
    assert "Amount tuned" not in await card(harness, "Fern")


async def test_a_plant_in_a_room_pattern_shows_one_house_line(harness: Harness) -> None:
    h = harness
    await pattern_for(h, "fern", "aloe")
    text = await card(h, "Fern")
    assert text.count("🏠 " + TEXT) == 1


async def test_a_plant_outside_the_pattern_shows_no_house_line(harness: Harness) -> None:
    h = harness
    await pattern_for(h, "fern", "aloe")
    assert "🏠 Several" not in await card(h, "Basil")


async def test_today_lists_each_pattern_with_the_nicknames_in_plant_id_order(
    harness: Harness,
) -> None:
    h = harness
    await pattern_for(h, "fern", "aloe")
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Today")
    text = h.screen(ADMIN).text
    names = [
        (await h.world.services.inventory.plant(PlantId(h.ids[k]))).nickname
        for k in sorted(("fern", "aloe"), key=lambda k: h.ids[k])
    ]
    assert f"🏠 Bedroom ({', '.join(names)}): {TEXT}" in text
    assert text.count("🏠") == 1
    assert not [m for m in h.session.messages(ADMIN) if m.from_bot and "🏠 Bedroom" in m.text][1:]


async def test_today_has_no_house_line_without_a_pattern(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Today")
    assert "🏠" not in h.screen(ADMIN).text
