"""Working state, drafts, the final answer, the guard-check correction, fallbacks, refusals and outages."""

from __future__ import annotations

import itertools
from collections.abc import Awaitable, Callable

from aiogram.methods import SendChatAction, SendMessage, SendMessageDraft

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.domain.ai import (
    FallbackNotice,
    GuardCheckOutput,
    TextDelta,
    TurnFinal,
    TurnRefused,
)
from plantnurse.domain.enums import Route
from plantnurse.domain.ids import ChatMessageId, ConversationId
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.fakes.ai_routes import WATER_CORRECTION
from tests.fakes.claude_client import ok
from tests.fakes.telegram import bad_request

LONG = " ".join(
    f"word{i:02d}" for i in range(40)
)  # 40 words: the fake streams it in 24-character pieces


async def start_chat(kit: ChatKit, plant: str = "basil") -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant(plant)).pack())


def final(
    kit: ChatKit, text: str, *, plant: str | None = "basil", fallback: bool = False
) -> TurnFinal:
    return TurnFinal(
        kind="final",
        conversation_id=ConversationId(1),
        message_id=ChatMessageId(1),
        plant_id=kit.plant(plant) if plant else None,
        text=text,
        correction_appended=False,
        served_model="claude-sonnet-5-5",
        fallback_served=fallback,
        session_ended=fallback,
        suggestions=(),
    )


async def test_drafts_use_one_draft_id_no_two_within_700_ms_then_one_message(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.h.ai.arrange.script(Route.chat, ok(LONG))
    kit.step = 0.4

    await kit.say(ADMIN, "tell me everything")

    drafts = kit.drafts()
    assert len(drafts) >= 3
    assert len({d.draft_id for _, d in drafts}) == 1
    assert drafts[0][1].draft_id != 0
    gaps = [(b[0] - a[0]).total_seconds() for a, b in itertools.pairwise(drafts)]
    assert all(g >= 0.7 for g in gaps)
    texts = [d.text or "" for _, d in drafts]
    assert all(b.startswith(a) for a, b in itertools.pairwise(texts))  # it grows
    calls = [c for _, c in kit.calls_at]
    first = calls.index(drafts[0][1])
    sends = [c for c in calls[first:] if isinstance(c, SendMessage) and c.chat_id == ADMIN]
    assert [s.text for s in sends] == [LONG]  # one final message, after every draft
    assert calls.index(sends[0]) > calls.index(drafts[-1][1])
    assert any(isinstance(c, SendChatAction) for c in calls[first - 1 :])  # typing from the start


async def test_without_drafts_the_typing_action_repeats(
    make_kit: Callable[..., Awaitable[ChatKit]],
) -> None:
    kit = await make_kit(tg_message_drafts=False)
    await start_chat(kit)
    kit.h.ai.arrange.script(Route.chat, ok(LONG))
    kit.step = 1.0  # ten seconds of streaming: the typing action repeats every four

    await kit.say(ADMIN, "tell me everything")

    assert kit.drafts() == []
    actions = [c for _, c in kit.calls_at if isinstance(c, SendChatAction)]
    assert len(actions) >= 3 and all(a.action == "typing" for a in actions)
    assert kit.bot_messages(ADMIN)[-1].text == LONG


async def test_a_failed_draft_falls_back_to_the_typing_action(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.h.session.script_error(SendMessageDraft, bad_request("Bad Request: no drafts"), times=5)
    kit.h.ai.arrange.script(Route.chat, ok(LONG))

    await kit.say(ADMIN, "tell me everything")

    assert len(kit.drafts()) == 1  # one try, then none
    assert kit.bot_messages(ADMIN)[-1].text == LONG


async def test_the_correction_line_arrives_in_the_one_final_message(kit: ChatKit) -> None:
    await start_chat(kit)
    await kit.h.ai.arrange.hold(kit.plant("basil"), "water")
    kit.h.ai.arrange.script(Route.chat, ok("Give it a good soak today."))
    kit.h.ai.arrange.script(
        Route.guard_check,
        ok(GuardCheckOutput(contradicts_water_hold=True, contradicts_feed_hold=False)),
    )
    before = len(kit.sent(ADMIN))

    await kit.say(ADMIN, "should I water?")

    sent = kit.sent(ADMIN)[before:]
    assert len(sent) == 1  # no partial answer was sent as a message
    assert sent[0].text.endswith(WATER_CORRECTION)
    assert sent[0].text.startswith("Give it a good soak today.")


async def test_a_fallback_keeps_the_partial_text_and_the_same_draft(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.script = [
        TextDelta(kind="delta", text="Hello there "),
        0.8,
        TextDelta(kind="delta", text="how are "),
        0.8,
        FallbackNotice(kind="fallback", served_model="claude-opus-5-5"),
        TextDelta(kind="delta", text="you today"),
        0.8,
        final(kit, "Hello there how are you today", fallback=True),
    ]
    before = len(kit.sent(ADMIN))

    await kit.say(ADMIN, "hi")

    drafts = kit.drafts()
    assert [d.text for _, d in drafts] == [
        "Hello there",
        "Hello there how are",
        "Hello there how are you today",
    ]
    assert len({d.draft_id for _, d in drafts}) == 1
    sent = kit.sent(ADMIN)[before:]
    assert [s.text for s in sent] == ["Hello there how are you today"]


async def test_a_refusal_discards_the_partial_and_sends_one_kind_message(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.script = [
        TextDelta(kind="delta", text="Secret partial "),
        0.8,
        TextDelta(kind="delta", text="text"),
        0.8,
        TurnRefused(kind="refused", refusal_category=None),
    ]
    before = len(kit.sent(ADMIN))

    await kit.say(ADMIN, "hi")

    assert len(kit.drafts()) == 2
    sent = kit.sent(ADMIN)[before:]
    assert [s.text for s in sent] == [
        "I can't help with that one. Your care log and reminders still work."
    ]
    assert not any("partial" in (s.text or "") for s in sent)
    kind = kit.bot_messages(ADMIN)[-1]
    assert await kit.h.world.services.message_map.lookup(ADMIN, kind.message_id) is None
    assert kit.buttons_of(kind) == []


async def test_an_outage_gets_its_own_message_and_is_not_mapped(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.h.ai.arrange.unavailable()

    await kit.say(ADMIN, "hi")

    message = kit.bot_messages(ADMIN)[-1]
    assert message.text == (
        "I can't reach my plant knowledge right now. Logging care and readings still works."
    )
    assert await kit.h.world.services.message_map.lookup(ADMIN, message.message_id) is None
