"""The final answer in parts, and the updates a session proposes."""

from __future__ import annotations

import re
from typing import Any

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.ui.text import rendered_length
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    SuggestedUpdate,
    SummariseOutput,
    TurnFinal,
)
from plantnurse.domain.enums import CareKind, Drainage, Role, Route, SuggestionKind
from plantnurse.domain.ids import ChatMessageId, ConversationId, MemberId
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit, assert_valid_html
from tests.fakes.claude_client import ok


def final_text(kit: ChatKit, text: str) -> TurnFinal:
    return TurnFinal(
        kind="final",
        conversation_id=ConversationId(1),
        message_id=ChatMessageId(1),
        plant_id=kit.plant("basil"),
        text=text,
        correction_appended=False,
        served_model="claude-sonnet-5-5",
        fallback_served=False,
        session_ended=False,
        suggestions=(),
    )


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


async def test_a_long_answer_is_split_into_valid_mapped_parts(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    paragraphs = [
        f"Paragraph {i}: " + "leaf " * 360 + "🌿" * 10 for i in range(5)
    ]  # about 9,000 characters
    body = (
        "<b>" + "\n\n".join(paragraphs[:3]) + "</b>\n\n<i>" + "\n\n".join(paragraphs[3:]) + "</i>"
    )
    assert rendered_length(body) > 9000
    kit.script = [final_text(kit, body)]
    before = len(kit.sent(ADMIN))

    await kit.say(ADMIN, "tell me all")

    parts = kit.sent(ADMIN)[before:]
    assert len(parts) >= 3
    mapping = kit.h.world.services.message_map
    sent_messages = kit.bot_messages(ADMIN)[-len(parts) :]
    for call, message in zip(parts, sent_messages, strict=True):
        assert rendered_length(call.text) <= 4096
        assert_valid_html(call.text)
        assert await mapping.lookup(ADMIN, message.message_id) == kit.plant("basil")
    assert plain(" ".join(c.text for c in parts)) == plain(body)  # nothing cut, nothing repeated
    save_rows = [
        m for m in sent_messages if any("Save to notes" in b.text for b in kit.buttons_of(m))
    ]
    assert save_rows == [sent_messages[-1]]  # Save to notes only under the last part


def suggestion(kind: SuggestionKind, **payload: Any) -> SuggestedUpdate:
    fields: dict[str, Any] = {
        "plant_fact": None,
        "care_entry": None,
        "symptom": None,
        "status": None,
    }
    fields[kind.value] = payload.pop("payload")
    return SuggestedUpdate(kind=kind, **fields)


async def propose(
    kit: ChatKit, member: str, plant: str, update: SuggestedUpdate, user: int
) -> None:
    """One turn, a session end that proposes the update, and a second turn that carries it to the chat."""
    ai = kit.h.ai
    ai.arrange.script(Route.chat, ok("First answer."))
    ai.arrange.script(Route.chat, ok("Second answer."))
    ai.arrange.script(Route.summarise, ok(SummariseOutput(summary="s", suggestions=(update,))))
    await kit.say(user, "hello")
    await ai.arrange.end_session(MemberId(kit.h.ids[member]), kit.plant(plant))
    await kit.say(user, "and now?")


def drainage_no() -> SuggestedUpdate:
    return suggestion(SuggestionKind.plant_fact, payload=PlantFactPayload(drainage=Drainage.no))


class Spy:
    """Records the writes in order, with the actor that made them."""

    def __init__(self, kit: ChatKit) -> None:
        self.calls: list[tuple[str, Any]] = []
        inventory = kit.h.world.services.inventory
        chat = kit.h.ai.chat
        update_facts, resolve = inventory.update_facts, chat.resolve_suggestion

        async def spied_update(actor: Any, plant_id: Any, update: Any, **kw: Any) -> Any:
            self.calls.append(("update_facts", actor))
            return await update_facts(actor, plant_id, update, **kw)

        async def spied_resolve(suggestion_id: Any, accepted: bool, actor: Any) -> Any:
            self.calls.append(("resolve", accepted))
            return await resolve(suggestion_id, accepted, actor)

        inventory.update_facts = spied_update  # type: ignore[method-assign]
        chat.resolve_suggestion = spied_resolve  # type: ignore[method-assign]


async def test_a_confirmed_pot_update_is_applied_as_the_member_then_resolved(kit: ChatKit) -> None:
    spy = Spy(kit)
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(kit, "alex", "monstera", drainage_no(), ADMIN)

    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == "Update: pot has no drainage hole?"
    assert [b.text for b in kit.buttons_of(offer)] == ["✅ Confirm", "✖ Dismiss"]
    assert spy.calls == []  # nothing is applied before Confirm
    assert (
        await kit.h.world.services.inventory.plant(kit.plant("monstera"))
    ).drainage is Drainage.yes

    await kit.tap(ADMIN, offer, "Confirm")

    plant = await kit.h.world.services.inventory.plant(kit.plant("monstera"))
    assert plant.drainage is Drainage.no
    assert spy.calls == [("update_facts", kit.actor("alex", Role.admin)), ("resolve", True)]
    done = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert done.text == "✅ Updated: pot has no drainage hole."
    assert done.rows == ()
    assert await kit.h.ai.chat.pending_suggestions(MemberId(kit.h.ids["alex"])) == ()


async def test_a_dismissed_update_applies_nothing_and_never_returns(kit: ChatKit) -> None:
    spy = Spy(kit)
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(kit, "alex", "monstera", drainage_no(), ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]

    await kit.tap(ADMIN, offer, "Dismiss")

    assert spy.calls == [("resolve", False)]
    assert (
        await kit.h.world.services.inventory.plant(kit.plant("monstera"))
    ).drainage is Drainage.yes
    assert await kit.h.ai.chat.pending_suggestions(MemberId(kit.h.ids["alex"])) == ()
    before = len(kit.bot_messages(ADMIN))
    await propose(kit, "alex", "monstera", drainage_no(), ADMIN)  # the same proposal again
    new = kit.bot_messages(ADMIN)[before:]
    assert not any(m.text.startswith("Update:") for m in new)


async def test_a_helper_cannot_confirm_a_fact_they_may_not_write(kit: ChatKit) -> None:
    spy = Spy(kit)
    await kit.open_home(HELPER)
    await kit.press(HELPER, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(kit, "anna", "monstera", drainage_no(), HELPER)

    offer = kit.bot_messages(HELPER)[-1]
    assert offer.text == "Update: pot has no drainage hole?\nOnly the admin can change this."
    assert [b.text for b in kit.buttons_of(offer)] == ["✖ Dismiss"]
    assert spy.calls == []


async def test_a_reported_care_entry_is_logged_as_an_approximate_entry(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    today = kit.h.clock.now().date()
    entry = suggestion(
        SuggestionKind.care_entry,
        payload=CareEntryPayload(care_kind=CareKind.water, happened_on=today, note=None),
    )
    await propose(kit, "alex", "monstera", entry, ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text.startswith("Update: you watered on ")

    await kit.tap(ADMIN, offer, "Confirm")

    logged = await kit.h.world.services.care.entries(kit.plant("monstera"))
    assert any(e.kind is CareKind.water and e.approximate for e in logged)
