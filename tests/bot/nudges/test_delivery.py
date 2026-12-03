"""Delivery and the single-message kinds (brief criteria 2-7 and 21-23)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from plantnurse.domain.enums import (
    CheckKind,
    DeliveryReason,
    DeliveryState,
    ReadingLevel,
    Role,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    CareItem,
    EveningReminderContent,
    NoRecipientPayload,
    QuietWeekContent,
    SoilWalkLink,
    UrgentAlertContent,
)
from plantnurse.domain.services import ReadingInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.contracts.nudges import frost


def sent_to(runner: Runner, uid: int) -> list[str]:
    return [m.text for m in runner.h.session.messages(uid) if m.from_bot]


async def alert(runner: Runner, members: list[str]):  # type: ignore[no-untyped-def]
    now = runner.h.clock.now()
    return await runner.create(
        UrgentAlertContent(
            key=f"frost:{len(runner.world.nudges.nudges) + 1}",
            plant_ids=(runner.plant("basil"),),
            payload=frost(now),
            raised_at=now,
        ),
        members,
        plant_id=runner.plant("basil"),
    )


async def test_switches_skip_a_care_message_but_not_an_urgent_alert_and_the_admin_notice_always_arrives(
    runner: Runner,
) -> None:
    users = runner.world.services.users
    await users.set_switches(
        runner.actor("anna"), runner.member("anna"), care_messages=False, urgent_alerts=True
    )
    await users.set_switches(
        runner.actor("alex", Role.admin),
        runner.member("alex"),
        care_messages=False,
        urgent_alerts=False,
    )
    care = await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["alex", "anna"]
    )
    urgent = await alert(runner, ["alex", "anna"])
    now = runner.h.clock.now()
    notice = await runner.create(
        AdminNoticeContent(
            key="no_recipient:1",
            payload=NoRecipientPayload(
                occurrence_id=(await runner.item("fern")).occurrence_id,
                plant_id=runner.plant("fern"),
                task_kind=TaskKind.water,
                since=now,
            ),
            raised_at=now,
        ),
        ["alex"],
    )
    await runner.release()
    assert await runner.state_of(care, "anna") is DeliveryState.skipped
    assert await runner.state_of(care, "alex") is DeliveryState.skipped
    assert await runner.state_of(urgent, "anna") is DeliveryState.sent
    assert await runner.state_of(urgent, "alex") is DeliveryState.skipped
    assert await runner.state_of(notice, "alex") is DeliveryState.sent
    assert len(sent_to(runner, HELPER)) == 1  # only the alert
    assert len(sent_to(runner, ADMIN)) == 1  # only the admin notice


async def test_an_urgent_alert_at_23_30_is_delivered_at_once(runner: Runner) -> None:
    runner.h.clock.set(datetime(2026, 12, 1, 22, 30, tzinfo=UTC))  # 23:30 in Berlin
    nudge = await alert(runner, ["anna"])
    await runner.release()
    assert await runner.state_of(nudge, "anna") is DeliveryState.sent
    assert len(sent_to(runner, HELPER)) == 1


async def test_the_quiet_week_note_names_the_next_care_day_and_has_no_overdue_item(
    runner: Runner,
) -> None:
    await runner.create(
        QuietWeekContent(
            local_date=date(2026, 12, 1), next_care_day=date(2026, 12, 4), plant_count=3
        ),
        ["anna"],
    )
    await runner.release()
    text = runner.text(HELPER)
    assert "Friday" in text and "3 plants" in text
    assert "overdue" not in text.lower()
    assert not any(label[0].isdigit() for label in runner.labels(HELPER))  # no item buttons


async def test_a_stop_after_the_first_recipient_delivers_the_second_after_restart_without_resending(
    runner: Runner,
) -> None:
    nudge = await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["alex", "anna"]
    )
    runner.crash_after = 1
    await runner.release()
    assert len(sent_to(runner, ADMIN)) == 1 and sent_to(runner, HELPER) == []
    runner.crash_after = None  # the restart
    await runner.release()
    assert len(sent_to(runner, ADMIN)) == 1 and len(sent_to(runner, HELPER)) == 1
    assert await runner.state_of(nudge, "anna") is DeliveryState.sent


async def test_a_timed_out_send_is_uncertain_retried_once_and_not_again(runner: Runner) -> None:
    session = runner.h.session
    session.script_timeout(SendMessage)
    session.script_timeout(SendMessage)
    nudge = await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["anna"]
    )
    await runner.release()
    assert await runner.state_of(nudge, "anna") is DeliveryState.uncertain
    runner.h.clock.advance(timedelta(minutes=5))
    await runner.release()  # the one retry, which times out again
    runner.h.clock.advance(timedelta(hours=1))
    await runner.release()  # nothing is due any more
    deliveries = await runner.world.nudges.deliveries(nudge.id)
    assert [d.attempts for d in deliveries] == [2]
    assert sum(1 for c in session.calls if isinstance(c, SendMessage)) == 2


async def test_a_blocked_member_is_failed_and_not_retried(runner: Runner) -> None:
    runner.h.session.script_error(
        SendMessage,
        TelegramForbiddenError(
            SendMessage(chat_id=0, text=""), "Forbidden: bot was blocked by the user"
        ),
    )
    nudge = await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["anna"]
    )
    await runner.release()
    runner.h.clock.advance(timedelta(hours=1))
    await runner.release()
    (delivery,) = await runner.world.nudges.deliveries(nudge.id)
    assert delivery.state is DeliveryState.failed and delivery.reason is DeliveryReason.blocked
    assert delivery.attempts == 1


async def test_a_member_removed_before_sending_is_skipped_and_gets_nothing(runner: Runner) -> None:
    nudge = await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["alex", "anna"]
    )
    await runner.world.services.users.remove_member(
        runner.actor("alex", Role.admin), runner.member("anna"), purge_conversations=False
    )
    await runner.release()
    assert await runner.state_of(nudge, "anna") is DeliveryState.skipped
    assert sent_to(runner, HELPER) == []


async def test_the_evening_reminder_lists_only_the_given_must_do_items_and_claimed_ones(
    runner: Runner,
) -> None:
    item = await runner.item("monstera", must_do=True)
    claimed = await runner.item("sansevieria", must_do=True)
    await runner.open_claim(claimed)
    nudge = await runner.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=runner.rooms([item, claimed])),
        ["anna"],
    )
    await runner.release()
    text = runner.text(HELPER)
    assert "Monstera" in text and "Sansevieria" in text and "Fern" not in text
    assert (
        "Anna is on it" in text and "not confirmed" not in text
    )  # an active claim, even in the reminder
    page = await runner.world.nudges.pages(nudge.id)
    assert page
    assert (
        await runner.world.services.message_map.lookup(page[0].chat_id, page[0].message_id) is None
    )


async def test_the_care_message_groups_by_room_with_technique_and_estimates_and_makes_no_ai_call(
    runner: Runner,
) -> None:
    items = [await runner.item("monstera"), await runner.item("fern"), await runner.item("aloe")]
    await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    text = runner.text(HELPER)
    assert text.count("<b>Living room</b>") == 1 and "Bedroom" in text
    assert "soak and drain" in text and "(estimate)" in text
    message = runner.h.screen(HELPER)
    assert not message.photo
    assert "banner" not in text.lower()
    assert sum(runner.h.ai.world.api_calls.values()) == 0


async def test_six_first_checks_in_two_rooms_become_two_soil_walk_lines(runner: Runner) -> None:
    living = [
        await runner.item(p, TaskKind.check, origin=TaskOrigin.first_check)
        for p in ("monstera", "sansevieria", "orchid")
    ]
    bedroom = [
        await runner.item(p, TaskKind.check, origin=TaskOrigin.first_check)
        for p in ("fern", "aloe", "tradescantia_water")
    ]
    content = await runner.care_content([])
    content = content.model_copy(
        update={"soil_walks": (runner.walk("living_room", living), runner.walk("bedroom", bedroom))}
    )
    await runner.create(content, ["anna"])
    await runner.release()
    text = runner.text(HELPER)
    assert text.count("Check soil") == 2
    assert "3 plants in Living room" in text and "3 plants in Bedroom" in text
    await runner.tap(HELPER, "Soil walk · Living room")
    assert "Soil walk · Living room" in runner.text(HELPER)  # the soil_walk screen of that room


_ = (CareItem, SoilWalkLink)


async def test_an_expired_unanswered_claim_reads_claimed_not_confirmed_in_the_reminder(
    runner: Runner,
) -> None:
    claimed = await runner.item("sansevieria", must_do=True)
    await runner.open_claim(claimed)
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await runner.world.services.tasks.expire_claims(runner.h.clock.now())
    await runner.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=runner.rooms([claimed])),
        ["alex"],
    )
    await runner.release()
    assert "claimed by Anna, not confirmed" in runner.text(ADMIN)


async def test_a_watering_shows_its_evidence_as_an_attributed_fact_and_a_labelled_estimate(
    runner: Runner,
) -> None:
    await runner.world.services.care.record_reading(
        runner.actor("alex", Role.admin),
        runner.plant("monstera"),
        ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.dry),
    )
    await runner.create(await runner.care_content([await runner.item("monstera")]), ["anna"])
    await runner.release()
    text = runner.text(HELPER)
    assert "Soil reported dry today at 06:00 by Alex." in text  # the fact, with who told it
    assert "soak and drain. (estimate)" in text  # the estimate, labelled


async def test_no_pushed_page_carries_the_home_today_add_plant_row(runner: Runner) -> None:
    now = runner.h.clock.now()
    item = await runner.item("monstera", must_do=True)
    await runner.create(
        await runner.care_content([item, await runner.item("sansevieria")]),
        ["anna"],
        key="care:chrome",
    )
    await runner.release()
    await runner.tap(HELPER, "Mark")  # the bulk preview and a sheet are pushed pages too
    assert not any("Add plant" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Cancel")
    await runner.open(HELPER, "Monstera")
    await runner.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=runner.rooms([item])), ["anna"]
    )
    await alert(runner, ["anna"])
    await runner.create(
        QuietWeekContent(
            local_date=date(2026, 12, 1), next_care_day=date(2026, 12, 4), plant_count=3
        ),
        ["anna"],
    )
    await runner.create(
        AdminNoticeContent(
            key="no_recipient:chrome",
            payload=NoRecipientPayload(
                occurrence_id=item.occurrence_id,
                plant_id=item.plant_id,
                task_kind=TaskKind.water,
                since=now,
            ),
            raised_at=now,
        ),
        ["alex"],
    )
    await runner.release()
    for uid in (ADMIN, HELPER):
        for message in runner.h.session.messages(uid):
            if not message.from_bot:
                continue
            labels = [b.text for row in message.rows for b in row]
            assert not any("Add plant" in label for label in labels), labels
            assert not {"🏠 Home", "📅 Today"} <= set(labels), labels
