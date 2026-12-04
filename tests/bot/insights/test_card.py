"""The plant card additions: standing risks, the card image, "This profile looks wrong"."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from aiogram.methods import EditMessageMedia, SendChatAction, SendPhoto

from plantnurse.bot.insights.callbacks import WrongAct, WrongCb
from plantnurse.bot.insights.constants import WRONG_LABEL
from plantnurse.bot.ui.constants import WORKING_LINE
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.ids import PlantId, SpeciesKey
from tests.bot.insights.conftest import (
    ADMIN,
    HELPER,
    Harness,
    labels,
    open_screen,
    press,
    prime_render,
    say,
)

MONSTERA = 1
UNKNOWN = 9


async def open_card(h: Harness, user: int, plant_id: int) -> None:
    await open_screen(h, user, "cc", PlantParams(plant_id=PlantId(plant_id)))
    if "Light" not in h.screen(user).text:  # the first open may ask a question; open again
        await open_screen(h, user, "cc", PlantParams(plant_id=PlantId(plant_id)))


async def test_the_card_shows_each_standing_risk_with_its_fix_until_it_is_resolved(
    ih: Harness,
) -> None:
    advisor = ih.world.advisor
    risks = await advisor.evaluate_risks(PlantId(UNKNOWN))
    assert risks, "the fake opens species_unknown for a plant without a species"
    await open_card(ih, ADMIN, UNKNOWN)
    text = ih.screen(ADMIN).text
    assert len(risks) >= 2
    for risk in risks:
        assert risk.explanation.replace("'", "&#x27;") in text
        assert f"Fix: {risk.fix}".replace("'", "&#x27;") in text
    await advisor.dismiss_risk(await ih.world.admin(), risks[0].risk_id, "known")
    await open_card(ih, ADMIN, UNKNOWN)
    text = ih.screen(ADMIN).text
    assert risks[0].fix.replace("'", "&#x27;") not in text  # resolved: gone
    assert risks[1].fix.replace("'", "&#x27;") in text  # the other is still standing


def sent_photos(h: Harness) -> list[object]:
    """The file of every photo the bot sent or swapped in: bytes uploaded, or a stored file ID."""
    out: list[object] = []
    for call in h.session.calls:
        if isinstance(call, SendPhoto):
            out.append(call.photo)
        elif isinstance(call, EditMessageMedia):
            out.append(call.media.media)
    return out


async def test_the_card_image_is_uploaded_once_then_sent_by_file_id(ih: Harness) -> None:
    await prime_render(ih, MONSTERA)
    await open_card(ih, ADMIN, MONSTERA)
    first = sent_photos(ih)
    assert first and not isinstance(first[-1], str)  # uploaded
    await say(ih, ADMIN, "/home")
    await open_card(ih, ADMIN, MONSTERA)
    again = sent_photos(ih)
    assert len(again) > len(first)
    assert isinstance(again[-1], str)  # the stored file ID


async def test_this_profile_looks_wrong_is_for_the_admin_only(ih: Harness) -> None:
    await open_card(ih, ADMIN, MONSTERA)
    assert any(WRONG_LABEL in x for x in labels(ih, ADMIN))
    await open_card(ih, HELPER, MONSTERA)
    assert not any(WRONG_LABEL in x for x in labels(ih, HELPER))


async def test_a_helpers_crafted_wrong_profile_callback_is_refused(ih: Harness) -> None:
    calls: list[str] = []

    async def regenerate(name: str, note: str, actor: object) -> object:
        calls.append(note)
        raise AssertionError("must not be called")

    ih.ai.species.regenerate_with_note = regenerate  # type: ignore[method-assign,assignment]
    await open_card(ih, HELPER, MONSTERA)
    await press(ih, HELPER, WrongCb(act=WrongAct.ask, plant_id=MONSTERA).pack())
    assert "Only the household admin" in ih.screen(HELPER).text
    await say(ih, HELPER, "the light needs are wrong")  # no note is waiting for it
    assert calls == []


async def test_the_note_goes_to_the_species_method_once_and_the_screen_shows_it_is_working(
    ih: Harness,
) -> None:
    seen: list[tuple[str, str]] = []
    gate = asyncio.Event()
    species = ih.ai.species

    async def regenerate(name: str, note: str, actor: object) -> object:
        seen.append((name, note))
        await gate.wait()
        current = await species.get(SpeciesKey("monstera deliciosa"))
        assert current is not None
        rebuilt = current.model_copy(update={"version": current.version + 1, "reviewed": False})
        species.put(rebuilt)
        return rebuilt

    ih.ai.species.regenerate_with_note = regenerate  # type: ignore[method-assign,assignment]
    await open_card(ih, ADMIN, MONSTERA)
    await press(ih, ADMIN, WrongCb(act=WrongAct.ask, plant_id=MONSTERA).pack())
    assert "looks wrong" in ih.screen(ADMIN).text
    ih.session.text(ADMIN, "It wants much less light than that")
    for _ in range(200):  # the handler is held open: look at the world while it waits
        if seen:
            break
        await asyncio.sleep(0.005)
    assert len(seen) == 1
    ih.clock.advance(timedelta(seconds=9))
    await asyncio.sleep(0.1)
    assert WORKING_LINE in ih.screen(ADMIN).text
    assert len(ih.calls_of(SendChatAction)) >= 2
    gate.set()
    await ih.pump()
    assert len(seen) == 1
    assert seen[0][1] == "It wants much less light than that"
    assert "Profile rebuilt" in ih.screen(ADMIN).text
    assert "Care profile: estimate" in ih.screen(ADMIN).text  # still an estimate until reviewed
