"""Acceptance 12 to 14: the conversation store, ending and purging a member's sessions, a plant purge, and the
summaries with their suggestions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from typing import Any

import pytest
from sqlalchemy import delete, func, select

from plantnurse.ai.summarise import MAX_SUMMARY_ATTEMPTS
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.db.models.ai import ChatMessageRow, ChatSuggestionRow, ConversationRow
from plantnurse.db.models.core import OutboxDeliveryRow
from plantnurse.db.models.services import PlantRow
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    SuggestedUpdate,
    SymptomPayload,
)
from plantnurse.domain.enums import (
    CareKind,
    PotSize,
    SuggestionKind,
    SuggestionState,
    SymptomKind,
)
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.events import MemberRemovedEvent, PhotoDeletedEvent, PurgeRequestedEvent
from plantnurse.domain.ids import MemberId, PlantId, SuggestionId
from plantnurse.events import emit
from tests.ai.chat.conftest import HELPER, HELPER2, NOW, Rig
from tests.ai.conftest import call_rows
from tests.fakes.claude_client import ok, refusal, unavailable
from tests.fakes.factories_edges import pot_fact_suggestion, summarise_output


def update(kind: SuggestionKind, **fields: object) -> SuggestedUpdate:
    base: dict[str, object] = {
        "plant_fact": None,
        "care_entry": None,
        "symptom": None,
        "status": None,
    }
    return SuggestedUpdate(kind=kind, **{**base, **fields})


async def count(rig: Rig, table: type) -> int:
    async with rig.db.session() as session:
        return int((await session.execute(select(func.count()).select_from(table))).scalar_one())


async def test_a_conversation_is_get_or_create_and_never_duplicated(rig: Rig) -> None:
    fern, basil = await rig.plant("Fern"), await rig.plant("Basil")
    first = await rig.conversations.get_or_create(MemberId(2), None)
    again = await rig.conversations.get_or_create(MemberId(2), None)
    assert first.id == again.id and first.plant_id is None
    plant = await rig.conversations.get_or_create(MemberId(2), fern)
    assert plant.id != first.id
    assert (await rig.conversations.get_or_create(MemberId(2), fern)).id == plant.id
    assert (await rig.conversations.get_or_create(MemberId(2), basil)).id not in (
        first.id,
        plant.id,
    )
    assert (await rig.conversations.get_or_create(MemberId(3), None)).id != first.id
    assert await count(rig, ConversationRow) == 4


async def test_the_general_conversation_is_one_per_member_through_chat(rig: Rig) -> None:
    rig.fake.script("general_chat", ok("Plants like light."), repeat=True)
    a = await rig.final(HELPER, None, "one")
    b = await rig.final(HELPER, None, "two")
    assert a.conversation_id == b.conversation_id and a.plant_id is None
    first, second = rig.requests("general_chat")
    assert first["messages"][0]["content"][0]["text"].startswith(
        "<data"
    )  # no dossier block: the message
    assert (
        second["messages"][1]["role"] == "system"
        and "Guarded" not in second["messages"][1]["content"]
    )


async def test_ending_with_purge_summarises_then_deletes_that_members_data_only(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    other = await rig.plant("Basil")
    rig.fake.script("chat", ok("An answer."), repeat=True)
    rig.fake.script("general_chat", ok("General."), repeat=True)
    rig.fake.script("summarise", ok(summarise_output(pot_fact_suggestion())), repeat=True)
    mine = await rig.final(HELPER, plant, "hello")
    await rig.final(HELPER, None, "general")
    theirs = await rig.final(HELPER2, other, "hello")
    revision = (await rig.services.inventory.plant(plant)).revision
    result = await rig.chat.end_member_sessions(MemberId(2), purge=True)
    assert (result.sessions_summarised, result.conversations_deleted) == (2, 2)
    assert rig.fake.calls("summarise") == 2
    assert await rig.conversations.of_member(MemberId(2)) == []
    assert await rig.chat.pending_suggestions(MemberId(2)) == ()
    with pytest.raises(NotFound):
        await rig.chat.answer_text(mine.message_id, HELPER)
    assert await rig.chat.answer_text(theirs.message_id, HELPER2) == "An answer."
    assert len(await rig.conversations.of_member(MemberId(3))) == 1
    assert (
        await rig.services.inventory.plant(plant)
    ).revision == revision  # records are not touched
    async with rig.db.session() as session:  # nothing of member 2 is left in any ai table
        assert (
            await session.execute(
                select(ChatMessageRow).join(ConversationRow).where(ConversationRow.member_id == 2)
            )
        ).first() is None
        assert (
            await session.execute(select(ChatSuggestionRow).where(ChatSuggestionRow.member_id == 2))
        ).first() is None
    rows = await call_rows(rig.db)
    assert all(r.conversation_id is None for r in rows if r.member_id == 2)  # the ledger rows stay
    again = await rig.chat.end_member_sessions(MemberId(2), purge=True)
    assert (again.sessions_summarised, again.conversations_deleted) == (0, 0)


async def test_ending_without_purge_only_summarises(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Still here."))
    rig.fake.script("summarise", ok(summarise_output(summary="Kept.")))
    final = await rig.final(HELPER, plant)
    result = await rig.chat.end_member_sessions(MemberId(2), purge=False)
    assert (result.sessions_summarised, result.conversations_deleted) == (1, 0)
    conv = await rig.conversations.get(final.conversation_id)
    assert conv is not None and conv.rolling_summary == "Kept." and conv.live is None
    assert await rig.chat.answer_text(final.message_id, HELPER) == "Still here."
    with pytest.raises(NotFound):
        await rig.chat.end_member_sessions(MemberId(99), purge=True)


async def test_a_plant_purge_removes_its_conversations_for_every_member(rig: Rig) -> None:
    fern, basil = await rig.plant("Fern"), await rig.plant("Basil")
    rig.fake.script("chat", ok("Hi."), repeat=True)
    await rig.final(HELPER, fern)
    await rig.final(HELPER2, fern)
    await rig.final(HELPER, basil)
    async with rig.db.transaction() as session:
        await session.execute(delete(PlantRow).where(PlantRow.id == fern))
    left = [c.plant_id for m in (2, 3) for c in await rig.conversations.of_member(MemberId(m))]
    assert left == [basil]
    assert await count(rig, ChatMessageRow) == 2  # the basil turn's user and assistant rows


# -- summaries and suggestions --------------------------------------------------------------------
async def test_suggestions_are_pending_with_ids_and_a_dismissed_one_never_returns(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Noted."), repeat=True)
    summary = ok(
        summarise_output(
            pot_fact_suggestion(PotSize.large),
            update(
                SuggestionKind.care_entry,
                care_entry=CareEntryPayload(
                    care_kind=CareKind.repot, happened_on=date(2026, 11, 30), note=None
                ),
            ),
            summary="Repotted.",
        )
    )
    rig.fake.script("summarise", summary, repeat=True)
    await rig.final(HELPER, plant, "I repotted it into a big pot")
    await rig.idle()
    pending = await rig.chat.pending_suggestions(MemberId(2))
    assert [s.kind for s in pending] == [SuggestionKind.plant_fact, SuggestionKind.care_entry]
    assert all(s.state is SuggestionState.pending and s.plant_id == plant for s in pending)
    assert len({int(s.suggestion_id) for s in pending}) == 2
    # the next turn's final lists them once
    nxt = await rig.final(HELPER, plant, "thanks")
    assert [s.suggestion_id for s in nxt.suggestions] == [s.suggestion_id for s in pending]
    again = await rig.final(HELPER, plant, "and one more")
    assert again.suggestions == ()
    dismissed = await rig.chat.resolve_suggestion(pending[0].suggestion_id, False, HELPER)
    assert dismissed.state is SuggestionState.dismissed and dismissed.resolved_at is not None
    accepted = await rig.chat.resolve_suggestion(pending[1].suggestion_id, True, rig.admin)
    assert accepted.state is SuggestionState.accepted
    assert (
        await rig.chat.resolve_suggestion(pending[0].suggestion_id, True, HELPER)
    ).state is SuggestionState.dismissed
    assert await rig.chat.pending_suggestions(MemberId(2)) == ()
    with pytest.raises(PermissionDenied):
        await rig.chat.resolve_suggestion(pending[0].suggestion_id, True, HELPER2)
    with pytest.raises(NotFound):
        await rig.chat.resolve_suggestion(SuggestionId(999), True, HELPER)
    # a later summary proposing the same updates brings nothing back
    await rig.final(HELPER, plant, "it is in the big pot")
    await rig.idle()
    assert await rig.chat.pending_suggestions(MemberId(2)) == ()
    assert await count(rig, ChatSuggestionRow) == 2
    # the summariser wrote nothing outside the ai tables: no record of the plant changed
    assert (await rig.services.inventory.plant(plant)).pot_size.value == "unknown"


async def test_general_conversations_get_a_summary_and_no_suggestions(rig: Rig) -> None:
    rig.fake.script("general_chat", ok("Fine."))
    rig.fake.script(
        "summarise", ok(summarise_output(pot_fact_suggestion(), summary="Talked soil."))
    )
    final = await rig.final(HELPER, None, "soil question")
    await rig.idle()
    conv = await rig.conversations.get(final.conversation_id)
    assert conv is not None and conv.rolling_summary == "Talked soil."
    assert await rig.chat.pending_suggestions(MemberId(2)) == ()


async def test_invalid_proposals_are_dropped_the_rest_capped_and_every_clamp_counted(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Okay."))
    bad = [
        update(SuggestionKind.symptom),  # the field of its kind is missing
        update(
            SuggestionKind.plant_fact,
            symptom=SymptomPayload(symptom=SymptomKind.yellowing, note=None),
        ),
        update(
            SuggestionKind.plant_fact,
            plant_fact=PlantFactPayload(pot_size=PotSize.small, saucer=True),
        ),
    ]
    good = [
        pot_fact_suggestion(s)
        for s in (PotSize.small, PotSize.medium, PotSize.large, PotSize.extra_large)
    ]
    extra = update(
        SuggestionKind.symptom, symptom=SymptomPayload(symptom=SymptomKind.yellowing, note="x")
    )
    rig.fake.script(
        "summarise", ok(summarise_output(*bad, *good, extra, extra, summary="word " * 400))
    )
    await rig.final(HELPER, plant, "hello")
    await rig.idle()
    assert len(await rig.chat.pending_suggestions(MemberId(2))) == 5
    (row,) = [r for r in await call_rows(rig.db) if r.route.value == "summarise"]
    assert (
        row.clamped_fields.count("suggestions") == 4
    )  # three invalid and one cut for the cap of five
    assert "summary" in row.clamped_fields
    conv = (await rig.conversations.of_member(MemberId(2)))[0]
    assert (
        conv.rolling_summary is not None
        and len(conv.rolling_summary) <= 1_200
        and conv.rolling_summary.endswith("…")
    )


async def test_a_failed_summary_keeps_the_old_one_and_the_session_is_retried(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."), repeat=True)
    rig.fake.script("summarise", ok(summarise_output(summary="The old summary.")))
    first = await rig.final(HELPER, plant, "first session")
    await rig.idle()
    rig.fake.script("summarise", unavailable())
    rig.fake.script("summarise", ok(summarise_output(summary="The new summary.")))
    await rig.final(HELPER, plant, "second session")
    await rig.idle()  # the call fails: the old summary stays, the session waits
    conv = await rig.conversations.get(first.conversation_id)
    assert conv is not None and conv.rolling_summary == "The old summary." and conv.live is not None
    await rig.chat.close_idle_sessions()  # the next run folds it
    conv = await rig.conversations.get(first.conversation_id)
    assert conv is not None and conv.rolling_summary == "The new summary." and conv.live is None
    sent = rig.requests("summarise")[-1]
    assert '<data label="summary" source="model">The old summary.</data>' in str(
        sent["messages"][0]
    )
    text = sent["messages"][0]["content"][-1]["text"]
    assert "CONVERSATION KIND: plant" in text and "SESSION DATE: 2026-12-01" in text
    assert '<data label="member_turn" source="user">second session</data>' in text
    assert '<data label="assistant_turn" source="model">One.</data>' in text
    assert "cache_control" not in str(sent)


async def test_a_session_the_model_keeps_refusing_is_dropped_after_three_tries(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."))
    rig.fake.script("summarise", refusal(), repeat=True)
    final = await rig.final(HELPER, plant, "hello")
    for _ in range(MAX_SUMMARY_ATTEMPTS):
        await rig.idle()
    assert rig.fake.calls("summarise") == MAX_SUMMARY_ATTEMPTS
    conv = await rig.conversations.get(final.conversation_id)
    assert (
        conv is not None
        and conv.live is None
        and conv.rolling_summary is None
        and conv.pending == []
    )
    await rig.idle()
    assert rig.fake.calls("summarise") == MAX_SUMMARY_ATTEMPTS  # nothing left to retry


# -- the real subscribers, through the event bus -------------------------------------------------
@pytest.fixture
async def bus(
    migrated_db: Settings, manual_clock: ManualClock, rig: Rig
) -> AsyncIterator[Container]:
    """The registered ai handlers on the same database and the same scripted client as the rig."""
    container = build_app(
        migrated_db, manual_clock, None, rig.fake, packages=["plantnurse.ai"]
    ).container
    for protocol, impl in rig.provided.items():
        if not container.has(protocol):
            container.provide(protocol, impl)
    try:
        yield container
    finally:
        await container.db.close()


async def publish(bus: Container, *events: Any) -> list[tuple[str, str, str | None]]:
    """Emit the events, deliver them, and return every delivery as (subscriber, state, last_error)."""
    async with bus.db.transaction() as session:
        for event in events:
            await emit(session, event)
    await bus.events.drain()
    async with bus.db.session() as session:
        rows = (await session.execute(select(OutboxDeliveryRow))).scalars().all()
        return [(r.subscriber, r.state, r.last_error) for r in rows]


def purge_requested() -> PurgeRequestedEvent:
    return PurgeRequestedEvent(occurred_at=NOW, member_id=MemberId(2))


def removed(purge: bool) -> MemberRemovedEvent:
    return MemberRemovedEvent(
        occurred_at=NOW,
        member_id=MemberId(2),
        telegram_user_id=7002,
        purge_conversations=purge,
        released_occurrence_ids=(),
    )


async def live_sessions(rig: Rig) -> PlantId:
    """Member 2 has a live plant session and a live general session; member 3 has a plant session."""
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("An answer."), repeat=True)
    rig.fake.script("general_chat", ok("General."), repeat=True)
    rig.fake.script("summarise", ok(summarise_output(summary="Folded.")), repeat=True)
    await rig.final(HELPER, plant, "hello")
    await rig.final(HELPER, None, "general")
    await rig.final(HELPER2, plant, "hello too")
    return plant


@pytest.mark.parametrize("event", ["purge_requested", "member_removed_purge"])
@pytest.mark.parametrize(
    "direct_first", [True, False], ids=["direct_then_event", "event_then_direct"]
)
async def test_the_direct_call_and_the_purge_subscribers_agree_in_either_order(
    rig: Rig, bus: Container, event: str, direct_first: bool
) -> None:
    await live_sessions(rig)
    emitted = purge_requested() if event == "purge_requested" else removed(True)
    deliveries: list[tuple[str, str, str | None]] = []
    first = second = None
    if direct_first:
        first = await rig.chat.end_member_sessions(MemberId(2), purge=True)
        deliveries = await publish(bus, emitted)
        second = await rig.chat.end_member_sessions(MemberId(2), purge=True)
        assert (first.sessions_summarised, first.conversations_deleted) == (2, 2)
    else:
        deliveries = await publish(bus, emitted)
        second = await rig.chat.end_member_sessions(MemberId(2), purge=True)
    assert (second.sessions_summarised, second.conversations_deleted) == (0, 0)
    assert deliveries and all(state == "done" and error is None for _, state, error in deliveries)
    assert rig.fake.calls("summarise") == 2  # exactly one per session, whichever came first
    assert await rig.conversations.of_member(MemberId(2)) == []
    assert len(await rig.conversations.of_member(MemberId(3))) == 1  # other members are untouched
    assert first is None or first.conversations_deleted == 2


async def test_member_removed_without_purge_keeps_conversations_and_a_later_purge_summarises_nothing(
    rig: Rig, bus: Container
) -> None:
    await live_sessions(rig)
    done = await publish(bus, removed(False))
    assert all(state == "done" and error is None for _, state, error in done)
    kept = await rig.conversations.of_member(MemberId(2))
    assert len(kept) == 2 and all(c.live is None and c.rolling_summary == "Folded." for c in kept)
    assert rig.fake.calls("summarise") == 2
    done = await publish(bus, purge_requested(), removed(True))
    assert all(state == "done" and error is None for _, state, error in done)
    assert rig.fake.calls("summarise") == 2  # nothing live was left to summarise
    assert await rig.conversations.of_member(MemberId(2)) == []


async def test_the_same_event_delivered_twice_changes_nothing(rig: Rig, bus: Container) -> None:
    await live_sessions(rig)
    await publish(bus, purge_requested())
    again = await publish(bus, purge_requested())
    assert all(state == "done" and error is None for _, state, error in again)
    assert rig.fake.calls("summarise") == 2


async def test_a_deleted_photo_ends_only_the_sessions_that_sent_it(
    rig: Rig, bus: Container
) -> None:
    plant = await rig.plant("Fern")
    photo = await rig.photo(plant)
    rig.fake.script("chat", ok("I see a fern."), repeat=True)
    rig.fake.script(
        "summarise", ok(summarise_output(summary="They looked at a photo.")), repeat=True
    )
    mine = await rig.final(HELPER, plant, "look", attachment=photo)
    other = await rig.final(HELPER2, plant, "no picture here")
    event = PhotoDeletedEvent(
        occurred_at=NOW, attachment_id=photo, plant_id=plant, blob_hashes=(), blob_deleted=True
    )
    deliveries = await publish(bus, event)
    assert deliveries and all(state == "done" and error is None for _, state, error in deliveries)
    ended = await rig.conversations.get(mine.conversation_id)
    assert (
        ended is not None
        and ended.live is None
        and ended.rolling_summary == "They looked at a photo."
    )
    untouched = await rig.conversations.get(other.conversation_id)
    assert untouched is not None and untouched.live is not None
    assert rig.fake.calls("summarise") == 1
    # the next message of the member starts fresh: a new snapshot, the summary, none of the old turns
    await rig.final(HELPER, plant, "and now?")
    last = rig.requests("chat")[-1]
    assert [m["role"] for m in last["messages"]] == ["user", "system"]
    assert "They looked at a photo." in str(last["messages"][0]) and "look" not in str(
        last["messages"][1]
    )
    assert not any(b["type"] == "image" for b in last["messages"][0]["content"])
    # a second delivery finds no live session that sent the photo
    await publish(bus, event.model_copy(update={"occurred_at": NOW}))
    assert rig.fake.calls("summarise") == 1
