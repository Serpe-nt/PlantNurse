"""Routing a text to the right plant: replies, picks, the roster list and the general assistant."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.store import ChatStore
from plantnurse.domain.ai import MappedReply, RouterOutput, UnmappedReply
from plantnurse.domain.enums import NudgeKind, Route
from plantnurse.domain.ids import MemberId, NudgeId, NudgePageId, PlantId
from plantnurse.domain.nudges import NudgePage
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit
from tests.fakes.claude_client import ok


def care_page(kit: ChatKit, message_id: int, plants: tuple[PlantId, ...]) -> None:
    """A care message the NudgeStore knows: the plants it showed, for the admin's chat."""
    kit.h.world.nudges.pages_rows.append(
        NudgePage(
            id=NudgePageId(1),
            nudge_id=NudgeId(1),
            kind=NudgeKind.care_message,
            member_id=MemberId(kit.h.ids["alex"]),
            page_no=1,
            chat_id=ADMIN,
            message_id=message_id,
            occurrence_ids=(),
            plant_ids=plants,
            sent_at=kit.h.clock.now() - timedelta(hours=1),
        )
    )


async def test_a_reply_to_another_plants_message_answers_about_it(kit: ChatKit) -> None:
    h, store = kit.h, ChatStore(kit.h.app.container)
    basil, fern = kit.plant("basil"), kit.plant("fern")
    screen_id = await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=basil).pack())
    await h.world.services.message_map.record(ADMIN, screen_id, fern)  # stands for the fern's card
    h.ai.arrange.script(Route.chat, ok("Water it <b>less</b>."))

    await kit.reply(ADMIN, screen_id, "is it ok?")

    assert kit.routed[-1].reply == MappedReply(kind="mapped", plant_id=fern)
    assert kit.requests[-1].plant_id == fern
    answer = kit.bot_messages(ADMIN)[-1]
    assert answer.text.split("\n")[0] == "About the Fern:"
    assert await store.active(MemberId(h.ids["alex"])) == basil  # the active plant stays as it was

    await kit.tap(ADMIN, answer, "Save to notes")
    assert [n.text for n in await h.world.services.notes.list(fern)] == ["Water it less."]
    assert await h.world.services.notes.list(basil) == ()
    saved = next(m for m in kit.bot_messages(ADMIN) if m.message_id == answer.message_id)
    assert [b.text for b in kit.buttons_of(saved)] == ["✅ Saved to notes"]


async def test_the_same_message_id_in_two_chats_maps_to_two_plants(kit: ChatKit) -> None:
    h = kit.h
    admin_screen, helper_screen = await kit.open_home(ADMIN), await kit.open_home(HELPER)
    assert admin_screen == helper_screen
    mapping = h.world.services.message_map
    await mapping.record(ADMIN, admin_screen, kit.plant("fern"))
    await mapping.record(HELPER, helper_screen, kit.plant("basil"))
    h.ai.arrange.script(Route.chat, ok("one"))
    h.ai.arrange.script(Route.chat, ok("two"))

    await kit.reply(ADMIN, admin_screen, "how is it?")
    await kit.reply(HELPER, helper_screen, "how is it?")

    assert kit.bot_messages(ADMIN)[-1].text.startswith("About the Fern:")
    assert kit.bot_messages(HELPER)[-1].text.startswith("About the Basil:")
    assert [r.plant_id for r in kit.requests] == [kit.plant("fern"), kit.plant("basil")]


async def test_a_reply_to_a_care_message_is_passed_the_plants_it_showed(kit: ChatKit) -> None:
    h = kit.h
    fern, aloe, monstera = kit.plant("fern"), kit.plant("aloe"), kit.plant("monstera")
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=monstera).pack())
    care_id = kit.bot_messages(ADMIN)[-1].message_id  # stands for an unmapped care message
    care_page(kit, care_id, (fern, aloe))
    h.ai.arrange.script(Route.chat, ok("A little."))

    await kit.reply(ADMIN, care_id, "thanks, how much?")

    assert kit.routed[-1].reply == UnmappedReply(kind="unmapped", shown_plant_ids=(fern, aloe))
    assert kit.requests == []  # the active plant is not used for an unmapped reply
    pick = kit.bot_messages(ADMIN)[-1]
    assert [b.text for b in kit.buttons_of(pick)] == ["Fern", "Aloe"]
    await kit.tap(ADMIN, pick, "Aloe")
    assert kit.requests[-1].plant_id == aloe
    assert kit.requests[-1].text == "thanks, how much?"
    assert kit.bot_messages(ADMIN)[-1].text.startswith("About the Aloe:")


async def test_a_reply_to_the_navigation_screen_never_resolves_silently(kit: ChatKit) -> None:
    screen_id = await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())

    await kit.reply(ADMIN, screen_id, "thanks, how much?")

    assert kit.routed[-1].reply == UnmappedReply(kind="unmapped", shown_plant_ids=())
    assert kit.requests == []
    assert kit.bot_messages(ADMIN)[-1].text == "Which plant is this about?"


