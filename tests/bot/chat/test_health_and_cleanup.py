"""Status and symptom updates, refusals, and what happens to stored questions and photos."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from aiogram.methods import GetFile

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.constants import (
    CANT_ANSWER_LINE,
    FILE_FAILED_LINE,
    NOT_SAVED_LABEL,
    STALE_PHOTO_LINE,
    STALE_PICK_LINE,
)
from plantnurse.bot.chat.store import ChatStore
from plantnurse.bot.ui.constants import GONE_LINE
from plantnurse.domain.ai import StatusPayload, SymptomPayload, TurnFinal
from plantnurse.domain.enums import (
    ActorKind,
    PlantStatus,
    Role,
    Route,
    StatusSource,
    SuggestionKind,
    SymptomKind,
)
from plantnurse.domain.errors import PermissionDenied, ValidationFailed
from plantnurse.domain.events import MemberRemovedEvent, PlantPurgedEvent
from plantnurse.domain.ids import ChatMessageId, ConversationId, MemberId
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit
from tests.bot.chat.test_answers import propose, suggestion
from tests.fakes.claude_client import ok
from tests.fakes.telegram import bad_request

FAILED = "That change did not fit, so nothing was changed."


def store_of(kit: ChatKit) -> ChatStore:
    return ChatStore(kit.h.app.container)


async def deliver(kit: ChatKit, event: Any) -> None:
    """Through the real outbox, as the owning service would have written it."""
    container = kit.h.app.container
    async with container.db.transaction() as session:
        await container.events.emit(session, event)
    await container.events.drain()
    await kit.h.drain.drain()


async def stored(kit: ChatKit, prefix: str) -> dict[str, Any]:
    return dict(await kit.h.app.container.state_for("bot").list(prefix))


async def chat_about(kit: ChatKit, plant: str = "monstera") -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant(plant)).pack())


# -- status and symptom suggestions ------------------------------------------------------------
async def test_a_confirmed_status_is_set_through_health_by_the_admin(kit: ChatKit) -> None:
    await chat_about(kit)
    update = suggestion(
        SuggestionKind.status, payload=StatusPayload(status=PlantStatus.stressed, reason="drooping")
    )
    await propose(kit, "alex", "monstera", update, ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == "Update: status is stressed?\n<i>drooping</i>"

    await kit.tap(ADMIN, offer, "Confirm")

    plant = await kit.h.world.services.inventory.plant(kit.plant("monstera"))
    assert plant.status is PlantStatus.stressed
    history = await kit.h.world.services.health.status_history(kit.plant("monstera"))
    assert history and history[0].member_id == MemberId(kit.h.ids["alex"])
    done = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert done.text == "✅ Updated: status is stressed."


async def test_a_helper_is_not_offered_a_status_change(kit: ChatKit) -> None:
    await kit.open_home(HELPER)
    await kit.press(HELPER, AskCb(plant_id=kit.plant("monstera")).pack())
    update = suggestion(
        SuggestionKind.status, payload=StatusPayload(status=PlantStatus.stressed, reason="x")
    )
    await propose(kit, "anna", "monstera", update, HELPER)

    offer = kit.bot_messages(HELPER)[-1]
    assert [b.text for b in kit.buttons_of(offer)] == ["✖ Dismiss"]
    assert "Only the admin can change this." in offer.text


async def test_a_refused_status_shows_the_failed_line_and_keeps_dismiss(kit: ChatKit) -> None:
    await chat_about(kit)
    unchanged = suggestion(
        SuggestionKind.status, payload=StatusPayload(status=PlantStatus.healthy, reason="fine")
    )
    await propose(kit, "alex", "monstera", unchanged, ADMIN)  # Refused("unchanged")
    offer = kit.bot_messages(ADMIN)[-1]

    await kit.tap(ADMIN, offer, "Confirm")

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert FAILED in shown.text
    assert [b.text for b in kit.buttons_of(shown)] == ["✖ Dismiss"]
    pending = await kit.h.ai.chat.pending_suggestions(MemberId(kit.h.ids["alex"]))
    assert len(pending) == 1  # not resolved: nothing was applied


async def test_a_two_level_improvement_is_refused_the_same_way(kit: ChatKit) -> None:
    services = kit.h.world.services
    await services.health.set_status(
        kit.actor("alex", Role.admin),
        kit.plant("monstera"),
        PlantStatus.critical,
        reason="rot",
        source=StatusSource.admin,
    )
    await chat_about(kit)
    jump = suggestion(
        SuggestionKind.status, payload=StatusPayload(status=PlantStatus.healthy, reason="better")
    )
    await propose(kit, "alex", "monstera", jump, ADMIN)  # Refused("one_level_at_a_time")

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Confirm")

    assert FAILED in kit.bot_messages(ADMIN)[-1].text
    assert (await services.inventory.plant(kit.plant("monstera"))).status is PlantStatus.critical


async def test_a_confirmed_symptom_is_recorded_with_its_note(kit: ChatKit) -> None:
    await chat_about(kit)
    update = suggestion(
        SuggestionKind.symptom,
        payload=SymptomPayload(symptom=SymptomKind.yellowing, note="lower leaves"),
    )
    await propose(kit, "alex", "monstera", update, ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == "Update: note yellowing on this plant?\n<i>lower leaves</i>"

    await kit.tap(ADMIN, offer, "Confirm")

    symptoms = await kit.h.world.services.health.symptoms(kit.plant("monstera"))
    assert [(s.kind, s.note, s.member_id) for s in symptoms] == [
        (SymptomKind.yellowing, "lower leaves", MemberId(kit.h.ids["alex"]))
    ]
    assert await kit.h.ai.chat.pending_suggestions(MemberId(kit.h.ids["alex"])) == ()


# -- notices instead of the generic error ----------------------------------------------------------
async def test_save_to_notes_of_an_unknown_answer_shows_a_notice(kit: ChatKit) -> None:
    await chat_about(kit)
    kit.script = [
        TurnFinal(
            kind="final",
            conversation_id=ConversationId(1),
            message_id=ChatMessageId(999),  # the Chat fake never stored it
            plant_id=kit.plant("monstera"),
            text="An answer.",
            correction_appended=False,
            served_model="claude-sonnet-5-5",
            fallback_served=False,
            session_ended=False,
            suggestions=(),
        )
    ]
    await kit.say(ADMIN, "hello")

    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Save to notes")

    assert [b.text for b in kit.buttons_of(kit.bot_messages(ADMIN)[-1])] == [NOT_SAVED_LABEL]
    assert await kit.h.world.services.notes.list(kit.plant("monstera")) == ()


async def test_a_photo_telegram_will_not_hand_over_gets_a_notice(kit: ChatKit) -> None:
    await chat_about(kit)
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    kit.h.session.script_error(GetFile, bad_request("Bad Request: file is too big"))

    await kit.tap(ADMIN, offer, "Ask about this photo")

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert shown.text == FILE_FAILED_LINE
    assert await kit.h.world.services.photos.attachments(kit.plant("monstera")) == ()


async def test_a_turn_refused_before_it_starts_gets_a_notice(kit: ChatKit) -> None:
    await chat_about(kit)
    for error in (ValidationFailed("text", "empty"), PermissionDenied("turn", ActorKind.none)):

        async def failing(request: Any, actor: Any, error: Exception = error) -> Any:
            raise error
            yield  # makes it an async generator

        kit.h.ai.chat.turn = failing  # type: ignore[method-assign]
        await kit.say(ADMIN, "hello")
        assert kit.bot_messages(ADMIN)[-1].text == CANT_ANSWER_LINE


# -- stored questions and photos -----------------------------------------------------------------
async def test_member_removal_deletes_the_waiting_question_and_photo(kit: ChatKit) -> None:
    h = kit.h
    from plantnurse.domain.ai import RouterOutput

    h.ai.arrange.script(Route.router, ok(RouterOutput(choice="ask", plant_number=None)))
    await kit.open_home(HELPER)
    await kit.say(HELPER, "a private question")  # no active plant: the pick list keeps the question
    await kit.press(HELPER, AskCb(plant_id=kit.plant("basil")).pack())
    h.session.photo(HELPER, caption="private caption")
    await kit.settle()
    assert len(await stored(kit, "chat_pending:")) == 1
    assert len(await stored(kit, "chat_photo:")) == 1

    await h.world.services.users.remove_member(
        kit.actor("alex", Role.admin), MemberId(h.ids["anna"]), purge_conversations=True
    )
    event = h.world.services.store.events_of(MemberRemovedEvent)[0]
    await deliver(kit, event)
    assert await stored(kit, "chat_pending:") == {}
    assert await stored(kit, "chat_photo:") == {}
    await deliver(kit, event.model_copy(update={"event_id": None}))  # a repeat does no harm
    assert await stored(kit, "chat_photo:") == {}


async def test_plant_purge_deletes_what_names_it_and_old_buttons_say_so(kit: ChatKit) -> None:
    await chat_about(kit, "basil")
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    member = MemberId(kit.h.ids["alex"])
    await store_of(kit).set_pending(member, {"text": "q", "candidates": [int(kit.plant("basil"))]})
    assert len(await stored(kit, "chat_photo:")) == 1

    await kit.h.world.services.inventory.purge(kit.actor("alex", Role.admin), kit.plant("basil"))
    event = kit.h.world.services.store.events_of(PlantPurgedEvent)[0]
    await deliver(kit, event)

    assert await stored(kit, "chat_photo:") == {}
    assert await stored(kit, "chat_pending:") == {}
    await kit.tap(ADMIN, offer, "Diagnose")  # an old button: a notice, not an error
    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert shown.text == STALE_PHOTO_LINE


async def test_an_old_button_for_a_purged_plant_says_it_is_gone(kit: ChatKit) -> None:
    await chat_about(kit, "basil")
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    await kit.h.world.services.inventory.purge(kit.actor("alex", Role.admin), kit.plant("basil"))

    await kit.tap(ADMIN, offer, "Ask about this photo")  # the purge event has not arrived yet

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert shown.text == GONE_LINE
    assert await stored(kit, "chat_photo:") == {}


async def test_a_stale_photo_is_deleted_when_it_is_read(kit: ChatKit) -> None:
    await chat_about(kit)
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    kit.h.clock.advance(timedelta(minutes=31))

    await kit.tap(ADMIN, offer, "Diagnose")

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert shown.text == STALE_PHOTO_LINE
    assert await stored(kit, "chat_photo:") == {}


async def test_a_stale_question_is_deleted_when_it_is_read(kit: ChatKit) -> None:
    from plantnurse.domain.ai import RouterOutput

    kit.h.ai.arrange.script(Route.router, ok(RouterOutput(choice="ask", plant_number=None)))
    await kit.open_home(ADMIN)
    await kit.say(ADMIN, "an old question")
    listing = kit.bot_messages(ADMIN)[-1]
    kit.h.clock.advance(timedelta(minutes=31))

    await kit.tap(ADMIN, listing, "Basil")

    shown = next(m for m in kit.bot_messages(ADMIN) if m.message_id == listing.message_id)
    assert shown.text == STALE_PICK_LINE
    assert await stored(kit, "chat_pending:") == {}
    assert kit.requests == []
