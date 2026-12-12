"""A. A household's first week, from an empty database: onboarding, an invite, three plants, quiet days,
a care message in both chats and a helper answering an item."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from plantnurse.bot.flows.join import REFUSAL
from plantnurse.bot.ui.constants import STRANGER_REFUSAL
from plantnurse.domain.ai import GuardCheckOutput
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    Compass8,
    DecisionAction,
    Drainage,
    GrowingMedium,
    ObstructionPreset,
    PotMaterial,
    PotSize,
    WindowSizePreset,
)
from tests.e2e.harness import Harness, Member
from tests.e2e.system.helpers_1 import report_traffic, stranger, table_counts
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output, identify_output

NAV = ("✖ Cancel", "🏠 Home", "📅 Today", "🌱 Add plant")  # the buttons every screen carries


async def tap_first(who: Member, times: int) -> None:
    """Pick the first answer of a wizard screen, times in a row (the screen's own buttons, never navigation)."""
    for _ in range(times):
        screen = who.screen()
        await who.tap(screen, next(b.text for b in who.buttons(screen) if b.text not in NAV))


def invite_code(who: Member) -> str:
    link = next(m for m in reversed(who.received()) if "https://t.me/" in m.text)
    found = re.search(r"start=(inv_[A-Za-z0-9_-]+)", link.text)
    assert found is not None
    return found.group(1)


async def test_the_first_week(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        for name in ("Monstera", "Fern", "Pothos"):
            h.ai.script("identify", ok(identify_output(0.8, 0.1, names=[name, "Fig"])))
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.check_first, review_in_days=1)),
            repeat=True,
        )
        h.ai.script(
            "guard_check",
            ok(GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False)),
            repeat=True,
        )

        # 1. The admin's onboarding: no city, one indoor room, three plants by photo.
        await alex.send_text("/start")
        await alex.tap(alex.screen(), "Let's start")
        await alex.tap(alex.screen(), "Skip for now")  # the city
        await alex.tap(alex.screen(), "Add a room")
        await tap_first(alex, 5)  # Living room, indoor, a direction, a window size, the view
        await h.services.inventory.quick_room(  # a second room: "same as the last" has to pick it
            await h.admin_actor(),
            "Bedroom",
            Compass8.e,
            window=WindowSizePreset.small,
            obstruction=ObstructionPreset.open_sky,
        )
        await alex.tap(alex.screen(), "Add my first plant")
        await alex.send_photo()
        await alex.tap(alex.screen(), "80%")
        await alex.tap(alex.screen(), "Bedroom")
        (first,) = await h.services.inventory.plants()
        # The first plant: every fact question is answered, the pot as a typed size.
        for question, answer in (
            ("How far from the window", "1 to 2 m"),
            ("which side of the window", "Left"),
            ("Where does it stand", "On a shelf"),
        ):
            assert question in alex.screen().text
            await alex.tap(alex.screen(), answer)
        assert "without the pot" in alex.screen().text
        await alex.send_text("45")
        await alex.send_text("30")  # the width across the leaves
        assert "How big is the pot" in alex.screen().text
        await alex.tap(alex.screen(), "Type the size")
        await alex.send_text("18 x 16")
        for answer in ("Yes", "Terracotta", "Potting soil", "About a week ago"):
            await alex.tap(alex.screen(), answer)  # drainage, material, medium, last watering
        await alex.tap(alex.screen(), "No, it has been here")
        assert "✅ Added" in alex.screen().text and "Triage" not in alex.screen().text
        for n in (2, 3):  # "Add several" keeps the room, the pot and the medium of the last plant
            await alex.tap(alex.screen(), "Add several")
            await alex.send_photo(
                caption=f"plant number {n}"
            )  # another caption: another identification
            await alex.tap(alex.screen(), "80%")
            await alex.tap(alex.screen(), "Same as the last plant")
            await alex.tap(alex.screen(), "Finish later")  # these walks do not care about facts
        await alex.tap(alex.screen(), "Done")
        plants = await h.services.inventory.plants()
        assert sorted(p.nickname for p in plants) == ["Fern", "Monstera", "Pothos"]
        placed = [await h.services.inventory.placement_at(p.id, h.clock.now()) for p in plants]
        assert all(pl is not None for pl in placed)
        bedroom = next(r for r in await h.services.inventory.rooms() if r.name == "Bedroom")
        assert {pl.room_id for pl in placed if pl} == {
            bedroom.id
        }  # the room of the first plant, not the first listed
        shape = {
            (p.medium, p.pot_size, p.pot_diameter_cm, p.pot_height_cm, p.pot_material, p.drainage)
            for p in plants
        }  # exactly what plant 1 was given: the typed 18 x 16 and the nearest size word
        assert shape == {
            (GrowingMedium.soil, PotSize.medium, 18.0, 16.0, PotMaterial.terracotta, Drainage.yes)
        }
        one = await h.services.inventory.plant(first.id)
        assert one.placement is not None
        assert (one.plant_height_cm, one.placement.canopy_width_m) == (45.0, 0.3)
        # 18 cm wide, 16 cm deep, soil, drainage: 15 to 25 % of pi * 18^2 * 16 / 4 = 4,072 ml, to 50 ml
        technique = await h.container.get(CareAdvisor).technique_for(first.id)
        assert (technique.amount_min_ml, technique.amount_max_ml) == (600, 1000)

        # 2. Anna joins through a one-time link; a second use, a revoked link and a stranger get a refusal.
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Settings")
        await alex.tap(alex.screen(), "Members")
        await alex.tap(alex.screen(), "Invite someone")
        code = invite_code(alex)
        await anna.send_text(f"/start {code}")
        helper = await h.services.users.member_by_telegram_id(anna.telegram_id)
        assert helper is not None and helper.role.value == "helper"
        assert any("joined as a helper" in m.text for m in alex.received())
        eve = stranger(h)
        before = await table_counts(h)
        await eve.send_text(f"/start {code}")  # already used
        assert [m.text for m in eve.received()] == [REFUSAL]
        assert await table_counts(h) == before, "a refused link stores nothing"
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Settings")
        await alex.tap(alex.screen(), "Members")
        await alex.tap(alex.screen(), "Invite someone")
        revoked = invite_code(alex)
        assert revoked != code
        await alex.tap(alex.screen(), "Revoke")
        before = await table_counts(h)
        await eve.send_text(f"/start {revoked}")
        assert [m.text for m in eve.received()] == [REFUSAL, REFUSAL]
        await eve.send_text("hello")
        assert [m.text for m in eve.received()][-1] == STRANGER_REFUSAL
        after = await table_counts(h)
        assert after == before, "a refused link and a stranger's message store nothing"

        # 3. Quiet days send nothing; the first day something reaches the end of its window, both get one message.
        for day in (0, 1):  # the first morning, then the second
            await h.advance_to(h.local(day, 8, 0))
            assert await h.care_messages() == []
            assert not [m for m in alex.received() + anna.received() if "Plant round" in m.text]
        await h.advance_to(h.local(1, 8, 0))
        assert len(await h.care_messages()) == 1
        mine, hers = (await h.care_message_pages(alex))[0], (await h.care_message_pages(anna))[0]
        # Anna answers the first item that is a soil check, Alex's copy shows it done by her.
        await anna.tap_item(hers, "Monstera", "check the soil")
        await anna.tap(hers, "Moist")  # a soil pot is judged by the finger test
        mine = (await h.care_message_pages(alex))[0]
        line = next(x for x in mine.text.split("\n") if "checked by" in x)
        assert "Monstera" in line and helper.display_name in line
        assert "Fern</b> - check the soil first" in mine.text  # the other items are untouched
        assert len(await h.care_messages()) == 1  # still one message for the day
        for who in (alex, anna):
            assert len(await h.care_message_pages(who)) == 1  # one message in each chat
        h.assert_callbacks_answered_once()
        h.assert_private_only()
        report_traffic(h)