async def test_ask_pages_the_whole_roster_eight_at_a_time(
    make_kit: Callable[..., Awaitable[ChatKit]],
) -> None:
    kit = await make_kit(household=False)
    h = kit.h
    await h.add_plants([f"Plant {i:02d}" for i in range(1, 21)])
    h.ai.arrange.script(Route.router, ok(RouterOutput(choice="ask", plant_number=None)))
    h.ai.arrange.script(Route.chat, ok("Fine."))
    await kit.open_home(ADMIN)

    await kit.say(ADMIN, "hello there")
    listing = kit.bot_messages(ADMIN)[-1]
    labels = [b.text for b in kit.buttons_of(listing)]
    assert labels[:8] == [f"Plant {i:02d}" for i in range(1, 9)]
    assert labels[8:] == ["1/3", "Next →", "Not about one plant"]

    await kit.tap(ADMIN, listing, "Next")
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Next")
    page3 = kit.bot_messages(ADMIN)[-1]
    assert page3.message_id == listing.message_id  # the list is edited in place
    labels = [b.text for b in kit.buttons_of(page3)]
    assert labels == [
        "Plant 17",
        "Plant 18",
        "Plant 19",
        "Plant 20",
        "← Previous",
        "3/3",
        "Not about one plant",
    ]

    await kit.tap(ADMIN, page3, "Plant 18")
    assert kit.requests[-1].plant_id is not None
    assert kit.requests[-1].text == "hello there"
    answer = kit.bot_messages(ADMIN)[-1]
    assert answer.text.startswith("About the Plant 18:")
    assert page3.message_id not in [
        m.message_id for m in kit.bot_messages(ADMIN)
    ]  # the list is gone


async def test_not_about_one_plant_goes_to_the_general_assistant(
    make_kit: Callable[..., Awaitable[ChatKit]],
) -> None:
    kit = await make_kit()
    h = kit.h
    h.ai.arrange.script(Route.router, ok(RouterOutput(choice="ask", plant_number=None)))
    h.ai.arrange.script(Route.general_chat, ok("Mostly bright light."))
    await kit.open_home(ADMIN)

    await kit.say(ADMIN, "what is indirect light?")
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Not about one plant")

    assert kit.requests[-1].plant_id is None
    answer = kit.bot_messages(ADMIN)[-1]
    assert answer.text == "Mostly bright light."
    assert all(
        b.callback_data is None or not b.callback_data.startswith("hsv")
        for b in kit.buttons_of(answer)
    )
    assert await h.world.services.message_map.lookup(ADMIN, answer.message_id) is None


async def test_a_pick_of_four_shows_four_buttons(
    make_kit: Callable[..., Awaitable[ChatKit]],
) -> None:
    kit = await make_kit(household=False)
    h = kit.h
    await h.add_plants(["Fern one", "Fern two", "Fern three", "Fern four"])
    h.ai.arrange.script(Route.chat, ok("Fine."))
    await kit.open_home(ADMIN)

    await kit.say(ADMIN, "the fern looks sad")

    pick = kit.bot_messages(ADMIN)[-1]
    assert [b.text for b in kit.buttons_of(pick)] == [
        "Fern one",
        "Fern two",
        "Fern three",
        "Fern four",
    ]
    await kit.tap(ADMIN, pick, "Fern three")
    assert kit.bot_messages(ADMIN)[-1].text.startswith("About the Fern three:")


async def test_the_active_plant_takes_a_plain_text(kit: ChatKit) -> None:
    kit.h.ai.arrange.script(Route.chat, ok("Fine."))
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())

    await kit.say(ADMIN, "is it thirsty?")

    assert kit.requests[-1].plant_id == kit.plant("basil")
    assert kit.bot_messages(ADMIN)[-1].text == "Fine."  # the active plant: no "About" line


async def test_an_old_pick_list_is_retired_not_answered(kit: ChatKit) -> None:
    h = kit.h
    h.ai.arrange.script(
        Route.router, ok(RouterOutput(choice="ask", plant_number=None)), repeat=True
    )
    h.ai.arrange.script(Route.chat, ok("Fine."))
    await kit.open_home(ADMIN)
    await kit.say(ADMIN, "first question")
    old = kit.bot_messages(ADMIN)[-1]
    await kit.say(ADMIN, "second question")
    new = kit.bot_messages(ADMIN)[-1]

    await kit.tap(ADMIN, old, "Basil")
    assert kit.requests == []
    retired = next(m for m in kit.bot_messages(ADMIN) if m.message_id == old.message_id)
    assert retired.text == "That question is out of date. Please send it again."

    await kit.tap(ADMIN, new, "Basil")
    assert kit.requests[-1].text == "second question"
