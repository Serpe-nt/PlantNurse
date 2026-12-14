"""K2: a room-pattern line that names no active plant is not shown (never "()")."""

from __future__ import annotations

from plantnurse.domain.ids import PlantId
from tests.bot.conftest import ADMIN, Harness
from tests.bot.screens.test_health_lines import TEXT, pattern_for


async def test_today_skips_a_pattern_whose_plants_are_all_archived(harness: Harness) -> None:
    h = harness
    await pattern_for(h, "fern", "aloe")
    admin = await h.world.admin()
    for key in ("fern", "aloe"):
        await h.world.services.inventory.archive(admin, PlantId(h.ids[key]))
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Today")
    text = h.screen(ADMIN).text
    assert "()" not in text and TEXT not in text and "🏠" not in text
