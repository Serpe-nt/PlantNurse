"""QA round 7: stale picks of archived plants, long suggestion notes, sanitised drafts."""

from __future__ import annotations

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.suggestions import cut_note
from plantnurse.bot.ui.copy import line
from plantnurse.domain.ai import CareEntryPayload, RouterOutput, TextDelta
from plantnurse.domain.enums import CareKind, Language, Role, Route, SuggestionKind
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.bot.chat.test_answers import propose, suggestion
from tests.bot.chat.test_streaming import final, start_chat
from tests.fakes.claude_client import ok


async def test_a_pick_of_a_plant_archived_after_the_list_was_shown_is_not_answered(
    kit: ChatKit,
) -> None:
    h = kit.h
    h.ai.arrange.script(Route.router, ok(RouterOutput(choice="ask", plant_number=None)))
    await kit.open_home(ADMIN)
    await kit.say(ADMIN, "how often should I water them?")
    pick = kit.bot_messages(ADMIN)[-1]
    await h.world.services.inventory.archive(kit.actor("alex", Role.admin), kit.plant("basil"))

    await kit.tap(ADMIN, pick, "Basil")

    assert kit.requests == []  # no chat turn about the archived plant
    assert kit.bot_messages(ADMIN)[-1].text == line(Language.en, "gone")


async def test_a_long_suggestion_note_cannot_undo_the_care_it_belongs_to(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    today = kit.h.clock.now().date()
    entry = suggestion(
        SuggestionKind.care_entry,
        payload=CareEntryPayload(care_kind=CareKind.water, happened_on=today, note="word " * 700),
    )
    await propose(kit, "alex", "monstera", entry, ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]

    await kit.tap(ADMIN, offer, "Confirm")

    shown = kit.bot_messages(ADMIN)[-1].text
    assert "nothing was changed" not in shown
    notes = await kit.h.world.services.notes.list(kit.plant("monstera"))
    assert [len(n.text) for n in notes] == [len(cut_note("word " * 700))]
    assert len(notes[0].text) <= 2000
    logged = await kit.h.world.services.care.entries(kit.plant("monstera"))
    assert any(e.kind is CareKind.water for e in logged)


async def test_a_draft_never_carries_a_tag_telegram_would_reject(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.script = [
        TextDelta(kind="delta", text="Water when dry.<br>Keep it <3 and "),
        0.8,
        TextDelta(kind="delta", text="<i>note"),
        0.8,
        final(kit, "Water when dry.\nKeep it &lt;3 and <i>note</i>"),
    ]

    await kit.say(ADMIN, "hi")

    texts = [d.text or "" for _, d in kit.drafts()]
    assert len(texts) >= 2
    assert not [t for t in texts if "br>" in t]
    assert texts[-1] == "Water when dry.\nKeep it &lt;3 and <i>note</i>"
