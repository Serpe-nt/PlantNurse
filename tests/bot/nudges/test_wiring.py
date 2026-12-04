"""How the sub-package is wired: subscribers, events through the bus, operation IDs, photo priority."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import EditMessageText
from aiogram.types import Message

from plantnurse.bot.nudges.callbacks import NaAct
from plantnurse.bot.nudges.handlers import op_id
from plantnurse.bot.registry import _Stored, registry_of
from plantnurse.domain import events as ev
from plantnurse.domain.bot_framework import PhotoBatch, PhotoFallbackEntry
from plantnurse.domain.enums import ResolvedVia, Role, TaskKind, TaskOrigin, TaskState
from plantnurse.domain.nudges import EveningReminderContent
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_shared import two_copies, waterings

EXPECTED = (
    ev.OccurrenceResolvedEvent,
    ev.OccurrenceRedatedEvent,
    ev.OccurrenceSnoozedEvent,
    ev.ClaimMadeEvent,
    ev.ClaimReleasedEvent,
    ev.ClaimExpiredEvent,
    ev.BulkCompletedEvent,
    ev.CareLoggedEvent,
    ev.ReadingRecordedEvent,
    ev.VoidedEvent,
    ev.MemberRemovedEvent,
    ev.PlantArchivedEvent,
    ev.PlacementChangedEvent,
    ev.PlantFactsChangedEvent,
    ev.FactStateChangedEvent,
    ev.NudgeAcknowledgedEvent,
)


async def test_every_expected_subscriber_is_registered(runner: Runner) -> None:
    names = set(runner.h.app.container.events.subscribers())
    assert len(EXPECTED) == 16
    for event_type in EXPECTED:
        assert f"bot.nudges.{event_type.event_type}" in names


async def test_a_snooze_and_a_redate_redraw_every_copy_through_the_bus(runner: Runner) -> None:
    items = [
        await runner.item("monstera", TaskKind.rotate),
        await runner.item("sansevieria", TaskKind.rotate),
    ]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    tasks = runner.world.services.tasks
    admin = runner.actor("alex", Role.admin)
    await tasks.snooze(admin, items[0].occurrence_id, date(2026, 12, 2))
    assert (
        "quarter turn" in runner.text(HELPER).split("Monstera")[1]
    )  # not yet redrawn: nothing relayed
    shown = len(runner.h.session.messages(HELPER))
    await runner.deliver(
        ev.OccurrenceSnoozedEvent(
            occurred_at=runner.h.clock.now(),
            occurrence_id=items[0].occurrence_id,
            plant_id=items[0].plant_id,
            until=date(2026, 12, 2),
        )
    )
    for uid in (ADMIN, HELPER):
        assert "snoozed" in runner.text(uid).split("Monstera")[1].split("Sansevieria")[0].lower()
    assert len(runner.h.session.messages(HELPER)) == shown  # edited in place
    await tasks.snooze(admin, items[1].occurrence_id, date(2026, 12, 3))
    await runner.deliver(
        ev.OccurrenceRedatedEvent(
            occurred_at=runner.h.clock.now(),
            occurrence_id=items[1].occurrence_id,
            plant_id=items[1].plant_id,
            due_on=date(2026, 12, 3),
            earliest_on=date(2026, 12, 3),
            latest_on=date(2026, 12, 3),
        )
    )
    for uid in (ADMIN, HELPER):
        assert "snoozed" in runner.text(uid).split("Sansevieria")[1].lower()


async def test_a_member_removed_event_skips_a_blocked_copy_and_redraws_the_rest(
    runner: Runner,
) -> None:
    items, _ = await two_copies(runner)
    await runner.world.services.tasks.claim(runner.actor("anna"), items[0].occurrence_id)
    await runner.emit()
    assert "Anna is on it" in runner.text(ADMIN)
    await runner.world.services.users.remove_member(
        runner.actor("alex", Role.admin), runner.member("anna"), purge_conversations=False
    )
    runner.h.session.script_error(  # Anna's chat is gone: editing it fails, which must not stop Alex's copy
        EditMessageText,
        TelegramForbiddenError(EditMessageText(text="x"), "Forbidden: bot was blocked by the user"),
        chat_id=HELPER,
        times=5,
    )
    await runner.deliver(
        ev.MemberRemovedEvent(
            occurred_at=runner.h.clock.now(),
            member_id=runner.member("anna"),
            telegram_user_id=HELPER,
            purge_conversations=False,
            released_occurrence_ids=(items[0].occurrence_id,),
        )
    )
    assert "Anna is on it" not in runner.text(ADMIN)


async def test_the_operation_id_is_deterministic_and_a_replayed_tap_records_nothing_new(
    runner: Runner,
) -> None:
    items, _ = await two_copies(runner)
    await runner.tap(HELPER, "2")
    mid = runner.h.screen(HELPER).message_id
    seen: list[str] = []
    real = runner.world.services.tasks.complete

    async def spy(*args, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(kwargs["operation_id"])
        return await real(*args, **kwargs)

    runner.world.services.tasks.complete = spy
    data = runner.h.button(HELPER, "Watered").callback_data
    assert data is not None
    await runner.tap_data(HELPER, mid, data)
    assert len(seen) == 1
    base = f"tg:{HELPER}:{mid}:{items[0].occurrence_id}:{items[0].care_state_revision}"
    assert seen[0].startswith(base)  # tg:{chat}:{message}:{occurrence}:{rev}, then the action
    assert len(seen[0]) <= 64
    parsed = NaAct.unpack(data)
    assert seen[0] == op_id(
        "tg", HELPER, mid, parsed.occurrence_id, parsed.rev, parsed.act, int(parsed.force), ""
    )
    await runner.tap_data(HELPER, mid, data)  # the replay
    assert len(waterings(runner)) == 1


def test_a_long_operation_id_is_hashed_to_fit() -> None:
    first = op_id("tg", 123456789012, 987654321, 55555555, 99999, "wat", 0, "still_moist")
    assert first == op_id("tg", 123456789012, 987654321, 55555555, 99999, "wat", 0, "still_moist")
    assert len(first) <= 64
    long = op_id(
        "tg", 123456789012, 987654321, 55555555, 99999, "wat", 0, "still_moist_for_a_long_while"
    )
    raw = "tg:123456789012:987654321:55555555:99999:wat:0:still_moist_for_a_long_while"
    assert long == "tgh:" + hashlib.sha256(raw.encode()).hexdigest()[:60]
    assert len(long) == 64
    assert op_id("tg", 1, 2, 3, 4, "wat", 0, "").startswith("tg:1:2:3:4:wat")


async def test_the_send_photo_wait_wins_over_a_chat_photo_handler_at_priority_10(
    runner: Runner,
) -> None:
    claimed: list[int] = []

    async def probe(batch: PhotoBatch, **_: object) -> bool:
        claimed.append(batch.chat_id)
        return True  # would take any photo

    reg = registry_of(runner.h.app.container)
    reg.slots["photo_fallbacks"].append(
        _Stored(reg.next_seq(), PhotoFallbackEntry(key="probe", priority=10, handle=probe))
    )
    await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Send photo")
    runner.h.session.photo(HELPER)
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    assert claimed == []  # the photo request took it
    assert any(
        a.source.value == "photo_request" for a in runner.world.services.store.attachments.values()
    )
    runner.h.session.photo(HELPER)  # no wait pending now
    runner.h.clock.advance(timedelta(seconds=2))
    await runner.h.pump()
    assert claimed == [HELPER]


_ = (Message, EveningReminderContent, op_id)


def side_effect_event(runner: Runner, kind: str, main: Any, other: Any) -> Any:
    """A completion (or a bulk) of `main` whose event lists `other` as resolved by its care entry."""
    now = runner.h.clock.now()
    if kind == "bulk_completed":
        return ev.BulkCompletedEvent(
            occurred_at=now,
            batch_id="b" * 22,
            occurrence_ids=(main.occurrence_id,),
            entry_ids=(),
            plant_ids=(main.plant_id,),
            member_id=runner.member("alex"),
            resolved_occurrence_ids=(other.occurrence_id,),
        )
    return ev.OccurrenceResolvedEvent(
        occurred_at=now,
        occurrence_id=main.occurrence_id,
        plant_id=main.plant_id,
        kind=main.kind,
        origin=TaskOrigin.decision,
        state=TaskState.done,
        via=ResolvedVia.task,
        by=runner.member("alex"),
        response=None,
        record_ref=None,
        closed_diagnosis_id=None,
        closed_symptom_ids=(),
        resolved_occurrence_ids=(other.occurrence_id,),
        care_state_revision=main.care_state_revision,
    )


@pytest.mark.parametrize("kind", ["occurrence_resolved", "bulk_completed"])
async def test_an_occurrence_resolved_as_a_side_effect_shows_done_in_every_copy(
    runner: Runner, kind: str
) -> None:
    items, _ = await two_copies(runner)  # monstera and fern, one page, two copies
    elsewhere = await runner.item("sansevieria")  # the occurrence the event is about; on no page
    await runner.world.services.tasks.complete_bulk(
        runner.actor("alex", Role.admin), (items[1].occurrence_id,), operation_id="op:side-effect"
    )  # the fern is done in the database; the event has not reached the bot yet
    assert all("done by" not in runner.text(uid) for uid in (ADMIN, HELPER))
    event = side_effect_event(runner, kind, elsewhere, items[1])
    await runner.deliver(event)
    for uid in (ADMIN, HELPER):
        assert "done by Alex" in runner.text(uid)
    shown = {uid: (runner.h.screen(uid).message_id, runner.text(uid)) for uid in (ADMIN, HELPER)}
    await runner.deliver(event)  # a repeat of the event
    for uid in (ADMIN, HELPER):
        assert (runner.h.screen(uid).message_id, runner.text(uid)) == shown[uid]
