"""A photo sent while a plant is active, and one sent with no active plant."""

from __future__ import annotations

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.storage import NAV
from plantnurse.domain.enums import PhotoSource, Route
from tests.bot.chat import probe
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.fakes.claude_client import ok


async def chatting(kit: ChatKit, plant: str = "monstera") -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant(plant)).pack())


async def timeline(kit: ChatKit, plant: str = "monstera") -> list[PhotoSource]:
    attachments = await kit.h.world.services.photos.attachments(kit.plant(plant))
    return [a.source for a in attachments]


async def test_a_photo_offers_diagnose_and_ask_about_this_photo(kit: ChatKit) -> None:
    await chatting(kit)

    kit.h.session.photo(ADMIN)
    await kit.settle()

    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == "Got your photo of the Monstera. What next?"
    assert [b.text for b in kit.buttons_of(offer)] == ["🩺 Diagnose", "💬 Ask about this photo"]
    assert await timeline(kit) == []  # nothing is stored until the member chooses


async def test_diagnose_opens_the_triage_screen_with_the_photo_attached(kit: ChatKit) -> None:
    await chatting(kit)
    kit.h.session.photo(ADMIN)
    await kit.settle()

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Diagnose")

    assert await timeline(kit) == [PhotoSource.diagnosis]
    storage = kit.h.app.container.dispatcher.fsm.storage
    record = await storage.read_record(ADMIN, NAV)  # type: ignore[attr-defined]
    assert record is not None
    assert record["screen"]["name"] == "triage"
    assert record["screen"]["params"]["plant_id"] == int(kit.plant("monstera"))
    attachment = (await kit.h.world.services.photos.attachments(kit.plant("monstera")))[0]
    assert record["screen"]["params"]["photo_id"] == int(attachment.id)


async def test_ask_about_this_photo_sends_the_next_text_with_the_image(kit: ChatKit) -> None:
    await chatting(kit)
    kit.h.ai.arrange.script(Route.chat, ok("Those look like spider mites."))
    kit.h.session.photo(ADMIN)
    await kit.settle()

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")
    assert kit.requests == []
    assert kit.bot_messages(ADMIN)[-1].text.startswith("What would you like to know")

    await kit.say(ADMIN, "what are these spots?")

    request = kit.requests[-1]
    assert request.text == "what are these spots?"
    assert request.plant_id == kit.plant("monstera")
    attachment = (await kit.h.world.services.photos.attachments(kit.plant("monstera")))[0]
    assert request.attachment_id == attachment.id
    assert await timeline(kit) == [PhotoSource.chat]
    assert kit.bot_messages(ADMIN)[-1].text == "Those look like spider mites."


async def test_a_caption_is_the_question(kit: ChatKit) -> None:
    await chatting(kit)
    kit.h.ai.arrange.script(Route.chat, ok("Probably light."))
    kit.h.session.photo(ADMIN, caption="why is it pale?")
    await kit.settle()

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")

    assert kit.requests[-1].text == "why is it pale?"
    assert kit.requests[-1].attachment_id is not None
    assert kit.bot_messages(ADMIN)[-1].text == "Probably light."


async def test_an_album_uses_the_first_photo_and_says_so(kit: ChatKit) -> None:
    await chatting(kit)
    kit.h.session.album(ADMIN, 2, caption="what is this?")
    await kit.settle()
    kit.h.ai.arrange.script(Route.chat, ok("A bud."))

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")

    assert len(await timeline(kit)) == 1
    assert any("one photo at a time" in m.text for m in kit.bot_messages(ADMIN))


async def test_with_no_active_plant_the_photo_goes_to_add_plant(bare_kit: ChatKit) -> None:
    await bare_kit.open_home(ADMIN)

    bare_kit.h.session.photo(ADMIN)
    await bare_kit.settle()

    assert probe.SEEN == [ADMIN]
    assert not any("Got your photo" in m.text for m in bare_kit.bot_messages(ADMIN))


async def test_with_an_active_plant_the_photo_does_not_reach_add_plant(bare_kit: ChatKit) -> None:
    await chatting(bare_kit)

    bare_kit.h.session.photo(ADMIN)
    await bare_kit.settle()

    assert probe.SEEN == []
